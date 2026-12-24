"""2D Parameter Sweep Engine with IS/OOS Heatmaps, BH-FDR & Deflated Sharpe Ratio."""

from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, fields, replace
from typing import Any, Callable, Sequence

import numpy as np
import pandas as pd
from scipy.stats import t as student_t

from src.backtest.fx_vol_backtest_engine import (
    FXVolBacktestConfig,
    FXVolBacktestResult,
    TENOR_TO_YEARS,
    _extract_surface_arrays,
    _run_backtest_with_surface,
    run_fx_vol_backtest,
)
from src.backtest.matrix.gk_pricer import interpolate_total_variance_vol
from src.backtest.matrix.signal_regime import compute_causal_hmm_regimes
from src.backtest.matrix.types import normalize_fx_pair, sanitize_json_float
from src.backtest.validation import deflated_sharpe_ratio
from src.data.access.types import DataStatus
from src.strategies.seasonality_scanner import benjamini_hochberg_fdr

PRESET_SWEEP_AXES: tuple[str, ...] = (
    "tenor",
    "structure",
    "signal_threshold",
    "hold_days",
    "hedge_band",
    "delta_hedge",
    "pricing_mode",
    "smile_dynamics",
    "val_cut",
    "sizing_mode",
    "event_pre_days",
    "event_post_days",
    "stop_loss_pct_prem",
    "take_profit_pct_prem",
    "hv_window",
)

_CONFIG_FIELDS: frozenset[str] = frozenset(f.name for f in fields(FXVolBacktestConfig))

_INT_PARAMS: frozenset[str] = frozenset({
    "hold_days", "hv_window", "event_pre_days", "event_post_days", "wf_folds",
})
_OPT_FLOAT_PARAMS: frozenset[str] = frozenset({
    "stop_loss_pct_prem", "take_profit_pct_prem",
})
_FLOAT_PARAMS: frozenset[str] = frozenset({
    "signal_threshold", "hedge_band", "vol_tc_pts", "spot_tc_bps",
    "notional_usd", "is_ratio", "dnt_corridor_pct", "ko_barrier_pct",
    "weekend_weight", "target_vega_usd", "target_gamma_theta_usd",
    "premium_budget_usd", "ww_risk_aversion",
})
_BOOL_PARAMS: frozenset[str] = frozenset({
    "strict_cut", "use_variance_calendar", "use_bfix_tn_funding",
    "dynamic_tc_regime", "use_asia_bfix", "premium_adjusted", "forward_delta",
})


@dataclass
class FXVolSweepResult:
    """Output container for a 2D IS/OOS FX volatility parameter sweep."""

    is_matrix: pd.DataFrame
    oos_matrix: pd.DataFrame
    p_value_matrix: pd.DataFrame
    q_value_matrix: pd.DataFrame
    sig_mask_matrix: pd.DataFrame
    cells: list[dict[str, Any]]
    best_is_cell: dict[str, Any]
    best_is_oos_metric: float | None
    dsr_best_oos: float | None
    x_param: str
    y_param: str
    metric: str
    n_trials: int
    data_status: str
    warnings: list[str] = field(default_factory=list)


def _coerce_param_value(param: str, value: Any) -> Any:
    if value is None:
        return None
    if param in _INT_PARAMS:
        return int(round(float(value)))
    if param in _OPT_FLOAT_PARAMS:
        if isinstance(value, str) and value.strip().lower() in {"", "none", "null", "off"}:
            return None
        fval = float(value)
        return None if (not math.isfinite(fval) or fval <= 0.0) else fval
    if param in _FLOAT_PARAMS:
        return float(value)
    if param in _BOOL_PARAMS:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "y", "on"}
        return bool(value)
    if param == "tenor":
        return str(value).strip().upper()
    if param in {"val_cut", "pricing_mode", "smile_dynamics", "sizing_mode", "delta_hedge"}:
        s = str(value).strip()
        return s.upper() if param == "val_cut" else s.lower()
    return str(value).strip() if isinstance(value, str) else value


def _daily_return_t_test(returns: np.ndarray) -> tuple[float, float]:
    """Two-sided Student-t test of H0: mean(daily_ret) == 0."""
    clean = returns[np.isfinite(returns)]
    n = int(clean.size)
    if n < 3:
        return 0.0, 1.0
    sd = float(np.std(clean, ddof=1))
    if sd <= 1e-12:
        return 0.0, 1.0
    mu = float(np.mean(clean))
    t_stat = mu / (sd / math.sqrt(n))
    p_val = float(np.clip(2.0 * student_t.sf(abs(t_stat), df=n - 1), 0.0, 1.0))
    return float(t_stat), p_val


def _extract_metric(metrics: dict[str, Any], metric: str) -> float:
    raw = metrics.get(metric)
    if raw is None:
        return float("nan")
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return float("nan")
    return val if math.isfinite(val) else float("nan")


def _empty_sweep_result(
    x_param: str,
    x_vals: list[Any],
    y_param: str,
    y_vals: list[Any],
    metric: str,
    status: str,
    warnings: list[str],
) -> FXVolSweepResult:
    idx = pd.Index(y_vals, name=y_param)
    cols = pd.Index(x_vals, name=x_param)
    nan_df = pd.DataFrame(np.nan, index=idx, columns=cols, dtype=float)
    sig_df = pd.DataFrame(False, index=idx, columns=cols, dtype=bool)
    return FXVolSweepResult(
        is_matrix=nan_df.copy(),
        oos_matrix=nan_df.copy(),
        p_value_matrix=pd.DataFrame(1.0, index=idx, columns=cols, dtype=float),
        q_value_matrix=pd.DataFrame(1.0, index=idx, columns=cols, dtype=float),
        sig_mask_matrix=sig_df,
        cells=[],
        best_is_cell={},
        best_is_oos_metric=None,
        dsr_best_oos=None,
        x_param=x_param,
        y_param=y_param,
        metric=metric,
        n_trials=len(x_vals) * len(y_vals),
        data_status=status,
        warnings=list(warnings),
    )


def _format_axis_label(val: Any) -> Any:
    if isinstance(val, (int, float, np.number)) and not isinstance(val, bool):
        fval = float(val)
        return int(fval) if fval.is_integer() and isinstance(val, (int, np.integer)) else round(fval, 6)
    return "None" if val is None else str(val)


def run_fx_vol_param_sweep(
    base_config: FXVolBacktestConfig,
    bundle: Any | None,
    x_param: str,
    x_values: Sequence[Any],
    y_param: str,
    y_values: Sequence[Any],
    metric: str = "sharpe",
    n_jobs: int = 1,
    progress_cb: Callable[[int, int], Any] | None = None,
    fdr_alpha: float = 0.10,
) -> FXVolSweepResult:
    """Run a 2D IS/OOS FX volatility parameter sweep with BH-FDR & DSR adjustment.

    Matrices have shape ``(len(y_values), len(x_values))`` with rows indexed by
    ``y_values`` (``index.name = y_param``) and columns by ``x_values``
    (``columns.name = x_param``).
    """
    if x_param not in _CONFIG_FIELDS:
        raise ValueError(f"Unsupported sweep x_param={x_param!r}; preset axes: {PRESET_SWEEP_AXES}")
    if y_param not in _CONFIG_FIELDS:
        raise ValueError(f"Unsupported sweep y_param={y_param!r}; preset axes: {PRESET_SWEEP_AXES}")

    x_list = list(x_values)
    y_list = list(y_values)
    if not x_list or not y_list:
        raise ValueError("Both x_values and y_values must contain at least one value.")

    x_labels = [_format_axis_label(v) for v in x_list]
    y_labels = [_format_axis_label(v) for v in y_list]
    n_y, n_x = len(y_list), len(x_list)
    n_trials = n_y * n_x

    if bundle is None:
        try:
            from src.data.fx_vol_surface_loader import load_fx_vol_surface_history

            bundle = load_fx_vol_surface_history(
                pair=base_config.pair,
                start_date=base_config.start_date,
                end_date=base_config.end_date,
                use_asia_bfix=base_config.use_asia_bfix,
                bfix_cut=base_config.bfix_cut,
                val_cut=getattr(base_config, "val_cut", "BGN"),
                strict_cut=bool(getattr(base_config, "strict_cut", False)),
            )
        except Exception as exc:
            return _empty_sweep_result(
                x_param, x_labels, y_param, y_labels, metric,
                DataStatus.UNAVAILABLE.value,
                [f"Unable to load FX vol surface for sweep ({base_config.pair}): {exc}"],
            )

    surf = _extract_surface_arrays(base_config, bundle)
    if surf is None:
        warns = list(getattr(bundle, "warnings", []) or [])
        warns.append(f"FX vol surface unavailable for sweep ({normalize_fx_pair(base_config.pair)}).")
        return _empty_sweep_result(
            x_param, x_labels, y_param, y_labels, metric, DataStatus.UNAVAILABLE.value, warns
        )

    ohlc = getattr(bundle, "ohlc", None)
    # Cache strictly causal HMM regimes per distinct tenor to avoid redundant refits
    tenors_needed: set[str] = {str(base_config.tenor).strip().upper()}
    if x_param == "tenor":
        tenors_needed.update(str(v).strip().upper() for v in x_list)
    if y_param == "tenor":
        tenors_needed.update(str(v).strip().upper() for v in y_list)

    regime_cache: dict[str, pd.Series] = {}
    for tk in tenors_needed:
        tau_t = TENOR_TO_YEARS.get(tk, 30.0 / 365.0)
        iv_arr = np.array(
            [interpolate_total_variance_vol(tau_t, surf.pillar_taus, surf.atm[i]) for i in range(len(surf.dates))],
            dtype=float,
        )
        regime_cache[tk] = compute_causal_hmm_regimes(
            pd.Series(iv_arr * 100.0, index=surf.dates), min_history=60, refit_step=21
        )

    def _eval_cell(yi: int, xi: int) -> tuple[int, int, dict[str, Any], np.ndarray]:
        updates = {
            x_param: _coerce_param_value(x_param, x_list[xi]),
            y_param: _coerce_param_value(y_param, y_list[yi]),
        }
        if x_param == "hold_days" or y_param == "hold_days":
            if str(base_config.hold_mode).lower() == "expiry":
                updates["hold_mode"] = "fixed_days"
        if x_param == "hedge_band" or y_param == "hedge_band":
            if str(base_config.delta_hedge).lower() not in {"band", "whalley_wilmott"}:
                updates["delta_hedge"] = "band"

        cfg = replace(base_config, **updates)
        if ("val_cut" in updates) and str(updates["val_cut"]).strip().upper() != str(getattr(base_config, "val_cut", "BGN")).strip().upper():
            res = run_fx_vol_backtest(cfg, bundle=None)
        else:
            tk = str(cfg.tenor).strip().upper()
            res = _run_backtest_with_surface(
                cfg, surf, ohlc, run_wf=False, n_trials=n_trials, precomputed_regimes=regime_cache.get(tk)
            )
        ddf = res.daily_df
        oos_r = ddf.loc[ddf["is_oos_flag"] == "OOS", "daily_ret"].to_numpy(dtype=float) if not ddf.empty else np.array([], dtype=float)
        full_r = ddf["daily_ret"].to_numpy(dtype=float) if not ddf.empty else np.array([], dtype=float)
        test_r = oos_r if oos_r.size >= 3 else full_r
        t_stat, p_val = _daily_return_t_test(test_r)

        is_val = _extract_metric(res.metrics_is, metric)
        oos_val = _extract_metric(res.metrics_oos, metric)
        full_val = _extract_metric(res.metrics_full, metric)

        cell = {
            "x_idx": xi,
            "y_idx": yi,
            "x_param": x_param,
            "y_param": y_param,
            "x": x_labels[xi],
            "y": y_labels[yi],
            "is_metric": sanitize_json_float(is_val),
            "oos_metric": sanitize_json_float(oos_val),
            "full_metric": sanitize_json_float(full_val),
            "is_sharpe": sanitize_json_float(res.metrics_is.get("sharpe")),
            "oos_sharpe": sanitize_json_float(res.metrics_oos.get("sharpe")),
            "full_sharpe": sanitize_json_float(res.metrics_full.get("sharpe")),
            "is_return_pct": sanitize_json_float(res.metrics_is.get("total_return_pct")),
            "oos_return_pct": sanitize_json_float(res.metrics_oos.get("total_return_pct")),
            "oos_max_dd_pct": sanitize_json_float(res.metrics_oos.get("max_dd_pct")),
            "oos_be_beat_rate_pct": sanitize_json_float(res.metrics_oos.get("be_beat_rate_pct")),
            "is_trades": int(res.metrics_is.get("trade_count", 0)),
            "oos_trades": int(res.metrics_oos.get("trade_count", 0)),
            "total_trades": int(res.metrics_full.get("trade_count", 0)),
            "oos_is_decay": sanitize_json_float(res.metrics_oos.get("oos_is_sharpe_decay")),
            "t_stat": sanitize_json_float(t_stat),
            "p_value": float(p_val),
            "q_value": 1.0,
            "significant": False,
            "dsr_oos": sanitize_json_float(res.metrics_oos.get("dsr")),
            "data_status": res.data_status,
        }
        return yi, xi, cell, test_r

    raw_cells: list[list[dict[str, Any] | None]] = [[None] * n_x for _ in range(n_y)]
    oos_ret_grid: list[list[np.ndarray]] = [[np.array([], dtype=float)] * n_x for _ in range(n_y)]
    done = 0

    workers = max(1, min(int(n_jobs), n_trials, 8))
    if workers == 1:
        for yi in range(n_y):
            for xi in range(n_x):
                ry, rx, cell, tr = _eval_cell(yi, xi)
                raw_cells[ry][rx] = cell
                oos_ret_grid[ry][rx] = tr
                done += 1
                if progress_cb is not None:
                    progress_cb(done, n_trials)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_eval_cell, yi, xi) for yi in range(n_y) for xi in range(n_x)]
            for fut in as_completed(futs):
                ry, rx, cell, tr = fut.result()
                raw_cells[ry][rx] = cell
                oos_ret_grid[ry][rx] = tr
                done += 1
                if progress_cb is not None:
                    progress_cb(done, n_trials)

    flat_cells: list[dict[str, Any]] = []
    p_flat: list[float] = []
    for yi in range(n_y):
        for xi in range(n_x):
            c = raw_cells[yi][xi]
            assert c is not None
            flat_cells.append(c)
            p_flat.append(float(c["p_value"]))

    q_flat = benjamini_hochberg_fdr(p_flat)
    alpha = float(np.clip(fdr_alpha, 1e-6, 1.0))

    is_arr = np.full((n_y, n_x), np.nan, dtype=float)
    oos_arr = np.full((n_y, n_x), np.nan, dtype=float)
    p_arr = np.full((n_y, n_x), 1.0, dtype=float)
    q_arr = np.full((n_y, n_x), 1.0, dtype=float)
    sig_arr = np.full((n_y, n_x), False, dtype=bool)

    best_cell: dict[str, Any] = {}
    best_is_score = -math.inf
    best_coord: tuple[int, int] | None = None
    trial_sr_period: list[float] = []

    for k, cell in enumerate(flat_cells):
        yi, xi = int(cell["y_idx"]), int(cell["x_idx"])
        pv = float(np.clip(p_flat[k], 0.0, 1.0))
        qv = float(np.clip(max(float(q_flat[k]), pv), 0.0, 1.0))
        is_sig = bool(qv < alpha)
        cell["p_value"] = pv
        cell["q_value"] = qv
        cell["significant"] = is_sig

        iv = cell["is_metric"]
        ov = cell["oos_metric"]
        is_arr[yi, xi] = float(iv) if iv is not None else np.nan
        oos_arr[yi, xi] = float(ov) if ov is not None else np.nan
        p_arr[yi, xi] = pv
        q_arr[yi, xi] = qv
        sig_arr[yi, xi] = is_sig

        if cell["oos_sharpe"] is not None:
            trial_sr_period.append(float(cell["oos_sharpe"]) / math.sqrt(252.0))
        if iv is not None and math.isfinite(float(iv)) and float(iv) > best_is_score:
            best_is_score = float(iv)
            best_cell = dict(cell)
            best_coord = (yi, xi)

    dsr_best_oos: float | None = None
    best_is_oos_metric: float | None = None
    if best_coord is not None:
        best_is_oos_metric = best_cell.get("oos_metric")
        r_best = oos_ret_grid[best_coord[0]][best_coord[1]]
        sr_var = float(np.var(trial_sr_period, ddof=1)) if len(trial_sr_period) >= 2 else None
        if r_best.size >= 3:
            dsr_res = deflated_sharpe_ratio(
                r_best,
                n_trials=max(1, n_trials),
                annualization=252,
                trials_sr_var=sr_var if (sr_var is not None and sr_var > 0.0) else None,
            )
            dsr_best_oos = sanitize_json_float(dsr_res.get("dsr"))
        else:
            dsr_best_oos = 0.0

    idx = pd.Index(y_labels, name=y_param)
    cols = pd.Index(x_labels, name=x_param)
    warns = list(surf.warnings)
    if x_param == y_param:
        warns.append(f"x_param and y_param are both {x_param!r}; y_param value overrides x_param per cell.")

    return FXVolSweepResult(
        is_matrix=pd.DataFrame(is_arr, index=idx, columns=cols),
        oos_matrix=pd.DataFrame(oos_arr, index=idx, columns=cols),
        p_value_matrix=pd.DataFrame(p_arr, index=idx, columns=cols),
        q_value_matrix=pd.DataFrame(q_arr, index=idx, columns=cols),
        sig_mask_matrix=pd.DataFrame(sig_arr, index=idx, columns=cols),
        cells=flat_cells,
        best_is_cell=best_cell,
        best_is_oos_metric=best_is_oos_metric,
        dsr_best_oos=dsr_best_oos,
        x_param=x_param,
        y_param=y_param,
        metric=metric,
        n_trials=n_trials,
        data_status=surf.data_status,
        warnings=warns,
    )


def reconstruct_cell_result(
    base_config: FXVolBacktestConfig,
    bundle: Any | None,
    x_param: str,
    x_val: Any,
    y_param: str,
    y_val: Any,
    *,
    run_wf: bool = True,
    bfix_tn_series: pd.Series | None = None,
) -> FXVolBacktestResult:
    """Reconstruct a full :class:`FXVolBacktestResult` (with ``trade_paths`` & WF folds) for one 2D sweep cell."""
    if x_param not in _CONFIG_FIELDS:
        raise ValueError(f"Unsupported sweep x_param={x_param!r}")
    if y_param not in _CONFIG_FIELDS:
        raise ValueError(f"Unsupported sweep y_param={y_param!r}")

    updates = {
        x_param: _coerce_param_value(x_param, x_val),
        y_param: _coerce_param_value(y_param, y_val),
    }
    if x_param == "hold_days" or y_param == "hold_days":
        if str(base_config.hold_mode).lower() == "expiry":
            updates["hold_mode"] = "fixed_days"
    if x_param == "hedge_band" or y_param == "hedge_band":
        if str(base_config.delta_hedge).lower() not in {"band", "whalley_wilmott"}:
            updates["delta_hedge"] = "band"

    cell_cfg = replace(base_config, **updates)
    if bundle is None or not run_wf:
        res = run_fx_vol_backtest(cell_cfg, bundle=bundle, bfix_tn_series=bfix_tn_series)
        if not run_wf and not res.wf_folds_df.empty:
            return replace(res, wf_folds_df=res.wf_folds_df.iloc[0:0])
        return res
    return run_fx_vol_backtest(cell_cfg, bundle=bundle, bfix_tn_series=bfix_tn_series)


run_fx_vol_2d_sweep = run_fx_vol_param_sweep


__all__ = [
    "FXVolSweepResult",
    "PRESET_SWEEP_AXES",
    "reconstruct_cell_result",
    "run_fx_vol_2d_sweep",
    "run_fx_vol_param_sweep",
]
