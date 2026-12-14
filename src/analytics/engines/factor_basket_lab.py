"""Universal Cross-Sectional Factor & Carry Basket Lab Engine (Pillar 1).

Provides asset-class-agnostic cross-sectional factor ranking, vectorized (n, m)
top/bottom grid sweeps, multi-signal aggregation x position-sizing matrices,
and P&L cycle / macro-regime attribution diagnostics over ``AssetFactorPanel``.

Design invariants:
- Strictly ``t-1`` lagged weights (zero lookahead bias).
- Exact ``+1.0`` long / ``-1.0`` short leg sums for ``equal``, ``rank_linear``,
  ``inv_vol``, and ``risk_parity`` sizing (and lagged volatility-targeted
  scaling for ``target_vol``).
- Strictly Zero-Mock: fails closed on ``DataStatus.UNAVAILABLE`` / empty panels
  and never fabricates regime series when DAO inputs are absent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import logging
import time
from typing import Any, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from src.data import unified_dao
from src.data.access.types import AccessPolicy, DataStatus
from src.data.factor_panel_adapters import AssetFactorPanel

logger = logging.getLogger(__name__)

SIZING_METHODS: tuple[str, ...] = (
    "equal",
    "inv_vol",
    "target_vol",
    "rank_linear",
    "risk_parity",
)

COMBINATION_LABELS: tuple[str, ...] = (
    "Equal Z-Score Blend",
    "Rank Average Blend",
    "Rolling-IC Blend",
    "Orthogonalized Blend",
)

_VOL_FLOOR: float = 0.03
_REGIME_CACHE: dict[str, Any] = {"ts": 0.0, "frame": pd.DataFrame()}


@dataclass
class StrategyResult:
    """Complete backtest output for a single cross-sectional ranked factor basket."""

    name: str
    asset_class: str
    signal_name: str
    sizing: str
    daily_ret: pd.Series
    cum_ret: pd.Series
    price_cum_ret: pd.Series
    carry_cum_ret: pd.Series
    drawdown: pd.Series
    weights: pd.DataFrame
    per_asset_pnl: pd.Series
    metrics: dict[str, float] = field(default_factory=dict)


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return f if np.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _compute_sharpe(ret: np.ndarray) -> float:
    if ret.size < 10:
        return 0.0
    mu = float(np.mean(ret))
    sd = float(np.std(ret, ddof=1))
    if not np.isfinite(sd) or sd <= 1e-12:
        return 0.0
    return float((mu / sd) * np.sqrt(252.0))


def _rebalance_mask(index: pd.DatetimeIndex, rebal_freq: str) -> np.ndarray:
    """Return boolean mask of trading dates where new t-1 lagged weights take effect."""
    freq = str(rebal_freq or "W").upper().strip()
    n = len(index)
    if n == 0:
        return np.zeros(0, dtype=bool)
    if freq in ("D", "DAILY"):
        return np.ones(n, dtype=bool)
    if freq in ("M", "ME", "MONTHLY"):
        periods = index.to_period("M")
    else:
        periods = index.to_period("W")
    mask = np.zeros(n, dtype=bool)
    mask[0] = True
    if n > 1:
        mask[1:] = periods[1:] != periods[:-1]
    return mask


def _erc_weights(cov: np.ndarray, max_iter: int = 20) -> np.ndarray:
    """Fast Equal Risk Contribution (risk parity) positive weights summing to 1."""
    k = cov.shape[0]
    if k <= 1:
        return np.ones(k, dtype=float)
    diag = np.diag(cov).copy()
    diag = np.where(np.isfinite(diag) & (diag > 1e-10), diag, 1e-4)
    # Regularize lightly for numerical stability on singular windows
    reg_cov = np.where(np.isfinite(cov), cov, 0.0)
    reg_cov = 0.90 * reg_cov + 0.10 * np.diag(diag)
    w = 1.0 / np.sqrt(diag)
    w_sum = float(np.sum(w))
    if w_sum <= 1e-12:
        return np.full(k, 1.0 / k, dtype=float)
    w /= w_sum
    target_rc = 1.0 / float(k)
    for _ in range(max_iter):
        mrc = reg_cov @ w
        port_var = float(w @ mrc)
        if not np.isfinite(port_var) or port_var <= 1e-14:
            break
        rc = (w * mrc) / port_var
        rc = np.maximum(rc, 1e-12)
        step = np.power(target_rc / rc, 0.5)
        w = np.maximum(w * step, 1e-8)
        w /= float(np.sum(w))
    return w


def _leg_weights(
    indices: np.ndarray,
    *,
    sizing: str,
    vol_row: np.ndarray,
    cov_mat: Optional[np.ndarray],
    sign: float,
) -> np.ndarray:
    """Compute signed weights for one leg (long sign=+1, short sign=-1) summing to sign * 1.0."""
    m = len(indices)
    if m == 0:
        return np.zeros(0, dtype=float)
    mode = str(sizing or "equal").lower().strip()
    if mode == "equal":
        w = np.full(m, 1.0 / float(m), dtype=float)
    elif mode == "rank_linear":
        # Indices are ordered strongest-conviction first -> highest rank gets largest weight
        ranks = np.arange(m, 0, -1, dtype=float)
        w = ranks / float(np.sum(ranks))
    elif mode in ("inv_vol", "target_vol"):
        vols = np.where(np.isfinite(vol_row[indices]) & (vol_row[indices] > _VOL_FLOOR), vol_row[indices], np.nan)
        med = float(np.nanmedian(vols)) if np.any(np.isfinite(vols)) else 0.10
        vols = np.where(np.isfinite(vols), vols, max(med, _VOL_FLOOR))
        inv_v = 1.0 / np.maximum(vols, _VOL_FLOOR)
        w = inv_v / float(np.sum(inv_v))
    elif mode == "risk_parity":
        if cov_mat is not None and cov_mat.shape[0] > int(np.max(indices)):
            sub_cov = cov_mat[np.ix_(indices, indices)]
            w = _erc_weights(sub_cov)
        else:
            vols = np.where(np.isfinite(vol_row[indices]) & (vol_row[indices] > _VOL_FLOOR), vol_row[indices], 0.10)
            inv_v = 1.0 / np.maximum(vols, _VOL_FLOOR)
            w = inv_v / float(np.sum(inv_v))
    else:
        w = np.full(m, 1.0 / float(m), dtype=float)
    return sign * w


def _empty_strategy_result(
    name: str,
    asset_class: str,
    signal_name: str,
    sizing: str,
) -> StrategyResult:
    empty_s = pd.Series(dtype=float)
    return StrategyResult(
        name=name,
        asset_class=asset_class,
        signal_name=signal_name,
        sizing=sizing,
        daily_ret=empty_s,
        cum_ret=empty_s,
        price_cum_ret=empty_s,
        carry_cum_ret=empty_s,
        drawdown=empty_s,
        weights=pd.DataFrame(),
        per_asset_pnl=empty_s,
        metrics={
            "sharpe": 0.0,
            "cagr_pct": 0.0,
            "ann_vol_pct": 0.0,
            "max_dd_pct": 0.0,
            "calmar": 0.0,
            "hit_rate_pct": 0.0,
            "turnover_pa": 0.0,
            "avg_gross_lev": 0.0,
            "price_contrib_pct": 0.0,
            "carry_contrib_pct": 0.0,
            "is_sharpe": 0.0,
            "oos_sharpe": 0.0,
            "n_days": 0.0,
        },
    )


def _compute_metrics_from_arrays(
    net_ret: np.ndarray,
    price_ret: np.ndarray,
    carry_ret: np.ndarray,
    turnover: np.ndarray,
    gross_lev: np.ndarray,
) -> dict[str, float]:
    """Compute institutional performance metrics + 60/40 IS/OOS Sharpe split."""
    active_idx = np.flatnonzero(gross_lev > 1e-9)
    if active_idx.size < 10:
        return {
            "sharpe": 0.0,
            "cagr_pct": 0.0,
            "ann_vol_pct": 0.0,
            "max_dd_pct": 0.0,
            "calmar": 0.0,
            "hit_rate_pct": 0.0,
            "turnover_pa": 0.0,
            "avg_gross_lev": 0.0,
            "price_contrib_pct": 0.0,
            "carry_contrib_pct": 0.0,
            "is_sharpe": 0.0,
            "oos_sharpe": 0.0,
            "n_days": float(active_idx.size),
        }

    start_i = int(active_idx[0])
    r = net_ret[start_i:]
    p = price_ret[start_i:]
    c = carry_ret[start_i:]
    to = turnover[start_i:]
    gl = gross_lev[start_i:]
    n = r.size

    eq = np.cumprod(1.0 + np.clip(r, -0.95, 5.0))
    peak = np.maximum.accumulate(eq)
    dd = (eq / np.maximum(peak, 1e-12)) - 1.0
    max_dd = float(np.min(dd))

    years = max(float(n) / 252.0, 1.0 / 252.0)
    total_growth = float(eq[-1])
    cagr = (total_growth ** (1.0 / years) - 1.0) if total_growth > 0.0 else -1.0
    ann_vol = float(np.std(r, ddof=1) * np.sqrt(252.0)) if n > 1 else 0.0
    sharpe = _compute_sharpe(r)
    calmar = float(cagr / abs(max_dd)) if abs(max_dd) > 1e-6 else 0.0
    hit_rate = float(np.mean(r > 0.0))
    turnover_pa = float(np.mean(to) * 252.0)
    avg_gross = float(np.mean(gl))

    price_cum = float(np.prod(1.0 + np.clip(p, -0.95, 5.0)) - 1.0)
    carry_cum = float(np.prod(1.0 + np.clip(c, -0.95, 5.0)) - 1.0)

    split = max(10, int(n * 0.6))
    is_sharpe = _compute_sharpe(r[:split]) if split >= 10 else 0.0
    oos_sharpe = _compute_sharpe(r[split:]) if (n - split) >= 10 else 0.0

    return {
        "sharpe": round(_safe_float(sharpe), 4),
        "cagr_pct": round(_safe_float(cagr * 100.0), 2),
        "ann_vol_pct": round(_safe_float(ann_vol * 100.0), 2),
        "max_dd_pct": round(_safe_float(max_dd * 100.0), 2),
        "calmar": round(_safe_float(calmar), 4),
        "hit_rate_pct": round(_safe_float(hit_rate * 100.0), 2),
        "turnover_pa": round(_safe_float(turnover_pa), 2),
        "avg_gross_lev": round(_safe_float(avg_gross), 3),
        "price_contrib_pct": round(_safe_float(price_cum * 100.0), 2),
        "carry_contrib_pct": round(_safe_float(carry_cum * 100.0), 2),
        "is_sharpe": round(_safe_float(is_sharpe), 4),
        "oos_sharpe": round(_safe_float(oos_sharpe), 4),
        "n_days": float(n),
    }


def _cs_zscore(df: pd.DataFrame) -> pd.DataFrame:
    """Row-wise cross-sectional z-score clipped to [-3, 3] (zero lookahead, zero empty-slice warnings)."""
    vals = df.to_numpy(dtype=float)
    valid = np.isfinite(vals)
    cnt = valid.sum(axis=1, keepdims=True)
    safe_vals = np.where(valid, vals, 0.0)
    mu = np.where(cnt > 0, safe_vals.sum(axis=1, keepdims=True) / np.maximum(cnt, 1), np.nan)
    diff = np.where(valid, vals - mu, 0.0)
    var = np.where(cnt > 1, (diff * diff).sum(axis=1, keepdims=True) / np.maximum(cnt - 1, 1), np.nan)
    sd = np.sqrt(np.maximum(var, 0.0))
    sd = np.where((~np.isfinite(sd)) | (sd <= 1e-12), np.nan, sd)
    with np.errstate(all="ignore"):
        z = np.where(valid & np.isfinite(sd), np.clip((vals - mu) / sd, -3.0, 3.0), np.nan)
    return pd.DataFrame(z, index=df.index, columns=df.columns, dtype=float)


def _cs_rank_centered(df: pd.DataFrame) -> pd.DataFrame:
    """Row-wise cross-sectional percentile rank centered in [-1, +1]."""
    pct = df.rank(axis=1, pct=True)
    return (2.0 * pct - 1.0).astype(float)


def _build_combined_signals(
    panel: AssetFactorPanel,
    signal_names: Sequence[str],
) -> dict[str, pd.DataFrame]:
    """Construct individual + 4 academic cross-sectional blended signal matrices (strictly causal)."""
    valid_names = [s for s in signal_names if s in panel.signals and not panel.signals[s].empty]
    out: dict[str, pd.DataFrame] = {}
    for name in valid_names:
        out[name] = panel.signals[name]

    if len(valid_names) < 2:
        return out

    idx = panel.total_ret.index
    cols = panel.assets
    z_frames = [_cs_zscore(panel.signals[s].reindex(index=idx, columns=cols)) for s in valid_names]
    r_frames = [_cs_rank_centered(panel.signals[s].reindex(index=idx, columns=cols)) for s in valid_names]

    # 1. Equal Z-Score Blend
    z_stack = np.stack([f.to_numpy(dtype=float) for f in z_frames], axis=0)
    z_valid = np.isfinite(z_stack)
    z_cnt = z_valid.sum(axis=0)
    eq_z = np.where(z_cnt > 0, np.where(z_valid, z_stack, 0.0).sum(axis=0) / np.maximum(z_cnt, 1), np.nan)
    out["Equal Z-Score Blend"] = pd.DataFrame(eq_z, index=idx, columns=cols, dtype=float)

    # 2. Rank Average Blend
    r_stack = np.stack([f.to_numpy(dtype=float) for f in r_frames], axis=0)
    r_valid = np.isfinite(r_stack)
    r_cnt = r_valid.sum(axis=0)
    eq_r = np.where(r_cnt > 0, np.where(r_valid, r_stack, 0.0).sum(axis=0) / np.maximum(r_cnt, 1), np.nan)
    out["Rank Average Blend"] = pd.DataFrame(eq_r, index=idx, columns=cols, dtype=float)

    # 3. Rolling-IC Blend (strictly causal: uses signal(t-6) vs realized 5d return ending at t-1)
    fwd_5d_realized = panel.total_ret.rolling(5, min_periods=3).sum().shift(1)
    ic_series_list: list[pd.Series] = []
    for f_z in z_frames:
        sig_lag6 = f_z.shift(6)
        s_arr = sig_lag6.to_numpy(dtype=float)
        y_arr = fwd_5d_realized.to_numpy(dtype=float)
        mask = np.isfinite(s_arr) & np.isfinite(y_arr)
        cnt = mask.sum(axis=1, keepdims=True)
        safe_cnt = np.maximum(cnt, 1)
        s_safe = np.where(mask, s_arr, 0.0)
        y_safe = np.where(mask, y_arr, 0.0)
        s_mu = s_safe.sum(axis=1, keepdims=True) / safe_cnt
        y_mu = y_safe.sum(axis=1, keepdims=True) / safe_cnt
        s_dm = np.where(mask, s_arr - s_mu, 0.0)
        y_dm = np.where(mask, y_arr - y_mu, 0.0)
        num = (s_dm * y_dm).sum(axis=1)
        den = np.sqrt((s_dm * s_dm).sum(axis=1) * (y_dm * y_dm).sum(axis=1))
        ic_daily = np.where((cnt[:, 0] >= 4) & (den > 1e-12), num / np.maximum(den, 1e-12), np.nan)
        ic_roll = pd.Series(ic_daily, index=idx).rolling(63, min_periods=15).mean()
        ic_series_list.append(ic_roll)

    ic_mat = np.column_stack([s.to_numpy(dtype=float) for s in ic_series_list])
    # Strictly positive floor so blend stays active when trailing IC is noisy/negative
    w_ic = np.where(np.isfinite(ic_mat), np.maximum(ic_mat, 0.0) + 0.05, 0.05)
    w_ic = w_ic / np.sum(w_ic, axis=1, keepdims=True)
    # Weighted mean ignoring NaNs per asset
    weighted_num = np.zeros_like(z_stack[0])
    weighted_den = np.zeros_like(z_stack[0])
    for k_idx in range(len(z_frames)):
        wk = w_ic[:, k_idx : k_idx + 1]
        zk = z_stack[k_idx]
        valid_k = np.isfinite(zk)
        weighted_num += np.where(valid_k, wk * zk, 0.0)
        weighted_den += np.where(valid_k, wk, 0.0)
    ic_blend = np.where(weighted_den > 1e-12, weighted_num / np.maximum(weighted_den, 1e-12), np.nan)
    out["Rolling-IC Blend"] = pd.DataFrame(ic_blend, index=idx, columns=cols, dtype=float)

    # 4. Orthogonalized Blend (cross-sectional Gram-Schmidt per date so collinear signals don't double-count)
    orth_stack = np.full_like(z_stack, np.nan)
    orth_stack[0] = z_stack[0]
    for k_idx in range(1, len(z_frames)):
        yk = z_stack[k_idx].copy()
        for j_idx in range(k_idx):
            xj = orth_stack[j_idx]
            valid = np.isfinite(yk) & np.isfinite(xj)
            dot_xy = np.where(valid, yk * xj, 0.0).sum(axis=1, keepdims=True)
            dot_xx = np.where(valid, xj * xj, 0.0).sum(axis=1, keepdims=True)
            beta = np.where(dot_xx > 1e-10, dot_xy / np.maximum(dot_xx, 1e-10), 0.0)
            yk = np.where(valid, yk - beta * xj, yk)
        # Re-standardize residual cross-sectionally without empty-slice warnings
        v_y = np.isfinite(yk)
        c_y = v_y.sum(axis=1, keepdims=True)
        mu_y = np.where(c_y > 0, np.where(v_y, yk, 0.0).sum(axis=1, keepdims=True) / np.maximum(c_y, 1), np.nan)
        dy = np.where(v_y, yk - mu_y, 0.0)
        var_y = np.where(c_y > 1, (dy * dy).sum(axis=1, keepdims=True) / np.maximum(c_y - 1, 1), np.nan)
        sd_y = np.sqrt(np.maximum(var_y, 0.0))
        sd_y = np.where((~np.isfinite(sd_y)) | (sd_y <= 1e-12), np.nan, sd_y)
        with np.errstate(all="ignore"):
            orth_stack[k_idx] = np.where(v_y & np.isfinite(sd_y), np.clip((yk - mu_y) / sd_y, -3.0, 3.0), np.nan)
    o_valid = np.isfinite(orth_stack)
    o_cnt = o_valid.sum(axis=0)
    orth_blend = np.where(o_cnt > 0, np.where(o_valid, orth_stack, 0.0).sum(axis=0) / np.maximum(o_cnt, 1), np.nan)
    out["Orthogonalized Blend"] = pd.DataFrame(orth_blend, index=idx, columns=cols, dtype=float)
    return out


def _load_regime_series_readonly(
    start_d: date,
    end_d: date,
    *,
    data_access: Any = unified_dao,
) -> pd.DataFrame:
    """Load real VIX, DXY, US 2Y, and Macro Regime series read-only from DAO (zero mocks, 10m cached)."""
    now = time.time()
    cached_df = _REGIME_CACHE.get("frame")
    if (
        data_access is unified_dao
        and isinstance(cached_df, pd.DataFrame)
        and not cached_df.empty
        and (now - float(_REGIME_CACHE.get("ts", 0.0))) < 600.0
    ):
        return cached_df.copy()

    out = pd.DataFrame()
    if data_access is not None and hasattr(data_access, "market"):
        symbols = ("VIX Index", "DXY Curncy", "USGG2YR Index")
        try:
            res = data_access.market.history(
                symbols=symbols,
                start=start_d - timedelta(days=120),
                end=end_d,
                fields=("close_price",),
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=datetime.now(timezone.utc),
            )
            raw = getattr(res, "data", None)
            if isinstance(raw, pd.DataFrame) and not raw.empty:
                df = raw.copy()
                if isinstance(df.columns, pd.MultiIndex):
                    if "close_price" in df.columns.get_level_values(-1):
                        df = df.xs("close_price", axis=1, level=-1)
                    else:
                        df.columns = [c[0] for c in df.columns]
                df.index = pd.to_datetime(df.index, errors="coerce")
                df = df.loc[df.index.notna()].apply(pd.to_numeric, errors="coerce").sort_index()
                out = df
        except Exception as exc:
            logger.debug("Optional regime market series unavailable: %s", exc)

    # Optional MacroMonitorEngine regime probabilities (read-only, never blocking/fabricating)
    try:
        from src.analytics.engines.macro_monitor_engine import MacroMonitorEngine

        reg_df = MacroMonitorEngine.get_regime_probabilities(1260, data_access=data_access if data_access is not unified_dao else None)
        if isinstance(reg_df, pd.DataFrame) and not reg_df.empty and "Dominant_Regime" in reg_df.columns:
            reg_s = reg_df["Dominant_Regime"].copy()
            reg_s.index = pd.to_datetime(reg_s.index, errors="coerce")
            reg_s = reg_s.loc[reg_s.index.notna()]
            if out.empty:
                out = pd.DataFrame({"Macro_Regime": reg_s})
            else:
                out = out.join(reg_s.rename("Macro_Regime"), how="outer")
    except Exception as exc:
        logger.debug("Optional macro regime probabilities unavailable: %s", exc)

    if data_access is unified_dao and not out.empty:
        _REGIME_CACHE["ts"] = now
        _REGIME_CACHE["frame"] = out.copy()
    return out


class FactorBasketLab:
    """Universal Cross-Sectional Factor & Carry Basket Engine across all asset classes."""

    @staticmethod
    def _precompute_rebal_covs(
        panel: AssetFactorPanel,
        rebal_idx: np.ndarray,
    ) -> dict[int, Optional[np.ndarray]]:
        """Precompute strictly t-1 lagged 63D annualized covariance matrices on rebalance dates."""
        assets = panel.assets
        ret_lag = panel.total_ret[assets].shift(1).to_numpy(dtype=float)
        ret_lag = np.where(np.isfinite(ret_lag), ret_lag, 0.0)
        out: dict[int, Optional[np.ndarray]] = {}
        for t in rebal_idx:
            t_int = int(t)
            if t_int < 20:
                out[t_int] = None
                continue
            sub_r = ret_lag[max(0, t_int - 63) : t_int + 1]
            if sub_r.shape[0] >= 10:
                cov_mat = np.cov(sub_r, rowvar=False) * 252.0
                if cov_mat.ndim == 0:
                    cov_mat = np.array([[float(cov_mat)]])
                out[t_int] = cov_mat
            else:
                out[t_int] = None
        return out

    @staticmethod
    def _build_weights_matrix(
        panel: AssetFactorPanel,
        signal_df: pd.DataFrame,
        *,
        top_n: int = 3,
        bottom_n: int = 3,
        rebal_freq: str = "W",
        sizing: str = "equal",
        target_vol: float = 0.10,
        precomputed_covs: Optional[dict[int, Optional[np.ndarray]]] = None,
    ) -> pd.DataFrame:
        """Build strictly t-1 lagged (T x K) portfolio weight matrix for a single signal."""
        idx = panel.total_ret.index
        assets = panel.assets
        n_t = len(idx)
        n_a = len(assets)
        if n_t == 0 or n_a < 2:
            return pd.DataFrame(0.0, index=idx, columns=assets, dtype=float)

        # Strict t-1 lag: decision for day t uses ONLY information observed at close of t-1
        sig_lag = signal_df.reindex(index=idx, columns=assets).shift(1).to_numpy(dtype=float)
        vol_lag = panel.vol_21d.reindex(index=idx, columns=assets).shift(1).to_numpy(dtype=float)
        rebal_idx = np.flatnonzero(_rebalance_mask(idx, rebal_freq))
        rebal_spans = np.diff(np.append(rebal_idx, n_t))

        mode = str(sizing or "equal").lower().strip()
        need_cov = mode == "risk_parity"
        cov_map = precomputed_covs
        if need_cov and cov_map is None:
            cov_map = FactorBasketLab._precompute_rebal_covs(panel, rebal_idx)

        n_reb = len(rebal_idx)
        w_reb = np.zeros((n_reb, n_a), dtype=float)
        top_n_req = max(0, int(top_n))
        bot_n_req = max(0, int(bottom_n))

        for r_i, t in enumerate(rebal_idx):
            t_int = int(t)
            row = sig_lag[t_int]
            valid = np.flatnonzero(np.isfinite(row))
            k_val = valid.size
            if k_val < 2 or (top_n_req == 0 and bot_n_req == 0):
                continue
            order = valid[np.argsort(row[valid], kind="mergesort")]
            if top_n_req + bot_n_req > k_val:
                n_long = min(top_n_req, k_val // 2)
                n_short = min(bot_n_req, k_val - n_long)
            else:
                n_long = top_n_req
                n_short = bot_n_req

            cov_mat = cov_map.get(t_int) if (need_cov and cov_map is not None) else None
            if n_long > 0:
                long_idx = order[-n_long:][::-1]
                w_reb[r_i, long_idx] = _leg_weights(
                    long_idx,
                    sizing=mode,
                    vol_row=vol_lag[t_int],
                    cov_mat=cov_mat,
                    sign=1.0,
                )
            if n_short > 0:
                short_idx = order[:n_short]
                w_reb[r_i, short_idx] = _leg_weights(
                    short_idx,
                    sizing=mode,
                    vol_row=vol_lag[t_int],
                    cov_mat=cov_mat,
                    sign=-1.0,
                )

        w_mat = np.repeat(w_reb, rebal_spans, axis=0)

        # Lagged target-volatility overlay (uses only returns realized strictly through t-1)
        if mode == "target_vol":
            tot_arr = np.where(np.isfinite(panel.total_ret[assets].to_numpy(dtype=float)), panel.total_ret[assets].to_numpy(dtype=float), 0.0)
            base_ret = np.sum(w_mat * tot_arr, axis=1)
            base_s = pd.Series(base_ret, index=idx, dtype=float)
            est_vol = (base_s.rolling(63, min_periods=20).std() * np.sqrt(252.0)).shift(1)
            scale = (float(target_vol) / est_vol.clip(lower=0.02)).clip(lower=0.25, upper=3.0).fillna(1.0).to_numpy(dtype=float)
            w_mat = w_mat * scale[:, None]

        return pd.DataFrame(w_mat, index=idx, columns=assets, dtype=float)

    @classmethod
    def _evaluate_signal_frame(
        cls,
        panel: AssetFactorPanel,
        signal_df: pd.DataFrame,
        *,
        name: str,
        signal_name: str,
        top_n: int = 3,
        bottom_n: int = 3,
        rebal_freq: str = "W",
        sizing: str = "equal",
        target_vol: float = 0.10,
        tc_bps: float = 2.0,
        precomputed_covs: Optional[dict[int, Optional[np.ndarray]]] = None,
    ) -> StrategyResult:
        if (
            panel is None
            or panel.data_status == DataStatus.UNAVAILABLE
            or panel.total_ret.empty
            or signal_df is None
            or signal_df.empty
        ):
            return _empty_strategy_result(name, getattr(panel, "asset_class", ""), signal_name, sizing)

        weights = cls._build_weights_matrix(
            panel,
            signal_df,
            top_n=top_n,
            bottom_n=bottom_n,
            rebal_freq=rebal_freq,
            sizing=sizing,
            target_vol=target_vol,
            precomputed_covs=precomputed_covs,
        )
        idx = panel.total_ret.index
        assets = panel.assets
        w_arr = weights.to_numpy(dtype=float)
        tot_arr = np.where(np.isfinite(panel.total_ret[assets].to_numpy(dtype=float)), panel.total_ret[assets].to_numpy(dtype=float), 0.0)
        prc_arr = np.where(np.isfinite(panel.price_ret[assets].to_numpy(dtype=float)), panel.price_ret[assets].to_numpy(dtype=float), 0.0)
        car_arr = np.where(np.isfinite(panel.carry_ret[assets].to_numpy(dtype=float)), panel.carry_ret[assets].to_numpy(dtype=float), 0.0)

        w_prev = np.vstack([np.zeros((1, w_arr.shape[1]), dtype=float), w_arr[:-1]])
        dw_abs = np.abs(w_arr - w_prev)
        turnover_daily = np.sum(dw_abs, axis=1)
        tc_rate = float(tc_bps) / 10000.0
        tc_daily = turnover_daily * tc_rate

        price_daily = np.sum(w_arr * prc_arr, axis=1)
        carry_daily = np.sum(w_arr * car_arr, axis=1)
        gross_daily = np.sum(w_arr * tot_arr, axis=1)
        net_daily = gross_daily - tc_daily
        gross_lev = np.sum(np.abs(w_arr), axis=1)

        cum_ret = np.cumprod(1.0 + np.clip(net_daily, -0.95, 5.0)) - 1.0
        price_cum = np.cumprod(1.0 + np.clip(price_daily, -0.95, 5.0)) - 1.0
        carry_cum = np.cumprod(1.0 + np.clip(carry_daily, -0.95, 5.0)) - 1.0
        eq = 1.0 + cum_ret
        peak = np.maximum.accumulate(eq)
        drawdown = (eq / np.maximum(peak, 1e-12)) - 1.0

        per_asset_arr = np.sum(w_arr * tot_arr - dw_abs * tc_rate, axis=0)
        per_asset_pnl = pd.Series(per_asset_arr, index=assets, dtype=float).sort_values(ascending=False)

        metrics = _compute_metrics_from_arrays(
            net_ret=net_daily,
            price_ret=price_daily,
            carry_ret=carry_daily,
            turnover=turnover_daily,
            gross_lev=gross_lev,
        )
        return StrategyResult(
            name=name,
            asset_class=panel.asset_class,
            signal_name=signal_name,
            sizing=sizing,
            daily_ret=pd.Series(net_daily, index=idx, name=name, dtype=float),
            cum_ret=pd.Series(cum_ret, index=idx, name=name, dtype=float),
            price_cum_ret=pd.Series(price_cum, index=idx, name=f"{name}_price", dtype=float),
            carry_cum_ret=pd.Series(carry_cum, index=idx, name=f"{name}_carry", dtype=float),
            drawdown=pd.Series(drawdown, index=idx, name=f"{name}_dd", dtype=float),
            weights=weights,
            per_asset_pnl=per_asset_pnl,
            metrics=metrics,
        )

    @classmethod
    def run_ranked_basket(
        cls,
        panel: AssetFactorPanel,
        signal_name: str,
        *,
        top_n: int = 3,
        bottom_n: int = 3,
        rebal_freq: str = "W",
        sizing: str = "equal",
        target_vol: float = 0.10,
        tc_bps: float = 2.0,
    ) -> StrategyResult:
        """Run a single cross-sectional top-N long / bottom-M short ranked factor basket."""
        label = f"{signal_name} (L{top_n}/S{bottom_n}, {sizing})"
        if (
            panel is None
            or panel.data_status == DataStatus.UNAVAILABLE
            or signal_name not in panel.signals
        ):
            return _empty_strategy_result(label, getattr(panel, "asset_class", ""), signal_name, sizing)
        return cls._evaluate_signal_frame(
            panel,
            panel.signals[signal_name],
            name=label,
            signal_name=signal_name,
            top_n=top_n,
            bottom_n=bottom_n,
            rebal_freq=rebal_freq,
            sizing=sizing,
            target_vol=target_vol,
            tc_bps=tc_bps,
        )

    @classmethod
    def sweep_top_bottom_grid(
        cls,
        panel: AssetFactorPanel,
        signal_name: str,
        *,
        n_range: Sequence[int] = (1, 2, 3, 4, 5),
        m_range: Sequence[int] = (1, 2, 3, 4, 5),
        rebal_freq: str = "W",
        sizing: str = "equal",
        target_vol: float = 0.10,
        tc_bps: float = 2.0,
    ) -> pd.DataFrame:
        """Vectorized 25-cell (n, m) top/bottom grid sweep returning performance & IS/OOS Sharpe."""
        cols_out = [
            "n", "m", "sharpe", "cagr_pct", "max_dd_pct", "calmar",
            "ann_vol_pct", "turnover_pa", "hit_rate_pct", "is_sharpe", "oos_sharpe",
        ]
        if (
            panel is None
            or panel.data_status == DataStatus.UNAVAILABLE
            or panel.total_ret.empty
            or signal_name not in panel.signals
        ):
            return pd.DataFrame(columns=cols_out)

        idx = panel.total_ret.index
        assets = panel.assets
        n_t, n_a = len(idx), len(assets)
        if n_t < 20 or n_a < 2:
            return pd.DataFrame(columns=cols_out)

        # Precompute lagged arrays & rebalance rank order ONCE across all 25 cells
        sig_lag = panel.signals[signal_name].reindex(index=idx, columns=assets).shift(1).to_numpy(dtype=float)
        vol_lag = panel.vol_21d.reindex(index=idx, columns=assets).shift(1).to_numpy(dtype=float)
        ret_lag = panel.total_ret[assets].shift(1).to_numpy(dtype=float)
        tot_arr = np.where(np.isfinite(panel.total_ret[assets].to_numpy(dtype=float)), panel.total_ret[assets].to_numpy(dtype=float), 0.0)
        prc_arr = np.where(np.isfinite(panel.price_ret[assets].to_numpy(dtype=float)), panel.price_ret[assets].to_numpy(dtype=float), 0.0)
        car_arr = np.where(np.isfinite(panel.carry_ret[assets].to_numpy(dtype=float)), panel.carry_ret[assets].to_numpy(dtype=float), 0.0)

        rebal_idx = np.flatnonzero(_rebalance_mask(idx, rebal_freq))
        # Repeat counts for fast O(T) ffill from rebalance dates
        rebal_spans = np.diff(np.append(rebal_idx, n_t))
        mode = str(sizing or "equal").lower().strip()
        need_cov = mode == "risk_parity"
        tc_rate = float(tc_bps) / 10000.0

        # Pre-sort valid asset indices and optional covariance per rebalance date
        rebal_orders: list[np.ndarray] = []
        rebal_vols: list[np.ndarray] = []
        rebal_covs: list[Optional[np.ndarray]] = []
        for t in rebal_idx:
            row = sig_lag[t]
            valid = np.flatnonzero(np.isfinite(row))
            if valid.size >= 2:
                order = valid[np.argsort(row[valid], kind="mergesort")]
            else:
                order = np.zeros(0, dtype=int)
            rebal_orders.append(order)
            rebal_vols.append(vol_lag[t])
            if need_cov and t >= 20 and order.size >= 2:
                sub_r = ret_lag[max(0, t - 63) : t + 1]
                sub_r = np.where(np.isfinite(sub_r), sub_r, 0.0)
                c_mat = np.cov(sub_r, rowvar=False) * 252.0 if sub_r.shape[0] >= 10 else None
                rebal_covs.append(c_mat)
            else:
                rebal_covs.append(None)

        n_reb = len(rebal_idx)
        rows: list[dict[str, float | int]] = []
        for top_n in n_range:
            for bot_n in m_range:
                w_reb = np.zeros((n_reb, n_a), dtype=float)
                tn = max(0, int(top_n))
                bn = max(0, int(bot_n))
                for r_i, order in enumerate(rebal_orders):
                    k_val = order.size
                    if k_val < 2 or (tn == 0 and bn == 0):
                        continue
                    if tn + bn > k_val:
                        n_l = min(tn, k_val // 2)
                        n_s = min(bn, k_val - n_l)
                    else:
                        n_l = tn
                        n_s = bn
                    if n_l > 0:
                        l_idx = order[-n_l:][::-1]
                        w_reb[r_i, l_idx] = _leg_weights(
                            l_idx, sizing=mode, vol_row=rebal_vols[r_i], cov_mat=rebal_covs[r_i], sign=1.0
                        )
                    if n_s > 0:
                        s_idx = order[:n_s]
                        w_reb[r_i, s_idx] = _leg_weights(
                            s_idx, sizing=mode, vol_row=rebal_vols[r_i], cov_mat=rebal_covs[r_i], sign=-1.0
                        )

                w_mat = np.repeat(w_reb, rebal_spans, axis=0)
                if mode == "target_vol":
                    base_ret = np.sum(w_mat * tot_arr, axis=1)
                    est_vol = (pd.Series(base_ret).rolling(63, min_periods=20).std() * np.sqrt(252.0)).shift(1)
                    scale = (float(target_vol) / est_vol.clip(lower=0.02)).clip(lower=0.25, upper=3.0).fillna(1.0).to_numpy(dtype=float)
                    w_mat = w_mat * scale[:, None]

                w_prev = np.vstack([np.zeros((1, n_a), dtype=float), w_mat[:-1]])
                turnover = np.sum(np.abs(w_mat - w_prev), axis=1)
                net_ret = np.sum(w_mat * tot_arr, axis=1) - turnover * tc_rate
                prc_ret = np.sum(w_mat * prc_arr, axis=1)
                car_ret = np.sum(w_mat * car_arr, axis=1)
                gross_lev = np.sum(np.abs(w_mat), axis=1)
                m = _compute_metrics_from_arrays(net_ret, prc_ret, car_ret, turnover, gross_lev)
                rows.append({
                    "n": int(top_n),
                    "m": int(bot_n),
                    "sharpe": m["sharpe"],
                    "cagr_pct": m["cagr_pct"],
                    "max_dd_pct": m["max_dd_pct"],
                    "calmar": m["calmar"],
                    "ann_vol_pct": m["ann_vol_pct"],
                    "turnover_pa": m["turnover_pa"],
                    "hit_rate_pct": m["hit_rate_pct"],
                    "is_sharpe": m["is_sharpe"],
                    "oos_sharpe": m["oos_sharpe"],
                })

        return pd.DataFrame(rows, columns=cols_out)

    @classmethod
    def compare_aggregation_and_sizing(
        cls,
        panel: AssetFactorPanel,
        signal_names: Optional[Sequence[str]] = None,
        *,
        best_n: int = 3,
        best_m: int = 3,
        rebal_freq: str = "W",
        target_vol: float = 0.10,
        tc_bps: float = 2.0,
        sizing_methods: Sequence[str] = SIZING_METHODS,
    ) -> dict[str, Any]:
        """Evaluate full matrix of signal combinations (individual + 4 blends) x sizing methods."""
        if panel is None or panel.data_status == DataStatus.UNAVAILABLE or panel.total_ret.empty:
            return {
                "summary_df": pd.DataFrame(),
                "sharpe_pivot": pd.DataFrame(),
                "strategies": {},
                "best_key": "",
                "best_strategy": None,
                "combination_names": [],
                "sizing_methods": list(sizing_methods),
            }

        chosen = list(signal_names) if signal_names else list(panel.signals.keys())
        combined_map = _build_combined_signals(panel, chosen)
        if not combined_map:
            return {
                "summary_df": pd.DataFrame(),
                "sharpe_pivot": pd.DataFrame(),
                "strategies": {},
                "best_key": "",
                "best_strategy": None,
                "combination_names": [],
                "sizing_methods": list(sizing_methods),
            }

        summary_rows: list[dict[str, Any]] = []
        strategies: dict[str, StrategyResult] = {}
        best_key = ""
        best_sharpe = -1e9
        best_strat: Optional[StrategyResult] = None

        rebal_idx = np.flatnonzero(_rebalance_mask(panel.total_ret.index, rebal_freq))
        precomputed_covs = (
            cls._precompute_rebal_covs(panel, rebal_idx)
            if any(str(s).lower().strip() == "risk_parity" for s in sizing_methods)
            else None
        )

        for combo_name, sig_df in combined_map.items():
            for sz in sizing_methods:
                key = f"{combo_name} | {sz}"
                res = cls._evaluate_signal_frame(
                    panel,
                    sig_df,
                    name=key,
                    signal_name=combo_name,
                    top_n=best_n,
                    bottom_n=best_m,
                    rebal_freq=rebal_freq,
                    sizing=sz,
                    target_vol=target_vol,
                    tc_bps=tc_bps,
                    precomputed_covs=precomputed_covs,
                )
                strategies[key] = res
                m = res.metrics
                summary_rows.append({
                    "combination": combo_name,
                    "sizing": sz,
                    "sharpe": m["sharpe"],
                    "cagr_pct": m["cagr_pct"],
                    "max_dd_pct": m["max_dd_pct"],
                    "calmar": m["calmar"],
                    "ann_vol_pct": m["ann_vol_pct"],
                    "turnover_pa": m["turnover_pa"],
                    "hit_rate_pct": m["hit_rate_pct"],
                    "is_sharpe": m["is_sharpe"],
                    "oos_sharpe": m["oos_sharpe"],
                    "price_contrib_pct": m["price_contrib_pct"],
                    "carry_contrib_pct": m["carry_contrib_pct"],
                })
                if m["sharpe"] > best_sharpe:
                    best_sharpe = m["sharpe"]
                    best_key = key
                    best_strat = res

        summary_df = pd.DataFrame(summary_rows)
        combo_order = list(combined_map.keys())
        sz_order = list(sizing_methods)
        sharpe_pivot = (
            summary_df.pivot(index="combination", columns="sizing", values="sharpe")
            .reindex(index=combo_order, columns=sz_order)
        )
        return {
            "summary_df": summary_df,
            "sharpe_pivot": sharpe_pivot,
            "strategies": strategies,
            "best_key": best_key,
            "best_strategy": best_strat,
            "combination_names": combo_order,
            "sizing_methods": sz_order,
        }

    @staticmethod
    def _extract_drawdown_episodes(dd_series: pd.Series, top_k: int = 5) -> pd.DataFrame:
        """Identify the top_k largest distinct peak-to-trough drawdown episodes."""
        cols = ["rank", "peak_date", "trough_date", "recovery_date", "max_dd_pct", "duration_days", "recovered"]
        if dd_series is None or dd_series.empty:
            return pd.DataFrame(columns=cols)

        dd = pd.to_numeric(dd_series, errors="coerce").dropna()
        if dd.empty:
            return pd.DataFrame(columns=cols)

        episodes: list[dict[str, Any]] = []
        in_dd = False
        peak_dt = dd.index[0]
        trough_dt = dd.index[0]
        trough_val = 0.0

        for ts, val in dd.items():
            if val < -1e-6:
                if not in_dd:
                    in_dd = True
                    peak_dt = prev_ts if "prev_ts" in locals() else ts
                    trough_dt = ts
                    trough_val = float(val)
                elif val < trough_val:
                    trough_val = float(val)
                    trough_dt = ts
            else:
                if in_dd:
                    episodes.append({
                        "peak_date": pd.Timestamp(peak_dt).strftime("%Y-%m-%d"),
                        "trough_date": pd.Timestamp(trough_dt).strftime("%Y-%m-%d"),
                        "recovery_date": pd.Timestamp(ts).strftime("%Y-%m-%d"),
                        "max_dd_pct": round(trough_val * 100.0, 2),
                        "duration_days": int((pd.Timestamp(ts) - pd.Timestamp(peak_dt)).days),
                        "recovered": True,
                    })
                    in_dd = False
            prev_ts = ts

        if in_dd:
            last_ts = dd.index[-1]
            episodes.append({
                "peak_date": pd.Timestamp(peak_dt).strftime("%Y-%m-%d"),
                "trough_date": pd.Timestamp(trough_dt).strftime("%Y-%m-%d"),
                "recovery_date": "Ongoing",
                "max_dd_pct": round(trough_val * 100.0, 2),
                "duration_days": int((pd.Timestamp(last_ts) - pd.Timestamp(peak_dt)).days),
                "recovered": False,
            })

        if not episodes:
            return pd.DataFrame(columns=cols)
        episodes.sort(key=lambda e: e["max_dd_pct"])
        ranked = []
        for idx_r, ep in enumerate(episodes[:top_k], start=1):
            row = {"rank": idx_r}
            row.update(ep)
            ranked.append(row)
        return pd.DataFrame(ranked, columns=cols)

    @classmethod
    def run_pnl_cycle_diagnostics(
        cls,
        strategy_results: StrategyResult | Sequence[StrategyResult] | Mapping[str, StrategyResult],
        panel: AssetFactorPanel,
        *,
        data_access: Any = unified_dao,
    ) -> dict[str, Any]:
        """Compute Price vs. Carry attribution, per-asset P&L, top drawdowns, and Regime-Conditional P&L Cycles."""
        if isinstance(strategy_results, StrategyResult):
            strat_list = [strategy_results]
        elif isinstance(strategy_results, Mapping):
            strat_list = [v for v in strategy_results.values() if isinstance(v, StrategyResult)]
        else:
            strat_list = [v for v in strategy_results if isinstance(v, StrategyResult)]

        strat_list = [s for s in strat_list if not s.daily_ret.empty]
        if not strat_list or panel is None or panel.total_ret.empty:
            return {
                "attribution_df": pd.DataFrame(),
                "per_asset_pnl_df": pd.DataFrame(),
                "drawdown_episodes_df": pd.DataFrame(),
                "regime_cycle_df": pd.DataFrame(),
                "active_regime_groups": [],
            }

        # 1. Price / Spot vs. Carry / Roll Attribution
        attr_rows: list[dict[str, Any]] = []
        for st in strat_list:
            tot_pct = round(_safe_float(st.cum_ret.iloc[-1] * 100.0), 2) if not st.cum_ret.empty else 0.0
            prc_pct = round(_safe_float(st.price_cum_ret.iloc[-1] * 100.0), 2) if not st.price_cum_ret.empty else 0.0
            car_pct = round(_safe_float(st.carry_cum_ret.iloc[-1] * 100.0), 2) if not st.carry_cum_ret.empty else 0.0
            tc_drag = round(_safe_float(tot_pct - (prc_pct + car_pct)), 2)
            attr_rows.append({
                "strategy": st.name,
                "signal": st.signal_name,
                "sizing": st.sizing,
                "total_ret_pct": tot_pct,
                "price_ret_pct": prc_pct,
                "carry_ret_pct": car_pct,
                "tc_and_compounding_pct": tc_drag,
                "sharpe": st.metrics.get("sharpe", 0.0),
                "max_dd_pct": st.metrics.get("max_dd_pct", 0.0),
                "turnover_pa": st.metrics.get("turnover_pa", 0.0),
            })
        attribution_df = pd.DataFrame(attr_rows)

        # 2. Per-Asset P&L & Holding Diagnostics (primary = first strategy)
        primary = strat_list[0]
        asset_rows: list[dict[str, Any]] = []
        for asset in panel.assets:
            pnl_val = _safe_float(primary.per_asset_pnl.get(asset, 0.0)) * 100.0
            w_col = primary.weights[asset] if asset in primary.weights.columns else pd.Series(0.0, index=primary.daily_ret.index)
            asset_rows.append({
                "asset": asset,
                "pnl_pct": round(pnl_val, 2),
                "avg_weight": round(_safe_float(w_col.mean()), 3),
                "long_days": int((w_col > 1e-6).sum()),
                "short_days": int((w_col < -1e-6).sum()),
            })
        per_asset_pnl_df = pd.DataFrame(asset_rows).sort_values("pnl_pct", ascending=False).reset_index(drop=True)

        # 3. Top Drawdown Episodes for primary strategy
        drawdown_episodes_df = cls._extract_drawdown_episodes(primary.drawdown, top_k=5)

        # 4. Regime-Conditional P&L Cycle Table (VIX quartiles, DXY trend, US 2Y hiking/cutting, Macro Cycle)
        idx = panel.total_ret.index
        start_d = pd.Timestamp(idx.min()).date()
        end_d = pd.Timestamp(idx.max()).date()
        reg_raw = _load_regime_series_readonly(start_d, end_d, data_access=data_access)

        regime_buckets: dict[str, pd.Series] = {}
        if not reg_raw.empty:
            reg_al = reg_raw.reindex(idx).ffill(limit=5)

            if "VIX Index" in reg_al.columns and int(reg_al["VIX Index"].notna().sum()) >= 40:
                vix = pd.to_numeric(reg_al["VIX Index"], errors="coerce")
                try:
                    q_labels = ["Q1 Calm", "Q2 Normal", "Q3 Elevated", "Q4 Stress"]
                    regime_buckets["VIX Volatility"] = pd.qcut(vix, q=4, labels=q_labels, duplicates="drop").astype(object)
                except ValueError:
                    pass

            if "DXY Curncy" in reg_al.columns and int(reg_al["DXY Curncy"].notna().sum()) >= 70:
                dxy_chg = pd.to_numeric(reg_raw["DXY Curncy"], errors="coerce").pct_change(63, fill_method=None).reindex(idx).ffill(limit=5)
                dxy_bucket = pd.Series(None, index=idx, dtype=object)
                dxy_bucket.loc[dxy_chg >= 0.0] = "USD Up (DXY+)"
                dxy_bucket.loc[dxy_chg < 0.0] = "USD Down (DXY-)"
                regime_buckets["USD Trend (DXY 63D)"] = dxy_bucket

            if "USGG2YR Index" in reg_al.columns and int(reg_al["USGG2YR Index"].notna().sum()) >= 70:
                y2_chg = pd.to_numeric(reg_raw["USGG2YR Index"], errors="coerce").diff(63).reindex(idx).ffill(limit=5)
                y2_bucket = pd.Series(None, index=idx, dtype=object)
                y2_bucket.loc[y2_chg.notna()] = "Stable US2Y"
                y2_bucket.loc[y2_chg >= 0.15] = "Hiking (US2Y +15bp)"
                y2_bucket.loc[y2_chg <= -0.15] = "Cutting (US2Y -15bp)"
                regime_buckets["Policy Rate Cycle"] = y2_bucket

            if "Macro_Regime" in reg_al.columns and int(reg_al["Macro_Regime"].notna().sum()) >= 40:
                regime_buckets["Macro Cycle Phase"] = reg_al["Macro_Regime"].astype(object)

        reg_rows: list[dict[str, Any]] = []
        assets = panel.assets
        prc_df = panel.price_ret[assets].fillna(0.0)
        car_df = panel.carry_ret[assets].fillna(0.0)

        for st in strat_list[:6]:  # Bound table size cleanly for multi-strategy comparisons
            w_df = st.weights.reindex(index=idx, columns=assets).fillna(0.0)
            p_ret = (w_df * prc_df).sum(axis=1)
            c_ret = (w_df * car_df).sum(axis=1)
            r_net = st.daily_ret.reindex(idx)
            active = w_df.abs().sum(axis=1) > 1e-9

            for reg_group, bucket_s in regime_buckets.items():
                valid_b = bucket_s.dropna()
                if valid_b.empty:
                    continue
                for b_name in pd.unique(valid_b):
                    if pd.isna(b_name) or str(b_name) == "nan":
                        continue
                    mask = (bucket_s == b_name) & active & r_net.notna()
                    n_days = int(mask.sum())
                    if n_days < 10:
                        continue
                    sub_r = r_net.loc[mask].to_numpy(dtype=float)
                    sub_p = p_ret.loc[mask].to_numpy(dtype=float)
                    sub_c = c_ret.loc[mask].to_numpy(dtype=float)
                    ann_ret = float(np.mean(sub_r) * 252.0 * 100.0)
                    ann_vol = float(np.std(sub_r, ddof=1) * np.sqrt(252.0) * 100.0) if n_days > 1 else 0.0
                    sh = _compute_sharpe(sub_r)
                    reg_rows.append({
                        "regime_group": reg_group,
                        "regime_bucket": str(b_name),
                        "strategy": st.name,
                        "n_days": n_days,
                        "ann_ret_pct": round(_safe_float(ann_ret), 2),
                        "ann_vol_pct": round(_safe_float(ann_vol), 2),
                        "sharpe": round(_safe_float(sh), 3),
                        "hit_rate_pct": round(_safe_float(np.mean(sub_r > 0.0) * 100.0), 1),
                        "price_ann_pct": round(_safe_float(np.mean(sub_p) * 252.0 * 100.0), 2),
                        "carry_ann_pct": round(_safe_float(np.mean(sub_c) * 252.0 * 100.0), 2),
                    })

        regime_cycle_df = pd.DataFrame(reg_rows)
        return {
            "attribution_df": attribution_df,
            "per_asset_pnl_df": per_asset_pnl_df,
            "drawdown_episodes_df": drawdown_episodes_df,
            "regime_cycle_df": regime_cycle_df,
            "active_regime_groups": list(regime_buckets.keys()),
        }


__all__ = [
    "COMBINATION_LABELS",
    "FactorBasketLab",
    "SIZING_METHODS",
    "StrategyResult",
]
