"""Institutional FX Options & Volatility Backtesting Engine.

Features:
- Multi-structure FX options & exotic pricing (16 standard structures + custom legs
  compatible with ``src.pricing.option_strategy_builder``).
- Exact Garman-Kohlhagen 2nd-order Greeks attribution (``Delta``, ``Gamma``, ``Vega``,
  ``Theta``, ``Vanna``, ``Volga``, ``Hedge/Carry``, ``TC``, ``Residual``) summing
  identically to daily MTM PnL.
- Total-variance-in-time surface interpolation (``sqrt(interp(sigma^2 * tau) / tau)``)
  and iterative sticky-delta Malz smile repricing.
- Exact ``USDXXX`` quote-to-USD (``/ spot``) and ``XXXUSD`` (``notional / S_entry``)
  reporting currency conversion.
- Strictly causal realized volatility, rolling z-score signals, 3-state Gaussian HMM
  volatility regimes, IS/OOS splits, and expanding/rolling walk-forward folds with
  mandatory warm-up bars.
- Zero-Mock fail-closed policy: missing spot or ATM vol returns ``DataStatus.UNAVAILABLE``
  with explicit warnings (never ``.fillna(10.0)``).

Conventions:
- Implied and realized vol in ``FXVolSurfaceBundle`` are in **decimal** (``0.085`` = 8.5%).
- ``stop_loss_pct_prem`` and ``take_profit_pct_prem`` are in **percentage points of
  initial entry premium** (e.g. ``50.0`` = 50% of entry premium).
- ``vol_tc_pts`` is half-spread transaction cost per leg in **vol points** (``0.15`` =
  0.15% vol = ``0.0015`` decimal sigma).
- ``spot_tc_bps`` is spot delta-hedge cost in **basis points** of traded spot notional.
- ``signal_gate`` directional rules:
  - ``direction == "long"``: enters ``+1`` when ``signal <= threshold`` for cheap-vol
    gates (``vrp_spread``, ``iv_hv_ratio``, ``iv_zscore``, ``bf25_zscore``, ``hmm_regime``),
    or ``signal >= threshold`` for ``rr25_zscore``.
  - ``direction == "short"``: enters ``-1`` when ``signal >= threshold`` for all gates.
  - ``direction == "signal"``: ``+1`` when ``signal < center - |thr|``, ``-1`` when
    ``signal > center + |thr|``, else flat (``center = 1.0`` for ``iv_hv_ratio``, else ``0.0``).
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
from scipy.stats import norm

from src.backtest.dnt_barrier_backtester import _analytical_dnt_probability
from src.backtest.manifest import BacktestRunManifest, build_run_manifest
from src.backtest.matrix.gk_pricer import (
    DAYS_PER_YEAR,
    EXPIRY_TAU_EPS,
    gk_price_and_greeks,
    interpolate_total_variance_vol,
    reprice_fixed_strike_mtm,
    solve_strike_from_delta,
)
from src.backtest.matrix.signal_regime import compute_causal_hmm_regimes
from src.backtest.matrix.types import normalize_fx_pair
from src.backtest.validation import deflated_sharpe_ratio
from src.data.access.types import DataStatus
from src.pricing.vanna_volga_exotics import (
    evaluate_bar_barrier_survival,
    mtm_fx_variance_swap,
    price_fx_variance_swap,
    vanna_volga_price_and_greeks,
)
from src.pricing.variance_calendar import build_forward_variance_schedule

TENOR_TO_YEARS: dict[str, float] = {
    "ON": 1.0 / 365.0,
    "1W": 7.0 / 365.0,
    "2W": 14.0 / 365.0,
    "1M": 30.0 / 365.0,
    "2M": 60.0 / 365.0,
    "3M": 91.0 / 365.0,
    "6M": 182.0 / 365.0,
    "9M": 273.0 / 365.0,
    "1Y": 1.0,
    "12M": 1.0,
}

TENOR_CAL_DAYS: dict[str, int] = {
    "ON": 1, "1W": 7, "2W": 14, "1M": 30, "2M": 60,
    "3M": 91, "6M": 182, "9M": 273, "1Y": 365, "12M": 365,
}

TENOR_TRADING_BARS: dict[str, int] = {
    "ON": 1, "1W": 5, "2W": 10, "1M": 21, "2M": 42,
    "3M": 63, "6M": 126, "9M": 189, "1Y": 252, "12M": 252,
}

CALENDAR_FAR_TENOR: dict[str, str] = {
    "ON": "1W", "1W": "1M", "2W": "1M", "1M": "3M",
    "2M": "6M", "3M": "6M", "6M": "1Y", "9M": "1Y", "1Y": "1Y",
}

SUPPORTED_STRUCTURES: tuple[str, ...] = (
    "ATM Straddle",
    "35D Strangle",
    "25D Strangle",
    "15D Strangle",
    "10D Strangle",
    "25D Risk Reversal",
    "10D Risk Reversal",
    "25D Butterfly",
    "Vanilla Call",
    "Vanilla Put",
    "Call Spread",
    "Put Spread",
    "Calendar Spread",
    "Seagull",
    "1x2 Ratio Call Spread",
    "1x2 Ratio Put Spread",
    "1x2 Call Backspread",
    "1x2 Put Backspread",
    "DNT Barrier",
    "Up-Out Call",
    "Down-Out Put",
    "European Digital Call",
    "European Digital Put",
    "One-Touch",
    "No-Touch",
    "Double One-Touch",
    "RKO Call",
    "RKO Put",
    "RKI Call",
    "RKI Put",
    "KIKO",
    "Variance Swap",
    "Custom",
)
ALL_STRUCTURES: tuple[str, ...] = SUPPORTED_STRUCTURES

STRUCTURE_TEMPLATES: dict[str, dict[str, str]] = {
    "ATM Straddle": {"category": "Vanilla", "payoff": "Long ATM Call + Long ATM Put"},
    "35D Strangle": {"category": "Vanilla", "payoff": "Long 35D Call + Long 35D Put"},
    "25D Strangle": {"category": "Vanilla", "payoff": "Long 25D Call + Long 25D Put"},
    "15D Strangle": {"category": "Vanilla", "payoff": "Long 15D Call + Long 15D Put"},
    "10D Strangle": {"category": "Vanilla", "payoff": "Long 10D Call + Long 10D Put"},
    "25D Risk Reversal": {"category": "Skew", "payoff": "Long 25D Call + Short 25D Put"},
    "10D Risk Reversal": {"category": "Skew", "payoff": "Long 10D Call + Short 10D Put"},
    "25D Butterfly": {"category": "Convexity", "payoff": "Long 25D Strangle + Short ATM Straddle"},
    "Vanilla Call": {"category": "Vanilla", "payoff": "Long 50D Call"},
    "Vanilla Put": {"category": "Vanilla", "payoff": "Long 50D Put"},
    "Call Spread": {"category": "Vertical", "payoff": "Long 50D Call + Short 25D Call"},
    "Put Spread": {"category": "Vertical", "payoff": "Long 50D Put + Short 25D Put"},
    "Calendar Spread": {"category": "Term", "payoff": "Short Near ATM Straddle + Long Far ATM Straddle"},
    "Seagull": {"category": "Desk Multi-Leg", "payoff": "Long 50D Call + Short 25D Call + Short 25D Put"},
    "1x2 Ratio Call Spread": {"category": "Desk Multi-Leg", "payoff": "+1 50D Call / -2 25D Calls"},
    "1x2 Ratio Put Spread": {"category": "Desk Multi-Leg", "payoff": "+1 50D Put / -2 25D Puts"},
    "1x2 Call Backspread": {"category": "Desk Multi-Leg", "payoff": "-1 50D Call / +2 25D Calls"},
    "1x2 Put Backspread": {"category": "Desk Multi-Leg", "payoff": "-1 50D Put / +2 25D Puts"},
    "DNT Barrier": {"category": "Exotic Binary", "payoff": "Double No-Touch Corridor"},
    "Up-Out Call": {"category": "Exotic Barrier", "payoff": "Reverse Up-and-Out ATM Call"},
    "Down-Out Put": {"category": "Exotic Barrier", "payoff": "Reverse Down-and-Out ATM Put"},
    "European Digital Call": {"category": "Exotic Binary", "payoff": "Cash-or-Nothing 50D Call"},
    "European Digital Put": {"category": "Exotic Binary", "payoff": "Cash-or-Nothing 50D Put"},
    "One-Touch": {"category": "Exotic Binary", "payoff": "Single-Barrier Upper One-Touch"},
    "No-Touch": {"category": "Exotic Binary", "payoff": "Single-Barrier Upper No-Touch"},
    "Double One-Touch": {"category": "Exotic Binary", "payoff": "Double-Barrier One-Touch"},
    "RKO Call": {"category": "Exotic Barrier", "payoff": "Reverse Up-and-Out 50D Call"},
    "RKO Put": {"category": "Exotic Barrier", "payoff": "Reverse Down-and-Out 50D Put"},
    "RKI Call": {"category": "Exotic Barrier", "payoff": "Reverse Up-and-In 50D Call"},
    "RKI Put": {"category": "Exotic Barrier", "payoff": "Reverse Down-and-In 50D Put"},
    "KIKO": {"category": "Exotic Barrier", "payoff": "Knock-In Knock-Out 50D Call"},
    "Variance Swap": {"category": "Variance", "payoff": "Demeterfi Log-Contract Variance Swap"},
    "Custom": {"category": "Custom", "payoff": "User-Defined Multi-Leg Book"},
}

REGIME_TIER_MAP: dict[str, str] = {
    "Low": "Low",
    "Normal": "Mid",
    "Crisis": "High",
}

_DAILY_COLS: tuple[str, ...] = (
    "date", "spot", "equity_usd", "equity_pct", "drawdown_pct",
    "pnl_usd", "pnl_pct", "daily_ret", "opt_mtm_change_usd",
    "pnl_delta", "pnl_gamma", "pnl_vega", "pnl_theta", "pnl_vanna",
    "pnl_volga", "pnl_hedge_carry", "pnl_tc", "pnl_residual", "residual_ratio",
    "net_delta", "option_delta", "net_vega", "iv_atm", "hv21",
    "signal_val", "regime", "is_oos_flag", "active_event", "active_cohorts",
)

_TRADE_COLS: tuple[str, ...] = (
    "cohort_id", "pair", "structure", "direction", "tenor",
    "entry_date", "exit_date", "expiry_date", "hold_bars",
    "entry_spot", "exit_spot", "strikes", "atm_strike",
    "entry_iv_pct", "exit_iv_pct", "iv_change_pts",
    "entry_prem_pct", "signed_entry_prem_pct", "entry_prem_pips",
    "be_pre_cost_pct", "be_post_cost_pct",
    "realized_move_pct", "realized_move_vs_strike_pct", "max_excursion_pct",
    "hv21_entry_pct", "hv21_implied_move_pct", "hv21_1sigma_move_pct",
    "realized_to_be_ratio", "beat_be", "exit_reason", "event_tag",
    "regime_entry", "is_oos_flag", "survival_weight",
    "gross_pnl_usd", "tc_usd", "net_pnl_usd", "gross_pnl_pct", "net_pnl_pct",
)

_WF_COLS: tuple[str, ...] = (
    "fold", "mode", "warmup_bars", "is_start", "is_end", "oos_start", "oos_end",
    "is_days", "oos_days", "is_trades", "oos_trades",
    "is_sharpe", "oos_sharpe", "is_return_pct", "oos_return_pct",
    "oos_max_dd_pct", "oos_be_beat_rate_pct", "oos_is_decay",
)

_EVENT_COLS: tuple[str, ...] = (
    "event_type", "n_trades", "n_days", "mean_pnl_usd", "mean_pnl_pct",
    "total_pnl_usd", "win_rate_pct", "mean_iv_change_pts",
    "avg_realized_to_be", "be_beat_rate_pct",
)

_REGIME_COLS: tuple[str, ...] = (
    "regime", "regime_tier", "n_days", "pct_days", "ann_return_pct",
    "ann_vol_pct", "sharpe", "total_pnl_usd", "mean_daily_pnl_usd",
    "n_trades", "win_rate_pct", "be_beat_rate_pct",
)

_SQRT_2_OVER_PI: float = math.sqrt(2.0 / math.pi)
_SQRT_252: float = math.sqrt(252.0)


@dataclass
class FXVolBacktestConfig:
    """Configuration for single-pair FX options & volatility backtesting."""

    pair: str = "USDJPY"
    structure: str = "ATM Straddle"
    custom_legs: list[dict[str, Any]] | None = None
    direction: str = "long"
    tenor: str = "1M"
    hold_mode: str = "expiry"
    hold_days: int = 21
    delta_hedge: str = "daily"
    hedge_band: float = 0.05
    signal_gate: str = "none"
    signal_threshold: float = 0.0
    hv_window: int = 21
    hv_estimator: str = "close_to_close"
    event_types: Sequence[str] | None = None
    event_pre_days: int = 2
    event_post_days: int = 1
    stop_loss_pct_prem: float | None = None
    take_profit_pct_prem: float | None = None
    vol_tc_pts: float = 0.15
    spot_tc_bps: float = 1.0
    notional_usd: float = 10_000_000.0
    is_ratio: float = 0.70
    split_date: dt.date | str | None = None
    wf_mode: str = "expanding"
    wf_folds: int = 4
    use_asia_bfix: bool = False
    bfix_cut: str | None = None
    start_date: dt.date | str | None = None
    end_date: dt.date | str | None = None
    premium_adjusted: bool = False
    forward_delta: bool = False
    dnt_corridor_pct: float = 0.02
    ko_barrier_pct: float = 0.03
    # V2 Phase 2 Extensions (100% backward-compatible trailing defaults)
    val_cut: str = "BGN"
    strict_cut: bool = False
    use_variance_calendar: bool = False
    weekend_weight: float = 0.25
    smile_dynamics: str = "sticky_delta"
    pricing_mode: str = "vanna_volga"
    vv_attenuation: str | float = "analytical"
    sizing_mode: str = "fixed_notional"
    target_vega_usd: float = 25_000.0
    target_gamma_theta_usd: float = 10_000.0
    premium_budget_usd: float = 50_000.0
    ww_risk_aversion: float = 1.0
    use_bfix_tn_funding: bool = False
    dynamic_tc_regime: bool = False


@dataclass
class FXVolBacktestResult:
    """Complete output of an FX options & volatility backtest execution."""

    daily_df: pd.DataFrame
    trades_df: pd.DataFrame
    metrics_full: dict[str, Any]
    metrics_is: dict[str, Any]
    metrics_oos: dict[str, Any]
    wf_folds_df: pd.DataFrame
    event_breakdown_df: pd.DataFrame
    regime_breakdown_df: pd.DataFrame
    data_status: str
    warnings: list[str] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)
    trade_paths: dict[int, pd.DataFrame] = field(default_factory=dict)
    manifest: BacktestRunManifest | None = None


@dataclass
class _LegSpec:
    kind: str  # "vanilla"|"call_ko"|"put_ko"|"dnt"|"forward"|"digital"|"ot"|"nt"|"dot"|"rko"|"rki"|"kiko"|"var_swap"
    is_call: bool
    weight: float
    target_delta: float | None = None
    moneyness_ratio: float | None = None
    abs_strike: float | None = None
    barrier_ratio: float | None = None
    lower_ratio: float | None = None
    upper_ratio: float | None = None
    ki_ratio: float | None = None
    ko_ratio: float | None = None
    tenor_override: str | None = None
    payout_scale: float = 1.0
    exotic_type: str | None = None


@dataclass
class _OpenLeg:
    kind: str
    is_call: bool
    weight: float
    strike: float
    expiry_date: pd.Timestamp
    barrier: float | None = None
    lower_bar: float | None = None
    upper_bar: float | None = None
    ki_barrier: float | None = None
    ko_barrier: float | None = None
    payout_quote: float = 1.0
    exotic_type: str | None = None
    survival_weight: float = 1.0
    ki_survival_weight: float = 1.0
    ko_survival_weight: float = 1.0
    target_delta_ref: float = 0.50
    entry_spot_anchor: float = 0.0
    entry_atm_anchor: float = 0.0
    entry_sigma_k: float = 0.0
    is_var_swap: bool = False
    var_strike: float = 0.0
    var_notional_per_spot: float = 0.0
    var_realized_sq_sum: float = 0.0
    var_obs_count: int = 0
    var_total_days: int = 30
    last_state: dict[str, float] = field(default_factory=dict)
    knocked_out: bool = False


@dataclass
class _OpenCohort:
    cohort_id: int
    entry_idx: int
    entry_date: pd.Timestamp
    planned_exit_idx: int
    expiry_date: pd.Timestamp
    direction_label: str
    direction_sign: float
    scale: float
    entry_spot: float
    entry_iv: float
    hv21_entry: float
    tau_entry: float
    entry_prem_signed_q: float
    entry_prem_abs_q: float
    open_tc_q: float
    cum_tc_q: float
    cum_gross_usd: float
    cum_tc_usd: float
    hedge_pos: float
    max_excursion_pct: float
    event_tag: str
    regime_entry: str
    be_pre_cost_pct: float
    atm_strike: float
    strikes_label: str
    survival_weight: float = 1.0
    entry_vega_abs_q: float = 0.0
    legs: list[_OpenLeg] = field(default_factory=list)
    path_rows: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class _SurfaceArrays:
    pair: str
    dates: pd.DatetimeIndex
    date_ordinals: np.ndarray
    spot: np.ndarray
    high: np.ndarray
    low: np.ndarray
    has_ohlc_bar: np.ndarray
    rd: np.ndarray
    rf: np.ndarray
    pillar_taus: np.ndarray
    pillar_names: tuple[str, ...]
    atm: np.ndarray
    rr25: np.ndarray
    bf25: np.ndarray
    rr10: np.ndarray
    bf10: np.ndarray
    base_ccy: str
    quote_ccy: str
    pip_scale: float
    warnings: list[str]
    data_status: str
    freshness_date: str | None
    coverage_pct: float
    bundle_provenance: dict[str, Any]


# ---------------------------------------------------------------------------
# Currency, Barrier & Surface Interpolation Helpers
# ---------------------------------------------------------------------------


def _pair_pip_scale(pair: str) -> float:
    clean = normalize_fx_pair(pair)
    base, quote = clean[:3], clean[3:6] if len(clean) >= 6 else ""
    if base in {"XAU", "XAG"}:
        return 100.0
    if quote in {"JPY", "HUF", "THB", "TWD", "PHP"}:
        return 100.0
    if quote in {"KRW", "IDR", "VND", "CLP", "COP"}:
        return 1.0
    return 10000.0


def _quote_to_usd_factor(base: str, quote: str, s_curr: float, s_entry: float, notional_usd: float, scale: float) -> float:
    """Convert quote-ccy-per-1-base value into reporting USD."""
    eff_notional = notional_usd * scale
    if quote == "USD":
        return eff_notional / max(s_entry, 1e-8)
    # USDXXX (exact) and cross pairs (base-notional proxy with explicit warning)
    return eff_notional / max(s_curr, 1e-8)


def compute_whalley_wilmott_band(
    spot: float,
    gamma: float,
    spot_tc_frac: float,
    risk_aversion: float = 1.0,
    rd: float = 0.0,
    tau: float = 1.0 / 12.0,
) -> float:
    """Whalley-Wilmott (1997) asymptotic no-trade delta half-band:

        H_WW = ((1.5 * exp(-r_d * tau) * lambda * S * Gamma^2) / gamma_aversion) ** (1/3)

    where ``lambda`` is proportional one-way spot cost (`spot_tc_bps * 1e-4`), ``S`` is spot,
    ``Gamma`` is ``d^2V / dS^2``, and ``gamma_aversion`` is absolute risk aversion (> 0).
    """
    s_val = float(spot)
    g_abs = abs(float(gamma))
    lam = max(0.0, float(spot_tc_frac))
    ra = float(risk_aversion)
    if ra <= 0.0 or not math.isfinite(ra):
        raise ValueError(f"ww_risk_aversion must be finite and positive, got {risk_aversion!r}")
    if not (math.isfinite(s_val) and s_val > 0.0 and math.isfinite(g_abs) and math.isfinite(lam)):
        return 0.0
    if g_abs <= 0.0 or lam <= 0.0:
        return 0.0
    df = math.exp(-float(rd) * max(0.0, float(tau)))
    num = 1.5 * df * lam * s_val * (g_abs * g_abs)
    return float((num / ra) ** (1.0 / 3.0))


def compute_dynamic_vega_spread_mult(
    delta_abs: float,
    regime_label: str = "Normal",
) -> float:
    """Regime- & wing-scaled vega bid-ask spread multiplier (monotonic: 10D > 25D > ATM; Crisis > Normal)."""
    d_val = 0.50 if delta_abs is None or not math.isfinite(float(delta_abs)) else float(delta_abs)
    d_clamped = min(0.99, max(0.01, abs(d_val)))
    wing_dist = abs(0.50 - d_clamped) / 0.25  # ATM=0.0, 25D=1.0, 10D=1.6
    wing_mult = 1.0 + 0.35 * wing_dist + 0.15 * (wing_dist * wing_dist)

    reg_u = str(regime_label or "Normal").strip().lower()
    if reg_u in ("crisis", "high", "stress"):
        reg_mult = 1.75
    elif reg_u in ("elevated", "stressed", "medium_high"):
        reg_mult = 1.35
    elif reg_u in ("low", "calm"):
        reg_mult = 0.85
    else:
        reg_mult = 1.00
    return float(wing_mult * reg_mult)


def load_bfix_tn_series(
    pair: str,
    dates: pd.DatetimeIndex,
    *,
    bfix_cut: str | None = None,
    bfix_tn_map: Mapping[str, pd.Series] | None = None,
) -> tuple[pd.Series | None, list[str]]:
    """Load morning BFIX T/N swap points (in pips) aligned to ``dates``, or fail gracefully with warning."""
    clean_pair = normalize_fx_pair(pair)
    warns: list[str] = []

    def _align_ser(raw: pd.Series) -> pd.Series | None:
        s = pd.to_numeric(raw, errors="coerce").dropna()
        if s.empty:
            return None
        s = s.copy()
        s.index = pd.DatetimeIndex(pd.to_datetime(s.index)).normalize()
        if getattr(s.index, "tz", None) is not None:
            s.index = s.index.tz_convert("UTC").tz_localize(None)
        s = s[~s.index.duplicated(keep="last")].sort_index()
        union = s.index.union(dates.normalize()).sort_values()
        aligned = s.reindex(union).ffill().reindex(dates.normalize())
        aligned.index = dates
        if aligned.dropna().empty:
            return None
        return aligned.astype(float)

    if bfix_tn_map is not None:
        for key, ser in bfix_tn_map.items():
            if normalize_fx_pair(key) == clean_pair and isinstance(ser, pd.Series):
                aligned = _align_ser(ser)
                if aligned is not None:
                    return aligned, warns

    try:
        from src.data import unified_dao
        from src.data.access.types import AccessPolicy
        from src.data.fx_bfix_windows import build_bfix_fwd_tickers, get_bfix_hub_window

        hub = get_bfix_hub_window(clean_pair)
        cut = str(bfix_cut or hub.primary_cut).strip().upper()
        tickers = build_bfix_fwd_tickers(clean_pair, "TN", cut)
        if tickers:
            res = unified_dao.market.history(
                symbols=tuple(tickers),
                start=(dates[0] - pd.Timedelta(days=10)).date(),
                end=dates[-1].date(),
                fields=("close_price",),
                policy=AccessPolicy.ANALYSIS,
            )
            df = getattr(res, "data", None)
            if isinstance(df, pd.DataFrame) and not df.empty:
                for tkr in tickers:
                    if tkr in df.columns:
                        aligned = _align_ser(df[tkr])
                        if aligned is not None:
                            return aligned, warns
    except Exception:
        pass

    warns.append(
        f"{clean_pair}: realized BFIX T/N roll points unavailable; falling back to (rd - rf) hedge carry."
    )
    return None, warns


def _price_single_barrier_ko(
    spot: float,
    strike: float,
    barrier: float,
    tau: float,
    rd: float,
    rf: float,
    sigma: float,
    is_call: bool,
) -> float:
    """Closed-form Reiner-Rubinstein (1991) continuous Up-Out Call / Down-Out Put."""
    if not all(math.isfinite(x) for x in (spot, strike, barrier, tau, rd, rf, sigma)):
        return float("nan")
    if spot <= 0.0 or strike <= 0.0 or barrier <= 0.0:
        return float("nan")
    if is_call and (spot >= barrier or strike >= barrier):
        return 0.0
    if (not is_call) and (spot <= barrier or strike <= barrier):
        return 0.0
    if tau <= EXPIRY_TAU_EPS:
        return max(spot - strike, 0.0) if is_call else max(strike - spot, 0.0)

    sig = float(np.clip(sigma, 1e-4, 5.0))
    st = sig * math.sqrt(tau)
    b = rd - rf
    lam = (b + 0.5 * sig * sig) / (sig * sig)
    df_f = math.exp(-rf * tau)
    df_d = math.exp(-rd * tau)

    x1 = math.log(spot / strike) / st + lam * st
    x2 = math.log(spot / barrier) / st + lam * st
    y1 = math.log((barrier * barrier) / (spot * strike)) / st + lam * st
    y2 = math.log(barrier / spot) / st + lam * st

    log_hs = math.log(barrier / spot)
    p1 = math.exp(float(np.clip(2.0 * lam * log_hs, -700.0, 700.0)))
    p2 = math.exp(float(np.clip((2.0 * lam - 2.0) * log_hs, -700.0, 700.0)))

    phi = 1.0 if is_call else -1.0
    eta = -1.0 if is_call else 1.0

    term_a = phi * spot * df_f * norm.cdf(phi * x1) - phi * strike * df_d * norm.cdf(phi * (x1 - st))
    term_b = phi * spot * df_f * norm.cdf(phi * x2) - phi * strike * df_d * norm.cdf(phi * (x2 - st))
    term_c = phi * spot * df_f * p1 * norm.cdf(eta * y1) - phi * strike * df_d * p2 * norm.cdf(eta * (y1 - st))
    term_d = phi * spot * df_f * p1 * norm.cdf(eta * y2) - phi * strike * df_d * p2 * norm.cdf(eta * (y2 - st))
    return float(max(0.0, term_a - term_b + term_c - term_d))


def _fd_greeks_from_pricer(
    price_fn: Any,
    spot: float,
    tau: float,
    rd: float,
    rf: float,
    sigma: float,
) -> dict[str, float]:
    """Central finite-difference 1st & 2nd order Greeks matching ``gk_price_and_greeks`` keys."""
    p0 = float(price_fn(spot, tau, rd, rf, sigma))
    if not math.isfinite(p0) or tau <= EXPIRY_TAU_EPS:
        return {
            "price": p0, "delta": 0.0, "gamma": 0.0, "vega": 0.0, "vega_raw": 0.0,
            "theta": 0.0, "theta_annual": 0.0, "vanna": 0.0, "volga": 0.0,
            "rho_d": 0.0, "rho_f": 0.0, "sigma_used": sigma,
        }
    hs = max(1e-5 * spot, 1e-8)
    hv = max(1e-4, 1e-3 * sigma)
    ht = min(1e-4, 0.25 * tau)
    hr = 1e-4

    ps_p = float(price_fn(spot + hs, tau, rd, rf, sigma))
    ps_m = float(price_fn(spot - hs, tau, rd, rf, sigma))
    pv_p = float(price_fn(spot, tau, rd, rf, sigma + hv))
    pv_m = float(price_fn(spot, tau, rd, rf, max(1e-4, sigma - hv)))
    pt_p = float(price_fn(spot, tau + ht, rd, rf, sigma))
    pt_m = float(price_fn(spot, max(EXPIRY_TAU_EPS, tau - ht), rd, rf, sigma))
    pp = float(price_fn(spot + hs, tau, rd, rf, sigma + hv))
    pm = float(price_fn(spot + hs, tau, rd, rf, max(1e-4, sigma - hv)))
    mp = float(price_fn(spot - hs, tau, rd, rf, sigma + hv))
    mm = float(price_fn(spot - hs, tau, rd, rf, max(1e-4, sigma - hv)))
    prd_p = float(price_fn(spot, tau, rd + hr, rf, sigma))
    prd_m = float(price_fn(spot, tau, rd - hr, rf, sigma))
    prf_p = float(price_fn(spot, tau, rd, rf + hr, sigma))
    prf_m = float(price_fn(spot, tau, rd, rf - hr, sigma))

    dv_eff = (sigma + hv) - max(1e-4, sigma - hv)
    dt_eff = (tau + ht) - max(EXPIRY_TAU_EPS, tau - ht)
    vega_raw = (pv_p - pv_m) / dv_eff
    theta_ann = -(pt_p - pt_m) / dt_eff
    return {
        "price": p0,
        "delta": (ps_p - ps_m) / (2.0 * hs),
        "gamma": (ps_p - 2.0 * p0 + ps_m) / (hs * hs),
        "vega": 0.01 * vega_raw,
        "vega_raw": vega_raw,
        "theta": theta_ann / DAYS_PER_YEAR,
        "theta_annual": theta_ann,
        "vanna": (pp - pm - mp + mm) / (2.0 * hs * dv_eff),
        "volga": (pv_p - 2.0 * p0 + pv_m) / ((0.5 * dv_eff) ** 2),
        "rho_d": (prd_p - prd_m) / (2.0 * hr),
        "rho_f": (prf_p - prf_m) / (2.0 * hr),
        "sigma_used": sigma,
    }


def _interp_linear_pillar(tau: float, pillar_taus: np.ndarray, row: np.ndarray) -> float:
    mask = np.isfinite(pillar_taus) & np.isfinite(row) & (pillar_taus > 0.0)
    if not np.any(mask):
        return float("nan")
    return float(np.interp(tau, pillar_taus[mask], row[mask]))


def _surface_quotes_at(
    surf: _SurfaceArrays, t: int, tau: float
) -> tuple[float, float, float, float | None, float | None]:
    atm = float(interpolate_total_variance_vol(tau, surf.pillar_taus, surf.atm[t]))
    rr25 = _interp_linear_pillar(tau, surf.pillar_taus, surf.rr25[t])
    bf25 = _interp_linear_pillar(tau, surf.pillar_taus, surf.bf25[t])
    rr10_v = _interp_linear_pillar(tau, surf.pillar_taus, surf.rr10[t])
    bf10_v = _interp_linear_pillar(tau, surf.pillar_taus, surf.bf10[t])
    return (
        atm,
        rr25 if math.isfinite(rr25) else 0.0,
        bf25 if math.isfinite(bf25) else 0.0,
        rr10_v if math.isfinite(rr10_v) else None,
        bf10_v if math.isfinite(bf10_v) else None,
    )


# ---------------------------------------------------------------------------
# Causal Realized Volatility, Signals & Event Tagging
# ---------------------------------------------------------------------------


def _compute_causal_rv(
    spot: pd.Series,
    ohlc: pd.DataFrame | None,
    window: int,
    estimator: str,
    causal_shift: int = 0,
) -> pd.Series:
    """Delegate to ``fx_vol_surface_loader.compute_realized_vol_21d`` or compute identically."""
    try:
        from src.data.fx_vol_surface_loader import compute_realized_vol_21d

        return compute_realized_vol_21d(
            spot, ohlc=ohlc, window=window, estimator=estimator, causal_shift=causal_shift
        )
    except Exception:
        pass

    win = max(2, int(window))
    est = str(estimator or "close_to_close").strip().lower()
    s = pd.to_numeric(spot, errors="coerce").astype(float)
    s = s.where(s > 0.0)

    if est in {"parkinson", "garman_klass"} and ohlc is not None and not ohlc.empty:
        cols = {c.lower(): c for c in ohlc.columns}
        if "high" in cols and "low" in cols:
            hi = pd.to_numeric(ohlc[cols["high"]], errors="coerce").reindex(s.index).where(lambda x: x > 0.0)
            lo = pd.to_numeric(ohlc[cols["low"]], errors="coerce").reindex(s.index).where(lambda x: x > 0.0)
            hl = np.log(hi / lo)
            if est == "parkinson":
                var = (hl ** 2) / (4.0 * math.log(2.0))
                rv = np.sqrt(var.rolling(win, min_periods=win).mean().clip(lower=0.0)) * _SQRT_252
                return rv.shift(causal_shift) if causal_shift > 0 else rv
            if "open" in cols and "close" in cols:
                op = pd.to_numeric(ohlc[cols["open"]], errors="coerce").reindex(s.index).where(lambda x: x > 0.0)
                cl = pd.to_numeric(ohlc[cols["close"]], errors="coerce").reindex(s.index).where(lambda x: x > 0.0)
                co = np.log(cl / op)
                var = 0.5 * (hl ** 2) - (2.0 * math.log(2.0) - 1.0) * (co ** 2)
                rv = np.sqrt(var.rolling(win, min_periods=win).mean().clip(lower=0.0)) * _SQRT_252
                return rv.shift(causal_shift) if causal_shift > 0 else rv

    log_ret = np.log(s / s.shift(1))
    rv = log_ret.rolling(win, min_periods=win).std(ddof=1) * _SQRT_252
    return rv.shift(causal_shift) if causal_shift > 0 else rv


def _causal_rolling_zscore(series: pd.Series, window: int = 252, min_periods: int = 60) -> pd.Series:
    mp = min(window, max(5, min_periods))
    roll = series.rolling(window=window, min_periods=mp)
    mu = roll.mean()
    sd = roll.std(ddof=1)
    valid = mu.notna() & sd.notna() & (sd > 1e-12)
    z = (series - mu) / sd.where(sd > 1e-12, np.nan)
    return z.where(valid, np.nan).replace([np.inf, -np.inf], np.nan)


def _compute_signal_series(
    gate: str,
    iv_atm: pd.Series,
    hv21_sig: pd.Series,
    rr25: pd.Series,
    bf25: pd.Series,
    regimes: pd.Series,
) -> np.ndarray:
    g = str(gate or "none").strip().lower()
    n = len(iv_atm)
    if g == "none":
        return np.zeros(n, dtype=float)
    if g == "vrp_spread":
        return ((iv_atm - hv21_sig) * 100.0).to_numpy(dtype=float)
    if g == "iv_hv_ratio":
        safe_hv = hv21_sig.where(hv21_sig > 1e-8, np.nan)
        return (iv_atm / safe_hv).to_numpy(dtype=float)
    if g == "iv_zscore":
        return _causal_rolling_zscore(iv_atm, 252, 60).to_numpy(dtype=float)
    if g == "rr25_zscore":
        return _causal_rolling_zscore(rr25, 252, 60).to_numpy(dtype=float)
    if g == "bf25_zscore":
        return _causal_rolling_zscore(bf25, 252, 60).to_numpy(dtype=float)
    if g == "hmm_regime":
        mapped = regimes.map({"Low": -1.0, "Normal": 0.0, "Crisis": 1.0}).astype(float)
        return mapped.to_numpy(dtype=float)
    return np.full(n, np.nan, dtype=float)


def _evaluate_entry_direction(config: FXVolBacktestConfig, sig_val: float) -> float:
    """Return ``+1.0`` (long), ``-1.0`` (short), or ``0.0`` (skip entry)."""
    direction = str(config.direction or "long").strip().lower()
    gate = str(config.signal_gate or "none").strip().lower()
    thr = float(config.signal_threshold)

    if gate == "none":
        return -1.0 if direction == "short" else 1.0
    if not math.isfinite(sig_val):
        return 0.0

    if direction == "signal":
        center = 1.0 if gate == "iv_hv_ratio" else 0.0
        band = abs(thr)
        if sig_val < center - band:
            return 1.0
        if sig_val > center + band:
            return -1.0
        return 0.0
    if direction == "short":
        return -1.0 if sig_val >= thr else 0.0
    # direction == "long"
    if gate == "rr25_zscore":
        return 1.0 if sig_val >= thr else 0.0
    return 1.0 if sig_val <= thr else 0.0


def _build_event_maps(
    dates: pd.DatetimeIndex,
    event_types: Sequence[str] | None,
    pre_days: int,
    post_days: int,
) -> tuple[list[str], dict[int, tuple[int, str]], list[tuple[int, str]]]:
    """Return per-bar active_event labels, event_only entry map, and event index list."""
    n = len(dates)
    active = [""] * n
    entry_map: dict[int, tuple[int, str]] = {}
    event_idx_list: list[tuple[int, str]] = []
    if n == 0:
        return active, entry_map, event_idx_list

    try:
        from src.core.economic_calendar import get_events

        types_arg = list(event_types) if event_types else None
        events = get_events(
            start=dates[0].date() - dt.timedelta(days=10),
            end=dates[-1].date() + dt.timedelta(days=10),
            types=types_arg,
            try_bloomberg=False,
        )
    except Exception:
        return active, entry_map, event_idx_list

    pre = max(0, int(pre_days))
    post = max(0, int(post_days))
    active_sets: list[list[str]] = [[] for _ in range(n)]
    norm_dates = dates.normalize()

    for ev in events:
        ev_ts = pd.Timestamp(ev.dt.date())
        pos = int(norm_dates.searchsorted(ev_ts, side="left"))
        if pos >= n:
            continue
        if (norm_dates[pos] - ev_ts).days > 4:
            continue
        ev_type = str(ev.event_type)
        event_idx_list.append((pos, ev_type))
        lo = max(0, pos - pre)
        hi = min(n - 1, pos + post)
        for j in range(lo, hi + 1):
            if ev_type not in active_sets[j]:
                active_sets[j].append(ev_type)
        if lo < hi and lo not in entry_map:
            entry_map[lo] = (hi, ev_type)

    active = [",".join(tags) for tags in active_sets]
    return active, entry_map, event_idx_list


# ---------------------------------------------------------------------------
# Structure Specification & Custom Leg Parsing
# ---------------------------------------------------------------------------


def _parse_custom_legs(custom_legs: Sequence[Mapping[str, Any]] | None) -> list[_LegSpec]:
    if not custom_legs:
        return []
    specs: list[_LegSpec] = []
    for raw in custom_legs:
        ltype = str(raw.get("type", raw.get("option_type", "call"))).strip().lower()
        side = str(raw.get("direction", raw.get("side", "buy"))).strip().lower()
        qty = float(raw.get("quantity", raw.get("qty", 1.0)))
        if "weight" in raw and raw["weight"] is not None:
            weight = float(raw["weight"])
        else:
            weight = qty * (-1.0 if side in {"sell", "short", "-1"} else 1.0)
        ref_spot = raw.get("ref_spot")
        ref_val = float(ref_spot) if ref_spot is not None and float(ref_spot) > 0 else None
        strike = raw.get("strike")
        strike_val = float(strike) if strike is not None and float(strike) > 0 else None
        m_ratio = raw.get("moneyness_ratio")
        ratio_val = float(m_ratio) if m_ratio is not None and float(m_ratio) > 0 else (
            strike_val / ref_val if (strike_val is not None and ref_val is not None) else None
        )
        t_delta = raw.get("target_delta")
        delta_val = float(t_delta) if t_delta is not None else None
        tenor_ov = str(raw["tenor"]).upper() if raw.get("tenor") else None

        barrier = raw.get("barrier")
        bar_ratio = float(barrier) / ref_val if (barrier is not None and ref_val is not None) else None
        if bar_ratio is None and barrier is not None and strike_val is not None and strike_val > 0:
            bar_ratio = float(barrier) / strike_val

        if ltype == "dnt":
            lb = float(raw.get("lower_bar", 98.0))
            ub = float(raw.get("upper_bar", 102.0))
            base_r = ref_val if ref_val is not None else (0.5 * (lb + ub) if (lb + ub) > 0 else 100.0)
            specs.append(_LegSpec(
                kind="dnt", is_call=True, weight=weight,
                lower_ratio=lb / base_r, upper_ratio=ub / base_r,
                tenor_override=tenor_ov, payout_scale=float(raw.get("payout_scale", 1.0)),
            ))
        elif ltype in {"call_ko", "call_eko", "call_wko"}:
            specs.append(_LegSpec(
                kind="call_ko", is_call=True, weight=weight, target_delta=delta_val,
                moneyness_ratio=ratio_val, abs_strike=strike_val,
                barrier_ratio=bar_ratio or 1.03, tenor_override=tenor_ov,
            ))
        elif ltype in {"put_ko", "put_eko", "put_wko"}:
            specs.append(_LegSpec(
                kind="put_ko", is_call=False, weight=weight, target_delta=delta_val,
                moneyness_ratio=ratio_val, abs_strike=strike_val,
                barrier_ratio=bar_ratio or 0.97, tenor_override=tenor_ov,
            ))
        elif ltype in {"long_forward", "short_forward", "forward"}:
            sgn = -1.0 if ltype == "short_forward" else 1.0
            specs.append(_LegSpec(
                kind="forward", is_call=True, weight=weight * sgn,
                moneyness_ratio=ratio_val or 1.0, abs_strike=strike_val, tenor_override=tenor_ov,
            ))
        elif ltype in {"digital_call", "binary_call", "digital_put", "binary_put"}:
            is_c = "call" in ltype
            specs.append(_LegSpec(
                kind="digital", is_call=is_c, weight=weight,
                target_delta=delta_val, moneyness_ratio=ratio_val, abs_strike=strike_val,
                tenor_override=tenor_ov, payout_scale=float(raw.get("payout_scale", 1.0)),
                exotic_type="digital_call" if is_c else "digital_put",
            ))
        elif ltype in {"ot", "one_touch", "nt", "no_touch"}:
            is_nt = ltype in {"nt", "no_touch"}
            specs.append(_LegSpec(
                kind="nt" if is_nt else "ot", is_call=True, weight=weight,
                barrier_ratio=bar_ratio or 1.03, tenor_override=tenor_ov,
                payout_scale=float(raw.get("payout_scale", 1.0)),
                exotic_type="nt" if is_nt else "ot",
            ))
        elif ltype in {"dot", "double_one_touch"}:
            lb = float(raw.get("lower_bar", 98.0))
            ub = float(raw.get("upper_bar", 102.0))
            base_r = ref_val if ref_val is not None else (0.5 * (lb + ub) if (lb + ub) > 0 else 100.0)
            specs.append(_LegSpec(
                kind="dot", is_call=True, weight=weight,
                lower_ratio=lb / base_r, upper_ratio=ub / base_r,
                tenor_override=tenor_ov, payout_scale=float(raw.get("payout_scale", 1.0)),
                exotic_type="dot",
            ))
        elif ltype in {"rko", "rki"}:
            is_c = "put" not in str(raw.get("option_type", raw.get("call_put", "call"))).lower()
            specs.append(_LegSpec(
                kind=ltype, is_call=is_c, weight=weight, target_delta=delta_val,
                moneyness_ratio=ratio_val, abs_strike=strike_val,
                barrier_ratio=bar_ratio or (1.03 if is_c else 0.97),
                tenor_override=tenor_ov, exotic_type=ltype,
            ))
        elif ltype == "kiko":
            ki_v = float(raw.get("ki_barrier", 98.0))
            ko_v = float(raw.get("ko_barrier", 103.0))
            base_r = ref_val if ref_val is not None else 100.0
            specs.append(_LegSpec(
                kind="kiko", is_call=("put" not in str(raw.get("option_type", "call")).lower()),
                weight=weight, target_delta=delta_val, moneyness_ratio=ratio_val, abs_strike=strike_val,
                ki_ratio=ki_v / base_r, ko_ratio=ko_v / base_r,
                tenor_override=tenor_ov, exotic_type="kiko",
            ))
        elif ltype in {"var_swap", "variance_swap"}:
            specs.append(_LegSpec(kind="var_swap", is_call=True, weight=weight, tenor_override=tenor_ov, exotic_type="var_swap"))
        else:
            is_c = "put" not in ltype
            specs.append(_LegSpec(
                kind="vanilla", is_call=is_c, weight=weight,
                target_delta=delta_val, moneyness_ratio=ratio_val, abs_strike=strike_val,
                tenor_override=tenor_ov,
            ))
    return specs


def _get_structure_specs(config: FXVolBacktestConfig) -> list[_LegSpec]:
    name = str(config.structure or "ATM Straddle").strip()
    c_dnt = max(0.002, float(config.dnt_corridor_pct))
    c_ko = max(0.005, float(config.ko_barrier_pct))
    far_t = CALENDAR_FAR_TENOR.get(config.tenor.upper(), "3M")

    mapping: dict[str, list[_LegSpec]] = {
        "ATM Straddle": [_LegSpec("vanilla", True, 1.0, 0.50), _LegSpec("vanilla", False, 1.0, 0.50)],
        "35D Strangle": [_LegSpec("vanilla", True, 1.0, 0.35), _LegSpec("vanilla", False, 1.0, 0.35)],
        "25D Strangle": [_LegSpec("vanilla", True, 1.0, 0.25), _LegSpec("vanilla", False, 1.0, 0.25)],
        "15D Strangle": [_LegSpec("vanilla", True, 1.0, 0.15), _LegSpec("vanilla", False, 1.0, 0.15)],
        "10D Strangle": [_LegSpec("vanilla", True, 1.0, 0.10), _LegSpec("vanilla", False, 1.0, 0.10)],
        "25D Risk Reversal": [_LegSpec("vanilla", True, 1.0, 0.25), _LegSpec("vanilla", False, -1.0, 0.25)],
        "10D Risk Reversal": [_LegSpec("vanilla", True, 1.0, 0.10), _LegSpec("vanilla", False, -1.0, 0.10)],
        "25D Butterfly": [
            _LegSpec("vanilla", True, 1.0, 0.25), _LegSpec("vanilla", False, 1.0, 0.25),
            _LegSpec("vanilla", True, -1.0, 0.50), _LegSpec("vanilla", False, -1.0, 0.50),
        ],
        "Vanilla Call": [_LegSpec("vanilla", True, 1.0, 0.50)],
        "Vanilla Put": [_LegSpec("vanilla", False, 1.0, 0.50)],
        "Call Spread": [_LegSpec("vanilla", True, 1.0, 0.50), _LegSpec("vanilla", True, -1.0, 0.25)],
        "Put Spread": [_LegSpec("vanilla", False, 1.0, 0.50), _LegSpec("vanilla", False, -1.0, 0.25)],
        "Calendar Spread": [
            _LegSpec("vanilla", True, -1.0, 0.50, tenor_override=config.tenor.upper()),
            _LegSpec("vanilla", False, -1.0, 0.50, tenor_override=config.tenor.upper()),
            _LegSpec("vanilla", True, 1.0, 0.50, tenor_override=far_t),
            _LegSpec("vanilla", False, 1.0, 0.50, tenor_override=far_t),
        ],
        "Seagull": [
            _LegSpec("vanilla", True, 1.0, 0.50),
            _LegSpec("vanilla", True, -1.0, 0.25),
            _LegSpec("vanilla", False, -1.0, 0.25),
        ],
        "1x2 Ratio Call Spread": [_LegSpec("vanilla", True, 1.0, 0.50), _LegSpec("vanilla", True, -2.0, 0.25)],
        "1x2 Ratio Put Spread": [_LegSpec("vanilla", False, 1.0, 0.50), _LegSpec("vanilla", False, -2.0, 0.25)],
        "1x2 Call Backspread": [_LegSpec("vanilla", True, -1.0, 0.50), _LegSpec("vanilla", True, 2.0, 0.25)],
        "1x2 Put Backspread": [_LegSpec("vanilla", False, -1.0, 0.50), _LegSpec("vanilla", False, 2.0, 0.25)],
        "DNT Barrier": [_LegSpec("dnt", True, 1.0, lower_ratio=1.0 - c_dnt, upper_ratio=1.0 + c_dnt, exotic_type="dnt")],
        "Up-Out Call": [_LegSpec("call_ko", True, 1.0, target_delta=0.50, barrier_ratio=1.0 + c_ko, exotic_type="uoc")],
        "Down-Out Put": [_LegSpec("put_ko", False, 1.0, target_delta=0.50, barrier_ratio=1.0 - c_ko, exotic_type="dop")],
        "European Digital Call": [_LegSpec("digital", True, 1.0, target_delta=0.50, exotic_type="digital_call")],
        "European Digital Put": [_LegSpec("digital", False, 1.0, target_delta=0.50, exotic_type="digital_put")],
        "One-Touch": [_LegSpec("ot", True, 1.0, barrier_ratio=1.0 + c_ko, exotic_type="ot")],
        "No-Touch": [_LegSpec("nt", True, 1.0, barrier_ratio=1.0 + c_ko, exotic_type="nt")],
        "Double One-Touch": [_LegSpec("dot", True, 1.0, lower_ratio=1.0 - c_dnt, upper_ratio=1.0 + c_dnt, exotic_type="dot")],
        "RKO Call": [_LegSpec("rko", True, 1.0, target_delta=0.50, barrier_ratio=1.0 + c_ko, exotic_type="rko")],
        "RKO Put": [_LegSpec("rko", False, 1.0, target_delta=0.50, barrier_ratio=1.0 - c_ko, exotic_type="rko")],
        "RKI Call": [_LegSpec("rki", True, 1.0, target_delta=0.50, barrier_ratio=1.0 + c_ko, exotic_type="rki")],
        "RKI Put": [_LegSpec("rki", False, 1.0, target_delta=0.50, barrier_ratio=1.0 - c_ko, exotic_type="rki")],
        "KIKO": [
            _LegSpec(
                "kiko", True, 1.0, target_delta=0.50,
                ki_ratio=1.0 - c_dnt, ko_ratio=1.0 + c_ko, exotic_type="kiko",
            )
        ],
        "Variance Swap": [_LegSpec("var_swap", True, 1.0, target_delta=0.50, exotic_type="var_swap")],
    }
    if name.lower() == "custom" or (name not in mapping and config.custom_legs):
        return _parse_custom_legs(config.custom_legs)
    if name not in mapping:
        raise ValueError(f"Unsupported FX vol structure {name!r}; expected one of {SUPPORTED_STRUCTURES}")
    return mapping[name]


# ---------------------------------------------------------------------------
# Bundle Ingestion & Normalization (Fail-Closed)
# ---------------------------------------------------------------------------


def _empty_result(
    status: str,
    warnings: list[str],
    provenance: dict[str, Any],
    *,
    config: FXVolBacktestConfig | None = None,
) -> FXVolBacktestResult:
    empty_metrics = _compute_slice_metrics(
        pd.Series(dtype=float), pd.Series(dtype=float), pd.DataFrame(columns=_TRADE_COLS),
        0.0, 0.0, 1.0, n_trials=1,
    )
    manifest = build_run_manifest(
        engine_tier="tier2_fx_vol",
        config=config if config is not None else provenance,
        knowledge_cutoff=getattr(config, "end_date", None),
        pit_warnings=warnings,
        data_status=status,
    )
    return FXVolBacktestResult(
        daily_df=pd.DataFrame(columns=_DAILY_COLS),
        trades_df=pd.DataFrame(columns=_TRADE_COLS),
        metrics_full=dict(empty_metrics),
        metrics_is=dict(empty_metrics),
        metrics_oos=dict(empty_metrics),
        wf_folds_df=pd.DataFrame(columns=_WF_COLS),
        event_breakdown_df=pd.DataFrame(columns=_EVENT_COLS),
        regime_breakdown_df=pd.DataFrame(columns=_REGIME_COLS),
        data_status=status,
        warnings=list(warnings),
        provenance=dict(provenance),
        manifest=manifest,
    )


def _extract_surface_arrays(config: FXVolBacktestConfig, bundle: Any) -> _SurfaceArrays | None:
    warnings: list[str] = list(getattr(bundle, "warnings", []) or [])
    b_status = str(getattr(bundle, "data_status", DataStatus.VALID.value)).upper()
    pair = normalize_fx_pair(getattr(bundle, "pair", config.pair) or config.pair)
    base = pair[:3] if len(pair) >= 6 else pair
    quote = pair[3:6] if len(pair) >= 6 else "USD"
    if base != "USD" and quote != "USD":
        warnings.append(
            f"Cross pair {pair}: reporting USD conversion uses base-notional ratio (1/S_t)."
        )

    spot_raw = getattr(bundle, "spot", None)
    atm_raw = getattr(bundle, "atm", None)
    if b_status == DataStatus.UNAVAILABLE.value or spot_raw is None or atm_raw is None:
        return None
    if not isinstance(spot_raw, pd.Series) or spot_raw.empty:
        return None
    if not isinstance(atm_raw, pd.DataFrame) or atm_raw.empty:
        return None

    spot_s = pd.to_numeric(spot_raw, errors="coerce").astype(float)
    spot_s.index = pd.DatetimeIndex(spot_s.index)
    spot_s = spot_s.sort_index()
    spot_s = spot_s[~spot_s.index.duplicated(keep="last")]
    if config.start_date is not None:
        spot_s = spot_s.loc[spot_s.index >= pd.Timestamp(config.start_date)]
    if config.end_date is not None:
        spot_s = spot_s.loc[spot_s.index <= pd.Timestamp(config.end_date)]
    spot_s = spot_s.where(spot_s > 0.0).dropna()
    if len(spot_s) < 2:
        return None

    dates = spot_s.index
    valid_cols: list[tuple[float, str]] = []
    for col in atm_raw.columns:
        cname = str(col).strip().upper()
        if cname in TENOR_TO_YEARS:
            valid_cols.append((TENOR_TO_YEARS[cname], str(col)))
    if not valid_cols:
        return None
    valid_cols.sort(key=lambda x: x[0])
    pillar_taus = np.array([t for t, _ in valid_cols], dtype=float)
    orig_cols = [c for _, c in valid_cols]
    pillar_names = tuple(str(c).strip().upper() for c in orig_cols)

    def _align_df(attr: str) -> np.ndarray:
        df = getattr(bundle, attr, None)
        out = np.full((len(dates), len(orig_cols)), np.nan, dtype=float)
        if not isinstance(df, pd.DataFrame) or df.empty:
            return out
        df_s = df.copy()
        df_s.index = pd.DatetimeIndex(df_s.index)
        df_s = df_s.sort_index()
        df_s = df_s[~df_s.index.duplicated(keep="last")].reindex(dates)
        for j, cname in enumerate(orig_cols):
            if cname in df_s.columns:
                out[:, j] = pd.to_numeric(df_s[cname], errors="coerce").to_numpy(dtype=float)
        return out

    atm_arr = _align_df("atm")
    atm_arr = np.where((atm_arr > 0.0) & np.isfinite(atm_arr), atm_arr, np.nan)
    if not np.any(np.isfinite(atm_arr)):
        return None

    # Validate decimal convention guard without silently fabricating missing quotes
    req_tenor = str(config.tenor).strip().upper()
    if req_tenor not in pillar_names:
        warnings.append(f"Requested tenor {req_tenor} absent from surface; using total-variance interpolation.")
        if b_status == DataStatus.VALID.value:
            b_status = DataStatus.DEGRADED.value

    rr25_arr = _align_df("rr25")
    bf25_arr = _align_df("bf25")
    rr10_arr = _align_df("rr10")
    bf10_arr = _align_df("bf10")
    if not np.any(np.isfinite(rr25_arr)) and not np.any(np.isfinite(bf25_arr)):
        warnings.append("25D RR/BF smile quotes unavailable; using flat ATM smile.")

    def _align_rate(attr: str) -> np.ndarray:
        sr = getattr(bundle, attr, None)
        if isinstance(sr, pd.Series) and not sr.empty:
            s_r = pd.to_numeric(sr, errors="coerce").astype(float)
            s_r.index = pd.DatetimeIndex(s_r.index)
            s_r = s_r.sort_index()
            arr = s_r[~s_r.index.duplicated(keep="last")].reindex(dates).ffill().to_numpy(dtype=float)
            if np.any(np.isfinite(arr)):
                if not np.all(np.isfinite(arr)):
                    warnings.append(f"{attr} has leading NaNs before first valid observation; zero used on leading bars.")
                    arr = np.where(np.isfinite(arr), arr, 0.0)
                return arr
        warnings.append(f"{attr} rate series unavailable; using 0.0 (carry/theta marked DEGRADED).")
        return np.zeros(len(dates), dtype=float)

    n_warn_before = len(warnings)
    rd_arr = _align_rate("rd")
    rf_arr = _align_rate("rf")
    if len(warnings) > n_warn_before and b_status == DataStatus.VALID.value:
        b_status = DataStatus.DEGRADED.value

    spot_arr = spot_s.to_numpy(dtype=float)
    high_arr = spot_arr.copy()
    low_arr = spot_arr.copy()
    has_ohlc_bar = np.zeros(len(dates), dtype=bool)
    ohlc = getattr(bundle, "ohlc", None)
    if isinstance(ohlc, pd.DataFrame) and not ohlc.empty:
        cmap = {c.lower(): c for c in ohlc.columns}
        ohlc_s = ohlc.copy()
        ohlc_s.index = pd.DatetimeIndex(ohlc_s.index)
        ohlc_s = ohlc_s.sort_index()
        ohlc_s = ohlc_s[~ohlc_s.index.duplicated(keep="last")].reindex(dates)
        h_v = pd.to_numeric(ohlc_s[cmap["high"]], errors="coerce").to_numpy(dtype=float) if "high" in cmap else np.full(len(dates), np.nan)
        l_v = pd.to_numeric(ohlc_s[cmap["low"]], errors="coerce").to_numpy(dtype=float) if "low" in cmap else np.full(len(dates), np.nan)
        valid_hl = np.isfinite(h_v) & np.isfinite(l_v) & (h_v > 0.0) & (l_v > 0.0) & (h_v >= l_v)
        has_ohlc_bar = valid_hl & (h_v > l_v)
        high_arr = np.where(np.isfinite(h_v) & (h_v > 0.0), np.maximum(h_v, spot_arr), spot_arr)
        low_arr = np.where(np.isfinite(l_v) & (l_v > 0.0), np.minimum(l_v, spot_arr), spot_arr)

    date_ords = np.array([d.toordinal() for d in dates], dtype=np.int64)
    fresh = getattr(bundle, "freshness_date", None)
    fresh_str = str(fresh) if fresh is not None else str(dates[-1].date())
    cov = float(np.mean(np.any(np.isfinite(atm_arr), axis=1)) * 100.0)
    if cov < 80.0 and b_status == DataStatus.VALID.value:
        b_status = DataStatus.DEGRADED.value
        warnings.append(f"ATM vol surface coverage is {cov:.1f}% (<80%).")

    return _SurfaceArrays(
        pair=pair,
        dates=dates,
        date_ordinals=date_ords,
        spot=spot_arr,
        high=high_arr,
        low=low_arr,
        has_ohlc_bar=has_ohlc_bar,
        rd=rd_arr,
        rf=rf_arr,
        pillar_taus=pillar_taus,
        pillar_names=pillar_names,
        atm=atm_arr,
        rr25=rr25_arr,
        bf25=bf25_arr,
        rr10=rr10_arr,
        bf10=bf10_arr,
        base_ccy=base,
        quote_ccy=quote,
        pip_scale=_pair_pip_scale(pair),
        warnings=warnings,
        data_status=b_status,
        freshness_date=fresh_str,
        coverage_pct=cov,
        bundle_provenance=dict(getattr(bundle, "provenance", {}) or {}),
    )


# ---------------------------------------------------------------------------
# Per-Leg Pricing & Cohort Lifecycle
# ---------------------------------------------------------------------------


def _vv_params_from_config(config: FXVolBacktestConfig) -> tuple[bool, str, float | None]:
    p_mode = str(getattr(config, "pricing_mode", "vanna_volga") or "vanna_volga").strip().lower()
    use_vv = p_mode != "bs_flat"
    att = getattr(config, "vv_attenuation", "analytical")
    if isinstance(att, (int, float)) and not isinstance(att, bool):
        return use_vv, "custom", float(min(1.0, max(0.0, float(att))))
    mode_str = str(att or "analytical").strip().lower()
    if mode_str not in ("analytical", "custom", "none"):
        mode_str = "analytical"
    return use_vv, mode_str, None


def _price_open_leg(
    leg: _OpenLeg,
    surf: _SurfaceArrays,
    t: int,
    config: FXVolBacktestConfig,
    force_expiry: bool = False,
) -> dict[str, float]:
    s = float(surf.spot[t])
    rd = float(surf.rd[t])
    rf = float(surf.rf[t])
    dt_days = 0.0 if force_expiry else max(0.0, float(leg.expiry_date.toordinal() - surf.date_ordinals[t]))
    tau = dt_days / DAYS_PER_YEAR

    if leg.knocked_out:
        return {
            "price": 0.0, "delta": 0.0, "gamma": 0.0, "vega": 0.0, "vega_raw": 0.0,
            "theta": 0.0, "theta_annual": 0.0, "vanna": 0.0, "volga": 0.0,
            "rho_d": 0.0, "rho_f": 0.0, "sigma_used": float(leg.last_state.get("sigma_used", np.nan)),
        }

    if leg.kind == "forward":
        df_f = math.exp(-rf * tau) if tau > EXPIRY_TAU_EPS else 1.0
        df_d = math.exp(-rd * tau) if tau > EXPIRY_TAU_EPS else 1.0
        px = s * df_f - leg.strike * df_d
        th_ann = rf * s * df_f - rd * leg.strike * df_d if tau > EXPIRY_TAU_EPS else 0.0
        return {
            "price": px, "delta": df_f, "gamma": 0.0, "vega": 0.0, "vega_raw": 0.0,
            "theta": th_ann / DAYS_PER_YEAR, "theta_annual": th_ann, "vanna": 0.0, "volga": 0.0,
            "rho_d": leg.strike * tau * df_d, "rho_f": -s * tau * df_f, "sigma_used": 0.0,
        }

    if leg.kind == "var_swap":
        total_days = max(1, int(leg.var_total_days))
        days_rem = int(max(0, round(dt_days)))
        days_el = max(0, min(total_days, total_days - days_rem))
        realized_var = (leg.var_realized_sq_sum / leg.var_obs_count) if leg.var_obs_count > 0 else leg.var_strike
        if tau <= EXPIRY_TAU_EPS:
            px = mtm_fx_variance_swap(
                leg.var_strike, realized_var, leg.var_notional_per_spot,
                total_days, total_days, implied_var=realized_var, rd=rd,
            )
            return {
                "price": px, "delta": 0.0, "gamma": 0.0, "vega": 0.0, "vega_raw": 0.0,
                "theta": 0.0, "theta_annual": 0.0, "vanna": 0.0, "volga": 0.0,
                "rho_d": 0.0, "rho_f": 0.0, "sigma_used": math.sqrt(max(realized_var, 0.0)),
            }
        atm, rr25, bf25, rr10, bf10 = _surface_quotes_at(surf, t, tau)
        if not math.isfinite(atm):
            return {k: float("nan") for k in (
                "price", "delta", "gamma", "vega", "vega_raw", "theta",
                "theta_annual", "vanna", "volga", "rho_d", "rho_f", "sigma_used",
            )}
        vs_info = price_fx_variance_swap(
            s, tau, rd, rf, atm, rr25, bf25, rr10=rr10, bf10=bf10,
            vega_notional=1.0, premium_adjusted=config.premium_adjusted, forward_delta=config.forward_delta,
        )
        curr_var = float(vs_info["fair_var_strike"])
        curr_vol = math.sqrt(max(curr_var, 1e-8))
        px = mtm_fx_variance_swap(
            leg.var_strike, realized_var, leg.var_notional_per_spot,
            days_el, total_days, implied_var=curr_var, rd=rd,
        )
        w_imp = float(total_days - days_el) / float(total_days)
        df_d = math.exp(-rd * tau)
        vega_raw = leg.var_notional_per_spot * 2.0 * curr_vol * w_imp * df_d
        return {
            "price": float(px), "delta": 0.0, "gamma": 0.0,
            "vega": 0.01 * vega_raw, "vega_raw": float(vega_raw),
            "theta": 0.0, "theta_annual": 0.0, "vanna": 0.0, "volga": 0.0,
            "rho_d": -tau * px, "rho_f": 0.0, "sigma_used": curr_vol,
        }

    if tau <= EXPIRY_TAU_EPS:
        sw = leg.survival_weight
        if leg.kind == "dnt":
            if surf.has_ohlc_bar[t] and leg.lower_bar is not None and leg.upper_bar is not None:
                alive_bar = 1.0 if (surf.low[t] > leg.lower_bar and surf.high[t] < leg.upper_bar) else 0.0
            else:
                alive_bar = 1.0
            px = leg.payout_quote * sw * alive_bar
            return {
                "price": px, "delta": 0.0, "gamma": 0.0, "vega": 0.0, "vega_raw": 0.0,
                "theta": 0.0, "theta_annual": 0.0, "vanna": 0.0, "volga": 0.0,
                "rho_d": 0.0, "rho_f": 0.0, "sigma_used": float(leg.last_state.get("sigma_used", np.nan)),
            }
        if leg.kind in ("ot", "dot"):
            px = leg.payout_quote * max(0.0, min(1.0, 1.0 - sw))
            return {
                "price": px, "delta": 0.0, "gamma": 0.0, "vega": 0.0, "vega_raw": 0.0,
                "theta": 0.0, "theta_annual": 0.0, "vanna": 0.0, "volga": 0.0,
                "rho_d": 0.0, "rho_f": 0.0, "sigma_used": float(leg.last_state.get("sigma_used", np.nan)),
            }
        if leg.kind == "nt":
            px = leg.payout_quote * sw
            return {
                "price": px, "delta": 0.0, "gamma": 0.0, "vega": 0.0, "vega_raw": 0.0,
                "theta": 0.0, "theta_annual": 0.0, "vanna": 0.0, "volga": 0.0,
                "rho_d": 0.0, "rho_f": 0.0, "sigma_used": float(leg.last_state.get("sigma_used", np.nan)),
            }
        if leg.kind == "digital":
            hit = (s >= leg.strike) if leg.is_call else (s <= leg.strike)
            return {
                "price": leg.payout_quote if hit else 0.0, "delta": 0.0, "gamma": 0.0,
                "vega": 0.0, "vega_raw": 0.0, "theta": 0.0, "theta_annual": 0.0,
                "vanna": 0.0, "volga": 0.0, "rho_d": 0.0, "rho_f": 0.0,
                "sigma_used": float(leg.last_state.get("sigma_used", np.nan)),
            }
        intr = max(s - leg.strike, 0.0) if leg.is_call else max(leg.strike - s, 0.0)
        if leg.kind in ("call_ko", "put_ko", "rko"):
            px = intr * sw
        elif leg.kind == "rki":
            px = intr * max(0.0, min(1.0, 1.0 - sw))
        elif leg.kind == "kiko":
            px = intr * max(0.0, min(1.0, (1.0 - leg.ki_survival_weight) * leg.ko_survival_weight))
        else:
            px = intr
        dl = (1.0 if s > leg.strike else (0.5 if s == leg.strike else 0.0)) if leg.is_call else (
            -1.0 if s < leg.strike else (-0.5 if s == leg.strike else 0.0)
        )
        return {
            "price": px, "delta": dl, "gamma": 0.0, "vega": 0.0, "vega_raw": 0.0,
            "theta": 0.0, "theta_annual": 0.0, "vanna": 0.0, "volga": 0.0,
            "rho_d": 0.0, "rho_f": 0.0, "sigma_used": float(leg.last_state.get("sigma_used", np.nan)),
        }

    atm, rr25, bf25, rr10, bf10 = _surface_quotes_at(surf, t, tau)
    if not math.isfinite(atm):
        return {k: float("nan") for k in (
            "price", "delta", "gamma", "vega", "vega_raw", "theta",
            "theta_annual", "vanna", "volga", "rho_d", "rho_f", "sigma_used",
        )}

    if leg.kind == "vanilla":
        res = reprice_fixed_strike_mtm(
            s, leg.strike, tau, rd, rf, atm, rr25, bf25, leg.is_call,
            rr10=rr10, bf10=bf10, include_full_greeks=True,
            malz_iterations=2, premium_adjusted=config.premium_adjusted,
            forward_delta=config.forward_delta,
            smile_dynamics=getattr(config, "smile_dynamics", "sticky_delta"),
            entry_spot=leg.entry_spot_anchor if leg.entry_spot_anchor > 0.0 else None,
            entry_atm_vol=leg.entry_atm_anchor if leg.entry_atm_anchor > 0.0 else None,
            entry_sigma_k=leg.entry_sigma_k if leg.entry_sigma_k > 0.0 else None,
        )
        return {k: float(v) for k, v in res.items()}

    use_vv, vv_mode, vv_custom_p = _vv_params_from_config(config)

    if leg.kind in {"call_ko", "put_ko", "rko", "rki", "dnt", "dot", "ot", "nt", "digital", "kiko"}:
        # Delegate to Castagna-Mercurio Survival-Weighted Vanna-Volga Engine (or flat BS when use_vv=False)
        scale_pay = leg.payout_quote if leg.kind in {"dnt", "dot", "ot", "nt", "digital"} else 1.0
        if leg.kind in {"call_ko", "put_ko"}:
            ex_opt = "uoc" if leg.kind == "call_ko" else "dop"
            vv = vanna_volga_price_and_greeks(
                ex_opt, s, tau, rd, rf, atm, rr25, bf25,
                strike=leg.strike, barrier=leg.barrier, is_call=leg.is_call,
                use_vv=use_vv, survival_attenuation_mode=vv_mode, custom_p_no_touch=vv_custom_p,
                premium_adjusted=config.premium_adjusted, forward_delta=config.forward_delta,
            )
            mult = leg.survival_weight
            base_px = vv["price"] * mult
            out = {k: float(vv[k]) * mult for k in ("delta", "gamma", "vega", "vega_raw", "theta", "theta_annual", "vanna", "volga", "rho_d", "rho_f")}
            out["price"] = float(base_px)
            out["sigma_used"] = float(atm)
            return out

        if leg.kind == "rko":
            b_dir = "up" if (leg.barrier is not None and leg.barrier >= leg.strike) or leg.is_call else "down"
            vv = vanna_volga_price_and_greeks(
                "rko", s, tau, rd, rf, atm, rr25, bf25,
                strike=leg.strike, barrier=leg.barrier, is_call=leg.is_call, barrier_direction=b_dir,
                use_vv=use_vv, survival_attenuation_mode=vv_mode, custom_p_no_touch=vv_custom_p,
                premium_adjusted=config.premium_adjusted, forward_delta=config.forward_delta,
            )
            mult = leg.survival_weight
            out = {k: float(vv[k]) * mult for k in ("delta", "gamma", "vega", "vega_raw", "theta", "theta_annual", "vanna", "volga", "rho_d", "rho_f")}
            out["price"] = float(vv["price"]) * mult
            out["sigma_used"] = float(atm)
            return out

        if leg.kind == "rki":
            b_dir = "up" if (leg.barrier is not None and leg.barrier >= leg.strike) or leg.is_call else "down"
            vv_rki = vanna_volga_price_and_greeks(
                "rki", s, tau, rd, rf, atm, rr25, bf25,
                strike=leg.strike, barrier=leg.barrier, is_call=leg.is_call, barrier_direction=b_dir,
                use_vv=use_vv, survival_attenuation_mode=vv_mode, custom_p_no_touch=vv_custom_p,
                premium_adjusted=config.premium_adjusted, forward_delta=config.forward_delta,
            )
            p_hit = max(0.0, min(1.0, 1.0 - leg.survival_weight))
            if p_hit <= 1e-12:
                out = {k: float(vv_rki[k]) for k in ("price", "delta", "gamma", "vega", "vega_raw", "theta", "theta_annual", "vanna", "volga", "rho_d", "rho_f")}
                out["sigma_used"] = float(atm)
                return out
            van = reprice_fixed_strike_mtm(
                s, leg.strike, tau, rd, rf, atm, rr25, bf25, leg.is_call,
                rr10=rr10, bf10=bf10, include_full_greeks=True,
                smile_dynamics=getattr(config, "smile_dynamics", "sticky_delta"),
            )
            sw = leg.survival_weight
            out = {k: float(sw * vv_rki[k] + p_hit * van[k]) for k in ("price", "delta", "gamma", "vega", "vega_raw", "theta", "theta_annual", "vanna", "volga", "rho_d", "rho_f")}
            out["sigma_used"] = float(atm)
            return out

        if leg.kind == "kiko":
            vv_kk = vanna_volga_price_and_greeks(
                "kiko", s, tau, rd, rf, atm, rr25, bf25,
                strike=leg.strike, ki_barrier=leg.ki_barrier, ko_barrier=leg.ko_barrier, is_call=leg.is_call,
                use_vv=use_vv, survival_attenuation_mode=vv_mode, custom_p_no_touch=vv_custom_p,
                premium_adjusted=config.premium_adjusted, forward_delta=config.forward_delta,
            )
            p_neither = leg.ki_survival_weight * leg.ko_survival_weight
            p_ki_only = max(0.0, (1.0 - leg.ki_survival_weight) * leg.ko_survival_weight)
            if p_ki_only <= 1e-12:
                out = {k: float(vv_kk[k]) * p_neither for k in ("price", "delta", "gamma", "vega", "vega_raw", "theta", "theta_annual", "vanna", "volga", "rho_d", "rho_f")}
                out["sigma_used"] = float(atm)
                return out
            ko_dir = "up" if (leg.ko_barrier is not None and leg.ko_barrier > s) else "down"
            ko_type = ("uoc" if ko_dir == "up" else "doc") if leg.is_call else ("uop" if ko_dir == "up" else "dop")
            vv_ko = vanna_volga_price_and_greeks(
                ko_type, s, tau, rd, rf, atm, rr25, bf25,
                strike=leg.strike, barrier=leg.ko_barrier, is_call=leg.is_call,
                use_vv=use_vv, survival_attenuation_mode=vv_mode, custom_p_no_touch=vv_custom_p,
                premium_adjusted=config.premium_adjusted, forward_delta=config.forward_delta,
            )
            out = {k: float(p_neither * vv_kk[k] + p_ki_only * vv_ko[k]) for k in ("price", "delta", "gamma", "vega", "vega_raw", "theta", "theta_annual", "vanna", "volga", "rho_d", "rho_f")}
            out["sigma_used"] = float(atm)
            return out

        if leg.kind in ("dnt", "dot"):
            vv = vanna_volga_price_and_greeks(
                leg.kind, s, tau, rd, rf, atm, rr25, bf25,
                lower_barrier=leg.lower_bar, upper_barrier=leg.upper_bar,
                use_vv=use_vv, survival_attenuation_mode=vv_mode, custom_p_no_touch=vv_custom_p,
                premium_adjusted=config.premium_adjusted, forward_delta=config.forward_delta,
            )
            sw = leg.survival_weight
            if leg.kind == "dnt":
                out = {k: float(vv[k]) * scale_pay * sw for k in ("price", "delta", "gamma", "vega", "vega_raw", "theta", "theta_annual", "vanna", "volga", "rho_d", "rho_f")}
                out["sigma_used"] = float(atm)
                return out
            p_hit = max(0.0, min(1.0, 1.0 - sw))
            df_d = math.exp(-rd * tau)
            out = {k: float(vv[k]) * scale_pay * sw for k in ("price", "delta", "gamma", "vega", "vega_raw", "theta", "theta_annual", "vanna", "volga", "rho_d", "rho_f")}
            out["price"] += p_hit * scale_pay * df_d
            out["rho_d"] += p_hit * scale_pay * (-tau * df_d)
            out["sigma_used"] = float(atm)
            return out

        if leg.kind in ("ot", "nt"):
            b_dir = "up" if (leg.barrier is not None and leg.barrier >= leg.strike) else "down"
            vv = vanna_volga_price_and_greeks(
                leg.kind, s, tau, rd, rf, atm, rr25, bf25,
                barrier=leg.barrier, barrier_direction=b_dir,
                use_vv=use_vv, survival_attenuation_mode=vv_mode, custom_p_no_touch=vv_custom_p,
                premium_adjusted=config.premium_adjusted, forward_delta=config.forward_delta,
            )
            sw = leg.survival_weight
            if leg.kind == "nt":
                out = {k: float(vv[k]) * scale_pay * sw for k in ("price", "delta", "gamma", "vega", "vega_raw", "theta", "theta_annual", "vanna", "volga", "rho_d", "rho_f")}
                out["sigma_used"] = float(atm)
                return out
            p_hit = max(0.0, min(1.0, 1.0 - sw))
            df_d = math.exp(-rd * tau)
            out = {k: float(vv[k]) * scale_pay * sw for k in ("price", "delta", "gamma", "vega", "vega_raw", "theta", "theta_annual", "vanna", "volga", "rho_d", "rho_f")}
            out["price"] += p_hit * scale_pay * df_d
            out["rho_d"] += p_hit * scale_pay * (-tau * df_d)
            out["sigma_used"] = float(atm)
            return out

        # European Digital Call / Put
        dig_type = "digital_call" if leg.is_call else "digital_put"
        vv = vanna_volga_price_and_greeks(
            dig_type, s, tau, rd, rf, atm, rr25, bf25,
            strike=leg.strike, is_call=leg.is_call,
            use_vv=use_vv, survival_attenuation_mode=vv_mode, custom_p_no_touch=vv_custom_p,
            premium_adjusted=config.premium_adjusted, forward_delta=config.forward_delta,
        )
        out = {k: float(vv[k]) * scale_pay for k in ("price", "delta", "gamma", "vega", "vega_raw", "theta", "theta_annual", "vanna", "volga", "rho_d", "rho_f")}
        out["sigma_used"] = float(atm)
        return out

    return {k: float("nan") for k in (
        "price", "delta", "gamma", "vega", "vega_raw", "theta",
        "theta_annual", "vanna", "volga", "rho_d", "rho_f", "sigma_used",
    )}


def _compute_breakeven_pre_cost_pct(
    structure: str, s0: float, legs: list[_OpenLeg], prem_abs_q: float
) -> float:
    if s0 <= 0.0:
        return float("nan")
    st = structure.strip()
    if "Strangle" in st and len(legs) == 2:
        calls = [l.strike for l in legs if l.is_call]
        puts = [l.strike for l in legs if not l.is_call]
        if calls and puts:
            return ((0.5 * abs(calls[0] - puts[0]) + prem_abs_q) / s0) * 100.0
    if st in {"Vanilla Call", "Up-Out Call"} and legs:
        return (abs(legs[0].strike + prem_abs_q - s0) / s0) * 100.0
    if st in {"Vanilla Put", "Down-Out Put"} and legs:
        return (abs(s0 - (legs[0].strike - prem_abs_q)) / s0) * 100.0
    if st == "DNT Barrier" and legs and legs[0].lower_bar and legs[0].upper_bar:
        return (0.5 * (legs[0].upper_bar - legs[0].lower_bar) / s0) * 100.0
    return (prem_abs_q / s0) * 100.0


def _leg_vol_tc_q(
    leg: _OpenLeg,
    regime_label: str,
    config: FXVolBacktestConfig,
) -> float:
    base_pts = max(0.0, float(config.vol_tc_pts))
    if base_pts <= 0.0:
        return 0.0
    mult = (
        compute_dynamic_vega_spread_mult(leg.target_delta_ref, regime_label)
        if getattr(config, "dynamic_tc_regime", False)
        else 1.0
    )
    return abs(leg.weight) * abs(float(leg.last_state.get("vega", 0.0))) * base_pts * mult


def _open_cohort(
    cohort_id: int,
    t: int,
    planned_exit_idx: int,
    dir_sign: float,
    scale: float,
    event_tag: str,
    regime_entry: str,
    hv21_entry: float,
    specs: list[_LegSpec],
    surf: _SurfaceArrays,
    config: FXVolBacktestConfig,
    *,
    suppress_spot_tc: bool = False,
) -> _OpenCohort | None:
    s0 = float(surf.spot[t])
    rd0 = float(surf.rd[t])
    rf0 = float(surf.rf[t])
    entry_date = surf.dates[t]
    base_tenor = str(config.tenor).strip().upper()
    cal_days = TENOR_CAL_DAYS.get(base_tenor, 30)
    base_expiry = resolve_fx_option_expiry(surf.pair, entry_date, base_tenor)
    tau0 = max(1.0, float((base_expiry - entry_date).days)) / DAYS_PER_YEAR

    atm0, _, _, _, _ = _surface_quotes_at(surf, t, tau0)
    if not math.isfinite(atm0):
        return None

    open_legs: list[_OpenLeg] = []
    prem_signed_q = 0.0
    open_tc_q = 0.0
    delta_opt = 0.0
    vega_total_q = 0.0
    gamma_total_q = 0.0
    theta_total_q = 0.0
    strike_tokens: list[str] = []

    for sp in specs:
        l_tenor = sp.tenor_override or base_tenor
        l_expiry = resolve_fx_option_expiry(surf.pair, entry_date, l_tenor)
        l_days = max(1, int((l_expiry - entry_date).days))
        l_tau = l_days / DAYS_PER_YEAR
        la, lrr25, lbf25, lrr10, lbf10 = _surface_quotes_at(surf, t, l_tau)
        if not math.isfinite(la):
            return None

        w_eff = sp.weight * dir_sign
        delta_ref = float(sp.target_delta) if sp.target_delta is not None else 0.50
        if sp.kind in ("dnt", "dot"):
            lb = s0 * (sp.lower_ratio or (1.0 - max(0.002, float(config.dnt_corridor_pct))))
            ub = s0 * (sp.upper_ratio or (1.0 + max(0.002, float(config.dnt_corridor_pct))))
            leg = _OpenLeg(
                kind=sp.kind, is_call=True, weight=w_eff, strike=s0, expiry_date=l_expiry,
                lower_bar=lb, upper_bar=ub, payout_quote=s0 * sp.payout_scale,
                exotic_type=sp.exotic_type or sp.kind, target_delta_ref=delta_ref,
                entry_spot_anchor=s0, entry_atm_anchor=la, entry_sigma_k=la,
            )
            strike_tokens.append(f"{sp.kind.upper()}:[{lb:.4f},{ub:.4f}]")
        elif sp.kind == "var_swap":
            vs_info = price_fx_variance_swap(
                s0, l_tau, rd0, rf0, la, lrr25, lbf25, rr10=lrr10, bf10=lbf10,
                vega_notional=1.0, premium_adjusted=config.premium_adjusted, forward_delta=config.forward_delta,
            )
            fair_var = float(vs_info["fair_var_strike"])
            fair_vol = float(vs_info["fair_vol_strike"])
            var_n_q = s0 / (2.0 * max(fair_vol, 1e-4))
            leg = _OpenLeg(
                kind="var_swap", is_call=True, weight=w_eff, strike=s0, expiry_date=l_expiry,
                exotic_type="var_swap", target_delta_ref=0.50,
                entry_spot_anchor=s0, entry_atm_anchor=la, entry_sigma_k=fair_vol,
                is_var_swap=True, var_strike=fair_var, var_notional_per_spot=var_n_q,
                var_realized_sq_sum=0.0, var_obs_count=0, var_total_days=max(1, l_days),
            )
            strike_tokens.append(f"VAR:{fair_vol * 100.0:.2f}%")
        else:
            if sp.target_delta is not None:
                k = float(solve_strike_from_delta(
                    s0, l_tau, rd0, rf0, la, lrr25, lbf25, sp.target_delta, sp.is_call,
                    rr10=lrr10, bf10=lbf10, premium_adjusted=config.premium_adjusted,
                    forward_delta=config.forward_delta,
                ))
            elif sp.moneyness_ratio is not None:
                k = s0 * sp.moneyness_ratio
            elif sp.abs_strike is not None:
                if 0.5 * s0 <= sp.abs_strike <= 2.0 * s0:
                    k = sp.abs_strike
                elif 50.0 <= sp.abs_strike <= 150.0:
                    k = s0 * (sp.abs_strike / 100.0)
                else:
                    k = sp.abs_strike
            else:
                k = s0
            if not math.isfinite(k) or k <= 0.0:
                return None

            bar_val: float | None = None
            ki_val: float | None = None
            ko_val: float | None = None
            if sp.kind == "call_ko":
                bar_val = max(k * 1.005, s0 * (sp.barrier_ratio or 1.03))
                strike_tokens.append(f"CKO:{k:.4f}/{bar_val:.4f}")
            elif sp.kind == "put_ko":
                bar_val = min(k * 0.995, s0 * (sp.barrier_ratio or 0.97))
                strike_tokens.append(f"PKO:{k:.4f}/{bar_val:.4f}")
            elif sp.kind in ("rko", "rki"):
                default_r = 1.03 if sp.is_call else 0.97
                bar_val = s0 * (sp.barrier_ratio or default_r)
                if sp.is_call and bar_val <= s0 * 1.002:
                    bar_val = s0 * 1.02
                elif (not sp.is_call) and bar_val >= s0 * 0.998:
                    bar_val = s0 * 0.98
                strike_tokens.append(f"{sp.kind.upper()}:{k:.4f}/{bar_val:.4f}")
            elif sp.kind in ("ot", "nt"):
                bar_val = s0 * (sp.barrier_ratio or 1.03)
                strike_tokens.append(f"{sp.kind.upper()}:{bar_val:.4f}")
            elif sp.kind == "kiko":
                ki_val = s0 * (sp.ki_ratio or (1.0 - max(0.002, float(config.dnt_corridor_pct))))
                ko_val = s0 * (sp.ko_ratio or (1.0 + max(0.005, float(config.ko_barrier_pct))))
                strike_tokens.append(f"KIKO:{k:.4f}/KI={ki_val:.4f}/KO={ko_val:.4f}")
            elif sp.kind == "forward":
                strike_tokens.append(f"FWD:{k:.4f}")
            else:
                strike_tokens.append(f"{'C' if sp.is_call else 'P'}:{k:.4f}")

            entry_sig = la
            if sp.kind == "vanilla":
                van0 = reprice_fixed_strike_mtm(
                    s0, k, l_tau, rd0, rf0, la, lrr25, lbf25, sp.is_call,
                    rr10=lrr10, bf10=lbf10, include_full_greeks=True,
                    premium_adjusted=config.premium_adjusted, forward_delta=config.forward_delta,
                )
                entry_sig = float(van0["sigma_used"]) if math.isfinite(van0["sigma_used"]) else la

            leg = _OpenLeg(
                kind=sp.kind, is_call=sp.is_call, weight=w_eff, strike=k, expiry_date=l_expiry,
                barrier=bar_val, ki_barrier=ki_val, ko_barrier=ko_val,
                payout_quote=s0 * sp.payout_scale, exotic_type=sp.exotic_type or sp.kind,
                target_delta_ref=delta_ref,
                entry_spot_anchor=s0, entry_atm_anchor=la, entry_sigma_k=entry_sig,
            )

        st_now = _price_open_leg(leg, surf, t, config)
        if not math.isfinite(st_now["price"]):
            return None
        leg.last_state = st_now
        open_legs.append(leg)
        prem_signed_q += w_eff * st_now["price"]
        delta_opt += w_eff * st_now["delta"]
        vega_total_q += w_eff * st_now["vega"]
        gamma_total_q += w_eff * st_now["gamma"]
        theta_total_q += w_eff * st_now["theta"]
        open_tc_q += _leg_vol_tc_q(leg, regime_entry, config)

    # Apply institutional position sizing mode relative to unit base scale
    s_mode = str(getattr(config, "sizing_mode", "fixed_notional") or "fixed_notional").strip().lower()
    base_conv = _quote_to_usd_factor(surf.base_ccy, surf.quote_ccy, s0, s0, config.notional_usd, scale)
    eff_scale = float(scale)
    if s_mode == "constant_vega":
        unit_vega_usd = abs(vega_total_q) * base_conv
        tgt = max(1.0, float(getattr(config, "target_vega_usd", 25_000.0)))
        if unit_vega_usd > 1e-9:
            eff_scale = float(scale) * float(min(1000.0, max(1e-4, tgt / unit_vega_usd)))
    elif s_mode == "constant_gamma_theta":
        daily_move = s0 * (atm0 / _SQRT_252)
        unit_gt_usd = max(abs(0.5 * gamma_total_q * (daily_move * daily_move)), abs(theta_total_q)) * base_conv
        tgt = max(1.0, float(getattr(config, "target_gamma_theta_usd", 10_000.0)))
        if unit_gt_usd > 1e-9:
            eff_scale = float(scale) * float(min(1000.0, max(1e-4, tgt / unit_gt_usd)))
    elif s_mode == "premium_at_risk":
        unit_prem_usd = abs(prem_signed_q) * base_conv
        tgt = max(1.0, float(getattr(config, "premium_budget_usd", 50_000.0)))
        if unit_prem_usd > 1e-9:
            eff_scale = float(scale) * float(min(1000.0, max(1e-4, tgt / unit_prem_usd)))

    # Initial delta hedge (daily, band, or Whalley-Wilmott)
    hedge_mode = str(config.delta_hedge or "none").strip().lower()
    hedge_pos = 0.0
    spot_tc_frac = max(0.0, float(config.spot_tc_bps)) * 1e-4
    if hedge_mode == "daily":
        hedge_pos = -delta_opt
    elif hedge_mode == "band" and abs(delta_opt) > max(0.0, float(config.hedge_band)):
        hedge_pos = -delta_opt
    elif hedge_mode == "whalley_wilmott":
        band = compute_whalley_wilmott_band(
            s0, gamma_total_q, spot_tc_frac,
            risk_aversion=float(getattr(config, "ww_risk_aversion", 1.0)),
            rd=rd0, tau=tau0,
        )
        if abs(delta_opt) > band:
            hedge_pos = -delta_opt
    if abs(hedge_pos) > 1e-12 and not suppress_spot_tc:
        open_tc_q += abs(hedge_pos) * s0 * spot_tc_frac

    prem_abs_q = abs(prem_signed_q)
    be_pre = _compute_breakeven_pre_cost_pct(config.structure, s0, open_legs, prem_abs_q)
    atm_ref = float(np.mean([l.strike for l in open_legs])) if open_legs else s0

    return _OpenCohort(
        cohort_id=cohort_id,
        entry_idx=t,
        entry_date=entry_date,
        planned_exit_idx=planned_exit_idx,
        expiry_date=base_expiry,
        direction_label="long" if dir_sign > 0 else "short",
        direction_sign=dir_sign,
        scale=eff_scale,
        entry_spot=s0,
        entry_iv=atm0,
        hv21_entry=hv21_entry,
        tau_entry=tau0,
        entry_prem_signed_q=prem_signed_q,
        entry_prem_abs_q=prem_abs_q,
        open_tc_q=open_tc_q,
        cum_tc_q=open_tc_q,
        cum_gross_usd=0.0,
        cum_tc_usd=0.0,
        hedge_pos=hedge_pos,
        max_excursion_pct=0.0,
        event_tag=event_tag,
        regime_entry=regime_entry,
        be_pre_cost_pct=be_pre,
        atm_strike=atm_ref,
        strikes_label=" ".join(strike_tokens),
        survival_weight=1.0,
        entry_vega_abs_q=abs(vega_total_q),
        legs=open_legs,
    )


def _update_leg_barrier_survival(
    leg: _OpenLeg,
    surf: _SurfaceArrays,
    t: int,
    config: FXVolBacktestConfig,
    sigma_step: float,
    dt_bridge_yr: float,
) -> tuple[bool, int, int]:
    """Update leg survival weight using exact OHLC when available, else deterministic Brownian bridge.

    Returns ``(knocked_out_flag, n_ohlc_evals, n_bridge_evals)``.
    """
    if leg.knocked_out:
        return True, 0, 0
    bar_kinds = {"call_ko", "put_ko", "rko", "rki", "dnt", "dot", "ot", "nt", "kiko"}
    if leg.kind not in bar_kinds:
        return False, 0, 0

    s_prev, s_curr = float(surf.spot[t - 1]), float(surf.spot[t])
    has_ohlc = bool(surf.has_ohlc_bar[t])
    hi_arg = float(surf.high[t]) if has_ohlc else None
    lo_arg = float(surf.low[t]) if has_ohlc else None
    sig_val = float(sigma_step) if (math.isfinite(sigma_step) and sigma_step > 0.0) else 0.10

    if leg.kind in {"dnt", "dot"} and leg.lower_bar is not None and leg.upper_bar is not None:
        ev = evaluate_bar_barrier_survival(
            s_prev, s_curr, high=hi_arg, low=lo_arg,
            lower_barrier=leg.lower_bar, upper_barrier=leg.upper_bar,
            sigma=sig_val, dt_years=max(dt_bridge_yr, 1e-8), has_ohlc=has_ohlc,
        )
        leg.survival_weight *= float(ev["survival_prob"])
        if leg.kind == "dnt" and leg.survival_weight <= 1e-12:
            leg.survival_weight = 0.0
            leg.knocked_out = True
        return leg.knocked_out, (1 if ev["used_ohlc"] else 0), (0 if ev["used_ohlc"] else 1)

    if leg.kind == "kiko":
        n_o = 0
        n_b = 0
        if leg.ko_barrier is not None:
            is_ko_up = leg.ko_barrier > leg.entry_spot_anchor
            ev_ko = evaluate_bar_barrier_survival(
                s_prev, s_curr, high=hi_arg, low=lo_arg,
                lower_barrier=None if is_ko_up else leg.ko_barrier,
                upper_barrier=leg.ko_barrier if is_ko_up else None,
                sigma=sig_val, dt_years=max(dt_bridge_yr, 1e-8), has_ohlc=has_ohlc,
            )
            leg.ko_survival_weight *= float(ev_ko["survival_prob"])
            n_o += 1 if ev_ko["used_ohlc"] else 0
            n_b += 0 if ev_ko["used_ohlc"] else 1
        if leg.ki_barrier is not None:
            is_ki_up = leg.ki_barrier > leg.entry_spot_anchor
            ev_ki = evaluate_bar_barrier_survival(
                s_prev, s_curr, high=hi_arg, low=lo_arg,
                lower_barrier=None if is_ki_up else leg.ki_barrier,
                upper_barrier=leg.ki_barrier if is_ki_up else None,
                sigma=sig_val, dt_years=max(dt_bridge_yr, 1e-8), has_ohlc=has_ohlc,
            )
            leg.ki_survival_weight *= float(ev_ki["survival_prob"])
        leg.survival_weight = leg.ko_survival_weight
        if leg.ko_survival_weight <= 1e-12:
            leg.ko_survival_weight = 0.0
            leg.survival_weight = 0.0
            leg.knocked_out = True
        return leg.knocked_out, n_o, n_b

    if leg.barrier is not None:
        if leg.kind == "call_ko":
            is_up = True
        elif leg.kind == "put_ko":
            is_up = False
        elif leg.kind in ("rko", "rki"):
            is_up = bool(leg.barrier > leg.entry_spot_anchor)
        else:
            is_up = bool(leg.barrier >= leg.strike)
        ev = evaluate_bar_barrier_survival(
            s_prev, s_curr, high=hi_arg, low=lo_arg,
            lower_barrier=None if is_up else leg.barrier,
            upper_barrier=leg.barrier if is_up else None,
            sigma=sig_val, dt_years=max(dt_bridge_yr, 1e-8), has_ohlc=has_ohlc,
        )
        leg.survival_weight *= float(ev["survival_prob"])
        if leg.kind in {"call_ko", "put_ko", "rko", "nt"} and leg.survival_weight <= 1e-12:
            leg.survival_weight = 0.0
            leg.knocked_out = True
        return leg.knocked_out, (1 if ev["used_ohlc"] else 0), (0 if ev["used_ohlc"] else 1)

    return False, 0, 0


def _resolve_sl_tp_denom_usd(cohort: _OpenCohort, conv: float, notional_usd: float) -> float:
    """Resolve stop-loss / take-profit USD denominator safely for near-zero-cost structures."""
    prem_usd = cohort.entry_prem_abs_q * conv
    if cohort.entry_spot > 0.0 and (cohort.entry_prem_abs_q / cohort.entry_spot) >= 5e-4:
        return max(prem_usd, 1e-12)
    vega_floor = abs(getattr(cohort, "entry_vega_abs_q", 0.0)) * conv
    notional_floor = 0.005 * max(float(notional_usd), 0.0) * cohort.scale
    return max(prem_usd, vega_floor, notional_floor, 1e-12)


def _step_cohort(
    cohort: _OpenCohort,
    surf: _SurfaceArrays,
    t: int,
    config: FXVolBacktestConfig,
    is_last_bar: bool,
    *,
    regime_label: str = "Normal",
    bfix_tn_pips: float | None = None,
    suppress_spot_tc: bool = False,
) -> tuple[dict[str, float], bool, str, int, int]:
    """Advance an open cohort from bar ``t-1`` to bar ``t`` with exact 2nd-order attribution."""
    s_prev, s_curr = float(surf.spot[t - 1]), float(surf.spot[t])
    rd_prev, rd_curr = float(surf.rd[t - 1]), float(surf.rd[t])
    rf_prev, rf_curr = float(surf.rf[t - 1]), float(surf.rf[t])
    ds = s_curr - s_prev
    drd = rd_curr - rd_prev
    drf = rf_curr - rf_prev
    dt_days = max(0.0, float(surf.date_ordinals[t] - surf.date_ordinals[t - 1]))
    dt_yr = dt_days / DAYS_PER_YEAR

    exc = max(abs(surf.high[t] / cohort.entry_spot - 1.0), abs(surf.low[t] / cohort.entry_spot - 1.0)) * 100.0
    cohort.max_excursion_pct = max(cohort.max_excursion_pct, exc)

    # Variance-calendar step duration for Brownian-bridge intra-bar survival
    dt_bridge_yr = dt_yr
    if getattr(config, "use_variance_calendar", False) and dt_days > 0.0:
        try:
            sched = build_forward_variance_schedule(
                surf.pair, surf.dates[t - 1].date(), cohort.expiry_date.date(),
                max(cohort.entry_iv, 1e-4),
                weekend_weight=float(getattr(config, "weekend_weight", 0.25)),
                include_events=False,
            )
            eff_d = sched.effective_days_between(surf.dates[t - 1].date(), surf.dates[t].date())
            if eff_d >= 0.0:
                dt_bridge_yr = eff_d / DAYS_PER_YEAR
        except Exception:
            dt_bridge_yr = dt_yr

    at_expiry = surf.date_ordinals[t] >= cohort.expiry_date.toordinal()
    all_ko = True
    has_ko_barrier = False
    n_ohlc_step = 0
    n_bridge_step = 0
    step_log_r_sq = (math.log(s_curr / max(s_prev, 1e-12)) ** 2) * 252.0 if (s_curr > 0.0 and s_prev > 0.0) else 0.0

    for leg in cohort.legs:
        if leg.is_var_swap:
            leg.var_realized_sq_sum += step_log_r_sq
            leg.var_obs_count += 1
        sig_leg = leg.last_state.get("sigma_used", cohort.entry_iv)
        if leg.kind in {"call_ko", "put_ko", "rko", "nt", "dnt", "kiko"}:
            has_ko_barrier = True
        _, no_i, nb_i = _update_leg_barrier_survival(leg, surf, t, config, sig_leg, dt_bridge_yr)
        n_ohlc_step += no_i
        n_bridge_step += nb_i
        if not leg.knocked_out:
            all_ko = False
    knocked_out_exit = has_ko_barrier and all_ko
    surv_vals = [l.survival_weight for l in cohort.legs]
    cohort.survival_weight = float(np.mean(surv_vals)) if surv_vals else 1.0

    new_states: list[dict[str, float]] = []
    gap_bar = False
    for leg in cohort.legs:
        st_new = _price_open_leg(leg, surf, t, config, force_expiry=(at_expiry and leg.expiry_date <= cohort.expiry_date))
        if not math.isfinite(st_new["price"]):
            gap_bar = True
            break
        new_states.append(st_new)

    if gap_bar:
        return {
            "d_v": 0.0, "delta": 0.0, "gamma": 0.0, "vega": 0.0, "theta": 0.0,
            "vanna": 0.0, "volga": 0.0, "hedge_carry": 0.0, "tc": 0.0, "residual": 0.0,
            "total": 0.0, "opt_delta": 0.0, "net_delta": cohort.hedge_pos * cohort.scale,
            "net_vega_usd": 0.0, "gap": 1.0,
        }, is_last_bar, ("end_of_sample" if is_last_bar else ""), n_ohlc_step, n_bridge_step

    dv_q = gam_q = veg_q = th_q = van_q = vol_q = rho_q = opt_dl_prev = opt_dl_curr = opt_vg_curr = opt_gm_curr = 0.0
    v_curr_signed_q = 0.0

    for leg, st_new in zip(cohort.legs, new_states):
        st_old = leg.last_state
        w = leg.weight
        dv_q += w * (st_new["price"] - st_old["price"])
        v_curr_signed_q += w * st_new["price"]
        sig_old = st_old.get("sigma_used", float("nan"))
        sig_new = st_new.get("sigma_used", float("nan"))
        dsig = (sig_new - sig_old) if (math.isfinite(sig_old) and math.isfinite(sig_new)) else 0.0

        opt_dl_prev += w * st_old["delta"]
        opt_dl_curr += w * st_new["delta"]
        opt_vg_curr += w * st_new["vega"]
        opt_gm_curr += w * st_new["gamma"]
        gam_q += w * 0.5 * st_old["gamma"] * (ds * ds)
        veg_q += w * st_old["vega_raw"] * dsig
        th_q += w * st_old["theta"] * dt_days
        van_q += w * st_old["vanna"] * ds * dsig
        vol_q += w * 0.5 * st_old["volga"] * (dsig * dsig)
        rho_q += w * (st_old["rho_d"] * drd + st_old["rho_f"] * drf)
        leg.last_state = st_new

    if getattr(config, "use_bfix_tn_funding", False) and bfix_tn_pips is not None and math.isfinite(bfix_tn_pips):
        # Market BFIX T/N swap points already price the full spot-roll calendar span (incl. 3-day weekends);
        # never multiply by dt_days or weekend carry gets triple-counted on Mondays.
        hedge_carry_only_q = -cohort.hedge_pos * (float(bfix_tn_pips) / max(surf.pip_scale, 1.0))
    else:
        hedge_carry_only_q = cohort.hedge_pos * s_prev * (rf_prev - rd_prev) * dt_yr

    pnl_delta_q = (opt_dl_prev + cohort.hedge_pos) * ds
    pnl_hc_q = hedge_carry_only_q + rho_q
    opt_taylor_q = opt_dl_prev * ds + gam_q + veg_q + th_q + van_q + vol_q + rho_q
    pnl_resid_q = dv_q - opt_taylor_q
    gross_q = dv_q + cohort.hedge_pos * ds + hedge_carry_only_q

    conv = _quote_to_usd_factor(surf.base_ccy, surf.quote_ccy, s_curr, cohort.entry_spot, config.notional_usd, cohort.scale)
    cohort.cum_gross_usd += gross_q * conv

    # Determine exit trigger (near-zero-cost structures like RRs/Seagulls floor SL/TP denominator at vega risk or 50bps notional)
    exit_reason = ""
    prem_denom = _resolve_sl_tp_denom_usd(cohort, conv, config.notional_usd)
    cum_net_pct_prem = ((cohort.cum_gross_usd - cohort.cum_tc_usd) / prem_denom) * 100.0
    if knocked_out_exit:
        exit_reason = "knocked_out"
    elif at_expiry:
        exit_reason = "expiry"
    elif config.stop_loss_pct_prem is not None and cum_net_pct_prem <= -abs(float(config.stop_loss_pct_prem)):
        exit_reason = "stop_loss"
    elif config.take_profit_pct_prem is not None and cum_net_pct_prem >= abs(float(config.take_profit_pct_prem)):
        exit_reason = "take_profit"
    elif t >= cohort.planned_exit_idx:
        exit_reason = "event_exit" if config.hold_mode == "event_only" else "roll"
    elif is_last_bar:
        exit_reason = "end_of_sample"

    # Rebalance or unwind hedge + closing option vega TC
    tc_q = 0.0
    closing = bool(exit_reason)
    spot_tc_frac = max(0.0, float(config.spot_tc_bps)) * 1e-4
    if closing:
        if not knocked_out_exit:
            for leg in cohort.legs:
                if not (at_expiry and leg.expiry_date <= cohort.expiry_date):
                    tc_q += _leg_vol_tc_q(leg, regime_label, config)
        if abs(cohort.hedge_pos) > 1e-12:
            if not suppress_spot_tc:
                tc_q += abs(cohort.hedge_pos) * s_curr * spot_tc_frac
            cohort.hedge_pos = 0.0
    else:
        hedge_mode = str(config.delta_hedge or "none").strip().lower()
        net_dl_now = opt_dl_curr + cohort.hedge_pos
        tau_rem = max(0.0, float(cohort.expiry_date.toordinal() - surf.date_ordinals[t])) / DAYS_PER_YEAR
        do_rehedge = False
        if hedge_mode == "daily":
            do_rehedge = True
        elif hedge_mode == "band":
            do_rehedge = abs(net_dl_now) > max(0.0, float(config.hedge_band))
        elif hedge_mode == "whalley_wilmott":
            ww_band = compute_whalley_wilmott_band(
                s_curr, opt_gm_curr, spot_tc_frac,
                risk_aversion=float(getattr(config, "ww_risk_aversion", 1.0)),
                rd=rd_curr, tau=tau_rem,
            )
            do_rehedge = abs(net_dl_now) > ww_band
        if do_rehedge:
            dh = -opt_dl_curr - cohort.hedge_pos
            if not suppress_spot_tc:
                tc_q += abs(dh) * s_curr * spot_tc_frac
            cohort.hedge_pos = -opt_dl_curr

    cohort.cum_tc_q += tc_q
    cohort.cum_tc_usd += tc_q * conv
    total_q = gross_q - tc_q

    step_dict = {
        "d_v": dv_q * conv,
        "delta": pnl_delta_q * conv,
        "gamma": gam_q * conv,
        "vega": veg_q * conv,
        "theta": th_q * conv,
        "vanna": van_q * conv,
        "volga": vol_q * conv,
        "hedge_carry": pnl_hc_q * conv,
        "tc": -tc_q * conv,
        "residual": pnl_resid_q * conv,
        "total": total_q * conv,
        "opt_delta": 0.0 if closing else opt_dl_curr * cohort.scale,
        "net_delta": 0.0 if closing else (opt_dl_curr + cohort.hedge_pos) * cohort.scale,
        "net_vega_usd": 0.0 if closing else opt_vg_curr * conv,
        "v_curr_signed_q": v_curr_signed_q,
        "gap": 0.0,
    }
    return step_dict, closing, exit_reason, n_ohlc_step, n_bridge_step


def _build_trade_record(
    cohort: _OpenCohort,
    surf: _SurfaceArrays,
    t: int,
    exit_reason: str,
    v_exit_signed_q: float,
    split_ts: pd.Timestamp,
    event_idx_list: list[tuple[int, str]],
    config: FXVolBacktestConfig,
) -> dict[str, Any]:
    s_exit = float(surf.spot[t])
    s_entry = cohort.entry_spot
    exit_date = surf.dates[t]
    ev_tag = cohort.event_tag
    if not ev_tag:
        hits = [et for idx, et in event_idx_list if cohort.entry_idx < idx <= t]
        ev_tag = ",".join(dict.fromkeys(hits)) if hits else ""

    tau_rem = max(0.0, float(cohort.expiry_date.toordinal() - surf.date_ordinals[t])) / DAYS_PER_YEAR
    exit_iv, _, _, _, _ = _surface_quotes_at(surf, t, max(tau_rem, TENOR_TO_YEARS["ON"]))
    if not math.isfinite(exit_iv):
        exit_iv = cohort.entry_iv

    # Exact quote->USD terminal gross PnL for unhedged trades so |S_T - K| == P_0 -> gross == 0.0
    is_unhedged = str(config.delta_hedge or "none").strip().lower() == "none"
    conv_exit = _quote_to_usd_factor(
        surf.base_ccy, surf.quote_ccy, s_exit, s_entry, config.notional_usd, cohort.scale
    )
    if is_unhedged:
        gross_usd = (v_exit_signed_q - cohort.entry_prem_signed_q) * conv_exit
    else:
        gross_usd = cohort.cum_gross_usd
    tc_usd = cohort.cum_tc_usd
    net_usd = gross_usd - tc_usd
    denom_usd = max(config.notional_usd * cohort.scale, 1e-8)

    tc_pct_spot = (cohort.cum_tc_q / max(s_entry, 1e-8)) * 100.0
    be_pre = cohort.be_pre_cost_pct
    be_post = (be_pre + tc_pct_spot) if cohort.direction_sign > 0 else max(0.0, be_pre - tc_pct_spot)

    real_move = abs(s_exit / s_entry - 1.0) * 100.0
    real_vs_k = abs(s_exit - cohort.atm_strike) / max(s_entry, 1e-8) * 100.0
    ratio = real_move / be_pre if (math.isfinite(be_pre) and be_pre > 1e-9) else float("nan")
    hv_e = cohort.hv21_entry
    hv_imp = hv_e * math.sqrt(cohort.tau_entry) * _SQRT_2_OVER_PI * 100.0 if math.isfinite(hv_e) else float("nan")
    hv_1s = hv_e * math.sqrt(cohort.tau_entry) * 100.0 if math.isfinite(hv_e) else float("nan")

    return {
        "cohort_id": cohort.cohort_id,
        "pair": surf.pair,
        "structure": config.structure,
        "direction": cohort.direction_label,
        "tenor": str(config.tenor).upper(),
        "entry_date": cohort.entry_date,
        "exit_date": exit_date,
        "expiry_date": cohort.expiry_date,
        "hold_bars": int(t - cohort.entry_idx),
        "entry_spot": s_entry,
        "exit_spot": s_exit,
        "strikes": cohort.strikes_label,
        "atm_strike": cohort.atm_strike,
        "entry_iv_pct": cohort.entry_iv * 100.0,
        "exit_iv_pct": exit_iv * 100.0,
        "iv_change_pts": (exit_iv - cohort.entry_iv) * 100.0,
        "entry_prem_pct": (cohort.entry_prem_abs_q / s_entry) * 100.0,
        "signed_entry_prem_pct": (cohort.entry_prem_signed_q / s_entry) * 100.0,
        "entry_prem_pips": cohort.entry_prem_abs_q * surf.pip_scale,
        "be_pre_cost_pct": be_pre,
        "be_post_cost_pct": be_post,
        "realized_move_pct": real_move,
        "realized_move_vs_strike_pct": real_vs_k,
        "max_excursion_pct": cohort.max_excursion_pct,
        "hv21_entry_pct": hv_e * 100.0 if math.isfinite(hv_e) else float("nan"),
        "hv21_implied_move_pct": hv_imp,
        "hv21_1sigma_move_pct": hv_1s,
        "realized_to_be_ratio": ratio,
        "beat_be": bool(math.isfinite(be_pre) and real_move > be_pre),
        "exit_reason": exit_reason,
        "event_tag": ev_tag,
        "regime_entry": cohort.regime_entry,
        "is_oos_flag": "IS" if exit_date <= split_ts else "OOS",
        "survival_weight": float(cohort.survival_weight),
        "gross_pnl_usd": float(gross_usd),
        "tc_usd": float(tc_usd),
        "net_pnl_usd": float(net_usd),
        "gross_pnl_pct": float(gross_usd / denom_usd * 100.0),
        "net_pnl_pct": float(net_usd / denom_usd * 100.0),
    }


# ---------------------------------------------------------------------------
# Metrics, Event/Regime Breakdowns & Causal Walk-Forward
# ---------------------------------------------------------------------------


def _compute_slice_metrics(
    daily_ret: pd.Series,
    pnl_usd: pd.Series,
    trades: pd.DataFrame,
    tc_drag_usd: float,
    abs_resid_sum: float,
    abs_dv_sum: float,
    notional_usd: float = 10_000_000.0,
    n_trials: int = 1,
) -> dict[str, Any]:
    r = pd.to_numeric(daily_ret, errors="coerce").dropna().to_numpy(dtype=float)
    n_days = int(len(r))
    total_pnl = float(pd.to_numeric(pnl_usd, errors="coerce").fillna(0.0).sum()) if len(pnl_usd) else 0.0
    total_ret_pct = (total_pnl / max(notional_usd, 1e-8)) * 100.0

    if n_days >= 2:
        # Geometric annualized return clamped cleanly above -100%
        clipped = np.clip(1.0 + r, 1e-6, None)
        comp = float(np.prod(clipped))
        ann_ret = (comp ** (252.0 / n_days) - 1.0) * 100.0
        vol = float(np.std(r, ddof=1))
        ann_vol = vol * _SQRT_252 * 100.0
        mean_r = float(np.mean(r))
        sharpe = (mean_r / vol) * _SQRT_252 if vol > 1e-12 else 0.0
        downside_dev = float(np.sqrt(np.mean(np.minimum(r, 0.0) ** 2)))
        sortino = (mean_r / downside_dev) * _SQRT_252 if downside_dev > 1e-12 else 0.0
        eq = np.cumprod(clipped)
        peak = np.maximum.accumulate(eq)
        dd = (eq - peak) / np.maximum(peak, 1e-12)
        max_dd_pct = float(np.min(dd)) * 100.0
        calmar = (ann_ret / abs(max_dd_pct)) if abs(max_dd_pct) > 1e-9 else 0.0
        dsr_val = float(deflated_sharpe_ratio(r, n_trials=max(1, n_trials), annualization=252)["dsr"])
    else:
        ann_ret = ann_vol = sharpe = sortino = max_dd_pct = calmar = dsr_val = 0.0

    n_trades = int(len(trades))
    if n_trades > 0:
        t_pnl = pd.to_numeric(trades["net_pnl_usd"], errors="coerce").dropna()
        wins = t_pnl[t_pnl > 0.0]
        losses = t_pnl[t_pnl < 0.0]
        hit_rate = float(len(wins) / max(1, len(t_pnl)) * 100.0)
        pf = float(wins.sum() / abs(losses.sum())) if abs(losses.sum()) > 1e-12 else (
            float("inf") if wins.sum() > 0.0 else 0.0
        )
        be_beat = float(trades["beat_be"].astype(bool).mean() * 100.0)
        r_be = pd.to_numeric(trades["realized_to_be_ratio"], errors="coerce").dropna()
        avg_r_be = float(r_be.mean()) if len(r_be) else float("nan")
        iv_chg = pd.to_numeric(trades["iv_change_pts"], errors="coerce").dropna()
        mean_iv_crush = float(iv_chg.mean()) if len(iv_chg) else float("nan")
    else:
        hit_rate = pf = be_beat = 0.0
        avg_r_be = mean_iv_crush = float("nan")

    resid_ratio = float(abs_resid_sum / abs_dv_sum) if abs_dv_sum > 1e-9 else 0.0
    return {
        "total_return_pct": float(total_ret_pct),
        "total_pnl_usd": float(total_pnl),
        "ann_return_pct": float(ann_ret),
        "ann_vol_pct": float(ann_vol),
        "sharpe": float(sharpe),
        "sortino": float(sortino),
        "calmar": float(calmar),
        "max_dd_pct": float(max_dd_pct),
        "hit_rate_pct": float(hit_rate),
        "profit_factor": float(pf) if math.isfinite(pf) else None,
        "be_beat_rate_pct": float(be_beat),
        "avg_realized_to_be": avg_r_be,
        "mean_iv_crush_pts": mean_iv_crush,
        "tc_drag_usd": float(tc_drag_usd),
        "tc_drag_pct": float(tc_drag_usd / max(notional_usd, 1e-8) * 100.0),
        "trade_count": n_trades,
        "n_days": n_days,
        "residual_ratio": resid_ratio,
        "dsr": float(dsr_val),
        "oos_is_sharpe_decay": None,
    }


def _build_event_breakdown(daily_df: pd.DataFrame, trades_df: pd.DataFrame) -> pd.DataFrame:
    if daily_df.empty and trades_df.empty:
        return pd.DataFrame(columns=_EVENT_COLS)

    buckets: dict[str, list[dict[str, Any]]] = {}
    if not trades_df.empty:
        for _, row in trades_df.iterrows():
            raw_tag = str(row.get("event_tag", "") or "").strip()
            tags = [x.strip() for x in raw_tag.split(",") if x.strip()] if raw_tag else ["Ex-Event"]
            for tg in tags:
                buckets.setdefault(tg, []).append(row.to_dict())

    day_counts: dict[str, int] = {}
    if not daily_df.empty:
        for raw_tag in daily_df["active_event"].astype(str):
            tags = [x.strip() for x in raw_tag.split(",") if x.strip()] if raw_tag.strip() else ["Ex-Event"]
            for tg in tags:
                day_counts[tg] = day_counts.get(tg, 0) + 1

    all_keys = sorted(k for k in (set(buckets) | set(day_counts)) if k != "Ex-Event")
    if "Ex-Event" in buckets or "Ex-Event" in day_counts:
        all_keys.append("Ex-Event")

    rows: list[dict[str, Any]] = []
    for key in all_keys:
        t_list = buckets.get(key, [])
        t_sub = pd.DataFrame(t_list) if t_list else pd.DataFrame(columns=_TRADE_COLS)
        n_tr = len(t_sub)
        rows.append({
            "event_type": key,
            "n_trades": n_tr,
            "n_days": int(day_counts.get(key, 0)),
            "mean_pnl_usd": float(t_sub["net_pnl_usd"].mean()) if n_tr else 0.0,
            "mean_pnl_pct": float(t_sub["net_pnl_pct"].mean()) if n_tr else 0.0,
            "total_pnl_usd": float(t_sub["net_pnl_usd"].sum()) if n_tr else 0.0,
            "win_rate_pct": float((t_sub["net_pnl_usd"] > 0.0).mean() * 100.0) if n_tr else 0.0,
            "mean_iv_change_pts": float(t_sub["iv_change_pts"].mean()) if n_tr else float("nan"),
            "avg_realized_to_be": float(pd.to_numeric(t_sub["realized_to_be_ratio"], errors="coerce").mean()) if n_tr else float("nan"),
            "be_beat_rate_pct": float(t_sub["beat_be"].astype(bool).mean() * 100.0) if n_tr else 0.0,
        })
    return pd.DataFrame(rows, columns=_EVENT_COLS)


def _build_regime_breakdown(daily_df: pd.DataFrame, trades_df: pd.DataFrame) -> pd.DataFrame:
    if daily_df.empty:
        return pd.DataFrame(columns=_REGIME_COLS)
    total_days = max(1, len(daily_df))
    rows: list[dict[str, Any]] = []
    for label in ("Low", "Normal", "Crisis"):
        sub = daily_df[daily_df["regime"] == label]
        t_sub = trades_df[trades_df["regime_entry"] == label] if not trades_df.empty else pd.DataFrame(columns=_TRADE_COLS)
        r = sub["daily_ret"].to_numpy(dtype=float)
        n_d = len(sub)
        if n_d >= 2:
            sd = float(np.std(r, ddof=1))
            mu = float(np.mean(r))
            ann_ret = mu * 252.0 * 100.0
            ann_vol = sd * _SQRT_252 * 100.0
            sharpe = (mu / sd) * _SQRT_252 if sd > 1e-12 else 0.0
        else:
            ann_ret = ann_vol = sharpe = 0.0
        n_tr = len(t_sub)
        rows.append({
            "regime": label,
            "regime_tier": REGIME_TIER_MAP[label],
            "n_days": n_d,
            "pct_days": float(n_d / total_days * 100.0),
            "ann_return_pct": float(ann_ret),
            "ann_vol_pct": float(ann_vol),
            "sharpe": float(sharpe),
            "total_pnl_usd": float(sub["pnl_usd"].sum()) if n_d else 0.0,
            "mean_daily_pnl_usd": float(sub["pnl_usd"].mean()) if n_d else 0.0,
            "n_trades": n_tr,
            "win_rate_pct": float((t_sub["net_pnl_usd"] > 0.0).mean() * 100.0) if n_tr else 0.0,
            "be_beat_rate_pct": float(t_sub["beat_be"].astype(bool).mean() * 100.0) if n_tr else 0.0,
        })
    return pd.DataFrame(rows, columns=_REGIME_COLS)


def _resolve_split_index(dates: pd.DatetimeIndex, config: FXVolBacktestConfig) -> int:
    n = len(dates)
    if config.split_date is not None:
        sp = pd.Timestamp(config.split_date)
        idx = int(dates.searchsorted(sp, side="right")) - 1
        return max(0, min(n - 1, idx))
    ratio = float(np.clip(config.is_ratio, 0.10, 0.95))
    return max(0, min(n - 2, int(round(n * ratio)) - 1)) if n >= 2 else 0


def _build_walk_forward_folds(
    daily_df: pd.DataFrame,
    trades_df: pd.DataFrame,
    config: FXVolBacktestConfig,
    split_idx: int,
    warmup_bars: int,
) -> pd.DataFrame:
    """Summarize causal walk-forward IS/OOS folds with mandatory warm-up bar accounting."""
    n = len(daily_df)
    if n < 10:
        return pd.DataFrame(columns=_WF_COLS)
    mode = str(config.wf_mode or "expanding").strip().lower()
    n_folds = max(1, int(config.wf_folds))

    slices: list[tuple[int, int, int, int]] = []  # (is_s, is_e, oos_s, oos_e)
    if mode == "fixed" or n_folds == 1 or n < 30:
        oos_s = min(n - 1, split_idx + 1)
        if oos_s <= n - 1:
            slices.append((0, split_idx, oos_s, n - 1))
    else:
        min_train = max(warmup_bars, int(n * 0.40))
        min_train = min(min_train, max(5, n - n_folds * 3))
        rem = n - min_train
        fold_len = max(2, rem // n_folds)
        for k in range(n_folds):
            oos_s = min_train + k * fold_len
            if oos_s >= n - 1:
                break
            oos_e = (n - 1) if (k == n_folds - 1) else min(n - 1, oos_s + fold_len - 1)
            is_s = 0 if mode == "expanding" else max(0, oos_s - min_train)
            is_e = oos_s - 1
            if is_e > is_s and oos_e >= oos_s:
                slices.append((is_s, is_e, oos_s, oos_e))

    rows: list[dict[str, Any]] = []
    dates = daily_df["date"].reset_index(drop=True)
    for f_idx, (is_s, is_e, oos_s, oos_e) in enumerate(slices, start=1):
        sub_is = daily_df.iloc[is_s : is_e + 1]
        sub_oos = daily_df.iloc[oos_s : oos_e + 1]
        ts_is_s, ts_is_e = dates.iloc[is_s], dates.iloc[is_e]
        ts_oos_s, ts_oos_e = dates.iloc[oos_s], dates.iloc[oos_e]

        if not trades_df.empty:
            tr_is = trades_df[(trades_df["entry_date"] >= ts_is_s) & (trades_df["exit_date"] <= ts_is_e)]
            tr_oos = trades_df[(trades_df["exit_date"] >= ts_oos_s) & (trades_df["exit_date"] <= ts_oos_e)]
        else:
            tr_is = tr_oos = pd.DataFrame(columns=_TRADE_COLS)

        m_is = _compute_slice_metrics(
            sub_is["daily_ret"], sub_is["pnl_usd"], tr_is,
            float((-sub_is["pnl_tc"]).sum()), 0.0, 0.0, config.notional_usd,
        )
        m_oos = _compute_slice_metrics(
            sub_oos["daily_ret"], sub_oos["pnl_usd"], tr_oos,
            float((-sub_oos["pnl_tc"]).sum()), 0.0, 0.0, config.notional_usd,
        )
        decay = (m_oos["sharpe"] / m_is["sharpe"]) if abs(m_is["sharpe"]) > 1e-6 else None
        rows.append({
            "fold": f_idx,
            "mode": mode,
            "warmup_bars": int(min(warmup_bars, oos_s)),
            "is_start": str(ts_is_s.date()),
            "is_end": str(ts_is_e.date()),
            "oos_start": str(ts_oos_s.date()),
            "oos_end": str(ts_oos_e.date()),
            "is_days": int(len(sub_is)),
            "oos_days": int(len(sub_oos)),
            "is_trades": int(m_is["trade_count"]),
            "oos_trades": int(m_oos["trade_count"]),
            "is_sharpe": float(m_is["sharpe"]),
            "oos_sharpe": float(m_oos["sharpe"]),
            "is_return_pct": float(m_is["total_return_pct"]),
            "oos_return_pct": float(m_oos["total_return_pct"]),
            "oos_max_dd_pct": float(m_oos["max_dd_pct"]),
            "oos_be_beat_rate_pct": float(m_oos["be_beat_rate_pct"]),
            "oos_is_decay": decay,
        })
    return pd.DataFrame(rows, columns=_WF_COLS)


# ---------------------------------------------------------------------------
# Core Public Entrypoint
# ---------------------------------------------------------------------------


def _run_backtest_with_surface(
    config: FXVolBacktestConfig,
    surf: _SurfaceArrays,
    ohlc: pd.DataFrame | None,
    *,
    run_wf: bool = True,
    n_trials: int = 1,
    precomputed_regimes: pd.Series | None = None,
    bfix_tn_series: pd.Series | None = None,
) -> FXVolBacktestResult:
    n = len(surf.dates)
    warnings = list(surf.warnings)
    status = surf.data_status
    if not math.isfinite(float(config.notional_usd)) or float(config.notional_usd) <= 0.0:
        warnings.append(f"Invalid notional_usd={config.notional_usd!r}; notional_usd must be finite and > 0.")
        return _empty_result(DataStatus.UNAVAILABLE.value, warnings, {"pair": surf.pair})
    specs = _get_structure_specs(config)
    if not specs:
        warnings.append("No option legs defined for requested structure / custom_legs.")
        return _empty_result(DataStatus.UNAVAILABLE.value, warnings, {"pair": surf.pair})

    bfix_tn_arr: np.ndarray | None = None
    if getattr(config, "use_bfix_tn_funding", False):
        if bfix_tn_series is None:
            loaded_tn, tn_warns = load_bfix_tn_series(surf.pair, surf.dates, bfix_cut=config.bfix_cut)
            warnings.extend(tn_warns)
        else:
            loaded_tn, tn_warns = load_bfix_tn_series(
                surf.pair, surf.dates, bfix_cut=config.bfix_cut, bfix_tn_map={surf.pair: bfix_tn_series}
            )
            warnings.extend(tn_warns)
        if loaded_tn is not None:
            bfix_tn_arr = loaded_tn.to_numpy(dtype=float)

    tenor_key = str(config.tenor).strip().upper()
    tau_tenor = TENOR_TO_YEARS.get(tenor_key, 30.0 / 365.0)
    cal_days = TENOR_CAL_DAYS.get(tenor_key, 30)
    tenor_bars = TENOR_TRADING_BARS.get(tenor_key, 21)

    iv_atm_arr = np.array(
        [interpolate_total_variance_vol(tau_tenor, surf.pillar_taus, surf.atm[i]) for i in range(n)],
        dtype=float,
    )
    rr25_arr = np.array([_interp_linear_pillar(tau_tenor, surf.pillar_taus, surf.rr25[i]) for i in range(n)], dtype=float)
    bf25_arr = np.array([_interp_linear_pillar(tau_tenor, surf.pillar_taus, surf.bf25[i]) for i in range(n)], dtype=float)

    spot_ser = pd.Series(surf.spot, index=surf.dates, dtype=float)
    iv_ser = pd.Series(iv_atm_arr, index=surf.dates, dtype=float)
    rr25_ser = pd.Series(rr25_arr, index=surf.dates, dtype=float)
    bf25_ser = pd.Series(bf25_arr, index=surf.dates, dtype=float)

    hv21_ser = _compute_causal_rv(spot_ser, ohlc, int(config.hv_window), config.hv_estimator, causal_shift=0)
    hv21_sig = hv21_ser.shift(1)
    hv21_arr = hv21_ser.to_numpy(dtype=float)

    if precomputed_regimes is not None and len(precomputed_regimes) == n:
        regimes_ser = precomputed_regimes
    else:
        regimes_ser = compute_causal_hmm_regimes(iv_ser * 100.0, min_history=60, refit_step=21)
    regimes_arr = regimes_ser.astype(str).to_numpy()

    # Strict 1-bar causal lag across ALL surface & regime inputs so bar-t entry decisions
    # depend exclusively on information observed at bar t-1 close (zero same-bar lookahead).
    sig_arr = _compute_signal_series(
        config.signal_gate,
        iv_ser.shift(1),
        hv21_sig,
        rr25_ser.shift(1),
        bf25_ser.shift(1),
        regimes_ser.shift(1),
    )
    active_events, ev_entry_map, ev_idx_list = _build_event_maps(
        surf.dates, config.event_types, config.event_pre_days, config.event_post_days
    )
    ev_ord_set = {idx for idx, _ in ev_idx_list}

    split_idx = _resolve_split_index(surf.dates, config)
    split_ts = surf.dates[split_idx]
    hold_mode = str(config.hold_mode or "expiry").strip().lower()
    hold_bars = max(1, int(config.hold_days)) if hold_mode in {"fixed_days", "overlapping"} else tenor_bars
    cohort_scale = (1.0 / float(hold_bars)) if hold_mode == "overlapping" else 1.0

    # Pre-allocated daily accumulators
    p_dv = np.zeros(n); p_dl = np.zeros(n); p_gm = np.zeros(n); p_vg = np.zeros(n)
    p_th = np.zeros(n); p_va = np.zeros(n); p_vo = np.zeros(n); p_hc = np.zeros(n)
    p_tc = np.zeros(n); p_rs = np.zeros(n); p_tot = np.zeros(n)
    exp_opt_dl = np.zeros(n); exp_net_dl = np.zeros(n); exp_net_vg = np.zeros(n)
    active_cnt = np.zeros(n, dtype=int)

    open_cohorts: list[_OpenCohort] = []
    closed_trades: list[dict[str, Any]] = []
    trade_paths: dict[int, pd.DataFrame] = {}
    next_cid = 1
    gap_count = 0
    total_ohlc_evals = 0
    total_bridge_evals = 0

    for t in range(n):
        is_last = t == n - 1
        survivors: list[_OpenCohort] = []
        if t > 0:
            tn_pips = float(bfix_tn_arr[t - 1]) if (bfix_tn_arr is not None and math.isfinite(bfix_tn_arr[t - 1])) else None
            for ch in open_cohorts:
                step, closing, reason, no_e, nb_e = _step_cohort(
                    ch, surf, t, config, is_last,
                    regime_label=str(regimes_arr[t]),
                    bfix_tn_pips=tn_pips,
                )
                total_ohlc_evals += no_e
                total_bridge_evals += nb_e
                gap_count += int(step["gap"])
                p_dv[t] += step["d_v"]; p_dl[t] += step["delta"]; p_gm[t] += step["gamma"]
                p_vg[t] += step["vega"]; p_th[t] += step["theta"]; p_va[t] += step["vanna"]
                p_vo[t] += step["volga"]; p_hc[t] += step["hedge_carry"]; p_tc[t] += step["tc"]
                p_rs[t] += step["residual"]; p_tot[t] += step["total"]
                exp_opt_dl[t] += step["opt_delta"]; exp_net_dl[t] += step["net_delta"]
                exp_net_vg[t] += step.get("net_vega_usd", 0.0)
                prev_cum = ch.path_rows[-1]["cum_pnl_usd"] if ch.path_rows else 0.0
                ch.path_rows.append({
                    "date": surf.dates[t],
                    "spot": float(surf.spot[t]),
                    "high": float(surf.high[t]),
                    "low": float(surf.low[t]),
                    "iv_atm": float(iv_atm_arr[t]) if math.isfinite(iv_atm_arr[t]) else float("nan"),
                    "survival_weight": float(ch.survival_weight),
                    "pnl_delta": float(step["delta"]),
                    "pnl_gamma": float(step["gamma"]),
                    "pnl_vega": float(step["vega"]),
                    "pnl_theta": float(step["theta"]),
                    "pnl_vanna": float(step["vanna"]),
                    "pnl_volga": float(step["volga"]),
                    "pnl_carry": float(step["hedge_carry"]),
                    "pnl_tc": float(step["tc"]),
                    "pnl_residual": float(step["residual"]),
                    "daily_pnl_usd": float(step["total"]),
                    "cum_pnl_usd": float(prev_cum + step["total"]),
                })
                if closing:
                    closed_trades.append(_build_trade_record(
                        ch, surf, t, reason, step.get("v_curr_signed_q", 0.0), split_ts, ev_idx_list, config
                    ))
                    trade_paths[ch.cohort_id] = pd.DataFrame(ch.path_rows)
                else:
                    survivors.append(ch)
        open_cohorts = survivors

        # Entry evaluation (skip on final bar since holding period would be 0)
        if not is_last:
            can_enter = False
            planned_exit = n - 1
            ev_tag = ""
            if hold_mode == "overlapping":
                can_enter = len(open_cohorts) < hold_bars
                planned_exit = min(n - 1, t + hold_bars)
            elif hold_mode == "event_only":
                if t in ev_entry_map and not open_cohorts:
                    planned_exit, ev_tag = ev_entry_map[t]
                    can_enter = True
            elif hold_mode == "ex_event":
                if not open_cohorts and not active_events[t]:
                    exp_ord = resolve_fx_option_expiry(surf.pair, surf.dates[t], tenor_key).toordinal()
                    exp_pos = int(np.searchsorted(surf.date_ordinals, exp_ord, side="left"))
                    planned_exit = min(n - 1, exp_pos)
                    has_ev = any(j in ev_ord_set for j in range(t, planned_exit + 1))
                    can_enter = not has_ev
            elif hold_mode == "fixed_days":
                if not open_cohorts:
                    can_enter = True
                    planned_exit = min(n - 1, t + hold_bars)
            else:  # "expiry"
                if not open_cohorts:
                    exp_ord = resolve_fx_option_expiry(surf.pair, surf.dates[t], tenor_key).toordinal()
                    exp_pos = int(np.searchsorted(surf.date_ordinals, exp_ord, side="left"))
                    planned_exit = min(n - 1, max(t + 1, exp_pos))
                    can_enter = True

            if can_enter:
                dir_sign = _evaluate_entry_direction(config, float(sig_arr[t]))
                if dir_sign != 0.0:
                    ch = _open_cohort(
                        next_cid, t, planned_exit, dir_sign, cohort_scale, ev_tag,
                        regimes_arr[t], float(hv21_arr[t]), specs, surf, config,
                    )
                    if ch is not None:
                        next_cid += 1
                        conv_open = _quote_to_usd_factor(
                            surf.base_ccy, surf.quote_ccy, ch.entry_spot, ch.entry_spot,
                            config.notional_usd, ch.scale,
                        )
                        open_tc_usd = ch.open_tc_q * conv_open
                        ch.cum_tc_usd = open_tc_usd
                        p_tc[t] -= open_tc_usd
                        p_tot[t] -= open_tc_usd
                        opt_d0 = sum(l.weight * l.last_state["delta"] for l in ch.legs)
                        opt_v0 = sum(l.weight * l.last_state["vega"] for l in ch.legs)
                        exp_opt_dl[t] += opt_d0 * ch.scale
                        exp_net_dl[t] += (opt_d0 + ch.hedge_pos) * ch.scale
                        exp_net_vg[t] += opt_v0 * conv_open
                        ch.path_rows.append({
                            "date": surf.dates[t],
                            "spot": float(surf.spot[t]),
                            "high": float(surf.high[t]),
                            "low": float(surf.low[t]),
                            "iv_atm": float(iv_atm_arr[t]) if math.isfinite(iv_atm_arr[t]) else float("nan"),
                            "survival_weight": float(ch.survival_weight),
                            "pnl_delta": 0.0, "pnl_gamma": 0.0, "pnl_vega": 0.0,
                            "pnl_theta": 0.0, "pnl_vanna": 0.0, "pnl_volga": 0.0,
                            "pnl_carry": 0.0, "pnl_tc": float(-open_tc_usd), "pnl_residual": 0.0,
                            "daily_pnl_usd": float(-open_tc_usd),
                            "cum_pnl_usd": float(-open_tc_usd),
                        })
                        open_cohorts.append(ch)

        active_cnt[t] = len(open_cohorts)

    for ch in open_cohorts:
        if ch.path_rows:
            trade_paths[ch.cohort_id] = pd.DataFrame(ch.path_rows)

    if gap_count > 0:
        warnings.append(f"Encountered {gap_count} cohort-bar ATM vol NaN gaps; carried forward with zero MTM change.")
        if status == DataStatus.VALID.value:
            status = DataStatus.DEGRADED.value

    notional = max(float(config.notional_usd), 1e-8)
    daily_ret = p_tot / notional
    equity_usd = notional + np.cumsum(p_tot)
    equity_pct = (equity_usd / notional - 1.0) * 100.0
    comp_eq = np.cumprod(np.clip(1.0 + daily_ret, 1e-6, None))
    run_peak = np.maximum.accumulate(comp_eq)
    dd_pct = (comp_eq - run_peak) / np.maximum(run_peak, 1e-12) * 100.0
    abs_dv = np.abs(p_dv)
    resid_ratio_bar = np.divide(np.abs(p_rs), abs_dv, out=np.zeros_like(p_rs), where=abs_dv > 1e-9)
    is_oos_arr = np.where(np.arange(n) <= split_idx, "IS", "OOS")

    daily_df = pd.DataFrame(
        {
            "date": surf.dates,
            "spot": surf.spot,
            "equity_usd": equity_usd,
            "equity_pct": equity_pct,
            "drawdown_pct": dd_pct,
            "pnl_usd": p_tot,
            "pnl_pct": daily_ret * 100.0,
            "daily_ret": daily_ret,
            "opt_mtm_change_usd": p_dv,
            "pnl_delta": p_dl,
            "pnl_gamma": p_gm,
            "pnl_vega": p_vg,
            "pnl_theta": p_th,
            "pnl_vanna": p_va,
            "pnl_volga": p_vo,
            "pnl_hedge_carry": p_hc,
            "pnl_tc": p_tc,
            "pnl_residual": p_rs,
            "residual_ratio": resid_ratio_bar,
            "net_delta": exp_net_dl,
            "option_delta": exp_opt_dl,
            "net_vega": exp_net_vg,
            "iv_atm": iv_atm_arr,
            "hv21": hv21_arr,
            "signal_val": sig_arr,
            "regime": regimes_arr,
            "is_oos_flag": is_oos_arr,
            "active_event": active_events,
            "active_cohorts": active_cnt,
        },
        index=pd.DatetimeIndex(surf.dates, name=None),
    )
    trades_df = pd.DataFrame(closed_trades, columns=_TRADE_COLS) if closed_trades else pd.DataFrame(columns=_TRADE_COLS)

    # Strict causal IS/OOS slicing: IS trades strictly exit <= split_ts
    d_is = daily_df.iloc[: split_idx + 1]
    d_oos = daily_df.iloc[split_idx + 1 :]
    t_is = trades_df[trades_df["exit_date"] <= split_ts] if not trades_df.empty else trades_df
    t_oos = trades_df[trades_df["exit_date"] > split_ts] if not trades_df.empty else trades_df

    m_full = _compute_slice_metrics(
        daily_df["daily_ret"], daily_df["pnl_usd"], trades_df,
        float((-daily_df["pnl_tc"]).sum()), float(np.abs(p_rs).sum()), float(np.abs(p_dv).sum()),
        notional, n_trials=n_trials,
    )
    m_is = _compute_slice_metrics(
        d_is["daily_ret"], d_is["pnl_usd"], t_is,
        float((-d_is["pnl_tc"]).sum()),
        float(np.abs(d_is["pnl_residual"]).sum()), float(np.abs(d_is["opt_mtm_change_usd"]).sum()),
        notional, n_trials=n_trials,
    )
    m_oos = _compute_slice_metrics(
        d_oos["daily_ret"], d_oos["pnl_usd"], t_oos,
        float((-d_oos["pnl_tc"]).sum()),
        float(np.abs(d_oos["pnl_residual"]).sum()), float(np.abs(d_oos["opt_mtm_change_usd"]).sum()),
        notional, n_trials=n_trials,
    )
    decay = (m_oos["sharpe"] / m_is["sharpe"]) if abs(m_is["sharpe"]) > 1e-6 else None
    m_full["oos_is_sharpe_decay"] = decay
    m_oos["oos_is_sharpe_decay"] = decay

    warmup_bars = max(
        int(config.hv_window),
        60 if str(config.signal_gate).lower() in {"iv_zscore", "rr25_zscore", "bf25_zscore", "hmm_regime"} else int(config.hv_window),
    )
    wf_df = _build_walk_forward_folds(daily_df, trades_df, config, split_idx, warmup_bars) if run_wf else pd.DataFrame(columns=_WF_COLS)
    ev_df = _build_event_breakdown(daily_df, trades_df) if run_wf else pd.DataFrame(columns=_EVENT_COLS)
    rg_df = _build_regime_breakdown(daily_df, trades_df) if run_wf else pd.DataFrame(columns=_REGIME_COLS)

    total_evals = total_ohlc_evals + total_bridge_evals
    if total_evals > 0:
        ohlc_bars_pct = round(100.0 * total_ohlc_evals / total_evals, 2)
        bridge_bars_pct = round(100.0 * total_bridge_evals / total_evals, 2)
    else:
        ohlc_bars_pct = round(float(np.mean(surf.has_ohlc_bar) * 100.0), 2)
        bridge_bars_pct = round(100.0 - ohlc_bars_pct, 2)

    avg_surv = float(trades_df["survival_weight"].mean()) if not trades_df.empty else 1.0
    m_full["ohlc_bars_pct"] = ohlc_bars_pct
    m_full["bridge_bars_pct"] = bridge_bars_pct
    m_full["avg_survival_weight"] = avg_surv

    provenance = {
        "pair": surf.pair,
        "start_date": str(surf.dates[0].date()),
        "end_date": str(surf.dates[-1].date()),
        "split_date": str(split_ts.date()),
        "freshness_date": surf.freshness_date,
        "coverage_pct": round(surf.coverage_pct, 2),
        "ohlc_bars_pct": ohlc_bars_pct,
        "bridge_bars_pct": bridge_bars_pct,
        "pillars": list(surf.pillar_names),
        "use_asia_bfix": bool(config.use_asia_bfix),
        "bfix_cut": config.bfix_cut,
        "val_cut": getattr(config, "val_cut", "BGN"),
        "sizing_mode": getattr(config, "sizing_mode", "fixed_notional"),
        "pricing_mode": getattr(config, "pricing_mode", "vanna_volga"),
        "smile_dynamics": getattr(config, "smile_dynamics", "sticky_delta"),
        "warmup_bars": warmup_bars,
        "quote_to_usd_mode": "quote_is_usd" if surf.quote_ccy == "USD" else (
            "divide_by_spot" if surf.base_ccy == "USD" else "cross_base_proxy"
        ),
        "bundle_provenance": surf.bundle_provenance,
    }
    b_prov = surf.bundle_provenance if isinstance(surf.bundle_provenance, dict) else {}
    manifest = build_run_manifest(
        engine_tier="tier2_fx_vol",
        config=config,
        snapshot_ids=b_prov.get("data_snapshot_ids", ()),
        knowledge_cutoff=b_prov.get("knowledge_cutoff") or config.end_date,
        pit_warnings=list(b_prov.get("pit_warnings", ())) + [w for w in warnings if "PIT" in str(w).upper()],
        data_grading=int(b_prov.get("data_grading", 1) or 1),
        data_status=status,
        metadata={"pair": surf.pair, "structure": config.structure, "tenor": config.tenor},
    )
    return FXVolBacktestResult(
        daily_df=daily_df,
        trades_df=trades_df,
        metrics_full=m_full,
        metrics_is=m_is,
        metrics_oos=m_oos,
        wf_folds_df=wf_df,
        event_breakdown_df=ev_df,
        regime_breakdown_df=rg_df,
        data_status=status,
        warnings=warnings,
        provenance=provenance,
        trade_paths=trade_paths,
        manifest=manifest,
    )


def run_fx_vol_backtest(
    config: FXVolBacktestConfig,
    bundle: Any | None = None,
    *,
    bfix_tn_series: pd.Series | None = None,
) -> FXVolBacktestResult:
    """Execute an FX options & volatility backtest. Fails closed on missing surface data."""
    if not math.isfinite(float(config.notional_usd)) or float(config.notional_usd) <= 0.0:
        return _empty_result(
            DataStatus.UNAVAILABLE.value,
            [f"Invalid notional_usd={config.notional_usd!r}; notional_usd must be finite and > 0."],
            {"pair": normalize_fx_pair(config.pair)},
        )
    if bundle is None:
        try:
            from src.data.fx_vol_surface_loader import load_fx_vol_surface_history

            bundle = load_fx_vol_surface_history(
                pair=config.pair,
                start_date=config.start_date,
                end_date=config.end_date,
                use_asia_bfix=config.use_asia_bfix,
                bfix_cut=config.bfix_cut,
                val_cut=getattr(config, "val_cut", "BGN"),
                strict_cut=bool(getattr(config, "strict_cut", False)),
            )
        except Exception as exc:
            return _empty_result(
                DataStatus.UNAVAILABLE.value,
                [f"Unable to load FX vol surface history for {config.pair}: {exc}"],
                {"pair": normalize_fx_pair(config.pair)},
            )

    surf = _extract_surface_arrays(config, bundle)
    if surf is None:
        warns = list(getattr(bundle, "warnings", []) or [])
        warns.append(f"FX vol surface unavailable or all-NaN for {normalize_fx_pair(config.pair)}.")
        return _empty_result(
            DataStatus.UNAVAILABLE.value,
            warns,
            {"pair": normalize_fx_pair(config.pair)},
        )

    return _run_backtest_with_surface(
        config, surf, getattr(bundle, "ohlc", None),
        run_wf=True, n_trials=1, bfix_tn_series=bfix_tn_series,
    )


def _parse_tenor_spec(tenor: str | int) -> tuple[str, int, str]:
    """Parse an FX option tenor (e.g. ``1``, ``'1M'``, ``'2W'``, ``'1Y'``) to ``(label, count, unit)``."""
    if isinstance(tenor, (int, float)) and not isinstance(tenor, bool):
        n = max(1, int(round(float(tenor))))
        return f"{n}M", n, "M"
    raw = str(tenor or "1M").strip().upper()
    if raw == "ON":
        return "ON", 1, "D"
    if raw.isdigit():
        n = max(1, int(raw))
        return f"{n}M", n, "M"
    import re
    m = re.match(r"^(\d+)\s*(D|DAY|DAYS|W|WK|WKS|M|MO|MTH|MTHS|Y|YR|YRS)$", raw)
    if m:
        n = max(1, int(m.group(1)))
        u = m.group(2)[0]
        return f"{n}{u}", n, u
    return "1M", 1, "M"


def resolve_fx_option_expiry(
    pair: str,
    entry_date: dt.date | dt.datetime | pd.Timestamp,
    tenor: str | int = "1M",
) -> pd.Timestamp:
    """Compute the exact FX option expiry date using QuantLib pair JointCalendar (Modified Following).

    Reuses ``src.pricing.variance_calendar.get_pair_calendar`` so weekend rolls and
    base/quote bank holidays match the institutional backtest calendar rather than a
    fixed 21-row lag approximation.
    """
    ts = pd.Timestamp(entry_date).normalize()
    d = ts.date()
    _, count, unit = _parse_tenor_spec(tenor)
    clean_pair = normalize_fx_pair(pair)
    try:
        import QuantLib as ql
        from src.pricing.variance_calendar import get_pair_calendar

        cal = get_pair_calendar(clean_pair)
        ql_entry = ql.Date(d.day, d.month, d.year)
        unit_map = {"D": ql.Days, "W": ql.Weeks, "M": ql.Months, "Y": ql.Years}
        ql_exp = cal.advance(ql_entry, ql.Period(count, unit_map[unit]), ql.ModifiedFollowing)
        return pd.Timestamp(ql_exp.year(), ql_exp.month(), ql_exp.dayOfMonth())
    except Exception:
        if unit == "D":
            target = ts + pd.Timedelta(days=count)
        elif unit == "W":
            target = ts + pd.Timedelta(days=7 * count)
        elif unit == "Y":
            target = ts + pd.DateOffset(years=count)
        else:
            target = ts + pd.DateOffset(months=count)
        # Modified Following weekday roll fallback
        if target.weekday() >= 5:
            next_mon = target + pd.Timedelta(days=(7 - target.weekday()))
            if next_mon.month != target.month:
                target = target - pd.Timedelta(days=(target.weekday() - 4))
            else:
                target = next_mon
        return pd.Timestamp(target).normalize()


def compute_exact_option_realization(
    pair: str,
    spot: pd.Series,
    iv_pct: pd.Series,
    tenor: str | int = "1M",
    *,
    annualization: float = 252.0,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Compare each historical trade date's exact option IV against realized vol over its exact life ``[t, T(t)]``.

    Reuses the backtesting framework's exact FX expiry calendar (``resolve_fx_option_expiry`` /
    QuantLib ``JointCalendar`` Modified Following), day-count convention (``DAYS_PER_YEAR = 365``),
    and ATM straddle breakeven math (``IV * sqrt(2/pi * tau)``).

    For each trade date ``t`` with a valid ATM implied vol quote ``IV(t)`` (in vol % points):
    - Computes exact Modified Following expiry date ``T_target = resolve_fx_option_expiry(pair, t, tenor)``.
    - If ``T_target <= last_spot_date`` (settled / expired option):
      - Settles on the first spot bar ``T_actual >= T_target`` (matching ``_step_cohort``).
      - Computes exact daily delta-hedged zero-mean RMS realized volatility over ``(t, T_actual]``:
        ``RV_[t, T] = sqrt((252 / N) * sum(log(S_k / S_{k-1})^2)) * 100``.
      - Computes ``realized_minus_implied = RV_[t, T] - IV(t)`` (positive = long vol won),
        ``vrp_pct = IV(t) - RV_[t, T]``, terminal spot move ``|S_T / S_t - 1|``, and ATM
        straddle breakeven ``IV(t) * sqrt(2/pi * tau)``.
    - If ``T_target > last_spot_date`` (unexpired option):
      - Leaves ``realized_vol_pct`` and spreads strictly ``NaN`` (Zero-Mock / no look-ahead),
        and computes ``accrued_rv_pct`` over ``(t, last_spot_date]`` when at least 3 return bars exist.
    """
    tenor_label, _, _ = _parse_tenor_spec(tenor)
    clean_pair = normalize_fx_pair(pair)
    cols = [
        "entry_date", "expiry_target", "expiry_date", "is_expired",
        "trading_days", "cal_days", "entry_spot", "exit_spot",
        "entry_iv_pct", "realized_vol_pct", "rv_sample_pct", "accrued_rv_pct",
        "realized_minus_implied", "vrp_pct", "rv_iv_ratio",
        "gamma_weighted_rv_pct", "accrued_gamma_rv_pct",
        "gamma_rv_minus_implied", "gamma_vrp_pct", "gamma_hedged_pnl_pct", "beat_gamma_iv",
        "be_move_pct", "spot_move_pct", "accrued_spot_move_pct", "unhedged_pnl_pct",
        "beat_iv", "beat_be",
    ]
    empty_summary: dict[str, Any] = {
        "pair": clean_pair,
        "tenor_label": tenor_label,
        "n_total": 0,
        "n_expired": 0,
        "n_unexpired": 0,
        "long_vol_win_rate_pct": float("nan"),
        "avg_vrp_pct": float("nan"),
        "avg_realized_minus_implied_pct": float("nan"),
        "avg_rv_iv_ratio": float("nan"),
        "gamma_win_rate_pct": float("nan"),
        "avg_gamma_vrp_pct": float("nan"),
        "avg_gamma_rv_iv_ratio": float("nan"),
        "avg_gamma_hedged_pnl_pct": float("nan"),
        "straddle_beat_be_rate_pct": float("nan"),
        "avg_unhedged_pnl_pct": float("nan"),
        "median_trading_days": 0,
        "median_cal_days": 0,
    }
    if spot is None or iv_pct is None or len(spot) < 3 or len(iv_pct) == 0:
        return pd.DataFrame(columns=cols), empty_summary

    s_clean = pd.to_numeric(spot, errors="coerce").dropna()
    s_clean = s_clean[s_clean > 0.0]
    if len(s_clean) < 3:
        return pd.DataFrame(columns=cols), empty_summary
    s_clean.index = pd.to_datetime(s_clean.index).tz_localize(None).normalize()
    s_clean = s_clean[~s_clean.index.duplicated(keep="last")].sort_index()

    iv_clean = pd.to_numeric(iv_pct, errors="coerce").dropna()
    iv_clean = iv_clean[iv_clean > 0.0]
    if iv_clean.empty:
        return pd.DataFrame(columns=cols), empty_summary
    iv_clean.index = pd.to_datetime(iv_clean.index).tz_localize(None).normalize()
    iv_clean = iv_clean[~iv_clean.index.duplicated(keep="last")].sort_index()

    spot_dates = s_clean.index
    spot_vals = s_clean.to_numpy(dtype=float)
    spot_ns = spot_dates.asi8
    spot_ords = np.array([d.toordinal() for d in spot_dates], dtype=float)
    last_spot_ts = spot_dates[-1]
    n_spot = len(spot_vals)

    log_ret = np.zeros(n_spot, dtype=float)
    log_ret[1:] = np.log(spot_vals[1:] / spot_vals[:-1])
    cs_r = np.cumsum(log_ret)
    cs_r2 = np.cumsum(log_ret * log_ret)
    ann = float(annualization)

    def _compute_gamma_weighted_rv(
        idx_start: int,
        idx_end: int,
        expiry_ord: float,
        strike: float,
        iv_dec: float,
    ) -> tuple[float, float]:
        """Exact Garman-Kohlhagen dollar-gamma weighted realized vol (%) & hedged gamma-theta PnL (%)."""
        s_prev = spot_vals[idx_start:idx_end]
        r_slice = log_ret[idx_start + 1 : idx_end + 1]
        tau_prev = np.maximum((expiry_ord - spot_ords[idx_start:idx_end]) / DAYS_PER_YEAR, 1.0 / DAYS_PER_YEAR)
        gk = gk_price_and_greeks(s_prev, strike, tau_prev, 0.0, 0.0, iv_dec, True)
        gamma_arr = np.asarray(gk["gamma"], dtype=float)
        w = np.where(np.isfinite(gamma_arr) & (gamma_arr > 0.0), gamma_arr * np.square(s_prev), 0.0)
        w_sum = float(np.sum(w))
        if not math.isfinite(w_sum) or w_sum <= 1e-18:
            return float("nan"), float("nan")
        r2 = np.square(r_slice)
        gw_rv = math.sqrt(max(0.0, ann * float(np.sum(w * r2)) / w_sum)) * 100.0
        # Daily delta-hedged ATM straddle gamma-theta PnL (% of entry spot):
        # Straddle gamma = 2 * call_gamma -> 0.5 * (2 * gamma) * S^2 * (r^2 - sigma^2 / ann)
        hedged_pnl_pct = (100.0 / max(strike, 1e-8)) * float(np.sum(w * (r2 - (iv_dec * iv_dec) / ann)))
        return gw_rv, hedged_pnl_pct

    records: list[dict[str, Any]] = []
    for entry_ts, iv_val in iv_clean.items():
        iv_f = float(iv_val)
        if not math.isfinite(iv_f) or iv_f <= 0.0:
            continue
        iv_dec = iv_f / 100.0
        # Match entry spot bar on or immediately preceding trade date (max 5 cal days staleness)
        pos_right = int(np.searchsorted(spot_ns, entry_ts.value, side="right")) - 1
        if pos_right < 0:
            continue
        if (entry_ts - spot_dates[pos_right]).days > 5:
            continue
        i = pos_right
        s_entry = float(spot_vals[i])
        entry_actual = spot_dates[i]

        expiry_target = resolve_fx_option_expiry(clean_pair, entry_ts, tenor)
        if expiry_target <= last_spot_ts:
            j = int(np.searchsorted(spot_ns, expiry_target.value, side="left"))
            if j >= n_spot:
                j = n_spot - 1
            n_bars = j - i
            if n_bars < 2:
                continue
            expiry_actual = spot_dates[j]
            s_exit = float(spot_vals[j])
            sum_r2 = max(0.0, float(cs_r2[j] - cs_r2[i]))
            sum_r = float(cs_r[j] - cs_r[i])
            rv_rms = math.sqrt((ann / float(n_bars)) * sum_r2) * 100.0
            mean_r = sum_r / float(n_bars)
            var_sample = max(0.0, (sum_r2 - float(n_bars) * mean_r * mean_r) / float(n_bars - 1))
            rv_sample = math.sqrt(ann * var_sample) * 100.0

            cal_days = max(1, int((expiry_actual - entry_actual).days))
            tau = float(cal_days) / DAYS_PER_YEAR
            c0 = float(gk_price_and_greeks(s_entry, s_entry, tau, 0.0, 0.0, iv_dec, True)["price"])
            p0 = float(gk_price_and_greeks(s_entry, s_entry, tau, 0.0, 0.0, iv_dec, False)["price"])
            be_move = ((c0 + p0) / max(s_entry, 1e-8)) * 100.0
            if not math.isfinite(be_move) or be_move <= 0.0:
                be_move = iv_dec * math.sqrt(tau) * _SQRT_2_OVER_PI * 100.0
            spot_move = abs(s_exit / s_entry - 1.0) * 100.0
            unhedged_pnl = spot_move - be_move
            diff_rv_iv = rv_rms - iv_f

            gw_rv, gw_pnl = _compute_gamma_weighted_rv(i, j, float(spot_ords[j]), s_entry, iv_dec)
            gw_diff = (gw_rv - iv_f) if math.isfinite(gw_rv) else float("nan")
            records.append({
                "entry_date": entry_ts,
                "expiry_target": expiry_target,
                "expiry_date": expiry_actual,
                "is_expired": True,
                "trading_days": int(n_bars),
                "cal_days": cal_days,
                "entry_spot": s_entry,
                "exit_spot": s_exit,
                "entry_iv_pct": round(iv_f, 4),
                "realized_vol_pct": round(rv_rms, 4),
                "rv_sample_pct": round(rv_sample, 4),
                "accrued_rv_pct": float("nan"),
                "realized_minus_implied": round(diff_rv_iv, 4),
                "vrp_pct": round(-diff_rv_iv, 4),
                "rv_iv_ratio": round(rv_rms / iv_f, 4),
                "gamma_weighted_rv_pct": round(gw_rv, 4) if math.isfinite(gw_rv) else float("nan"),
                "accrued_gamma_rv_pct": float("nan"),
                "gamma_rv_minus_implied": round(gw_diff, 4) if math.isfinite(gw_diff) else float("nan"),
                "gamma_vrp_pct": round(-gw_diff, 4) if math.isfinite(gw_diff) else float("nan"),
                "gamma_hedged_pnl_pct": round(gw_pnl, 4) if math.isfinite(gw_pnl) else float("nan"),
                "beat_gamma_iv": bool(math.isfinite(gw_rv) and gw_rv > iv_f),
                "be_move_pct": round(be_move, 4),
                "spot_move_pct": round(spot_move, 4),
                "accrued_spot_move_pct": float("nan"),
                "unhedged_pnl_pct": round(unhedged_pnl, 4),
                "beat_iv": bool(rv_rms > iv_f),
                "beat_be": bool(spot_move > be_move),
            })
        else:
            # Open / unexpired option: leave settled RV strictly NaN; compute accrued metrics if >= 3 returns
            n_acc = (n_spot - 1) - i
            accrued_rv = float("nan")
            accrued_gw_rv = float("nan")
            accrued_move = float("nan")
            if n_acc >= 3:
                sum_r2_acc = max(0.0, float(cs_r2[n_spot - 1] - cs_r2[i]))
                accrued_rv = round(math.sqrt((ann / float(n_acc)) * sum_r2_acc) * 100.0, 4)
                gw_acc, _ = _compute_gamma_weighted_rv(i, n_spot - 1, float(expiry_target.toordinal()), s_entry, iv_dec)
                if math.isfinite(gw_acc):
                    accrued_gw_rv = round(gw_acc, 4)
            if n_acc >= 1:
                accrued_move = round(abs(float(spot_vals[n_spot - 1]) / s_entry - 1.0) * 100.0, 4)
            cal_days_target = max(1, int((expiry_target - entry_ts).days))
            tau_target = float(cal_days_target) / DAYS_PER_YEAR
            c0_t = float(gk_price_and_greeks(s_entry, s_entry, tau_target, 0.0, 0.0, iv_dec, True)["price"])
            p0_t = float(gk_price_and_greeks(s_entry, s_entry, tau_target, 0.0, 0.0, iv_dec, False)["price"])
            be_move_target = ((c0_t + p0_t) / max(s_entry, 1e-8)) * 100.0
            if not math.isfinite(be_move_target) or be_move_target <= 0.0:
                be_move_target = iv_dec * math.sqrt(tau_target) * _SQRT_2_OVER_PI * 100.0
            records.append({
                "entry_date": entry_ts,
                "expiry_target": expiry_target,
                "expiry_date": pd.NaT,
                "is_expired": False,
                "trading_days": int(max(0, n_acc)),
                "cal_days": cal_days_target,
                "entry_spot": s_entry,
                "exit_spot": float("nan"),
                "entry_iv_pct": round(iv_f, 4),
                "realized_vol_pct": float("nan"),
                "rv_sample_pct": float("nan"),
                "accrued_rv_pct": accrued_rv,
                "realized_minus_implied": float("nan"),
                "vrp_pct": float("nan"),
                "rv_iv_ratio": float("nan"),
                "gamma_weighted_rv_pct": float("nan"),
                "accrued_gamma_rv_pct": accrued_gw_rv,
                "gamma_rv_minus_implied": float("nan"),
                "gamma_vrp_pct": float("nan"),
                "gamma_hedged_pnl_pct": float("nan"),
                "beat_gamma_iv": None,
                "be_move_pct": round(be_move_target, 4),
                "spot_move_pct": float("nan"),
                "accrued_spot_move_pct": accrued_move,
                "unhedged_pnl_pct": float("nan"),
                "beat_iv": None,
                "beat_be": None,
            })

    if not records:
        return pd.DataFrame(columns=cols), empty_summary

    df = pd.DataFrame(records, columns=cols)
    expired = df[df["is_expired"]].copy()
    n_exp = int(len(expired))
    n_unexp = int(len(df) - n_exp)
    if n_exp > 0:
        gw_valid = expired.dropna(subset=["gamma_weighted_rv_pct"])
        summary = {
            "pair": clean_pair,
            "tenor_label": tenor_label,
            "n_total": int(len(df)),
            "n_expired": n_exp,
            "n_unexpired": n_unexp,
            "long_vol_win_rate_pct": round(float(expired["beat_iv"].astype(bool).mean()) * 100.0, 1),
            "avg_vrp_pct": round(float(expired["vrp_pct"].mean()), 2),
            "avg_realized_minus_implied_pct": round(float(expired["realized_minus_implied"].mean()), 2),
            "avg_rv_iv_ratio": round(float(expired["rv_iv_ratio"].mean()), 2),
            "gamma_win_rate_pct": round(float(gw_valid["beat_gamma_iv"].astype(bool).mean()) * 100.0, 1) if not gw_valid.empty else float("nan"),
            "avg_gamma_vrp_pct": round(float(gw_valid["gamma_vrp_pct"].mean()), 2) if not gw_valid.empty else float("nan"),
            "avg_gamma_rv_iv_ratio": round(float((gw_valid["gamma_weighted_rv_pct"] / gw_valid["entry_iv_pct"]).mean()), 2) if not gw_valid.empty else float("nan"),
            "avg_gamma_hedged_pnl_pct": round(float(gw_valid["gamma_hedged_pnl_pct"].mean()), 3) if not gw_valid.empty else float("nan"),
            "straddle_beat_be_rate_pct": round(float(expired["beat_be"].astype(bool).mean()) * 100.0, 1),
            "avg_unhedged_pnl_pct": round(float(expired["unhedged_pnl_pct"].mean()), 3),
            "median_trading_days": int(round(float(expired["trading_days"].median()))),
            "median_cal_days": int(round(float(expired["cal_days"].median()))),
        }
    else:
        summary = dict(empty_summary)
        summary["n_total"] = int(len(df))
        summary["n_unexpired"] = n_unexp
    return df, summary


__all__ = [
    "ALL_STRUCTURES",
    "CALENDAR_FAR_TENOR",
    "FXVolBacktestConfig",
    "FXVolBacktestResult",
    "REGIME_TIER_MAP",
    "STRUCTURE_TEMPLATES",
    "SUPPORTED_STRUCTURES",
    "TENOR_CAL_DAYS",
    "TENOR_TO_YEARS",
    "TENOR_TRADING_BARS",
    "compute_dynamic_vega_spread_mult",
    "compute_exact_option_realization",
    "compute_whalley_wilmott_band",
    "load_bfix_tn_series",
    "resolve_fx_option_expiry",
    "run_fx_vol_backtest",
]
