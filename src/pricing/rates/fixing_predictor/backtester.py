"""
Leakage-Free Purged Walk-Forward & Disjoint k-Fold Backtest Engine
for APAC Rates Fixing Predictor.

Supports:
- Purged expanding walk-forward, rolling walk-forward, and disjoint k-fold CV
- Benchmark-specific overlapping-horizon purging (default 2d for all benchmarks incl. HIBOR_1M; 22d only via explicit purge_gap)
- Strictly causal Stage 1 anchor + Stage 2 residual fitting + Stage 3 ACI/CQR
- Cost-netted PnL (``gross_pnl_bps - cost_paid_bps``), ``ddof=1`` Sharpe ratio,
  pinball/Winkler interval scoring, and B0-B3 benchmark comparisons
"""

from __future__ import annotations

import datetime
import logging
from typing import Any, Dict, List, Literal, Optional, Tuple

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from src.backtest.validation import PurgedWalkForwardCV
from src.data.access.types import AccessPolicy, DataStatus
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.features import build_pit_feature_matrix
from src.pricing.rates.fixing_predictor.stage1_anchor import (
    EconometricAnchorModel,
    compute_benchmark_baselines,
)
from src.pricing.rates.fixing_predictor.stage2_residual import MicrostructureResidualPredictor
from src.pricing.rates.fixing_predictor.stage3_bayesian import (
    AdaptiveConformalCalibrator,
    compute_har_rv_scale,
)
from src.pricing.rates.fixing_predictor.types import BENCHMARK_SPECS, BenchmarkId

logger = logging.getLogger(__name__)

_FALLBACK_SCALE = 0.085


class BacktestConfig(BaseModel):
    """Configuration for leakage-free purged walk-forward and k-fold backtests."""

    cv_mode: Literal["expanding", "rolling", "kfold"] = "expanding"
    n_splits: int = Field(default=5, ge=2)
    train_window: Optional[int] = Field(default=None, ge=1)
    purge_gap: Optional[int] = Field(default=None, ge=0)
    embargo_pct: float = Field(default=0.02, ge=0.0, lt=1.0)
    anchor_mode: str = "ewls_ecm"
    anchor_halflife: float = Field(default=120.0, gt=0.0)
    anchor_alpha: float = Field(default=10.0, ge=0.0)
    model_family: str = "lgbm_monotonic"
    model_params: Dict[str, Any] = Field(default_factory=dict)
    aci_gamma: float = Field(default=0.02, ge=0.0)
    trade_threshold_bps: float = Field(default=1.5, ge=0.0)
    cost_bps: Optional[float] = Field(default=None, ge=0.0)
    trade_benchmark: Literal["prior_fixing", "cip_implied"] = "prior_fixing"
    refit_every_bars: Optional[int] = Field(default=None, ge=1)
    lead_lag_screen: bool = False
    allow_curve_proxy: bool = False


class BacktestSummaryMetrics(BaseModel):
    """Out-of-sample accuracy, interval calibration, and net-of-cost trading KPIs."""

    benchmark_id: BenchmarkId
    data_status: DataStatus = DataStatus.VALID
    is_curve_proxy: bool = False
    cv_mode: str = "expanding"
    purge_gap: int = 2
    embargo_pct: float = 0.02
    n_observations: int = 0
    rmse_bps: float = 0.0
    rmse_rw_bps: float = 0.0
    rmse_skill_vs_rw: float = 0.0
    mae_bps: float = 0.0
    mae_rw_bps: float = 0.0
    pinball_90_bps: float = 0.0
    winkler_90_bps: float = 0.0
    hit_ratio_pct: float = 0.0
    coverage_80_pct: float = 0.0
    coverage_90_pct: float = 0.0
    coverage_99_pct: float = 0.0
    gross_pnl_bps: float = 0.0
    net_pnl_bps: float = 0.0
    total_pnl_bps: float = 0.0
    cost_bps_per_trade: float = 0.0
    n_trades: int = 0
    turnover_pct: float = 0.0
    sharpe_ratio: float = 0.0
    max_drawdown_bps: float = 0.0
    month_end_mae_bps: float = 0.0
    quarter_end_mae_bps: float = 0.0
    normal_mae_bps: float = 0.0
    fold_metrics: List[Dict[str, Any]] = Field(default_factory=list)


def _resolve_panel_status(
    df: Optional[pd.DataFrame],
    panel_status: Optional[DataStatus],
    is_proxy: bool,
) -> DataStatus:
    """Resolve effective DataStatus from explicit arg, df.attrs, or curve-proxy flag."""
    resolved: Optional[DataStatus] = None
    if panel_status is not None:
        resolved = panel_status if isinstance(panel_status, DataStatus) else DataStatus(str(panel_status).upper())
    elif df is not None and df.attrs.get("data_status") is not None:
        raw = df.attrs.get("data_status")
        try:
            resolved = raw if isinstance(raw, DataStatus) else DataStatus(str(raw).upper())
        except ValueError:
            resolved = None
    if resolved is None:
        return DataStatus.DEGRADED if is_proxy else DataStatus.VALID
    return DataStatus.DEGRADED if (is_proxy and resolved == DataStatus.VALID) else resolved


def _unavailable_summary(
    benchmark_id: BenchmarkId,
    cfg: BacktestConfig,
    eff_purge: int,
    eff_cost_bps: float,
    *,
    is_curve_proxy: bool = False,
) -> BacktestSummaryMetrics:
    """Build explicit zeroed DataStatus.UNAVAILABLE summary without mocking data."""
    return BacktestSummaryMetrics(
        benchmark_id=benchmark_id,
        data_status=DataStatus.UNAVAILABLE,
        is_curve_proxy=bool(is_curve_proxy),
        cv_mode=cfg.cv_mode,
        purge_gap=eff_purge,
        embargo_pct=float(cfg.embargo_pct),
        cost_bps_per_trade=float(eff_cost_bps),
    )


def _pinball_loss_bps(y_true: np.ndarray, q_pred: np.ndarray, q: float) -> float:
    """Compute mean pinball loss in basis points at quantile level ``q``."""
    diff = y_true - q_pred
    loss = np.maximum(q * diff, (q - 1.0) * diff)
    return float(np.mean(loss) * 100.0)


def _winkler_90_bps(y_true: np.ndarray, lower: np.ndarray, upper: np.ndarray) -> float:
    """Compute mean 90% Winkler interval score (alpha=0.10) in basis points."""
    width = upper - lower
    penalty = (2.0 / 0.10) * (np.maximum(lower - y_true, 0.0) + np.maximum(y_true - upper, 0.0))
    return float(np.mean((width + penalty) * 100.0))


def _assert_fold_purge(
    train_idx: np.ndarray, test_idx: np.ndarray, eff_purge: int, embargo_n: int
) -> None:
    """Verify strict disjointness and purge/embargo separation between train and test."""
    train_set = set(map(int, train_idx))
    test_set = set(map(int, test_idx))
    if not train_set.isdisjoint(test_set):
        raise AssertionError("Train and test fold indices overlap.")
    test_start, test_end = int(test_idx[0]), int(test_idx[-1])
    pre = train_idx[train_idx < test_start]
    if len(pre) > 0 and (test_start - int(pre[-1])) <= eff_purge:
        raise AssertionError(f"Pre-test purge gap violated: gap={test_start - int(pre[-1])}, req>{eff_purge}")
    post = train_idx[train_idx > test_end]
    if len(post) > 0 and (int(post[0]) - test_end) <= embargo_n:
        raise AssertionError(f"Post-test embargo violated: gap={int(post[0]) - test_end}, req>{embargo_n}")


def _local_scale_from_row(row: pd.Series) -> float:
    """Resolve strictly positive causal HAR-RV (with RV fallback) volatility scale."""
    fallback = _FALLBACK_SCALE
    for col in ("realized_vol_20d", "realized_vol_5d"):
        val = float(row.get(col, np.nan))
        if np.isfinite(val) and val > 0.0:
            fallback = max(val, 1e-4)
            break
    return compute_har_rv_scale(row, fallback_scale=fallback)


def _is_turn_row(row: pd.Series) -> bool:
    """Check deterministic month-end or quarter-end turn flag on a PIT row."""
    return bool(float(row.get("is_month_end_bday", 0.0)) > 0.5 or float(row.get("is_quarter_end_bday", 0.0)) > 0.5)


def _fit_stage1_stage2(
    benchmark_id: BenchmarkId,
    cfg: BacktestConfig,
    X_tr: pd.DataFrame,
    y_tr: pd.Series,
) -> Tuple[EconometricAnchorModel, MicrostructureResidualPredictor]:
    """Fit Stage 1 anchor and Stage 2 residual predictor strictly on training data."""
    anc = EconometricAnchorModel(
        benchmark_id,
        mode=cfg.anchor_mode,
        halflife_days=cfg.anchor_halflife,
        ridge_alpha=cfg.anchor_alpha,
    )
    anc.fit(X_tr, y_tr)
    anc_tr = anc.predict_batch(X_tr)
    res_target = pd.Series(y_tr.to_numpy(dtype=np.float64) - anc_tr, index=X_tr.index, dtype=float)
    mp = dict(cfg.model_params)
    mp.setdefault("lead_lag_screen", cfg.lead_lag_screen)
    res = MicrostructureResidualPredictor(
        benchmark_id,
        model_family=cfg.model_family,
        **mp,
    )
    res.fit(X_tr, res_target)
    return anc, res


def _seed_fold_calibrator(
    benchmark_id: BenchmarkId,
    cfg: BacktestConfig,
    eff_purge: int,
    X_tr: pd.DataFrame,
    y_tr: pd.Series,
) -> AdaptiveConformalCalibrator:
    """Seed ACI/CQR calibrator strictly from inner-train OOS residuals."""
    cal = AdaptiveConformalCalibrator(
        levels=(0.80, 0.90, 0.99),
        window=120,
        gamma=cfg.aci_gamma,
        fallback_scale_bps=_FALLBACK_SCALE * 100.0,
    )
    n_tr = len(X_tr)
    calib_n = min(60, max(15, n_tr // 3))
    inner_end = n_tr - calib_n - eff_purge
    if n_tr < max(30, eff_purge + 25) or inner_end < 15:
        return cal

    anc_s, res_s = _fit_stage1_stage2(benchmark_id, cfg, X_tr.iloc[:inner_end], y_tr.iloc[:inner_end])
    X_cal = X_tr.iloc[n_tr - calib_n :]
    y_cal = y_tr.iloc[n_tr - calib_n :].to_numpy(dtype=np.float64)
    anc_cal = anc_s.predict_batch(X_cal)
    preds_cal = anc_cal + res_s.predict_batch(X_cal)
    q_cal = res_s.predict_quantiles(X_cal) if cfg.model_family == "lgbm_quantile" else None
    for i in range(len(X_cal)):
        row = X_cal.iloc[i]
        q_row = {q: float(anc_cal[i] + arr[i]) for q, arr in q_cal.items()} if q_cal else None
        cal.update(
            actual=float(y_cal[i]),
            point_pred=float(preds_cal[i]),
            local_scale=_local_scale_from_row(row),
            is_turn=_is_turn_row(row),
            quantiles=q_row,
        )
    return cal


def _predict_eval_chunk(
    cfg: BacktestConfig,
    anc: EconometricAnchorModel,
    res: MicrostructureResidualPredictor,
    X_tr: pd.DataFrame,
    y_tr: pd.Series,
    X_ev: pd.DataFrame,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Optional[Dict[float, np.ndarray]], Dict[str, np.ndarray]]:
    """Compute Stage 1+2 forecasts, optional quantiles, and B0-B3 baselines on ``X_ev``."""
    anc_ev = anc.predict_batch(X_ev)
    res_ev = res.predict_batch(X_ev)
    preds = anc_ev + res_ev
    q_ev: Optional[Dict[float, np.ndarray]] = None
    if cfg.model_family == "lgbm_quantile":
        q_res = res.predict_quantiles(X_ev)
        q_ev = {q: anc_ev + arr for q, arr in q_res.items()}
    baselines = compute_benchmark_baselines(X_ev, y_tr, X_tr)
    return preds, anc_ev, res_ev, q_ev, baselines


def _build_bar_record(
    fold_num: int,
    dt_idx: pd.Timestamp,
    row: pd.Series,
    scalars: Tuple[float, float, float, float, float],
    bands: Dict[float, Tuple[float, float]],
    base_vals: Tuple[float, float, float, float],
    cfg: BacktestConfig,
    eff_cost_bps: float,
) -> Dict[str, Any]:
    """Assemble one day's audit record from point forecasts, intervals, and trading rule."""
    actual, prior, pred, anc_rate, ml_res = scalars
    b0_rw, b1_pol, b2_cip, b3_ar1 = base_vals
    cip_val = float(row.get("cip_implied_pit", np.nan))
    ref_rate = cip_val if (cfg.trade_benchmark == "cip_implied" and np.isfinite(cip_val)) else prior
    signal_bps = (pred - ref_rate) * 100.0
    pos = 1 if signal_bps > cfg.trade_threshold_bps else (-1 if signal_bps < -cfg.trade_threshold_bps else 0)
    gross_pnl = float(pos * (actual - ref_rate) * 100.0) if pos != 0 else 0.0
    cost_paid = float(eff_cost_bps) if pos != 0 else 0.0
    err_bps = (pred - actual) * 100.0
    return {
        "date": dt_idx, "fold": fold_num, "actual_fixing": actual, "prior_fixing": prior,
        "predicted_fixing": pred, "anchor_rate": anc_rate, "ml_residual": ml_res,
        "b0_rw": b0_rw, "b1_policy": b1_pol, "b2_cip": b2_cip, "b3_ar1": b3_ar1,
        "error_bps": err_bps, "rw_error_bps": (b0_rw - actual) * 100.0, "abs_error_bps": abs(err_bps),
        "ci_80_lower": bands[0.80][0], "ci_80_upper": bands[0.80][1],
        "ci_90_lower": bands[0.90][0], "ci_90_upper": bands[0.90][1],
        "ci_99_lower": bands[0.99][0], "ci_99_upper": bands[0.99][1],
        "in_80_ci": int(bands[0.80][0] <= actual <= bands[0.80][1]),
        "in_90_ci": int(bands[0.90][0] <= actual <= bands[0.90][1]),
        "in_99_ci": int(bands[0.99][0] <= actual <= bands[0.99][1]),
        "hit_direction": int((actual - prior) * (pred - prior) >= 0.0),
        "signal_bps": signal_bps, "position": pos, "gross_pnl_bps": gross_pnl,
        "cost_paid_bps": cost_paid, "net_pnl_bps": gross_pnl - cost_paid,
        "is_month_end": bool(float(row.get("is_month_end_bday", 0.0)) > 0.5),
        "is_quarter_end": bool(float(row.get("is_quarter_end_bday", 0.0)) > 0.5),
        "is_cb_decision_day": bool(float(row.get("is_cb_decision_day", 0.0)) > 0.5),
    }


def _score_chunk_bars(
    fold_num: int,
    cfg: BacktestConfig,
    eff_cost_bps: float,
    calibrator: AdaptiveConformalCalibrator,
    X_ev: pd.DataFrame,
    y_ev: pd.Series,
    prior_ev: pd.Series,
    eval_outputs: Tuple[np.ndarray, np.ndarray, np.ndarray, Optional[Dict[float, np.ndarray]], Dict[str, np.ndarray]],
) -> List[Dict[str, Any]]:
    """Evaluate conformal bands causally bar-by-bar and collect audit records."""
    preds, anc_ev, res_ev, q_ev, baselines = eval_outputs
    rows: List[Dict[str, Any]] = []
    for i in range(len(X_ev)):
        row = X_ev.iloc[i]
        actual = float(y_ev.iloc[i])
        prior = float(prior_ev.iloc[i])
        pred = float(preds[i])
        scale = _local_scale_from_row(row)
        is_turn = _is_turn_row(row)
        q_row = {q: float(arr[i]) for q, arr in q_ev.items()} if q_ev else None
        bands = calibrator.predict_intervals(pred, local_scale=scale, is_turn=is_turn, quantiles=q_row)
        base_vals = (
            float(baselines["B0_RW"][i]), float(baselines["B1_POLICY"][i]),
            float(baselines["B2_CIP"][i]), float(baselines["B3_AR1"][i]),
        )
        rows.append(_build_bar_record(
            fold_num, X_ev.index[i], row, (actual, prior, pred, float(anc_ev[i]), float(res_ev[i])),
            bands, base_vals, cfg, eff_cost_bps,
        ))
        calibrator.update(actual=actual, point_pred=pred, local_scale=scale, is_turn=is_turn, quantiles=q_row)
    return rows


def _compute_fold_metric(
    fold_num: int,
    train_idx: np.ndarray,
    test_idx: np.ndarray,
    index: pd.DatetimeIndex,
    records: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Summarize per-fold OOS accuracy, CI coverage, and net PnL diagnostics."""
    err = np.array([r["error_bps"] for r in records], dtype=np.float64)
    rw_err = np.array([r["rw_error_bps"] for r in records], dtype=np.float64)
    rmse = float(np.sqrt(np.mean(err ** 2)))
    rmse_rw = float(np.sqrt(np.mean(rw_err ** 2)))
    skill = float(1.0 - (rmse / rmse_rw)) if rmse_rw > 1e-12 else 0.0
    return {
        "fold": fold_num,
        "n_train": int(len(train_idx)),
        "n_test": int(len(test_idx)),
        "train_start": str(index[train_idx[0]].date()),
        "train_end": str(index[train_idx[-1]].date()),
        "test_start": str(index[test_idx[0]].date()),
        "test_end": str(index[test_idx[-1]].date()),
        "rmse_bps": rmse,
        "rmse_rw_bps": rmse_rw,
        "rmse_skill_vs_rw": skill,
        "mae_bps": float(np.mean([r["abs_error_bps"] for r in records])),
        "coverage_90_pct": float(100.0 * np.mean([r["in_90_ci"] for r in records])),
        "net_pnl_bps": float(np.sum([r["net_pnl_bps"] for r in records])),
        "n_trades": int(np.sum([1 for r in records if r["position"] != 0])),
    }


def _aggregate_summary(
    benchmark_id: BenchmarkId, cfg: BacktestConfig, eff_purge: int, eff_cost_bps: float,
    res_df: pd.DataFrame, fold_metrics: List[Dict[str, Any]],
    *, is_curve_proxy: bool = False, data_status: DataStatus = DataStatus.VALID,
) -> BacktestSummaryMetrics:
    """Compute aggregate OOS accuracy, conformal, and net-PnL summary KPIs."""
    n = len(res_df)
    err = res_df["error_bps"].to_numpy(dtype=np.float64)
    rw_err = res_df["rw_error_bps"].to_numpy(dtype=np.float64)
    rmse, rmse_rw = float(np.sqrt(np.mean(err ** 2))), float(np.sqrt(np.mean(rw_err ** 2)))
    mae = float(np.mean(res_df["abs_error_bps"]))
    y_true = res_df["actual_fixing"].to_numpy(dtype=np.float64)
    lo90, hi90 = res_df["ci_90_lower"].to_numpy(dtype=np.float64), res_df["ci_90_upper"].to_numpy(dtype=np.float64)
    net_arr = res_df["net_pnl_bps"].to_numpy(dtype=np.float64)
    gross_pnl, net_pnl = float(res_df["gross_pnl_bps"].sum()), float(np.sum(net_arr))
    std_pnl = float(np.std(net_arr, ddof=1)) if n >= 2 else 0.0
    sharpe = float((np.mean(net_arr) / std_pnl) * np.sqrt(252.0)) if std_pnl > 1e-12 else 0.0
    cum_pnl = np.cumsum(net_arr)
    peak = np.maximum(0.0, np.maximum.accumulate(cum_pnl))
    n_trades = int((res_df["position"] != 0).sum())
    me_mask, qe_mask = res_df["is_month_end"].astype(bool), res_df["is_quarter_end"].astype(bool)
    return BacktestSummaryMetrics(
        benchmark_id=benchmark_id, data_status=data_status, is_curve_proxy=bool(is_curve_proxy),
        cv_mode=cfg.cv_mode, purge_gap=eff_purge, embargo_pct=float(cfg.embargo_pct), n_observations=n,
        rmse_bps=rmse, rmse_rw_bps=rmse_rw,
        rmse_skill_vs_rw=float(1.0 - rmse / rmse_rw) if rmse_rw > 1e-12 else 0.0,
        mae_bps=mae, mae_rw_bps=float(np.mean(np.abs(rw_err))),
        pinball_90_bps=0.5 * (_pinball_loss_bps(y_true, lo90, 0.05) + _pinball_loss_bps(y_true, hi90, 0.95)),
        winkler_90_bps=_winkler_90_bps(y_true, lo90, hi90),
        hit_ratio_pct=float(100.0 * res_df["hit_direction"].mean()),
        coverage_80_pct=float(100.0 * res_df["in_80_ci"].mean()),
        coverage_90_pct=float(100.0 * res_df["in_90_ci"].mean()),
        coverage_99_pct=float(100.0 * res_df["in_99_ci"].mean()),
        gross_pnl_bps=gross_pnl, net_pnl_bps=net_pnl, total_pnl_bps=net_pnl,
        cost_bps_per_trade=float(eff_cost_bps), n_trades=n_trades,
        turnover_pct=float(100.0 * n_trades / n) if n > 0 else 0.0,
        sharpe_ratio=sharpe, max_drawdown_bps=float(np.max(peak - cum_pnl)) if n > 0 else 0.0,
        month_end_mae_bps=float(res_df.loc[me_mask, "abs_error_bps"].mean()) if me_mask.any() else mae,
        quarter_end_mae_bps=float(res_df.loc[qe_mask, "abs_error_bps"].mean()) if qe_mask.any() else mae,
        normal_mae_bps=float(res_df.loc[~me_mask, "abs_error_bps"].mean()) if (~me_mask).any() else mae,
        fold_metrics=fold_metrics,
    )


class FixingBacktester:
    """
    Leakage-free purged walk-forward and k-fold OOS backtester for APAC rate fixings.
    """

    def __init__(
        self,
        predictor: Optional[Any] = None,
        dao: Optional[UnifiedFixingDAO] = None,
        trade_threshold_bps: float = 1.5,
    ) -> None:
        self.predictor = predictor
        self.dao = dao or UnifiedFixingDAO()
        self.trade_threshold_bps = float(trade_threshold_bps)

    def _run_fold(
        self,
        fold_num: int,
        train_idx: np.ndarray,
        test_idx: np.ndarray,
        benchmark_id: BenchmarkId,
        cfg: BacktestConfig,
        eff_purge: int,
        embargo_n: int,
        eff_cost_bps: float,
        pit_data: Tuple[pd.DataFrame, pd.Series, pd.Series],
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Execute one purged fold (single-fit or stepped ``refit_every_bars``)."""
        _assert_fold_purge(train_idx, test_idx, eff_purge, embargo_n)
        X_pit, y_fixing, prior_fixing = pit_data
        calibrator = _seed_fold_calibrator(
            benchmark_id, cfg, eff_purge, X_pit.iloc[train_idx], y_fixing.iloc[train_idx]
        )
        step = cfg.refit_every_bars
        if step is None or cfg.cv_mode == "kfold":
            X_tr, y_tr = X_pit.iloc[train_idx], y_fixing.iloc[train_idx]
            X_ev, y_ev, p_ev = X_pit.iloc[test_idx], y_fixing.iloc[test_idx], prior_fixing.iloc[test_idx]
            anc, res = _fit_stage1_stage2(benchmark_id, cfg, X_tr, y_tr)
            eval_out = _predict_eval_chunk(cfg, anc, res, X_tr, y_tr, X_ev)
            records = _score_chunk_bars(fold_num, cfg, eff_cost_bps, calibrator, X_ev, y_ev, p_ev, eval_out)
            return records, _compute_fold_metric(fold_num, train_idx, test_idx, X_pit.index, records)

        win_len = int(cfg.train_window) if cfg.train_window is not None else len(train_idx)
        records = []
        for start_off in range(0, len(test_idx), step):
            chunk_test = test_idx[start_off : start_off + step]
            chunk_stop = max(0, int(chunk_test[0]) - eff_purge)
            chunk_start = max(0, chunk_stop - win_len) if cfg.cv_mode == "rolling" else 0
            chunk_train = np.arange(chunk_start, chunk_stop, dtype=int)
            _assert_fold_purge(chunk_train, chunk_test, eff_purge, embargo_n)
            X_tr, y_tr = X_pit.iloc[chunk_train], y_fixing.iloc[chunk_train]
            X_ev, y_ev, p_ev = X_pit.iloc[chunk_test], y_fixing.iloc[chunk_test], prior_fixing.iloc[chunk_test]
            anc, res = _fit_stage1_stage2(benchmark_id, cfg, X_tr, y_tr)
            eval_out = _predict_eval_chunk(cfg, anc, res, X_tr, y_tr, X_ev)
            records.extend(_score_chunk_bars(fold_num, cfg, eff_cost_bps, calibrator, X_ev, y_ev, p_ev, eval_out))
        return records, _compute_fold_metric(fold_num, train_idx, test_idx, X_pit.index, records)

    def run_backtest_on_frame(
        self,
        df: pd.DataFrame,
        benchmark_id: BenchmarkId,
        config: Optional[BacktestConfig] = None,
        *,
        panel_status: Optional[DataStatus] = None,
    ) -> Tuple[BacktestSummaryMetrics, pd.DataFrame]:
        """Run purged walk-forward or k-fold backtest directly on a supplied panel."""
        cfg = config or BacktestConfig(trade_threshold_bps=self.trade_threshold_bps)
        spec = BENCHMARK_SPECS[benchmark_id]
        eff_purge = cfg.purge_gap if cfg.purge_gap is not None else spec.default_purge_gap
        eff_cost_bps = float(cfg.cost_bps if cfg.cost_bps is not None else spec.default_spread_cost_bps)
        if df is None or df.empty:
            return _unavailable_summary(benchmark_id, cfg, eff_purge, eff_cost_bps), pd.DataFrame()
        is_proxy = bool(df.attrs.get("is_curve_proxy", False))
        eff_status = _resolve_panel_status(df, panel_status, is_proxy)

        X_pit, y_fixing, prior_fixing = build_pit_feature_matrix(df, benchmark_id)
        finite_y = y_fixing.notna() & np.isfinite(y_fixing.to_numpy(dtype=np.float64))
        X_pit, y_fixing, prior_fixing = X_pit.loc[finite_y], y_fixing.loc[finite_y], prior_fixing.loc[finite_y]
        splitter = PurgedWalkForwardCV(
            n_splits=cfg.n_splits, purge_gap=eff_purge, embargo_pct=cfg.embargo_pct,
            mode=cfg.cv_mode, train_window=cfg.train_window,
        )
        try:
            splits = splitter.split(len(X_pit))
        except ValueError as exc:
            logger.warning("Insufficient samples (%d) for %s purged CV: %s", len(X_pit), benchmark_id.value, exc)
            return _unavailable_summary(benchmark_id, cfg, eff_purge, eff_cost_bps, is_curve_proxy=is_proxy), pd.DataFrame()
        if any(len(tr) < 3 or len(te) == 0 for tr, te in splits):
            logger.warning("Fold training window too short (<3 rows) for %s backtest.", benchmark_id.value)
            return _unavailable_summary(benchmark_id, cfg, eff_purge, eff_cost_bps, is_curve_proxy=is_proxy), pd.DataFrame()

        embargo_n = splitter.embargo_size(len(X_pit))
        all_records: List[Dict[str, Any]] = []
        fold_metrics: List[Dict[str, Any]] = []
        for fold_num, (train_idx, test_idx) in enumerate(splits, start=1):
            recs, f_met = self._run_fold(
                fold_num, train_idx, test_idx, benchmark_id, cfg, eff_purge, embargo_n,
                eff_cost_bps, (X_pit, y_fixing, prior_fixing),
            )
            all_records.extend(recs)
            fold_metrics.append(f_met)

        res_df = pd.DataFrame(all_records).set_index("date").sort_index()
        return _aggregate_summary(
            benchmark_id, cfg, eff_purge, eff_cost_bps, res_df, fold_metrics,
            is_curve_proxy=is_proxy, data_status=eff_status,
        ), res_df

    def run_backtest(
        self,
        benchmark_id: BenchmarkId,
        start_date: datetime.date,
        end_date: datetime.date,
        config: Optional[BacktestConfig] = None,
    ) -> Tuple[BacktestSummaryMetrics, pd.DataFrame]:
        """Load historical panel via UnifiedFixingDAO (BACKTEST policy) and run purged CV."""
        cfg = config or BacktestConfig(trade_threshold_bps=self.trade_threshold_bps)
        spec = BENCHMARK_SPECS[benchmark_id]
        eff_purge = cfg.purge_gap if cfg.purge_gap is not None else spec.default_purge_gap
        eff_cost_bps = float(cfg.cost_bps if cfg.cost_bps is not None else spec.default_spread_cost_bps)
        res = self.dao.load_historical_panel(
            benchmark_id,
            start_date,
            end_date,
            policy=AccessPolicy.BACKTEST,
            allow_curve_proxy=cfg.allow_curve_proxy,
        )
        if res.status == DataStatus.UNAVAILABLE or res.data is None or res.data.empty:
            return _unavailable_summary(benchmark_id, cfg, eff_purge, eff_cost_bps), pd.DataFrame()
        return self.run_backtest_on_frame(res.data, benchmark_id, cfg, panel_status=res.status)
