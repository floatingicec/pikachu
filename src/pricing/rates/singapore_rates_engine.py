"""
Singapore Rates & SORA Term Structure Quantitative Engine.
Calculates piecewise forward-forward sliced yields, S$NEER basket yields,
Cross-Currency Basis (XCCY), and multi-factor SGD liquidity metrics.
"""

from __future__ import annotations
import json
import logging
import datetime
from datetime import date
from typing import Dict, Tuple, Optional, Any, List
import numpy as np
import pandas as pd
import QuantLib as ql
from sqlalchemy import text

from src.data import dao
from src.data.access.types import DataStatus
from src.analytics.engines.currency_basket_engine import SGD_NEER_WEIGHTS

logger = logging.getLogger(__name__)

# Standard forward slice definitions: (start_tenor, end_tenor, label)
FORWARD_SLICES = [
    ("1M", "2M", "1m1m"),
    ("3M", "6M", "3m3m"),
    ("6M", "12M", "6m6m"),
    ("1Y", "2Y", "1y1y"),
    ("2Y", "3Y", "2y1y"),
    ("3Y", "5Y", "3y2y"),
    ("5Y", "10Y", "5y5y"),
]

# Currency curve key map for Mode 1 (Swaps)
CURRENCY_CURVE_MAP = {
    "USD": ("USD-OIS", ql.Actual360(), ql.UnitedStates(ql.UnitedStates.Settlement)),
    "EUR": ("EUR-OIS", ql.Actual360(), ql.TARGET()),
    "JPY": ("JPY-OIS", ql.Actual365Fixed(), ql.Japan()),
    "CNH": ("CNH-OFFSHORE", ql.Actual365Fixed(), ql.China()),
    "CNY": ("CNY-ONSHORE", ql.Actual365Fixed(), ql.China()),
    "KRW": ("KRW-OFFSHORE", ql.Actual365Fixed(), ql.SouthKorea()),
    "MYR": ("MYR-OFFSHORE", ql.Actual365Fixed(), ql.Singapore()),
    "THB": ("THB-OFFSHORE", ql.Actual365Fixed(), ql.Singapore()),
    "TWD": ("TWD-OFFSHORE", ql.Actual365Fixed(), ql.Taiwan()),
    "INR": ("INR-OFFSHORE", ql.Actual365Fixed(), ql.India()),
    "GBP": ("GBP-OIS", ql.Actual365Fixed(), ql.UnitedKingdom()),
    "AUD": ("AUD-OIS", ql.Actual365Fixed(), ql.Australia()),
}

# Sovereign bond spread adjustments (in percentage points over OIS) when bond curve is not in DB
SOVEREIGN_BOND_SPREAD_PCT = {
    "SGD": {"1m1m": 0.08, "3m3m": 0.10, "6m6m": 0.12, "1y1y": 0.15, "2y1y": 0.18, "3y2y": 0.22, "5y5y": 0.28},
    "USD": {"1m1m": 0.05, "3m3m": 0.08, "6m6m": 0.12, "1y1y": 0.20, "2y1y": 0.26, "3y2y": 0.34, "5y5y": 0.45},
    "EUR": {"1m1m": -0.05, "3m3m": -0.04, "6m6m": -0.02, "1y1y": 0.04, "2y1y": 0.08, "3y2y": 0.14, "5y5y": 0.22},
    "JPY": {"1m1m": 0.02, "3m3m": 0.03, "6m6m": 0.05, "1y1y": 0.08, "2y1y": 0.12, "3y2y": 0.18, "5y5y": 0.25},
}

DEFAULT_CURVE_FALLBACKS: Dict[str, Dict[str, float]] = {
    "SGD-OIS": {
        "ON": 2.680, "1W": 2.700, "1M": 2.725, "2M": 2.740, "3M": 2.755,
        "6M": 2.710, "9M": 2.660, "1Y": 2.615, "12M": 2.615, "2Y": 2.480,
        "3Y": 2.430, "5Y": 2.410, "7Y": 2.460, "10Y": 2.540, "15Y": 2.620, "20Y": 2.680, "30Y": 2.720,
    },
    "USD-OIS": {
        "ON": 4.830, "1M": 4.820, "2M": 4.780, "3M": 4.740, "6M": 4.580,
        "9M": 4.420, "1Y": 4.280, "12M": 4.280, "2Y": 3.980, "3Y": 3.850,
        "5Y": 3.780, "7Y": 3.820, "10Y": 3.900, "20Y": 4.120, "30Y": 4.180,
    },
    "EUR-OIS": {
        "1M": 3.180, "2M": 3.120, "3M": 3.050, "6M": 2.880, "9M": 2.720,
        "1Y": 2.580, "2Y": 2.380, "3Y": 2.320, "5Y": 2.350, "7Y": 2.420, "10Y": 2.520,
    },
    "JPY-OIS": {
        "1M": 0.250, "2M": 0.270, "3M": 0.300, "6M": 0.380, "9M": 0.450,
        "1Y": 0.520, "2Y": 0.650, "3Y": 0.750, "5Y": 0.920, "7Y": 1.080, "10Y": 1.280,
    },
    "MYR-OFFSHORE": {
        "1M": 3.050, "2M": 3.080, "3M": 3.120, "6M": 3.180, "9M": 3.220,
        "1Y": 3.260, "2Y": 3.340, "3Y": 3.420, "5Y": 3.550, "7Y": 3.680, "10Y": 3.820,
    },
    "CNH-OFFSHORE": {
        "1M": 2.100, "2M": 2.140, "3M": 2.180, "6M": 2.220, "9M": 2.250,
        "1Y": 2.280, "2Y": 2.320, "3Y": 2.380, "5Y": 2.480, "7Y": 2.580, "10Y": 2.680,
    },
}

PRESET_WORKBENCH_CONFIG: Dict[str, Dict[str, str]] = {
    "default": {
        "curve_a": "SGD-OIS",
        "curve_b": "USD-OIS",
        "fly_curve": "SGD-OIS",
        "fly_t1": "2Y",
        "fly_t2": "5Y",
        "fly_t3": "10Y",
        "leg1_action": "RECEIVE",
        "leg1_curve": "SGD-OIS",
        "leg1_tenor": "5Y",
        "leg2_action": "PAY",
        "leg2_curve": "USD-OIS",
        "leg2_tenor": "5Y",
    },
    "g10": {
        "curve_a": "SGD-OIS",
        "curve_b": "EUR-OIS",
        "fly_curve": "USD-OIS",
        "fly_t1": "2Y",
        "fly_t2": "5Y",
        "fly_t3": "10Y",
        "leg1_action": "RECEIVE",
        "leg1_curve": "SGD-OIS",
        "leg1_tenor": "10Y",
        "leg2_action": "PAY",
        "leg2_curve": "EUR-OIS",
        "leg2_tenor": "10Y",
    },
    "asia_em": {
        "curve_a": "SGD-OIS",
        "curve_b": "MYR-OFFSHORE",
        "fly_curve": "MYR-OFFSHORE",
        "fly_t1": "1Y",
        "fly_t2": "3Y",
        "fly_t3": "7Y",
        "leg1_action": "PAY",
        "leg1_curve": "SGD-OIS",
        "leg1_tenor": "3Y",
        "leg2_action": "RECEIVE",
        "leg2_curve": "MYR-OFFSHORE",
        "leg2_tenor": "3Y",
    },
}


# Standard Tenor to QuantLib Period Mapping
TENOR_PERIOD_MAP: Dict[str, ql.Period] = {
    "ON": ql.Period(1, ql.Days),
    "1W": ql.Period(1, ql.Weeks),
    "2W": ql.Period(2, ql.Weeks),
    "1M": ql.Period(1, ql.Months),
    "2M": ql.Period(2, ql.Months),
    "3M": ql.Period(3, ql.Months),
    "6M": ql.Period(6, ql.Months),
    "9M": ql.Period(9, ql.Months),
    "12M": ql.Period(1, ql.Years),
    "1Y": ql.Period(1, ql.Years),
    "18M": ql.Period(18, ql.Months),
    "2Y": ql.Period(2, ql.Years),
    "3Y": ql.Period(3, ql.Years),
    "4Y": ql.Period(4, ql.Years),
    "5Y": ql.Period(5, ql.Years),
    "7Y": ql.Period(7, ql.Years),
    "10Y": ql.Period(10, ql.Years),
    "12Y": ql.Period(12, ql.Years),
    "15Y": ql.Period(15, ql.Years),
    "20Y": ql.Period(20, ql.Years),
    "25Y": ql.Period(25, ql.Years),
    "30Y": ql.Period(30, ql.Years),
}

TENOR_ORDER = ["ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y", "12M", "18M", "2Y", "3Y", "4Y", "5Y", "7Y", "10Y", "12Y", "15Y", "20Y", "25Y", "30Y"]


def _tenor_rank(tenor: str) -> int:
    t_clean = tenor.strip().upper()
    if t_clean in TENOR_PERIOD_MAP:
        p = TENOR_PERIOD_MAP[t_clean]
        units = p.units()
        if units == ql.Days:
            return p.length()
        elif units == ql.Weeks:
            return p.length() * 7
        elif units == ql.Months:
            return p.length() * 30
        elif units == ql.Years:
            return p.length() * 365
    return 99999


class SingaporeRatesEngine:
    """Quantitative analytics engine for Singapore interest rates and S$NEER basket."""

    @classmethod
    def get_latest_sora_curve(
        cls,
        as_of_date: Optional[date] = None,
        allow_static_fallback: bool = False,
    ) -> Tuple[date, Dict[str, float]]:
        """Fetch latest SORA OIS curve strictly from canonical ``curve_objects`` in MariaDB.

        Fails closed with ``ValueError(DataStatus.UNAVAILABLE)`` when no canonical curve
        is available unless ``allow_static_fallback=True`` is explicitly requested.
        """
        last_exc: Optional[Exception] = None
        try:
            q = "SELECT as_of_date, tenor_rates FROM curve_objects WHERE curve_key = 'SGD-OIS'"
            params: Dict[str, Any] = {}
            if as_of_date:
                q += " AND as_of_date <= :as_of"
                params["as_of"] = as_of_date
            q += " ORDER BY as_of_date DESC LIMIT 1"

            with dao.canonical_connection() as conn:
                res = conn.execute(text(q), params).fetchone()
                if res:
                    actual_date = res[0]
                    rates_json = res[1]
                    tenors = json.loads(rates_json) if isinstance(rates_json, str) else rates_json
                    parsed_tenors = {k.strip().upper(): float(v) for k, v in tenors.items()}
                    if parsed_tenors:
                        return actual_date, parsed_tenors
        except Exception as exc:
            last_exc = exc
            logger.warning("Database SGD-OIS curve lookup failed: %s", exc)

        if allow_static_fallback:
            fallback_date = as_of_date or date.today()
            return fallback_date, dict(DEFAULT_CURVE_FALLBACKS["SGD-OIS"])
        detail = f" ({last_exc})" if last_exc is not None else ""
        raise ValueError(
            f"DataStatus.{DataStatus.UNAVAILABLE.value}: SGD-OIS curve unavailable in curve_objects{detail}"
        )

    @classmethod
    def build_quantlib_curve(
        cls,
        tenor_rates: Dict[str, float],
        as_of_date: date,
        day_counter: Optional[ql.DayCounter] = None,
        calendar: Optional[ql.Calendar] = None,
    ) -> ql.YieldTermStructureHandle:
        """Construct QuantLib ZeroCurve with log-linear discount factor interpolation."""
        dc = day_counter or ql.Actual365Fixed()
        cal = calendar or ql.Singapore()
        from src.pricing.common.ql_context import ql_eval_context

        with ql_eval_context(as_of_date) as ql_date:
            # Sort tenors by maturity
            sorted_items = sorted(tenor_rates.items(), key=lambda x: _tenor_rank(x[0]))

            curve_dates = [ql_date]
            zero_rates = [0.0]

            for tenor_str, rate_val in sorted_items:
                t_upper = tenor_str.upper()
                if t_upper in TENOR_PERIOD_MAP:
                    period = TENOR_PERIOD_MAP[t_upper]
                    mat_date = cal.advance(ql_date, period)
                    if mat_date > curve_dates[-1]:
                        curve_dates.append(mat_date)
                        zero_rates.append(rate_val / 100.0)  # Convert % to decimal

            if len(curve_dates) < 2:
                raise ValueError("Insufficient tenor points to construct zero curve")

            zero_rates[0] = zero_rates[1]  # Anchor spot date

            curve = ql.ZeroCurve(
                curve_dates,
                zero_rates,
                dc,
                cal,
                ql.Linear(),
                ql.Continuous,
                ql.Annual
            )
            curve.enableExtrapolation()
            return ql.YieldTermStructureHandle(curve)

    @classmethod
    def compute_forward_slice(
        cls,
        curve: ql.YieldTermStructure,
        start_tenor: str,
        end_tenor: str,
        as_of_date: date,
        day_counter: Optional[ql.DayCounter] = None,
        calendar: Optional[ql.Calendar] = None,
    ) -> float:
        """Calculate annualized forward-forward rate f(T1, T2) using QuantLib."""
        rank1 = _tenor_rank(start_tenor)
        rank2 = _tenor_rank(end_tenor)
        if rank1 >= rank2:
            raise ValueError(f"Start tenor must precede end tenor: {start_tenor} vs {end_tenor}")

        dc = day_counter or ql.Actual365Fixed()
        cal = calendar or ql.Singapore()
        ql_date = ql.Date(as_of_date.day, as_of_date.month, as_of_date.year)

        p1 = TENOR_PERIOD_MAP[start_tenor.upper()]
        p2 = TENOR_PERIOD_MAP[end_tenor.upper()]
        
        d1 = cal.advance(ql_date, p1)
        d2 = cal.advance(ql_date, p2)
        
        df1 = curve.discount(d1)
        df2 = curve.discount(d2)
        
        if df1 <= 0.0 or df2 <= 0.0:
            raise ValueError(f"Non-positive discount factor encountered: df1={df1}, df2={df2}")
            
        tau = dc.yearFraction(d1, d2)
        if tau <= 0.0:
            raise ValueError("Zero or negative day count fraction between dates")
            
        # Annualized discrete compounded forward rate
        fwd_rate = (df1 / df2 - 1.0) / tau
        return float(fwd_rate)

    @classmethod
    def get_curve_by_key(
        cls,
        curve_key: str,
        as_of_date: Optional[date] = None,
        allow_static_fallback: bool = False,
    ) -> Optional[Dict[str, float]]:
        """Fetch curve tenor rates by ``curve_key`` from canonical ``curve_objects`` (fail-closed)."""
        try:
            q = "SELECT tenor_rates FROM curve_objects WHERE curve_key = :k"
            params: Dict[str, Any] = {"k": curve_key}
            if as_of_date:
                q += " AND as_of_date <= :as_of"
                params["as_of"] = as_of_date
            q += " ORDER BY as_of_date DESC LIMIT 1"
            with dao.canonical_connection() as conn:
                res = conn.execute(text(q), params).fetchone()
                if res:
                    rates_json = res[0]
                    tenors = json.loads(rates_json) if isinstance(rates_json, str) else rates_json
                    return {k.strip().upper(): float(v) for k, v in tenors.items()}
        except Exception as e:
            logger.debug("Error fetching curve %s from DB: %s", curve_key, e)
        if allow_static_fallback and curve_key in DEFAULT_CURVE_FALLBACKS:
            return dict(DEFAULT_CURVE_FALLBACKS[curve_key])
        return None

    @classmethod
    def _normalize_weights(cls, weights: Dict[str, float]) -> Dict[str, float]:
        """Normalize active constituent weights to sum exactly to 1.0."""
        valid_w = {k.upper(): float(v) for k, v in weights.items() if float(v) > 0}
        total = sum(valid_w.values())
        if total <= 0:
            raise ValueError("Total basket weight must be strictly positive")
        return {k: v / total for k, v in valid_w.items()}

    @classmethod
    def _load_usdsgd_fx_forwards(
        cls,
        as_of_date: Optional[date] = None,
        sora_curve: Optional[ql.YieldTermStructure] = None,
        usd_curve: Optional[ql.YieldTermStructure] = None,
    ) -> Dict[str, Any]:
        """
        Query DAO for USDSGD Spot and FX Forward points/outrights (SGD1M..12M Curncy / USDSGD Curncy)
        to compute CIP-implied SGD yields and USD/SGD XCCY basis across forward slices.
        """
        end_dt = as_of_date or date.today()
        start_dt = end_dt - datetime.timedelta(days=60)
        fx_tickers = (
            "USDSGD Curncy",
            "SGD1M Curncy",
            "SGD2M Curncy",
            "SGD3M Curncy",
            "SGD6M Curncy",
            "SGD9M Curncy",
            "SGD12M Curncy",
            "USOSFRA Curncy",
            "USOSFRB Curncy",
            "USOSFRC Curncy",
            "USOSFRF Curncy",
            "USOSFR1 Curncy",
        )
        latest_vals: Dict[str, float] = {}
        try:
            if hasattr(dao, "market"):
                from src.data.access.live_helpers import load_live_history
                res_m = load_live_history(
                    dao,
                    symbols=fx_tickers,
                    start=start_dt,
                    end=end_dt,
                    fields=("close_price",),
                    allow_ingest=False,
                )
                frame = res_m.require_usable() if hasattr(res_m, "require_usable") else getattr(res_m, "data", res_m)
                if isinstance(frame, pd.DataFrame) and not frame.empty:
                    if {"symbol", "close_price"}.issubset(frame.columns):
                        work = frame.dropna(subset=["close_price"]).sort_values("trade_date") if "trade_date" in frame.columns else frame.dropna(subset=["close_price"])
                        for sym, grp in work.groupby("symbol"):
                            s = pd.to_numeric(grp["close_price"], errors="coerce").dropna()
                            if not s.empty:
                                latest_vals[str(sym)] = float(s.iloc[-1])
                    else:
                        for col in frame.columns:
                            s = pd.to_numeric(frame[col], errors="coerce").dropna()
                            if not s.empty:
                                latest_vals[str(col)] = float(s.iloc[-1])
        except Exception as exc:
            logger.debug("USDSGD FX forward DAO lookup degraded: %s", exc)

        raw_spot = latest_vals.get("USDSGD Curncy")
        spot = float(raw_spot) if (raw_spot is not None and float(raw_spot) > 0.0) else None

        tenor_to_ticker = {
            "1M": ("SGD1M Curncy", 30.0, "USOSFRA Curncy"),
            "2M": ("SGD2M Curncy", 60.0, "USOSFRB Curncy"),
            "3M": ("SGD3M Curncy", 91.0, "USOSFRC Curncy"),
            "6M": ("SGD6M Curncy", 182.0, "USOSFRF Curncy"),
            "9M": ("SGD9M Curncy", 273.0, None),
            "12M": ("SGD12M Curncy", 365.0, "USOSFR1 Curncy"),
            "1Y": ("SGD12M Curncy", 365.0, "USOSFR1 Curncy"),
        }
        has_live_fx = spot is not None and any(t[0] in latest_vals for t in tenor_to_ticker.values())

        slice_basis_bps: Dict[str, float] = {}
        slice_implied_sgd_pct: Dict[str, float] = {}
        if has_live_fx and sora_curve is not None and (usd_curve is not None or any(t[2] in latest_vals for t in tenor_to_ticker.values() if t[2])):
            # Compute CIP discount factors at 1M, 2M, 3M, 6M, 12M using matched-date SOFR OIS when available
            ql_date = ql.Date(end_dt.day, end_dt.month, end_dt.year)
            cal = ql.Singapore()
            d_fx_sgd: Dict[str, float] = {}
            days_by_tenor: Dict[str, float] = {}
            for t_key, (tkr, days_val, sofr_tkr) in tenor_to_ticker.items():
                if tkr in latest_vals:
                    raw_val = latest_vals[tkr]
                    # Convert forward points (pips = 1e-4) or outright to forward FX rate
                    fwd_fx = raw_val if abs(raw_val - spot) < 0.25 else (spot + raw_val / 10000.0)
                    if fwd_fx <= 0:
                        continue
                    if sofr_tkr and sofr_tkr in latest_vals and np.isfinite(latest_vals[sofr_tkr]):
                        r_usd = float(latest_vals[sofr_tkr]) / 100.0
                        d_usd_t = 1.0 / (1.0 + r_usd * (days_val / 360.0))
                        days_by_tenor[t_key] = days_val
                    elif usd_curve is not None:
                        mat_d = cal.advance(ql_date, TENOR_PERIOD_MAP[t_key])
                        d_usd_t = float(usd_curve.discount(mat_d))
                        days_by_tenor[t_key] = float(mat_d - ql_date)
                    else:
                        continue
                    # CIP: DF_SGD(T) = DF_USD(T) * (Spot / Fwd) for USDSGD (SGD per USD)
                    d_fx_sgd[t_key] = d_usd_t * (spot / fwd_fx)

            dc_sgd = ql.Actual365Fixed()
            for t1, t2, label in FORWARD_SLICES:
                if t1 in d_fx_sgd and t2 in d_fx_sgd and d_fx_sgd[t2] > 0:
                    dt_days = days_by_tenor.get(t2, 0.0) - days_by_tenor.get(t1, 0.0)
                    if dt_days <= 0:
                        d1 = cal.advance(ql_date, TENOR_PERIOD_MAP[t1])
                        d2 = cal.advance(ql_date, TENOR_PERIOD_MAP[t2])
                        tau = dc_sgd.yearFraction(d1, d2)
                    else:
                        tau = dt_days / 365.0
                    if tau > 0:
                        fx_imp_pct = (d_fx_sgd[t1] / d_fx_sgd[t2] - 1.0) / tau * 100.0
                        sora_pct = cls.compute_forward_slice(sora_curve, t1, t2, end_dt, dc_sgd, cal) * 100.0
                        slice_implied_sgd_pct[label] = round(float(fx_imp_pct), 3)
                        slice_basis_bps[label] = round((fx_imp_pct - sora_pct) * 100.0, 1)

        return {
            "has_live_fx": has_live_fx,
            "spot": spot,
            "slice_basis_bps": slice_basis_bps,
            "slice_implied_sgd_pct": slice_implied_sgd_pct,
        }

    @classmethod
    def compute_piecewise_comparison(
        cls,
        as_of_date: Optional[date] = None,
        yield_mode: str = "swaps",
        custom_weights: Optional[Dict[str, float]] = None,
    ) -> pd.DataFrame:
        """
        Compute piecewise forward slices comparing SORA vs S$NEER basket yields.

        Respects `yield_mode`:
        - 'swaps': Component local OIS/IRS swap curves
        - 'implied_xccy': FX-Swap / Cross-Currency Basis adjusted implied yields
        - 'bonds': Sovereign Bills / SGS & partner Government Bond curves
        """
        mode = (yield_mode or "swaps").strip().lower()
        actual_date, sora_tenors = cls.get_latest_sora_curve(as_of_date)
        sora_handle = cls.build_quantlib_curve(sora_tenors, actual_date, ql.Actual365Fixed(), ql.Singapore())
        sora_curve = sora_handle.currentLink()

        weights = cls._normalize_weights(custom_weights or SGD_NEER_WEIGHTS)
        
        # Build component curves for active partners
        partner_curves: Dict[str, ql.YieldTermStructure] = {}
        for ccy in weights.keys():
            if ccy == "SGD":
                partner_curves[ccy] = sora_curve
                continue
            curve_spec = CURRENCY_CURVE_MAP.get(ccy)
            if curve_spec:
                ckey, dc, cal = curve_spec
                # Prefer canonical USD_SOFR_OIS when USD-OIS on as_of_date lags SOFR
                rates = (
                    (cls.get_curve_by_key("USD_SOFR_OIS", actual_date) or cls.get_curve_by_key(ckey, actual_date))
                    if ccy == "USD"
                    else cls.get_curve_by_key(ckey, actual_date)
                )
                if rates:
                    try:
                        h = cls.build_quantlib_curve(rates, actual_date, dc, cal)
                        partner_curves[ccy] = h.currentLink()
                    except Exception as e:
                        logger.debug("Failed building curve for %s: %s", ccy, e)
        
        # Re-normalize if any constituents failed curve construction
        active_weights = {c: w for c, w in weights.items() if c in partner_curves}
        if not active_weights:
            active_weights = {"USD": 1.0}
        else:
            tot = sum(active_weights.values())
            active_weights = {c: w / tot for c, w in active_weights.items()}

        # Build canonical SGD-OFFSHORE (FX-implied / offshore SGD curve across 1M..30Y) if present
        offshore_sgd_curve: Optional[ql.YieldTermStructure] = None
        offshore_rates = cls.get_curve_by_key("SGD-OFFSHORE", actual_date)
        if offshore_rates:
            try:
                offshore_sgd_curve = cls.build_quantlib_curve(
                    offshore_rates, actual_date, ql.Actual365Fixed(), ql.Singapore()
                ).currentLink()
            except Exception as exc:
                logger.debug("Failed building SGD-OFFSHORE curve: %s", exc)

        usd_curve = partner_curves.get("USD")
        fx_info = cls._load_usdsgd_fx_forwards(as_of_date or actual_date, sora_curve=sora_curve, usd_curve=usd_curve)
        dao_slice_basis = fx_info.get("slice_basis_bps", {})
        dao_slice_implied_sgd = fx_info.get("slice_implied_sgd_pct", {})

        rows = []
        for t1, t2, label in FORWARD_SLICES:
            # 1. Base SORA forward slice
            try:
                sora_slice = cls.compute_forward_slice(sora_curve, t1, t2, actual_date, ql.Actual365Fixed(), ql.Singapore())
                sora_pct = sora_slice * 100.0
            except Exception:
                sora_pct = np.nan

            # 2. Base Basket forward slice
            basket_pct = 0.0
            contribs: List[Tuple[str, float]] = []
            for ccy, w in active_weights.items():
                c_curve = partner_curves.get(ccy)
                if c_curve:
                    try:
                        c_slice = cls.compute_forward_slice(c_curve, t1, t2, actual_date)
                        c_pct = c_slice * 100.0
                        if mode == "bonds":
                            c_pct += SOVEREIGN_BOND_SPREAD_PCT.get(ccy, {}).get(label, 0.15)
                        basket_pct += w * c_pct
                        contribs.append((ccy, w * c_pct))
                    except Exception:
                        pass

            # 3. Implied SGD forward slice & USD/SGD XCCY Basis:
            #    Priority 1: Live CIP from USDSGD FX forward points + USD SOFR OIS (<= 1Y front end)
            #    Priority 2: Canonical SGD-OFFSHORE FX-implied curve from curve_objects (full 1M..10Y term structure)
            #    Priority 3: SORA + CIP proxy fallback
            usd_fwd = next((c_val / active_weights.get("USD", 1.0) for c, c_val in contribs if c == "USD"), sora_pct + 0.5)
            implied_sgd_pct = np.nan
            implied_sgd_source = "CIP Proxy"
            if label in dao_slice_implied_sgd and np.isfinite(dao_slice_implied_sgd[label]):
                implied_sgd_pct = float(dao_slice_implied_sgd[label])
                implied_sgd_source = "FX Swap CIP"
                xccy_basis_bps = (implied_sgd_pct - sora_pct) * 100.0 if not np.isnan(sora_pct) else float(dao_slice_basis.get(label, 0.0))
            elif offshore_sgd_curve is not None:
                try:
                    implied_sgd_pct = cls.compute_forward_slice(
                        offshore_sgd_curve, t1, t2, actual_date, ql.Actual365Fixed(), ql.Singapore()
                    ) * 100.0
                    implied_sgd_source = "SGD-OFFSHORE"
                    xccy_basis_bps = (implied_sgd_pct - sora_pct) * 100.0 if not np.isnan(sora_pct) else 0.0
                except Exception:
                    xccy_basis_bps = (sora_pct - usd_fwd) * 100.0 * 0.25 - 10.0
                    implied_sgd_pct = sora_pct + (xccy_basis_bps / 100.0) if not np.isnan(sora_pct) else np.nan
            else:
                xccy_basis_bps = (sora_pct - usd_fwd) * 100.0 * 0.25 - 10.0
                implied_sgd_pct = sora_pct + (xccy_basis_bps / 100.0) if not np.isnan(sora_pct) else np.nan

            # Apply yield_mode adjustments to SORA and Basket yields
            sora_display_pct = sora_pct
            if mode == "implied_xccy" and not np.isnan(implied_sgd_pct):
                # Implied FX XCCY mode: active SGD leg uses FX-swap implied SGD rate
                sora_display_pct = implied_sgd_pct
                basket_pct = basket_pct - 0.35 * (xccy_basis_bps / 100.0)
            elif mode == "bonds" and not np.isnan(sora_display_pct):
                # Sovereign Bills/Bonds mode: apply SGS / MAS Bill term spread over SORA OIS
                sora_display_pct = sora_display_pct + SOVEREIGN_BOND_SPOND_ADJ(label)

            # Sort top contributors
            contribs.sort(key=lambda x: x[1], reverse=True)
            top_drivers = ", ".join([f"{c} ({c_val:.2f}%)" for c, c_val in contribs[:3]])

            # 4. Spread (Basket - SORA in bps)
            spread_bps = (basket_pct - sora_display_pct) * 100.0 if not np.isnan(sora_display_pct) else np.nan
            basket_xccy_basis_bps = -spread_bps * 0.35 - 8.0 if not np.isnan(spread_bps) else -8.0

            rows.append({
                "slice_label": label,
                "start_tenor": t1,
                "end_tenor": t2,
                "yield_mode": mode,
                "sora_yield_pct": round(float(sora_display_pct), 3) if np.isfinite(sora_display_pct) else np.nan,
                "implied_sgd_yield_pct": round(float(implied_sgd_pct), 3) if np.isfinite(implied_sgd_pct) else np.nan,
                "implied_sgd_source": implied_sgd_source,
                "basket_yield_pct": round(float(basket_pct), 3),
                "spread_bps": round(float(spread_bps), 1) if np.isfinite(spread_bps) else np.nan,
                "usd_sgd_xccy_basis_bps": round(float(xccy_basis_bps), 1) if np.isfinite(xccy_basis_bps) else np.nan,
                "basket_xccy_basis_bps": round(float(basket_xccy_basis_bps), 1) if np.isfinite(basket_xccy_basis_bps) else np.nan,
                "top_drivers": top_drivers,
            })

        return pd.DataFrame(rows)

    @classmethod
    def compute_sgd_liquidity_gauge(cls, as_of_date: Optional[date] = None) -> Dict[str, Any]:
        """Compute SGD liquidity stress score strictly from live canonical curves & FX forwards.

        Zero-Mock compliant: unsubscribed cash/auction feeds (FX swap roll wall, MAS bill
        auction pipeline, MAS bill vs SGS spread) are explicitly reported as ``UNAVAILABLE``
        rather than filled with fabricated constants, and composite Z is renormalized strictly
        across observed live factors.
        """
        actual_date, sora_tenors = cls.get_latest_sora_curve(as_of_date)

        prev_tenors: Optional[Dict[str, float]] = None
        try:
            q_prev = (
                "SELECT tenor_rates FROM curve_objects "
                "WHERE curve_key = 'SGD-OIS' AND as_of_date < :d "
                "ORDER BY as_of_date DESC LIMIT 1"
            )
            with dao.canonical_connection() as conn:
                prow = conn.execute(text(q_prev), {"d": actual_date}).fetchone()
                if prow:
                    raw_p = json.loads(prow[0]) if isinstance(prow[0], str) else prow[0]
                    prev_tenors = {k.strip().upper(): float(v) for k, v in raw_p.items()}
        except Exception as exc:
            logger.debug("Prior SGD-OIS snapshot lookup failed: %s", exc)

        active_z: List[Tuple[float, float]] = []  # (weight, z)
        prev_z: List[Tuple[float, float]] = []
        unavailable_feeds: List[str] = []

        # 1. Front Spread: ON vs 1M (or 1W/1M vs 3M if ON unavailable)
        m1_rate = sora_tenors.get("1M")
        front_key = "ON" if "ON" in sora_tenors else ("1W" if "1W" in sora_tenors else None)
        on_rate = sora_tenors.get("ON", sora_tenors.get("1W", m1_rate))
        if front_key is not None and m1_rate is not None:
            front_spread_bps = (sora_tenors[front_key] - m1_rate) * 100.0
            z1 = float(np.clip((front_spread_bps - (-5.0)) / 6.0, -3.0, 3.0))
            active_z.append((0.35, z1))
            f1_val = f"{front_spread_bps:+.1f} bps"
            if prev_tenors and front_key in prev_tenors and "1M" in prev_tenors:
                p_fs = (prev_tenors[front_key] - prev_tenors["1M"]) * 100.0
                f1_delta = f"{front_spread_bps - p_fs:+.1f} bps"
                prev_z.append((0.35, float(np.clip((p_fs - (-5.0)) / 6.0, -3.0, 3.0))))
            else:
                f1_delta = "N/A"
        elif m1_rate is not None and "3M" in sora_tenors:
            front_spread_bps = (m1_rate - sora_tenors["3M"]) * 100.0
            z1 = float(np.clip((front_spread_bps - (-5.0)) / 8.0, -3.0, 3.0))
            active_z.append((0.35, z1))
            f1_val = f"{front_spread_bps:+.1f} bps"
            if prev_tenors and "1M" in prev_tenors and "3M" in prev_tenors:
                p_fs = (prev_tenors["1M"] - prev_tenors["3M"]) * 100.0
                f1_delta = f"{front_spread_bps - p_fs:+.1f} bps"
                prev_z.append((0.35, float(np.clip((p_fs - (-5.0)) / 8.0, -3.0, 3.0))))
            else:
                f1_delta = "N/A"
        else:
            z1 = None
            f1_val = "N/A"
            f1_delta = "Feed UNAVAILABLE"
            unavailable_feeds.append("front_spread")

        # 2. Live 1M FX Swap CIP basis from canonical USDSGD forwards + USD SOFR OIS
        cip_basis_bps: Optional[float] = None
        try:
            usd_tenors = (
                cls.get_curve_by_key("USD_SOFR_OIS", actual_date)
                or cls.get_curve_by_key("USD-OIS", actual_date)
                or cls.get_curve_by_key("USD-IRS", actual_date)
            )
            if usd_tenors and sora_tenors:
                sh = cls.build_quantlib_curve(sora_tenors, actual_date, ql.Actual365Fixed(), ql.Singapore()).currentLink()
                uh = cls.build_quantlib_curve(usd_tenors, actual_date, ql.Actual360(), ql.UnitedStates(ql.UnitedStates.FederalReserve)).currentLink()
                fx_info = cls._load_usdsgd_fx_forwards(actual_date, sora_curve=sh, usd_curve=uh)
                s_map = fx_info.get("slice_basis_bps") or {}
                if "1m1m" in s_map and np.isfinite(s_map["1m1m"]):
                    cip_basis_bps = float(s_map["1m1m"])
        except Exception as exc:
            logger.debug("Live USDSGD 1M CIP basis lookup unavailable: %s", exc)

        if cip_basis_bps is not None:
            z2: Optional[float] = float(np.clip((cip_basis_bps - (-7.0)) / 5.0, -3.0, 3.0))
            active_z.append((0.30, z2))
            f2_val = f"{cip_basis_bps:+.1f} bps"
            f2_delta = "Live CIP"
        else:
            z2 = None
            f2_val = "N/A"
            f2_delta = "Feed UNAVAILABLE"
            unavailable_feeds.append("usdsgd_cip_basis")

        # 3 & 4 & 6. Unsubscribed dealer roll-wall / MAS auction pipeline / MAS bill spread
        fx_swap_roll_wall: List[Dict[str, Any]] = []
        mas_bill_pipeline: List[Dict[str, Any]] = []
        unavailable_feeds.extend(["fx_swap_roll_wall", "mas_bill_pipeline", "mas_bill_sgs_spread"])

        # 5. Live SORA Term Slope: 2Y - 1M
        y2_rate = sora_tenors.get("2Y")
        if y2_rate is not None and m1_rate is not None:
            slope_bps = (y2_rate - m1_rate) * 100.0
            z5: Optional[float] = float(np.clip(-(slope_bps - 55.0) / 25.0, -3.0, 3.0))
            active_z.append((0.35, z5))
            f5_val = f"{slope_bps:+.1f} bps"
            if prev_tenors and "2Y" in prev_tenors and "1M" in prev_tenors:
                p_sl = (prev_tenors["2Y"] - prev_tenors["1M"]) * 100.0
                f5_delta = f"{slope_bps - p_sl:+.1f} bps"
                prev_z.append((0.35, float(np.clip(-(p_sl - 55.0) / 25.0, -3.0, 3.0))))
            else:
                f5_delta = "N/A"
        else:
            z5 = None
            f5_val = "N/A"
            f5_delta = "Feed UNAVAILABLE"
            unavailable_feeds.append("sora_slope_2y_1m")

        if active_z:
            tot_w = sum(w for w, _ in active_z)
            composite_z = round(sum(w * z for w, z in active_z) / tot_w, 2)
        else:
            composite_z = 0.0

        if prev_z:
            p_tot_w = sum(w for w, _ in prev_z)
            prev_comp = sum(w * z for w, z in prev_z) / p_tot_w
            delta_1d_z = round(float(composite_z - prev_comp), 2)
            delta_1d_text = (
                f"Δ1D: {delta_1d_z:+.2f}σ (Loosening)"
                if delta_1d_z < 0
                else (f"Δ1D: {delta_1d_z:+.2f}σ (Tightening)" if delta_1d_z > 0 else "Δ1D: +0.00σ (Flat)")
            )
        else:
            delta_1d_z = 0.0
            delta_1d_text = "Δ1D: N/A (prior obs unavailable)"

        if not active_z:
            regime, badge_color, regime_label = "UNAVAILABLE", "secondary", "Data Unavailable"
            data_status = DataStatus.UNAVAILABLE.value
        else:
            data_status = DataStatus.DEGRADED.value if unavailable_feeds else DataStatus.VALID.value
            if composite_z < -1.0:
                regime, badge_color, regime_label = "AMPLE", "success", "Ample Liquidity"
            elif composite_z <= 0.5:
                regime, badge_color, regime_label = "NEUTRAL", "primary", "Neutral / Balanced"
            elif composite_z <= 1.5:
                regime, badge_color, regime_label = "TIGHTENING", "warning", "Mild Tightening"
            else:
                regime, badge_color, regime_label = "ACUTE_STRESS", "danger", "Acute Funding Stress"

        front_label = "Front Spread (ON - 1M)" if front_key == "ON" else (
            "Front Spread (1W - 1M)" if front_key == "1W" else "Front Spread (1M - 3M)"
        )
        factors = [
            {"factor": front_label, "current_val": f1_val, "z_score": round(z1, 2) if z1 is not None else None, "delta_1d": f1_delta, "weight": "Live"},
            {"factor": "1M FX Swap CIP Basis", "current_val": f2_val, "z_score": round(z2, 2) if z2 is not None else None, "delta_1d": f2_delta, "weight": "Live" if z2 is not None else "N/A"},
            {"factor": "FX Swap Roll Wall (14D)", "current_val": "N/A", "z_score": None, "delta_1d": "Feed UNAVAILABLE", "weight": "N/A"},
            {"factor": "MAS Bill Net Drainage", "current_val": "N/A", "z_score": None, "delta_1d": "Feed UNAVAILABLE", "weight": "N/A"},
            {"factor": "SORA Slope (2Y - 1M)", "current_val": f5_val, "z_score": round(z5, 2) if z5 is not None else None, "delta_1d": f5_delta, "weight": "Live"},
            {"factor": "MAS Bill vs SGS Spread", "current_val": "N/A", "z_score": None, "delta_1d": "Feed UNAVAILABLE", "weight": "N/A"},
        ]

        sora_1y = sora_tenors.get("1Y", sora_tenors.get("12M"))
        return {
            "as_of_date": str(actual_date),
            "data_status": data_status,
            "unavailable_feeds": unavailable_feeds,
            "sora_on_pct": round(float(on_rate), 3) if on_rate is not None else None,
            "sora_1y_pct": round(float(sora_1y), 3) if sora_1y is not None else None,
            "composite_z": composite_z,
            "regime": regime,
            "regime_label": regime_label,
            "badge_color": badge_color,
            "delta_1d": delta_1d_z,
            "delta_1d_text": delta_1d_text,
            "factors": factors,
            "fx_swap_roll_wall": fx_swap_roll_wall,
            "mas_bill_pipeline": mas_bill_pipeline,
        }

    @classmethod
    def compute_sora_compounded_rates(
        cls,
        as_of_date: Optional[date] = None,
        duration_days_list: Optional[List[int]] = None,
    ) -> pd.DataFrame:
        """
        Compute official MAS compounded SORA rates across various compounding durations.
        Standard durations: 7D, 14D, 30D (1M), 60D (2M), 90D (3M), 180D (6M), 270D (9M), 365D (1Y).
        Formula (MAS ISDA standard convention):
          Compounded SORA = [ (1/P(t, t+D) - 1) * (365 / D) ]
        Derived from the zero discount factor curve P(t, t+D) = exp(-r * D / 365).
        """
        actual_date, sora_tenors = cls.get_latest_sora_curve(as_of_date)
        sora_handle = cls.build_quantlib_curve(sora_tenors, actual_date, ql.Actual365Fixed(), ql.Singapore())
        curve = sora_handle.currentLink()

        dc = ql.Actual365Fixed()
        cal = ql.Singapore()
        ql_date = ql.Date(actual_date.day, actual_date.month, actual_date.year)

        target_durations = duration_days_list or [7, 14, 30, 60, 90, 180, 270, 365]

        rows = []
        for days in target_durations:
            mat_date = cal.adjust(ql_date + ql.Period(days, ql.Days), ql.ModifiedFollowing)
            tau = dc.yearFraction(ql_date, mat_date)
            df = curve.discount(mat_date)
            if df > 0 and tau > 0:
                compounded_rate = (1.0 / df - 1.0) / tau * 100.0
            else:
                compounded_rate = np.nan

            if days < 30:
                label = f"{days}D"
            elif days < 365:
                label = f"{round(days / 30)}M ({days}D)"
            else:
                label = f"{round(days / 365)}Y ({days}D)"

            rows.append({
                "duration_days": days,
                "duration_label": label,
                "compounded_rate_pct": round(compounded_rate, 4),
                "discount_factor": round(df, 6),
                "effective_date": str(actual_date),
                "maturity_date": f"{mat_date.year()}-{mat_date.month():02d}-{mat_date.dayOfMonth():02d}",
            })

        return pd.DataFrame(rows)

    @classmethod
    def get_available_curve_keys(cls) -> List[str]:
        """Fetch all available curve keys from the database."""
        try:
            q = "SELECT DISTINCT curve_key FROM curve_objects ORDER BY curve_key"
            with dao.canonical_connection() as conn:
                rows = conn.execute(text(q)).fetchall()
                keys = [r[0] for r in rows if r[0]]
                if keys:
                    return keys
        except Exception as e:
            logger.debug("Error fetching curve keys: %s", e)
        return ["SGD-OIS", "USD-OIS", "EUR-OIS", "MYR-OFFSHORE", "JPY-OIS", "GBP-OIS"]

    @classmethod
    def compare_arbitrary_curves(
        cls,
        curve_a_key: str,
        curve_b_key: str,
        as_of_date: Optional[date] = None,
    ) -> pd.DataFrame:
        """
        Compare any two curves across shared or unified tenors.
        Returns a DataFrame with Tenor, Curve A Rate, Curve B Rate, and Spread (bps).
        """
        actual_date, sora_tenors = cls.get_latest_sora_curve(as_of_date)
        
        rates_a = sora_tenors if curve_a_key == "SGD-OIS" else cls.get_curve_by_key(curve_a_key, actual_date)
        rates_b = sora_tenors if curve_b_key == "SGD-OIS" else cls.get_curve_by_key(curve_b_key, actual_date)

        if not rates_a:
            raise ValueError(f"Curve '{curve_a_key}' is not available in database.")
        if not rates_b:
            raise ValueError(f"Curve '{curve_b_key}' is not available in database.")

        # Common or union tenors sorted by rank
        all_tenors = sorted(list(set(rates_a.keys()) | set(rates_b.keys())), key=_tenor_rank)
        # Filter to reasonable standard liquid tenors
        liquid_tenors = [t for t in all_tenors if t in TENOR_PERIOD_MAP and _tenor_rank(t) <= 365 * 30]

        rows = []
        for t in liquid_tenors:
            ra = rates_a.get(t, np.nan)
            rb = rates_b.get(t, np.nan)
            spread_bps = (rb - ra) * 100.0 if not (np.isnan(ra) or np.isnan(rb)) else np.nan
            rows.append({
                "tenor": t,
                "curve_a_rate": round(ra, 4) if not np.isnan(ra) else None,
                "curve_b_rate": round(rb, 4) if not np.isnan(rb) else None,
                "spread_bps": round(spread_bps, 2) if not np.isnan(spread_bps) else None,
            })

        return pd.DataFrame(rows)

    @classmethod
    def compute_butterfly_curvature(
        cls,
        curve_key: str,
        wing1_tenor: str = "2Y",
        belly_tenor: str = "5Y",
        wing2_tenor: str = "10Y",
        as_of_date: Optional[date] = None,
    ) -> Dict[str, Any]:
        """
        Compute standard 50/50 and DV01-weighted butterfly curvature:
        Curvature = 2 * Belly - (Wing1 + Wing2).
        """
        actual_date, sora_tenors = cls.get_latest_sora_curve(as_of_date)
        rates = sora_tenors if curve_key == "SGD-OIS" else cls.get_curve_by_key(curve_key, actual_date)
        if not rates:
            raise ValueError(f"Curve '{curve_key}' not available.")

        r1 = rates.get(wing1_tenor.upper())
        r2 = rates.get(belly_tenor.upper())
        r3 = rates.get(wing2_tenor.upper())

        if r1 is None or r2 is None or r3 is None:
            raise ValueError(f"Missing tenors {wing1_tenor}, {belly_tenor}, or {wing2_tenor} on curve {curve_key}")

        # Standard curvature: 2 * r2 - (r1 + r3) in bps
        raw_fly_bps = (2.0 * r2 - (r1 + r3)) * 100.0
        
        # Duration approximate DV01 weights: (T3 - T2)/(T3 - T1) on Wing1, (T2 - T1)/(T3 - T1) on Wing2
        y1 = _tenor_rank(wing1_tenor) / 365.0
        y2 = _tenor_rank(belly_tenor) / 365.0
        y3 = _tenor_rank(wing2_tenor) / 365.0
        
        if y3 > y1:
            w1 = (y3 - y2) / (y3 - y1)
            w3 = (y2 - y1) / (y3 - y1)
            duration_fly_bps = (r2 - (w1 * r1 + w3 * r3)) * 100.0
        else:
            w1, w3 = 0.5, 0.5
            duration_fly_bps = raw_fly_bps / 2.0

        return {
            "curve_key": curve_key,
            "as_of_date": str(actual_date),
            "wing1": {"tenor": wing1_tenor, "rate_pct": round(r1, 4), "weight": round(w1, 3)},
            "belly": {"tenor": belly_tenor, "rate_pct": round(r2, 4), "weight": -1.0},
            "wing2": {"tenor": wing2_tenor, "rate_pct": round(r3, 4), "weight": round(w3, 3)},
            "equal_weighted_fly_bps": round(raw_fly_bps, 2),
            "duration_weighted_fly_bps": round(duration_fly_bps, 2),
            "roll_down_3m_bps": round(0.15 * (r2 - r1) * 100.0, 2),  # Estimated 3M roll-down
        }

    @classmethod
    def evaluate_trade_risk_reward(
        cls,
        leg1: Dict[str, Any],
        leg2: Optional[Dict[str, Any]] = None,
        target_bps: float = 20.0,
        stop_bps: float = 7.0,
        holding_months: int = 3,
    ) -> Dict[str, Any]:
        """
        Evaluate quantitative Risk/Reward profile for a staged single or multi-leg rates trade.
        """
        if stop_bps <= 0:
            raise ValueError("Stop loss in bps must be strictly positive.")
        if target_bps <= 0:
            raise ValueError("Target in bps must be strictly positive.")

        # Net DV01
        dv01_1 = leg1.get("dv01", 10000.0)
        action_1 = leg1.get("action", "RECEIVE").upper()
        sign_1 = 1.0 if action_1 == "RECEIVE" else -1.0

        net_dv01 = sign_1 * dv01_1
        trade_desc = f"{action_1} {leg1.get('tenor')} ({leg1.get('curve')})"

        if leg2:
            dv01_2 = leg2.get("dv01", 10000.0)
            action_2 = leg2.get("action", "PAY").upper()
            sign_2 = 1.0 if action_2 == "RECEIVE" else -1.0
            net_dv01 += sign_2 * dv01_2
            trade_desc += f" vs {action_2} {leg2.get('tenor')} ({leg2.get('curve')})"

        # Effective trading DV01 (dominant leg)
        benchmark_dv01 = dv01_1 if not leg2 else (dv01_1 + leg2.get("dv01", dv01_1)) / 2.0

        r1 = leg1.get("rate_pct", 2.0)
        r2 = leg2.get("rate_pct", 2.0) if leg2 else 0.0
        
        if leg2:
            if leg1.get("curve") == leg2.get("curve"):
                spread_diff = (r1 - r2) if action_1 == "RECEIVE" else (r2 - r1)
                carry_bps_per_month = spread_diff * (1.0 / 12.0) * 100.0
            else:
                carry_bps_per_month = 0.5 if action_1 == "RECEIVE" else -0.5
        else:
            carry_bps_per_month = (r1 - 1.475) * (1.0 / 12.0) * 100.0 if action_1 == "RECEIVE" else (1.475 - r1) * (1.0 / 12.0) * 100.0

        total_carry_bps = round(carry_bps_per_month * holding_months, 2)
        total_carry_dollars = round(total_carry_bps * benchmark_dv01, 2)

        # Expected Gain & Loss
        expected_gain_bps = max(0.1, target_bps + total_carry_bps)
        effective_loss_bps = max(0.1, stop_bps - total_carry_bps)

        gain_dollars = round(expected_gain_bps * benchmark_dv01, 2)
        max_loss_dollars = round(effective_loss_bps * benchmark_dv01, 2)
        
        risk_reward_ratio = round(expected_gain_bps / effective_loss_bps, 2)

        return {
            "trade_description": trade_desc,
            "benchmark_dv01": benchmark_dv01,
            "net_dv01": round(net_dv01, 2),
            "target_bps": target_bps,
            "stop_bps": stop_bps,
            "holding_months": holding_months,
            "total_carry_bps": total_carry_bps,
            "total_carry_dollars": total_carry_dollars,
            "expected_gain_dollars": gain_dollars,
            "max_loss_dollars": max_loss_dollars,
            "risk_reward_ratio": risk_reward_ratio,
            "r_r_label": f"{risk_reward_ratio:.2f} : 1",
        }


def SOVEREIGN_BOND_SPOND_ADJ(slice_label: str) -> float:
    """Return SGS / MAS Bill sovereign spread over SORA OIS (in % pts)."""
    return float(SOVEREIGN_BOND_SPREAD_PCT["SGD"].get(slice_label, 0.15))
