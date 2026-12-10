"""
Nested Purged Walk-Forward Optimizer, Multiple-Testing Audit, and
2D Parameter Plateau Sensitivity for APAC Rates Fixing Predictor.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from src.backtest.optimization import _compute_param_stability
from src.backtest.validation import (
    PurgedWalkForwardCV,
    build_perturbation_grid,
    compute_plateau_score,
    deflated_sharpe_ratio,
    probabilistic_sharpe_ratio,
    probability_of_backtest_overfitting,
)
from src.data.access.types import DataStatus
from src.pricing.rates.fixing_predictor.backtester import (
    BacktestConfig,
    BacktestSummaryMetrics,
    FixingBacktester,
    _aggregate_summary,
    _fit_stage1_stage2,
    _resolve_panel_status,
    _winkler_90_bps,
)
from src.pricing.rates.fixing_predictor.features import build_pit_feature_matrix
from src.pricing.rates.fixing_predictor.lead_lag_screener import (
    LeadLagScreenResult,
    screen_cross_market_leaders,
    summarize_fold_lead_lag_stability,
)
from src.pricing.rates.fixing_predictor.statistics import (
    christoffersen_independence_test,
    clark_west_test,
    cscv_loss_pbo,
    diebold_mariano_hac,
    hansen_spa_bootstrap,
    kupiec_pof_test,
)
from src.pricing.rates.fixing_predictor.types import BENCHMARK_SPECS, BenchmarkId

logger = logging.getLogger(__name__)

DEFAULT_THRESHOLD_GRID: Tuple[float, ...] = (0.75, 1.5, 2.5, 4.0)
_VALID_OBJECTIVES = frozenset({"rmse", "mae", "winkler_90", "sharpe", "pnl"})
_INT_MODEL_PARAMS = {"max_depth", "min_child_samples", "n_estimators", "train_window", "n_splits", "purge_gap"}
_MODEL_PARAM_DEFAULTS: Dict[str, float] = {
    "max_depth": 2,
    "min_child_samples": 20,
    "reg_lambda": 5.0,
    "n_estimators": 60,
    "learning_rate": 0.04,
    "alpha": 1.0,
}


def _hibor_1m_term_configs(base_kw: Dict[str, Any]) -> List[BacktestConfig]:
    """Build term-curve Stage 1 configs tailored to 1M HIBOR (avoiding ON mean-reversion bias)."""
    cfgs: List[BacktestConfig] = [
        BacktestConfig(anchor_mode="term_curve_ecm", anchor_halflife=hl, model_family=fam, **base_kw)
        for hl, fam in ((60.0, "ridge_ecm"), (120.0, "ridge_ecm"), (120.0, "huber"))
    ]
    for a_alpha in (50.0, 200.0, 500.0):
        cfgs.append(BacktestConfig(
            anchor_mode="term_curve_ecm", anchor_halflife=180.0, anchor_alpha=a_alpha,
            model_family="zero", **base_kw,
        ))
    for a_alpha, min_child in ((100.0, 35), (500.0, 20), (500.0, 35)):
        mp = {
            "max_depth": 2, "min_child_samples": min_child, "reg_lambda": 20.0,
            "learning_rate": 0.03, "n_estimators": 60,
        }
        cfgs.append(BacktestConfig(
            anchor_mode="term_curve_ecm", anchor_halflife=180.0, anchor_alpha=a_alpha,
            model_family="lgbm_huber_shallow", model_params=mp, **base_kw,
        ))
    return cfgs


def build_default_search_grid(benchmark_id: BenchmarkId) -> List[BacktestConfig]:
    """Build compact (~27-30 config) regularized v2 search grid for a benchmark."""
    spec = BENCHMARK_SPECS[benchmark_id]
    base_kw: Dict[str, Any] = {"purge_gap": spec.default_purge_gap, "cost_bps": spec.default_spread_cost_bps}
    grid: List[BacktestConfig] = [
        BacktestConfig(anchor_mode="fixed_prior", model_family="zero", **base_kw),
        BacktestConfig(anchor_mode="fixed_prior", model_family="ridge_ecm", **base_kw),
    ]
    for hl in (60.0, 120.0):
        grid.append(BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=hl, model_family="zero", **base_kw))
    for hl in (60.0, 120.0, 252.0):
        grid.append(BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=hl, model_family="ridge_ecm", **base_kw))
    for fam in ("huber", "elastic_net", "turn_regime_hybrid"):
        for hl in (60.0, 120.0):
            grid.append(BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=hl, model_family=fam, **base_kw))
    grid.append(BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=120.0, model_family="stacking_blend", **base_kw))
    for hl in (60.0, 120.0):
        grid.append(BacktestConfig(anchor_mode="rls_tvp", anchor_halflife=hl, model_family="ridge_ecm", **base_kw))
    grid.append(BacktestConfig(anchor_mode="rls_tvp", anchor_halflife=120.0, model_family="huber", **base_kw))
    for hl in (60.0, 120.0):
        grid.append(BacktestConfig(anchor_mode="kalman_tvp", anchor_halflife=hl, model_family="ridge_ecm", **base_kw))
    for fam in ("zero", "huber", "turn_regime_hybrid"):
        grid.append(BacktestConfig(anchor_mode="kalman_tvp", anchor_halflife=120.0, model_family=fam, **base_kw))
    if benchmark_id == BenchmarkId.HIBOR_1M:
        grid.extend(_hibor_1m_term_configs(base_kw))
    for min_child in (20, 35):
        for reg_lam in (10.0, 20.0):
            mp = {"max_depth": 2, "min_child_samples": min_child, "reg_lambda": reg_lam,
                  "learning_rate": 0.03, "n_estimators": 60}
            grid.append(BacktestConfig(
                anchor_mode="ewls_ecm", anchor_halflife=120.0, model_family="lgbm_huber_shallow",
                model_params=mp, **base_kw,
            ))
    mp_mono = {"max_depth": 2, "min_child_samples": 25, "reg_lambda": 10.0, "learning_rate": 0.04, "n_estimators": 60}
    grid.append(BacktestConfig(
        anchor_mode="ewls_ecm", anchor_halflife=120.0, model_family="lgbm_monotonic",
        model_params=mp_mono, **base_kw,
    ))
    return grid


DEFAULT_SEARCH_GRID: Tuple[BacktestConfig, ...] = tuple(build_default_search_grid(BenchmarkId.HIBOR_ON))


class NestedWFResult(BaseModel):
    """Complete output of nested walk-forward optimization and multiple-testing audit."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    benchmark_id: BenchmarkId
    data_status: DataStatus = DataStatus.VALID
    is_curve_proxy: bool = False
    warnings: List[str] = Field(default_factory=list)
    n_trials: int = 0
    total_trading_trials: int = 0
    n_outer_folds: int = 0
    n_oos_observations: int = 0
    objective: str = "rmse"
    oos_summary: Optional[BacktestSummaryMetrics] = None
    detail_df: pd.DataFrame = Field(default_factory=pd.DataFrame)
    is_skill_vs_rw: float = 0.0
    oos_skill_vs_rw: float = 0.0
    is_to_oos_retention: float = 0.0
    dm_vs_rw: Dict[str, float] = Field(default_factory=dict)
    cw_vs_rw: Dict[str, float] = Field(default_factory=dict)
    dm_vs_ar1: Dict[str, float] = Field(default_factory=dict)
    cw_vs_ar1: Dict[str, float] = Field(default_factory=dict)
    spa_vs_rw: Dict[str, Any] = Field(default_factory=dict)
    loss_pbo: Dict[str, Any] = Field(default_factory=dict)
    sharpe_pbo: Dict[str, Any] = Field(default_factory=dict)
    psr: Dict[str, float] = Field(default_factory=dict)
    dsr: Dict[str, Any] = Field(default_factory=dict)
    kupiec_90: Dict[str, float] = Field(default_factory=dict)
    christoffersen_90: Dict[str, float] = Field(default_factory=dict)
    winkler_90_bps: float = 0.0
    pinball_90_bps: float = 0.0
    param_stability: Dict[str, Any] = Field(default_factory=dict)
    lead_lag_stability: Dict[str, Any] = Field(default_factory=dict)
    fold_winners: List[Dict[str, Any]] = Field(default_factory=list)
    candidate_leaderboard: pd.DataFrame = Field(default_factory=pd.DataFrame)
    recommended_config: Optional[BacktestConfig] = None


def _unavailable_nested_result(
    benchmark_id: BenchmarkId,
    n_trials: int,
    objective: str,
    msg: str,
    *,
    is_curve_proxy: bool = False,
) -> NestedWFResult:
    """Build explicit UNAVAILABLE container when history is insufficient."""
    return NestedWFResult(
        benchmark_id=benchmark_id,
        data_status=DataStatus.UNAVAILABLE,
        is_curve_proxy=bool(is_curve_proxy),
        warnings=[msg],
        n_trials=int(n_trials),
        total_trading_trials=int(n_trials),
        objective=objective,
    )


def _score_records(records: List[Dict[str, Any]]) -> Dict[str, float]:
    """Compute scalar evaluation metrics over a list of bar audit dictionaries."""
    if not records:
        return {"rmse_bps": 0.0, "rmse_rw_bps": 0.0, "rmse_skill_vs_rw": 0.0, "mae_bps": 0.0,
                "winkler_90_bps": 0.0, "net_pnl_bps": 0.0, "sharpe_ratio": 0.0}
    err = np.array([r["error_bps"] for r in records], dtype=np.float64)
    rw_err = np.array([r["rw_error_bps"] for r in records], dtype=np.float64)
    net = np.array([r["net_pnl_bps"] for r in records], dtype=np.float64)
    y_true = np.array([r["actual_fixing"] for r in records], dtype=np.float64)
    lo90 = np.array([r["ci_90_lower"] for r in records], dtype=np.float64)
    hi90 = np.array([r["ci_90_upper"] for r in records], dtype=np.float64)
    rmse = float(np.sqrt(np.mean(err ** 2)))
    rmse_rw = float(np.sqrt(np.mean(rw_err ** 2)))
    std_net = float(np.std(net, ddof=1)) if len(net) >= 2 else 0.0
    sharpe = float((np.mean(net) / std_net) * math.sqrt(252.0)) if std_net > 1e-12 else 0.0
    return {
        "rmse_bps": rmse,
        "rmse_rw_bps": rmse_rw,
        "rmse_skill_vs_rw": float(1.0 - rmse / rmse_rw) if rmse_rw > 1e-12 else 0.0,
        "mae_bps": float(np.mean(np.abs(err))),
        "winkler_90_bps": _winkler_90_bps(y_true, lo90, hi90),
        "net_pnl_bps": float(np.sum(net)),
        "sharpe_ratio": sharpe,
    }


def _select_objective_idx(scores: List[Dict[str, float]], objective: str) -> int:
    """Pick winning candidate index according to ``objective``."""
    obj = objective.lower()
    if obj not in _VALID_OBJECTIVES:
        raise ValueError(f"Unsupported objective {objective!r}; expected one of {sorted(_VALID_OBJECTIVES)}")
    if obj == "rmse":
        return int(np.argmin([s["rmse_bps"] for s in scores]))
    if obj == "mae":
        return int(np.argmin([s["mae_bps"] for s in scores]))
    if obj == "winkler_90":
        return int(np.argmin([s["winkler_90_bps"] for s in scores]))
    if obj == "sharpe":
        return int(np.argmax([s["sharpe_ratio"] for s in scores]))
    return int(np.argmax([s["net_pnl_bps"] for s in scores]))


def _tune_threshold_on_records(
    records: List[Dict[str, Any]],
    threshold_grid: Sequence[float],
    cost_bps: float,
    trade_benchmark: str = "prior_fixing",
) -> float:
    """Select trade threshold maximizing inner OOS Sharpe without altering forecasts."""
    best_thr = float(threshold_grid[0])
    best_key = (-1e18, -1e18)
    for thr in threshold_grid:
        pnls: List[float] = []
        for r in records:
            pos = 1 if r["signal_bps"] > thr else (-1 if r["signal_bps"] < -thr else 0)
            cip_val = r.get("b2_cip")
            use_cip = trade_benchmark == "cip_implied" and cip_val is not None and np.isfinite(float(cip_val))
            ref_rate = float(cip_val) if use_cip else float(r["prior_fixing"])
            gross = float(pos * (r["actual_fixing"] - ref_rate) * 100.0) if pos != 0 else 0.0
            pnls.append(gross - (float(cost_bps) if pos != 0 else 0.0))
        arr = np.asarray(pnls, dtype=np.float64)
        std_v = float(np.std(arr, ddof=1)) if len(arr) >= 2 else 0.0
        sharpe = float((np.mean(arr) / std_v) * math.sqrt(252.0)) if std_v > 1e-12 else 0.0
        key = (sharpe, float(np.sum(arr)))
        if key > best_key:
            best_key = key
            best_thr = float(thr)
    return best_thr


def _config_to_flat_dict(cfg: BacktestConfig) -> Dict[str, Any]:
    """Flatten BacktestConfig into a hashable dict for parameter-stability tracking."""
    flat: Dict[str, Any] = {
        "anchor_mode": cfg.anchor_mode,
        "anchor_halflife": float(cfg.anchor_halflife),
        "anchor_alpha": float(cfg.anchor_alpha),
        "model_family": cfg.model_family,
        "trade_threshold_bps": float(cfg.trade_threshold_bps),
    }
    for k, v in sorted(cfg.model_params.items()):
        flat[f"mp_{k}"] = v
    return flat


def _eval_inner_fold_candidates(
    bt: FixingBacktester,
    benchmark_id: BenchmarkId,
    configs: Sequence[BacktestConfig],
    inner_cv_args: Tuple[int, int, str],
    eff_cost_bps: float,
    pit_train: Tuple[pd.DataFrame, pd.Series, pd.Series],
    objective: str,
    threshold_grid: Optional[Sequence[float]],
) -> Tuple[int, List[Dict[str, float]], Optional[float]]:
    """Evaluate all candidates strictly inside outer training fold via inner purged CV."""
    inner_splits, eff_purge, cv_mode = inner_cv_args
    X_tr, y_tr, p_tr = pit_train
    in_split = PurgedWalkForwardCV(
        n_splits=inner_splits, purge_gap=eff_purge, embargo_pct=0.02, mode=cv_mode
    )
    splits = in_split.split(len(X_tr))
    embargo_n = in_split.embargo_size(len(X_tr))
    inner_records_by_cand: List[List[Dict[str, Any]]] = []
    scores: List[Dict[str, float]] = []
    for cfg in configs:
        recs: List[Dict[str, Any]] = []
        for f_i, (in_tr, in_te) in enumerate(splits, start=1):
            fold_recs, _ = bt._run_fold(
                f_i, in_tr, in_te, benchmark_id, cfg, eff_purge, embargo_n, eff_cost_bps, pit_train
            )
            recs.extend(fold_recs)
        inner_records_by_cand.append(recs)
        scores.append(_score_records(recs))
    best_idx = _select_objective_idx(scores, objective)
    tuned_thr = (
        _tune_threshold_on_records(
            inner_records_by_cand[best_idx],
            threshold_grid,
            eff_cost_bps,
            configs[best_idx].trade_benchmark,
        )
        if threshold_grid
        else None
    )
    return best_idx, scores, tuned_thr


def _eval_outer_fold_all(
    bt: FixingBacktester,
    fold_num: int,
    split_pair: Tuple[np.ndarray, np.ndarray],
    benchmark_id: BenchmarkId,
    configs: Sequence[BacktestConfig],
    best_idx: int,
    tuned_thr: Optional[float],
    eff_purge: int,
    embargo_n: int,
    eff_cost_bps: float,
    pit_full: Tuple[pd.DataFrame, pd.Series, pd.Series],
) -> Tuple[List[List[Dict[str, Any]]], List[Dict[str, Any]], Dict[str, Any], BacktestConfig]:
    """Run all candidate configs on one outer test fold to assemble honest PBO/SPA matrices."""
    train_idx, test_idx = split_pair
    cand_fold_recs: List[List[Dict[str, Any]]] = []
    win_recs: List[Dict[str, Any]] = []
    win_metric: Dict[str, Any] = {}
    eff_best_cfg = configs[best_idx]
    for c_idx, cfg in enumerate(configs):
        recs, f_met = bt._run_fold(
            fold_num, train_idx, test_idx, benchmark_id, cfg, eff_purge, embargo_n, eff_cost_bps, pit_full
        )
        cand_fold_recs.append(recs)
        if c_idx == best_idx:
            if tuned_thr is not None:
                eff_best_cfg = cfg.model_copy(update={"trade_threshold_bps": float(tuned_thr)})
                win_recs, win_metric = bt._run_fold(
                    fold_num, train_idx, test_idx, benchmark_id, eff_best_cfg,
                    eff_purge, embargo_n, eff_cost_bps, pit_full,
                )
            else:
                win_recs, win_metric = recs, f_met
    return cand_fold_recs, win_recs, win_metric, eff_best_cfg


def _build_leaderboard(
    configs: Sequence[BacktestConfig], per_cand_records: List[List[Dict[str, Any]]]
) -> pd.DataFrame:
    """Assemble per-candidate OOS performance leaderboard across outer folds."""
    rows: List[Dict[str, Any]] = []
    for idx, (cfg, recs) in enumerate(zip(configs, per_cand_records)):
        sc = _score_records(recs)
        rows.append({
            "trial_idx": idx,
            "anchor_mode": cfg.anchor_mode,
            "anchor_halflife": float(cfg.anchor_halflife),
            "model_family": cfg.model_family,
            "model_params": dict(cfg.model_params),
            "oos_rmse_bps": sc["rmse_bps"],
            "oos_rmse_skill_vs_rw": sc["rmse_skill_vs_rw"],
            "oos_mae_bps": sc["mae_bps"],
            "oos_winkler_90_bps": sc["winkler_90_bps"],
            "oos_net_pnl_bps": sc["net_pnl_bps"],
            "oos_sharpe_ratio": sc["sharpe_ratio"],
        })
    return pd.DataFrame(rows).sort_values("oos_rmse_bps", ascending=True).reset_index(drop=True)


def _pick_recommended_config(
    fold_winners: List[Dict[str, Any]], fold_configs: List[BacktestConfig]
) -> BacktestConfig:
    """Pick the most frequently selected outer-fold config (tie-break latest fold)."""
    counts: Dict[int, int] = {}
    for fw in fold_winners:
        idx = int(fw["best_idx"])
        counts[idx] = counts.get(idx, 0) + 1
    best_i = max(range(len(fold_winners)), key=lambda pos: (counts[int(fold_winners[pos]["best_idx"])], pos))
    return fold_configs[best_i]


def _compute_inference_suite(
    detail_df: pd.DataFrame,
    loss_mat: np.ndarray,
    pnl_mat: np.ndarray,
    benchmark_id: BenchmarkId,
    total_trading_trials: int,
    seed: int,
) -> Dict[str, Any]:
    """Compute DM/CW/SPA/CSCV/PSR/DSR/Kupiec/Christoffersen audit metrics."""
    err_model = detail_df["error_bps"].to_numpy(dtype=np.float64)
    err_rw = detail_df["rw_error_bps"].to_numpy(dtype=np.float64)
    err_ar1 = (detail_df["b3_ar1"] - detail_df["actual_fixing"]).to_numpy(dtype=np.float64) * 100.0
    actual = detail_df["actual_fixing"].to_numpy(dtype=np.float64)
    pred = detail_df["predicted_fixing"].to_numpy(dtype=np.float64)
    horizon = 22 if benchmark_id == BenchmarkId.HIBOR_1M else 1
    net_pnl = detail_df["net_pnl_bps"].to_numpy(dtype=np.float64)
    hits_90 = detail_df["in_90_ci"].to_numpy(dtype=int)
    return {
        "dm_vs_rw": diebold_mariano_hac(err_model, err_rw, horizon=horizon),
        "cw_vs_rw": clark_west_test(actual, pred, detail_df["b0_rw"].to_numpy(dtype=np.float64), horizon=horizon),
        "dm_vs_ar1": diebold_mariano_hac(err_model, err_ar1, horizon=horizon),
        "cw_vs_ar1": clark_west_test(actual, pred, detail_df["b3_ar1"].to_numpy(dtype=np.float64), horizon=horizon),
        "spa_vs_rw": hansen_spa_bootstrap(loss_mat, err_rw ** 2, n_bootstrap=300, horizon=horizon, seed=seed),
        "loss_pbo": cscv_loss_pbo(loss_mat),
        "sharpe_pbo": probability_of_backtest_overfitting(pnl_mat),
        "psr": probabilistic_sharpe_ratio(net_pnl),
        "dsr": deflated_sharpe_ratio(net_pnl, n_trials=total_trading_trials),
        "kupiec_90": kupiec_pof_test(hits_90, 0.90),
        "christoffersen_90": christoffersen_independence_test(hits_90, 0.90),
    }


def _assemble_nested_result(
    benchmark_id: BenchmarkId,
    objective: str,
    configs: Sequence[BacktestConfig],
    threshold_grid: Optional[Sequence[float]],
    eff_purge: int,
    eff_cost_bps: float,
    winner_records: List[Dict[str, Any]],
    winner_fold_metrics: List[Dict[str, Any]],
    fold_winners: List[Dict[str, Any]],
    fold_configs: List[BacktestConfig],
    per_cand_records: List[List[Dict[str, Any]]],
    seed: int,
    *,
    is_curve_proxy: bool = False,
    data_status: DataStatus = DataStatus.VALID,
    lead_lag_stability: Optional[Dict[str, Any]] = None,
) -> NestedWFResult:
    """Compute all econometric inference tests, PBO/SPA/DSR, and package NestedWFResult."""
    order = np.argsort(pd.to_datetime([r["date"] for r in winner_records]).to_numpy(), kind="mergesort")
    detail_df = pd.DataFrame(winner_records).iloc[order].set_index("date")
    rec_cfg = _pick_recommended_config(fold_winners, fold_configs)
    oos_summary = _aggregate_summary(
        benchmark_id, rec_cfg, eff_purge, eff_cost_bps, detail_df, winner_fold_metrics,
        is_curve_proxy=is_curve_proxy, data_status=data_status,
    )
    n_trials = len(configs)
    total_trading_trials = n_trials * len(threshold_grid) if threshold_grid else n_trials
    loss_mat = np.column_stack(
        [np.array([r["error_bps"] ** 2 for r in recs], dtype=np.float64)[order] for recs in per_cand_records]
    )
    pnl_mat = np.column_stack(
        [np.array([r["net_pnl_bps"] for r in recs], dtype=np.float64)[order] for recs in per_cand_records]
    )
    inf = _compute_inference_suite(detail_df, loss_mat, pnl_mat, benchmark_id, total_trading_trials, seed)
    is_skill = float(np.mean([fw["inner_skill_vs_rw"] for fw in fold_winners]))
    oos_skill = float(oos_summary.rmse_skill_vs_rw)
    retention = (oos_skill / is_skill) if is_skill > 1e-6 else (1.0 if oos_skill >= 0.0 else 0.0)
    return NestedWFResult(
        benchmark_id=benchmark_id, data_status=data_status, is_curve_proxy=bool(is_curve_proxy),
        n_trials=n_trials, total_trading_trials=total_trading_trials,
        n_outer_folds=len(fold_winners), n_oos_observations=len(detail_df),
        objective=objective, oos_summary=oos_summary, detail_df=detail_df,
        is_skill_vs_rw=is_skill, oos_skill_vs_rw=oos_skill, is_to_oos_retention=float(retention),
        winkler_90_bps=float(oos_summary.winkler_90_bps), pinball_90_bps=float(oos_summary.pinball_90_bps),
        param_stability=_compute_param_stability(fold_winners), lead_lag_stability=lead_lag_stability or {},
        fold_winners=fold_winners, candidate_leaderboard=_build_leaderboard(configs, per_cand_records),
        recommended_config=rec_cfg, **inf,
    )


def _prepare_nested_cv_inputs(
    df: pd.DataFrame,
    benchmark_id: BenchmarkId,
    outer_splits: int,
    inner_splits: int,
    cv_mode: str,
    train_window: Optional[int],
    eff_purge: int,
) -> Tuple[Optional[Tuple[pd.DataFrame, pd.Series, pd.Series]], Optional[List[Tuple[np.ndarray, np.ndarray]]], int, Optional[str]]:
    """Build PIT matrix and validate outer and inner purged CV splits."""
    if df is None or df.empty:
        return None, None, 0, "Input DataFrame is empty."
    X_pit, y_fix, p_fix = build_pit_feature_matrix(df, benchmark_id)
    mask = y_fix.notna() & np.isfinite(y_fix.to_numpy(dtype=np.float64))
    X_pit, y_fix, p_fix = X_pit.loc[mask], y_fix.loc[mask], p_fix.loc[mask]
    outer_cv = PurgedWalkForwardCV(
        n_splits=outer_splits, purge_gap=eff_purge, embargo_pct=0.02,
        mode=cv_mode, train_window=train_window,
    )
    in_cv = PurgedWalkForwardCV(n_splits=inner_splits, purge_gap=eff_purge, embargo_pct=0.02, mode=cv_mode)
    try:
        splits = outer_cv.split(len(X_pit))
        for tr, te in splits:
            if len(tr) < 12 or len(te) == 0:
                raise ValueError("Outer fold too small.")
            in_splits = in_cv.split(len(tr))
            if any(len(i_tr) < 3 or len(i_te) == 0 for i_tr, i_te in in_splits):
                raise ValueError("Inner fold training window too short (<3 rows).")
    except ValueError as exc:
        return None, None, 0, f"Insufficient observations ({len(X_pit)}) for nested CV: {exc}"
    return (X_pit, y_fix, p_fix), splits, outer_cv.embargo_size(len(X_pit)), None


def _make_fold_winner_entry(
    fold_num: int,
    best_idx: int,
    eff_cfg: BacktestConfig,
    in_scores: List[Dict[str, float]],
    w_met: Dict[str, Any],
) -> Dict[str, Any]:
    """Build per-outer-fold winner summary dictionary."""
    return {
        "fold": fold_num, "best_idx": best_idx, "best_params": _config_to_flat_dict(eff_cfg),
        "inner_rmse_bps": in_scores[best_idx]["rmse_bps"],
        "inner_skill_vs_rw": in_scores[best_idx]["rmse_skill_vs_rw"],
        "outer_rmse_bps": w_met["rmse_bps"], "outer_skill_vs_rw": w_met["rmse_skill_vs_rw"],
    }


def _normalize_candidate_configs(
    benchmark_id: BenchmarkId,
    candidate_configs: Optional[Sequence[BacktestConfig]],
    cv_mode: str,
    train_window: Optional[int],
    cost_bps: Optional[float],
    lead_lag_screen: bool = False,
) -> List[BacktestConfig]:
    """Copy candidate configs applying caller cv_mode, train_window, cost_bps, and lead_lag_screen."""
    raw = list(candidate_configs) if candidate_configs is not None else build_default_search_grid(benchmark_id)
    updates: Dict[str, Any] = {"cv_mode": cv_mode, "train_window": train_window}
    if cost_bps is not None:
        if float(cost_bps) < 0.0:
            raise ValueError(f"cost_bps must be >= 0, got {cost_bps}")
        updates["cost_bps"] = float(cost_bps)
    if lead_lag_screen:
        updates["lead_lag_screen"] = True
    return [cfg.model_copy(update=updates) for cfg in raw]


def _collect_fold_lead_lag_screen(
    benchmark_id: BenchmarkId,
    eff_cfg: BacktestConfig,
    X_tr: pd.DataFrame,
    y_tr: pd.Series,
) -> LeadLagScreenResult:
    """Fit outer-fold winner strictly on train_idx with lead_lag_screen=True and return screen result."""
    screen_cfg = eff_cfg.model_copy(update={"lead_lag_screen": True})
    _, stage2 = _fit_stage1_stage2(benchmark_id, screen_cfg, X_tr, y_tr)
    if stage2.last_screen_result_ is not None:
        return stage2.last_screen_result_
    fdr_alpha = float(eff_cfg.model_params.get("lead_lag_fdr_alpha", 0.10))
    return screen_cross_market_leaders(X_tr, y_tr, fdr_alpha=fdr_alpha)


def _run_outer_cv_folds(
    benchmark_id: BenchmarkId,
    configs: Sequence[BacktestConfig],
    pit_data: Tuple[pd.DataFrame, pd.Series, pd.Series],
    splits: List[Tuple[np.ndarray, np.ndarray]],
    cv_params: Tuple[int, int, int, str, float],
    objective: str,
    threshold_grid: Optional[Sequence[float]],
    lead_lag_screen: bool,
) -> Tuple[List[List[Dict[str, Any]]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[BacktestConfig], List[LeadLagScreenResult]]:
    """Execute inner+outer purged CV loop across all outer folds."""
    inner_splits, eff_purge, embargo_n, cv_mode, eff_cost_bps = cv_params
    bt, (X_pit, y_fix, p_fix) = FixingBacktester(), pit_data
    per_cand_records: List[List[Dict[str, Any]]] = [[] for _ in configs]
    winner_records, winner_fold_metrics, fold_winners, fold_configs = [], [], [], []
    fold_screens: List[LeadLagScreenResult] = []
    for f_num, (tr_idx, te_idx) in enumerate(splits, start=1):
        pit_tr = (X_pit.iloc[tr_idx], y_fix.iloc[tr_idx], p_fix.iloc[tr_idx])
        best_idx, in_scores, tuned_thr = _eval_inner_fold_candidates(
            bt, benchmark_id, configs, (inner_splits, eff_purge, cv_mode), eff_cost_bps, pit_tr, objective, threshold_grid,
        )
        c_recs, w_recs, w_met, eff_cfg = _eval_outer_fold_all(
            bt, f_num, (tr_idx, te_idx), benchmark_id, configs, best_idx, tuned_thr, eff_purge, embargo_n, eff_cost_bps, pit_data,
        )
        for c_i, recs in enumerate(c_recs):
            per_cand_records[c_i].extend(recs)
        winner_records.extend(w_recs)
        winner_fold_metrics.append(w_met)
        fold_configs.append(eff_cfg)
        fold_winners.append(_make_fold_winner_entry(f_num, best_idx, eff_cfg, in_scores, w_met))
        if lead_lag_screen:
            fold_screens.append(_collect_fold_lead_lag_screen(benchmark_id, eff_cfg, pit_tr[0], pit_tr[1]))
    return per_cand_records, winner_records, winner_fold_metrics, fold_winners, fold_configs, fold_screens


def run_nested_walk_forward_optimization(
    df: pd.DataFrame,
    benchmark_id: BenchmarkId,
    *,
    outer_splits: int = 5,
    inner_splits: int = 3,
    cv_mode: str = "expanding",
    train_window: Optional[int] = None,
    objective: str = "rmse",
    candidate_configs: Optional[Sequence[BacktestConfig]] = None,
    threshold_grid: Optional[Sequence[float]] = None,
    cost_bps: Optional[float] = None,
    lead_lag_screen: bool = False,
    is_curve_proxy: bool = False,
    panel_status: Optional[DataStatus] = None,
    seed: int = 42,
) -> NestedWFResult:
    """Run leakage-free nested purged walk-forward optimization and multiple-testing audit."""
    if objective.lower() not in _VALID_OBJECTIVES:
        raise ValueError(f"Unsupported objective {objective!r}; expected one of {sorted(_VALID_OBJECTIVES)}")
    eff_proxy = bool(is_curve_proxy or (df is not None and bool(df.attrs.get("is_curve_proxy", False))))
    eff_status = _resolve_panel_status(df, panel_status, eff_proxy)
    spec = BENCHMARK_SPECS[benchmark_id]
    configs = _normalize_candidate_configs(
        benchmark_id, candidate_configs, cv_mode, train_window, cost_bps, lead_lag_screen=lead_lag_screen
    )
    if not configs:
        return _unavailable_nested_result(benchmark_id, 0, objective, "Empty candidate_configs grid.", is_curve_proxy=eff_proxy)
    eff_purge = int(spec.default_purge_gap)
    eff_cost_bps = float(cost_bps if cost_bps is not None else spec.default_spread_cost_bps)
    pit_data, splits, embargo_n, err_msg = _prepare_nested_cv_inputs(
        df, benchmark_id, outer_splits, inner_splits, cv_mode, train_window, eff_purge
    )
    if err_msg is not None or pit_data is None or splits is None:
        return _unavailable_nested_result(
            benchmark_id, len(configs), objective, err_msg or "Unavailable.", is_curve_proxy=eff_proxy
        )
    per_cand_records, winner_records, winner_fold_metrics, fold_winners, fold_configs, fold_screens = _run_outer_cv_folds(
        benchmark_id, configs, pit_data, splits,
        (inner_splits, eff_purge, embargo_n, cv_mode, eff_cost_bps),
        objective, threshold_grid, lead_lag_screen,
    )
    ll_stability = summarize_fold_lead_lag_stability(fold_screens, survival_threshold=0.60) if fold_screens else {}
    return _assemble_nested_result(
        benchmark_id, objective, configs, threshold_grid, eff_purge, eff_cost_bps,
        winner_records, winner_fold_metrics, fold_winners, fold_configs, per_cand_records, seed,
        is_curve_proxy=eff_proxy, data_status=eff_status, lead_lag_stability=ll_stability,
    )


def select_forecast_sensitivity_axes(cfg: BacktestConfig) -> Tuple[str, str]:
    """Select forecast-varying 2D sensitivity parameter axes for ``cfg``.

    Note: when ``anchor_mode == 'fixed_prior'`` and ``model_family`` is ``'zero'`` or
    ``'stacking_blend'``, returns ``('anchor_halflife', 'anchor_alpha')`` as a safe fallback.
    """
    if cfg.anchor_mode != "fixed_prior":
        return ("anchor_halflife", "anchor_alpha")
    if cfg.model_family in ("lgbm_monotonic", "lgbm_quantile", "lgbm_huber_shallow"):
        return ("reg_lambda", "min_child_samples")
    if cfg.model_family in ("ridge_ecm", "huber", "elastic_net", "turn_regime_hybrid"):
        return ("alpha", "anchor_alpha")
    return ("anchor_halflife", "anchor_alpha")


def build_fast_sensitivity_kwargs(
    base_config: BacktestConfig, param_x: str, param_y: str
) -> Dict[str, List[Any]]:
    """Build compact 3-point perturbation grids ``[0, mid, -1]`` for fast 2D sensitivity."""
    def _three_pts(param_name: str) -> List[Any]:
        vals = _resolve_axis_values(base_config, param_name, None)
        return [vals[0], vals[len(vals) // 2], vals[-1]] if len(vals) >= 3 else vals

    return {"x_vals": _three_pts(param_x), "y_vals": _three_pts(param_y)}


def _resolve_axis_values(
    base_config: BacktestConfig, param_name: str, custom_vals: Optional[Sequence[Any]]
) -> List[Any]:
    """Resolve sorted parameter grid values via custom list or ``build_perturbation_grid``."""
    if custom_vals is not None:
        return sorted(list(custom_vals))
    if param_name in BacktestConfig.model_fields and param_name != "model_params":
        base_val = getattr(base_config, param_name)
    else:
        base_val = base_config.model_params.get(param_name, _MODEL_PARAM_DEFAULTS.get(param_name, 1.0))
    if base_val is None:
        base_val = _MODEL_PARAM_DEFAULTS.get(param_name, 1.0)
    is_int = param_name in _INT_MODEL_PARAMS or (isinstance(base_val, int) and not isinstance(base_val, bool))
    if base_config.model_family == "lgbm_huber_shallow" and param_name == "reg_lambda":
        return build_perturbation_grid(max(float(base_val), 12.0), is_int=False, min_value=8.0)
    if param_name == "min_child_samples":
        min_val = 5.0
    elif is_int:
        min_val = 1.0
    elif param_name in {"anchor_halflife", "learning_rate", "reg_lambda", "alpha"}:
        min_val = 1e-4
    else:
        min_val = 0.0
    return build_perturbation_grid(float(base_val), is_int=is_int, min_value=min_val)


def _with_updated_param(cfg: BacktestConfig, param_name: str, val: Any) -> BacktestConfig:
    """Return copy of ``cfg`` updating either a top-level field or nested ``model_params`` key."""
    if param_name in BacktestConfig.model_fields and param_name != "model_params":
        return cfg.model_copy(update={param_name: val})
    mp = dict(cfg.model_params)
    mp[param_name] = val
    return cfg.model_copy(update={"model_params": mp})


def run_parameter_sensitivity_2d(
    df: pd.DataFrame,
    benchmark_id: BenchmarkId,
    base_config: BacktestConfig,
    param_x: str,
    param_y: str,
    *,
    x_vals: Optional[Sequence[Any]] = None,
    y_vals: Optional[Sequence[Any]] = None,
) -> Dict[str, Any]:
    """Run 2D parameter grid sweep and compute plateau robustness on skill and Sharpe."""
    xs = _resolve_axis_values(base_config, param_x, x_vals)
    ys = _resolve_axis_values(base_config, param_y, y_vals)
    skill_mat = pd.DataFrame(np.nan, index=ys, columns=xs, dtype=float)
    sharpe_mat = pd.DataFrame(np.nan, index=ys, columns=xs, dtype=float)
    rmse_mat = pd.DataFrame(np.nan, index=ys, columns=xs, dtype=float)
    pnl_mat = pd.DataFrame(np.nan, index=ys, columns=xs, dtype=float)
    bt = FixingBacktester()
    for y_v in ys:
        for x_v in xs:
            cfg_xy = _with_updated_param(_with_updated_param(base_config, param_x, x_v), param_y, y_v)
            summary, _ = bt.run_backtest_on_frame(df, benchmark_id, cfg_xy)
            if summary.data_status != DataStatus.UNAVAILABLE:
                skill_mat.loc[y_v, x_v] = float(summary.rmse_skill_vs_rw)
                sharpe_mat.loc[y_v, x_v] = float(summary.sharpe_ratio)
                rmse_mat.loc[y_v, x_v] = float(summary.rmse_bps)
                pnl_mat.loc[y_v, x_v] = float(summary.net_pnl_bps)
    skill_plateau = compute_plateau_score(skill_mat)
    sharpe_plateau = compute_plateau_score(sharpe_mat)
    return {
        "param_x": param_x, "param_y": param_y, "x_vals": xs, "y_vals": ys,
        "skill_matrix": skill_mat, "sharpe_matrix": sharpe_mat,
        "rmse_matrix": rmse_mat, "net_pnl_matrix": pnl_mat,
        "skill_plateau": skill_plateau, "sharpe_plateau": sharpe_plateau,
        "spike_warning": bool(
            skill_plateau.get("overfit_spike_warning", False)
            or sharpe_plateau.get("overfit_spike_warning", False)
        ),
    }
