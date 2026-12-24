"""
UBS Q-Series CTA Trend-Following, Flow Decomposition, and Cross-Asset Portfolio Engine.
Implements Baz et al. (2015) / UBS random-walk normalized multi-horizon EWMA signals,
2-week Monte Carlo expected signal & 2M expected volatility, exact additive flow
decomposition (Signal Chg + Vol Chg), cross-asset portfolio volatility scaling,
pairwise signal correlation, and S&P 500 crisis-alpha regime analytics.
"""

from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.data import dao
from src.data.access.types import AccessPolicy, DataStatus

logger = logging.getLogger(__name__)

# Verified live 5-asset-class UBS Q-Series CTA universe matching MariaDB daily_prices
CTA_UNIVERSE: Dict[str, List[str]] = {
    "FX": [
        "EURUSD Curncy",
        "USDJPY Curncy",
        "GBPUSD Curncy",
        "AUDUSD Curncy",
        "USDCAD Curncy",
        "USDCNH Curncy",
    ],
    "Equities": [
        "SPX Index",
        "NDX Index",
        "SX5E Index",
        "HSI Index",
        "NKY Index",
    ],
    "Rates": [
        "USGG2YR Index",
        "USGG10YR Index",
        "USGG30YR Index",
        "EUSA10 Curncy",
    ],
    "Credit": [
        "HYG US Equity",
        "LQD US Equity",
    ],
    "Commodities": [
        "CL1 Comdty",
        "CO1 Comdty",
        "GC1 Comdty",
        "HG1 Comdty",
        "SI1 Comdty",
    ],
}

_YIELD_RATE_SYMBOLS: frozenset[str] = frozenset({
    "USGG2YR Index",
    "USGG10YR Index",
    "USGG30YR Index",
    "EUSA10 Curncy",
})

_CTA_LOOKBACKS: Tuple[int, ...] = (21, 63, 126, 252)
_VOL_FLOOR: float = 0.04
_POS_CAP: float = 3.0
_MC_PATHS: int = 250
_MC_HORIZON_DAYS: int = 10
_MC_SEED: int = 42


def _is_yield_symbol(symbol: str) -> bool:
    """Return True if symbol quotes as a yield/swap rate requiring duration-to-price mapping."""
    sym_u = str(symbol or "").upper()
    return (
        symbol in _YIELD_RATE_SYMBOLS
        or "USGG" in sym_u
        or "EUSA" in sym_u
        or "JYSO" in sym_u
        or "HDSW" in sym_u
    )


def _duration_for_yield_symbol(symbol: str) -> float:
    """Approximate modified duration used to convert yield changes to synthetic bond price returns."""
    sym_u = str(symbol or "").upper()
    if "30" in sym_u:
        return 18.0
    if "10" in sym_u:
        return 8.0
    if "5" in sym_u:
        return 4.5
    return 1.9


def _ema_spread_rw_scale(fast_span: int, slow_span: int) -> float:
    """Exact stationary std ratio of (EMA_short - EMA_long) to 1-day diff std under a random walk.

    Matches Baz et al. (2015) / UBS Q-Series scaling in ``ubs_cta_momentum.py`` so slow
    crossovers (e.g. 63/252d) stay unit-scaled and do not saturate tanh() at +/-1.0.
    """
    lam_s = 1.0 - 2.0 / (float(fast_span) + 1.0)
    lam_l = 1.0 - 2.0 / (float(slow_span) + 1.0)
    var_ratio = (
        1.0 / (1.0 - lam_l * lam_l)
        + 1.0 / (1.0 - lam_s * lam_s)
        - 2.0 / (1.0 - lam_s * lam_l)
    )
    return float(np.sqrt(max(var_ratio, 1.0)))


def _fetch_live_adv_musd(symbols: List[str], lookback_days: int = 45) -> Dict[str, Optional[float]]:
    """Compute 20-day Average Daily Dollar Volume (USD millions) from live DAO equity ETF volume.

    Strictly Zero-Mock: never falls back to hardcoded ADV tables. Only computes exact USD share
    dollar volume for equity/ETF tickers where ``close_price * volume`` is USD notional; returns
    None for OTC FX, rates, and unscaled index/futures volume.
    """
    adv_map: Dict[str, Optional[float]] = {s: None for s in symbols}
    equity_syms = [s for s in symbols if "EQUITY" in str(s).upper()]
    if not equity_syms:
        return adv_map

    end = date.today()
    start = end - timedelta(days=max(20, int(lookback_days)))
    try:
        from src.data.access.live_helpers import load_live_history
        result = load_live_history(
            dao,
            symbols=tuple(equity_syms),
            start=start,
            end=end,
            fields=("close_price", "volume"),
            allow_ingest=False,
        )
        df = result.data if hasattr(result, "data") else result
        if df is None or not isinstance(df, pd.DataFrame) or df.empty:
            return adv_map

        if isinstance(df.columns, pd.MultiIndex):
            for sym in equity_syms:
                if (sym, "close_price") not in df.columns or (sym, "volume") not in df.columns:
                    continue
                px = pd.to_numeric(df[(sym, "close_price")], errors="coerce")
                vol = pd.to_numeric(df[(sym, "volume")], errors="coerce")
                dv = (px * vol).dropna().tail(20)
                dv = dv[dv > 0.0]
                if not dv.empty:
                    adv_map[sym] = float(dv.mean() / 1e6)
        elif {"symbol", "close_price", "volume"}.issubset(df.columns):
            for sym in equity_syms:
                sub = df[df["symbol"] == sym]
                if sub.empty:
                    continue
                px = pd.to_numeric(sub["close_price"], errors="coerce")
                vol = pd.to_numeric(sub["volume"], errors="coerce")
                dv = (px * vol).dropna().tail(20)
                dv = dv[dv > 0.0]
                if not dv.empty:
                    adv_map[sym] = float(dv.mean() / 1e6)
    except Exception as exc:
        logger.debug("Live ADV volume unavailable from DAO: %s", exc)
    return adv_map


def fetch_cta_prices(symbols: List[str], lookback_days: int = 500, *, allow_ingest: bool = False) -> pd.DataFrame:
    """Fetch daily close prices for CTA symbols via unified DataHub (strictly Zero-Mock).

    Returns a long DataFrame with columns: symbol, trade_date, close_price.
    """
    end = date.today()
    start = end - timedelta(days=max(1, int(lookback_days)))
    try:
        from src.data.access.live_helpers import load_live_history
        result = load_live_history(
            dao,
            symbols=tuple(symbols),
            start=start,
            end=end,
            fields=("close_price",),
            allow_ingest=allow_ingest,
        )
    except TypeError:
        result = dao.market.history(
            symbols=tuple(symbols),
            start=start,
            end=end,
            fields=("close_price",),
        )
    df_bulk = result.data if hasattr(result, "data") else result
    if df_bulk is None or not isinstance(df_bulk, pd.DataFrame) or df_bulk.empty:
        return pd.DataFrame(columns=["symbol", "trade_date", "close_price"])

    df_reset = df_bulk.copy()
    if isinstance(df_reset.columns, pd.MultiIndex):
        if "close_price" in df_reset.columns.get_level_values(-1):
            df_reset = df_reset.xs("close_price", axis=1, level=-1)
        else:
            df_reset.columns = [c[0] for c in df_reset.columns]
    if "trade_date" not in df_reset.columns:
        df_reset = df_reset.reset_index()
        date_col = "trade_date" if "trade_date" in df_reset.columns else df_reset.columns[0]
        df_reset = df_reset.rename(columns={date_col: "trade_date"})
    if "symbol" not in df_reset.columns:
        val_cols = [c for c in df_reset.columns if c != "trade_date"]
        if val_cols:
            df_reset = df_reset.melt(
                id_vars=["trade_date"],
                value_vars=val_cols,
                var_name="symbol",
                value_name="close_price",
            )
    if "symbol" not in df_reset.columns or "close_price" not in df_reset.columns:
        return pd.DataFrame(columns=["symbol", "trade_date", "close_price"])

    df_reset["trade_date"] = pd.to_datetime(df_reset["trade_date"], errors="coerce")
    df_reset["close_price"] = pd.to_numeric(df_reset["close_price"], errors="coerce")
    return df_reset[["symbol", "trade_date", "close_price"]].dropna().sort_values("trade_date")


def _ewma_spread_components(
    prices: pd.Series,
    lookback: int,
) -> Tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
    """Return (fast_ewma, slow_ewma, denom, signal) for a single EWMA lookback horizon."""
    fast_span = max(int(lookback) // 4, 2)
    slow_span = int(lookback)
    fast_ewma = prices.ewm(span=fast_span, adjust=False).mean()
    slow_ewma = prices.ewm(span=slow_span, adjust=False).mean()
    spread = fast_ewma - slow_ewma

    daily_diff = prices.diff()
    vol_win = min(252, max(slow_span, 63))
    vol_min_p = max(10, min(slow_span // 2, 30))
    daily_price_vol = daily_diff.rolling(window=vol_win, min_periods=vol_min_p).std()
    rw_denom = daily_price_vol * _ema_spread_rw_scale(fast_span, slow_span)

    spread_min_p = max(15, min(63, slow_span // 2))
    spread_std = spread.rolling(window=252, min_periods=spread_min_p).std()

    # Baz et al. (2015) / UBS floor: max(rolling 252d spread std, daily_price_vol * rw_scale)
    denom = pd.Series(
        np.maximum(spread_std.fillna(0.0).to_numpy(), rw_denom.fillna(0.0).to_numpy()),
        index=prices.index,
        dtype=float,
    ).replace(0.0, np.nan)

    raw_signal = spread / denom
    signal = pd.Series(np.tanh(raw_signal), index=prices.index, dtype=float)
    return fast_ewma, slow_ewma, denom, signal


def calculate_ewma_signal(prices: pd.Series, lookback: int) -> pd.Series:
    """Compute random-walk normalized EWMA momentum signal for a single lookback.

    Fast span = max(lookback // 4, 2), Slow span = lookback.
    Uses ``denom = max(spread_std_252, daily_price_vol * _ema_spread_rw_scale(fast, slow))``
    to prevent slow-horizon tanh() saturation.
    """
    _, _, _, signal = _ewma_spread_components(prices, lookback)
    return signal


def _simulate_mc_and_scenarios(
    last_price: float,
    daily_vol: float,
    horizon_states: List[Tuple[int, int, float, float, float]],
    *,
    n_paths: int = _MC_PATHS,
    horizon: int = _MC_HORIZON_DAYS,
    seed: int = _MC_SEED,
) -> Dict[str, float]:
    """UBS Part II vectorized Monte Carlo 2-week expected signal + Flat / Bull +1s / Bear -1s sensitivities.

    ``horizon_states`` entries are ``(fast_span, slow_span, ema_fast_t, ema_slow_t, denom_t)``.
    """
    if not horizon_states or not np.isfinite(last_price) or last_price <= 0.0:
        return {
            "mc_signal": np.nan,
            "flat_signal": np.nan,
            "bull_1s_signal": np.nan,
            "bear_1s_signal": np.nan,
        }

    sigma_d = float(daily_vol) if (np.isfinite(daily_vol) and daily_vol > 1e-8) else 1e-4

    # Deterministic antithetic zero-drift GBM paths (martingale E[S_{t+h}] = S_t)
    half = max(1, int(n_paths) // 2)
    rng = np.random.default_rng(seed)
    z_half = rng.standard_normal((half, horizon))
    z = np.vstack([z_half, -z_half])
    if z.shape[0] < n_paths:
        z = np.vstack([z, np.zeros((1, horizon), dtype=float)])
    log_rets = -0.5 * (sigma_d * sigma_d) + sigma_d * z
    mc_prices = last_price * np.exp(np.cumsum(log_rets, axis=1))

    # 3 deterministic scenario paths over H=10 days: Flat, Bull +1 sigma, Bear -1 sigma
    steps = np.arange(1, horizon + 1, dtype=float) / float(horizon)
    shock_1s = sigma_d * np.sqrt(float(horizon))
    flat_path = np.full((1, horizon), last_price, dtype=float)
    bull_path = (last_price * np.exp(steps * shock_1s)).reshape(1, horizon)
    bear_path = (last_price * np.exp(-steps * shock_1s)).reshape(1, horizon)

    all_paths = np.vstack([mc_prices, flat_path, bull_path, bear_path])
    n_mc = mc_prices.shape[0]
    n_total = all_paths.shape[0]
    acc = np.zeros(n_total, dtype=float)
    valid_horizons = 0

    for fast_span, slow_span, ef0, es0, denom in horizon_states:
        if not (np.isfinite(ef0) and np.isfinite(es0) and np.isfinite(denom) and denom > 1e-12):
            continue
        af = 2.0 / (float(fast_span) + 1.0)
        as_ = 2.0 / (float(slow_span) + 1.0)
        ef = np.full(n_total, ef0, dtype=float)
        es = np.full(n_total, es0, dtype=float)
        for step_idx in range(horizon):
            p_t = all_paths[:, step_idx]
            ef = af * p_t + (1.0 - af) * ef
            es = as_ * p_t + (1.0 - as_) * es
        acc += np.tanh((ef - es) / denom)
        valid_horizons += 1

    if valid_horizons == 0:
        return {
            "mc_signal": np.nan,
            "flat_signal": np.nan,
            "bull_1s_signal": np.nan,
            "bear_1s_signal": np.nan,
        }

    term_sig = np.clip(acc / float(valid_horizons), -1.0, 1.0)
    return {
        "mc_signal": float(np.mean(term_sig[:n_mc])),
        "flat_signal": float(term_sig[n_mc]),
        "bull_1s_signal": float(term_sig[n_mc + 1]),
        "bear_1s_signal": float(term_sig[n_mc + 2]),
    }


def calculate_cta_signals(
    df: pd.DataFrame,
    target_vol: float = 0.15,
    is_yield: bool = False,
) -> pd.DataFrame:
    """Compute UBS Q-Series multi-horizon CTA signals, 2M expected vol, MC expected signal, and exact flow decomposition.

    Preserves realized_vol (63d), 4% vol floor, [-3, 3] position cap, fast/med/slow signals,
    and yield-to-bond-price inversion while adding:
    - Random-walk spread normalization (eliminating slow-horizon tanh saturation)
    - 2M expected vol (42d) vs 3M realized vol (63d) and vol_2w_ago (shift 10)
    - Seeded 250-path Monte Carlo exp_signal_t2w + Flat / Bull +1s / Bear -1s scenario sensitivities
    - Exact additive flow decomposition: exp_flow == exp_flow_signal + exp_flow_vol
    - Expanding historical crowding benchmark: max_abs_pos & pct_of_max_pos
    """
    if df is None or df.empty:
        return pd.DataFrame()

    df_sorted = df.sort_values("trade_date").copy()
    raw_prices = pd.to_numeric(df_sorted["close_price"], errors="coerce").astype(float)
    dates = df_sorted["trade_date"]
    sym_name = str(df_sorted["symbol"].iloc[-1]) if "symbol" in df_sorted.columns else ""

    use_yield = bool(is_yield) or _is_yield_symbol(sym_name)
    if use_yield:
        dur = _duration_for_yield_symbol(sym_name)
        dy = raw_prices.diff().fillna(0.0)
        prices = pd.Series(
            100.0 * (1.0 - dur * dy / 100.0).clip(lower=0.5).cumprod().to_numpy(),
            index=raw_prices.index,
            dtype=float,
        )
    else:
        prices = raw_prices

    sig_by_lb: Dict[int, pd.Series] = {}
    flat_t2w_by_lb: Dict[int, pd.Series] = {}
    latest_states: List[Tuple[int, int, float, float, float]] = []

    for lb in _CTA_LOOKBACKS:
        if len(prices) < lb // 2:
            continue
        fast_span = max(lb // 4, 2)
        ef, es, denom, sig = _ewma_spread_components(prices, lb)
        sig_by_lb[lb] = sig

        # Closed-form 10-day flat-price expectation for historical time series
        af = 2.0 / (float(fast_span) + 1.0)
        as_ = 2.0 / (float(lb) + 1.0)
        decay_f = (1.0 - af) ** _MC_HORIZON_DAYS
        decay_s = (1.0 - as_) ** _MC_HORIZON_DAYS
        ef_10 = decay_f * ef + (1.0 - decay_f) * prices
        es_10 = decay_s * es + (1.0 - decay_s) * prices
        flat_t2w_by_lb[lb] = pd.Series(np.tanh((ef_10 - es_10) / denom), index=prices.index, dtype=float)

        latest_states.append((
            fast_span,
            lb,
            float(ef.iloc[-1]) if pd.notna(ef.iloc[-1]) else np.nan,
            float(es.iloc[-1]) if pd.notna(es.iloc[-1]) else np.nan,
            float(denom.iloc[-1]) if pd.notna(denom.iloc[-1]) else np.nan,
        ))

    if not sig_by_lb:
        return pd.DataFrame()

    combined_signal = pd.concat(list(sig_by_lb.values()), axis=1).mean(axis=1)
    fast_sig = sig_by_lb.get(21, combined_signal)
    med_sig = sig_by_lb.get(63, combined_signal)
    slow_parts = [sig_by_lb[k] for k in (126, 252) if k in sig_by_lb]
    slow_sig = pd.concat(slow_parts, axis=1).mean(axis=1) if slow_parts else combined_signal

    returns = prices.pct_change(fill_method=None)
    realized_vol = returns.rolling(window=63, min_periods=10).std() * np.sqrt(252.0)
    vol_2w_ago = realized_vol.shift(10)
    # UBS Part II Fig. 12: 2-month (42d) realized vol as 2-week expected vol proxy
    exp_vol_t2w = returns.rolling(window=42, min_periods=10).std() * np.sqrt(252.0)

    eff_vol = realized_vol.clip(lower=_VOL_FLOOR)
    eff_exp_vol = exp_vol_t2w.clip(lower=_VOL_FLOOR)

    position = (combined_signal * (float(target_vol) / eff_vol)).clip(-_POS_CAP, _POS_CAP)
    signal_2w_ago = combined_signal.shift(10)
    pos_2w_ago = position.shift(10)
    recent_flow = position - pos_2w_ago

    # Historical 10-day flat expectation series, refined with seeded 250-path Monte Carlo at latest row
    flat_signal_series = pd.concat(list(flat_t2w_by_lb.values()), axis=1).mean(axis=1).clip(-1.0, 1.0)
    exp_signal_t2w = flat_signal_series.copy()

    latest_vol_ann = float(exp_vol_t2w.iloc[-1]) if pd.notna(exp_vol_t2w.iloc[-1]) else (
        float(realized_vol.iloc[-1]) if pd.notna(realized_vol.iloc[-1]) else np.nan
    )
    daily_vol_latest = latest_vol_ann / np.sqrt(252.0) if np.isfinite(latest_vol_ann) else np.nan
    mc_out = _simulate_mc_and_scenarios(
        last_price=float(prices.iloc[-1]),
        daily_vol=daily_vol_latest,
        horizon_states=latest_states,
        n_paths=_MC_PATHS,
        horizon=_MC_HORIZON_DAYS,
        seed=_MC_SEED,
    )
    if np.isfinite(mc_out["mc_signal"]):
        exp_signal_t2w.iloc[-1] = mc_out["mc_signal"]

    # Exact additive flow decomposition: exp_flow == exp_flow_signal + exp_flow_vol
    pos_sig_only = (exp_signal_t2w * (float(target_vol) / eff_vol)).clip(-_POS_CAP, _POS_CAP)
    exp_pos_t2w = (exp_signal_t2w * (float(target_vol) / eff_exp_vol)).clip(-_POS_CAP, _POS_CAP)
    exp_flow_signal = pos_sig_only - position
    exp_flow_vol = exp_pos_t2w - pos_sig_only
    exp_flow = exp_pos_t2w - position

    max_abs_pos = position.abs().expanding(min_periods=1).max()
    pct_of_max_pos = (position.abs() / max_abs_pos.replace(0.0, np.nan)).fillna(0.0).clip(0.0, 1.0)

    out = pd.DataFrame({
        "trade_date": dates,
        "symbol": df_sorted["symbol"],
        "close_price": raw_prices,
        "asset_return": returns,
        "signal": combined_signal,
        "fast_sig": fast_sig,
        "med_sig": med_sig,
        "slow_sig": slow_sig,
        "signal_2w_ago": signal_2w_ago,
        "realized_vol": realized_vol,
        "vol_2w_ago": vol_2w_ago,
        "exp_vol_t2w": exp_vol_t2w,
        "position": position,
        "pos_2w_ago": pos_2w_ago,
        "recent_flow": recent_flow,
        "exp_signal_t2w": exp_signal_t2w,
        "flat_signal_t2w": flat_signal_series,
        "exp_pos_t2w": exp_pos_t2w,
        "exp_flow_signal": exp_flow_signal,
        "exp_flow_vol": exp_flow_vol,
        "exp_flow": exp_flow,
        "max_abs_pos": max_abs_pos,
        "pct_of_max_pos": pct_of_max_pos,
        "as_of_date": pd.to_datetime(dates).dt.strftime("%Y-%m-%d"),
    })
    out["bull_1s_signal_t2w"] = np.nan
    out["bear_1s_signal_t2w"] = np.nan
    if not out.empty:
        out.iloc[-1, out.columns.get_loc("flat_signal_t2w")] = mc_out["flat_signal"]
        out.iloc[-1, out.columns.get_loc("bull_1s_signal_t2w")] = mc_out["bull_1s_signal"]
        out.iloc[-1, out.columns.get_loc("bear_1s_signal_t2w")] = mc_out["bear_1s_signal"]
    return out


_CTA_BUNDLE_CACHE: Dict[float, Dict[str, Any]] = {}
_CTA_CACHE: Dict[float, pd.DataFrame] = {}
_CTA_CACHE_TIME: float = 0.0


def _compute_portfolio_and_spx_regime(
    pos_panel: pd.DataFrame,
    ret_panel: pd.DataFrame,
    target_vol: float,
) -> Dict[str, Any]:
    """Compute cross-asset rolling covariance vol scale and CTA-vs-SPX crisis-alpha regime stats."""
    empty_regime: Dict[str, Any] = {
        "dates": [],
        "corr_63d": [],
        "current_corr_63d": None,
        "spx_down_cta_ann_ret": None,
        "spx_up_cta_ann_ret": None,
        "spx_down_hit_rate": None,
        "spx_up_hit_rate": None,
        "spx_worst_decile_cta_ann_ret": None,
        "portfolio_vol_scale": 1.0,
        "realized_port_vol": None,
        "cov_port_vol": None,
        "n_obs": 0,
    }
    if pos_panel.empty or ret_panel.empty:
        return empty_regime

    common_cols = [c for c in pos_panel.columns if c in ret_panel.columns]
    if not common_cols:
        return empty_regime

    pos_a = pos_panel[common_cols].sort_index().ffill()
    ret_a = ret_panel[common_cols].sort_index()
    common_idx = pos_a.index.intersection(ret_a.index)
    if len(common_idx) < 30:
        return empty_regime

    pos_a = pos_a.loc[common_idx]
    ret_a = ret_a.loc[common_idx]

    # Equal-risk-budget composite CTA return using lagged positions (zero look-ahead)
    lag_pos = pos_a.shift(1)
    active_cnt = lag_pos.notna().sum(axis=1).replace(0, np.nan)
    cta_raw_ret = (lag_pos.fillna(0.0) * ret_a.fillna(0.0)).sum(axis=1) / active_cnt
    cta_raw_ret = cta_raw_ret.replace([np.inf, -np.inf], np.nan).dropna()

    # Cross-asset 3Y (up to 756d) covariance-implied portfolio volatility at latest positions
    ret_cov_win = ret_a.tail(756).fillna(0.0)
    cov_ann = ret_cov_win.cov() * 252.0
    latest_pos = pos_a.iloc[-1].fillna(0.0)
    n_latest = max(1, int((latest_pos.abs() > 0.0).sum()))
    w_vec = (latest_pos / float(n_latest)).to_numpy(dtype=float)
    cov_mat = cov_ann.reindex(index=common_cols, columns=common_cols).fillna(0.0).to_numpy(dtype=float)
    cov_var = float(w_vec @ cov_mat @ w_vec)
    cov_port_vol = float(np.sqrt(max(cov_var, 0.0)))

    realized_raw_vol = float(cta_raw_ret.tail(756).std() * np.sqrt(252.0)) if len(cta_raw_ret) >= 20 else cov_port_vol
    denom_vol = cov_port_vol if (np.isfinite(cov_port_vol) and cov_port_vol > 0.005) else realized_raw_vol
    if np.isfinite(denom_vol) and denom_vol > 1e-4:
        port_vol_scale = float(np.clip(float(target_vol) / denom_vol, 0.25, 3.0))
    else:
        port_vol_scale = 1.0

    cta_scaled_ret = cta_raw_ret * port_vol_scale
    realized_scaled_vol = float(cta_scaled_ret.tail(756).std() * np.sqrt(252.0)) if len(cta_scaled_ret) >= 20 else None

    out = dict(empty_regime)
    out["portfolio_vol_scale"] = round(port_vol_scale, 4)
    out["realized_port_vol"] = round(realized_scaled_vol, 4) if (realized_scaled_vol is not None and np.isfinite(realized_scaled_vol)) else None
    out["cov_port_vol"] = round(cov_port_vol, 4) if np.isfinite(cov_port_vol) else None
    out["n_obs"] = int(len(cta_scaled_ret))

    if "SPX Index" in ret_a.columns:
        spx_ret = ret_a["SPX Index"].dropna()
        aligned = pd.concat([cta_scaled_ret.rename("cta"), spx_ret.rename("spx")], axis=1).dropna()
        if len(aligned) >= 25:
            tail_al = aligned.tail(504)
            roll_corr = tail_al["cta"].rolling(63, min_periods=20).corr(tail_al["spx"]).dropna()
            out["dates"] = [pd.Timestamp(d).strftime("%Y-%m-%d") for d in roll_corr.index]
            out["corr_63d"] = [round(float(v), 4) for v in roll_corr.to_numpy()]
            if not roll_corr.empty and np.isfinite(float(roll_corr.iloc[-1])):
                out["current_corr_63d"] = round(float(roll_corr.iloc[-1]), 4)

            down = aligned.loc[aligned["spx"] < 0.0, "cta"]
            up = aligned.loc[aligned["spx"] > 0.0, "cta"]
            if not down.empty:
                out["spx_down_cta_ann_ret"] = round(float(down.mean() * 252.0), 4)
                out["spx_down_hit_rate"] = round(float((down > 0.0).mean()), 4)
            if not up.empty:
                out["spx_up_cta_ann_ret"] = round(float(up.mean() * 252.0), 4)
                out["spx_up_hit_rate"] = round(float((up > 0.0).mean()), 4)
            q10 = float(aligned["spx"].quantile(0.10))
            worst_dec = aligned.loc[aligned["spx"] <= q10, "cta"]
            if not worst_dec.empty:
                out["spx_worst_decile_cta_ann_ret"] = round(float(worst_dec.mean() * 252.0), 4)
    return out


def get_cta_analytics_bundle(target_vol: float = 0.15, force_refresh: bool = False) -> Dict[str, Any]:
    """Compute the complete UBS Q-Series CTA analytics bundle across all 5 asset classes.

    Returns dict with keys:
    - ``positioning``: DataFrame of latest per-symbol CTA signals, vols, positions, flows, scenarios, and portfolio scaling
    - ``signal_corr``: DataFrame pairwise correlation matrix of daily Signal(t) across trailing 252 trading days
    - ``spx_regime``: dict of rolling 63d CTA-vs-SPX correlation, SPX down/up crisis-alpha stats, and portfolio vol scale
    """
    global _CTA_BUNDLE_CACHE, _CTA_CACHE, _CTA_CACHE_TIME
    now = time.time()
    cache_key = round(float(target_vol or 0.15), 4)
    if not force_refresh and cache_key in _CTA_BUNDLE_CACHE and (now - _CTA_CACHE_TIME) < 600.0:
        cached = _CTA_BUNDLE_CACHE[cache_key]
        return {
            "positioning": cached["positioning"].copy(),
            "signal_corr": cached["signal_corr"].copy(),
            "spx_regime": dict(cached["spx_regime"]),
        }

    all_symbols: List[str] = []
    symbol_to_ac: Dict[str, str] = {}
    for ac, sym_list in CTA_UNIVERSE.items():
        for sym in sym_list:
            all_symbols.append(sym)
            symbol_to_ac[sym] = ac

    # Fetch 3Y (~1100 calendar days) for robust 252d normalization, expanding max pos, and 3Y portfolio covariance
    price_df = fetch_cta_prices(all_symbols, lookback_days=1100)
    if price_df.empty:
        return {
            "positioning": pd.DataFrame(),
            "signal_corr": pd.DataFrame(),
            "spx_regime": _compute_portfolio_and_spx_regime(pd.DataFrame(), pd.DataFrame(), target_vol),
        }

    live_adv_map = _fetch_live_adv_musd(all_symbols)
    latest_rows: List[Dict[str, Any]] = []
    signal_series_map: Dict[str, pd.Series] = {}
    pos_series_map: Dict[str, pd.Series] = {}
    ret_series_map: Dict[str, pd.Series] = {}

    for symbol in all_symbols:
        symbol_df = price_df[price_df["symbol"] == symbol]
        if len(symbol_df) < 10:
            continue

        signals_df = calculate_cta_signals(
            symbol_df,
            target_vol=target_vol,
            is_yield=_is_yield_symbol(symbol),
        )
        if signals_df.empty:
            continue

        dt_idx = pd.to_datetime(signals_df["trade_date"])
        signal_series_map[symbol] = pd.Series(signals_df["signal"].to_numpy(dtype=float), index=dt_idx)
        pos_series_map[symbol] = pd.Series(signals_df["position"].to_numpy(dtype=float), index=dt_idx)
        ret_series_map[symbol] = pd.Series(signals_df["asset_return"].to_numpy(dtype=float), index=dt_idx)

        latest = signals_df.iloc[-1]

        # Liquidity scaling strictly from live DAO ADV; fail closed to None / UNAVAILABLE if absent
        adv = live_adv_map.get(symbol)
        portfolio_notional_mm = 100.0  # $100M reference AUM
        if adv is not None and np.isfinite(adv) and adv > 0.0:
            pos_pct_adv: Optional[float] = float((portfolio_notional_mm * latest["position"] / adv) * 100.0)
            flow_pct_adv: Optional[float] = float((portfolio_notional_mm * latest["exp_flow"] / adv) * 100.0)
            adv_status = DataStatus.VALID.value
        else:
            pos_pct_adv = None
            flow_pct_adv = None
            adv_status = DataStatus.UNAVAILABLE.value

        latest_rows.append({
            "Symbol": symbol,
            "Asset Class": symbol_to_ac.get(symbol, "Other"),
            "Price": float(latest["close_price"]),
            "Signal(t)": float(latest["signal"]),
            "Fast (1M)": float(latest["fast_sig"]),
            "Medium (3M)": float(latest["med_sig"]),
            "Slow (6M-12M)": float(latest["slow_sig"]),
            "Signal(t-2w)": float(latest["signal_2w_ago"]) if pd.notna(latest["signal_2w_ago"]) else np.nan,
            "Exp Signal(t+2w)": float(latest["exp_signal_t2w"]) if pd.notna(latest["exp_signal_t2w"]) else np.nan,
            "Flat Signal(t+2w)": float(latest["flat_signal_t2w"]) if pd.notna(latest["flat_signal_t2w"]) else np.nan,
            "Bull +1s Signal": float(latest["bull_1s_signal_t2w"]) if pd.notna(latest["bull_1s_signal_t2w"]) else np.nan,
            "Bear -1s Signal": float(latest["bear_1s_signal_t2w"]) if pd.notna(latest["bear_1s_signal_t2w"]) else np.nan,
            "Vol(t-2w)": float(latest["vol_2w_ago"]) if pd.notna(latest["vol_2w_ago"]) else np.nan,
            "Realized Vol": float(latest["realized_vol"]) if pd.notna(latest["realized_vol"]) else np.nan,
            "Exp Vol(t+2w)": float(latest["exp_vol_t2w"]) if pd.notna(latest["exp_vol_t2w"]) else np.nan,
            "Position(t-2w)": float(latest["pos_2w_ago"]) if pd.notna(latest["pos_2w_ago"]) else np.nan,
            "Position": float(latest["position"]) if pd.notna(latest["position"]) else np.nan,
            "Max Abs Pos": float(latest["max_abs_pos"]) if pd.notna(latest["max_abs_pos"]) else np.nan,
            "Pct Of Max Pos": float(latest["pct_of_max_pos"]) if pd.notna(latest["pct_of_max_pos"]) else np.nan,
            "Recent Flow": float(latest["recent_flow"]) if pd.notna(latest["recent_flow"]) else np.nan,
            "Expected Flow": float(latest["exp_flow"]) if pd.notna(latest["exp_flow"]) else np.nan,
            "Flow: Signal Chg": float(latest["exp_flow_signal"]) if pd.notna(latest["exp_flow_signal"]) else np.nan,
            "Flow: Vol Chg": float(latest["exp_flow_vol"]) if pd.notna(latest["exp_flow_vol"]) else np.nan,
            "Position % ADV": pos_pct_adv,
            "Expected Flow % ADV": flow_pct_adv,
            "ADV Status": adv_status,
            "As-Of": str(latest["as_of_date"]),
        })

    res_df = pd.DataFrame(latest_rows)
    signal_panel = pd.DataFrame(signal_series_map).sort_index() if signal_series_map else pd.DataFrame()
    pos_panel = pd.DataFrame(pos_series_map).sort_index() if pos_series_map else pd.DataFrame()
    ret_panel = pd.DataFrame(ret_series_map).sort_index() if ret_series_map else pd.DataFrame()

    signal_corr = (
        signal_panel.dropna(how="all").tail(252).corr().round(4)
        if not signal_panel.empty
        else pd.DataFrame()
    )
    spx_regime = _compute_portfolio_and_spx_regime(pos_panel, ret_panel, target_vol=float(target_vol))
    port_vol_scale = float(spx_regime.get("portfolio_vol_scale", 1.0))

    if not res_df.empty:
        res_df["Portfolio Vol Scale"] = port_vol_scale
        res_df["Scaled Position"] = res_df["Position"] * port_vol_scale

    bundle = {
        "positioning": res_df,
        "signal_corr": signal_corr,
        "spx_regime": spx_regime,
    }
    if not res_df.empty:
        _CTA_BUNDLE_CACHE[cache_key] = bundle
        _CTA_CACHE[cache_key] = res_df
        _CTA_CACHE_TIME = now
    return {
        "positioning": res_df.copy(),
        "signal_corr": signal_corr.copy(),
        "spx_regime": dict(spx_regime),
    }


def get_cta_positioning(target_vol: float = 0.15, force_refresh: bool = False) -> pd.DataFrame:
    """Fetch data for all CTA symbols, calculate positioning/flows, and compile latest state.

    Backward-compatible summary DataFrame enriched with UBS Fig. 12 columns.
    """
    return get_cta_analytics_bundle(target_vol=target_vol, force_refresh=force_refresh)["positioning"]
