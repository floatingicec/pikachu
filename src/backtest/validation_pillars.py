"""Institutional Validation Pillars 1, 3, 4 & Unified Promotion Gate.

Implements:
- Pillar 1 (Pre-Signal Input Bootstrap): ``bootstrap_input_series_strategy``
- Pillar 3 (Randomized Multi-Window/Multi-Asset WF): ``run_multiple_randomized_backtests``
- Pillar 4 (Crisis Replay, Causal HMM Regimes & Cost Stress):
  ``NAMED_CRISIS_WINDOWS``, ``run_crisis_and_regime_stress``,
  ``run_cost_stress_sweep``, ``run_cost_stress_from_pnl_vector``
- Unified Promotion Gate: ``PromotionDecision``, ``evaluate_strategy_promotion``
"""

from __future__ import annotations

import logging
import math
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from src.backtest.data import BacktestData

logger = logging.getLogger(__name__)

NAMED_CRISIS_WINDOWS: Dict[str, Tuple[str, str]] = {
    "2008 GFC": ("2008-09-01", "2009-03-31"),
    "2013 Taper": ("2013-05-01", "2013-09-30"),
    "2020 COVID": ("2020-02-19", "2020-05-31"),
    "2022 Rate Shock": ("2022-01-03", "2022-10-31"),
    "FX Liquidity Squeeze": ("2022-09-01", "2022-11-30"),
}


class PromotionDecision(BaseModel):
    """Unified institutional strategy promotion decision."""

    approved: bool
    status: Literal["APPROVED", "BLOCKED"]
    data_status: str = "VALID"
    grading: int = 1
    failed_gates: List[str] = Field(default_factory=list)
    gate_details: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)


def _resolve_strategy_instance(
    strategy_factory: Optional[Callable],
    strategy_type: str,
    params: Dict[str, Any],
    bt_data: BacktestData,
    symbol: Optional[str],
) -> Any:
    if strategy_factory is None:
        from src.strategies.backtest_adapters import create_strategy_with_adapters

        strategy_factory = create_strategy_with_adapters
    try:
        return strategy_factory(strategy_type, params, bt_data=bt_data, symbol=symbol)
    except TypeError:
        return strategy_factory(strategy_type, params)


def _compute_slice_kpis(arr: np.ndarray, annualization: int = 252) -> Dict[str, float]:
    """Compute arithmetic Sharpe, target semi-dev Sortino, total/ann return, max DD, hit rate."""
    n = int(len(arr))
    if n < 2:
        return {
            "n_obs": n, "sharpe": 0.0, "sortino": 0.0, "total_return": 0.0,
            "annualized_return": 0.0, "max_drawdown": 0.0, "hit_rate": 0.0,
        }
    ann_i = float(max(1, int(annualization)))
    sqrt_ann = math.sqrt(ann_i)
    mean_r = float(np.mean(arr))
    std_r = float(np.std(arr, ddof=1))
    sharpe = (mean_r / std_r) * sqrt_ann if std_r > 1e-12 else 0.0
    down_semi = float(np.sqrt(np.mean(np.minimum(arr, 0.0) ** 2)))
    sortino = (mean_r / down_semi) * sqrt_ann if down_semi > 1e-12 else 0.0
    eq = np.cumprod(np.maximum(1e-9, 1.0 + arr))
    tot = float(eq[-1] - 1.0)
    years = max(1e-9, n / ann_i)
    ann_ret = float(eq[-1] ** (1.0 / years) - 1.0) if eq[-1] > 1e-9 else -1.0
    peaks = np.maximum.accumulate(np.maximum(1.0, eq))
    max_dd = float(np.min((eq - peaks) / np.maximum(peaks, 1e-12)))
    return {
        "n_obs": n, "sharpe": float(sharpe), "sortino": float(sortino),
        "total_return": tot, "annualized_return": ann_ret,
        "max_drawdown": max_dd, "hit_rate": float(np.mean(arr > 0.0)),
    }


def _reconstruct_resampled_frame(
    df: pd.DataFrame, draw_idx: np.ndarray
) -> pd.DataFrame:
    """Reconstruct resampled OHLCV DataFrame preserving empirical intra-bar ratios."""
    close = pd.to_numeric(df["close_price"], errors="coerce").to_numpy(dtype=float)
    log_rets = np.diff(np.log(np.maximum(close, 1e-12)))
    r_boot = log_rets[draw_idx]
    new_close = np.empty(len(close), dtype=float)
    new_close[0] = close[0]
    new_close[1:] = close[0] * np.exp(np.cumsum(r_boot))
    out = pd.DataFrame(index=df.index)
    out["close_price"] = new_close
    ratio_idx = np.concatenate([[0], draw_idx + 1])
    for col in ("open_price", "high_price", "low_price"):
        if col in df.columns:
            raw = pd.to_numeric(df[col], errors="coerce").to_numpy(dtype=float)
            ratio = np.where(close > 1e-12, raw / close, 1.0)
            out[col] = new_close * ratio[ratio_idx]
        else:
            out[col] = new_close
    if "volume" in df.columns:
        vol = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0).to_numpy(dtype=float)
        out["volume"] = vol[ratio_idx]
    return out


def _build_resampled_bt_data(
    frames: Dict[str, pd.DataFrame], draw_idx: np.ndarray
) -> BacktestData:
    bt = BacktestData()
    for sym, df in frames.items():
        bt.load_from_dataframe(_reconstruct_resampled_frame(df, draw_idx), symbol=sym)
    return bt


def _aligned_ohlcv_frames(
    data: BacktestData, symbol: Optional[str]
) -> Tuple[Dict[str, pd.DataFrame], Optional[str]]:
    if data is None or not getattr(data, "data", None):
        return {}, None
    syms = [symbol] if (symbol and symbol in data.data) else list(data.data.keys())
    raw_map = {s: data.data[s].dropna(subset=["close_price"]).sort_index() for s in syms if not data.data[s].empty}
    if not raw_map:
        return {}, None
    common = next(iter(raw_map.values())).index
    for df in raw_map.values():
        common = common.intersection(df.index)
    if len(common) < 2:
        return {}, syms[0]
    return {s: df.loc[common].copy() for s, df in raw_map.items()}, syms[0]


def _run_bootstrap_path_kpis(
    frames: Dict[str, pd.DataFrame],
    idx_mat: np.ndarray,
    strategy_type: str,
    p_dict: Dict[str, Any],
    primary_sym: Optional[str],
    initial_capital: float,
    commission_rate: float,
    slippage: float,
    mode: str,
    roll_spec: Optional[Any],
    strategy_factory: Optional[Callable],
) -> Tuple[Dict[str, float], Dict[str, np.ndarray]]:
    from src.backtest.engine import run_backtest

    base_bt = BacktestData()
    for s, df in frames.items():
        base_bt.load_from_dataframe(df, symbol=s)
    base_res = run_backtest(
        data=base_bt, strategy=_resolve_strategy_instance(strategy_factory, strategy_type, p_dict, base_bt, primary_sym),
        initial_capital=initial_capital, commission_rate=commission_rate, slippage=slippage, mode=mode, roll_spec=roll_spec, verbose=False,
    )
    pt = _compute_slice_kpis(base_res.returns.dropna().to_numpy(dtype=float)) if base_res.returns is not None else _compute_slice_kpis(np.array([]))
    keys = ("sharpe", "sortino", "annualized_return", "max_drawdown", "total_return")
    acc: Dict[str, List[float]] = {k: [] for k in keys}
    for i in range(idx_mat.shape[0]):
        boot_bt = _build_resampled_bt_data(frames, idx_mat[i])
        res = run_backtest(
            data=boot_bt, strategy=_resolve_strategy_instance(strategy_factory, strategy_type, p_dict, boot_bt, primary_sym),
            initial_capital=initial_capital, commission_rate=commission_rate, slippage=slippage, mode=mode, roll_spec=roll_spec, verbose=False,
        )
        kpi = _compute_slice_kpis(res.returns.dropna().to_numpy(dtype=float)) if res.returns is not None else _compute_slice_kpis(np.array([]))
        for k in keys:
            acc[k].append(kpi[k])
    return pt, {k: np.asarray(v, dtype=float) for k, v in acc.items()}


def _frames_are_bootstrappable(
    frames: Dict[str, pd.DataFrame], primary_sym: Optional[str]
) -> bool:
    if not frames or not primary_sym or primary_sym not in frames:
        return False
    all_finite = all(
        np.all(np.isfinite(pd.to_numeric(df["close_price"], errors="coerce").to_numpy(dtype=float)))
        for df in frames.values()
    )
    if not all_finite:
        return False
    prim_close = pd.to_numeric(frames[primary_sym]["close_price"], errors="coerce").to_numpy(dtype=float)
    if len(prim_close) < 3 or np.any(prim_close <= 0):
        return False
    prim_lr = np.diff(np.log(prim_close))
    return bool(np.all(np.isfinite(prim_lr)) and float(np.std(prim_lr, ddof=1)) > 1e-12)


def bootstrap_input_series_strategy(
    data: BacktestData,
    strategy_type: str,
    params: Optional[Dict[str, Any]] = None,
    *,
    method: str = "stationary",
    n_bootstrap: int = 200,
    block_size: Optional[int] = None,
    confidence: float = 0.95,
    initial_capital: float = 100000.0,
    commission_rate: float = 0.0,
    slippage: float = 0.0,
    mode: str = "vectorized",
    roll_spec: Optional[Any] = None,
    symbol: Optional[str] = None,
    strategy_factory: Optional[Callable] = None,
    seed: Optional[int] = 42,
) -> Dict[str, Any]:
    """Pillar 1: Pre-signal OHLCV block bootstrap re-running signal generation per path."""
    from src.backtest.validation import (
        _auto_block_size,
        _draw_bootstrap_indices,
        _summarize_boot_vector,
        _unavailable_bootstrap_result,
    )

    frames, primary_sym = _aligned_ohlcv_frames(data, symbol)
    n_bars = len(next(iter(frames.values()))) if frames else 0
    if n_bars < 25:
        return _unavailable_bootstrap_result(n_bars, method, f"Insufficient input bars ({n_bars} < 25) for pre-signal bootstrap.")
    if not _frames_are_bootstrappable(frames, primary_sym):
        return _unavailable_bootstrap_result(n_bars, method, "Zero-variance or non-finite price series cannot be bootstrapped.")
    eff_block = 1 if method == "iid" else (int(block_size) if block_size is not None else _auto_block_size(n_bars - 1))
    idx_mat = _draw_bootstrap_indices(n_bars - 1, max(10, int(n_bootstrap)), method, eff_block, np.random.default_rng(seed))
    pt, arrs = _run_bootstrap_path_kpis(
        frames, idx_mat, strategy_type, dict(params or {}), primary_sym,
        initial_capital, commission_rate, slippage, mode, roll_spec, strategy_factory,
    )
    alpha = 1.0 - float(confidence)
    return {
        "data_status": "VALID", "warning": None, "provenance": "RESAMPLED_CANONICAL_HISTORY",
        "method": method, "n_obs": n_bars, "n_bootstrap": int(idx_mat.shape[0]), "block_size": int(eff_block),
        "confidence": float(confidence),
        "sharpe": _summarize_boot_vector(arrs["sharpe"], pt["sharpe"], alpha),
        "sortino": _summarize_boot_vector(arrs["sortino"], pt["sortino"], alpha),
        "annualized_return": _summarize_boot_vector(arrs["annualized_return"], pt["annualized_return"], alpha),
        "max_drawdown": _summarize_boot_vector(arrs["max_drawdown"], pt["max_drawdown"], alpha),
        "p_value": float(np.mean(arrs["sharpe"] <= 0.0)), "prob_loss": float(np.mean(arrs["total_return"] < 0.0)),
        "distributions": {"sharpe": [round(float(x), 4) for x in arrs["sharpe"]], "max_drawdown": [round(float(x), 5) for x in arrs["max_drawdown"]]},
    }


def _eval_randomized_draw(
    frames: Dict[str, pd.DataFrame],
    subset: List[str],
    t0: int,
    win_len: int,
    strategy_type: str,
    params: Dict[str, Any],
    initial_capital: float,
    commission_rate: float,
    slippage: float,
    mode: str,
    roll_spec: Optional[Any],
    strategy_factory: Optional[Callable],
) -> Optional[Dict[str, Any]]:
    from src.backtest.engine import run_backtest

    ret_series_list: List[pd.Series] = []
    start_dt, end_dt = None, None
    for sym in subset:
        sl = frames[sym].iloc[t0 : t0 + win_len].copy()
        if len(sl) < 10:
            continue
        start_dt, end_dt = sl.index[0], sl.index[-1]
        sub_bt = BacktestData()
        sub_bt.load_from_dataframe(sl, symbol=sym)
        strat = _resolve_strategy_instance(strategy_factory, strategy_type, params, sub_bt, sym)
        res = run_backtest(
            data=sub_bt, strategy=strat, initial_capital=initial_capital,
            commission_rate=commission_rate, slippage=slippage, mode=mode, roll_spec=roll_spec, verbose=False,
        )
        if res is not None and res.returns is not None and len(res.returns) >= 5:
            ret_series_list.append(res.returns.astype(float))
    if not ret_series_list or start_dt is None or end_dt is None:
        return None
    port_ret = pd.concat(ret_series_list, axis=1).mean(axis=1).dropna()
    kpi = _compute_slice_kpis(port_ret.to_numpy(dtype=float))
    return {
        "symbols": list(subset),
        "start_date": str(start_dt)[:10],
        "end_date": str(end_dt)[:10],
        "window_days": int(win_len),
        **kpi,
    }


def _summarize_distribution(vals: np.ndarray) -> Dict[str, float]:
    q25, q75 = float(np.quantile(vals, 0.25)), float(np.quantile(vals, 0.75))
    return {
        "mean": float(np.mean(vals)),
        "median": float(np.median(vals)),
        "iqr": float(q75 - q25),
        "p05": float(np.quantile(vals, 0.05)),
        "p95": float(np.quantile(vals, 0.95)),
        "worst": float(np.min(vals)),
    }


def _sample_randomized_draws(
    frames: Dict[str, pd.DataFrame],
    symbols: List[str],
    n_bars: int,
    n_draws: int,
    min_assets: int,
    lo_win: int,
    hi_win: int,
    strategy_type: str,
    p_dict: Dict[str, Any],
    initial_capital: float,
    commission_rate: float,
    slippage: float,
    mode: str,
    roll_spec: Optional[Any],
    strategy_factory: Optional[Callable],
    seed: int,
) -> Tuple[List[Dict[str, Any]], int]:
    rng = np.random.default_rng(seed)
    draws: List[Dict[str, Any]] = []
    excluded = 0
    for _ in range(max(1, int(n_draws))):
        k = int(rng.integers(max(1, int(min_assets)), len(symbols) + 1))
        subset = [symbols[i] for i in rng.choice(len(symbols), size=k, replace=False)]
        win_len = int(rng.integers(lo_win, hi_win + 1))
        t0 = int(rng.integers(0, max(1, n_bars - win_len + 1)))
        rec = _eval_randomized_draw(
            frames, subset, t0, win_len, strategy_type, p_dict,
            initial_capital, commission_rate, slippage, mode, roll_spec, strategy_factory,
        )
        if rec is None:
            excluded += 1
        else:
            draws.append(rec)
    return draws, excluded


def run_multiple_randomized_backtests(
    data: BacktestData,
    strategy_type: str,
    params: Optional[Dict[str, Any]] = None,
    *,
    n_draws: int = 60,
    min_assets: int = 1,
    min_window_days: int = 126,
    max_window_days: int = 252,
    initial_capital: float = 100000.0,
    commission_rate: float = 0.0,
    slippage: float = 0.0,
    mode: str = "vectorized",
    roll_spec: Optional[Any] = None,
    strategy_factory: Optional[Callable] = None,
    seed: int = 42,
) -> Dict[str, Any]:
    """Pillar 3: Randomized contiguous window & asset-subset backtests."""
    frames, _ = _aligned_ohlcv_frames(data, None)
    symbols = list(frames.keys())
    n_bars = len(next(iter(frames.values()))) if frames else 0
    if len(symbols) < max(1, int(min_assets)) or n_bars < int(min_window_days):
        return {
            "data_status": "UNAVAILABLE",
            "warning": f"Insufficient assets ({len(symbols)}) or bars ({n_bars} < {min_window_days}) for randomized WF.",
            "n_valid_draws": 0, "n_excluded_draws": 0, "pct_positive_sharpe": 0.0, "draws": [],
        }
    hi_win = min(int(max_window_days), n_bars)
    lo_win = min(int(min_window_days), hi_win)
    draws, excluded = _sample_randomized_draws(
        frames, symbols, n_bars, n_draws, min_assets, lo_win, hi_win, strategy_type,
        dict(params or {}), initial_capital, commission_rate, slippage, mode, roll_spec, strategy_factory, seed,
    )
    if not draws:
        return {"data_status": "UNAVAILABLE", "warning": "No valid randomized draws completed.", "n_valid_draws": 0, "n_excluded_draws": excluded, "pct_positive_sharpe": 0.0, "draws": []}
    sh_v = np.asarray([d["sharpe"] for d in draws], dtype=float)
    dd_v = np.asarray([d["max_drawdown"] for d in draws], dtype=float)
    ar_v = np.asarray([d["annualized_return"] for d in draws], dtype=float)
    return {
        "data_status": "VALID", "warning": None, "n_valid_draws": len(draws), "n_excluded_draws": excluded,
        "pct_positive_sharpe": float(np.mean(sh_v > 0.0)),
        "sharpe": _summarize_distribution(sh_v), "max_drawdown": _summarize_distribution(dd_v),
        "annualized_return": _summarize_distribution(ar_v), "draws": draws,
    }


def _summarize_return_slice(ser: pd.Series, min_obs: int) -> Dict[str, Any]:
    clean = pd.to_numeric(ser, errors="coerce").dropna()
    if len(clean) < int(min_obs):
        return {
            "data_status": "UNAVAILABLE", "n_obs": int(len(clean)),
            "sharpe": None, "sortino": None, "total_return": None, "max_drawdown": None, "hit_rate": None,
        }
    return {"data_status": "VALID", **_compute_slice_kpis(clean.to_numpy(dtype=float))}


def run_crisis_and_regime_stress(
    returns: pd.Series,
    *,
    vol_series: Optional[pd.Series] = None,
    crisis_windows: Optional[Dict[str, Tuple[str, str]]] = None,
    min_window_obs: int = 10,
) -> Dict[str, Any]:
    """Pillar 4: Historical crisis replay + strictly causal 3-state HMM regime decomposition."""
    s = pd.to_numeric(returns, errors="coerce").dropna() if returns is not None else pd.Series(dtype=float)
    if s.empty or not isinstance(s.index, pd.DatetimeIndex):
        return {"data_status": "UNAVAILABLE", "warning": "Datetime-indexed returns required.", "crisis_windows": {}, "hmm_regimes": {}}
    windows = dict(NAMED_CRISIS_WINDOWS)
    if crisis_windows:
        windows.update(crisis_windows)
    crisis_out: Dict[str, Dict[str, Any]] = {}
    for name, (start_s, end_s) in windows.items():
        sub = s.loc[(s.index >= pd.Timestamp(start_s)) & (s.index <= pd.Timestamp(end_s))]
        crisis_out[name] = {"start": start_s, "end": end_s, **_summarize_return_slice(sub, min_window_obs)}

    if vol_series is not None and not vol_series.dropna().empty:
        v_ser = pd.to_numeric(vol_series, errors="coerce").reindex(s.index).ffill()
    else:
        v_ser = s.rolling(21, min_periods=5).std(ddof=1) * math.sqrt(252.0) * 100.0
    from src.backtest.matrix.signal_regime import compute_causal_hmm_regimes

    regimes = compute_causal_hmm_regimes(v_ser.fillna(v_ser.expanding().median()))
    hmm_out = {
        reg: _summarize_return_slice(s.loc[regimes == reg], min_obs=max(5, min_window_obs // 2))
        for reg in ("Low", "Normal", "Crisis")
    }
    return {"data_status": "VALID", "warning": None, "crisis_windows": crisis_out, "hmm_regimes": hmm_out}


def _estimate_breakeven_multiplier(rows: List[Dict[str, Any]]) -> Optional[float]:
    ordered = sorted(rows, key=lambda r: float(r["multiplier"]))
    if not ordered or float(ordered[0]["sharpe"]) <= 0.0:
        return None
    for i in range(len(ordered) - 1):
        m0, s0 = float(ordered[i]["multiplier"]), float(ordered[i]["sharpe"])
        m1, s1 = float(ordered[i + 1]["multiplier"]), float(ordered[i + 1]["sharpe"])
        if s0 >= 0.0 >= s1 and (s0 - s1) > 1e-12:
            return float(m0 + (s0 / (s0 - s1)) * (m1 - m0))
    return float(ordered[-1]["multiplier"])


def run_cost_stress_sweep(
    data: BacktestData,
    strategy_type: str,
    params: Optional[Dict[str, Any]] = None,
    *,
    base_commission_rate: float = 0.0002,
    base_slippage: float = 0.00025,
    multipliers: Sequence[float] = (1.0, 2.0, 3.0, 5.0),
    initial_capital: float = 100000.0,
    mode: str = "vectorized",
    roll_spec: Optional[Any] = None,
    symbol: Optional[str] = None,
    strategy_factory: Optional[Callable] = None,
    n_trials: int = 1,
) -> Dict[str, Any]:
    """Pillar 4: Transaction cost multiplier stress sweep (1x to 5x) & breakeven friction."""
    from src.backtest.engine import run_backtest
    from src.backtest.validation import deflated_sharpe_ratio

    if data is None or not getattr(data, "data", None):
        return {"data_status": "UNAVAILABLE", "warning": "No data for cost stress sweep.", "rows": [], "survives_2x": False, "breakeven_cost_multiplier": None}
    sym = symbol if (symbol and symbol in data.data) else next(iter(data.data))
    p_dict = dict(params or {})
    rows: List[Dict[str, Any]] = []
    for mult in [float(m) for m in multipliers]:
        strat = _resolve_strategy_instance(strategy_factory, strategy_type, p_dict, data, sym)
        res = run_backtest(
            data=data, strategy=strat, initial_capital=initial_capital,
            commission_rate=float(base_commission_rate) * mult, slippage=float(base_slippage) * mult,
            mode=mode, roll_spec=roll_spec, verbose=False,
        )
        rets = res.returns.dropna() if res is not None and res.returns is not None else pd.Series(dtype=float)
        kpi = _compute_slice_kpis(rets.to_numpy(dtype=float))
        dsr = deflated_sharpe_ratio(rets, n_trials=max(1, int(n_trials)), annualization=252)
        rows.append({
            "multiplier": mult, "commission_bps": round(float(base_commission_rate) * mult * 10000.0, 2),
            "slippage_bps": round(float(base_slippage) * mult * 10000.0, 2),
            "sharpe": kpi["sharpe"], "total_return": kpi["total_return"],
            "max_drawdown": kpi["max_drawdown"], "dsr": float(dsr.get("dsr", 0.0)),
        })
    row_2x = _pick_2x_cost_row(rows)
    return {
        "data_status": "VALID", "warning": None, "rows": rows,
        "survives_2x": bool(row_2x is not None and float(row_2x["sharpe"]) > 0.0),
        "breakeven_cost_multiplier": _estimate_breakeven_multiplier(rows),
    }


def _pick_2x_cost_row(rows: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    exact = next((r for r in rows if abs(float(r["multiplier"]) - 2.0) < 1e-9), None)
    if exact is not None:
        return exact
    ge_2x = [r for r in sorted(rows, key=lambda r: float(r["multiplier"])) if float(r["multiplier"]) >= 2.0]
    return ge_2x[0] if ge_2x else None


def _pnl_col_series(pnl_vector: pd.DataFrame, col: str) -> pd.Series:
    if col in pnl_vector.columns:
        return pd.to_numeric(pnl_vector[col], errors="coerce").fillna(0.0)
    return pd.Series(0.0, index=pnl_vector.index, dtype=float)


def _resolve_pnl_vector_cost_components(
    pnl_vector: pd.DataFrame, base_cost_bps: float, initial_capital: float, returns_are_net: bool
) -> Tuple[np.ndarray, np.ndarray, Any, Optional[str]]:
    gross_cols = ("daily_spot_pnl", "daily_roll_pnl", "daily_carry_pnl", "daily_curve_pnl")
    base_tc = _pnl_col_series(pnl_vector, "daily_transaction_cost")
    has_canon = float(base_tc.abs().sum()) > 1e-12 or any(c in pnl_vector.columns for c in gross_cols)
    cap = max(float(initial_capital), 1e-9)
    if has_canon:
        gross_ret = (sum(_pnl_col_series(pnl_vector, c) for c in gross_cols) / cap).to_numpy(dtype=float)
        return gross_ret, (base_tc / cap).to_numpy(dtype=float), (lambda m: float(m)), None
    strat_ret = _pnl_col_series(pnl_vector, "strategy_return")
    pos = _pnl_col_series(pnl_vector, "position")
    held = pos.shift(1).fillna(0.0)
    turnover = held.diff().abs()
    turnover.iloc[0] = abs(float(held.iloc[0]))
    base_tc_ret = (-turnover * (float(base_cost_bps) / 10000.0)).to_numpy(dtype=float)
    if returns_are_net:
        return strat_ret.to_numpy(dtype=float), base_tc_ret, (lambda m: float(m) - 1.0), None
    warn_msg = f"No daily_transaction_cost found; applying {float(base_cost_bps):.2f} bps over assumed gross returns."
    return strat_ret.to_numpy(dtype=float), base_tc_ret, (lambda m: float(m)), warn_msg


def run_cost_stress_from_pnl_vector(
    pnl_vector: pd.DataFrame,
    *,
    base_cost_bps: float = 4.5,
    multipliers: Sequence[float] = (1.0, 2.0, 3.0, 5.0),
    initial_capital: float = 100000.0,
    n_trials: int = 1,
    returns_are_net: bool = False,
) -> Dict[str, Any]:
    """Fast friction sweep directly from an existing canonical PnL vector."""
    from src.backtest.validation import deflated_sharpe_ratio

    if pnl_vector is None or pnl_vector.empty:
        return {"data_status": "UNAVAILABLE", "warning": "Empty pnl_vector.", "rows": [], "survives_2x": False, "breakeven_cost_multiplier": None}
    gross_ret, base_tc_ret, mult_fn, warn_msg = _resolve_pnl_vector_cost_components(
        pnl_vector, base_cost_bps, initial_capital, returns_are_net
    )
    rows: List[Dict[str, Any]] = []
    for mult in [float(m) for m in multipliers]:
        rets = gross_ret + mult_fn(mult) * base_tc_ret
        kpi = _compute_slice_kpis(rets)
        dsr = deflated_sharpe_ratio(rets, n_trials=max(1, int(n_trials)), annualization=252)
        rows.append({
            "multiplier": mult, "total_cost_bps": round(float(base_cost_bps) * mult, 2),
            "sharpe": kpi["sharpe"], "total_return": kpi["total_return"],
            "max_drawdown": kpi["max_drawdown"], "dsr": float(dsr.get("dsr", 0.0)),
        })
    row_2x = _pick_2x_cost_row(rows)
    return {
        "data_status": "VALID", "warning": warn_msg, "rows": rows,
        "survives_2x": bool(row_2x is not None and float(row_2x["sharpe"]) > 0.0),
        "breakeven_cost_multiplier": _estimate_breakeven_multiplier(rows),
    }


def _check_gate(
    gates: Dict[str, Dict[str, Any]], failed: List[str], name: str, passed: bool, value: Any, threshold: Any
) -> None:
    gates[name] = {"passed": bool(passed), "value": value, "threshold": threshold}
    if not passed:
        failed.append(name)


def evaluate_strategy_promotion(
    *,
    data_status: str = "VALID",
    grading: int = 1,
    is_curve_proxy: bool = False,
    n_obs: int = 0,
    sharpe: float = 0.0,
    dsr: Optional[float] = None,
    pbo: Optional[float] = None,
    plateau_score: Optional[float] = None,
    bootstrap_p_value: Optional[float] = None,
    spa_p_value: Optional[float] = None,
    randomized_wf_pct_positive: Optional[float] = None,
    cost_stress_2x_sharpe: Optional[float] = None,
    min_obs: int = 120,
) -> PromotionDecision:
    """Evaluate all institutional promotion criteria; Grading=2/DEGRADED hard-blocks."""
    gates: Dict[str, Dict[str, Any]] = {}
    failed: List[str] = []
    warns: List[str] = []
    ds_upper = str(data_status or "UNAVAILABLE").upper()
    g_int = int(grading)
    integrity_ok = (ds_upper == "VALID") and (g_int == 1) and (not bool(is_curve_proxy))
    _check_gate(gates, failed, "data_integrity", integrity_ok, {"data_status": ds_upper, "grading": g_int, "is_curve_proxy": bool(is_curve_proxy)}, "VALID & grading=1 & non-proxy")
    if not integrity_ok:
        warns.append("Data integrity gate failed (DEGRADED / grading>=2 / curve proxy hard-blocks promotion).")
    _check_gate(gates, failed, "sample_size", int(n_obs) >= int(min_obs), int(n_obs), f">= {min_obs}")
    sig_ok = (float(sharpe) > 0.0) and (bootstrap_p_value is None or float(bootstrap_p_value) < 0.05) and (spa_p_value is None or float(spa_p_value) < 0.05)
    _check_gate(gates, failed, "sharpe_and_significance", sig_ok, {"sharpe": float(sharpe), "bootstrap_p": bootstrap_p_value, "spa_p": spa_p_value}, "sharpe > 0 & p < 0.05")
    if dsr is not None:
        _check_gate(gates, failed, "dsr", math.isfinite(float(dsr)) and float(dsr) >= 0.95, float(dsr), ">= 0.95")
    if pbo is not None:
        _check_gate(gates, failed, "cscv_pbo", math.isfinite(float(pbo)) and float(pbo) < 0.25, float(pbo), "< 0.25")
    if plateau_score is not None:
        _check_gate(gates, failed, "oos_plateau", math.isfinite(float(plateau_score)) and float(plateau_score) >= 0.50, float(plateau_score), ">= 0.50")
    if randomized_wf_pct_positive is not None:
        _check_gate(gates, failed, "randomized_wf", float(randomized_wf_pct_positive) >= 0.70, float(randomized_wf_pct_positive), ">= 0.70")
    if cost_stress_2x_sharpe is not None:
        _check_gate(gates, failed, "cost_stress_2x", float(cost_stress_2x_sharpe) > 0.0, float(cost_stress_2x_sharpe), "> 0.0")
    approved = len(failed) == 0
    return PromotionDecision(
        approved=approved,
        status="APPROVED" if approved else "BLOCKED",
        data_status=ds_upper,
        grading=g_int,
        failed_gates=failed,
        gate_details=gates,
        warnings=warns,
    )
