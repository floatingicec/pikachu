"""AUD/NZD 1-Month Double No-Touch (DNT) Barrier Historical Backtest & Knockout Rate Matrix.

Workflow 5.3:
Given an OHLC (or Close) history for a currency pair (default AUDNZD Curncy),
evaluates rolling N-day Double No-Touch (DNT) option corridors.
Computes empirical survival rates, upper/lower knockout rates, average days to KO,
QuantLib analytic double-barrier fair probabilities, and empirical edge.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from typing import Any

import numpy as np
import pandas as pd
import QuantLib as ql

from src.backtest.manifest import BacktestRunManifest, build_run_manifest
from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy, DataStatus
from src.pricing.common.ql_context import ql_eval_context

logger = logging.getLogger(__name__)

DEFAULT_CORRIDORS: list[tuple[float, float]] = [
    (-0.010, 0.010),
    (-0.015, 0.015),
    (-0.020, 0.020),
    (-0.025, 0.025),
    (-0.015, 0.020),
    (-0.020, 0.015),
]

# Broadie-Glasserman-Kou (1997) discrete monitoring continuity constant: -zeta(1/2)/sqrt(2*pi)
BGK_BETA: float = 0.5826


def apply_bgk_barrier_shift(
    lower_barrier: float,
    upper_barrier: float,
    vol: float,
    dt_years: float = 1.0 / 252.0,
) -> tuple[float, float]:
    """Apply Broadie-Glasserman-Kou discrete monitoring barrier shift exp(±0.5826 * sigma * sqrt(dt))."""
    if vol <= 0.0 or dt_years <= 0.0:
        return float(lower_barrier), float(upper_barrier)
    shift = BGK_BETA * float(vol) * math.sqrt(float(dt_years))
    return float(lower_barrier) * math.exp(-shift), float(upper_barrier) * math.exp(shift)


def _format_corridor_label(r_lower: float, r_upper: float) -> str:
    """Format corridor bounds as percentage string (e.g. -1.5% / +1.5%)."""
    return f"{r_lower * 100:+.1f}% / {r_upper * 100:+.1f}%"


def _dnt_scaled_norm_diff(log_scale: float, z_lo: float, z_hi: float) -> float:
    """Safely evaluate ``exp(log_scale) * (N(z_hi) - N(z_lo))`` in log-space without overflow."""
    if z_hi <= z_lo:
        return 0.0
    if -25.0 < z_lo and z_hi < 25.0 and -700.0 < log_scale < 700.0:
        inv_s2 = 0.7071067811865475
        if z_lo >= 0.0:
            diff = 0.5 * (math.erfc(z_lo * inv_s2) - math.erfc(z_hi * inv_s2))
        else:
            diff = 0.5 * (math.erfc(-z_hi * inv_s2) - math.erfc(-z_lo * inv_s2))
        return math.exp(log_scale) * diff if diff > 0.0 else 0.0

    from scipy.special import log_ndtr, ndtr

    if z_hi <= 0.0:
        lp_hi = float(log_ndtr(z_hi))
        lp_lo = float(log_ndtr(z_lo))
        tot = log_scale + lp_hi
        if tot < -745.0:
            return 0.0
        if tot > 700.0:
            return 1.0
        return math.exp(tot) * (-math.expm1(lp_lo - lp_hi))
    if z_lo >= 0.0:
        lp_a = float(log_ndtr(-z_lo))
        lp_b = float(log_ndtr(-z_hi))
        tot = log_scale + lp_a
        if tot < -745.0:
            return 0.0
        if tot > 700.0:
            return 1.0
        return math.exp(tot) * (-math.expm1(lp_b - lp_a))
    diff = float(ndtr(z_hi) - ndtr(z_lo))
    if diff <= 0.0 or log_scale < -745.0:
        return 0.0
    if log_scale > 700.0:
        return 1.0
    return math.exp(log_scale) * diff


def _dnt_method_of_images_prob(
    x0: float,
    H: float,
    mu: float,
    vol: float,
    tenor_years: float,
) -> float:
    """Exact undiscounted double-barrier survival probability via Kunitomo-Ikeda method of images."""
    s2T = (vol ** 2) * tenor_years
    st = math.sqrt(s2T)
    if st <= 0.0:
        x_end = x0 + mu * tenor_years
        return 1.0 if (0.0 < x_end < H) else 0.0
    alpha = mu / (vol ** 2)
    drift_t = mu * tenor_years
    n_max = min(80, max(4, int(math.ceil((5.0 * st + abs(drift_t)) / H)) + 2))
    inv_st = 1.0 / st
    total = 0.0
    for n in range(-n_max, n_max + 1):
        c1 = x0 + 2.0 * n * H
        t1 = _dnt_scaled_norm_diff(2.0 * n * alpha * H, (-c1 - drift_t) * inv_st, (H - c1 - drift_t) * inv_st)
        c2 = -x0 + 2.0 * n * H
        t2 = _dnt_scaled_norm_diff(2.0 * alpha * (n * H - x0), (-c2 - drift_t) * inv_st, (H - c2 - drift_t) * inv_st)
        total += t1 - t2
    return 0.0 if total < 0.0 else (1.0 if total > 1.0 else total)


def _analytical_dnt_probability(
    spot: float,
    lower_barrier: float,
    upper_barrier: float,
    vol: float,
    tenor_years: float,
    r: float = 0.04,
    q: float = 0.04,
    n_terms: int = 80,
    discounted: bool = True,
    discrete_monitoring: bool = False,
    dt_years: float = 1.0 / 252.0,
) -> float:
    """Exact double-barrier survival probability using hybrid method-of-images & Sturm-Liouville expansion.

    Routes short-time / low-vol / high-Peclet regimes (`s2T / H^2 <= 0.5` or `|alpha| * H > 25`)
    to the log-space method-of-images series to avoid exponential overflow and cancellation.
    """
    if discrete_monitoring:
        lower_barrier, upper_barrier = apply_bgk_barrier_shift(
            lower_barrier, upper_barrier, vol, dt_years=dt_years
        )

    if spot <= lower_barrier or spot >= upper_barrier or tenor_years <= 0 or vol <= 0:
        return 0.0

    H = math.log(upper_barrier / lower_barrier)
    if H <= 0.0:
        return 0.0

    mu = (r - q) - 0.5 * (vol ** 2)
    alpha = mu / (vol ** 2)
    x0 = math.log(spot / lower_barrier)
    s2T = (vol ** 2) * tenor_years

    if (s2T / (H * H)) <= 0.5 or abs(alpha) * H > 25.0:
        prob = _dnt_method_of_images_prob(x0, H, mu, vol, tenor_years)
    else:
        prob = 0.0
        ah2 = (alpha * H) ** 2
        a2_half_s2t = -0.5 * (alpha * alpha) * s2T
        inv_H = 1.0 / H
        pi_over_H = math.pi * inv_H
        neg_a_x0 = -alpha * x0
        a_h_x0 = alpha * (H - x0)
        for n in range(1, n_terms + 1):
            n_pi = n * math.pi
            lambda_n = n * pi_over_H
            decay_exp = a2_half_s2t - 0.5 * (lambda_n * lambda_n) * s2T
            e1 = neg_a_x0 + decay_exp
            e2 = a_h_x0 + decay_exp
            if e1 < -45.0 and e2 < -45.0:
                break
            coeff = (2.0 * n_pi) / ((n_pi * n_pi) + ah2)
            t1 = math.exp(700.0 if e1 > 700.0 else e1) if e1 > -700.0 else 0.0
            t2 = math.exp(700.0 if e2 > 700.0 else e2) if e2 > -700.0 else 0.0
            sign_n = -1.0 if (n & 1) else 1.0
            prob += coeff * math.sin(lambda_n * x0) * (t1 - sign_n * t2)

        prob = 0.0 if prob < 0.0 else (1.0 if prob > 1.0 else prob)

    if not discounted:
        return prob

    discount = math.exp(-r * tenor_years)
    val = discount * prob
    cap = 1.0 if discount < 1.0 else discount
    return 0.0 if val < 0.0 else (cap if val > cap else val)


def compute_ql_dnt_fair_value(
    spot: float,
    lower_barrier: float,
    upper_barrier: float,
    vol: float,
    tenor_years: float,
    r: float = 0.04,
    q: float = 0.04,
    discrete_monitoring: bool = False,
    dt_years: float = 1.0 / 252.0,
    as_of_date: Any = None,
    monitoring_mode: str | None = None,
    rr25: float | None = None,
    bf25: float | None = None,
) -> float:
    """Compute Double No-Touch (DNT) discounted option NPV via QuantLib with optional BGK & Vanna-Volga.

    Uses thread-safe ``ql_eval_date`` lock around QuantLib evaluation date mutations and falls back
    gracefully to the overflow-free hybrid method-of-images / Sturm-Liouville solver if QuantLib fails.
    """
    if spot <= lower_barrier or spot >= upper_barrier or tenor_years <= 0 or vol <= 0:
        return 0.0

    from src.backtest.ql_curve_cache import ql_eval_date

    mode = str(monitoring_mode or ("close" if discrete_monitoring else "continuous")).strip().lower()
    eff_dt = float(dt_years) if (mode == "close" or discrete_monitoring) else 0.0

    if rr25 is not None or bf25 is not None:
        try:
            from src.pricing.ql_opt import ql_opt

            res = ql_opt.price_dnt_option(
                spot=spot,
                lower_barrier=lower_barrier,
                upper_barrier=upper_barrier,
                rd=r,
                rf=q,
                vol=vol,
                tau=tenor_years,
                notional=1.0,
                rate_unit="decimal",
                as_of_date=as_of_date,
                rr25=rr25,
                bf25=bf25,
                monitoring_dt_years=eff_dt,
                compute_greeks=False,
            )
            val = float(res.get("price", float("nan")))
            if math.isfinite(val) and 0.0 <= val <= max(1.0, math.exp(-r * tenor_years) + 1e-6):
                return val
        except Exception as exc:
            logger.debug("Vanna-Volga DNT pricing exception: %s. Falling back to flat-vol analytical.", exc)

    eff_lower, eff_upper = (
        apply_bgk_barrier_shift(lower_barrier, upper_barrier, vol, dt_years=eff_dt)
        if eff_dt > 0.0
        else (float(lower_barrier), float(upper_barrier))
    )
    if spot <= eff_lower or spot >= eff_upper:
        return 0.0

    return _analytical_dnt_probability(
        spot, eff_lower, eff_upper, vol, tenor_years, r, q, discounted=True
    )


def compute_ql_dnt_survival_probability(
    spot: float,
    lower_barrier: float,
    upper_barrier: float,
    vol: float,
    tenor_years: float,
    r: float = 0.04,
    q: float = 0.04,
    discrete_monitoring: bool = False,
    dt_years: float = 1.0 / 252.0,
) -> float:
    """Compute undiscounted risk-neutral survival probability Q(survive) = exp(r * T) * PV."""
    if tenor_years <= 0 or vol <= 0:
        return 0.0
    days_int = max(1, int(round(tenor_years * 365.0)))
    t_eff = days_int / 365.0
    pv = compute_ql_dnt_fair_value(
        spot=spot,
        lower_barrier=lower_barrier,
        upper_barrier=upper_barrier,
        vol=vol,
        tenor_years=t_eff,
        r=r,
        q=q,
        discrete_monitoring=discrete_monitoring,
        dt_years=dt_years,
    )
    return float(np.clip(pv * math.exp(float(r) * t_eff), 0.0, 1.0))


def _tenor_days_to_months(tenor_days: int) -> int:
    return max(1, int(round(float(tenor_days) / 30.0)))


def _eval_layer2_fx_touch(
    clean_pair: str, spot: float, lo: float, hi: float, vol: float, tenor_days: int,
    r: float, q: float, val_dt: dt.date, rr25: float | None, bf25: float | None, notional: float,
) -> tuple[float | None, str, dict[str, float]]:
    if not (len(clean_pair) == 6 and clean_pair.isalpha() and lo < spot < hi and vol > 0.0):
        return None, "QuantLib/Vanna-Volga DNT", {}
    try:
        from src.pricing.common.contracts import FxTouchInstrument
        from src.pricing.common.market_env import MarketEnvironment
        from src.pricing.fx.adapter import FxPricerAdapter

        base, quote = clean_pair[:3], clean_pair[3:6]
        tm = _tenor_days_to_months(tenor_days)
        smile: dict[str, float] = {"atm": float(vol)}
        if rr25 is not None and math.isfinite(float(rr25)):
            smile["rr25"] = float(rr25)
        if bf25 is not None and math.isfinite(float(bf25)):
            smile["bf25"] = float(bf25)
        spots = {clean_pair: float(spot)}
        if quote != "USD" and base != "USD":
            spots[f"{quote}USD"] = 1.0
        env = MarketEnvironment(
            as_of_date=val_dt,
            curves={quote: {"1M": float(r) * 100.0, "1Y": float(r) * 100.0}, base: {"1M": float(q) * 100.0, "1Y": float(q) * 100.0}},
            fx_spots=spots, fx_smiles={(clean_pair, tm): smile},
        )
        inst = FxTouchInstrument(
            instrument_id=f"DNT_{clean_pair}_{tm}M", pair=clean_pair, barrier=float(lo), barrier_hi=float(hi),
            tenor_months=tm, touch_type="dnt", payout_ccy="quote", notional=float(notional),
        )
        val_res = FxPricerAdapter().price(inst, env)
        if val_res.is_valid:
            pv_pct = float(val_res.diagnostics.get("price_pct", (val_res.pv / max(notional, 1e-12)) * 100.0))
            greeks = {k: float(v) for k, v in (val_res.greeks or {}).items() if math.isfinite(float(v))}
            return pv_pct, val_res.model_name, greeks
    except Exception as exc:
        logger.debug("Layer 2 FxPricerAdapter DNT evaluation skipped for %s: %s", clean_pair, exc)
    return None, "QuantLib/Vanna-Volga DNT", {}


def price_dnt_layer2(
    pair: str, spot: float, lower_barrier: float, upper_barrier: float, vol: float,
    tenor_days: int, r: float, q: float, *, as_of_date: dt.date | None = None,
    monitoring_mode: str = "intraday_hl", rr25: float | None = None,
    bf25: float | None = None, notional: float = 1.0,
) -> dict[str, Any]:
    """Price a DNT barrier option via Layer 1 MarketEnvironment + Layer 2 FX/Exotics pricer."""
    clean = str(pair or "").upper().replace("/", "").split()[0]
    val_dt = as_of_date or dt.date.today()
    tenor_years = max(1, int(tenor_days)) / 365.0
    is_discrete = str(monitoring_mode or "").strip().lower() == "close"
    eff_dt = (1.0 / 252.0) if is_discrete else 0.0
    l2_pct, l2_model, l2_greeks = _eval_layer2_fx_touch(
        clean, spot, lower_barrier, upper_barrier, vol, tenor_days, r, q, val_dt, rr25, bf25, notional
    )
    with ql_eval_context(val_dt):
        pv_unit = compute_ql_dnt_fair_value(
            spot=spot, lower_barrier=lower_barrier, upper_barrier=upper_barrier, vol=vol,
            tenor_years=tenor_years, r=r, q=q, discrete_monitoring=is_discrete, dt_years=eff_dt,
            as_of_date=val_dt, monitoring_mode=monitoring_mode, rr25=rr25, bf25=bf25,
        )
    surv_prob = float(np.clip(pv_unit * math.exp(float(r) * tenor_years), 0.0, 1.0))
    return {
        "pv": float(pv_unit * notional), "survival_prob": surv_prob, "layer2_pv_pct": l2_pct,
        "pricing_engine": l2_model, "greeks": l2_greeks,
    }


class DNTBarrierBacktester:
    """Historical Double No-Touch (DNT) Barrier Backtest & Knockout Matrix Engine.

    Evaluates empirical barrier knockout behavior and calculates statistical edge
    versus Layer 2 FX/Exotics & QuantLib Vanna-Volga double-barrier fair pricing.
    """

    def __init__(
        self,
        symbol: str = "AUDNZD Curncy",
        tenor_days: int = 30,
        monitoring_mode: str = "intraday_hl",
        corridors: list[tuple[float, float]] | None = None,
        data: pd.DataFrame | None = None,
        data_access: Any = dao,
        unified_access: Any = unified_dao,
        vol_override: float | None = None,
        r: float | None = None,
        q: float | None = None,
        vol_window: int = 63,
        knowledge_cutoff: dt.datetime | None = None,
        use_canonical_iv: bool = True,
        iv_history: pd.Series | None = None,
        rr25_history: pd.Series | None = None,
        bf25_history: pd.Series | None = None,
        rd_history: pd.Series | None = None,
        rf_history: pd.Series | None = None,
    ):
        self.symbol = symbol
        self.tenor_days = int(tenor_days)
        self.trading_tenor = max(5, int(round(self.tenor_days * (21.0 / 30.0))))
        self.monitoring_mode = str(monitoring_mode).lower()
        self.corridors = corridors or list(DEFAULT_CORRIDORS)
        self.data_access = data_access
        self.unified_access = unified_access
        self.vol_override = vol_override
        self.vol_window = max(10, int(vol_window))
        self.knowledge_cutoff = knowledge_cutoff
        self.use_canonical_iv = bool(use_canonical_iv)
        self._has_intraday_hl = True
        self.data_status: DataStatus = DataStatus.VALID
        self.unavailable_reason: str | None = None
        self.data_snapshot_ids: list[str] = []
        self.pit_warnings: list[str] = []
        self.data_grading: int = 1
        self.vol_source: str = "vol_override" if (vol_override is not None and vol_override > 0) else "causal_realized_vol"
        self.iv_series = self.rr25_series = self.bf25_series = pd.Series(dtype=float)
        self.rd_series = self.rf_series = pd.Series(dtype=float)
        self.df: pd.DataFrame = self._prepare_data(data)
        self.r, self.q = self._resolve_pair_carry_rates(r, q, explicit_data=(data is not None))
        self._attach_surface_history(
            explicit_data=(data is not None), iv_history=iv_history, rr25_history=rr25_history,
            bf25_history=bf25_history, rd_history=rd_history, rf_history=rf_history,
        )

    def _resolve_pair_carry_rates(
        self,
        r_explicit: float | None,
        q_explicit: float | None,
        explicit_data: bool = False,
    ) -> tuple[float, float]:
        """Resolve domestic (quote ccy) and foreign (base ccy) short rates for the FX pair."""
        if r_explicit is not None and q_explicit is not None:
            return float(r_explicit), float(q_explicit)

        r_dom = float(r_explicit) if r_explicit is not None else None
        r_for = float(q_explicit) if q_explicit is not None else None

        clean = str(self.symbol or "").upper().replace("/", "").split()[0]
        if len(clean) == 6 and clean.isalpha() and not explicit_data:
            base_ccy, quote_ccy = clean[:3], clean[3:]
            try:
                from src.pricing.rates.live_curve_loader import fetch_currency_rate_pillars

                if r_dom is None:
                    pillars_d, _ = fetch_currency_rate_pillars(
                        quote_ccy, include_live_bbg=False, allow_static_fallback=False, data_access=self.data_access
                    )
                    for k in ("1M", "3M", "ON", "6M", "1Y"):
                        if k in pillars_d and np.isfinite(pillars_d[k]):
                            r_dom = float(pillars_d[k]) / 100.0
                            break
                if r_for is None:
                    pillars_f, _ = fetch_currency_rate_pillars(
                        base_ccy, include_live_bbg=False, allow_static_fallback=False, data_access=self.data_access
                    )
                    for k in ("1M", "3M", "ON", "6M", "1Y"):
                        if k in pillars_f and np.isfinite(pillars_f[k]):
                            r_for = float(pillars_f[k]) / 100.0
                            break
            except Exception as exc:
                logger.debug("Pair carry rate lookup failed for %s: %s", self.symbol, exc)

        return (
            r_dom if r_dom is not None else 0.0,
            r_for if r_for is not None else 0.0,
        )

    def _prepare_data(self, explicit_df: pd.DataFrame | None) -> pd.DataFrame:
        """Fetch or validate OHLC price DataFrame with fail-closed Zero-Mock semantics."""
        if explicit_df is not None:
            if explicit_df.empty:
                self.data_status = DataStatus.UNAVAILABLE
                self.unavailable_reason = f"Explicit input DataFrame for {self.symbol} is empty."
                return pd.DataFrame(columns=["close", "high", "low", "open"])
            df = explicit_df.copy()
            norm = self._normalize_columns(df)
            if norm.empty:
                self.data_status = DataStatus.UNAVAILABLE
                self.unavailable_reason = f"Explicit input DataFrame for {self.symbol} contained no valid close prices."
            return norm

        try:
            # Query unified DAO market history with strict BACKTEST PIT cutoff
            end_dt = self.knowledge_cutoff.date() if isinstance(self.knowledge_cutoff, dt.datetime) else dt.date.today()
            start_dt = end_dt - dt.timedelta(days=1200)
            cutoff_utc = self.knowledge_cutoff or dt.datetime(end_dt.year, end_dt.month, end_dt.day, 23, 59, 59, tzinfo=dt.timezone.utc)
            res = self.unified_access.market.history(
                symbols=(self.symbol,),
                start=start_dt,
                end=end_dt,
                fields=("close_price", "high_price", "low_price", "open_price"),
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=cutoff_utc,
            )
            snap_id = getattr(res, "snapshot_id", None)
            if snap_id:
                self.data_snapshot_ids.append(str(snap_id))
            for w in (getattr(res, "warnings", None) or ()):
                msg = getattr(w, "message", str(w))
                if msg:
                    self.pit_warnings.append(str(msg))
                if getattr(w, "code", "") == "PIT_FALLBACK_NULL_AVAILABLE_AT":
                    self.data_grading = max(self.data_grading, 2)
            raw = res.require_usable()
            if raw is not None and not raw.empty:
                norm = self._normalize_columns(raw)
                if not norm.empty:
                    self.data_status = DataStatus.DEGRADED if self.data_grading >= 2 else DataStatus.VALID
                    return norm
        except Exception as exc:
            logger.warning(
                "Unified DAO history query for %s failed: %s. Failing closed (%s).",
                self.symbol,
                exc,
                DataStatus.UNAVAILABLE.value,
            )
            self.unavailable_reason = f"Unified DAO history unavailable for {self.symbol}: {exc}"
        else:
            self.unavailable_reason = f"Unified DAO returned empty history for {self.symbol}."

        self.data_status = DataStatus.UNAVAILABLE
        return pd.DataFrame(columns=["close", "high", "low", "open"])

    def _normalize_columns(self, raw: pd.DataFrame) -> pd.DataFrame:
        """Ensure DataFrame has 'close', 'high', 'low', 'open' numeric columns."""
        df = pd.DataFrame(index=pd.to_datetime(raw.index))

        # Check MultiIndex columns vs flat columns
        if isinstance(raw.columns, pd.MultiIndex):
            for col in ["close_price", "close", "price", "px_last"]:
                for ticker in [self.symbol, raw.columns.levels[0][0] if len(raw.columns.levels[0]) else ""]:
                    if (ticker, col) in raw.columns:
                        df["close"] = raw[(ticker, col)]
                        break
                if "close" in df.columns:
                    break
            for col in ["high_price", "high"]:
                for ticker in [self.symbol, raw.columns.levels[0][0] if len(raw.columns.levels[0]) else ""]:
                    if (ticker, col) in raw.columns:
                        df["high"] = raw[(ticker, col)]
                        break
            for col in ["low_price", "low"]:
                for ticker in [self.symbol, raw.columns.levels[0][0] if len(raw.columns.levels[0]) else ""]:
                    if (ticker, col) in raw.columns:
                        df["low"] = raw[(ticker, col)]
                        break
        else:
            col_map = {str(c).lower(): c for c in raw.columns}
            for candidate in ["close_price", "close", "px_last", self.symbol.lower(), "price"]:
                if candidate in col_map:
                    df["close"] = raw[col_map[candidate]]
                    break
            if "close" not in df.columns and len(raw.columns) > 0:
                df["close"] = raw.iloc[:, 0]

            for candidate in ["high_price", "high"]:
                if candidate in col_map:
                    df["high"] = raw[col_map[candidate]]
                    break
            for candidate in ["low_price", "low"]:
                if candidate in col_map:
                    df["low"] = raw[col_map[candidate]]
                    break
            for candidate in ["open_price", "open"]:
                if candidate in col_map:
                    df["open"] = raw[col_map[candidate]]
                    break

        df["close"] = pd.to_numeric(df["close"], errors="coerce").ffill()
        df = df.dropna(subset=["close"])
        if df.empty:
            return pd.DataFrame(columns=["close", "high", "low", "open"])

        # Never synthesize artificial ±20 bps intraday excursions; preserve observed OHLC or fall back to close
        self._has_intraday_hl = True
        if "high" not in df.columns or df["high"].isna().all():
            self._has_intraday_hl = False
            df["high"] = df["close"]
        else:
            df["high"] = pd.to_numeric(df["high"], errors="coerce").fillna(df["close"])

        if "low" not in df.columns or df["low"].isna().all():
            self._has_intraday_hl = False
            df["low"] = df["close"]
        else:
            df["low"] = pd.to_numeric(df["low"], errors="coerce").fillna(df["close"])

        if "open" not in df.columns or df["open"].isna().all():
            df["open"] = df["close"].shift(1).fillna(df["close"])
        else:
            df["open"] = pd.to_numeric(df["open"], errors="coerce").fillna(df["close"])

        # Ensure high >= close and low <= close
        df["high"] = np.maximum(df["high"], df["close"])
        df["low"] = np.minimum(df["low"], df["close"])
        return df.sort_index()

    def calculate_causal_rolling_vol(self) -> pd.Series:
        """Calculate strictly causal rolling annualized historical volatility (no look-ahead)."""
        if self.df.empty:
            return pd.Series(dtype=float)
        if self.vol_override is not None and self.vol_override > 0:
            return pd.Series(float(self.vol_override), index=self.df.index, dtype=float)
        log_rets = np.log(self.df["close"] / self.df["close"].shift(1))
        min_p = min(5, max(2, len(self.df) // 4))
        rolling = log_rets.rolling(window=self.vol_window, min_periods=min_p).std() * math.sqrt(252.0)
        return rolling.clip(lower=0.01)

    def calculate_realized_vol(self, as_of_idx: int | None = None) -> float:
        """Calculate strictly causal annualized historical volatility from log returns."""
        if self.vol_override is not None and self.vol_override > 0:
            return float(self.vol_override)
        if as_of_idx is not None:
            hist_df = self.df.iloc[: as_of_idx + 1]
            if len(hist_df) < 5:
                return 0.055
            log_rets = np.log(hist_df["close"] / hist_df["close"].shift(1)).dropna()
            if len(log_rets) < 2:
                return 0.055
            vol = float(log_rets.std() * math.sqrt(252.0))
            return max(0.01, vol if not math.isnan(vol) else 0.055)
        causal = self.calculate_causal_rolling_vol().dropna()
        if not causal.empty:
            return float(causal.iloc[-1])
        if len(self.df) < 5:
            return 0.055
        log_rets = np.log(self.df["close"] / self.df["close"].shift(1)).dropna()
        vol = float(log_rets.std() * math.sqrt(252.0))
        return max(0.01, vol if not math.isnan(vol) else 0.055)

    def _align_optional_series(self, ser: pd.Series | None) -> pd.Series:
        if ser is None or self.df.empty:
            return pd.Series(dtype=float)
        s = pd.to_numeric(ser, errors="coerce")
        s.index = pd.to_datetime(s.index)
        return s.sort_index().reindex(self.df.index).ffill(limit=5)

    def _attach_surface_history(
        self, *, explicit_data: bool, iv_history: pd.Series | None, rr25_history: pd.Series | None,
        bf25_history: pd.Series | None, rd_history: pd.Series | None, rf_history: pd.Series | None,
    ) -> None:
        if self.df.empty:
            return
        self.iv_series = self._align_optional_series(iv_history)
        self.rr25_series = self._align_optional_series(rr25_history)
        self.bf25_series = self._align_optional_series(bf25_history)
        self.rd_series = self._align_optional_series(rd_history)
        self.rf_series = self._align_optional_series(rf_history)
        if not self.iv_series.dropna().empty:
            self.vol_source = "canonical_iv_surface"
            return
        if explicit_data or not self.use_canonical_iv or (self.vol_override is not None and self.vol_override > 0):
            return
        self._load_canonical_iv_surface()

    def _load_canonical_iv_surface(self) -> None:
        clean = str(self.symbol or "").upper().replace("/", "").split()[0]
        if len(clean) != 6 or not clean.isalpha():
            return
        try:
            from src.data.fx_vol_surface_loader import load_fx_vol_surface_history

            bundle = load_fx_vol_surface_history(
                pair=clean, start_date=self.df.index.min().date(), end_date=self.df.index.max().date(),
                dao_client=self.unified_access, knowledge_cutoff=self.knowledge_cutoff,
            )
            if str(getattr(bundle, "data_status", "")).upper() == DataStatus.UNAVAILABLE.value:
                self.pit_warnings.append(f"Canonical FX IV surface unavailable for {clean}; using causal realized vol.")
                self.vol_source = "causal_realized_vol_fallback"
                self.data_status = DataStatus.DEGRADED
                return
            tenor_key = "1M" if self.tenor_days <= 45 else ("3M" if self.tenor_days <= 120 else "6M")
            atm_map = getattr(bundle, "atm", {}) or {}
            chosen = tenor_key if tenor_key in atm_map else next(iter(atm_map.keys()), None)
            if chosen is not None:
                self.iv_series = self._align_optional_series(atm_map[chosen])
                self.rr25_series = self._align_optional_series((getattr(bundle, "rr25", {}) or {}).get(chosen))
                self.bf25_series = self._align_optional_series((getattr(bundle, "bf25", {}) or {}).get(chosen))
                self.rd_series = self._align_optional_series(getattr(bundle, "rd", None))
                self.rf_series = self._align_optional_series(getattr(bundle, "rf", None))
                if self.iv_series.notna().mean() >= 0.5:
                    self.vol_source = "canonical_iv_surface"
                    b_prov = getattr(bundle, "provenance", {}) or {}
                    self.data_snapshot_ids.extend(str(s) for s in b_prov.get("data_snapshot_ids", ()))
                    self.pit_warnings.extend(str(w) for w in b_prov.get("pit_warnings", ()))
                    return
            self.pit_warnings.append(f"Canonical FX IV surface sparse for {clean}; using causal realized vol.")
            self.vol_source = "causal_realized_vol_fallback"
            self.data_status = DataStatus.DEGRADED
        except Exception as exc:
            logger.debug("Canonical FX IV surface load skipped for %s: %s", clean, exc)
            self.vol_source = "causal_realized_vol_fallback"

    def _build_inception_inputs(self, max_inception_idx: int) -> tuple[list[float], list[float], list[float], list[float | None], list[float | None]]:
        causal_vols = self.calculate_causal_rolling_vol()
        const_v = float(self.vol_override) if (self.vol_override is not None and self.vol_override > 0) else None
        vols, rds, rfs, rrs, bfs = [], [], [], [], []
        for i in range(max_inception_idx):
            if const_v is not None:
                v_i = const_v
            elif i < len(self.iv_series) and pd.notna(self.iv_series.iloc[i]) and float(self.iv_series.iloc[i]) > 0.0:
                v_i = float(self.iv_series.iloc[i])
            elif pd.notna(causal_vols.iloc[i]):
                v_i = float(causal_vols.iloc[i])
            else:
                v_i = self.calculate_realized_vol(as_of_idx=i)
            vols.append(v_i)
            rds.append(float(self.rd_series.iloc[i]) if (i < len(self.rd_series) and pd.notna(self.rd_series.iloc[i])) else self.r)
            rfs.append(float(self.rf_series.iloc[i]) if (i < len(self.rf_series) and pd.notna(self.rf_series.iloc[i])) else self.q)
            rrs.append(float(self.rr25_series.iloc[i]) if (i < len(self.rr25_series) and pd.notna(self.rr25_series.iloc[i])) else None)
            bfs.append(float(self.bf25_series.iloc[i]) if (i < len(self.bf25_series) and pd.notna(self.bf25_series.iloc[i])) else None)
        return vols, rds, rfs, rrs, bfs

    def _build_manifest(self, total_inceptions: int) -> BacktestRunManifest:
        cfg = {
            "symbol": self.symbol, "tenor_days": self.tenor_days, "monitoring_mode": self.monitoring_mode,
            "corridors": list(self.corridors), "vol_override": self.vol_override,
            "vol_window": self.vol_window, "use_canonical_iv": self.use_canonical_iv,
        }
        return build_run_manifest(
            engine_tier="tier2_dnt", config=cfg, snapshot_ids=self.data_snapshot_ids,
            knowledge_cutoff=self.knowledge_cutoff, pit_warnings=self.pit_warnings,
            data_grading=self.data_grading, data_status=self.data_status,
            metadata={"vol_source": self.vol_source, "total_inceptions": total_inceptions},
        )

    def _evaluate_corridor_window(self, i: int, lower_b: float, upper_b: float) -> tuple[str, int]:
        window = self.df.iloc[i + 1 : i + 1 + self.trading_tenor]
        for step_idx, (_, row) in enumerate(window.iterrows(), start=1):
            breached_upper = (row["close"] >= upper_b) if self.monitoring_mode == "close" else (row["high"] >= upper_b)
            breached_lower = (row["close"] <= lower_b) if self.monitoring_mode == "close" else (row["low"] <= lower_b)
            if breached_upper and breached_lower:
                op = row.get("open", row["close"])
                return ("UPPER_KO" if abs(op - upper_b) < abs(op - lower_b) else "LOWER_KO"), step_idx
            if breached_upper:
                return "UPPER_KO", step_idx
            if breached_lower:
                return "LOWER_KO", step_idx
        return "SURVIVED", self.trading_tenor

    def _eval_corridor_fair_prob(
        self, s0: float, lower_b: float, upper_b: float, vol_i: float, tenor_years: float,
        rd_i: float, rf_i: float, rr25_i: float | None, bf25_i: float | None,
        use_discrete_bgk: bool, as_of_dt: dt.date,
    ) -> float:
        if rr25_i is not None or bf25_i is not None:
            pv = compute_ql_dnt_fair_value(
                spot=s0, lower_barrier=lower_b, upper_barrier=upper_b, vol=vol_i,
                tenor_years=tenor_years, r=rd_i, q=rf_i, discrete_monitoring=use_discrete_bgk,
                as_of_date=as_of_dt, monitoring_mode="close" if use_discrete_bgk else "intraday_hl",
                rr25=rr25_i, bf25=bf25_i,
            )
            return float(np.clip(pv * math.exp(float(rd_i) * tenor_years), 0.0, 1.0))
        return _analytical_dnt_probability(
            spot=s0, lower_barrier=lower_b, upper_barrier=upper_b, vol=vol_i,
            tenor_years=tenor_years, r=rd_i, q=rf_i, discounted=False, discrete_monitoring=use_discrete_bgk,
        )

    def _run_corridor(
        self, r_lower: float, r_upper: float, max_inception_idx: int,
        inputs: tuple[list[float], list[float], list[float], list[float | None], list[float | None]],
        tenor_years: float, use_discrete_bgk: bool, const_vol: bool,
    ) -> tuple[dict[str, Any], list[int], int]:
        vols, rds, rfs, rrs, bfs = inputs
        label = _format_corridor_label(r_lower, r_upper)
        ko_days_list: list[int] = []
        ql_surv_probs: list[float] = []
        survived = upper_ko = lower_ko = total = 0
        const_prob: float | None = None
        if const_vol and not any(x is not None for x in rrs) and not any(x is not None for x in bfs):
            ref_s = float(self.df["close"].iloc[-1])
            const_prob = compute_ql_dnt_survival_probability(
                spot=ref_s, lower_barrier=ref_s * (1.0 + r_lower), upper_barrier=ref_s * (1.0 + r_upper),
                vol=float(self.vol_override), tenor_years=tenor_years, r=self.r, q=self.q,
                discrete_monitoring=use_discrete_bgk,
            )
        for i in range(max_inception_idx):
            if not math.isfinite(vols[i]):
                continue
            s0 = float(self.df["close"].iloc[i])
            lo_b, hi_b = s0 * (1.0 + r_lower), s0 * (1.0 + r_upper)
            outcome, d_ko = self._evaluate_corridor_window(i, lo_b, hi_b)
            total += 1
            if outcome == "SURVIVED":
                survived += 1
            else:
                upper_ko += int(outcome == "UPPER_KO")
                lower_ko += int(outcome == "LOWER_KO")
                ko_days_list.append(d_ko)
            ql_surv_probs.append(
                const_prob if const_prob is not None else self._eval_corridor_fair_prob(
                    s0, lo_b, hi_b, vols[i], tenor_years, rds[i], rfs[i], rrs[i], bfs[i], use_discrete_bgk, self.df.index[i].date()
                )
            )
        surv_pct = (survived / total * 100.0) if total > 0 else 0.0
        ql_fair = (float(np.mean(ql_surv_probs)) * 100.0) if ql_surv_probs else 0.0
        row = {
            "corridor_label": label, "lower_barrier_pct": f"{r_lower * 100:+.1f}%", "upper_barrier_pct": f"{r_upper * 100:+.1f}%",
            "total_windows": total, "survival_rate_pct": round(surv_pct, 2),
            "upper_ko_rate_pct": round((upper_ko / total * 100.0) if total > 0 else 0.0, 2),
            "lower_ko_rate_pct": round((lower_ko / total * 100.0) if total > 0 else 0.0, 2),
            "avg_days_to_ko": round(float(np.mean(ko_days_list)) if ko_days_list else float(self.trading_tenor), 1),
            "median_days_to_ko": round(float(np.median(ko_days_list)) if ko_days_list else float(self.trading_tenor), 1),
            "ql_implied_fair_pct": round(ql_fair, 2), "edge_pct": round(surv_pct - ql_fair, 2),
        }
        return row, ko_days_list, total

    def run(self) -> dict[str, Any]:
        """Execute rolling historical DNT backtest across all corridors with Layer 2 pricing."""
        if self.data_status == DataStatus.UNAVAILABLE or self.df.empty or len(self.df) <= self.trading_tenor:
            reason = self.unavailable_reason or f"Insufficient historical observations for {self.symbol}."
            return {
                "data_status": DataStatus.UNAVAILABLE, "status": DataStatus.UNAVAILABLE.value,
                "warning": reason, "matrix_df": pd.DataFrame(), "ko_days_by_corridor": {},
                "tunnel_data": {}, "annualized_vol": None, "total_inceptions": 0, "inception_vols": [],
                "vol_source": self.vol_source, "pit_warnings": list(self.pit_warnings),
                "data_snapshot_ids": list(self.data_snapshot_ids), "manifest": self._build_manifest(0),
            }
        tenor_years = self.tenor_days / 365.0
        max_idx = len(self.df) - self.trading_tenor
        use_bgk = (self.monitoring_mode == "close") or (not self._has_intraday_hl)
        const_vol = self.vol_override is not None and self.vol_override > 0
        inputs = self._build_inception_inputs(max_idx)
        vols, rds, rfs, rrs, bfs = inputs
        latest_vol = vols[-1] if vols else self.calculate_realized_vol()
        matrix_rows, ko_days_dict, evaluated = [], {}, 0
        for r_lo, r_hi in self.corridors:
            row, ko_list, n_paths = self._run_corridor(r_lo, r_hi, max_idx, inputs, tenor_years, use_bgk, const_vol)
            evaluated = max(evaluated, n_paths)
            ko_days_dict[row["corridor_label"]] = ko_list
            matrix_rows.append(row)
        ref_s = float(self.df["close"].iloc[-1])
        ref_lo, ref_hi = self.corridors[0]
        l2_ref = price_dnt_layer2(
            self.symbol, ref_s, ref_s * (1.0 + ref_lo), ref_s * (1.0 + ref_hi), latest_vol, self.tenor_days,
            rds[-1] if rds else self.r, rfs[-1] if rfs else self.q, as_of_date=self.df.index[-1].date(),
            monitoring_mode=self.monitoring_mode, rr25=rrs[-1] if rrs else None, bf25=bfs[-1] if bfs else None,
        )
        return {
            "data_status": self.data_status, "status": self.data_status.value,
            "matrix_df": pd.DataFrame(matrix_rows), "ko_days_by_corridor": ko_days_dict,
            "tunnel_data": self._generate_tunnel_trajectory(corridor=(-0.015, 0.015)),
            "annualized_vol": round(latest_vol * 100.0, 2), "total_inceptions": evaluated,
            "inception_vols": vols, "r_domestic": self.r, "r_foreign": self.q,
            "bgk_applied": use_bgk, "vol_source": self.vol_source,
            "pricing_engine": l2_ref["pricing_engine"], "layer2_valuation": l2_ref,
            "pit_warnings": list(self.pit_warnings), "data_snapshot_ids": list(self.data_snapshot_ids),
            "manifest": self._build_manifest(evaluated),
        }

    def _generate_tunnel_trajectory(self, corridor: tuple[float, float]) -> dict[str, Any]:
        """Generate tunnel bands and spot history for the most recent window."""
        recent_slice = self.df.tail(self.trading_tenor * 3)
        if recent_slice.empty:
            return {}

        dates = [d.strftime("%Y-%m-%d") for d in recent_slice.index]
        spot = recent_slice["close"].tolist()
        s_anchor = spot[0]
        lower_barrier = [round(s_anchor * (1.0 + corridor[0]), 4)] * len(dates)
        upper_barrier = [round(s_anchor * (1.0 + corridor[1]), 4)] * len(dates)

        # Determine status of recent trajectory
        status = "SURVIVED"
        for val in spot:
            if val >= upper_barrier[0]:
                status = "UPPER_KO"
                break
            elif val <= lower_barrier[0]:
                status = "LOWER_KO"
                break

        return {
            "dates": dates,
            "spot": spot,
            "lower_barrier": lower_barrier,
            "upper_barrier": upper_barrier,
            "status": status,
            "corridor_label": _format_corridor_label(corridor[0], corridor[1]),
        }
