"""Equity Index Tracker, Return Attribution & Market Breadth Engine.

Provides quantitative calculation routines for:
1. Index Return & Point Attribution (Time A -> Time B).
2. Sector and Custom Tag Rollups.
3. Market Breadth & Divergence Detection.
4. Volume Surge Key Driver Identification.
5. Index Concentration ($N_{eff}$, Top 5/10) & Index Masking Alert.
6. Pre-Market 'What-If' Scenario Simulation.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


_INDICES_DIR = Path(__file__).resolve().parents[2] / "config" / "indices"

_CANONICAL_INDEX_ORDER: tuple[str, ...] = (
    # Asia (10)
    "HSI", "HSCEI", "HSTECH", "FTSE_A50", "KOSPI200", "NKY", "TWSE", "NIFTY", "AS51", "STI",
    # USA (4)
    "SPX", "NDX", "INDU", "SOX",
    # Europe (5)
    "SX5E", "DAX", "CAC", "UKX", "SMI",
)

_INDEX_ALIAS_MAP: dict[str, str] = {
    # Asia
    "hsi": "hsi.json",
    "hang_seng": "hsi.json",
    "hang_seng_index": "hsi.json",
    "hscei": "hscei.json",
    "h_shares": "hscei.json",
    "hstech": "hstech.json",
    "hang_seng_tech": "hstech.json",
    "ftse_a50": "ftse_a50.json",
    "ftse_china_a50": "ftse_a50.json",
    "a50": "ftse_a50.json",
    "xin9i": "ftse_a50.json",
    "kospi200": "kospi200.json",
    "kospi_200": "kospi200.json",
    "kospi": "kospi200.json",
    "kospi2": "kospi200.json",
    "nky": "nky.json",
    "nikkei": "nky.json",
    "nikkei225": "nky.json",
    "nikkei_225": "nky.json",
    "twse": "twse.json",
    "taiex": "twse.json",
    "nifty": "nifty.json",
    "nifty50": "nifty.json",
    "nifty_50": "nifty.json",
    "as51": "as51.json",
    "asx200": "as51.json",
    "asx_200": "as51.json",
    "sti": "sti.json",
    "straits_times": "sti.json",
    # USA
    "spx": "spx.json",
    "sp500": "spx.json",
    "s&p500": "spx.json",
    "s&p_500": "spx.json",
    "ndx": "ndx.json",
    "nasdaq100": "ndx.json",
    "nasdaq_100": "ndx.json",
    "indu": "indu.json",
    "dow": "indu.json",
    "djia": "indu.json",
    "dow_jones": "indu.json",
    "sox": "sox.json",
    "phlx_semiconductor": "sox.json",
    # Europe
    "sx5e": "sx5e.json",
    "euro_stoxx_50": "sx5e.json",
    "eurostoxx50": "sx5e.json",
    "eurostoxx": "sx5e.json",
    "dax": "dax.json",
    "dax40": "dax.json",
    "dax_40": "dax.json",
    "cac": "cac.json",
    "cac40": "cac.json",
    "cac_40": "cac.json",
    "ukx": "ukx.json",
    "ftse100": "ukx.json",
    "ftse_100": "ukx.json",
    "smi": "smi.json",
    "swiss_market": "smi.json",
}


def _resolve_indices_dir() -> Path:
    if _INDICES_DIR.is_dir():
        return _INDICES_DIR
    return Path("config/indices")


@functools.lru_cache(maxsize=64)
def load_index_registry(index_code: str) -> dict[str, Any]:
    """Load governed index constituent and metadata registry from config/indices.

    Args:
        index_code: Code identifying the index (e.g. 'HSI', 'SPX', 'SX5E', 'NKY').

    Returns:
        Dictionary containing index metadata and constituent list.

    Raises:
        FileNotFoundError: If the index configuration file does not exist.
        ValueError: If index_code is invalid or empty.
    """
    if not index_code or not isinstance(index_code, str):
        raise ValueError("index_code must be a non-empty string")

    norm = index_code.strip().lower().replace(" ", "_").replace("-", "_")
    filename = _INDEX_ALIAS_MAP.get(norm, f"{norm}.json")
    path = _resolve_indices_dir() / filename
    if not path.is_file():
        raise FileNotFoundError(f"Index registry not found for '{index_code}' at {path}")

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data


@functools.lru_cache(maxsize=8)
def list_available_indices(region: str | None = None) -> list[dict[str, Any]]:
    """Return metadata catalog for all governed indices, optionally filtered by region."""
    target_region = str(region).strip().lower() if region else None
    indices_dir = _resolve_indices_dir()
    out: list[dict[str, Any]] = []
    seen_codes: set[str] = set()

    def _entry_from_reg(reg: dict[str, Any]) -> dict[str, Any]:
        constituents = reg.get("constituents", [])
        wt_cov = round(sum(float(c.get("weight_pct", 0.0)) for c in constituents), 2)
        code = str(reg.get("index_code", "")).strip()
        return {
            "index_code": code,
            "index_name": str(reg.get("index_name", code)),
            "region": str(reg.get("region", "Asia")),
            "country": str(reg.get("country", "")),
            "bloomberg_ticker": str(reg.get("bloomberg_ticker") or f"{code} Index"),
            "yahoo_ticker": str(reg.get("yahoo_ticker") or ""),
            "currency": str(reg.get("currency", "")),
            "base_level": float(reg.get("base_level", 1000.0)),
            "constituent_count": len(constituents),
            "total_constituent_count": int(reg.get("total_constituent_count", len(constituents))),
            "weight_coverage_pct": float(reg.get("weight_coverage_pct", wt_cov)),
            "constituent_coverage_note": str(reg.get("constituent_coverage_note", "")),
        }

    for code in _CANONICAL_INDEX_ORDER:
        try:
            reg = load_index_registry(code)
        except FileNotFoundError:
            continue
        entry = _entry_from_reg(reg)
        seen_codes.add(entry["index_code"].upper())
        if target_region and target_region != "all" and entry["region"].lower() != target_region:
            continue
        out.append(entry)

    # Also include any additional JSON registries present on disk
    if indices_dir.is_dir():
        for p in sorted(indices_dir.glob("*.json")):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    reg = json.load(f)
                code = str(reg.get("index_code", p.stem)).strip()
                if code.upper() in seen_codes:
                    continue
                entry = _entry_from_reg(reg)
                seen_codes.add(code.upper())
                if target_region and target_region != "all" and entry["region"].lower() != target_region:
                    continue
                out.append(entry)
            except Exception:
                continue
    return out


def get_index_bloomberg_ticker(index_code: str) -> str:
    """Return canonical Bloomberg headline ticker for an index code."""
    try:
        reg = load_index_registry(index_code)
        t = str(reg.get("bloomberg_ticker") or "").strip()
        if t:
            return t
    except Exception:
        pass
    return f"{str(index_code).strip()} Index"


def get_index_yahoo_symbol_map(index_code: str) -> dict[str, str]:
    """Return mapping of Bloomberg symbol -> verified Yahoo Finance ticker."""
    mapping: dict[str, str] = {}
    try:
        reg = load_index_registry(index_code)
    except Exception:
        return mapping
    bbg_idx = str(reg.get("bloomberg_ticker") or "").strip()
    yf_idx = str(reg.get("yahoo_ticker") or "").strip()
    if bbg_idx and yf_idx:
        mapping[bbg_idx] = yf_idx
    for c in reg.get("constituents", []):
        sym = str(c.get("symbol") or "").strip()
        ys = str(c.get("yahoo_symbol") or "").strip()
        if sym and ys:
            mapping[sym] = ys
    return mapping


def _finite_round(val: Any, digits: int = 2) -> float | None:
    try:
        f = float(val)
        return round(f, digits) if np.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def compute_global_index_overview(
    indices_meta: list[dict[str, Any]],
    price_df: pd.DataFrame,
) -> list[dict[str, Any]]:
    """Compute cross-regional performance, vol, and 52W drawdown metrics from close prices."""
    if not indices_meta:
        return []
    df = price_df.copy() if isinstance(price_df, pd.DataFrame) else pd.DataFrame()
    if not df.empty:
        df.index = pd.to_datetime(df.index)
        df = df.sort_index()

    def _pct_ago(ser: pd.Series, offset: int) -> float | None:
        if len(ser) <= offset:
            return None
        base = float(ser.iloc[-1 - offset])
        last = float(ser.iloc[-1])
        if not np.isfinite(base) or base <= 0:
            return None
        return _finite_round((last / base - 1.0) * 100.0, 2)

    rows: list[dict[str, Any]] = []
    for meta in indices_meta:
        bbg_sym = meta.get("bloomberg_ticker") or f"{meta.get('index_code')} Index"
        ser = pd.Series(dtype=float)
        if not df.empty and bbg_sym in df.columns:
            ser = pd.to_numeric(df[bbg_sym], errors="coerce").dropna()

        if ser.empty:
            rows.append({
                "index_code": meta["index_code"],
                "index_name": meta["index_name"],
                "region": meta["region"],
                "country": meta.get("country", ""),
                "bloomberg_ticker": bbg_sym,
                "currency": meta.get("currency", ""),
                "as_of": None,
                "level": None,
                "chg_1d_pct": None,
                "chg_5d_pct": None,
                "chg_1m_pct": None,
                "chg_3m_pct": None,
                "chg_ytd_pct": None,
                "vol_20d_pct": None,
                "dist_52w_high_pct": None,
            })
            continue

        last = float(ser.iloc[-1])
        last_dt = pd.Timestamp(ser.index[-1])
        # YTD vs last close of prior year, falling back to first close of current year
        prior_yr = ser.loc[ser.index.year < last_dt.year]
        if not prior_yr.empty:
            ytd_base = float(prior_yr.iloc[-1])
        else:
            curr_yr = ser.loc[ser.index.year == last_dt.year]
            ytd_base = float(curr_yr.iloc[0]) if len(curr_yr) >= 2 else np.nan
        chg_ytd = _finite_round((last / ytd_base - 1.0) * 100.0, 2) if np.isfinite(ytd_base) and ytd_base > 0 else None

        rets = ser.pct_change(fill_method=None).dropna()
        vol_20d = _finite_round(float(rets.iloc[-20:].std(ddof=1)) * np.sqrt(252.0) * 100.0, 2) if len(rets) >= 5 else None

        hi_252 = float(ser.iloc[-252:].max()) if len(ser) >= 2 else last
        dist_hi = _finite_round((last / hi_252 - 1.0) * 100.0, 2) if hi_252 > 0 else None

        rows.append({
            "index_code": meta["index_code"],
            "index_name": meta["index_name"],
            "region": meta["region"],
            "country": meta.get("country", ""),
            "bloomberg_ticker": bbg_sym,
            "currency": meta.get("currency", ""),
            "as_of": str(last_dt.date()),
            "level": _finite_round(last, 2),
            "chg_1d_pct": _pct_ago(ser, 1),
            "chg_5d_pct": _pct_ago(ser, 5),
            "chg_1m_pct": _pct_ago(ser, 21),
            "chg_3m_pct": _pct_ago(ser, 63),
            "chg_ytd_pct": chg_ytd,
            "vol_20d_pct": vol_20d,
            "dist_52w_high_pct": dist_hi,
        })
    return rows


def _aggregate_attribution_groups(
    table: list[dict[str, Any]], group_key: str, is_list_attr: bool = False
) -> list[dict[str, Any]]:
    """Aggregate constituent attribution rows by sector or category tag."""
    groups: dict[str, dict[str, Any]] = {}
    for row in table:
        keys = row[group_key] if is_list_attr else [row[group_key]]
        for k in keys:
            if not k:
                continue
            item_key = "tag" if is_list_attr else group_key
            if k not in groups:
                groups[k] = {
                    item_key: k,
                    "weight_pct": 0.0,
                    "point_contribution": 0.0,
                    "pct_contribution": 0.0,
                    "constituent_count": 0,
                }
            groups[k]["weight_pct"] += row["weight_pct"]
            groups[k]["point_contribution"] += row["point_contribution"]
            groups[k]["pct_contribution"] += row["pct_contribution"]
            groups[k]["constituent_count"] += 1

    res = list(groups.values())
    for item in res:
        item["weight_pct"] = round(item["weight_pct"], 4)
        item["point_contribution"] = round(item["point_contribution"], 4)
        item["pct_contribution"] = round(item["pct_contribution"], 4)
    res.sort(key=lambda x: abs(x["point_contribution"]), reverse=True)
    return res


def _build_constituent_attribution_row(
    c: dict[str, Any], p0: float, p1: float, index_start_level: float
) -> dict[str, Any]:
    """Build a single constituent attribution row."""
    sym = c["symbol"]
    ret_pct = ((p1 - p0) / p0 * 100.0) if p0 > 0 else 0.0
    w_pct = float(c.get("weight_pct", 0.0))
    pt_contrib = (w_pct / 100.0) * (ret_pct / 100.0) * index_start_level
    pct_contrib = (w_pct / 100.0) * ret_pct
    return {
        "symbol": sym,
        "name": c.get("name", sym),
        "sector": c.get("sector", "Unknown"),
        "category_tags": c.get("category_tags", []),
        "weight_pct": round(w_pct, 4),
        "price_start": round(p0, 4),
        "price_end": round(p1, 4),
        "return_pct": round(ret_pct, 4),
        "point_contribution": round(pt_contrib, 4),
        "pct_contribution": round(pct_contrib, 4),
    }


def compute_index_level_series(
    price_df: pd.DataFrame,
    weights_map: dict[str, float],
    base_level: float = 20000.0,
) -> pd.Series:
    """Compute exact capitalization-weighted compounded daily index level time series.

    Formula:
        r(t) = sum_{i} (w_i / sum(w)) * (P_i(t) - P_i(t-1)) / P_i(t-1)
        I(0) = base_level
        I(t) = I(t-1) * (1 + r(t))

    Args:
        price_df: Historical close prices (index=dates, columns=constituent tickers).
        weights_map: Constituent weights mapping (in percent, e.g. 6.5 for 6.5%).
        base_level: Headline index level at start_date (t=0).

    Returns:
        pd.Series of index levels indexed by date, starting at base_level.
    """
    if price_df.empty or len(price_df) == 0:
        return pd.Series(dtype=float)

    df = price_df.copy()
    df.index = pd.to_datetime(df.index)
    df = df.sort_index()

    if len(df) == 1:
        return pd.Series([float(base_level)], index=df.index, name="index_level")

    # Align weights to present columns
    w_series = {col: float(weights_map.get(col, 0.0)) for col in df.columns}
    total_w = sum(w_series.values())
    if total_w <= 0:
        weights = pd.Series(1.0 / len(df.columns), index=df.columns)
    else:
        weights = pd.Series({col: w / total_w for col, w in w_series.items()})

    # Daily percentage returns per constituent
    pct_changes = df.pct_change(fill_method=None).fillna(0.0)

    # Capitalization-weighted daily market return
    daily_weighted_ret = (pct_changes * weights).sum(axis=1)
    daily_weighted_ret.iloc[0] = 0.0

    # Compound index level progression from base_level
    cum_growth = (1.0 + daily_weighted_ret).cumprod()
    idx_series = float(base_level) * cum_growth
    idx_series.name = "index_level"
    return idx_series


def compute_index_attribution(
    index_code: str,
    start_date: str,
    end_date: str,
    price_df: pd.DataFrame,
    index_start_level: float = 25500.0,
    real_index_series: pd.Series | None = None,
) -> dict[str, Any]:
    """Decompose index return and point movement across constituents, sectors, and tags.

    Args:
        index_code: Code identifying the index.
        start_date: Attribution start date (ISO string).
        end_date: Attribution end date (ISO string).
        price_df: Historical close prices (index=dates, columns=constituent tickers).
        index_start_level: Base headline index level at start_date.
        real_index_series: Optional real market daily close prices for the index.

    Returns:
        Attribution breakdown dictionary.
    """
    registry = load_index_registry(index_code)
    df = price_df.copy()
    df.index = pd.to_datetime(df.index)
    start_ts, end_ts = pd.to_datetime(start_date), pd.to_datetime(end_date)

    sub = df.loc[(df.index >= start_ts) & (df.index <= end_ts)]
    if sub.empty:
        sub = df
    p_start = sub.iloc[0]
    p_end = sub.iloc[-1]

    if real_index_series is not None and not real_index_series.empty:
        real_sub = pd.to_numeric(
            real_index_series.loc[(real_index_series.index >= start_ts) & (real_index_series.index <= end_ts)],
            errors="coerce",
        ).dropna()
        if len(real_sub) >= 2 and int(real_sub.nunique()) >= 2:
            # Align to p_df trading calendar so KPI start/end and breadth chart strictly share one series
            aligned_real = real_sub.reindex(sub.index).ffill().bfill()
            if len(aligned_real.dropna()) >= 2 and int(aligned_real.nunique()) >= 2:
                index_start_level = float(aligned_real.iloc[0])
                index_end_level = float(aligned_real.iloc[-1])
                total_pts = index_end_level - index_start_level
                total_ret = (total_pts / index_start_level) * 100.0 if index_start_level != 0 else 0.0
                index_level_ts = aligned_real
            else:
                index_end_level = None
        else:
            index_end_level = None
    else:
        index_end_level = None

    table = [
        _build_constituent_attribution_row(
            c, float(p_start[c["symbol"]]), float(p_end[c["symbol"]]), index_start_level
        )
        for c in registry.get("constituents", [])
        if c["symbol"] in p_start.index and c["symbol"] in p_end.index
    ]
    raw_pts = sum(r["point_contribution"] for r in table)
    raw_ret = sum(r["pct_contribution"] for r in table)

    if index_end_level is None:
        total_pts = raw_pts
        total_ret = raw_ret
        weights_map = {c["symbol"]: float(c.get("weight_pct", 0.0)) for c in registry.get("constituents", [])}
        index_level_ts = compute_index_level_series(sub, weights_map, index_start_level)
        index_end_level = index_start_level + total_pts

    actual_start = str(sub.index[0].date()) if len(sub) > 0 else str(start_date)
    actual_end = str(sub.index[-1].date()) if len(sub) > 0 else str(end_date)
    weight_coverage_pct = round(sum(float(r.get("weight_pct", 0.0)) for r in table), 2)

    return {
        "index_code": index_code,
        "region": str(registry.get("region", "Asia")),
        "currency": str(registry.get("currency", "")),
        "weight_coverage_pct": weight_coverage_pct,
        "constituent_count": len(table),
        "total_constituent_count": int(registry.get("total_constituent_count", len(table))),
        "constituent_coverage_note": str(registry.get("constituent_coverage_note", "")),
        "start_date": str(start_date),
        "end_date": str(end_date),
        "actual_start_date": actual_start,
        "actual_end_date": actual_end,
        "index_start_level": float(index_start_level),
        "index_end_level": round(float(index_end_level), 4),
        "total_index_points_delta": round(float(total_pts), 4),
        "total_index_return_pct": round(float(total_ret), 4),
        "index_level_series": index_level_ts,
        "constituent_table": table,
        "sector_summary": _aggregate_attribution_groups(table, "sector"),
        "tag_summary": _aggregate_attribution_groups(table, "category_tags", is_list_attr=True),
    }


def _detect_breadth_divergence(
    p_start: pd.Series,
    p_end: pd.Series,
    ma50_start_pct: float,
    ma50_end_pct: float,
    advancers: int,
    decliners: int,
) -> str:
    """Detect whether market breadth is showing bearish or bullish divergence."""
    avg_start, avg_end = float(p_start.mean()), float(p_end.mean())
    idx_up = avg_end > avg_start
    idx_down = avg_end < avg_start

    if idx_up and (ma50_end_pct < ma50_start_pct - 10.0) and (advancers < decliners):
        return "BEARISH_DIVERGENCE"
    if idx_down and (advancers > decliners) and (ma50_end_pct > ma50_start_pct + 10.0):
        return "BULLISH_DIVERGENCE"
    return "NEUTRAL"


def _compute_ma_breadth_coverage(df: pd.DataFrame) -> tuple[dict[str, float], dict[str, float]]:
    """Compute moving average coverage percentages at start and end of DataFrame."""
    ma_pcts: dict[str, float] = {}
    ma_start_pcts: dict[str, float] = {}
    for window in (20, 50, 200):
        rolling_ma = df.rolling(window=window, min_periods=1).mean()
        pct_above_series = (df > rolling_ma).mean(axis=1) * 100.0
        start_val = float(pct_above_series.iloc[1]) if len(df) > 1 else float(pct_above_series.iloc[0])
        ma_pcts[f"pct_above_{window}d_ma"] = float(pct_above_series.iloc[-1])
        ma_start_pcts[f"pct_above_{window}d_ma"] = start_val
    return ma_pcts, ma_start_pcts


def compute_market_breadth(price_df: pd.DataFrame) -> dict[str, Any]:
    """Compute market breadth metrics, moving average coverage, and divergence flags.

    Args:
        price_df: Historical close prices (index=dates, columns=constituent tickers).

    Returns:
        Dictionary of market breadth metrics and time-series.
    """
    df = price_df.copy()
    if df.empty or len(df.columns) == 0:
        return {}

    p_start, p_end = df.iloc[0], df.iloc[-1]
    rets = (p_end - p_start) / p_start.replace(0, np.nan)
    adv = int((rets > 1e-7).sum())
    dec = int((rets < -1e-7).sum())
    unc = int(len(rets) - adv - dec)

    ma_pcts, ma_start_pcts = _compute_ma_breadth_coverage(df)
    daily_diff = df.pct_change(fill_method=None)
    daily_net = (daily_diff > 1e-7).sum(axis=1) - (daily_diff < -1e-7).sum(axis=1)
    daily_net.iloc[0] = 0

    div_flag = _detect_breadth_divergence(
        p_start, p_end, ma_start_pcts["pct_above_50d_ma"], ma_pcts["pct_above_50d_ma"], adv, dec
    )

    return {
        "advancers": adv,
        "decliners": dec,
        "unchanged": unc,
        "ad_ratio": round(float(adv / max(dec, 1)), 4),
        "pct_above_20d_ma": round(ma_pcts["pct_above_20d_ma"], 2),
        "pct_above_50d_ma": round(ma_pcts["pct_above_50d_ma"], 2),
        "pct_above_200d_ma": round(ma_pcts["pct_above_200d_ma"], 2),
        "ad_line": daily_net.cumsum(),
        "divergence_flag": div_flag,
        "is_bearish_divergence": div_flag == "BEARISH_DIVERGENCE",
        "is_bullish_divergence": div_flag == "BULLISH_DIVERGENCE",
    }


def _evaluate_symbol_volume_surge(
    sym: str, series: pd.Series, w_pct: float, pt_c: float
) -> dict[str, Any] | None:
    """Evaluate volume metrics and check surge criteria for a single constituent."""
    v_latest = float(series.iloc[-1])
    lookback = series.iloc[-21:-1] if len(series) > 20 else series.iloc[:-1]
    lookback = lookback if len(lookback) > 0 else series

    mean_vol = float(lookback.mean()) if len(lookback) > 0 else v_latest
    std_vol = float(lookback.std(ddof=1)) if len(lookback) > 1 else 0.0
    std_vol = 0.0 if np.isnan(std_vol) else std_vol

    z_score = (v_latest - mean_vol) / max(std_vol, 1.0)
    vol_ratio = v_latest / max(mean_vol, 1.0)
    is_vol_spike = (z_score >= 2.0) or (vol_ratio >= 2.0)
    is_key_driver = (w_pct >= 1.5) or (abs(pt_c) >= 15.0)

    if is_vol_spike and is_key_driver:
        return {
            "symbol": sym,
            "latest_volume": v_latest,
            "avg_volume_20d": round(mean_vol, 2),
            "std_volume_20d": round(std_vol, 2),
            "z_score": round(z_score, 4),
            "volume_ratio": round(vol_ratio, 4),
            "weight_pct": round(w_pct, 4),
            "point_contribution": round(pt_c, 4),
            "is_surge": True,
        }
    return None


def compute_constituent_vol_zscores(volume_df: pd.DataFrame) -> dict[str, float]:
    """Compute 20-day volume Z-score for every constituent column in volume_df."""
    if volume_df is None or volume_df.empty:
        return {}
    out: dict[str, float] = {}
    for sym in volume_df.columns:
        series = pd.to_numeric(volume_df[sym], errors="coerce").dropna()
        if len(series) < 2:
            out[sym] = 0.0
            continue
        v_latest = float(series.iloc[-1])
        lookback = series.iloc[-21:-1] if len(series) > 20 else series.iloc[:-1]
        if lookback.empty:
            out[sym] = 0.0
            continue
        mean_vol = float(lookback.mean())
        std_vol = float(lookback.std(ddof=1)) if len(lookback) > 1 else 0.0
        if np.isnan(std_vol) or std_vol <= 1e-9:
            out[sym] = 0.0
        else:
            out[sym] = round((v_latest - mean_vol) / std_vol, 2)
    return out


def detect_volume_surges(
    volume_df: pd.DataFrame,
    weights_map: dict[str, float],
    point_contribs: dict[str, float],
) -> list[dict[str, Any]]:
    """Detect abnormal volume surges on key index drivers.

    Condition:
        (Z_V >= 2.0 or Volume / 20D_Avg >= 2.0) and (Weight >= 1.5% or |ΔI| >= 15.0 pts)

    Args:
        volume_df: Historical trading volumes (index=dates, columns=constituent tickers).
        weights_map: Dictionary mapping constituent symbols to percentage weights.
        point_contribs: Dictionary mapping constituent symbols to point contributions.

    Returns:
        List of dictionaries for constituents meeting the key driver surge criteria.
    """
    df = volume_df.copy()
    if df.empty or len(df) < 1:
        return []

    surges: list[dict[str, Any]] = []
    for sym in df.columns:
        series = df[sym].dropna()
        if len(series) == 0:
            continue
        res = _evaluate_symbol_volume_surge(
            sym, series, float(weights_map.get(sym, 0.0)), float(point_contribs.get(sym, 0.0))
        )
        if res is not None:
            surges.append(res)

    surges.sort(key=lambda x: x["z_score"], reverse=True)
    return surges


def compute_index_concentration(
    weights_map: dict[str, float],
    point_contribs: dict[str, float],
    advancers: int,
    decliners: int,
    net_index_points: float,
) -> dict[str, Any]:
    """Compute index constituent concentration metrics and Index Masking alert.

    Args:
        weights_map: Dictionary mapping symbols to weight percentages (summing to ~100).
        point_contribs: Dictionary mapping symbols to point contributions.
        advancers: Number of advancing constituents.
        decliners: Number of declining constituents.
        net_index_points: Net headline index points change (I_B - I_A).

    Returns:
        Dictionary of concentration metrics and masking status.
    """
    sorted_weights = sorted(weights_map.values(), reverse=True)
    total_w = sum(sorted_weights) if sorted_weights else 100.0
    norm_w = [w / total_w for w in sorted_weights] if total_w > 0 else []

    herfindahl = sum(w**2 for w in norm_w)
    effective_n = (1.0 / herfindahl) if herfindahl > 0 else 0.0
    cr5 = sum(sorted_weights[:5])
    cr10 = sum(sorted_weights[:10])

    top3_contribs = sum(sorted(point_contribs.values(), reverse=True)[:3])
    top3_pct = (top3_contribs / net_index_points * 100.0) if net_index_points > 0 else 0.0
    total_universe = max(advancers + decliners, len(weights_map), 1)
    decliners_ratio_pct = (decliners / total_universe) * 100.0

    is_masking = (net_index_points > 0) and (top3_pct > 80.0) and (decliners_ratio_pct > 60.0)
    summary = (
        f"🚨 Index Masking Active: Top 3 constituents drove {top3_pct:.1f}% of net gain while "
        f"{decliners_ratio_pct:.1f}% of constituents declined."
        if is_masking
        else "Healthy Market Breadth"
    )

    return {
        "effective_n": round(effective_n, 2),
        "top_5_ratio": round(cr5, 2),
        "top_10_ratio": round(cr10, 2),
        "is_masking_alert": is_masking,
        "top_3_contrib_pct": round(top3_pct, 2),
        "decliners_ratio_pct": round(decliners_ratio_pct, 2),
        "masking_summary": summary,
    }


def simulate_what_if_impact(
    current_index_level: float,
    constituent_shocks: dict[str, float],
    weights_map: dict[str, float],
) -> float:
    """Simulate headline index point change from constituent percentage price shocks.

    Formula:
        ΔI = I_0 * sum(w_k * (shock_pct_k / 100))

    Args:
        current_index_level: Base index level (e.g. 20000.0).
        constituent_shocks: Dictionary mapping symbols to percentage price shocks (e.g. 5.0 for +5%).
        weights_map: Dictionary mapping symbols to percentage weights (e.g. 8.0 for 8.0%).

    Returns:
        Estimated headline index point change (ΔI).
    """
    total_weighted_shock = 0.0
    for sym, shock_pct in constituent_shocks.items():
        w_pct = weights_map.get(sym, 0.0)
        total_weighted_shock += (w_pct / 100.0) * (shock_pct / 100.0)

    delta_pts = current_index_level * total_weighted_shock
    return round(float(delta_pts), 4)
