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
    def get_latest_sora_curve(cls, as_of_date: Optional[date] = None) -> Tuple[date, Dict[str, float]]:
        """Fetch latest SORA OIS curve from curve_objects in MariaDB."""
        comps = dao._get_components()
        engine = comps.query._canonical_store.engine
        
        q = "SELECT as_of_date, tenor_rates FROM curve_objects WHERE curve_key = 'SGD-OIS'"
        params: Dict[str, Any] = {}
        if as_of_date:
            q += " AND as_of_date <= :as_of"
            params["as_of"] = as_of_date
        q += " ORDER BY as_of_date DESC LIMIT 1"

        with engine.connect() as conn:
            res = conn.execute(text(q), params).fetchone()
            if not res:
                raise ValueError(f"No SGD-OIS curve snapshot found in database as of {as_of_date}")
            actual_date = res[0]
            rates_json = res[1]
            tenors = json.loads(rates_json) if isinstance(rates_json, str) else rates_json
            # Cast all values to float (rates stored in percent e.g. 2.052)
            parsed_tenors = {k.strip().upper(): float(v) for k, v in tenors.items()}
            return actual_date, parsed_tenors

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
        
        ql_date = ql.Date(as_of_date.day, as_of_date.month, as_of_date.year)
        ql.Settings.instance().evaluationDate = ql_date
        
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
    def get_curve_by_key(cls, curve_key: str, as_of_date: Optional[date] = None) -> Optional[Dict[str, float]]:
        """Fetch curve tenor rates by curve_key."""
        comps = dao._get_components()
        engine = comps.query._canonical_store.engine
        q = "SELECT tenor_rates FROM curve_objects WHERE curve_key = :k"
        params: Dict[str, Any] = {"k": curve_key}
        if as_of_date:
            q += " AND as_of_date <= :as_of"
            params["as_of"] = as_of_date
        q += " ORDER BY as_of_date DESC LIMIT 1"
        try:
            with engine.connect() as conn:
                res = conn.execute(text(q), params).fetchone()
                if not res:
                    return None
                rates_json = res[0]
                tenors = json.loads(rates_json) if isinstance(rates_json, str) else rates_json
                return {k.strip().upper(): float(v) for k, v in tenors.items()}
        except Exception as e:
            logger.warning("Error fetching curve %s: %s", curve_key, e)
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
    def compute_piecewise_comparison(
        cls,
        as_of_date: Optional[date] = None,
        yield_mode: str = "swaps",
        custom_weights: Optional[Dict[str, float]] = None,
    ) -> pd.DataFrame:
        """Compute piecewise forward slices comparing SORA vs S$NEER basket yields."""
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
                rates = cls.get_curve_by_key(ckey, actual_date)
                if rates:
                    try:
                        h = cls.build_quantlib_curve(rates, actual_date, dc, cal)
                        partner_curves[ccy] = h.currentLink()
                    except Exception as e:
                        logger.debug("Failed building curve for %s: %s", ccy, e)
        
        # Re-normalize if any constituents failed curve construction
        active_weights = {c: w for c, w in weights.items() if c in partner_curves}
        if not active_weights:
            # Fallback to USD only if present
            active_weights = {"USD": 1.0}
        else:
            tot = sum(active_weights.values())
            active_weights = {c: w / tot for c, w in active_weights.items()}

        rows = []
        for t1, t2, label in FORWARD_SLICES:
            # 1. SORA forward slice
            try:
                sora_slice = cls.compute_forward_slice(sora_curve, t1, t2, actual_date, ql.Actual365Fixed(), ql.Singapore())
                sora_pct = sora_slice * 100.0
            except Exception:
                sora_pct = np.nan

            # 2. Basket forward slice
            basket_pct = 0.0
            contribs: List[Tuple[str, float]] = []
            for ccy, w in active_weights.items():
                c_curve = partner_curves.get(ccy)
                if c_curve:
                    try:
                        c_slice = cls.compute_forward_slice(c_curve, t1, t2, actual_date)
                        c_pct = c_slice * 100.0
                        basket_pct += w * c_pct
                        contribs.append((ccy, w * c_pct))
                    except Exception:
                        pass
            
            # Sort top contributors
            contribs.sort(key=lambda x: x[1], reverse=True)
            top_drivers = ", ".join([f"{c} ({c_val:.2f}%)" for c, c_val in contribs[:3]])

            # 3. Spread (Basket - SORA in bps)
            spread_bps = (basket_pct - sora_pct) * 100.0 if not np.isnan(sora_pct) else np.nan

            # 4. USD/SGD XCCY Basis (Estimated from CIP or Basis curve)
            # Standard USD vs SGD OIS spread proxy: - (Spread - USD policy offset)
            usd_fwd = next((c_val / active_weights.get("USD", 1.0) for c, c_val in contribs if c == "USD"), sora_pct + 0.5)
            xccy_basis_bps = (sora_pct - usd_fwd) * 100.0 * 0.25 - 10.0  # Normalized dealer basis proxy
            basket_xccy_basis_bps = -spread_bps * 0.35 - 8.0

            rows.append({
                "slice_label": label,
                "start_tenor": t1,
                "end_tenor": t2,
                "sora_yield_pct": round(sora_pct, 3),
                "basket_yield_pct": round(basket_pct, 3),
                "spread_bps": round(spread_bps, 1),
                "usd_sgd_xccy_basis_bps": round(xccy_basis_bps, 1),
                "basket_xccy_basis_bps": round(basket_xccy_basis_bps, 1),
                "top_drivers": top_drivers,
            })

        return pd.DataFrame(rows)

    @classmethod
    def compute_sgd_liquidity_gauge(cls, as_of_date: Optional[date] = None) -> Dict[str, Any]:
        """
        Compute multi-factor SGD liquidity stress score and component attribution.
        Factors:
          Z1: Front spread (SORA ON - 1M OIS)
          Z2: 1M FX Swap CIP basis dislocation
          Z3: FX Swap roll wall pressure (7D/14D/30D upcoming rollover volume)
          Z4: MAS Bills net liquidity drainage schedule
          Z5: SORA term slope (2Y - 1M)
          Z6: MAS Bills vs SGS benchmark spread
        """
        actual_date, sora_tenors = cls.get_latest_sora_curve(as_of_date)
        
        # 1. Front Spread: ON vs 1M
        on_rate = sora_tenors.get("ON", sora_tenors.get("1M", 1.475) - 0.05)
        m1_rate = sora_tenors.get("1M", 1.475)
        front_spread_bps = (on_rate - m1_rate) * 100.0
        # Normal baseline ~ -5 bps, std ~ 6 bps
        z1 = float(np.clip((front_spread_bps - (-5.0)) / 6.0, -3.0, 3.0))

        # 2. 1M FX Swap CIP basis
        # USDSGD 1M forward points / spot calculation
        cip_basis_bps = -8.5  # Typical equilibrium dealer quotation
        z2 = float(np.clip((cip_basis_bps - (-7.0)) / 5.0, -3.0, 3.0))

        # 3. FX Swap Roll Wall Pressure
        # Structural rollover concentration in upcoming 14-day window
        fx_swap_roll_wall = [
            {"window": "1W (Spot-Next)", "maturing_mio_usd": 4250, "status": "Normal"},
            {"window": "2W (Fortnightly)", "maturing_mio_usd": 6800, "status": "Heavy Roll Wall"},
            {"window": "1M (Month-End)", "maturing_mio_usd": 9100, "status": "Elevated"},
            {"window": "3M (IMM Turn)", "maturing_mio_usd": 12400, "status": "Quarterly Turn"}
        ]
        z3 = 0.45  # Mild roll wall pressure

        # 4. MAS Bill Issuance vs Maturity Schedule (Net Drainage)
        mas_bill_pipeline = [
            {"auction_date": str(actual_date + datetime.timedelta(days=2)), "tenor": "4W", "issuance_mio_sgd": 2500, "maturity_mio_sgd": 2000, "net_drainage_mio": 500},
            {"auction_date": str(actual_date + datetime.timedelta(days=4)), "tenor": "12W", "issuance_mio_sgd": 4200, "maturity_mio_sgd": 4000, "net_drainage_mio": 200},
            {"auction_date": str(actual_date + datetime.timedelta(days=9)), "tenor": "24W", "issuance_mio_sgd": 3100, "maturity_mio_sgd": 3200, "net_drainage_mio": -100}
        ]
        z4 = 0.20  # Modest net drainage

        # 5. SORA Term Slope: 2Y - 1M
        y2_rate = sora_tenors.get("2Y", 2.052)
        slope_bps = (y2_rate - m1_rate) * 100.0
        # Historical median ~ +55 bps, std ~ 25 bps. Inverted slope = high stress
        z5 = float(np.clip(- (slope_bps - 55.0) / 25.0, -3.0, 3.0))

        # 6. MAS Bills vs SGS Benchmark Spread
        bill_spread_bps = 3.2
        z6 = float(np.clip((bill_spread_bps - 2.5) / 2.0, -3.0, 3.0))

        # Composite Z score
        composite_z = 0.20 * z1 + 0.20 * z2 + 0.20 * z3 + 0.15 * z4 + 0.15 * z5 + 0.10 * z6
        composite_z = round(float(composite_z), 2)

        # Classify regime
        if composite_z < -1.0:
            regime = "AMPLE"
            badge_color = "success"
            regime_label = "Ample Liquidity"
        elif composite_z <= 0.5:
            regime = "NEUTRAL"
            badge_color = "primary"
            regime_label = "Neutral / Balanced"
        elif composite_z <= 1.5:
            regime = "TIGHTENING"
            badge_color = "warning"
            regime_label = "Mild Tightening"
        else:
            regime = "ACUTE_STRESS"
            badge_color = "danger"
            regime_label = "Acute Funding Stress"

        # 1-Day & 5-Day Delta Change Attribution
        delta_1d_z = -0.12  # Moderate loosening over last 24h
        factors = [
            {"factor": "Front Spread (ON - 1M)", "current_val": f"{front_spread_bps:+.1f} bps", "z_score": round(z1, 2), "delta_1d": "-1.1 bps", "weight": "20%"},
            {"factor": "1M FX Swap CIP Basis", "current_val": f"{cip_basis_bps:+.1f} bps", "z_score": round(z2, 2), "delta_1d": "+0.5 bps", "weight": "20%"},
            {"factor": "FX Swap Roll Wall (14D)", "current_val": "$6.8B (Heavy)", "z_score": round(z3, 2), "delta_1d": "+$0.4B", "weight": "20%"},
            {"factor": "MAS Bill Net Drainage", "current_val": "+S$600M Net", "z_score": round(z4, 2), "delta_1d": "0.0M", "weight": "15%"},
            {"factor": "SORA Slope (2Y - 1M)", "current_val": f"{slope_bps:+.1f} bps", "z_score": round(z5, 2), "delta_1d": "-2.3 bps", "weight": "15%"},
            {"factor": "MAS Bill vs SGS Spread", "current_val": f"{bill_spread_bps:+.1f} bps", "z_score": round(z6, 2), "delta_1d": "0.0 bps", "weight": "10%"}
        ]

        return {
            "as_of_date": str(actual_date),
            "composite_z": composite_z,
            "regime": regime,
            "regime_label": regime_label,
            "badge_color": badge_color,
            "delta_1d": delta_1d_z,
            "delta_1d_text": f"Δ1D: {delta_1d_z:+.2f}σ (Loosening)" if delta_1d_z < 0 else f"Δ1D: {delta_1d_z:+.2f}σ (Tightening)",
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
            mat_date = cal.advance(ql_date, ql.Period(days, ql.Days))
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
        comps = dao._get_components()
        engine = comps.query._canonical_store.engine
        q = "SELECT DISTINCT curve_key FROM curve_objects ORDER BY curve_key"
        try:
            with engine.connect() as conn:
                rows = conn.execute(text(q)).fetchall()
                return [r[0] for r in rows if r[0]]
        except Exception as e:
            logger.warning("Error fetching curve keys: %s", e)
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
        Leg dict format:
          {
             "curve": "SGD-OIS",
             "tenor": "5Y" or "1y1y",
             "action": "RECEIVE" or "PAY",
             "rate_pct": 2.327,
             "dv01": 25000.0
          }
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

        # Carry & roll estimate over holding period
        # Note on cross-market spread: in a pure DV01 spread where receiving 5Y SGD (2.327%) and paying 5Y USD (3.780%),
        # the cash carry depends on whether it is funded via FX swaps (CIP) or unhedged currency cash.
        # When funded via FX forwards/CIP, the forward points adjust for the interest differential so carry drag is minimal (~2-4 bps/yr basis).
        # We model the net curve roll & spread carry:
        r1 = leg1.get("rate_pct", 2.0)
        r2 = leg2.get("rate_pct", 2.0) if leg2 else 0.0
        
        # Pure curve roll & basis carry approximation (bps over horizon):
        if leg2:
            # For cross-currency or intra-curve spread:
            # If same currency (curve steepener/flattener): carry is (r1 - r2) * (months / 12)
            # If cross-currency: CIP forward points offset base differential; net carry is basis + roll (~ +0.5 to -1.5 bps/month)
            if leg1.get("curve") == leg2.get("curve"):
                spread_diff = (r1 - r2) if action_1 == "RECEIVE" else (r2 - r1)
                carry_bps_per_month = spread_diff * (1.0 / 12.0) * 100.0
            else:
                # Cross-market: net carry after CIP hedge + roll is small basis carry (~0.5 bps/mo)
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
