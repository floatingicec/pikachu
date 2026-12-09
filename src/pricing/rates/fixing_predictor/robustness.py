"""
Robustness Suite: Paired Block Bootstrap, Multiple Randomized Backtests,
Causal HMM/Calendar/LERS/Macro Stress Testing, Friction Sweeps & Promotion Gates.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd

from src.backtest.matrix.signal_regime import compute_causal_hmm_regimes
from src.backtest.validation import (
    _auto_block_size,
    _draw_bootstrap_indices,
    _summarize_boot_vector,
    bootstrap_performance_ci,
    deflated_sharpe_ratio,
)
from src.data.access.types import DataStatus
from src.pricing.rates.fixing_predictor.backtester import BacktestConfig, FixingBacktester
from src.pricing.rates.fixing_predictor.features import (
    _compute_calendar_features,
    build_pit_feature_matrix,
)
from src.pricing.rates.fixing_predictor.optimizer import NestedWFResult
from src.pricing.rates.fixing_predictor.types import BenchmarkId, GateStatus, PromotionDecision

logger = logging.getLogger(__name__)

_VALID_BOOT_METHODS = frozenset({"stationary", "circular_block", "iid"})
_GATE_SEVERITY: Dict[GateStatus, int] = {
    GateStatus.PASS: 0,
    GateStatus.CAUTION: 1,
    GateStatus.UNAVAILABLE: 2,
    GateStatus.FAIL: 3,
}
_MACRO_WINDOWS: Tuple[Tuple[str, str, str], ...] = (
    ("2020-2021 ZIRP", "2020-03-01", "2021-12-31"),
    ("2022-2023 Hiking Shock", "2022-01-01", "2023-07-31"),
    ("2023-2024 Terminal Plateau", "2023-08-01", "2024-08-31"),
    ("2024-2026 Cutting Cycle", "2024-09-01", "2026-12-31"),
)


def _validate_loss_boot_args(
    e_model: Any,
    e_bench: Any,
    method: str,
    n_bootstrap: int,
    block_size: Optional[int],
    confidence: float,
) -> Tuple[str, np.ndarray, np.ndarray]:
    """Validate paired loss bootstrap inputs and return clean finite arrays."""
    m = str(method or "stationary").strip().lower()
    if m not in _VALID_BOOT_METHODS:
        raise ValueError(f"method must be 'stationary', 'circular_block', or 'iid', got {method!r}")
    if int(n_bootstrap) < 10:
        raise ValueError(f"n_bootstrap must be >= 10, got {n_bootstrap}")
    if not (0.5 <= float(confidence) < 1.0):
        raise ValueError(f"confidence must be in [0.5, 1.0), got {confidence}")
    if block_size is not None and int(block_size) < 1:
        raise ValueError(f"block_size must be >= 1, got {block_size}")
    em = np.asarray(e_model, dtype=np.float64).ravel()
    eb = np.asarray(e_bench, dtype=np.float64).ravel()
    if len(em) != len(eb):
        raise ValueError(f"Length mismatch in paired loss bootstrap: {len(em)} vs {len(eb)}")
    mask = np.isfinite(em) & np.isfinite(eb)
    return m, em[mask], eb[mask]


def _unavailable_loss_bootstrap(n_obs: int, method: str, confidence: float, reason: str) -> Dict[str, Any]:
    """Build explicit UNAVAILABLE payload for paired loss bootstrap."""
    return {
        "data_status": DataStatus.UNAVAILABLE.value,
        "warning": reason,
        "method": method,
        "n_obs": int(n_obs),
        "n_bootstrap": 0,
        "block_size": 0,
        "confidence": float(confidence),
        "rmse_model": None,
        "rmse_bench": None,
        "rmse_diff": None,
        "mae_diff": None,
        "skill_vs_bench": None,
        "prob_worse_than_bench": 0.5,
        "distributions": {},
    }


def run_paired_loss_bootstrap(
    e_model: Union[pd.Series, np.ndarray, Sequence[float]],
    e_bench: Union[pd.Series, np.ndarray, Sequence[float]],
    *,
    method: str = "stationary",
    n_bootstrap: int = 1000,
    block_size: Optional[int] = None,
    confidence: float = 0.95,
    seed: Optional[int] = 42,
) -> Dict[str, Any]:
    """Run paired block/IID bootstrap over realized forecast error residuals."""
    m, em, eb = _validate_loss_boot_args(e_model, e_bench, method, n_bootstrap, block_size, confidence)
    n_obs = int(len(em))
    if n_obs < 20:
        return _unavailable_loss_bootstrap(
            n_obs, m, confidence, f"Insufficient paired observations ({n_obs} < 20) for bootstrap."
        )

    eff_block = 1 if m == "iid" else (int(block_size) if block_size is not None else _auto_block_size(n_obs))
    idx = _draw_bootstrap_indices(n_obs, int(n_bootstrap), m, eff_block, np.random.default_rng(seed))
    em_b, eb_b = em[idx], eb[idx]
    rmse_m_b = np.sqrt(np.mean(em_b * em_b, axis=1))
    rmse_b_b = np.sqrt(np.mean(eb_b * eb_b, axis=1))
    rmse_diff_b = rmse_m_b - rmse_b_b
    mae_diff_b = np.mean(np.abs(em_b), axis=1) - np.mean(np.abs(eb_b), axis=1)
    skill_b = np.where(rmse_b_b > 1e-12, 1.0 - (rmse_m_b / np.maximum(rmse_b_b, 1e-12)), 0.0)

    pt_m = float(np.sqrt(np.mean(em * em)))
    pt_b = float(np.sqrt(np.mean(eb * eb)))
    pt_mae_diff = float(np.mean(np.abs(em)) - np.mean(np.abs(eb)))
    pt_skill = float(1.0 - pt_m / pt_b) if pt_b > 1e-12 else 0.0
    alpha = 1.0 - float(confidence)
    return {
        "data_status": DataStatus.VALID.value,
        "warning": None,
        "method": m,
        "n_obs": n_obs,
        "n_bootstrap": int(n_bootstrap),
        "block_size": int(eff_block),
        "confidence": float(confidence),
        "rmse_model": _summarize_boot_vector(rmse_m_b, pt_m, alpha),
        "rmse_bench": _summarize_boot_vector(rmse_b_b, pt_b, alpha),
        "rmse_diff": _summarize_boot_vector(rmse_diff_b, pt_m - pt_b, alpha),
        "mae_diff": _summarize_boot_vector(mae_diff_b, pt_mae_diff, alpha),
        "skill_vs_bench": _summarize_boot_vector(skill_b, pt_skill, alpha),
        "prob_worse_than_bench": float(np.mean(rmse_diff_b >= 0.0)),
        "distributions": {"rmse_diff": [round(float(x), 5) for x in rmse_diff_b[:1000]]},
    }


def run_pnl_bootstrap(
    daily_net_pnl_bps: Union[pd.Series, np.ndarray, Sequence[float]],
    *,
    method: str = "stationary",
    n_bootstrap: int = 1000,
    block_size: Optional[int] = None,
    confidence: float = 0.95,
    seed: Optional[int] = 42,
) -> Dict[str, Any]:
    """Scale daily net PnL (bps) to decimal returns and delegate to ``bootstrap_performance_ci``."""
    arr = np.asarray(daily_net_pnl_bps, dtype=np.float64) / 10000.0
    return bootstrap_performance_ci(
        arr,
        method=method,
        n_bootstrap=n_bootstrap,
        block_size=block_size,
        confidence=confidence,
        seed=seed,
    )


def _normalize_dt_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Return shallow copy sorted by DatetimeIndex without mutating caller."""
    out = df.copy()
    if not isinstance(out.index, pd.DatetimeIndex):
        if "date" in out.columns:
            out.index = pd.to_datetime(out["date"])
        else:
            out.index = pd.to_datetime(out.index)
    if out.index.tz is not None:
        out.index = out.index.tz_localize(None)
    if not out.index.is_monotonic_increasing:
        out = out.sort_index()
    return out


def _filter_eligible_panels(
    panels: Dict[BenchmarkId, pd.DataFrame],
    min_window_days: int,
) -> Tuple[Dict[BenchmarkId, pd.DataFrame], List[str]]:
    """Separate panels with >= min_window_days finite fixing rows from excluded benchmarks."""
    eligible: Dict[BenchmarkId, pd.DataFrame] = {}
    excluded: List[str] = []
    for b in sorted(panels.keys(), key=lambda item: item.value):
        df = panels[b]
        if df is None or df.empty or "fixing" not in df.columns:
            excluded.append(b.value)
            continue
        clean_df = _normalize_dt_frame(df)
        n_finite = int(np.isfinite(pd.to_numeric(clean_df["fixing"], errors="coerce")).sum())
        if n_finite < int(min_window_days):
            excluded.append(b.value)
        else:
            eligible[b] = clean_df
    return eligible, sorted(excluded)


def _sample_draw_slices(
    eligible: Dict[BenchmarkId, pd.DataFrame],
    subset: List[BenchmarkId],
    min_window_days: int,
    max_window_days: int,
    rng: np.random.Generator,
) -> Tuple[Dict[BenchmarkId, pd.DataFrame], int, str, str]:
    """Sample a contiguous chronological slice across ``subset`` preserving bar order."""
    common_idx = eligible[subset[0]].index
    for b in subset[1:]:
        common_idx = common_idx.intersection(eligible[b].index)
    common_idx = common_idx.sort_values()

    if len(common_idx) >= min_window_days:
        max_l = min(int(max_window_days), len(common_idx))
        win_len = int(rng.integers(int(min_window_days), max_l + 1))
        t0 = int(rng.integers(0, len(common_idx) - win_len + 1))
        start_dt, end_dt = common_idx[t0], common_idx[t0 + win_len - 1]
        slices = {
            b: eligible[b].loc[(eligible[b].index >= start_dt) & (eligible[b].index <= end_dt)]
            for b in subset
        }
        return slices, win_len, str(start_dt)[:10], str(end_dt)[:10]

    min_len = min(len(eligible[b]) for b in subset)
    max_l = min(int(max_window_days), min_len)
    win_len = int(rng.integers(int(min_window_days), max_l + 1))
    t0 = int(rng.integers(0, min_len - win_len + 1))
    slices = {b: eligible[b].iloc[t0 : t0 + win_len] for b in subset}
    first_df = slices[subset[0]]
    return slices, win_len, str(first_df.index[0])[:10], str(first_df.index[-1])[:10]


def _aggregate_draw_metrics(
    draw_idx: int,
    win_len: int,
    start_str: str,
    end_str: str,
    valid_pairs: List[Tuple[BenchmarkId, Any, pd.DataFrame]],
) -> Dict[str, Any]:
    """Aggregate cross-benchmark skill and equal-weight portfolio Sharpe for one draw."""
    summaries = [s for _, s, _ in valid_pairs]
    pnls = [d["net_pnl_bps"].rename(b.value) for b, _, d in valid_pairs if "net_pnl_bps" in d.columns]
    port_pnl = pd.concat(pnls, axis=1).mean(axis=1).to_numpy(dtype=np.float64) if pnls else np.array([], dtype=float)
    std_p = float(np.std(port_pnl, ddof=1)) if len(port_pnl) >= 2 else 0.0
    port_sharpe = float((np.mean(port_pnl) / std_p) * math.sqrt(252.0)) if std_p > 1e-12 else 0.0
    return {
        "draw": int(draw_idx),
        "benchmarks": [b.value for b, _, _ in valid_pairs],
        "window_days": int(win_len),
        "start_date": start_str,
        "end_date": end_str,
        "rmse_skill": float(np.mean([s.rmse_skill_vs_rw for s in summaries])),
        "rmse_bps": float(np.mean([s.rmse_bps for s in summaries])),
        "sharpe_ratio": port_sharpe,
        "net_pnl_bps": float(np.sum(port_pnl)),
        "turnover_pct": float(np.mean([s.turnover_pct for s in summaries])),
    }


def _empty_randomized_result(
    n_draws: int, n_excluded: int, excluded: List[str]
) -> Dict[str, Any]:
    """Build UNAVAILABLE result when no valid randomized draws succeed."""
    return {
        "data_status": DataStatus.UNAVAILABLE.value,
        "n_draws_requested": int(n_draws),
        "n_draws_valid": 0,
        "n_draws_excluded": int(n_excluded),
        "excluded_benchmarks": excluded,
        "median_rmse_skill": 0.0,
        "iqr_rmse_skill": 0.0,
        "p05_rmse_skill": 0.0,
        "p95_rmse_skill": 0.0,
        "worst_rmse_skill": 0.0,
        "pct_beats_rw": 0.0,
        "median_sharpe": 0.0,
        "iqr_sharpe": 0.0,
        "p05_sharpe": 0.0,
        "p95_sharpe": 0.0,
        "worst_sharpe": 0.0,
        "pct_positive_sharpe": 0.0,
        "draws": [],
    }


def _summarize_randomized_draws(
    n_draws: int, n_excl: int, excluded: List[str], draws: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """Summarize cross-draw RMSE skill and portfolio Sharpe distributions."""
    skills = np.array([d["rmse_skill"] for d in draws], dtype=np.float64)
    sharpes = np.array([d["sharpe_ratio"] for d in draws], dtype=np.float64)
    return {
        "data_status": DataStatus.VALID.value,
        "n_draws_requested": int(n_draws),
        "n_draws_valid": len(draws),
        "n_draws_excluded": n_excl,
        "excluded_benchmarks": excluded,
        "median_rmse_skill": float(np.median(skills)),
        "iqr_rmse_skill": float(np.quantile(skills, 0.75) - np.quantile(skills, 0.25)),
        "p05_rmse_skill": float(np.quantile(skills, 0.05)),
        "p95_rmse_skill": float(np.quantile(skills, 0.95)),
        "worst_rmse_skill": float(np.min(skills)),
        "pct_beats_rw": float(np.mean(skills > 0.0)),
        "median_sharpe": float(np.median(sharpes)),
        "iqr_sharpe": float(np.quantile(sharpes, 0.75) - np.quantile(sharpes, 0.25)),
        "p05_sharpe": float(np.quantile(sharpes, 0.05)),
        "p95_sharpe": float(np.quantile(sharpes, 0.95)),
        "worst_sharpe": float(np.min(sharpes)),
        "pct_positive_sharpe": float(np.mean(sharpes > 0.0)),
        "draws": draws,
    }


def run_multiple_randomized_backtests(
    panels: Dict[BenchmarkId, pd.DataFrame],
    configs: Dict[BenchmarkId, BacktestConfig],
    *,
    n_draws: int = 60,
    min_window_days: int = 126,
    max_window_days: int = 252,
    seed: int = 42,
) -> Dict[str, Any]:
    """Execute Pillar 3 randomized asset-subset and contiguous-window walk-forward backtests."""
    eligible, excluded = _filter_eligible_panels(panels, min_window_days)
    if not eligible or int(n_draws) <= 0:
        return _empty_randomized_result(n_draws, int(n_draws), excluded)

    rng = np.random.default_rng(seed)
    elig_keys, bt, draws, n_excl = list(eligible.keys()), FixingBacktester(), [], 0
    for m in range(int(n_draws)):
        k_sub = int(rng.integers(1, len(elig_keys) + 1))
        subset = [elig_keys[i] for i in sorted(int(j) for j in rng.choice(len(elig_keys), size=k_sub, replace=False))]
        slices, win_len, s_dt, e_dt = _sample_draw_slices(
            eligible, subset, min_window_days, max(min_window_days, max_window_days), rng
        )
        valid_pairs: List[Tuple[BenchmarkId, Any, pd.DataFrame]] = []
        for b in subset:
            summ, det = bt.run_backtest_on_frame(slices[b], b, configs.get(b, BacktestConfig()))
            if summ.data_status != DataStatus.UNAVAILABLE and summ.n_observations > 0 and not det.empty:
                valid_pairs.append((b, summ, det))
        if not valid_pairs:
            n_excl += 1
            continue
        draws.append(_aggregate_draw_metrics(m, win_len, s_dt, e_dt, valid_pairs))

    if not draws:
        return _empty_randomized_result(n_draws, n_excl, excluded)
    return _summarize_randomized_draws(n_draws, n_excl, excluded, draws)


def _summarize_stress_slice(sub: pd.DataFrame) -> Dict[str, Any]:
    """Compute conditional accuracy, coverage, and net-PnL metrics for a subset of bars."""
    n = int(len(sub))
    if n == 0:
        return {
            "n_obs": 0, "mae_bps": 0.0, "rmse_bps": 0.0, "rw_mae_bps": 0.0,
            "rw_rmse_bps": 0.0, "rmse_skill_vs_rw": 0.0, "hit_ratio_pct": 0.0,
            "coverage_90_pct": 0.0, "net_pnl_bps": 0.0, "sharpe_ratio": 0.0,
        }
    err = sub["error_bps"].to_numpy(dtype=np.float64)
    rw_err = sub["rw_error_bps"].to_numpy(dtype=np.float64)
    rmse = float(np.sqrt(np.mean(err * err)))
    rw_rmse = float(np.sqrt(np.mean(rw_err * rw_err)))
    net = sub["net_pnl_bps"].to_numpy(dtype=np.float64)
    std_net = float(np.std(net, ddof=1)) if n >= 2 else 0.0
    return {
        "n_obs": n,
        "mae_bps": float(np.mean(np.abs(err))),
        "rmse_bps": rmse,
        "rw_mae_bps": float(np.mean(np.abs(rw_err))),
        "rw_rmse_bps": rw_rmse,
        "rmse_skill_vs_rw": float(1.0 - rmse / rw_rmse) if rw_rmse > 1e-12 else 0.0,
        "hit_ratio_pct": float(100.0 * sub["hit_direction"].mean()) if "hit_direction" in sub.columns else 0.0,
        "coverage_90_pct": float(100.0 * sub["in_90_ci"].mean()) if "in_90_ci" in sub.columns else 0.0,
        "net_pnl_bps": float(np.sum(net)),
        "sharpe_ratio": float((np.mean(net) / std_net) * math.sqrt(252.0)) if std_net > 1e-12 else 0.0,
    }


def _extract_causal_pit_context(
    detail_idx: pd.DatetimeIndex,
    raw_df: Optional[pd.DataFrame],
    benchmark_id: BenchmarkId,
) -> Tuple[pd.DataFrame, pd.Series]:
    """Compute strictly causal PIT features and HMM volatility regimes aligned to ``detail_idx``."""
    if raw_df is not None and not raw_df.empty and "fixing" in raw_df.columns:
        X_pit, _, _ = build_pit_feature_matrix(raw_df, benchmark_id)
        vol = X_pit["realized_vol_20d"]
        min_hist = min(60, max(10, len(vol) // 3)) if len(vol) < 90 else 60
        hmm_full = compute_causal_hmm_regimes(vol, min_history=min_hist, refit_step=21)
        aligned_x = X_pit.reindex(detail_idx)
        aligned_hmm = hmm_full.reindex(detail_idx).fillna("Normal")
        return aligned_x, aligned_hmm

    cal = _compute_calendar_features(detail_idx, benchmark_id)
    default_hmm = pd.Series("Normal", index=detail_idx, dtype=object)
    return cal, default_hmm


def _slice_calendar_subgroups(detail_df: pd.DataFrame, ctx: pd.DataFrame) -> Dict[str, Dict[str, Any]]:
    """Slice detail records across 7 deterministic calendar and turn subgroups."""
    def _flag(col: str, fallback: Optional[str] = None) -> pd.Series:
        if col in ctx.columns:
            s = pd.to_numeric(ctx[col], errors="coerce").fillna(0.0) > 0.5
        elif fallback and fallback in detail_df.columns:
            s = detail_df[fallback].astype(bool)
        else:
            s = pd.Series(False, index=detail_df.index)
        return s.reindex(detail_df.index).fillna(False)

    me = _flag("is_month_end_bday", "is_month_end")
    qe = _flag("is_quarter_end_bday", "is_quarter_end")
    ye = _flag("is_year_end_bday")
    post_me = _flag("is_post_month_end_reset")
    cb = _flag("is_cb_decision_day", "is_cb_decision_day")
    hol = _flag("is_holiday_turn")
    normal = ~(me | qe | ye | post_me | cb | hol)
    masks = {
        "Normal": normal,
        "Month-End": me,
        "Quarter-End": qe,
        "Year-End": ye,
        "Post-ME Reset": post_me,
        "CB Decision Day": cb,
        "Holiday Turn": hol,
    }
    return {label: _summarize_stress_slice(detail_df.loc[mask]) for label, mask in masks.items()}


def _slice_lers_corridor(
    detail_df: pd.DataFrame, ctx: pd.DataFrame, benchmark_id: BenchmarkId
) -> Dict[str, Dict[str, Any]]:
    """Slice HKD HIBOR performance across causal lagged LERS spot zone and AggBal buckets."""
    if benchmark_id not in (BenchmarkId.HIBOR_ON, BenchmarkId.HIBOR_1M):
        return {}
    if "spot_fx_pit" not in ctx.columns or "liquidity_metric_pit" not in ctx.columns:
        return {}
    spot = pd.to_numeric(ctx["spot_fx_pit"], errors="coerce").reindex(detail_df.index)
    agg_bal = pd.to_numeric(ctx["liquidity_metric_pit"], errors="coerce").reindex(detail_df.index)
    masks = {
        "Strong (<7.765)": spot < 7.765,
        "Interior": (spot >= 7.765) & (spot <= 7.835),
        "Weak (>7.835)": spot > 7.835,
        "AggBal < 60bn": agg_bal < 60.0,
        "AggBal >= 60bn": agg_bal >= 60.0,
    }
    return {label: _summarize_stress_slice(detail_df.loc[mask.fillna(False)]) for label, mask in masks.items()}


def _slice_macro_windows(detail_df: pd.DataFrame) -> Dict[str, Dict[str, Any]]:
    """Slice canonical macro windows covered by the backtest with >= 5 observations."""
    idx = detail_df.index
    out: Dict[str, Dict[str, Any]] = {}
    for label, start_s, end_s in _MACRO_WINDOWS:
        sub = detail_df.loc[(idx >= pd.Timestamp(start_s)) & (idx <= pd.Timestamp(end_s))]
        if len(sub) >= 5:
            out[label] = _summarize_stress_slice(sub)
    return out


def run_regime_and_scenario_stress(
    detail_df: pd.DataFrame,
    raw_df: pd.DataFrame,
    benchmark_id: BenchmarkId,
) -> Dict[str, Any]:
    """Slice OOS performance across causal HMM regimes, calendar turns, LERS, and macro windows."""
    if detail_df is None or detail_df.empty:
        return {
            "data_status": DataStatus.UNAVAILABLE.value,
            "hmm_regimes": {},
            "calendar_subgroups": {},
            "lers_corridor": {},
            "macro_windows": {},
        }
    det = _normalize_dt_frame(detail_df)
    ctx, hmm_labels = _extract_causal_pit_context(det.index, raw_df, benchmark_id)
    hmm_regimes = {
        reg: _summarize_stress_slice(det.loc[hmm_labels == reg])
        for reg in ("Low", "Normal", "Crisis")
    }
    return {
        "data_status": DataStatus.VALID.value,
        "hmm_regimes": hmm_regimes,
        "calendar_subgroups": _slice_calendar_subgroups(det, ctx),
        "lers_corridor": _slice_lers_corridor(det, ctx, benchmark_id),
        "macro_windows": _slice_macro_windows(det),
    }


def run_friction_stress_sweep(
    detail_df: pd.DataFrame,
    base_cost_bps: float,
    multipliers: Tuple[float, ...] = (0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 5.0),
    n_trials: int = 1,
) -> Dict[str, Any]:
    """Re-score backtest net PnL, Sharpe, and DSR across cost multipliers and solve break-even bps."""
    if detail_df is None or detail_df.empty:
        return {
            "data_status": DataStatus.UNAVAILABLE.value,
            "base_cost_bps": float(base_cost_bps),
            "sweep": [],
            "breakeven_cost_bps": None,
            "breakeven_multiplier": None,
        }
    gross = pd.to_numeric(detail_df["gross_pnl_bps"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
    pos_abs = np.abs(pd.to_numeric(detail_df["position"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64))
    n_trades = int(np.sum(pos_abs > 0.0))
    sweep: List[Dict[str, Any]] = []
    for mult in multipliers:
        c_bps = float(base_cost_bps) * float(mult)
        net = gross - (pos_abs * c_bps)
        std_n = float(np.std(net, ddof=1)) if len(net) >= 2 else 0.0
        sharpe = float((np.mean(net) / std_n) * math.sqrt(252.0)) if std_n > 1e-12 else 0.0
        dsr_res = deflated_sharpe_ratio(net, n_trials=max(1, int(n_trials)))
        cum = np.cumsum(net)
        peak = np.maximum(0.0, np.maximum.accumulate(cum))
        sweep.append({
            "multiplier": float(mult),
            "cost_bps": c_bps,
            "gross_pnl_bps": float(np.sum(gross)),
            "total_cost_bps": float(np.sum(pos_abs * c_bps)),
            "net_pnl_bps": float(np.sum(net)),
            "sharpe_ratio": sharpe,
            "dsr": float(dsr_res["dsr"]),
            "max_drawdown_bps": float(np.max(peak - cum)) if len(cum) > 0 else 0.0,
            "n_trades": n_trades,
        })

    sum_gross = float(np.sum(gross))
    sum_pos = float(np.sum(pos_abs))
    be_bps = (sum_gross / sum_pos) if (sum_gross > 0.0 and sum_pos > 1e-12) else None
    be_mult = (be_bps / float(base_cost_bps)) if (be_bps is not None and float(base_cost_bps) > 1e-12) else None
    return {
        "data_status": DataStatus.VALID.value,
        "base_cost_bps": float(base_cost_bps),
        "sweep": sweep,
        "breakeven_cost_bps": round(float(be_bps), 6) if be_bps is not None else None,
        "breakeven_multiplier": round(float(be_mult), 6) if be_mult is not None else None,
    }


def _gate_entry(value: Any, threshold: str, status: GateStatus, detail: str) -> Dict[str, Any]:
    """Format one promotion gate payload consistently."""
    return {"value": value, "threshold": threshold, "status": status.value, "detail": detail}


def _finite_or_none(val: Any) -> Optional[float]:
    """Convert scalar to finite float or None."""
    if val is None:
        return None
    try:
        out = float(val)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _build_data_integrity_gate(
    wf_res: NestedWFResult, is_curve_proxy: Optional[bool]
) -> Dict[str, Any]:
    """Hard-fail promotion on curve-proxy or non-VALID data status."""
    eff_proxy = (
        bool(is_curve_proxy)
        or bool(getattr(wf_res, "is_curve_proxy", False))
        or bool(wf_res.oos_summary is not None and getattr(wf_res.oos_summary, "is_curve_proxy", False))
    )
    if eff_proxy:
        return _gate_entry(
            "CURVE_PROXY_RESEARCH_ONLY",
            "VALID & non-proxy",
            GateStatus.FAIL,
            "CURVE_PROXY_RESEARCH_ONLY: proxy series blocked from promotion",
        )
    if wf_res.data_status != DataStatus.VALID:
        return _gate_entry(
            wf_res.data_status.value,
            "VALID & non-proxy",
            GateStatus.FAIL,
            f"DataStatus={wf_res.data_status.value} (requires VALID)",
        )
    return _gate_entry(
        wf_res.data_status.value,
        "VALID & non-proxy",
        GateStatus.PASS,
        "DataStatus=VALID, authentic benchmark series",
    )


def _build_rmse_skill_gate(
    wf_res: NestedWFResult, loss_boot: Optional[Dict[str, Any]]
) -> Dict[str, Any]:
    """Evaluate tightened RMSE skill gate requiring bootstrap or SPA statistical support."""
    skill = float(wf_res.oos_skill_vs_rw)
    boot_valid = isinstance(loss_boot, dict) and loss_boot.get("data_status") == DataStatus.VALID.value
    boot_p = _finite_or_none(loss_boot.get("prob_worse_than_bench")) if boot_valid else None
    spa_d = wf_res.spa_vs_rw if isinstance(wf_res.spa_vs_rw, dict) else {}
    spa_p = _finite_or_none(spa_d.get("p_value"))
    if wf_res.data_status != DataStatus.VALID or not math.isfinite(skill) or skill <= 0.0:
        st = GateStatus.FAIL
    elif boot_p is None and spa_p is None:
        st = GateStatus.PASS
    elif (boot_p is not None and boot_p < 0.10) or (spa_p is not None and spa_p < 0.05):
        st = GateStatus.PASS
    else:
        st = GateStatus.CAUTION
    parts = [f"RMSE skill={skill:.4f}"]
    if boot_p is not None:
        parts.append(f"boot_p_worse={boot_p:.3f}")
    if spa_p is not None:
        parts.append(f"spa_p={spa_p:.3f}")
    return _gate_entry(round(skill, 6), "> 0.0 & (boot_p<0.10 or SPA p<0.05)", st, ", ".join(parts))


def _build_stat_gates(
    wf_res: NestedWFResult,
    sens_res: Optional[Dict[str, Any]],
    loss_boot: Optional[Dict[str, Any]],
    min_obs: int,
    is_curve_proxy: Optional[bool] = None,
) -> Dict[str, Dict[str, Any]]:
    """Evaluate data integrity, sample size, RMSE skill, Clark-West, CSCV PBO, and plateau gates."""
    n_obs = int(wf_res.n_oos_observations)
    cw, lp = wf_res.cw_vs_rw or {}, wf_res.loss_pbo or {}
    plat = (sens_res or {}).get("skill_plateau", {}) if isinstance(sens_res, dict) else {}

    gates: Dict[str, Dict[str, Any]] = {
        "data_integrity": _build_data_integrity_gate(wf_res, is_curve_proxy),
        "sample_size": _gate_entry(
            n_obs, f">= {min_obs}",
            GateStatus.PASS if n_obs >= int(min_obs) else GateStatus.FAIL,
            f"OOS observations={n_obs}",
        ),
        "rmse_skill": _build_rmse_skill_gate(wf_res, loss_boot),
    }
    if "p_value_one_sided" not in cw or n_obs < 3:
        gates["clark_west"] = _gate_entry(None, "< 0.05", GateStatus.UNAVAILABLE, "Missing CW test")
    else:
        cw_p = float(cw["p_value_one_sided"])
        st = GateStatus.PASS if cw_p < 0.05 else (GateStatus.CAUTION if cw_p < 0.10 else GateStatus.FAIL)
        gates["clark_west"] = _gate_entry(round(cw_p, 6), "< 0.05", st, f"CW p={cw_p:.4f}")

    if not lp or lp.get("gate_status") == "UNAVAILABLE" or int(lp.get("n_combinations", 0)) == 0:
        gates["cscv_loss_pbo"] = _gate_entry(None, "< 0.25", GateStatus.UNAVAILABLE, "CSCV PBO unavailable")
    else:
        pbo = float(lp["pbo"])
        st = GateStatus.PASS if pbo < 0.25 else (GateStatus.CAUTION if pbo < 0.50 else GateStatus.FAIL)
        gates["cscv_loss_pbo"] = _gate_entry(round(pbo, 6), "< 0.25", st, f"CSCV loss PBO={pbo:.3f}")

    if not plat or plat.get("plateau_status") == "UNAVAILABLE":
        gates["plateau_stability"] = _gate_entry(None, ">= 0.50", GateStatus.UNAVAILABLE, "Plateau unavailable")
    else:
        ps = float(plat.get("plateau_score", 0.0))
        st = GateStatus.PASS if ps >= 0.50 else (GateStatus.CAUTION if ps >= 0.25 else GateStatus.FAIL)
        gates["plateau_stability"] = _gate_entry(round(ps, 6), ">= 0.50", st, f"Plateau score={ps:.3f}")
    return gates


def _build_christoffersen_gate(wf_res: NestedWFResult) -> Dict[str, Any]:
    """Evaluate Christoffersen 90% CI independence gate catching clustered turn-day misses."""
    chr_d = wf_res.christoffersen_90 if isinstance(wf_res.christoffersen_90, dict) else {}
    chr_p = _finite_or_none(chr_d.get("p_value_ind"))
    if chr_p is None or int(wf_res.n_oos_observations) < 3:
        return _gate_entry(None, "> 0.05", GateStatus.UNAVAILABLE, "Christoffersen independence unavailable")
    st = GateStatus.PASS if chr_p > 0.05 else (GateStatus.CAUTION if chr_p >= 0.01 else GateStatus.FAIL)
    return _gate_entry(round(chr_p, 6), "> 0.05", st, f"Christoffersen ind p={chr_p:.4f}")


def _build_coverage_and_random_gates(
    wf_res: NestedWFResult, rand_wf_res: Optional[Dict[str, Any]]
) -> Dict[str, Dict[str, Any]]:
    """Evaluate 90% conformal interval coverage, Christoffersen independence, and randomized WF gates."""
    gates: Dict[str, Dict[str, Any]] = {}
    n_obs = int(wf_res.n_oos_observations)
    if wf_res.oos_summary is None or n_obs == 0:
        gates["ci90_coverage"] = _gate_entry(None, "84..96% & Kupiec p>0.05", GateStatus.UNAVAILABLE, "No OOS summary")
    else:
        cov = float(wf_res.oos_summary.coverage_90_pct)
        kup_p = float((wf_res.kupiec_90 or {}).get("p_value", 0.0))
        st = GateStatus.PASS if (84.0 <= cov <= 96.0 and kup_p > 0.05) else (
            GateStatus.CAUTION if (80.0 <= cov <= 98.0) else GateStatus.FAIL
        )
        gates["ci90_coverage"] = _gate_entry(
            round(cov, 3), "84..96% & Kupiec p>0.05", st, f"cov90={cov:.1f}%, Kupiec p={kup_p:.3f}"
        )
    gates["christoffersen_ind"] = _build_christoffersen_gate(wf_res)

    if rand_wf_res is not None:
        if rand_wf_res.get("data_status") != DataStatus.VALID.value or int(rand_wf_res.get("n_draws_valid", 0)) == 0:
            gates["randomized_wf"] = _gate_entry(None, ">= 0.70", GateStatus.UNAVAILABLE, "Randomized WF unavailable")
        else:
            pct = float(rand_wf_res.get("pct_beats_rw", 0.0))
            st = GateStatus.PASS if pct >= 0.70 else (GateStatus.CAUTION if pct >= 0.50 else GateStatus.FAIL)
            gates["randomized_wf"] = _gate_entry(round(pct, 4), ">= 0.70", st, f"pct_beats_rw={pct:.2%}")
    return gates


def _build_trading_dsr_gate(wf_res: NestedWFResult) -> Dict[str, Any]:
    """Evaluate informational trading-overlay Deflated Sharpe Ratio gate."""
    dsr_d = wf_res.dsr or {}
    if "dsr" not in dsr_d or int(dsr_d.get("n_obs", 0)) < 3:
        return _gate_entry(None, ">= 0.95 (overlay)", GateStatus.UNAVAILABLE, "DSR unavailable")
    dsr_v = float(dsr_d["dsr"])
    st = GateStatus.PASS if dsr_v >= 0.95 else (GateStatus.CAUTION if dsr_v >= 0.50 else GateStatus.FAIL)
    return _gate_entry(round(dsr_v, 6), ">= 0.95 (overlay)", st, f"DSR={dsr_v:.3f}")


def _build_lead_lag_stability_gate(wf_res: NestedWFResult) -> Optional[Dict[str, Any]]:
    """Build informational cross-fold lead-lag leader survival audit entry (never blocks)."""
    stab = wf_res.lead_lag_stability if isinstance(wf_res.lead_lag_stability, dict) else {}
    n_folds = int(stab.get("n_folds", 0) or 0)
    if n_folds < 2:
        return None
    surv = [str(c) for c in (stab.get("surviving_leaders") or [])]
    thr = float(stab.get("survival_threshold", 0.60))
    detail = (
        f"{len(surv)} surviving across {n_folds} folds: {', '.join(surv)}"
        if surv
        else f"0 surviving cross-market leaders across {n_folds} folds (local-only)"
    )
    return _gate_entry(len(surv), f">= {thr:.0%} fold survival (info)", GateStatus.PASS, detail)


def evaluate_promotion_gates(
    wf_res: NestedWFResult,
    sens_res: Optional[Dict[str, Any]],
    loss_boot: Optional[Dict[str, Any]],
    stress_res: Optional[Dict[str, Any]],
    *,
    rand_wf_res: Optional[Dict[str, Any]] = None,
    min_obs: int = 120,
    is_curve_proxy: Optional[bool] = None,
) -> PromotionDecision:
    """Evaluate institutional promotion gates; core forecast & integrity gates govern approval."""
    gates = _build_stat_gates(wf_res, sens_res, loss_boot, min_obs, is_curve_proxy=is_curve_proxy)
    gates.update(_build_coverage_and_random_gates(wf_res, rand_wf_res))
    core_keys = list(gates.keys())
    gates["trading_dsr"] = _build_trading_dsr_gate(wf_res)
    ll_gate = _build_lead_lag_stability_gate(wf_res)
    if ll_gate is not None:
        gates["lead_lag_stability"] = ll_gate

    worst = max((GateStatus(gates[k]["status"]) for k in core_keys), key=lambda s: _GATE_SEVERITY[s])
    approved = all(gates[k]["status"] == GateStatus.PASS.value for k in core_keys)
    reasons = [
        f"{name}: {g['status']} ({g['detail']})"
        for name, g in gates.items()
        if g["status"] != GateStatus.PASS.value
    ]
    if isinstance(stress_res, dict) and stress_res.get("data_status") == DataStatus.UNAVAILABLE.value:
        reasons.append("stress_res: UNAVAILABLE")
    return PromotionDecision(
        benchmark_id=wf_res.benchmark_id,
        approved=approved,
        overall_status=worst,
        gates=gates,
        reasons=reasons,
    )
