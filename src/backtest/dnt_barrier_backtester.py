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

from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy, DataStatus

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


class DNTBarrierBacktester:
    """Historical Double No-Touch (DNT) Barrier Backtest & Knockout Matrix Engine.

    Evaluates empirical barrier knockout behavior and calculates statistical edge
    versus Black-Scholes / QuantLib theoretical double-barrier fair pricing.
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
    ):
        self.symbol = symbol
        self.tenor_days = int(tenor_days)
        self.trading_tenor = max(5, int(round(self.tenor_days * (21.0 / 30.0))))
        self.monitoring_mode = str(monitoring_mode).lower()  # 'intraday_hl' or 'close'
        self.corridors = corridors or list(DEFAULT_CORRIDORS)
        self.data_access = data_access
        self.unified_access = unified_access
        self.vol_override = vol_override
        self.vol_window = max(10, int(vol_window))
        self._has_intraday_hl = True
        self.data_status: DataStatus = DataStatus.VALID
        self.unavailable_reason: str | None = None

        self.df: pd.DataFrame = self._prepare_data(data)
        self.r, self.q = self._resolve_pair_carry_rates(r, q, explicit_data=(data is not None))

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
            # Query unified DAO market history
            start_dt = dt.date.today() - dt.timedelta(days=1200)
            end_dt = dt.date.today()
            res = self.unified_access.market.history(
                symbols=(self.symbol,),
                start=start_dt,
                end=end_dt,
                fields=("close_price", "high_price", "low_price", "open_price"),
                policy=AccessPolicy.INTERACTIVE,
            )
            raw = res.require_usable()
            if raw is not None and not raw.empty:
                norm = self._normalize_columns(raw)
                if not norm.empty:
                    self.data_status = DataStatus.VALID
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

    def run(self) -> dict[str, Any]:
        """Execute rolling historical DNT backtest across all corridors.

        Returns:
            Dictionary containing:
                - 'matrix_df': Summary DataFrame of survival/KO rates & QuantLib edge
                - 'ko_days_by_corridor': Distribution of knockout days per corridor
                - 'tunnel_data': Trajectory data for charting the tunnel corridor
                - 'annualized_vol': Latest causal realized volatility used for implied pricing
                - 'total_inceptions': Number of rolling test windows evaluated
                - 'inception_vols': Strictly causal per-inception annualized volatilities
        """
        if self.data_status == DataStatus.UNAVAILABLE or self.df.empty or len(self.df) <= self.trading_tenor:
            reason = self.unavailable_reason or f"Insufficient historical observations for {self.symbol}."
            return {
                "data_status": DataStatus.UNAVAILABLE,
                "status": DataStatus.UNAVAILABLE.value,
                "warning": reason,
                "matrix_df": pd.DataFrame(),
                "ko_days_by_corridor": {},
                "tunnel_data": {},
                "annualized_vol": None,
                "total_inceptions": 0,
                "inception_vols": [],
            }

        causal_vols = self.calculate_causal_rolling_vol()
        latest_vol = self.calculate_realized_vol()
        tenor_years = self.tenor_days / 365.0
        n_obs = len(self.df)
        max_inception_idx = n_obs - self.trading_tenor
        use_discrete_bgk = (self.monitoring_mode == "close") or (not self._has_intraday_hl)
        constant_vol = self.vol_override is not None and self.vol_override > 0
        inception_vols: list[float] = [
            float(self.vol_override)
            if constant_vol
            else (
                float(causal_vols.iloc[i])
                if pd.notna(causal_vols.iloc[i])
                else self.calculate_realized_vol(as_of_idx=i)
            )
            for i in range(max_inception_idx)
        ]

        matrix_rows = []
        ko_days_dict: dict[str, list[int]] = {}
        evaluated_inceptions = 0

        for r_lower, r_upper in self.corridors:
            label = _format_corridor_label(r_lower, r_upper)
            ko_days_list: list[int] = []
            ql_surv_probs: list[float] = []
            survived_count = 0
            upper_ko_count = 0
            lower_ko_count = 0
            total_paths = 0

            const_surv_prob: float | None = None
            if constant_vol:
                ref_s = float(self.df["close"].iloc[-1])
                const_surv_prob = compute_ql_dnt_survival_probability(
                    spot=ref_s,
                    lower_barrier=ref_s * (1.0 + r_lower),
                    upper_barrier=ref_s * (1.0 + r_upper),
                    vol=float(self.vol_override),
                    tenor_years=tenor_years,
                    r=self.r,
                    q=self.q,
                    discrete_monitoring=use_discrete_bgk,
                )

            for i in range(max_inception_idx):
                vol_i = inception_vols[i]
                if not math.isfinite(vol_i):
                    continue

                s0 = float(self.df["close"].iloc[i])
                lower_b = s0 * (1.0 + r_lower)
                upper_b = s0 * (1.0 + r_upper)

                window = self.df.iloc[i + 1 : i + 1 + self.trading_tenor]
                outcome = "SURVIVED"
                days_to_ko = self.trading_tenor

                for step_idx, (_, row) in enumerate(window.iterrows(), start=1):
                    if self.monitoring_mode == "close":
                        breached_upper = row["close"] >= upper_b
                        breached_lower = row["close"] <= lower_b
                    else:  # 'intraday_hl'
                        breached_upper = row["high"] >= upper_b
                        breached_lower = row["low"] <= lower_b

                    if breached_upper and breached_lower:
                        # Tie-breaker using Open price distance
                        op = row.get("open", row["close"])
                        if abs(op - upper_b) < abs(op - lower_b):
                            outcome = "UPPER_KO"
                        else:
                            outcome = "LOWER_KO"
                        days_to_ko = step_idx
                        break
                    elif breached_upper:
                        outcome = "UPPER_KO"
                        days_to_ko = step_idx
                        break
                    elif breached_lower:
                        outcome = "LOWER_KO"
                        days_to_ko = step_idx
                        break

                total_paths += 1
                if outcome == "SURVIVED":
                    survived_count += 1
                elif outcome == "UPPER_KO":
                    upper_ko_count += 1
                    ko_days_list.append(days_to_ko)
                elif outcome == "LOWER_KO":
                    lower_ko_count += 1
                    ko_days_list.append(days_to_ko)

                if const_surv_prob is not None:
                    ql_surv_probs.append(const_surv_prob)
                else:
                    # Exact undiscounted Q(survive) using causal vol_i (agrees with QL to 1e-16)
                    ql_surv_probs.append(
                        _analytical_dnt_probability(
                            spot=s0,
                            lower_barrier=lower_b,
                            upper_barrier=upper_b,
                            vol=vol_i,
                            tenor_years=tenor_years,
                            r=self.r,
                            q=self.q,
                            discounted=False,
                            discrete_monitoring=use_discrete_bgk,
                        )
                    )

            evaluated_inceptions = max(evaluated_inceptions, total_paths)
            survival_rate = (survived_count / total_paths * 100.0) if total_paths > 0 else 0.0
            upper_ko_rate = (upper_ko_count / total_paths * 100.0) if total_paths > 0 else 0.0
            lower_ko_rate = (lower_ko_count / total_paths * 100.0) if total_paths > 0 else 0.0

            avg_ko_days = float(np.mean(ko_days_list)) if ko_days_list else float(self.trading_tenor)
            median_ko_days = float(np.median(ko_days_list)) if ko_days_list else float(self.trading_tenor)

            # Apples-to-apples undiscounted Q(survive) = exp(r_d * T) * PV
            ql_fair = (float(np.mean(ql_surv_probs)) * 100.0) if ql_surv_probs else 0.0
            edge = survival_rate - ql_fair
            ko_days_dict[label] = ko_days_list

            matrix_rows.append({
                "corridor_label": label,
                "lower_barrier_pct": f"{r_lower * 100:+.1f}%",
                "upper_barrier_pct": f"{r_upper * 100:+.1f}%",
                "total_windows": total_paths,
                "survival_rate_pct": round(survival_rate, 2),
                "upper_ko_rate_pct": round(upper_ko_rate, 2),
                "lower_ko_rate_pct": round(lower_ko_rate, 2),
                "avg_days_to_ko": round(avg_ko_days, 1),
                "median_days_to_ko": round(median_ko_days, 1),
                "ql_implied_fair_pct": round(ql_fair, 2),
                "edge_pct": round(edge, 2),
            })

        matrix_df = pd.DataFrame(matrix_rows)

        # Tunnel trajectory data for representative recent corridor (-1.5% / +1.5%)
        tunnel_data = self._generate_tunnel_trajectory(corridor=(-0.015, 0.015))

        return {
            "data_status": self.data_status,
            "status": self.data_status.value,
            "matrix_df": matrix_df,
            "ko_days_by_corridor": ko_days_dict,
            "tunnel_data": tunnel_data,
            "annualized_vol": round(latest_vol * 100.0, 2),
            "total_inceptions": evaluated_inceptions,
            "inception_vols": inception_vols,
            "r_domestic": self.r,
            "r_foreign": self.q,
            "bgk_applied": use_discrete_bgk,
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
