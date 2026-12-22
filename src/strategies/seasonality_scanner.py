"""Seasonality Scanner — backend.

Fetches historical daily prices from daily_prices table and computes
per-DOY seasonal metrics (Sharpe, Sortino, Calmar, hit rate).
No Streamlit imports — pure pandas/numpy.
"""
from __future__ import annotations

import logging
import datetime
from datetime import date, datetime, timedelta
from typing import Optional

import numpy as np
import pandas as pd
from scipy.special import stdtr

from src.data import dao, unified_dao

logger = logging.getLogger(__name__)

# Module-level cache: (ticker, today, lookback_years) -> DataFrame
_historical_data_cache: dict = {}

# Composite spread / ratio formulas: ticker -> (underlying_symbols, computation_fn, is_spread)
_COMPOSITE_ASSETS: dict = {
    "Brent/WTI Spread": (
        ("CO1 Comdty", "CL1 Comdty"),
        lambda df: df["CO1 Comdty"] - df["CL1 Comdty"],
        True,
    ),
    "Gold/Silver Ratio": (
        ("XAU Curncy", "XAG Curncy"),
        lambda df: df["XAU Curncy"] / df["XAG Curncy"],
        False,
    ),
    "Platinum/Palladium Ratio": (
        ("XPT Curncy", "XPD Curncy"),
        lambda df: df["XPT Curncy"] / df["XPD Curncy"],
        False,
    ),
    "US 2s10s": (
        ("USGG10YR Index", "USGG2YR Index"),
        lambda df: df["USGG10YR Index"] - df["USGG2YR Index"],
        True,
    ),
    "US 2s5s": (
        ("USGG5YR Index", "USGG2YR Index"),
        lambda df: df["USGG5YR Index"] - df["USGG2YR Index"],
        True,
    ),
    "US 5s30s": (
        ("USGG30YR Index", "USGG5YR Index"),
        lambda df: df["USGG30YR Index"] - df["USGG5YR Index"],
        True,
    ),
    "US 10s30s": (
        ("USGG30YR Index", "USGG10YR Index"),
        lambda df: df["USGG30YR Index"] - df["USGG10YR Index"],
        True,
    ),
    "US 2s5s10s Butterfly": (
        ("USGG2YR Index", "USGG5YR Index", "USGG10YR Index"),
        lambda df: 2 * df["USGG5YR Index"] - df["USGG2YR Index"] - df["USGG10YR Index"],
        True,
    ),
    "US 5s10s30s Butterfly": (
        ("USGG5YR Index", "USGG10YR Index", "USGG30YR Index"),
        lambda df: 2 * df["USGG10YR Index"] - df["USGG5YR Index"] - df["USGG30YR Index"],
        True,
    ),
    "USD 2s10s": (
        ("USSW10 Curncy", "USSW2 Curncy"),
        lambda df: df["USSW10 Curncy"] - df["USSW2 Curncy"],
        True,
    ),
    "USD 2s5s": (
        ("USSW5 Curncy", "USSW2 Curncy"),
        lambda df: df["USSW5 Curncy"] - df["USSW2 Curncy"],
        True,
    ),
    "USD 5s30s": (
        ("USSW30 Curncy", "USSW5 Curncy"),
        lambda df: df["USSW30 Curncy"] - df["USSW5 Curncy"],
        True,
    ),
    "HKD 2s10s": (
        ("HDSW10 Curncy", "HDSW2 Curncy"),
        lambda df: df["HDSW10 Curncy"] - df["HDSW2 Curncy"],
        True,
    ),
    "KRW 2s10s": (
        ("KWSW10 Curncy", "KWSW2 Curncy"),
        lambda df: df["KWSW10 Curncy"] - df["KWSW2 Curncy"],
        True,
    ),
    "JPY 2s10s": (
        ("JYSOA10 Curncy", "JYSOA2 Curncy"),
        lambda df: df["JYSOA10 Curncy"] - df["JYSOA2 Curncy"],
        True,
    ),
    "HY-IG Ratio": (
        ("HYG US Equity", "LQD US Equity"),
        lambda df: df["HYG US Equity"] / df["LQD US Equity"],
        False,
    ),
    "GBP 5s10s": (
        ("BPSWS10 Curncy", "BPSWS5 Curncy"),
        lambda df: df["BPSWS10 Curncy"] - df["BPSWS5 Curncy"],
        True,
    ),
}

def benjamini_hochberg_fdr(p_values) -> np.ndarray:
    """Compute Benjamini-Hochberg step-up FDR-adjusted q-values for a sequence of p-values.

    Guarantees monotonicity in sorted order and ``0.0 <= p_i <= q_i <= 1.0``.
    """
    p = np.asarray(p_values, dtype=float)
    m = len(p)
    if m == 0:
        return np.array([], dtype=float)
    p_clean = np.clip(np.where(np.isfinite(p), p, 1.0), 0.0, 1.0)
    order = np.argsort(p_clean, kind="mergesort")
    ranked_p = p_clean[order]
    ranks = np.arange(1, m + 1, dtype=float)
    raw_q = ranked_p * (float(m) / ranks)
    # Enforce step-up monotonicity from largest rank down to 1
    adj_q = np.minimum.accumulate(raw_q[::-1])[::-1]
    adj_q = np.clip(adj_q, 0.0, 1.0)
    out = np.empty(m, dtype=float)
    out[order] = adj_q
    return out


def _compute_calendar_forward_returns(
    df: pd.DataFrame,
    window_days: int,
    is_spread: bool,
    max_gap_days: int = 10,
) -> pd.Series:
    """Compute forward returns using calendar-date exit lookup (entry + timedelta(days=window_days)).

    Matches each entry timestamp to the first trading bar on or after ``t + window_days``
    instead of shifting by ``window_days`` trading rows (which inflated 30d to ~42 calendar days).
    """
    if df.empty:
        return pd.Series(dtype=float, index=df.index)
    idx = pd.DatetimeIndex(df.index)
    px = pd.to_numeric(df["close_price"], errors="coerce").to_numpy(dtype=float)
    idx_ns = idx.asi8
    target_ns = (idx + pd.Timedelta(days=int(window_days))).asi8
    max_gap_ns = int(max_gap_days) * 86_400 * 1_000_000_000

    pos = np.searchsorted(idx_ns, target_ns, side="left")
    n = len(idx_ns)
    out = np.full(n, np.nan, dtype=float)
    valid_pos = pos < n
    if valid_pos.any():
        v_i = np.where(valid_pos)[0]
        v_p = pos[v_i]
        gap_ok = (idx_ns[v_p] - target_ns[v_i]) <= max_gap_ns
        v_i = v_i[gap_ok]
        v_p = v_p[gap_ok]
        p_entry = px[v_i]
        p_exit = px[v_p]
        if is_spread:
            out[v_i] = p_exit - p_entry
        else:
            nz = np.isfinite(p_entry) & (p_entry != 0.0) & np.isfinite(p_exit)
            out[v_i[nz]] = (p_exit[nz] / p_entry[nz]) - 1.0
    return pd.Series(out, index=df.index, dtype=float)


def _compute_window_metrics(fwd_rets: pd.Series | np.ndarray) -> dict:
    """Compute Sharpe, Sortino (target=0 semi-deviation), Calmar, hit_rate, and p_value from forward returns.

    fwd_rets: one value per historical year for a given DOY window.
    """
    arr = fwd_rets if isinstance(fwd_rets, np.ndarray) else fwd_rets.to_numpy(dtype=float)
    n = len(arr)
    if n == 0:
        return {"sharpe": 0.0, "sortino": 0.0, "calmar": 0.0,
                "hit_rate": 0.0, "mean_ret": 0.0, "worst_year_ret": 0.0, "p_value": 1.0}

    mean = float(arr.mean())
    std = float(arr.std(ddof=1)) if n > 1 else 0.0
    # Standard target-0 downside semi-deviation: sqrt(mean(min(r, 0)^2))
    neg = np.minimum(arr, 0.0)
    semi_dev = float(np.sqrt(np.mean(neg * neg)))
    worst = float(arr.min())
    max_dd = -worst if worst < 0.0 else 0.0

    sharpe = mean / std if std > 1e-12 else 0.0
    if n >= 2 and std > 1e-12:
        t_stat = mean / (std / np.sqrt(float(n)))
        p_value = float(2.0 * stdtr(n - 1, -abs(t_stat)))
    elif n >= 2 and abs(mean) > 1e-12:
        p_value = 0.0
    else:
        p_value = 1.0
    if semi_dev > 1e-12:
        sortino = mean / semi_dev
    elif mean > 0.0:
        sortino = min(10.0, abs(sharpe) * 1.5 if sharpe != 0.0 else 3.0)
    else:
        sortino = 0.0
    if max_dd > 1e-12:
        calmar = mean / max_dd
    elif mean > 0.0:
        calmar = min(10.0, abs(sharpe) * 1.2 if sharpe != 0.0 else 2.0)
    else:
        calmar = 0.0
    hit_rate = float(np.count_nonzero(arr > 0.0)) / float(n)

    return {
        "sharpe": round(sharpe, 4),
        "sortino": round(sortino, 4),
        "calmar": round(calmar, 4),
        "hit_rate": round(hit_rate, 4),
        "mean_ret": round(mean, 6),
        "worst_year_ret": round(worst, 6),
        "p_value": round(float(np.clip(p_value, 0.0, 1.0)), 6),
    }


ASSET_CLASSES: tuple[str, ...] = ("FX", "Rates", "Equities", "Commodities", "Credit")

_COMMODITY_TOKENS: tuple[str, ...] = (
    "XAU", "XAG", "XPT", "XPD", "COMDTY", "BRENT", "WTI", "GOLD", "SILVER", "PLATINUM", "PALLADIUM", "COPPER",
)
_CREDIT_TOKENS: tuple[str, ...] = (
    "LF98OAS", "HYG ", "LQD ", "SHYG ", "JNK ", "EMB ", "CDX", "HY-IG", "OAS",
)
_RATES_TOKENS: tuple[str, ...] = (
    "USGG", "USSW", "HDSW", "CCSWNI", "KWSW", "JYSOA", "BPSWS", "EESWE", "ADSW", "SDSOA",
    "MOVE ", "CNRR", "HKDI", "HIHD", "HDDR", "SCSBA",
    "2S10S", "2S5S", "5S30S", "10S30S", "5S10S", "BUTTERFLY", "RATES", "YIELD",
)
_YIELD_PCT_TO_BPS_TOKENS: tuple[str, ...] = (
    "USGG", "USSW", "HDSW", "CCSWNI", "KWSW", "JYSOA", "BPSWS", "EESWE", "ADSW", "SDSOA",
    "CNRR", "HKDI", "HIHD", "HDDR", "LF98OAS", "OAS",
    "2S10S", "2S5S", "5S30S", "10S30S", "5S10S", "BUTTERFLY", "YIELD",
)
_DIRECT_BPS_TOKENS: tuple[str, ...] = ("MOVE ",)
_DIRECT_PTS_TOKENS: tuple[str, ...] = ("SCSBA", "BRENT/WTI")
_EQUITY_TOKENS: tuple[str, ...] = (
    "SPX", "NDX", "RTY", "HSI", "HSCEI", "SHCOMP", "CSI300", "KOSPI", "TWSE", "NKY",
    "AS51", "SENSEX", "SX5E", "DAX", "UKX", "HI1 ", "VIX", "SPY ", "QQQ ", "IWM ", "EEM ",
    "US EQUITY", "HK EQUITY", "JP EQUITY", "KS EQUITY", "CH EQUITY",
)
_FX_CCY_CODES: frozenset[str] = frozenset({
    "USD", "EUR", "JPY", "GBP", "AUD", "NZD", "CAD", "CHF", "SEK", "NOK",
    "CNH", "CNY", "HKD", "SGD", "KRW", "TWD", "INR", "IDR", "MYR", "PHP", "THB",
    "PLN", "CZK", "HUF", "RON", "ZAR", "MXN", "BRL", "TRY", "ILS", "CLP", "COP",
})
_NDF_PREFIXES: tuple[str, ...] = ("KWN+", "IRN+", "IHN+", "PPN+", "MRN+", "NTN+")


def classify_asset_class(ticker: str, universe_hint: str | None = None) -> str:
    """Classify a ticker into a canonical asset class (FX, Rates, Equities, Commodities, Credit)."""
    raw = str(ticker or "").strip()
    upper = raw.upper()
    padded = f"{upper} "

    if any(tok in padded for tok in _COMMODITY_TOKENS):
        return "Commodities"
    if any(tok in padded for tok in _CREDIT_TOKENS):
        return "Credit"
    if any(tok in padded for tok in _RATES_TOKENS):
        return "Rates"
    if any(upper.startswith(pref) for pref in _NDF_PREFIXES) or "FMD " in padded or "+12M" in upper:
        return "FX"
    if any(tok in padded for tok in _EQUITY_TOKENS):
        return "Equities"

    # Standard 6-letter FX pairs or 3-letter currency spot (e.g. "EURUSD Curncy", "CNH Curncy", "DXY Index")
    head = upper.split()[0] if upper else ""
    alpha = "".join(ch for ch in head if ch.isalpha())
    if alpha == "DXY":
        return "FX"
    if len(alpha) == 6 and alpha[:3] in _FX_CCY_CODES and alpha[3:6] in _FX_CCY_CODES:
        return "FX"
    if len(alpha) == 3 and alpha in _FX_CCY_CODES and "CURNCY" in upper:
        return "FX"

    # Universe hint fallback for custom / unfamiliar tickers
    hint = str(universe_hint or "").strip().lower()
    if "commod" in hint:
        return "Commodities"
    if "credit" in hint:
        return "Credit"
    if "equit" in hint:
        return "Equities"
    if "fx" in hint or "ndf" in hint:
        return "FX"
    if "rate" in hint:
        return "Rates"
    return "FX" if "CURNCY" in upper else ("Equities" if "EQUITY" in upper else "Rates")


def get_ticker_change_spec(
    ticker: str,
    series_min: float | None = None,
) -> tuple[bool, float, str]:
    """Return ``(is_additive_diff, display_scale, unit_label)`` for a ticker.

    - Yields / swaps / breakevens / repo / HIBOR / credit OAS (quoted in ``%``):
      additive difference scaled by ``100.0`` -> ``"bps"`` (e.g. ``+0.06%`` -> ``+6.0 bps``).
    - ``MOVE Index`` (already quoted in normal-vol bps):
      additive difference scaled by ``1.0`` -> ``"bps"``.
    - Non-rate spreads or sign-crossing indices (e.g. ``Brent/WTI Spread``, ``.SCSBA Index``):
      additive difference scaled by ``1.0`` -> ``"pts"``.
    - Price assets (Equities, FX, Commodities, Credit ETFs like HYG/LQD/SHYG):
      percentage return ``(P_t / P_0 - 1)`` scaled by ``100.0`` -> ``"%"``.
    """
    raw = str(ticker or "").strip()
    upper = raw.upper()
    padded = f"{upper} "

    if any(tok in padded for tok in _DIRECT_BPS_TOKENS):
        return True, 1.0, "bps"
    if any(tok in padded for tok in _DIRECT_PTS_TOKENS):
        return True, 1.0, "pts"
    if any(tok in padded for tok in _YIELD_PCT_TO_BPS_TOKENS):
        return True, 100.0, "bps"
    if raw in _COMPOSITE_ASSETS and _COMPOSITE_ASSETS[raw][2]:
        return True, (100.0 if classify_asset_class(raw) == "Rates" else 1.0), ("bps" if classify_asset_class(raw) == "Rates" else "pts")
    if "SPREAD" in upper or "SLOPE" in upper:
        return True, 1.0, "pts"
    if series_min is not None and np.isfinite(series_min) and float(series_min) <= 0.0:
        return True, 1.0, "pts"
    return False, 100.0, "%"


def is_rate_bps_ticker(ticker: str, series_min: float | None = None) -> bool:
    """Return True if ticker changes should be expressed in basis points (bps)."""
    is_add, _, unit = get_ticker_change_spec(ticker, series_min=series_min)
    return bool(is_add and unit == "bps")


def _format_doy_window(start_doy: int, end_doy: int, window_days: int) -> str:
    """Format DOY start/end as readable calendar dates, e.g. 'Dec 16 – Jan 15 (30d)'."""
    base = date(2025, 1, 1)
    s_idx = max(1, min(365, int(start_doy))) - 1
    e_idx = max(1, min(365, int(end_doy))) - 1
    s_dt = base + timedelta(days=s_idx)
    e_dt = base + timedelta(days=e_idx)
    return f"{s_dt.strftime('%b %d')} – {e_dt.strftime('%b %d')} ({int(window_days)}d)"


def _compute_status_and_timing(
    start_doy: int,
    end_doy: int,
    window_days: int,
    *,
    current_doy: int | None = None,
) -> tuple[str, int, str]:
    """Return ``(status, days_until, timing_label)`` relative to today's day-of-year."""
    cur = int(current_doy) if current_doy is not None else datetime.now().timetuple().tm_yday
    cur = max(1, min(365, cur))
    in_window = (
        (start_doy <= cur <= start_doy + window_days)
        or (end_doy < start_doy and (cur >= start_doy or cur <= end_doy))
    )
    if in_window:
        return "Active", 0, "Active now"
    days_until = (int(start_doy) - cur) % 365
    if days_until == 0:
        days_until = 365
    if 0 < days_until <= 30:
        return "Upcoming", int(days_until), f"In {int(days_until)}d"
    return "Past", int(days_until), f"In {int(days_until)}d"


def _determine_status(start_doy: int, end_doy: int, window_days: int) -> str:
    """Return Active / Upcoming / Past relative to today's day-of-year."""
    status, _, _ = _compute_status_and_timing(start_doy, end_doy, window_days)
    return status


def sort_seasonality_results(
    df: pd.DataFrame,
    rank_col: str = "Sharpe",
) -> pd.DataFrame:
    """Sort seasonality rows strictly with Active first, then Upcoming (soonest / strongest), then Past."""
    if df is None or df.empty:
        return pd.DataFrame() if df is None else df.copy()
    out = df.copy()
    status_order = {"Active": 0, "Upcoming": 1, "Past": 2}
    out["_status_rank"] = out["Status"].map(status_order).fillna(3).astype(int) if "Status" in out.columns else 3
    sort_cols = ["_status_rank"]
    ascending = [True]
    if rank_col in out.columns:
        out["_metric_rank"] = pd.to_numeric(out[rank_col], errors="coerce").fillna(-1e9)
        sort_cols.append("_metric_rank")
        ascending.append(False)
    if "days_until" in out.columns:
        out["_days_rank"] = pd.to_numeric(out["days_until"], errors="coerce").fillna(999)
        sort_cols.append("_days_rank")
        ascending.append(True)
    out = out.sort_values(sort_cols, ascending=ascending, kind="mergesort")
    drop_cols = [c for c in ("_status_rank", "_metric_rank", "_days_rank") if c in out.columns]
    return out.drop(columns=drop_cols).reset_index(drop=True)


class SeasonalityScanner:
    def __init__(self, db_name: str = "pikachu_v2", lookback_years: int = 10) -> None:
        self.db_name = db_name
        self.lookback_years = lookback_years

    def _prefetch_market_histories(self, tickers: list[str]) -> None:
        """Batch-fetch canonical daily history once for all direct tickers to keep scans < 1.5s."""
        from src.core.dao.registry import TickerRegistry
        reg = TickerRegistry()
        cutoff = date.today() - timedelta(days=365 * self.lookback_years)
        missing_map: dict[str, tuple[str, ...]] = {}
        fetch_syms: list[str] = []
        for t in tickers:
            cache_key = (t, date.today(), self.lookback_years)
            if cache_key in _historical_data_cache or t in _COMPOSITE_ASSETS:
                continue
            resolved = reg.resolve_ticker(t)
            cands = (resolved, f"{t} Curncy") if len(t.split()) == 1 and not t.endswith("Curncy") else (resolved,)
            missing_map[t] = cands
            for c in cands:
                if c not in fetch_syms:
                    fetch_syms.append(c)
        if not fetch_syms:
            return
        df_bulk = self._safe_fetch_history(tuple(fetch_syms), cutoff)
        if df_bulk.empty:
            return
        df_bulk = df_bulk.copy()
        df_bulk.index = pd.to_datetime(df_bulk.index)
        df_bulk.index.name = "datetime"
        for t, cands in missing_map.items():
            cache_key = (t, date.today(), self.lookback_years)
            col = next((c for c in cands if c in df_bulk.columns), None)
            if col is None:
                _historical_data_cache[cache_key] = pd.DataFrame()
                continue
            ser = pd.to_numeric(df_bulk[col], errors="coerce").dropna()
            _historical_data_cache[cache_key] = ser.to_frame(name="close_price") if not ser.empty else pd.DataFrame()

    def _safe_fetch_history(self, symbols: tuple[str, ...], cutoff: date) -> pd.DataFrame:
        """Fetch history via Unified DAO with preference for instant Canonical Store read for historical analysis."""
        # 1. Primary path: query canonical store directly to avoid remote socket timeouts on historical data
        try:
            from src.data.access.requests import HistoryRequest
            comps = unified_dao._get_components()
            store = comps.query._canonical_store
            req = HistoryRequest(symbols=symbols, start=cutoff, end=date.today(), fields=("close_price",))
            ver = store.read_history(req)
            if ver is not None and ver.frame is not None and not ver.frame.empty:
                pivoted = ver.frame.pivot_table(
                    index="trade_date", columns="symbol", values="close_price", aggfunc="last"
                ).dropna(how="all")
                if not pivoted.empty and len(pivoted) >= 20:
                    return pivoted
        except Exception:
            pass

        # 2. Secondary path: Unified DAO market history facade
        try:
            from src.data.access.types import AccessPolicy
            res = unified_dao.market.history(
                symbols=symbols,
                start=cutoff,
                end=date.today(),
                fields=("close_price",),
                policy=AccessPolicy.ANALYSIS,
            )
            if res.data is not None and not res.data.dropna(how="all").empty:
                return res.data.dropna(how="all")
        except Exception:
            pass

        return pd.DataFrame()

    def get_historical_data(self, ticker: str) -> pd.DataFrame:
        """Fetch OHLC close prices for ticker from daily_prices."""
        cache_key = (ticker, date.today(), self.lookback_years)
        if cache_key in _historical_data_cache:
            return _historical_data_cache[cache_key]

        cutoff = date.today() - timedelta(days=365 * self.lookback_years)
        try:
            # 1. Handle composite spreads and synthetic ratios
            if ticker in _COMPOSITE_ASSETS:
                syms, calc_fn, _ = _COMPOSITE_ASSETS[ticker]
                df_raw = self._safe_fetch_history(syms, cutoff)
                if df_raw.empty:
                    return pd.DataFrame()
                series = calc_fn(df_raw).dropna()
                df = pd.DataFrame({"close_price": series})
                df.index = pd.to_datetime(df.index)
                df.index.name = "datetime"
                _historical_data_cache[cache_key] = df
                return df

            # 2. Canonical resolution via TickerRegistry
            from src.core.dao.registry import TickerRegistry
            resolved = TickerRegistry().resolve_ticker(ticker)

            df_raw = self._safe_fetch_history((resolved,), cutoff)
            if df_raw.empty:
                # Fallback: check if appending ' Curncy' helps for FX pairs
                if len(ticker.split()) == 1 and not ticker.endswith("Curncy"):
                    df_raw = self._safe_fetch_history((f"{ticker} Curncy",), cutoff)

            if df_raw.empty:
                return pd.DataFrame()

            df = df_raw.copy()
            if "trade_date" in df.columns:
                df = df.rename(columns={"trade_date": "datetime"}).set_index("datetime")
            df.index = pd.to_datetime(df.index)
            df.index.name = "datetime"
            if "close_price" not in df.columns:
                resolved_col = (
                    resolved if resolved in df.columns
                    else (f"{ticker} Curncy" if f"{ticker} Curncy" in df.columns
                    else (ticker if ticker in df.columns else df.columns[0]))
                )
                df["close_price"] = df[resolved_col]
            df["close_price"] = pd.to_numeric(df["close_price"], errors="coerce")
            df = df[["close_price"]].dropna()
            _historical_data_cache[cache_key] = df
            return df
        except Exception as exc:
            logger.warning("Could not fetch historical data for %s: %s", ticker, exc)
            return pd.DataFrame()

    def scan_ticker(
        self,
        ticker: str,
        window_days: int = 30,
        min_hit_rate: float = 0.65,
        min_years: int = 3,
    ) -> pd.DataFrame:
        """Scan a single ticker for seasonal windows. Evaluates both Long and Short windows."""
        try:
            df = self.get_historical_data(ticker)
            min_rows = 252 * min_years
            if df.empty or len(df) < min_rows:
                return pd.DataFrame()

            df = df.copy()
            s_min = float(df["close_price"].min()) if not df.empty else None
            is_spread, display_scale, unit_lbl = get_ticker_change_spec(ticker, series_min=s_min)

            df_sorted = df.sort_index()
            fwd_ser = _compute_calendar_forward_returns(df_sorted, window_days, is_spread)
            fwd_arr = fwd_ser.to_numpy(dtype=float)
            doy_arr = df_sorted.index.dayofyear.to_numpy(dtype=np.int32)
            valid = np.isfinite(fwd_arr)
            if not np.any(valid):
                return pd.DataFrame()
            doy_v = doy_arr[valid]
            ret_v = fwd_arr[valid]
            order = np.argsort(doy_v, kind="mergesort")
            doy_s = doy_v[order]
            ret_s = ret_v[order]
            uniq_doys, split_idx = np.unique(doy_s, return_index=True)
            grouped_arrays = list(zip(uniq_doys.tolist(), np.split(ret_s, split_idx[1:])))

            results = []
            for direction in ("Long", "Short"):
                rows_found = self._extract_top_windows(
                    grouped_arrays,
                    ticker,
                    window_days,
                    min_hit_rate,
                    min_years,
                    direction,
                    display_scale=display_scale,
                    unit_label=unit_lbl,
                )
                if rows_found:
                    results.extend(rows_found)

            return pd.DataFrame(results)
        except Exception as exc:
            logger.warning("Scan ticker failed for %s: %s", ticker, exc)
            return pd.DataFrame()

    def _extract_top_windows(
        self,
        groups,
        ticker: str,
        window_days: int,
        min_hit_rate: float,
        min_years: int,
        direction: str,
        *,
        display_scale: float | None = None,
        unit_label: str | None = None,
    ) -> list:
        """Return up to 2 non-overlapping DOY windows for given direction with BH FDR q-values."""
        evaluated: list[tuple[int, dict]] = []
        for doy, rets in groups:
            if isinstance(rets, np.ndarray):
                arr = rets[np.isfinite(rets)] if not np.isfinite(rets).all() else rets
            else:
                arr = rets.dropna().to_numpy(dtype=float)
            if len(arr) < min_years:
                continue
            if direction == "Short":
                arr = -arr
            m = _compute_window_metrics(arr)
            evaluated.append((int(doy), m))

        if not evaluated:
            return []

        # Adjust p-values across ALL evaluated DOY windows (full multiple-testing family)
        q_vals = benjamini_hochberg_fdr([m["p_value"] for _, m in evaluated])
        records = []
        for (doy, m), q_v in zip(evaluated, q_vals):
            if m["hit_rate"] < min_hit_rate:
                continue
            m_with_q = dict(m)
            m_with_q["q_value"] = round(float(q_v), 6)
            records.append((doy, m_with_q))

        records.sort(key=lambda x: x[1]["sharpe"], reverse=True)
        used_doys: list[int] = []
        picked: list[tuple[int, dict, str, int, str]] = []

        def _make_entry(doy_val: int, metrics: dict) -> tuple[int, dict, str, int, str]:
            end_d = (doy_val + window_days) % 365 or 365
            st, d_until, timing = _compute_status_and_timing(doy_val, end_d, window_days)
            return doy_val, metrics, st, d_until, timing

        enriched = [_make_entry(doy, m) for doy, m in records]

        def _non_overlapping(doy_val: int) -> bool:
            return not any(min(abs(doy_val - u), 365 - abs(doy_val - u)) < 10 for u in used_doys)

        # 1. Guarantee the strongest qualifying Active window and Upcoming window are surfaced first
        for target_status in ("Active", "Upcoming"):
            for entry in enriched:
                doy_val, _, st, _, _ = entry
                if st == target_status and _non_overlapping(doy_val):
                    used_doys.append(doy_val)
                    picked.append(entry)
                    break

        # 2. Fill remaining slots (up to 3 total, preserving top annual seasonal windows)
        for entry in enriched:
            if len(picked) >= 3:
                break
            doy_val = entry[0]
            if _non_overlapping(doy_val):
                used_doys.append(doy_val)
                picked.append(entry)

        asset_cls = classify_asset_class(ticker)
        if display_scale is None or unit_label is None:
            _, def_scale, def_unit = get_ticker_change_spec(ticker)
            scale = float(def_scale if display_scale is None else display_scale)
            unit_lbl = str(def_unit if unit_label is None else unit_label)
        else:
            scale = float(display_scale)
            unit_lbl = str(unit_label)
        dec_places = 1 if unit_lbl == "bps" else 2
        output = []
        for doy, m, st, d_until, timing in picked:
            end_doy = (doy + window_days) % 365 or 365
            mean_disp = round(m["mean_ret"] * scale, dec_places)
            worst_disp = round(m["worst_year_ret"] * scale, dec_places)
            output.append({
                "Ticker": ticker,
                "Asset Class": asset_cls,
                "Dir": direction,
                "window_days": window_days,
                "start_doy": doy,
                "end_doy": end_doy,
                "days_until": d_until,
                "Timing": timing,
                "Window": _format_doy_window(doy, end_doy, window_days),
                "Hit%": f"{int(m['hit_rate'] * 100)}%",
                "Sharpe": round(m["sharpe"], 2),
                "Sortino": round(m["sortino"], 2),
                "Calmar": round(m["calmar"], 2),
                "Unit": unit_lbl,
                "mean_ret": mean_disp,
                "worst_year_ret": worst_disp,
                "p_value": m["p_value"],
                "q_value": m["q_value"],
                "Status": st,
            })
        return output

    def scan_market(
        self,
        tickers: list[str],
        windows: list[int],
        min_hit_rate: float = 0.65,
        min_years: int = 3,
    ) -> pd.DataFrame:
        """Scan multiple tickers × multiple windows with batch history pre-warming."""
        self._prefetch_market_histories(tickers)
        all_results = []
        for ticker in tickers:
            for window_days in windows:
                try:
                    res = self.scan_ticker(ticker, window_days, min_hit_rate, min_years)
                    if not res.empty:
                        all_results.append(res)
                except Exception as exc:
                    logger.debug("Scan market error on %s (%sd): %s", ticker, window_days, exc)
        if not all_results:
            return pd.DataFrame()
        final = pd.concat(all_results, ignore_index=True)
        return sort_seasonality_results(final, rank_col="Sharpe")

    def get_monthly_heatmap_data(
        self,
        tickers: list[str],
        *,
        unit_filter: str | None = None,
    ) -> pd.DataFrame:
        """Return (Ticker x Jan..Dec) average monthly change across up to lookback_years.

        - Price assets (Equities, FX, Commodities, Credit ETFs): percentage return (``%``).
        - Rates / Yields / Swaps / Credit OAS / MOVE: basis-point change (``bps``).
        - Pass ``unit_filter="%"`` or ``unit_filter="bps"`` to isolate homogeneous units
          so rates (bps) and stocks/FX (%) are never mixed on the same heatmap colorscale.
        """
        self._prefetch_market_histories(tickers)
        months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        rows = []
        for t in tickers:
            df = self.get_historical_data(t)
            if df.empty or len(df) < 60:
                continue
            s_min = float(df["close_price"].min())
            is_add, scale, unit_lbl = get_ticker_change_spec(t, series_min=s_min)
            if unit_filter is not None and unit_lbl != unit_filter:
                continue
            m_close = df["close_price"].resample("ME").last().dropna()
            if len(m_close) < 12:
                continue
            m_ret = (m_close.diff() * scale) if is_add else (m_close.pct_change() * 100.0)
            m_ret = m_ret.dropna()
            dec = 1 if unit_lbl == "bps" else 2
            row = {"Ticker": t}
            for m_num, m_lbl in enumerate(months, start=1):
                vals = m_ret[m_ret.index.month == m_num]
                row[m_lbl] = round(float(vals.mean()), dec) if not vals.empty else np.nan
            rows.append(row)
        if not rows:
            return pd.DataFrame()
        out = pd.DataFrame(rows).set_index("Ticker")
        out.attrs["unit"] = unit_filter or "mixed"
        return out

    def get_chart_data(self, ticker: str) -> pd.DataFrame:
        """Cumulative return (%) or yield change (bps) per calendar year, indexed by day-of-year 1–365.

        Each column is a year string (e.g. '2022'). Final column 'Seasonal Avg'
        is the mean of all historical years (excluding current year).
        """
        df = self.get_historical_data(ticker)
        if df.empty:
            return pd.DataFrame()

        df = df.copy()
        df["year"] = df.index.year
        df["doy"] = df.index.dayofyear
        chart = pd.DataFrame(index=range(1, 366))
        s_min = float(df["close_price"].min())
        is_add, scale, unit_lbl = get_ticker_change_spec(ticker, series_min=s_min)

        for year, year_df in df.groupby("year"):
            year_df = year_df.drop_duplicates(subset=["doy"])
            if year_df.empty:
                continue
            base = year_df["close_price"].iloc[0]
            if is_add:
                cum_ret = (year_df["close_price"] - base) * scale
            else:
                if base == 0:
                    continue
                cum_ret = (year_df["close_price"] / base - 1.0) * 100.0
            chart[str(year)] = cum_ret.set_axis(year_df["doy"])

        chart = chart.ffill()
        current_year = str(datetime.now().year)
        hist_cols = [c for c in chart.columns if c != current_year]
        if hist_cols:
            chart["Seasonal Avg"] = chart[hist_cols].mean(axis=1)
        chart.attrs["unit"] = unit_lbl
        return chart


def pick_best_per_ticker(df: pd.DataFrame, rank_col: str = "Sharpe") -> pd.DataFrame:
    """Return one row per ticker — the row with the highest rank_col value."""
    if df.empty:
        return pd.DataFrame()
    return (
        df.sort_values(rank_col, ascending=False)
        .groupby("Ticker", sort=False)
        .first()
        .reset_index()
    )
