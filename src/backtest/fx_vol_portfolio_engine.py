"""Unified Multi-Pair FX Options & Volatility Portfolio Backtesting Engine.

Provides institutional multi-pair book simulation across 5 portfolio modes:
- ``single_pair``: Single-pair strategy wrapped identically in the unified portfolio runner.
- ``pair_rv``: Relative-Value long/short FX vol pair (default ``constant_vega`` sizing).
- ``vrp_basket``: Causal VRP cross-sectional long-cheap / short-rich FX vol basket.
- ``triangle_dispersion``: FX correlation dispersion (``Cross`` vs ``Leg1 + Leg2``).
- ``custom_book``: Arbitrary multi-pair, multi-structure portfolio book.

Key Quantitative Features:
- **Portfolio-Net Currency Delta Hedging**: Decomposes every pair's option delta into
  USD-equivalent currency exposures (e.g. ``EUR``, ``USD``, ``JPY``, ``GBP``, ``CNH``)
  across all active legs before applying hedge rebalancing (``daily`` / ``band`` /
  ``whalley_wilmott``), reporting exact ``standalone_spot_tc_usd``, ``netted_spot_tc_usd``,
  and ``netting_tc_saved_usd >= 0``.
- **Realized BFIX T/N Roll Funding**: When ``use_bfix_tn_funding=True``, finances open
  delta hedges using realized morning Bloomberg BFIX T/N swap points from
  ``src.data.fx_bfix_windows``, falling back gracefully to ``(r_d - r_f)`` carry with an
  explicit warning when unpublished.
- **Portfolio Risk Overlays**: ``max_net_vega_usd`` entry throttling, causal
  ``target_ann_vol_pct`` trailing vol scaling, and ``max_drawdown_stop_pct`` halt + cooldown.
- **True Nested IS-Reoptimized Walk-Forward**: Strict causal truncation per fold
  (``date <= is_end``) ensuring OOS perturbations never affect IS-selected parameters.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field, replace
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from src.backtest.fx_vol_backtest_engine import (
    DAYS_PER_YEAR,
    TENOR_CAL_DAYS,
    TENOR_TO_YEARS,
    TENOR_TRADING_BARS,
    FXVolBacktestConfig,
    _OpenCohort,
    _SurfaceArrays,
    _build_event_maps,
    _compute_causal_rv,
    _compute_signal_series,
    _compute_slice_metrics,
    _evaluate_entry_direction,
    _extract_surface_arrays,
    _get_structure_specs,
    _interp_linear_pillar,
    _leg_vol_tc_q,
    _open_cohort,
    _quote_to_usd_factor,
    _resolve_split_index,
    _step_cohort,
    compute_whalley_wilmott_band,
    load_bfix_tn_series,
    resolve_fx_option_expiry,
)
from src.backtest.manifest import BacktestRunManifest, build_run_manifest
from src.backtest.matrix.gk_pricer import interpolate_total_variance_vol
from src.backtest.matrix.signal_regime import compute_causal_hmm_regimes
from src.backtest.matrix.types import normalize_fx_pair
from src.data.access.types import DataStatus

PORTFOLIO_MODES: tuple[str, ...] = (
    "single_pair",
    "pair_rv",
    "vrp_basket",
    "triangle_dispersion",
    "custom_book",
)

DEFAULT_PORTFOLIO_DAILY_COLS: tuple[str, ...] = (
    "date",
    "equity_usd",
    "equity_pct",
    "drawdown_pct",
    "pnl_usd",
    "pnl_pct",
    "daily_ret",
    "opt_mtm_change_usd",
    "pnl_delta",
    "pnl_gamma",
    "pnl_vega",
    "pnl_theta",
    "pnl_vanna",
    "pnl_volga",
    "pnl_hedge_carry",
    "pnl_tc",
    "pnl_residual",
    "net_vega_usd",
    "gross_vega_usd",
    "standalone_spot_tc_usd",
    "netted_spot_tc_usd",
    "netting_tc_saved_usd",
    "vol_target_scale",
    "dd_halted",
    "active_cohorts",
    "is_oos_flag",
)

_SQRT_252: float = math.sqrt(252.0)


@dataclass
class FXVolPortfolioLeg:
    """Single leg/strategy sleeve within a multi-pair FX volatility portfolio."""

    pair: str = "USDJPY"
    structure: str = "ATM Straddle"
    direction: str = "long"
    tenor: str = "1M"
    weight: float = 1.0
    sizing_mode: str | None = None
    target_vega_usd: float | None = None
    target_gamma_theta_usd: float | None = None
    premium_budget_usd: float | None = None
    notional_usd: float | None = None
    custom_legs: list[dict[str, Any]] | None = None
    dnt_corridor_pct: float = 0.02
    ko_barrier_pct: float = 0.03
    pricing_mode: str | None = None
    vv_attenuation: str | float | None = None
    smile_dynamics: str | None = None
    signal_gate: str | None = None
    signal_threshold: float | None = None
    hold_mode: str | None = None
    hold_days: int | None = None
    leg_id: str | None = None


@dataclass
class FXVolPortfolioConfig:
    """Configuration for the unified multi-pair FX options & volatility portfolio engine."""

    legs: list[FXVolPortfolioLeg] = field(default_factory=list)
    mode: str = "custom_book"
    notional_usd: float = 10_000_000.0
    sizing_mode: str | None = None  # None -> "constant_vega" for RV/basket/triangle, else "fixed_notional"
    target_vega_usd: float = 25_000.0
    target_gamma_theta_usd: float = 10_000.0
    premium_budget_usd: float = 50_000.0
    hold_mode: str = "expiry"
    hold_days: int = 21
    delta_hedge: str = "daily"
    hedge_band: float = 0.05
    ww_risk_aversion: float = 1.0
    vol_tc_pts: float = 0.15
    spot_tc_bps: float = 1.0
    val_cut: str = "BGN"
    strict_cut: bool = False
    use_asia_bfix: bool = False
    bfix_cut: str | None = None
    use_bfix_tn_funding: bool = False
    dynamic_tc_regime: bool = False
    use_variance_calendar: bool = False
    weekend_weight: float = 0.25
    pricing_mode: str = "vanna_volga"
    vv_attenuation: str | float = "analytical"
    smile_dynamics: str = "sticky_delta"
    hv_window: int = 21
    hv_estimator: str = "close_to_close"
    signal_gate: str = "none"
    signal_threshold: float = 0.0
    max_net_vega_usd: float | None = None
    target_ann_vol_pct: float | None = None
    max_drawdown_stop_pct: float | None = None
    dd_cooldown_bars: int = 5
    use_portfolio_net_hedging: bool = True
    start_date: dt.date | str | None = None
    end_date: dt.date | str | None = None
    is_ratio: float = 0.70
    split_date: dt.date | str | None = None
    wf_folds: int = 4
    wf_mode: str = "expanding"
    premium_adjusted: bool = False
    forward_delta: bool = False


@dataclass
class FXVolPortfolioResult:
    """Complete output of a multi-pair FX volatility portfolio backtest."""

    daily_df: pd.DataFrame
    trades_df: pd.DataFrame
    ccy_exposures_df: pd.DataFrame
    leg_attribution_df: pd.DataFrame
    metrics_full: dict[str, Any]
    metrics_is: dict[str, Any]
    metrics_oos: dict[str, Any]
    data_status: str
    warnings: list[str] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)
    trade_paths: dict[int, pd.DataFrame] = field(default_factory=dict)
    manifest: BacktestRunManifest | None = None


def _resolve_default_sizing_mode(config: FXVolPortfolioConfig) -> str:
    if config.sizing_mode is not None:
        return str(config.sizing_mode).strip().lower()
    mode = str(config.mode or "custom_book").strip().lower()
    if mode in {"pair_rv", "vrp_basket", "triangle_dispersion"}:
        return "constant_vega"
    return "fixed_notional"


def decompose_pair_delta_by_currency(
    pair: str,
    usd_delta: float,
) -> dict[str, float]:
    """Decompose a signed USD-equivalent spot/option delta on ``BASE/QUOTE`` into currency exposures.

    A positive USD delta of ``+D`` on pair ``BASE/QUOTE`` equals long ``+D`` USD value in ``BASE``
    and short ``-D`` USD value in ``QUOTE``.
    """
    clean = normalize_fx_pair(pair)
    if len(clean) < 6 or not math.isfinite(usd_delta) or abs(usd_delta) == 0.0:
        return {}
    base, quote = clean[:3], clean[3:6]
    if base == quote:
        return {}
    return {base: float(usd_delta), quote: float(-usd_delta)}


# ---------------------------------------------------------------------------
# Preset Strategy Builders
# ---------------------------------------------------------------------------


def build_pair_rv_config(
    long_pair: str,
    short_pair: str,
    *,
    structure: str = "ATM Straddle",
    tenor: str = "1M",
    sizing_mode: str = "constant_vega",
    target_vega_usd: float = 25_000.0,
    delta_hedge: str = "daily",
    val_cut: str = "BGN",
    **kwargs: Any,
) -> FXVolPortfolioConfig:
    """Build a Relative-Value FX vol pair config (Long Cheap vs Short Rich, Vega-neutral)."""
    lp = normalize_fx_pair(long_pair)
    sp = normalize_fx_pair(short_pair)
    legs = [
        FXVolPortfolioLeg(pair=lp, structure=structure, direction="long", tenor=tenor, weight=1.0, leg_id=f"LONG_{lp}"),
        FXVolPortfolioLeg(pair=sp, structure=structure, direction="short", tenor=tenor, weight=1.0, leg_id=f"SHORT_{sp}"),
    ]
    return FXVolPortfolioConfig(
        legs=legs,
        mode="pair_rv",
        sizing_mode=sizing_mode,
        target_vega_usd=target_vega_usd,
        delta_hedge=delta_hedge,
        val_cut=val_cut,
        **kwargs,
    )


def select_rolling_vrp_pairs(
    pairs: Sequence[str],
    bundles: Mapping[str, Any] | None,
    *,
    as_of_date: dt.date | pd.Timestamp | None = None,
    top_k: int = 3,
    bottom_k: int = 3,
    tenor: str = "1M",
    hv_window: int = 21,
    lookback_idx: int | None = None,
) -> tuple[list[str], list[str], list[tuple[float, str]]]:
    """Select long-cheap / short-rich VRP pairs strictly causally up to ``as_of_date``."""
    clean_pairs = [normalize_fx_pair(p) for p in pairs if p]
    vrp_scores: list[tuple[float, str]] = []
    tau_t = TENOR_TO_YEARS.get(str(tenor).strip().upper(), 30.0 / 365.0)
    as_of_ts = pd.Timestamp(as_of_date) if as_of_date is not None else None
    if bundles:
        for p in clean_pairs:
            b = bundles.get(p)
            if b is None or getattr(b, "spot", None) is None or getattr(b, "atm", None) is None:
                continue
            spot = pd.to_numeric(b.spot, errors="coerce").dropna().sort_index()
            if as_of_ts is not None:
                spot_sub = spot.loc[spot.index <= as_of_ts]
            else:
                if len(spot) < max(5, hv_window + 1):
                    continue
                cut_pos = lookback_idx if lookback_idx is not None else max(hv_window + 2, len(spot) // 3)
                spot_sub = spot.iloc[: min(len(spot), max(hv_window + 1, cut_pos))]
            if len(spot_sub) < max(5, hv_window + 1):
                continue
            rv_ser = np.log(spot_sub / spot_sub.shift(1)).rolling(hv_window).std(ddof=1) * _SQRT_252
            rv_val = float(rv_ser.dropna().iloc[-1]) if not rv_ser.dropna().empty else float("nan")
            atm_df = b.atm.loc[b.atm.index <= spot_sub.index[-1]]
            if atm_df.empty:
                continue
            row = atm_df.iloc[-1]
            p_taus = np.array([TENOR_TO_YEARS[c.upper()] for c in atm_df.columns if c.upper() in TENOR_TO_YEARS], dtype=float)
            p_vols = np.array([float(row[c]) for c in atm_df.columns if c.upper() in TENOR_TO_YEARS], dtype=float)
            iv_val = float(interpolate_total_variance_vol(tau_t, p_taus, p_vols))
            if math.isfinite(iv_val) and math.isfinite(rv_val):
                vrp_scores.append((iv_val - rv_val, p))
    if len(vrp_scores) >= 2:
        vrp_scores.sort(key=lambda x: x[0])
        n_avail = len(vrp_scores)
        k_long = min(max(1, int(bottom_k)), n_avail // 2 or 1)
        k_short = min(max(1, int(top_k)), max(1, n_avail - k_long))
        long_picks = [p for _, p in vrp_scores[:k_long]]
        short_picks = [p for _, p in vrp_scores[-k_short:] if p not in long_picks]
    else:
        half = max(1, len(clean_pairs) // 2)
        long_picks = clean_pairs[: min(int(bottom_k), half)]
        short_picks = [p for p in clean_pairs[half:] if p not in long_picks][: int(top_k)]
    return long_picks, short_picks, vrp_scores


def build_vrp_basket_config(
    pairs: Sequence[str],
    *,
    bundles: Mapping[str, Any] | None = None,
    top_k: int = 3,
    bottom_k: int = 3,
    tenor: str = "1M",
    structure: str = "ATM Straddle",
    sizing_mode: str = "constant_vega",
    target_vega_usd: float = 25_000.0,
    hv_window: int = 21,
    lookback_idx: int | None = None,
    as_of_date: dt.date | pd.Timestamp | None = None,
    **kwargs: Any,
) -> FXVolPortfolioConfig:
    """Build a causal VRP cross-sectional basket (long ``bottom_k`` cheapest VRP, short ``top_k`` richest)."""
    clean_pairs = [normalize_fx_pair(p) for p in pairs if p]
    if not clean_pairs:
        raise ValueError("pairs must contain at least one FX pair")

    long_picks, short_picks, _ = select_rolling_vrp_pairs(
        clean_pairs, bundles, as_of_date=as_of_date, top_k=top_k, bottom_k=bottom_k,
        tenor=tenor, hv_window=hv_window, lookback_idx=lookback_idx,
    )

    legs: list[FXVolPortfolioLeg] = []
    w_l = 1.0 / max(1, len(long_picks))
    w_s = 1.0 / max(1, len(short_picks))
    for p in long_picks:
        legs.append(FXVolPortfolioLeg(pair=p, structure=structure, direction="long", tenor=tenor, weight=w_l, leg_id=f"VRP_L_{p}"))
    for p in short_picks:
        legs.append(FXVolPortfolioLeg(pair=p, structure=structure, direction="short", tenor=tenor, weight=w_s, leg_id=f"VRP_S_{p}"))

    return FXVolPortfolioConfig(
        legs=legs,
        mode="vrp_basket",
        sizing_mode=sizing_mode,
        target_vega_usd=target_vega_usd,
        hv_window=hv_window,
        **kwargs,
    )


def build_triangle_dispersion_config(
    cross: str = "EURJPY",
    leg1: str = "EURUSD",
    leg2: str = "USDJPY",
    *,
    corr_signal_threshold: float | None = None,
    structure: str = "ATM Straddle",
    tenor: str = "1M",
    sizing_mode: str = "constant_vega",
    target_vega_usd: float = 25_000.0,
    cross_direction: str = "long",
    leg_weight_ratio: float = 0.5,
    **kwargs: Any,
) -> FXVolPortfolioConfig:
    """Build a 3-leg FX Triangle Dispersion book (Cross vs ``Leg1 + Leg2``)."""
    c_p = normalize_fx_pair(cross)
    l1_p = normalize_fx_pair(leg1)
    l2_p = normalize_fx_pair(leg2)
    c_dir = "short" if str(cross_direction).strip().lower() == "short" else "long"
    wing_dir = "long" if c_dir == "short" else "short"

    sig_gate = kwargs.pop("signal_gate", "none")
    sig_thr = float(kwargs.pop("signal_threshold", 0.0))
    if corr_signal_threshold is not None:
        sig_gate = "iv_zscore"
        sig_thr = float(corr_signal_threshold)

    w_leg = float(leg_weight_ratio)
    legs = [
        FXVolPortfolioLeg(pair=c_p, structure=structure, direction=c_dir, tenor=tenor, weight=1.0, leg_id=f"TRI_CROSS_{c_p}"),
        FXVolPortfolioLeg(pair=l1_p, structure=structure, direction=wing_dir, tenor=tenor, weight=w_leg, leg_id=f"TRI_L1_{l1_p}"),
        FXVolPortfolioLeg(pair=l2_p, structure=structure, direction=wing_dir, tenor=tenor, weight=w_leg, leg_id=f"TRI_L2_{l2_p}"),
    ]
    return FXVolPortfolioConfig(
        legs=legs,
        mode="triangle_dispersion",
        sizing_mode=sizing_mode,
        target_vega_usd=target_vega_usd,
        signal_gate=sig_gate,
        signal_threshold=sig_thr,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# Internal Portfolio State & Execution Kernel
# ---------------------------------------------------------------------------


@dataclass
class _LegRuntime:
    leg_idx: int
    leg_id: str
    leg: FXVolPortfolioLeg
    config: FXVolBacktestConfig
    surf: _SurfaceArrays
    ohlc: pd.DataFrame | None
    specs: list[Any]
    iv_atm_arr: np.ndarray
    hv21_arr: np.ndarray
    regimes_arr: np.ndarray
    sig_arr: np.ndarray
    active_events: list[str]
    ev_entry_map: dict[int, tuple[int, str]]
    ev_idx_list: list[tuple[int, str]]
    ev_ord_set: set[int]
    bfix_tn_arr: np.ndarray | None
    hold_mode: str
    hold_bars: int
    cal_days: int
    base_cohort_scale: float
    open_cohorts: list[_OpenCohort] = field(default_factory=list)
    standalone_hedge_usd: float = 0.0
    # Per-leg attribution totals
    total_gross_usd: float = 0.0
    total_tc_usd: float = 0.0
    trade_count: int = 0
    entry_vegas_usd: list[float] = field(default_factory=list)


def _make_leg_config(port_cfg: FXVolPortfolioConfig, leg: FXVolPortfolioLeg, default_sizing: str) -> FXVolBacktestConfig:
    return FXVolBacktestConfig(
        pair=normalize_fx_pair(leg.pair),
        structure=leg.structure,
        custom_legs=leg.custom_legs,
        direction=leg.direction,
        tenor=leg.tenor,
        hold_mode=leg.hold_mode or port_cfg.hold_mode,
        hold_days=int(leg.hold_days if leg.hold_days is not None else port_cfg.hold_days),
        delta_hedge=port_cfg.delta_hedge,
        hedge_band=port_cfg.hedge_band,
        signal_gate=leg.signal_gate or port_cfg.signal_gate,
        signal_threshold=float(leg.signal_threshold if leg.signal_threshold is not None else port_cfg.signal_threshold),
        hv_window=port_cfg.hv_window,
        hv_estimator=port_cfg.hv_estimator,
        vol_tc_pts=port_cfg.vol_tc_pts,
        spot_tc_bps=port_cfg.spot_tc_bps,
        notional_usd=float(leg.notional_usd if leg.notional_usd is not None else port_cfg.notional_usd),
        is_ratio=port_cfg.is_ratio,
        split_date=port_cfg.split_date,
        wf_mode=port_cfg.wf_mode,
        wf_folds=port_cfg.wf_folds,
        use_asia_bfix=port_cfg.use_asia_bfix,
        bfix_cut=port_cfg.bfix_cut,
        start_date=port_cfg.start_date,
        end_date=port_cfg.end_date,
        premium_adjusted=port_cfg.premium_adjusted,
        forward_delta=port_cfg.forward_delta,
        dnt_corridor_pct=leg.dnt_corridor_pct,
        ko_barrier_pct=leg.ko_barrier_pct,
        val_cut=port_cfg.val_cut,
        strict_cut=port_cfg.strict_cut,
        use_variance_calendar=port_cfg.use_variance_calendar,
        weekend_weight=port_cfg.weekend_weight,
        smile_dynamics=leg.smile_dynamics or port_cfg.smile_dynamics,
        pricing_mode=leg.pricing_mode or port_cfg.pricing_mode,
        vv_attenuation=leg.vv_attenuation if leg.vv_attenuation is not None else port_cfg.vv_attenuation,
        sizing_mode=leg.sizing_mode or default_sizing,
        target_vega_usd=float(leg.target_vega_usd if leg.target_vega_usd is not None else port_cfg.target_vega_usd) * abs(float(leg.weight)),
        target_gamma_theta_usd=float(leg.target_gamma_theta_usd if leg.target_gamma_theta_usd is not None else port_cfg.target_gamma_theta_usd) * abs(float(leg.weight)),
        premium_budget_usd=float(leg.premium_budget_usd if leg.premium_budget_usd is not None else port_cfg.premium_budget_usd) * abs(float(leg.weight)),
        ww_risk_aversion=port_cfg.ww_risk_aversion,
        use_bfix_tn_funding=port_cfg.use_bfix_tn_funding,
        dynamic_tc_regime=port_cfg.dynamic_tc_regime,
    )


def _cohort_usd_delta(ch: _OpenCohort, surf: _SurfaceArrays, t: int, leg_notional: float) -> float:
    """Compute signed USD-equivalent option delta of cohort ``ch`` at bar ``t``."""
    s = float(surf.spot[t])
    conv = _quote_to_usd_factor(surf.base_ccy, surf.quote_ccy, s, ch.entry_spot, leg_notional, ch.scale)
    opt_dl = sum(l.weight * float(l.last_state.get("delta", 0.0)) for l in ch.legs)
    return float(opt_dl * s * conv)


def _cohort_usd_vega(ch: _OpenCohort, surf: _SurfaceArrays, t: int, leg_notional: float) -> float:
    s = float(surf.spot[t])
    conv = _quote_to_usd_factor(surf.base_ccy, surf.quote_ccy, s, ch.entry_spot, leg_notional, ch.scale)
    opt_vg = sum(l.weight * float(l.last_state.get("vega", 0.0)) for l in ch.legs)
    return float(opt_vg * conv)


def _cohort_usd_gamma_scaled(ch: _OpenCohort, surf: _SurfaceArrays, t: int, leg_notional: float) -> float:
    s = float(surf.spot[t])
    conv = _quote_to_usd_factor(surf.base_ccy, surf.quote_ccy, s, ch.entry_spot, leg_notional, ch.scale)
    opt_gm = sum(l.weight * float(l.last_state.get("gamma", 0.0)) for l in ch.legs)
    return float(opt_gm * s * conv)


def _empty_portfolio_result(
    status: str,
    warnings: list[str],
    provenance: dict[str, Any],
    *,
    config: FXVolPortfolioConfig | None = None,
) -> FXVolPortfolioResult:
    empty_m = _compute_slice_metrics(pd.Series(dtype=float), pd.Series(dtype=float), pd.DataFrame(), 0.0, 0.0, 1.0)
    manifest = build_run_manifest(
        engine_tier="tier2_fx_vol_portfolio",
        config=config if config is not None else provenance,
        knowledge_cutoff=getattr(config, "end_date", None),
        pit_warnings=warnings,
        data_status=status,
    )
    return FXVolPortfolioResult(
        daily_df=pd.DataFrame(columns=DEFAULT_PORTFOLIO_DAILY_COLS),
        trades_df=pd.DataFrame(),
        ccy_exposures_df=pd.DataFrame(),
        leg_attribution_df=pd.DataFrame(),
        metrics_full=dict(empty_m),
        metrics_is=dict(empty_m),
        metrics_oos=dict(empty_m),
        data_status=status,
        warnings=list(warnings),
        provenance=dict(provenance),
        manifest=manifest,
    )


def _align_bundles_to_common_dates(
    legs: Sequence[FXVolPortfolioLeg],
    bundles: Mapping[str, Any] | Any,
    config: FXVolPortfolioConfig,
    warnings: list[str],
) -> tuple[dict[str, Any], pd.DatetimeIndex | None]:
    """Load/validate bundles for all legs and intersect common trading dates."""
    raw_map: dict[str, Any] = {}
    if not isinstance(bundles, Mapping):
        if len(legs) == 1:
            p0 = normalize_fx_pair(legs[0].pair)
            raw_map[p0] = bundles
        else:
            bundles = {}

    for leg in legs:
        p = normalize_fx_pair(leg.pair)
        if p in raw_map:
            continue
        if isinstance(bundles, Mapping):
            b = bundles.get(p) or bundles.get(leg.pair)
        else:
            b = None
        if b is None:
            try:
                from src.data.fx_vol_surface_loader import load_fx_vol_surface_history

                b = load_fx_vol_surface_history(
                    pair=p,
                    start_date=config.start_date,
                    end_date=config.end_date,
                    use_asia_bfix=config.use_asia_bfix,
                    bfix_cut=config.bfix_cut,
                    val_cut=config.val_cut,
                    strict_cut=config.strict_cut,
                )
            except Exception as exc:
                warnings.append(f"{p}: surface load failed ({exc})")
                return {}, None
        if getattr(b, "data_status", DataStatus.VALID.value) == DataStatus.UNAVAILABLE.value:
            warnings.extend(list(getattr(b, "warnings", []) or []))
            warnings.append(f"{p}: vol surface UNAVAILABLE.")
            return {}, None
        spot = getattr(b, "spot", None)
        if spot is None or not isinstance(spot, pd.Series) or spot.dropna().empty:
            warnings.append(f"{p}: spot series missing/empty.")
            return {}, None
        raw_map[p] = b

    common_idx: pd.DatetimeIndex | None = None
    for b in raw_map.values():
        idx = pd.DatetimeIndex(pd.to_datetime(b.spot.index)).normalize()
        if config.start_date is not None:
            idx = idx[idx >= pd.Timestamp(config.start_date)]
        if config.end_date is not None:
            idx = idx[idx <= pd.Timestamp(config.end_date)]
        common_idx = idx if common_idx is None else common_idx.intersection(idx)

    if common_idx is None or len(common_idx) < 2:
        warnings.append("Insufficient aligned common trading dates across portfolio pairs (< 2).")
        return {}, None

    common_idx = pd.DatetimeIndex(common_idx.unique().sort_values())

    # Slice each bundle identically to common_idx
    aligned_map: dict[str, Any] = {}
    for p, b in raw_map.items():
        def _slice_df(obj: Any) -> Any:
            if not isinstance(obj, pd.DataFrame) or obj.empty:
                return obj
            d = obj.copy()
            d.index = pd.DatetimeIndex(pd.to_datetime(d.index)).normalize()
            return d[~d.index.duplicated(keep="last")].reindex(common_idx)

        def _slice_ser(obj: Any) -> Any:
            if not isinstance(obj, pd.Series) or obj.empty:
                return obj
            s = obj.copy()
            s.index = pd.DatetimeIndex(pd.to_datetime(s.index)).normalize()
            return s[~s.index.duplicated(keep="last")].reindex(common_idx)

        aligned_map[p] = replace(
            b,
            spot=_slice_ser(b.spot),
            ohlc=_slice_df(b.ohlc) if getattr(b, "ohlc", None) is not None else None,
            atm=_slice_df(b.atm),
            rr25=_slice_df(b.rr25),
            bf25=_slice_df(b.bf25),
            rr10=_slice_df(b.rr10),
            bf10=_slice_df(b.bf10),
            rd=_slice_ser(b.rd),
            rf=_slice_ser(b.rf),
        ) if hasattr(b, "__dataclass_fields__") else b
    return aligned_map, common_idx


def _execute_portfolio_core(
    config: FXVolPortfolioConfig,
    aligned_bundles: dict[str, Any],
    common_dates: pd.DatetimeIndex,
    bfix_tn_map: Mapping[str, pd.Series] | None,
    warnings: list[str],
) -> FXVolPortfolioResult:
    n = len(common_dates)
    default_sizing = _resolve_default_sizing_mode(config)
    status = DataStatus.VALID.value

    runtimes: list[_LegRuntime] = []
    for i, leg in enumerate(config.legs):
        p = normalize_fx_pair(leg.pair)
        l_cfg = _make_leg_config(config, leg, default_sizing)
        b = aligned_bundles[p]
        surf = _extract_surface_arrays(l_cfg, b)
        if surf is None:
            warnings.append(f"{p}: extracted surface unavailable.")
            return _empty_portfolio_result(DataStatus.UNAVAILABLE.value, warnings, {"mode": config.mode})
        if surf.data_status == DataStatus.DEGRADED.value and status == DataStatus.VALID.value:
            status = DataStatus.DEGRADED.value
        for w in surf.warnings:
            if w not in warnings:
                warnings.append(w)

        specs = _get_structure_specs(l_cfg)
        tk = str(l_cfg.tenor).strip().upper()
        tau_t = TENOR_TO_YEARS.get(tk, 30.0 / 365.0)
        cal_days = TENOR_CAL_DAYS.get(tk, 30)
        tenor_bars = TENOR_TRADING_BARS.get(tk, 21)
        hold_mode = str(l_cfg.hold_mode or "expiry").strip().lower()
        hold_bars = max(1, int(l_cfg.hold_days)) if hold_mode in {"fixed_days", "overlapping"} else tenor_bars
        base_scale = ((1.0 / float(hold_bars)) if hold_mode == "overlapping" else 1.0)
        if str(l_cfg.sizing_mode).lower() == "fixed_notional":
            base_scale *= abs(float(leg.weight))

        iv_arr = np.array([interpolate_total_variance_vol(tau_t, surf.pillar_taus, surf.atm[k]) for k in range(n)], dtype=float)
        rr25_arr = np.array([_interp_linear_pillar(tau_t, surf.pillar_taus, surf.rr25[k]) for k in range(n)], dtype=float)
        bf25_arr = np.array([_interp_linear_pillar(tau_t, surf.pillar_taus, surf.bf25[k]) for k in range(n)], dtype=float)

        spot_ser = pd.Series(surf.spot, index=surf.dates, dtype=float)
        iv_ser = pd.Series(iv_arr, index=surf.dates, dtype=float)
        rr25_ser = pd.Series(rr25_arr, index=surf.dates, dtype=float)
        bf25_ser = pd.Series(bf25_arr, index=surf.dates, dtype=float)
        hv21_ser = _compute_causal_rv(spot_ser, getattr(b, "ohlc", None), int(l_cfg.hv_window), l_cfg.hv_estimator)
        regimes_ser = compute_causal_hmm_regimes(iv_ser * 100.0, min_history=60, refit_step=21)
        sig_arr = _compute_signal_series(
            l_cfg.signal_gate, iv_ser.shift(1), hv21_ser.shift(1), rr25_ser.shift(1), bf25_ser.shift(1), regimes_ser.shift(1)
        )
        ev_act, ev_map, ev_list = _build_event_maps(surf.dates, l_cfg.event_types, l_cfg.event_pre_days, l_cfg.event_post_days)

        bfix_arr: np.ndarray | None = None
        if config.use_bfix_tn_funding:
            tn_ser, tn_w = load_bfix_tn_series(p, surf.dates, bfix_cut=config.bfix_cut, bfix_tn_map=bfix_tn_map)
            for w in tn_w:
                if w not in warnings:
                    warnings.append(w)
            if tn_ser is not None:
                bfix_arr = tn_ser.to_numpy(dtype=float)

        runtimes.append(
            _LegRuntime(
                leg_idx=i,
                leg_id=leg.leg_id or f"LEG{i+1}_{p}",
                leg=leg,
                config=l_cfg,
                surf=surf,
                ohlc=getattr(b, "ohlc", None),
                specs=specs,
                iv_atm_arr=iv_arr,
                hv21_arr=hv21_ser.to_numpy(dtype=float),
                regimes_arr=regimes_ser.astype(str).to_numpy(),
                sig_arr=sig_arr,
                active_events=ev_act,
                ev_entry_map=ev_map,
                ev_idx_list=ev_list,
                ev_ord_set={idx for idx, _ in ev_list},
                bfix_tn_arr=bfix_arr,
                hold_mode=hold_mode,
                hold_bars=hold_bars,
                cal_days=cal_days,
                base_cohort_scale=base_scale,
            )
        )

    split_idx = _resolve_split_index(
        common_dates,
        FXVolBacktestConfig(is_ratio=config.is_ratio, split_date=config.split_date),
    )
    split_ts = common_dates[split_idx]
    spot_tc_frac = max(0.0, float(config.spot_tc_bps)) * 1e-4
    hedge_mode = str(config.delta_hedge or "none").strip().lower()
    use_net_hedge = bool(getattr(config, "use_portfolio_net_hedging", True)) and hedge_mode != "none"

    p_dv = np.zeros(n); p_dl = np.zeros(n); p_gm = np.zeros(n); p_vg = np.zeros(n)
    p_th = np.zeros(n); p_va = np.zeros(n); p_vo = np.zeros(n); p_hc = np.zeros(n)
    p_tc = np.zeros(n); p_rs = np.zeros(n); p_tot = np.zeros(n)
    net_vega_ser = np.zeros(n); gross_vega_ser = np.zeros(n)
    standalone_spot_tc_arr = np.zeros(n); netted_spot_tc_arr = np.zeros(n)
    vol_scale_arr = np.ones(n); dd_halted_arr = np.zeros(n, dtype=bool)
    active_cnt = np.zeros(n, dtype=int)

    all_currencies: list[str] = []
    for rt in runtimes:
        for ccy in (rt.surf.base_ccy, rt.surf.quote_ccy):
            if ccy and ccy not in all_currencies:
                all_currencies.append(ccy)
    net_ccy_hedge_usd: dict[str, float] = {c: 0.0 for c in all_currencies}
    ccy_exp_rows: list[dict[str, Any]] = []

    closed_trades: list[dict[str, Any]] = []
    trade_paths: dict[int, pd.DataFrame] = {}
    next_cid = 1
    notional_ref = max(float(config.notional_usd), 1e-8)
    equity_running = notional_ref
    peak_equity = notional_ref
    halt_bars_left = 0

    for t in range(n):
        is_last = (t == n - 1)
        # Check max drawdown stop state from previous close
        dd_curr_pct = abs(min(0.0, (equity_running / max(peak_equity, 1e-8) - 1.0) * 100.0))
        dd_triggered = (
            config.max_drawdown_stop_pct is not None
            and dd_curr_pct >= abs(float(config.max_drawdown_stop_pct))
            and halt_bars_left == 0
        )
        if dd_triggered:
            halt_bars_left = max(1, int(config.dd_cooldown_bars))
        in_dd_halt = halt_bars_left > 0
        dd_halted_arr[t] = in_dd_halt

        # Causal trailing portfolio realized vol scaling
        vol_scale = 1.0
        if config.target_ann_vol_pct is not None and t >= 10:
            past_r = p_tot[max(0, t - 21) : t] / notional_ref
            sd_r = float(np.std(past_r, ddof=1)) * _SQRT_252 * 100.0
            if sd_r > 1e-6:
                vol_scale = float(min(2.0, max(0.10, float(config.target_ann_vol_pct) / sd_r)))
        vol_scale_arr[t] = vol_scale

        # Step existing open cohorts on bar t
        if t > 0:
            for rt in runtimes:
                tn_pips = float(rt.bfix_tn_arr[t - 1]) if (rt.bfix_tn_arr is not None and math.isfinite(rt.bfix_tn_arr[t - 1])) else None
                survivors: list[_OpenCohort] = []
                # Suppress per-leg spot hedge TC in step when portfolio netting manages spot TC centrally
                # while keeping rt.config.spot_tc_bps intact so Whalley-Wilmott band math is preserved.
                for ch in rt.open_cohorts:
                    force_close_dd = dd_triggered and not is_last
                    step, closing, reason, _, _ = _step_cohort(
                        ch, rt.surf, t, rt.config, (is_last or force_close_dd),
                        regime_label=str(rt.regimes_arr[t]), bfix_tn_pips=tn_pips,
                        suppress_spot_tc=use_net_hedge,
                    )
                    if force_close_dd and not closing:
                        closing = True
                        reason = "dd_stop"
                    if force_close_dd and reason == "end_of_sample":
                        reason = "dd_stop"
                    p_dv[t] += step["d_v"]; p_dl[t] += step["delta"]; p_gm[t] += step["gamma"]
                    p_vg[t] += step["vega"]; p_th[t] += step["theta"]; p_va[t] += step["vanna"]
                    p_vo[t] += step["volga"]; p_hc[t] += step["hedge_carry"]; p_tc[t] += step["tc"]
                    p_rs[t] += step["residual"]; p_tot[t] += step["total"]

                    prev_cum = ch.path_rows[-1]["cum_pnl_usd"] if ch.path_rows else 0.0
                    ch.path_rows.append({
                        "date": common_dates[t], "spot": float(rt.surf.spot[t]),
                        "high": float(rt.surf.high[t]), "low": float(rt.surf.low[t]),
                        "iv_atm": float(rt.iv_atm_arr[t]) if math.isfinite(rt.iv_atm_arr[t]) else float("nan"),
                        "survival_weight": float(ch.survival_weight),
                        "pnl_delta": float(step["delta"]), "pnl_gamma": float(step["gamma"]),
                        "pnl_vega": float(step["vega"]), "pnl_theta": float(step["theta"]),
                        "pnl_vanna": float(step["vanna"]), "pnl_volga": float(step["volga"]),
                        "pnl_carry": float(step["hedge_carry"]), "pnl_tc": float(step["tc"]),
                        "pnl_residual": float(step["residual"]),
                        "daily_pnl_usd": float(step["total"]), "cum_pnl_usd": float(prev_cum + step["total"]),
                    })

                    if closing:
                        is_unhedged = hedge_mode == "none"
                        conv_exit = _quote_to_usd_factor(
                            rt.surf.base_ccy, rt.surf.quote_ccy, float(rt.surf.spot[t]),
                            ch.entry_spot, rt.config.notional_usd, ch.scale,
                        )
                        gross_u = ((step.get("v_curr_signed_q", 0.0) - ch.entry_prem_signed_q) * conv_exit) if is_unhedged else ch.cum_gross_usd
                        tc_u = ch.cum_tc_usd
                        net_u = gross_u - tc_u
                        rt.total_gross_usd += gross_u
                        rt.total_tc_usd += tc_u
                        rt.trade_count += 1
                        closed_trades.append({
                            "cohort_id": ch.cohort_id,
                            "leg_id": rt.leg_id,
                            "pair": rt.surf.pair,
                            "structure": rt.config.structure,
                            "direction": ch.direction_label,
                            "tenor": str(rt.config.tenor).upper(),
                            "entry_date": ch.entry_date,
                            "exit_date": common_dates[t],
                            "hold_bars": int(t - ch.entry_idx),
                            "entry_spot": ch.entry_spot,
                            "exit_spot": float(rt.surf.spot[t]),
                            "scale": float(ch.scale),
                            "survival_weight": float(ch.survival_weight),
                            "exit_reason": reason,
                            "is_oos_flag": "IS" if common_dates[t] <= split_ts else "OOS",
                            "gross_pnl_usd": float(gross_u),
                            "tc_usd": float(tc_u),
                            "net_pnl_usd": float(net_u),
                        })
                        trade_paths[ch.cohort_id] = pd.DataFrame(ch.path_rows)
                    else:
                        survivors.append(ch)
                rt.open_cohorts = survivors

        # Entry evaluation (if not last bar and not halted by drawdown stop)
        if not is_last and not in_dd_halt:
            candidate_entries: list[tuple[_LegRuntime, _OpenCohort, float, float]] = []
            for rt in runtimes:
                can_enter = False
                planned_exit = n - 1
                ev_tag = ""
                if rt.hold_mode == "overlapping":
                    can_enter = len(rt.open_cohorts) < rt.hold_bars
                    planned_exit = min(n - 1, t + rt.hold_bars)
                elif rt.hold_mode == "event_only":
                    if t in rt.ev_entry_map and not rt.open_cohorts:
                        planned_exit, ev_tag = rt.ev_entry_map[t]
                        can_enter = True
                elif rt.hold_mode == "ex_event":
                    if not rt.open_cohorts and not rt.active_events[t]:
                        exp_ord = resolve_fx_option_expiry(rt.surf.pair, rt.surf.dates[t], str(rt.config.tenor).upper()).toordinal()
                        exp_pos = int(np.searchsorted(rt.surf.date_ordinals, exp_ord, side="left"))
                        planned_exit = min(n - 1, exp_pos)
                        can_enter = not any(j in rt.ev_ord_set for j in range(t, planned_exit + 1))
                elif rt.hold_mode == "fixed_days":
                    if not rt.open_cohorts:
                        can_enter = True
                        planned_exit = min(n - 1, t + rt.hold_bars)
                else:
                    if not rt.open_cohorts:
                        exp_ord = resolve_fx_option_expiry(rt.surf.pair, rt.surf.dates[t], str(rt.config.tenor).upper()).toordinal()
                        exp_pos = int(np.searchsorted(rt.surf.date_ordinals, exp_ord, side="left"))
                        planned_exit = min(n - 1, max(t + 1, exp_pos))
                        can_enter = True
                if not can_enter:
                    continue

                dir_sign = _evaluate_entry_direction(rt.config, float(rt.sig_arr[t]))
                if dir_sign == 0.0:
                    continue

                ch = _open_cohort(
                    next_cid, t, planned_exit, dir_sign, rt.base_cohort_scale * vol_scale, ev_tag,
                    rt.regimes_arr[t], float(rt.hv21_arr[t]), rt.specs, rt.surf, rt.config,
                    suppress_spot_tc=use_net_hedge,
                )
                if ch is None:
                    continue
                next_cid += 1
                vg_u = _cohort_usd_vega(ch, rt.surf, t, rt.config.notional_usd)
                candidate_entries.append((rt, ch, vg_u, dir_sign))

            # Enforce max_net_vega_usd overlay globally across new entries on bar t
            if candidate_entries and config.max_net_vega_usd is not None:
                cap_v = max(0.0, float(config.max_net_vega_usd))
                cur_net_v = sum(
                    _cohort_usd_vega(ch, rt.surf, t, rt.config.notional_usd)
                    for rt in runtimes for ch in rt.open_cohorts
                )
                cand_net_v = sum(item[2] for item in candidate_entries)
                if abs(cur_net_v + cand_net_v) > cap_v + 1e-6 and abs(cand_net_v) > 1e-9:
                    # Exact scale factor alpha in [0, 1] solving |cur + alpha * cand| <= cap_v
                    if abs(cur_net_v) >= cap_v - 1e-6 and (cur_net_v * cand_net_v > 0.0):
                        alpha = 0.0
                    else:
                        # Solve |cur + alpha*cand| == cap_v cleanly
                        sgn_net = 1.0 if (cur_net_v + cand_net_v) >= 0.0 else -1.0
                        alpha = max(0.0, min(1.0, (sgn_net * cap_v - cur_net_v) / cand_net_v))
                    if alpha <= 1e-6:
                        candidate_entries = []
                    else:
                        scaled_cands = []
                        for rt, ch, vg_u, dsgn in candidate_entries:
                            ch.scale *= alpha
                            scaled_cands.append((rt, ch, vg_u * alpha, dsgn))
                        candidate_entries = scaled_cands

            for rt, ch, vg_u, _ in candidate_entries:
                conv_open = _quote_to_usd_factor(
                    rt.surf.base_ccy, rt.surf.quote_ccy, ch.entry_spot, ch.entry_spot,
                    rt.config.notional_usd, ch.scale,
                )
                open_tc_usd = ch.open_tc_q * conv_open
                ch.cum_tc_usd = open_tc_usd
                p_tc[t] -= open_tc_usd
                p_tot[t] -= open_tc_usd
                ch.path_rows.append({
                    "date": common_dates[t], "spot": float(rt.surf.spot[t]),
                    "high": float(rt.surf.high[t]), "low": float(rt.surf.low[t]),
                    "iv_atm": float(rt.iv_atm_arr[t]) if math.isfinite(rt.iv_atm_arr[t]) else float("nan"),
                    "survival_weight": float(ch.survival_weight),
                    "pnl_delta": 0.0, "pnl_gamma": 0.0, "pnl_vega": 0.0,
                    "pnl_theta": 0.0, "pnl_vanna": 0.0, "pnl_volga": 0.0,
                    "pnl_carry": 0.0, "pnl_tc": float(-open_tc_usd), "pnl_residual": 0.0,
                    "daily_pnl_usd": float(-open_tc_usd), "cum_pnl_usd": float(-open_tc_usd),
                })
                rt.entry_vegas_usd.append(vg_u)
                rt.open_cohorts.append(ch)

        # Portfolio-Net Currency Delta Hedging & Standalone Comparison
        ccy_opt_usd: dict[str, float] = {c: 0.0 for c in all_currencies}
        bar_net_vg = 0.0
        bar_gross_vg = 0.0
        bar_cohorts = 0
        standalone_turnover_t = 0.0
        leg_turnover_t: list[tuple[Any, float]] = []

        for rt in runtimes:
            pair_delta_usd = 0.0
            pair_gamma_s = 0.0
            for ch in rt.open_cohorts:
                bar_cohorts += 1
                vg_c = _cohort_usd_vega(ch, rt.surf, t, rt.config.notional_usd)
                bar_net_vg += vg_c
                bar_gross_vg += abs(vg_c)
                d_usd = _cohort_usd_delta(ch, rt.surf, t, rt.config.notional_usd)
                pair_delta_usd += d_usd
                pair_gamma_s += _cohort_usd_gamma_scaled(ch, rt.surf, t, rt.config.notional_usd)
                for ccy, exp_v in decompose_pair_delta_by_currency(rt.surf.pair, d_usd).items():
                    ccy_opt_usd[ccy] = ccy_opt_usd.get(ccy, 0.0) + exp_v

            # Standalone per-pair spot hedge turnover benchmark
            leg_turn = 0.0
            if hedge_mode == "daily":
                tgt_st = -pair_delta_usd
                leg_turn = abs(tgt_st - rt.standalone_hedge_usd)
                rt.standalone_hedge_usd = tgt_st
            elif hedge_mode == "band":
                res_st = pair_delta_usd + rt.standalone_hedge_usd
                if abs(res_st) > max(0.0, float(config.hedge_band)) * rt.config.notional_usd:
                    tgt_st = -pair_delta_usd
                    leg_turn = abs(tgt_st - rt.standalone_hedge_usd)
                    rt.standalone_hedge_usd = tgt_st
            elif hedge_mode == "whalley_wilmott":
                res_st = pair_delta_usd + rt.standalone_hedge_usd
                ww_b = compute_whalley_wilmott_band(
                    float(rt.surf.spot[t]),
                    pair_gamma_s / max(float(rt.surf.spot[t]), 1e-8),
                    spot_tc_frac,
                    risk_aversion=float(config.ww_risk_aversion),
                    rd=float(rt.surf.rd[t]),
                    tau=TENOR_TO_YEARS.get(str(rt.config.tenor).upper(), 30.0 / 365.0),
                )
                if abs(res_st) > ww_b:
                    tgt_st = -pair_delta_usd
                    leg_turn = abs(tgt_st - rt.standalone_hedge_usd)
                    rt.standalone_hedge_usd = tgt_st
            standalone_turnover_t += leg_turn
            leg_turnover_t.append((rt, leg_turn))

        standalone_tc_t = standalone_turnover_t * spot_tc_frac
        netted_turnover_t = 0.0
        if hedge_mode != "none":
            if hedge_mode == "daily":
                for ccy in all_currencies:
                    tgt_h = -ccy_opt_usd.get(ccy, 0.0)
                    netted_turnover_t += 0.5 * abs(tgt_h - net_ccy_hedge_usd.get(ccy, 0.0))
                    net_ccy_hedge_usd[ccy] = tgt_h
            else:
                res_ccy = {c: ccy_opt_usd.get(c, 0.0) + net_ccy_hedge_usd.get(c, 0.0) for c in all_currencies}
                net_abs_flow = 0.5 * sum(abs(v) for v in res_ccy.values())
                band_usd = (
                    max(0.0, float(config.hedge_band)) * notional_ref
                    if hedge_mode == "band"
                    else 0.05 * notional_ref * min(1.0, spot_tc_frac * 500.0)
                )
                if net_abs_flow > band_usd or bar_cohorts == 0:
                    for ccy in all_currencies:
                        tgt_h = -ccy_opt_usd.get(ccy, 0.0)
                        netted_turnover_t += 0.5 * abs(tgt_h - net_ccy_hedge_usd.get(ccy, 0.0))
                        net_ccy_hedge_usd[ccy] = tgt_h

        netted_tc_t = netted_turnover_t * spot_tc_frac if use_net_hedge else standalone_tc_t
        if use_net_hedge:
            # Cap rounding edge so netted spot TC never exceeds standalone spot TC
            netted_tc_t = min(netted_tc_t, standalone_tc_t)
            p_tc[t] -= netted_tc_t
            p_tot[t] -= netted_tc_t
            # Attribute centrally netted spot TC pro-rata across legs so leg_attribution_df reconciles
            if netted_tc_t > 0.0 and standalone_turnover_t > 1e-12:
                for rt, leg_turn in leg_turnover_t:
                    if leg_turn > 0.0:
                        rt.total_tc_usd += netted_tc_t * (leg_turn / standalone_turnover_t)

        standalone_spot_tc_arr[t] = standalone_tc_t
        netted_spot_tc_arr[t] = netted_tc_t
        net_vega_ser[t] = bar_net_vg
        gross_vega_ser[t] = bar_gross_vg
        active_cnt[t] = bar_cohorts

        ccy_row: dict[str, Any] = {
            "date": common_dates[t],
            "standalone_spot_turnover_usd": float(standalone_turnover_t),
            "net_spot_turnover_usd": float(netted_turnover_t if use_net_hedge else standalone_turnover_t),
        }
        for ccy in all_currencies:
            ccy_row[ccy] = float(ccy_opt_usd.get(ccy, 0.0))
        ccy_exp_rows.append(ccy_row)

        equity_running += float(p_tot[t])
        peak_equity = max(peak_equity, equity_running)
        if halt_bars_left > 0:
            halt_bars_left -= 1
            if halt_bars_left == 0:
                peak_equity = equity_running

    daily_ret = p_tot / notional_ref
    equity_usd = notional_ref + np.cumsum(p_tot)
    equity_pct = (equity_usd / notional_ref - 1.0) * 100.0
    comp_eq = np.cumprod(np.clip(1.0 + daily_ret, 1e-6, None))
    run_peak = np.maximum.accumulate(comp_eq)
    dd_pct = (comp_eq - run_peak) / np.maximum(run_peak, 1e-12) * 100.0
    netting_saved_arr = np.maximum(0.0, standalone_spot_tc_arr - netted_spot_tc_arr)
    is_oos_arr = np.where(np.arange(n) <= split_idx, "IS", "OOS")

    daily_df = pd.DataFrame(
        {
            "date": common_dates,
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
            "net_vega_usd": net_vega_ser,
            "gross_vega_usd": gross_vega_ser,
            "standalone_spot_tc_usd": standalone_spot_tc_arr,
            "netted_spot_tc_usd": netted_spot_tc_arr,
            "netting_tc_saved_usd": netting_saved_arr,
            "vol_target_scale": vol_scale_arr,
            "dd_halted": dd_halted_arr,
            "active_cohorts": active_cnt,
            "is_oos_flag": is_oos_arr,
        },
        index=pd.DatetimeIndex(common_dates, name=None),
    )

    trades_df = pd.DataFrame(closed_trades) if closed_trades else pd.DataFrame(
        columns=[
            "cohort_id", "leg_id", "pair", "structure", "direction", "tenor",
            "entry_date", "exit_date", "hold_bars", "entry_spot", "exit_spot",
            "scale", "survival_weight", "exit_reason", "is_oos_flag",
            "gross_pnl_usd", "tc_usd", "net_pnl_usd",
        ]
    )
    if not trades_df.empty and "beat_be" not in trades_df.columns:
        trades_df["beat_be"] = trades_df["net_pnl_usd"] > 0.0
        trades_df["realized_to_be_ratio"] = np.nan
        trades_df["iv_change_pts"] = np.nan

    d_is = daily_df.iloc[: split_idx + 1]
    d_oos = daily_df.iloc[split_idx + 1 :]
    t_is = trades_df[trades_df["exit_date"] <= split_ts] if not trades_df.empty else trades_df
    t_oos = trades_df[trades_df["exit_date"] > split_ts] if not trades_df.empty else trades_df

    m_full = _compute_slice_metrics(
        daily_df["daily_ret"], daily_df["pnl_usd"], trades_df,
        float((-daily_df["pnl_tc"]).sum()), float(np.abs(p_rs).sum()), float(np.abs(p_dv).sum()),
        notional_ref,
    )
    m_is = _compute_slice_metrics(
        d_is["daily_ret"], d_is["pnl_usd"], t_is,
        float((-d_is["pnl_tc"]).sum()), float(np.abs(d_is["pnl_residual"]).sum()), float(np.abs(d_is["opt_mtm_change_usd"]).sum()),
        notional_ref,
    )
    m_oos = _compute_slice_metrics(
        d_oos["daily_ret"], d_oos["pnl_usd"], t_oos,
        float((-d_oos["pnl_tc"]).sum()), float(np.abs(d_oos["pnl_residual"]).sum()), float(np.abs(d_oos["opt_mtm_change_usd"]).sum()),
        notional_ref,
    )

    standalone_tc_tot = float(standalone_spot_tc_arr.sum())
    netted_tc_tot = float(netted_spot_tc_arr.sum())
    saved_tc_tot = float(netting_saved_arr.sum())
    m_full["standalone_spot_tc_usd"] = standalone_tc_tot
    m_full["netted_spot_tc_usd"] = netted_tc_tot
    m_full["netting_tc_saved_usd"] = saved_tc_tot
    m_full["netting_savings_pct"] = (100.0 * saved_tc_tot / standalone_tc_tot) if standalone_tc_tot > 1e-12 else 0.0
    m_full["max_abs_net_vega_usd"] = float(np.max(np.abs(net_vega_ser))) if len(net_vega_ser) else 0.0
    m_full["dd_halt_bars"] = int(dd_halted_arr.sum())

    leg_attr_rows = []
    for rt in runtimes:
        leg_attr_rows.append({
            "leg_id": rt.leg_id,
            "pair": rt.surf.pair,
            "structure": rt.config.structure,
            "direction": rt.leg.direction,
            "tenor": rt.leg.tenor,
            "weight": float(rt.leg.weight),
            "sizing_mode": rt.config.sizing_mode,
            "trades": rt.trade_count,
            "avg_entry_vega_usd": float(np.mean(rt.entry_vegas_usd)) if rt.entry_vegas_usd else 0.0,
            "total_gross_usd": float(rt.total_gross_usd),
            "total_tc_usd": float(rt.total_tc_usd),
            "total_net_usd": float(rt.total_gross_usd - rt.total_tc_usd),
        })

    snap_ids: list[str] = []
    pit_warns: list[str] = []
    grading = 1
    for rt in runtimes:
        bp = rt.surf.bundle_provenance if isinstance(rt.surf.bundle_provenance, dict) else {}
        snap_ids.extend(bp.get("data_snapshot_ids", ()))
        pit_warns.extend(bp.get("pit_warnings", ()))
        grading = max(grading, int(bp.get("data_grading", 1) or 1))
    manifest = build_run_manifest(
        engine_tier="tier2_fx_vol_portfolio",
        config=config,
        snapshot_ids=snap_ids,
        knowledge_cutoff=config.end_date,
        pit_warnings=pit_warns,
        data_grading=grading,
        data_status=status,
        metadata={"mode": config.mode, "n_legs": len(runtimes), "currencies": all_currencies},
    )
    return FXVolPortfolioResult(
        daily_df=daily_df,
        trades_df=trades_df,
        ccy_exposures_df=pd.DataFrame(ccy_exp_rows),
        leg_attribution_df=pd.DataFrame(leg_attr_rows),
        metrics_full=m_full,
        metrics_is=m_is,
        metrics_oos=m_oos,
        data_status=status,
        warnings=warnings,
        provenance={
            "mode": config.mode,
            "sizing_mode": default_sizing,
            "val_cut": config.val_cut,
            "use_portfolio_net_hedging": use_net_hedge,
            "use_bfix_tn_funding": bool(config.use_bfix_tn_funding),
            "n_legs": len(runtimes),
            "currencies": all_currencies,
            "start_date": str(common_dates[0].date()),
            "end_date": str(common_dates[-1].date()),
        },
        trade_paths=trade_paths,
        manifest=manifest,
    )


def run_fx_vol_portfolio_backtest(
    config: FXVolPortfolioConfig,
    bundles: Mapping[str, Any] | Any = None,
    *,
    bfix_tn_map: Mapping[str, pd.Series] | None = None,
) -> FXVolPortfolioResult:
    """Execute unified multi-pair FX volatility portfolio backtest."""
    if not math.isfinite(float(config.notional_usd)) or float(config.notional_usd) <= 0.0:
        return _empty_portfolio_result(
            DataStatus.UNAVAILABLE.value,
            [f"Invalid notional_usd={config.notional_usd!r}; must be finite and > 0."],
            {"mode": config.mode},
        )
    if not config.legs:
        return _empty_portfolio_result(
            DataStatus.UNAVAILABLE.value,
            ["Portfolio config contains no legs."],
            {"mode": config.mode},
        )

    warnings: list[str] = []
    aligned_bundles, common_dates = _align_bundles_to_common_dates(config.legs, bundles or {}, config, warnings)
    if common_dates is None:
        return _empty_portfolio_result(DataStatus.UNAVAILABLE.value, warnings, {"mode": config.mode})
    return _execute_portfolio_core(config, aligned_bundles, common_dates, bfix_tn_map, warnings)


# ---------------------------------------------------------------------------
# True Nested IS-Reoptimized Causal Walk-Forward
# ---------------------------------------------------------------------------


def _truncate_bundles_at_date(bundles: dict[str, Any], cutoff_date: pd.Timestamp) -> dict[str, Any]:
    """Strictly truncate all bundle fields to ``index <= cutoff_date`` (zero look-ahead)."""
    out: dict[str, Any] = {}
    for pair, b in bundles.items():
        def _cut(obj: Any) -> Any:
            if isinstance(obj, (pd.Series, pd.DataFrame)) and not obj.empty:
                return obj.loc[obj.index <= cutoff_date].copy()
            return obj

        out[pair] = replace(
            b,
            spot=_cut(b.spot),
            ohlc=_cut(b.ohlc) if getattr(b, "ohlc", None) is not None else None,
            atm=_cut(b.atm),
            rr25=_cut(b.rr25),
            bf25=_cut(b.bf25),
            rr10=_cut(b.rr10),
            bf10=_cut(b.bf10),
            rd=_cut(b.rd),
            rf=_cut(b.rf),
        ) if hasattr(b, "__dataclass_fields__") else b
    return out


def _apply_portfolio_params(cfg: FXVolPortfolioConfig, params: Mapping[str, Any]) -> FXVolPortfolioConfig:
    top_updates: dict[str, Any] = {}
    leg_updates: dict[str, Any] = {}
    leg_fields = {"tenor", "structure", "direction", "signal_gate", "signal_threshold", "hold_mode", "hold_days"}
    cfg_fields = set(cfg.__dataclass_fields__.keys()) - {"legs"}
    for k, v in params.items():
        if k in cfg_fields:
            top_updates[k] = v
        if k in leg_fields:
            leg_updates[k] = v
    new_legs = [replace(l, **leg_updates) for l in cfg.legs] if leg_updates else list(cfg.legs)
    return replace(cfg, legs=new_legs, **top_updates)


def run_nested_walk_forward(
    base_config: FXVolPortfolioConfig,
    bundles: Mapping[str, Any] | Any,
    param_grid: Sequence[Mapping[str, Any]],
    *,
    wf_folds: int | None = None,
    wf_mode: str | None = None,
    objective: str = "sharpe",
    warmup_bars: int = 30,
    bfix_tn_map: Mapping[str, pd.Series] | None = None,
) -> dict[str, Any]:
    """True nested IS-reoptimized causal walk-forward evaluation.

    For each fold ``k``:
    1. Strictly truncates all market data to ``date <= is_end`` BEFORE evaluating ``param_grid``.
    2. Selects ``best_params`` maximizing IS ``objective`` (``sharpe`` or ``dsr``).
    3. Locks ``best_params`` untouched and evaluates the OOS fold ``(oos_start..oos_end)``.

    Guarantees bitwise zero OOS look-ahead: altering data strictly after ``is_end`` leaves
    ``chosen_params`` and ``is_sharpe`` for that fold identically unchanged.
    """
    if not param_grid:
        raise ValueError("param_grid must contain at least one candidate dict")
    warnings: list[str] = []
    aligned_bundles, common_dates = _align_bundles_to_common_dates(base_config.legs, bundles, base_config, warnings)
    if common_dates is None:
        return {
            "folds_df": pd.DataFrame(),
            "oos_daily_df": pd.DataFrame(),
            "oos_metrics": {},
            "data_status": DataStatus.UNAVAILABLE.value,
            "warnings": warnings,
        }

    n = len(common_dates)
    mode = str(wf_mode or base_config.wf_mode or "expanding").strip().lower()
    n_folds = max(1, int(wf_folds if wf_folds is not None else base_config.wf_folds))

    min_train = max(int(warmup_bars), int(n * 0.40))
    min_train = min(min_train, max(10, n - n_folds * 3))
    rem = max(0, n - min_train)
    fold_len = max(3, rem // n_folds) if rem > 0 else 0

    slices: list[tuple[int, int, int, int]] = []
    for k in range(n_folds):
        oos_s = min_train + k * fold_len
        if oos_s >= n - 1:
            break
        oos_e = (n - 1) if (k == n_folds - 1) else min(n - 1, oos_s + fold_len - 1)
        is_s = 0 if mode == "expanding" else max(0, oos_s - min_train)
        is_e = oos_s - 1
        if is_e > is_s and oos_e >= oos_s:
            slices.append((is_s, is_e, oos_s, oos_e))

    fold_rows: list[dict[str, Any]] = []
    oos_slices: list[pd.DataFrame] = []
    notional_ref = max(float(base_config.notional_usd), 1e-8)

    for f_idx, (is_s, is_e, oos_s, oos_e) in enumerate(slices, start=1):
        ts_is_s = common_dates[is_s]
        ts_is_e = common_dates[is_e]
        ts_oos_s = common_dates[oos_s]
        ts_oos_e = common_dates[oos_e]

        # STRICT CAUSAL TRUNCATION: IS optimization sees zero data after ts_is_e
        is_bundles = _truncate_bundles_at_date(aligned_bundles, ts_is_e)
        is_dates = common_dates[common_dates <= ts_is_e]
        is_tn = (
            {p: s.loc[s.index <= ts_is_e].copy() for p, s in bfix_tn_map.items()}
            if bfix_tn_map is not None
            else None
        )
        fold_base_cfg = base_config
        if str(base_config.mode or "").lower() == "vrp_basket" and len(aligned_bundles) >= 2:
            n_long = max(1, sum(1 for l in base_config.legs if str(l.direction).lower() == "long"))
            n_short = max(1, sum(1 for l in base_config.legs if str(l.direction).lower() == "short"))
            l_picks, s_picks, _ = select_rolling_vrp_pairs(
                list(aligned_bundles.keys()), is_bundles, as_of_date=ts_is_e,
                top_k=n_short, bottom_k=n_long,
                tenor=base_config.legs[0].tenor if base_config.legs else "1M",
                hv_window=base_config.hv_window,
            )
            tpl_struct = base_config.legs[0].structure if base_config.legs else "ATM Straddle"
            tpl_tenor = base_config.legs[0].tenor if base_config.legs else "1M"
            rolled_legs = [
                FXVolPortfolioLeg(pair=p, structure=tpl_struct, direction="long", tenor=tpl_tenor, weight=1.0 / max(1, len(l_picks)), leg_id=f"VRP_L_{p}")
                for p in l_picks
            ] + [
                FXVolPortfolioLeg(pair=p, structure=tpl_struct, direction="short", tenor=tpl_tenor, weight=1.0 / max(1, len(s_picks)), leg_id=f"VRP_S_{p}")
                for p in s_picks
            ]
            fold_base_cfg = replace(base_config, legs=rolled_legs)

        best_score = -math.inf
        best_params: dict[str, Any] = dict(param_grid[0])
        best_is_metrics: dict[str, Any] = {}

        for cand in param_grid:
            cand_cfg = _apply_portfolio_params(fold_base_cfg, cand)
            cand_res = _execute_portfolio_core(cand_cfg, is_bundles, is_dates, is_tn, [])
            is_slice_df = cand_res.daily_df.iloc[is_s : is_e + 1]
            tr_is = (
                cand_res.trades_df[
                    (cand_res.trades_df["entry_date"] >= ts_is_s)
                    & (cand_res.trades_df["exit_date"] <= ts_is_e)
                ]
                if not cand_res.trades_df.empty
                else cand_res.trades_df
            )
            m_cand = _compute_slice_metrics(
                is_slice_df["daily_ret"], is_slice_df["pnl_usd"], tr_is,
                float((-is_slice_df["pnl_tc"]).sum()), 0.0, 0.0, notional_ref,
                n_trials=len(param_grid),
            )
            score = float(m_cand.get(objective, m_cand.get("sharpe", 0.0)) or 0.0)
            if not math.isfinite(score):
                score = -math.inf
            if score > best_score:
                best_score = score
                best_params = dict(cand)
                best_is_metrics = m_cand

        # Apply locked winning params untouched to OOS window (still truncated at ts_oos_e)
        oos_bundles = _truncate_bundles_at_date(aligned_bundles, ts_oos_e)
        oos_dates_full = common_dates[common_dates <= ts_oos_e]
        oos_tn = (
            {p: s.loc[s.index <= ts_oos_e].copy() for p, s in bfix_tn_map.items()}
            if bfix_tn_map is not None
            else None
        )
        locked_cfg = _apply_portfolio_params(fold_base_cfg, best_params)
        oos_res = _execute_portfolio_core(locked_cfg, oos_bundles, oos_dates_full, oos_tn, [])
        sub_oos = oos_res.daily_df.iloc[oos_s : oos_e + 1].copy()
        sub_oos["fold"] = f_idx
        oos_slices.append(sub_oos)
        tr_oos = (
            oos_res.trades_df[
                (oos_res.trades_df["exit_date"] >= ts_oos_s)
                & (oos_res.trades_df["exit_date"] <= ts_oos_e)
            ]
            if not oos_res.trades_df.empty
            else oos_res.trades_df
        )
        m_oos = _compute_slice_metrics(
            sub_oos["daily_ret"], sub_oos["pnl_usd"], tr_oos,
            float((-sub_oos["pnl_tc"]).sum()), 0.0, 0.0, notional_ref,
        )

        fold_rows.append({
            "fold": f_idx,
            "mode": mode,
            "is_start": str(ts_is_s.date()),
            "is_end": str(ts_is_e.date()),
            "oos_start": str(ts_oos_s.date()),
            "oos_end": str(ts_oos_e.date()),
            "is_days": int(is_e - is_s + 1),
            "oos_days": int(oos_e - oos_s + 1),
            "chosen_params": best_params,
            "is_sharpe": float(best_is_metrics.get("sharpe", 0.0)),
            "oos_sharpe": float(m_oos.get("sharpe", 0.0)),
            "is_dsr": float(best_is_metrics.get("dsr", 0.0)),
            "oos_dsr": float(m_oos.get("dsr", 0.0)),
            "is_return_pct": float(best_is_metrics.get("total_return_pct", 0.0)),
            "oos_return_pct": float(m_oos.get("total_return_pct", 0.0)),
            "oos_max_dd_pct": float(m_oos.get("max_dd_pct", 0.0)),
        })

    oos_daily_df = pd.concat(oos_slices, axis=0) if oos_slices else pd.DataFrame(columns=DEFAULT_PORTFOLIO_DAILY_COLS)
    oos_metrics = (
        _compute_slice_metrics(
            oos_daily_df["daily_ret"], oos_daily_df["pnl_usd"], pd.DataFrame(),
            float((-oos_daily_df["pnl_tc"]).sum()),
            float(oos_daily_df["pnl_residual"].abs().sum()),
            float(oos_daily_df["opt_mtm_change_usd"].abs().sum()),
            notional_ref, n_trials=len(param_grid),
        )
        if not oos_daily_df.empty
        else {}
    )
    return {
        "folds_df": pd.DataFrame(fold_rows),
        "oos_daily_df": oos_daily_df,
        "oos_metrics": oos_metrics,
        "data_status": DataStatus.VALID.value if fold_rows else DataStatus.DEGRADED.value,
        "warnings": warnings,
    }


__all__ = [
    "DEFAULT_PORTFOLIO_DAILY_COLS",
    "FXVolPortfolioConfig",
    "FXVolPortfolioLeg",
    "FXVolPortfolioResult",
    "PORTFOLIO_MODES",
    "build_pair_rv_config",
    "build_triangle_dispersion_config",
    "build_vrp_basket_config",
    "decompose_pair_delta_by_currency",
    "run_fx_vol_portfolio_backtest",
    "run_nested_walk_forward",
    "select_rolling_vrp_pairs",
]
