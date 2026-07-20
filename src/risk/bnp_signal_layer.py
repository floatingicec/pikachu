"""BNP-inspired normalized signals and backtests."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


SIGNAL_COLUMNS = [
    "module",
    "instrument",
    "signal",
    "direction",
    "score",
    "confidence",
    "horizon",
    "rationale",
    "risk_note",
]


PAIR_MAP: dict[str, tuple[str, str]] = {
    "Gold/Silver Ratio": ("XAU Curncy", "XAG Curncy"),
    "Brent-WTI Spread": ("CO1 Comdty", "CL1 Comdty"),
    "Copper/Gold Ratio": ("HG1 Comdty", "XAU Curncy"),
    "Oil/Gold Ratio": ("CL1 Comdty", "XAU Curncy"),
    "Copper/Silver Ratio": ("HG1 Comdty", "XAG Curncy"),
}


def _empty_signals() -> pd.DataFrame:
    return pd.DataFrame(columns=SIGNAL_COLUMNS)


def _empty_backtest() -> dict[str, pd.DataFrame]:
    return {"returns": pd.DataFrame(), "stats": pd.DataFrame(), "trades": pd.DataFrame()}


def _max_drawdown(cumulative: pd.Series) -> float:
    if cumulative.empty:
        return np.nan
    if cumulative.index.size > 0:
        anchor_index = cumulative.index[0] - pd.Timedelta(nanoseconds=1) if isinstance(cumulative.index, pd.DatetimeIndex) else "__start__"
        cumulative = pd.concat([pd.Series([1.0], index=[anchor_index]), cumulative])
    peak = cumulative.cummax()
    dd = cumulative / peak - 1.0
    return float(dd.min())


def _performance_stats(
    strategy_returns: pd.Series,
    benchmark_returns: pd.Series | None = None,
    turnover: pd.Series | None = None,
) -> pd.DataFrame:
    sr = pd.to_numeric(strategy_returns, errors="coerce").dropna()
    if len(sr) < 30:
        return pd.DataFrame()
    ann_return = float(sr.mean() * 252)
    ann_vol = float(sr.std() * np.sqrt(252))
    sharpe = ann_return / ann_vol if ann_vol > 0 else np.nan
    cumulative = (1.0 + sr).cumprod()
    hit_rate = float((sr > 0).mean())
    row: dict[str, Any] = {
        "annual_return": ann_return,
        "annual_vol": ann_vol,
        "sharpe": sharpe,
        "max_drawdown": _max_drawdown(cumulative),
        "hit_rate": hit_rate,
        "turnover": float(turnover.reindex(sr.index).fillna(0.0).mean()) if turnover is not None else np.nan,
        "sample_size": int(len(sr)),
    }
    if benchmark_returns is not None:
        br = pd.to_numeric(benchmark_returns, errors="coerce").reindex(sr.index).fillna(0.0)
        row["benchmark_annual_return"] = float(br.mean() * 252)
        row["benchmark_sharpe"] = (float(br.mean() * 252) / float(br.std() * np.sqrt(252))) if br.std() > 0 else np.nan
    return pd.DataFrame([row])


def _confidence_from_z(z_score: float, threshold: float) -> float:
    if threshold <= 0:
        return 0.0
    return float(min(abs(z_score) / (threshold * 2.0), 1.0))


def build_gold_signal(monitor_df: pd.DataFrame, mode: str = "flat_late") -> pd.DataFrame:
    if monitor_df is None or monitor_df.empty:
        return _empty_signals()
    valid = monitor_df.dropna(subset=["confidence"])
    if valid.empty:
        return _empty_signals()
    latest = valid.iloc[-1]
    ci = float(latest["confidence"])
    if ci <= 0.1:
        signal, direction, confidence = "No Bubble", "Flat", 0.0
        rationale = "Gold is in BNP no-bubble regime; no LPPLS participation signal."
    elif ci <= 0.7:
        signal, direction, confidence = "Bubble Participation", "Long", min((ci - 0.1) / 0.6, 1.0)
        rationale = "Gold is in early bubble regime; participate in momentum while crash risk remains moderate."
    else:
        signal = "Late Bubble Crash Risk"
        direction = "Short" if mode == "short_late" else "Risk Warning"
        confidence = 1.0
        rationale = "Gold is in late bubble regime; reduce long exposure or consider tactical crash hedge."
    return pd.DataFrame([{
        "module": "Gold Bubble",
        "instrument": "XAU Curncy",
        "signal": signal,
        "direction": direction,
        "score": ci,
        "confidence": confidence,
        "horizon": "1M",
        "rationale": rationale,
        "risk_note": "LPPLS-style confidence is regime-based; signal can whipsaw around thresholds.",
    }], columns=SIGNAL_COLUMNS)


def _gold_position(confidence: pd.Series, mode: str) -> pd.Series:
    pos = pd.Series(0.0, index=confidence.index)
    pos[(confidence > 0.1) & (confidence <= 0.7)] = 1.0
    if mode == "short_late":
        pos[confidence > 0.7] = -1.0
    return pos


def backtest_gold_signal(monitor_df: pd.DataFrame, mode: str = "flat_late") -> dict[str, pd.DataFrame]:
    if monitor_df is None or monitor_df.empty or len(monitor_df) < 30:
        return _empty_backtest()
    df = monitor_df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date", "price", "confidence"]).sort_values("date").set_index("date")
    if len(df) < 30:
        return _empty_backtest()
    asset_ret = pd.to_numeric(df["price"], errors="coerce").pct_change().fillna(0.0)
    raw_position = _gold_position(pd.to_numeric(df["confidence"], errors="coerce"), mode)
    position = raw_position.shift(1).fillna(0.0)
    strategy_ret = position * asset_ret
    turnover = position.diff().abs().fillna(0.0)
    returns = pd.DataFrame({
        "confidence": df["confidence"],
        "position": position,
        "strategy_return": strategy_ret,
        "benchmark_return": asset_ret,
    })
    trades = returns[turnover > 0].copy()
    trades["turnover"] = turnover[turnover > 0]
    return {"returns": returns, "stats": _performance_stats(strategy_ret, asset_ret, turnover), "trades": trades}


def build_fx_marfa_signals(screener_result: dict[str, Any], threshold: float = 1.5) -> pd.DataFrame:
    ranking = screener_result.get("ranking", pd.DataFrame()) if isinstance(screener_result, dict) else pd.DataFrame()
    if ranking is None or ranking.empty or "residual_zscore" not in ranking.columns:
        return _empty_signals()
    active = ranking[pd.to_numeric(ranking["residual_zscore"], errors="coerce").abs() >= threshold].copy()
    if active.empty:
        return _empty_signals()
    rows = []
    for _, row in active.iterrows():
        z = float(row["residual_zscore"])
        direction = "Short" if z > 0 else "Long"
        signal = "Rich Fade" if z > 0 else "Cheap Rebound"
        rows.append({
            "module": "FX MarFA",
            "instrument": row["ticker"],
            "signal": signal,
            "direction": direction,
            "score": z,
            "confidence": _confidence_from_z(z, threshold),
            "horizon": "1-2W",
            "rationale": f"Residual z-score {z:.2f}; fade deviation from PCA fair value.",
            "risk_note": "FX convention is ticker-based; pair direction may need execution-specific inversion.",
        })
    return pd.DataFrame(rows, columns=SIGNAL_COLUMNS)


def backtest_fx_marfa(
    price_df: pd.DataFrame,
    lookback: int = 252,
    threshold: float = 1.5,
    holding_days: int = 10,
) -> dict[str, pd.DataFrame]:
    if price_df is None or price_df.empty or len(price_df) < max(lookback + 5, 40):
        return _empty_backtest()
    from src.risk.fx_marfa_pca_screener import compute_fx_marfa_screener

    prices = price_df.copy().sort_index().apply(pd.to_numeric, errors="coerce").ffill()
    returns = np.log(prices).diff().replace([np.inf, -np.inf], np.nan).fillna(0.0)
    positions = pd.DataFrame(0.0, index=prices.index, columns=prices.columns)
    for i in range(lookback, len(prices) - 1):
        window = prices.iloc[: i + 1]
        ranking = compute_fx_marfa_screener(window, lookback=lookback)["ranking"]
        if ranking.empty:
            continue
        todays = pd.Series(0.0, index=prices.columns)
        for _, row in ranking.iterrows():
            ticker = row["ticker"]
            z = float(row["residual_zscore"])
            if ticker in todays.index and abs(z) >= threshold:
                todays[ticker] = -np.sign(z)
        gross = todays.abs().sum()
        if gross > 0:
            todays = todays / gross
            end = min(i + holding_days, len(positions) - 1)
            positions.iloc[i + 1 : end + 1] = positions.iloc[i + 1 : end + 1].add(todays, axis=1)
    gross_exposure = positions.abs().sum(axis=1).replace(0.0, np.nan)
    norm_positions = positions.div(gross_exposure, axis=0).fillna(0.0)
    strategy_ret = (norm_positions * returns).sum(axis=1)
    gross = norm_positions.abs().sum(axis=1).clip(upper=1.0)
    turnover = norm_positions.diff().abs().sum(axis=1).fillna(0.0)
    ret_df = pd.DataFrame({"strategy_return": strategy_ret, "gross_exposure": gross})
    trades = norm_positions[gross > 0].copy()
    return {"returns": ret_df, "stats": _performance_stats(strategy_ret, turnover=turnover), "trades": trades}


def _commodity_leg_text(metric: str, z_score: float) -> tuple[str, str]:
    rich_leg, cheap_leg = PAIR_MAP[metric]
    if z_score > 0:
        return "Pair", f"Short {rich_leg} / Long {cheap_leg}"
    return "Pair", f"Long {rich_leg} / Short {cheap_leg}"


def build_commodity_signals(dislocation_df: pd.DataFrame, threshold: float = 1.5) -> pd.DataFrame:
    if dislocation_df is None or dislocation_df.empty or "z_score" not in dislocation_df.columns:
        return _empty_signals()
    rows = []
    for _, row in dislocation_df.iterrows():
        metric = row.get("metric")
        if metric not in PAIR_MAP:
            continue
        z = float(row["z_score"])
        if abs(z) < threshold:
            continue
        direction, legs = _commodity_leg_text(metric, z)
        rows.append({
            "module": "Commodity Dislocation",
            "instrument": metric,
            "signal": "Mean Reversion",
            "direction": direction,
            "score": z,
            "confidence": _confidence_from_z(z, threshold),
            "horizon": "1-2W",
            "rationale": f"{legs}; z-score {z:.2f} vs lookback history.",
            "risk_note": "Pairs are equal-notional proxies and ignore roll, carry, and contract liquidity.",
        })
    if not rows:
        return _empty_signals()
    return pd.DataFrame(rows, columns=SIGNAL_COLUMNS)


def _commodity_metric_series(prices: pd.DataFrame, metric: str) -> pd.Series:
    a, b = PAIR_MAP[metric]
    if metric == "Brent-WTI Spread":
        return prices[a] - prices[b]
    return prices[a] / prices[b]


def backtest_commodity_dislocations(
    price_df: pd.DataFrame,
    lookback: int = 252,
    threshold: float = 1.5,
    holding_days: int = 10,
) -> dict[str, pd.DataFrame]:
    if price_df is None or price_df.empty or len(price_df) < max(lookback + 5, 40):
        return _empty_backtest()
    prices = price_df.copy().sort_index().apply(pd.to_numeric, errors="coerce").ffill()
    returns = np.log(prices).diff().replace([np.inf, -np.inf], np.nan).fillna(0.0)
    positions = pd.DataFrame(0.0, index=prices.index, columns=prices.columns)
    for i in range(lookback, len(prices) - 1):
        active = pd.Series(0.0, index=prices.columns)
        for metric, (a, b) in PAIR_MAP.items():
            if a not in prices.columns or b not in prices.columns:
                continue
            series = _commodity_metric_series(prices.iloc[: i + 1], metric).dropna()
            hist = series.tail(lookback)
            std = hist.std()
            if len(hist) < max(30, lookback // 4) or std == 0 or not np.isfinite(std):
                continue
            z = float((hist.iloc[-1] - hist.mean()) / std)
            if abs(z) < threshold:
                continue
            if z > 0:
                active[a] -= 0.5
                active[b] += 0.5
            else:
                active[a] += 0.5
                active[b] -= 0.5
        gross = active.abs().sum()
        if gross > 0:
            active = active / gross
            end = min(i + holding_days, len(positions) - 1)
            positions.iloc[i + 1 : end + 1] = positions.iloc[i + 1 : end + 1].add(active, axis=1)
    gross_exposure = positions.abs().sum(axis=1).replace(0.0, np.nan)
    norm_positions = positions.div(gross_exposure, axis=0).fillna(0.0)
    strategy_ret = (norm_positions * returns).sum(axis=1)
    gross = norm_positions.abs().sum(axis=1).clip(upper=1.0)
    turnover = norm_positions.diff().abs().sum(axis=1).fillna(0.0)
    ret_df = pd.DataFrame({"strategy_return": strategy_ret, "gross_exposure": gross})
    trades = norm_positions[gross > 0].copy()
    return {"returns": ret_df, "stats": _performance_stats(strategy_ret, turnover=turnover), "trades": trades}


def get_bnp_signal_dashboard() -> dict[str, Any]:
    """Compute live BNP signals/backtests from available Phase 1 fetchers."""
    signals = []
    backtests: dict[str, dict[str, pd.DataFrame]] = {}
    try:
        from src.risk.gold_lppls_monitor import get_gold_bubble_monitor
        gold = get_gold_bubble_monitor()
        signals.append(build_gold_signal(gold))
        backtests["Gold"] = backtest_gold_signal(gold)
    except Exception:
        backtests["Gold"] = _empty_backtest()
    try:
        from src.risk.fx_marfa_pca_screener import fetch_fx_price_history, compute_fx_marfa_screener
        fx_prices = fetch_fx_price_history()
        fx_screen = compute_fx_marfa_screener(fx_prices)
        signals.append(build_fx_marfa_signals(fx_screen))
        backtests["FX MarFA"] = backtest_fx_marfa(fx_prices)
    except Exception:
        backtests["FX MarFA"] = _empty_backtest()
    try:
        from src.risk.commodity_dislocation_monitor import fetch_commodity_price_history, compute_commodity_dislocations
        commodity_prices = fetch_commodity_price_history()
        dislocations = compute_commodity_dislocations(commodity_prices)
        signals.append(build_commodity_signals(dislocations))
        backtests["Commodity"] = backtest_commodity_dislocations(commodity_prices)
    except Exception:
        backtests["Commodity"] = _empty_backtest()
    combined = pd.concat([s for s in signals if s is not None and not s.empty], ignore_index=True) if signals else _empty_signals()
    if combined.empty:
        combined = _empty_signals()
    return {"signals": combined, "backtests": backtests}
