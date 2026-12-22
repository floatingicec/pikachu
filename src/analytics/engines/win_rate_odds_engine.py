# -*- coding: utf-8 -*-
"""
CICC Win-Rate vs. Risk-Reward Odds Engine (胜率 vs. 赔率).

Places every asset on CICC's two-axis framework:

* **Win rate (胜率)** – probability the forward ``horizon_days`` return is positive,
  blending the unconditional historical hit rate with the hit rate conditioned on
  the asset's current trend regime (momentum + base rate).
* **Odds (赔率)** – how much the asset pays when right vs. when wrong, combining a
  valuation/drawdown percentile (cheap / deeply drawn-down = high odds) with the
  empirical payoff ratio ``b = avg_win / |avg_loss|``.

Quadrants (50% crosshairs):
    Sweet Spot (High Win-Rate & High Odds)       win >= 0.5, odds >= 0.5
    Convexity / Contrarian (Low Win-Rate, High Odds)  win < 0.5, odds >= 0.5
    Crowded Momentum (High Win-Rate, Low Odds)   win >= 0.5, odds < 0.5
    Avoid / Short (Low Win-Rate & Low Odds)      win < 0.5, odds < 0.5

It also returns the exact mathematical frontier for the raw-odds view: expected value
``EV = p * b - (1 - p) = 0`` ⇔ ``b = (1 - p) / p`` and Kelly ``f* = (p b - (1 - p)) / b``.

Prices come exclusively from ``UnifiedDAO`` (strict Zero-Mock); yields are converted to
approximate duration-scaled bond returns (``-D * Δy``) so bonds carry the correct sign.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import logging
import math
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.data import unified_dao
from src.data.access import AccessPolicy, DataStatus

logger = logging.getLogger(__name__)

TRADING_DAYS = 252
QUADRANT_SWEET = "Sweet Spot (High Win-Rate & High Odds)"
QUADRANT_CONVEX = "Convexity / Contrarian (Low Win-Rate, High Odds)"
QUADRANT_CROWDED = "Crowded Momentum (High Win-Rate, Low Odds)"
QUADRANT_AVOID = "Avoid / Short (Low Win-Rate & Low Odds)"
QUADRANTS: Tuple[str, ...] = (QUADRANT_SWEET, QUADRANT_CONVEX, QUADRANT_CROWDED, QUADRANT_AVOID)

# (symbol, label, asset_class, is_yield, modified_duration)
UniverseEntry = Tuple[str, str, str, bool, float]

GLOBAL_CROSS_ASSET: Tuple[UniverseEntry, ...] = (
    ("SPX Index", "S&P 500", "Equities", False, 0.0),
    ("NDX Index", "Nasdaq 100", "Equities", False, 0.0),
    ("NKY Index", "Nikkei 225", "Equities", False, 0.0),
    ("HSI Index", "Hang Seng", "Equities", False, 0.0),
    ("HSTECH Index", "Hang Seng Tech", "Equities", False, 0.0),
    ("SHSZ300 Index", "CSI 300", "Equities", False, 0.0),
    ("SHCOMP Index", "Shanghai Composite", "Equities", False, 0.0),
    ("KOSPI Index", "KOSPI", "Equities", False, 0.0),
    ("TWSE Index", "TAIEX", "Equities", False, 0.0),
    ("SX5E Index", "Euro Stoxx 50", "Equities", False, 0.0),
    ("UKX Index", "FTSE 100", "Equities", False, 0.0),
    ("USGG10YR Index", "US Long Bonds (10Y)", "Rates", True, 8.5),
    ("USGG2YR Index", "US Short Bonds (2Y)", "Rates", True, 1.9),
    ("TLT US Equity", "TLT (20Y+ UST ETF)", "Rates", False, 0.0),
    ("HYG US Equity", "US High Yield (HYG)", "Credit", False, 0.0),
    ("LQD US Equity", "US IG Credit (LQD)", "Credit", False, 0.0),
    ("XAU Curncy", "Gold", "Commodities", False, 0.0),
    ("CL1 Comdty", "WTI Crude", "Commodities", False, 0.0),
    ("HG1 Comdty", "Copper", "Commodities", False, 0.0),
    ("DXY Curncy", "US Dollar Index", "FX", False, 0.0),
    ("EURUSD Curncy", "EUR/USD", "FX", False, 0.0),
    ("USDJPY Curncy", "USD/JPY", "FX", False, 0.0),
    ("USDCNH Curncy", "USD/CNH", "FX", False, 0.0),
)

FX_MAJORS_EM: Tuple[UniverseEntry, ...] = tuple(
    (f"{p} Curncy", f"{p[:3]}/{p[3:]}", "FX", False, 0.0)
    for p in (
        "EURUSD", "USDJPY", "GBPUSD", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD", "USDCNH",
        "USDKRW", "USDSGD", "USDINR", "USDIDR", "USDTWD", "USDMXN", "USDZAR", "USDBRL",
    )
)

GLOBAL_EQUITIES: Tuple[UniverseEntry, ...] = (
    ("SPX Index", "S&P 500", "Equities", False, 0.0),
    ("NDX Index", "Nasdaq 100", "Equities", False, 0.0),
    ("RTY Index", "Russell 2000", "Equities", False, 0.0),
    ("SX5E Index", "Euro Stoxx 50", "Equities", False, 0.0),
    ("DAX Index", "DAX", "Equities", False, 0.0),
    ("CAC Index", "CAC 40", "Equities", False, 0.0),
    ("UKX Index", "FTSE 100", "Equities", False, 0.0),
    ("NKY Index", "Nikkei 225", "Equities", False, 0.0),
    ("HSI Index", "Hang Seng", "Equities", False, 0.0),
    ("KOSPI Index", "KOSPI", "Equities", False, 0.0),
    ("TWSE Index", "TAIEX", "Equities", False, 0.0),
    ("AS51 Index", "ASX 200", "Equities", False, 0.0),
    ("NIFTY Index", "Nifty 50", "Equities", False, 0.0),
    ("STI Index", "Straits Times", "Equities", False, 0.0),
    ("SHCOMP Index", "Shanghai Composite", "Equities", False, 0.0),
)

COMMODITIES_RATES: Tuple[UniverseEntry, ...] = (
    ("XAU Curncy", "Gold", "Commodities", False, 0.0),
    ("XAG Curncy", "Silver", "Commodities", False, 0.0),
    ("CL1 Comdty", "WTI Crude", "Commodities", False, 0.0),
    ("CO1 Comdty", "Brent Crude", "Commodities", False, 0.0),
    ("HG1 Comdty", "Copper", "Commodities", False, 0.0),
    ("C 1 Comdty", "Corn", "Commodities", False, 0.0),
    ("NG1 Comdty", "Natural Gas", "Commodities", False, 0.0),
    ("USGG2YR Index", "UST 2Y (bond return)", "Rates", True, 1.9),
    ("USGG5YR Index", "UST 5Y (bond return)", "Rates", True, 4.5),
    ("USGG10YR Index", "UST 10Y (bond return)", "Rates", True, 8.5),
    ("USGG30YR Index", "UST 30Y (bond return)", "Rates", True, 17.5),
    ("GDBR10 Index", "Bund 10Y (bond return)", "Rates", True, 8.8),
    ("GJGB10 Index", "JGB 10Y (bond return)", "Rates", True, 9.2),
    ("TLT US Equity", "TLT (20Y+ UST ETF)", "Rates", False, 0.0),
)

UNIVERSES: Dict[str, Tuple[UniverseEntry, ...]] = {
    "GLOBAL_CROSS_ASSET": GLOBAL_CROSS_ASSET,
    "FX_MAJORS_EM": FX_MAJORS_EM,
    "GLOBAL_EQUITIES": GLOBAL_EQUITIES,
    "COMMODITIES_RATES": COMMODITIES_RATES,
}
UNIVERSE_LABELS: Dict[str, str] = {
    "GLOBAL_CROSS_ASSET": "Global Cross-Asset",
    "FX_MAJORS_EM": "FX Majors & EM",
    "GLOBAL_EQUITIES": "Global Equities",
    "COMMODITIES_RATES": "Commodities & Rates",
}

_RESULT_COLUMNS: Tuple[str, ...] = (
    "symbol", "label", "asset_class", "quadrant",
    "win_rate", "win_rate_uncond", "win_rate_cond", "trend_up",
    "cicc_odds_score", "valuation_odds_pctile", "payoff_ratio", "payoff_ratio_rank_norm",
    "avg_win_pct", "avg_loss_pct", "expected_value_pct", "kelly_fraction", "half_kelly_fraction",
    "sharpe_ann", "drawdown_from_high_pct", "composite_score", "n_obs", "n_fwd_obs", "last_price", "as_of",
)


def classify_quadrant(win_rate: float, odds: float) -> str:
    """Map (win_rate, odds) in [0, 1] to one of the four CICC quadrants."""
    hi_w = float(win_rate) >= 0.5
    hi_o = float(odds) >= 0.5
    if hi_w and hi_o:
        return QUADRANT_SWEET
    if hi_o:
        return QUADRANT_CONVEX
    if hi_w:
        return QUADRANT_CROWDED
    return QUADRANT_AVOID


def kelly_fraction(prob: float, payoff_ratio: float) -> float:
    """Kelly fraction ``f* = (p b - (1 - p)) / b`` clipped to ``[-1, 1]``."""
    b = float(payoff_ratio)
    if not (np.isfinite(b) and b > 0):
        return 0.0
    return float(np.clip((float(prob) * b - (1.0 - float(prob))) / b, -1.0, 1.0))


def breakeven_payoff_ratio(prob: float) -> float:
    """EV = 0 frontier: ``b = (1 - p) / p``."""
    p = float(prob)
    return float((1.0 - p) / p) if p > 0 else float("inf")


def _yield_to_bond_index(yields_pct: pd.Series, duration: float) -> pd.Series:
    """Convert a yield (percent) series into a duration-scaled bond total-return index."""
    dy = yields_pct.diff() / 100.0
    ret = (-float(duration) * dy).fillna(0.0)
    return np.exp(ret.cumsum())


def compute_asset_win_rate_and_odds(
    prices: pd.Series,
    *,
    horizon_days: int = 63,
    lookback_years: int = 3,
    is_yield: bool = False,
    duration: float = 8.5,
    min_obs: Optional[int] = None,
) -> Dict[str, Any]:
    """Win rate, CICC odds, payoff ratio, EV, Kelly and quadrant for one asset.

    Parameters
    ----------
    prices : pd.Series
        Daily close (or yield in percent when ``is_yield=True``) indexed by date.
    horizon_days : int
        Forward holding horizon in trading days (21 / 63 / 126 / 252).
    lookback_years : int
        Trailing history used for hit rates, payoff and valuation percentile.
    is_yield : bool
        When True, converts yield changes to approximate bond returns ``-D * Δy``.
    duration : float
        Modified duration used for the yield-to-return conversion.

    Returns
    -------
    dict
        ``win_rate``, ``win_rate_uncond``, ``win_rate_cond``, ``trend_up``, ``avg_win_pct``,
        ``avg_loss_pct``, ``payoff_ratio``, ``payoff_ratio_norm`` (``b / (1 + b)``),
        ``valuation_odds_pctile``, ``cicc_odds_score``, ``expected_value_pct``,
        ``kelly_fraction``, ``half_kelly_fraction``, ``sharpe_ann``, ``drawdown_from_high_pct``,
        ``quadrant``, ``n_obs``, ``n_fwd_obs``, ``last_price``, ``as_of`` and ``data_status``
        (``UNAVAILABLE`` with ``reason`` when history is insufficient).
    """
    h = max(1, int(horizon_days))
    lb = max(1, int(lookback_years)) * TRADING_DAYS
    need = int(min_obs) if min_obs is not None else h + max(TRADING_DAYS, lb // 2)
    s = pd.to_numeric(pd.Series(prices), errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    s = s[~s.index.duplicated(keep="last")].sort_index()
    if not is_yield:
        s = s[s > 0]
    if len(s) < need:
        return {
            "data_status": DataStatus.UNAVAILABLE.value,
            "reason": f"insufficient history ({len(s)} obs < {need} required for {h}D horizon / {lookback_years}Y lookback)",
            "n_obs": int(len(s)),
        }
    last_raw = float(s.iloc[-1])
    as_of = pd.Timestamp(s.index[-1]).date().isoformat()
    level = _yield_to_bond_index(s, duration) if is_yield else s
    level = level.iloc[-(lb + h):] if len(level) > lb + h else level
    n = len(level)
    vals = level.to_numpy(dtype=float)

    fwd = vals[h:] / vals[:-h] - 1.0            # forward return realised from t to t+h
    trail = np.full(n, np.nan)
    trail[h:] = vals[h:] / vals[:-h] - 1.0       # trailing h-day return at t (regime)
    fwd_regime = trail[: n - h]                  # regime known at t for each forward window
    wins = fwd > 0.0
    win_uncond = float(wins.mean())
    current_up = bool(trail[-1] > 0.0) if np.isfinite(trail[-1]) else bool(vals[-1] >= vals[0])
    mask = np.isfinite(fwd_regime) & ((fwd_regime > 0.0) == current_up)
    if int(mask.sum()) >= 20:
        win_cond = float(wins[mask].mean())
        win_rate = 0.5 * win_uncond + 0.5 * win_cond
    else:
        win_cond = None
        win_rate = win_uncond

    pos, neg = fwd[fwd > 0.0], fwd[fwd <= 0.0]
    avg_win = float(pos.mean()) if pos.size else 0.0
    avg_loss = float(neg.mean()) if neg.size else 0.0
    if avg_loss < 0.0:
        payoff = avg_win / abs(avg_loss)
    else:
        payoff = 10.0 if avg_win > 0 else 1.0
    payoff = float(min(payoff, 10.0))
    payoff_norm = payoff / (1.0 + payoff)

    window = vals[-lb:] if n > lb else vals
    pct_rank = float((window <= vals[-1]).sum() - 1) / max(len(window) - 1, 1)
    valuation_odds = float(np.clip(1.0 - pct_rank, 0.0, 1.0))
    cicc_odds = float(np.clip(0.5 * valuation_odds + 0.5 * payoff_norm, 0.0, 1.0))

    ev = win_rate * avg_win - (1.0 - win_rate) * abs(avg_loss)
    kelly = kelly_fraction(win_rate, payoff)
    daily = np.diff(window) / window[:-1]
    sd = float(np.std(daily, ddof=1)) if daily.size > 2 else 0.0
    sharpe = float(np.mean(daily) / sd * math.sqrt(TRADING_DAYS)) if sd > 0 else 0.0
    dd = float((vals[-1] / float(np.max(window)) - 1.0) * 100.0)

    return {
        "data_status": DataStatus.VALID.value,
        "win_rate": float(win_rate),
        "win_rate_uncond": win_uncond,
        "win_rate_cond": win_cond,
        "trend_up": current_up,
        "avg_win_pct": avg_win * 100.0,
        "avg_loss_pct": avg_loss * 100.0,
        "payoff_ratio": payoff,
        "payoff_ratio_norm": payoff_norm,
        "valuation_odds_pctile": valuation_odds,
        "cicc_odds_score": cicc_odds,
        "expected_value_pct": ev * 100.0,
        "kelly_fraction": kelly,
        "half_kelly_fraction": 0.5 * kelly,
        "sharpe_ann": sharpe,
        "drawdown_from_high_pct": dd,
        "quadrant": classify_quadrant(win_rate, cicc_odds),
        "n_obs": int(n),
        "n_fwd_obs": int(fwd.size),
        "last_price": last_raw,
        "as_of": as_of,
        "horizon_days": h,
        "lookback_years": int(lookback_years),
        "is_yield": bool(is_yield),
    }


def build_frontier_curve(
    p_grid: Optional[Iterable[float]] = None,
    *,
    half_kelly_levels: Sequence[float] = (0.05, 0.10, 0.20),
    b_cap: float = 10.0,
) -> Dict[str, Any]:
    """Exact EV = 0 break-even curve ``b = (1-p)/p`` and Half-Kelly contours.

    For a target half-Kelly fraction ``h`` (full Kelly ``f = 2h``), the contour is
    ``b = (1 - p) / (p - f)`` for ``p > f``; points above ``b_cap`` are returned as ``None``.
    """
    ps = np.round(np.asarray(list(p_grid) if p_grid is not None else np.linspace(0.05, 0.95, 91), dtype=float), 6)

    def _cap(v: float) -> Optional[float]:
        return float(v) if np.isfinite(v) and 0.0 < v <= b_cap else None

    contours: Dict[str, List[Optional[float]]] = {}
    for hk in half_kelly_levels:
        f = 2.0 * float(hk)
        contours[f"{hk * 100:.0f}%"] = [_cap((1.0 - p) / (p - f)) if p > f else None for p in ps]
    return {
        "p": [float(p) for p in ps],
        "b_breakeven": [_cap(breakeven_payoff_ratio(p)) for p in ps],
        "half_kelly_contours": contours,
        "b_cap": float(b_cap),
    }


def _resolve_universe(universe: str, custom_symbols: Optional[Sequence[Any]]) -> Tuple[str, List[UniverseEntry]]:
    if custom_symbols:
        entries: List[UniverseEntry] = []
        for item in custom_symbols:
            if isinstance(item, (tuple, list)):
                sym = str(item[0])
                label = str(item[1]) if len(item) > 1 else sym
                cls = str(item[2]) if len(item) > 2 else "Custom"
                is_y = bool(item[3]) if len(item) > 3 else False
                dur = float(item[4]) if len(item) > 4 else 8.5
            else:
                sym, label, cls, is_y, dur = str(item), str(item), "Custom", False, 8.5
            entries.append((sym, label, cls, is_y, dur))
        return "CUSTOM", entries
    key = str(universe or "GLOBAL_CROSS_ASSET").strip().upper().replace(" ", "_").replace("&", "").replace("__", "_")
    if key not in UNIVERSES:
        raise ValueError(f"Unknown universe {universe!r}; choose from {sorted(UNIVERSES)}")
    return key, list(UNIVERSES[key])


def _load_close_panel(data_access: Any, symbols: Sequence[str], start: date, end: date) -> pd.DataFrame:
    """Single batched read-only DAO close-price panel (date index x symbol columns)."""
    market = getattr(data_access, "market", None)
    if market is None or not symbols:
        return pd.DataFrame()
    try:
        from src.data.access.live_helpers import load_live_history
        res = load_live_history(
            market,
            symbols=tuple(dict.fromkeys(symbols)),
            start=start,
            end=end,
            fields=("close_price",),
        )
        raw = getattr(res, "data", None)
    except TypeError:
        res = market.history(symbols=tuple(dict.fromkeys(symbols)), start=start, end=end, fields=("close_price",))
        raw = getattr(res, "data", None)
    except Exception as exc:
        logger.warning("Win-rate/odds DAO read failed: %s", exc)
        return pd.DataFrame()
    if raw is None or not isinstance(raw, pd.DataFrame) or raw.empty:
        return pd.DataFrame()
    out = raw.copy()
    if isinstance(out.columns, pd.MultiIndex):
        lvl0, lvl1 = set(out.columns.get_level_values(0)), set(out.columns.get_level_values(1))
        if "close_price" in lvl1:
            out = out.xs("close_price", axis=1, level=1)
        elif "close_price" in lvl0:
            out = out.xs("close_price", axis=1, level=0)
    elif {"trade_date", "symbol", "close_price"}.issubset(out.columns):
        out = out.assign(trade_date=pd.to_datetime(out["trade_date"])).pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="last"
        )
    out.index = pd.to_datetime(out.index, errors="coerce")
    out = out[~out.index.isna()].sort_index()
    return out.apply(pd.to_numeric, errors="coerce")


_PANEL_CACHE_TTL_SEC = 600.0
_PANEL_CACHE_LOCK = threading.Lock()
_PANEL_CACHE: Dict[Tuple[int, Tuple[str, ...], date], Tuple[float, date, pd.DataFrame]] = {}


def clear_panel_cache() -> None:
    """Drop cached DAO price panels (forces the next build to re-read Unified DAO)."""
    with _PANEL_CACHE_LOCK:
        _PANEL_CACHE.clear()


def _load_close_panel_cached(data_access: Any, symbols: Sequence[str], start: date, end: date) -> pd.DataFrame:
    """TTL-cached panel read; a cached wider window is sliced instead of re-querying the DAO."""
    key = (id(data_access), tuple(sorted(dict.fromkeys(symbols))), end)
    now = time.monotonic()
    with _PANEL_CACHE_LOCK:
        hit = _PANEL_CACHE.get(key)
    if hit is not None and (now - hit[0]) < _PANEL_CACHE_TTL_SEC and hit[1] <= start:
        return hit[2].loc[hit[2].index >= pd.Timestamp(start)].copy()
    panel = _load_close_panel(data_access, symbols, start, end)
    if not panel.empty:
        with _PANEL_CACHE_LOCK:
            _PANEL_CACHE[key] = (now, start, panel)
    return panel


def _pct_rank(s: pd.Series) -> pd.Series:
    if len(s) <= 1:
        return pd.Series(0.5, index=s.index)
    return (s.rank(method="average") - 1.0) / (len(s) - 1.0)


def build_win_rate_odds_universe(
    universe: str = "GLOBAL_CROSS_ASSET",
    *,
    horizon_days: int = 63,
    lookback_years: int = 3,
    custom_symbols: Optional[Sequence[Any]] = None,
    data_access: Any = unified_dao,
) -> Dict[str, Any]:
    """Compute the CICC win-rate vs. odds map for a curated live universe.

    The CICC odds score is recomputed cross-sectionally as
    ``0.5 * valuation_odds_pctile + 0.5 * payoff_ratio_rank_norm`` (payoff-ratio percentile
    rank across the universe), and assets are sorted by ``composite_score``
    (``0.5 * rank(EV) + 0.5 * rank(Kelly)``).

    Returns
    -------
    dict with keys ``data_status``, ``universe``, ``universe_label``, ``horizon_days``,
    ``lookback_years``, ``as_of``, ``df`` (JSON-safe DataFrame, columns per ``_RESULT_COLUMNS``),
    ``frontier_curve``, ``quadrant_counts`` (quadrant -> count), ``quadrant_by_class``
    (asset class -> quadrant -> count), ``skipped`` (list of {symbol, reason}) and ``warnings``.
    """
    key, entries = _resolve_universe(universe, custom_symbols)
    h = max(1, int(horizon_days))
    ly = max(1, int(lookback_years))
    frontier = build_frontier_curve()
    base = {
        "universe": key,
        "universe_label": UNIVERSE_LABELS.get(key, "Custom"),
        "horizon_days": h,
        "lookback_years": ly,
        "frontier_curve": frontier,
    }
    end = date.today()
    start = end - timedelta(days=int((ly * TRADING_DAYS + h) * 7 / 5) + 45)
    panel = _load_close_panel_cached(data_access, [e[0] for e in entries], start, end)
    if panel.empty:
        return {
            **base,
            "data_status": DataStatus.UNAVAILABLE.value,
            "as_of": None,
            "df": pd.DataFrame(columns=list(_RESULT_COLUMNS)),
            "quadrant_counts": {q: 0 for q in QUADRANTS},
            "quadrant_by_class": {},
            "skipped": [{"symbol": e[0], "reason": "no Unified DAO data"} for e in entries],
            "warnings": ["Unified DAO returned no price history for this universe (DataStatus.UNAVAILABLE)."],
        }

    rows: List[Dict[str, Any]] = []
    skipped: List[Dict[str, str]] = []
    for sym, label, cls, is_y, dur in entries:
        if sym not in panel.columns:
            skipped.append({"symbol": sym, "reason": "no Unified DAO data"})
            continue
        res = compute_asset_win_rate_and_odds(
            panel[sym], horizon_days=h, lookback_years=ly, is_yield=is_y, duration=dur
        )
        if res.get("data_status") != DataStatus.VALID.value:
            skipped.append({"symbol": sym, "reason": str(res.get("reason", "unavailable"))})
            continue
        rows.append({"symbol": sym, "label": label, "asset_class": cls, **res})

    if not rows:
        return {
            **base,
            "data_status": DataStatus.UNAVAILABLE.value,
            "as_of": None,
            "df": pd.DataFrame(columns=list(_RESULT_COLUMNS)),
            "quadrant_counts": {q: 0 for q in QUADRANTS},
            "quadrant_by_class": {},
            "skipped": skipped,
            "warnings": ["No asset in the universe has sufficient live history (DataStatus.UNAVAILABLE)."],
        }

    df = pd.DataFrame(rows)
    df["payoff_ratio_rank_norm"] = _pct_rank(df["payoff_ratio"])
    df["cicc_odds_score"] = (0.5 * df["valuation_odds_pctile"] + 0.5 * df["payoff_ratio_rank_norm"]).clip(0.0, 1.0)
    df["quadrant"] = [classify_quadrant(w, o) for w, o in zip(df["win_rate"], df["cicc_odds_score"])]
    df["composite_score"] = 0.5 * _pct_rank(df["expected_value_pct"]) + 0.5 * _pct_rank(df["kelly_fraction"])
    df = df.sort_values(["composite_score", "expected_value_pct"], ascending=False).reset_index(drop=True)
    for col in _RESULT_COLUMNS:
        if col not in df.columns:
            df[col] = None
    df = df[list(_RESULT_COLUMNS)]
    num_cols = df.select_dtypes(include=[np.number]).columns
    df[num_cols] = df[num_cols].replace([np.inf, -np.inf], np.nan)
    df = df.astype(object).where(pd.notna(df), None)

    counts = {q: int((df["quadrant"] == q).sum()) for q in QUADRANTS}
    by_class: Dict[str, Dict[str, int]] = {}
    for cls, grp in df.groupby("asset_class"):
        by_class[str(cls)] = {q: int((grp["quadrant"] == q).sum()) for q in QUADRANTS}
    warnings = [f"{s['symbol']}: {s['reason']}" for s in skipped]
    status = DataStatus.VALID.value if not skipped else DataStatus.DEGRADED.value
    return {
        **base,
        "data_status": status,
        "as_of": max(str(a) for a in df["as_of"] if a),
        "df": df,
        "quadrant_counts": counts,
        "quadrant_by_class": by_class,
        "skipped": skipped,
        "warnings": warnings,
    }


__all__ = [
    "COMMODITIES_RATES",
    "FX_MAJORS_EM",
    "GLOBAL_CROSS_ASSET",
    "GLOBAL_EQUITIES",
    "QUADRANTS",
    "UNIVERSES",
    "UNIVERSE_LABELS",
    "breakeven_payoff_ratio",
    "build_frontier_curve",
    "build_win_rate_odds_universe",
    "classify_quadrant",
    "clear_panel_cache",
    "compute_asset_win_rate_and_odds",
    "kelly_fraction",
]
