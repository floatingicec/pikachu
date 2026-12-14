# -*- coding: utf-8 -*-
"""Orthogonal local data loader for the refactored Howard Marks-Style Cycle Map.

Aggregates non-collinear Macro, Rates/Curve, Credit/SLOOS, Liquidity/Funding,
Real-Yield Valuation, and Multi-Asset Risk Appetite / Breadth series strictly
from local parquet LKG caches and canonical MariaDB stores (``daily_prices``,
``fred_series_data``, ``ir_curves``, ``curve_objects``).

Design invariants:
- ZERO live HTTP or Bloomberg network I/O at read time (``allow_ingest=False``).
- Sub-second latency for Dash layout & callback execution.
- Fail-closed / graceful partial-data behavior when any table or series is absent.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
from sqlalchemy import text

from src.core.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

# Market symbols loaded in one batched canonical DAO query (allow_ingest=False)
CYCLE_MAP_MARKET_SYMBOLS: tuple[str, ...] = (
    # Equity indices & breadth
    "SPX Index",
    "SHCOMP Index",
    "SX5E Index",
    "NKY Index",
    "UKX Index",
    "HSI Index",
    "RSP US Equity",
    "IWM US Equity",
    "RTY Index",
    # FX & commodities
    "DXY Curncy",
    "DXY Index",
    "USDCNH Curncy",
    "EURUSD Curncy",
    "USDJPY Curncy",
    "GBPUSD Curncy",
    "HG1 Comdty",
    "XAU Curncy",
    # Rates, breakeven, credit & swaps
    "USGG3M Index",
    "USGG2YR Index",
    "USGG10YR Index",
    "USGGBE10 Index",
    "LF98OAS Index",
    "HYG US Equity",
    "LQD US Equity",
    "CNH3M Curncy",
    "EUR3M Curncy",
    "JPY3M Curncy",
    "GBP3M Curncy",
    "EUSA2 Curncy",
    "EUSA10 Curncy",
    "JYSO2 Curncy",
    "JYSO10 Curncy",
    "HDSW2 Curncy",
    "HDSW10 Curncy",
    # Multi-asset implied vol
    "VIX Index",
    "VIX3M Index",
    "MOVE Index",
    "EURUSDV1M Curncy",
    "USDJPYV1M Curncy",
)

# Orthogonal FRED series keyed with forward-fill business-day limits matching release cadence
FRED_FFILL_LIMITS: dict[str, int] = {
    # Daily FRED
    "T10Y3M": 10,
    "T10Y2Y": 10,
    "DFII10": 10,
    "EFFR": 10,
    "T10YIE": 10,
    "BAMLH0A0HYM2": 10,
    "BAMLC0A0CM": 10,
    "RRPONTSYD": 10,
    # Weekly FRED
    "ICSA": 15,
    "NFCI": 15,
    "NFCICREDIT": 15,
    "NFCILEVERAGE": 15,
    "NFCIRISK": 15,
    "WALCL": 15,
    "WTREGEN": 15,
    "MORTGAGE30US": 15,
    # Monthly FRED
    "PAYEMS": 65,
    "UNEMPLOY": 65,
    "INDPRO": 65,
    # Quarterly Fed SLOOS
    "DRTSCILM": 135,
}

_COUNTRY_TO_CCY: dict[str, tuple[str, ...]] = {
    "US": ("USD",),
    "CN": ("CNY", "CNH"),
    "EZ": ("EUR",),
    "JP": ("JPY",),
    "UK": ("GBP",),
    "HK": ("HKD",),
    "GLOBAL": ("USD", "EUR"),
}

# Fallback swap/govt ticker pairs when ir_curves/curve_objects lack tail observations
_COUNTRY_SWAP_PAIRS: dict[str, tuple[str, str]] = {
    "US": ("USGG2YR Index", "USGG10YR Index"),
    "EZ": ("EUSA2 Curncy", "EUSA10 Curncy"),
    "JP": ("JYSO2 Curncy", "JYSO10 Curncy"),
    "HK": ("HDSW2 Curncy", "HDSW10 Curncy"),
}


def _read_fred_parquet_or_db(
    series_ids: Sequence[str],
    start_d: dt.date,
    end_d: dt.date,
    dao_mod: Any,
) -> dict[str, pd.Series]:
    """Read FRED series strictly from local parquet cache, falling back to MariaDB fred_series_data."""
    cache_dir = PROJECT_ROOT / "data" / "cache" / "macro"
    out: dict[str, pd.Series] = {}
    missing_for_db: list[str] = []
    start_ts = pd.Timestamp(start_d)
    end_ts = pd.Timestamp(end_d)

    for sid in series_ids:
        pq_path = cache_dir / f"fred_{sid.upper()}.parquet"
        loaded = False
        if pq_path.is_file():
            try:
                df = pd.read_parquet(pq_path)
                if not df.empty and "value" in df.columns:
                    s = pd.to_numeric(df["value"], errors="coerce").dropna()
                    s.index = pd.to_datetime(s.index)
                    s = s.sort_index()
                    # Retain one prior observation before start_ts so low-freq ffill seeds cleanly
                    prior = s.loc[s.index < start_ts].tail(1)
                    in_win = s.loc[(s.index >= start_ts) & (s.index <= end_ts)]
                    combined = pd.concat([prior, in_win]) if not prior.empty else in_win
                    if not combined.empty:
                        out[sid] = combined
                        loaded = True
            except Exception as exc:
                logger.debug("Parquet read skipped for %s: %s", sid, exc)
        if not loaded:
            missing_for_db.append(sid)

    if missing_for_db and dao_mod is not None and hasattr(dao_mod, "canonical_connection"):
        try:
            ph = ", ".join(f":s_{i}" for i in range(len(missing_for_db)))
            params: dict[str, Any] = {f"s_{i}": sid for i, sid in enumerate(missing_for_db)}
            params["st"] = start_d - dt.timedelta(days=140)
            params["en"] = end_d
            sql = (
                f"SELECT series_id, report_date, metric_value FROM fred_series_data "
                f"WHERE series_id IN ({ph}) AND report_date BETWEEN :st AND :en "
                "ORDER BY series_id, report_date"
            )
            with dao_mod.canonical_connection() as conn:
                rows = conn.execute(text(sql), params).fetchall()
            grouped: dict[str, list[tuple[pd.Timestamp, float]]] = {}
            for sid, rdt, val in rows:
                if val is not None and pd.notna(val):
                    grouped.setdefault(str(sid), []).append((pd.Timestamp(rdt), float(val)))
            for sid, pts in grouped.items():
                idx, vals = zip(*pts)
                out[sid] = pd.Series(vals, index=pd.DatetimeIndex(idx), dtype=float).sort_index()
        except Exception as exc:
            logger.debug("DB fred_series_data fallback skipped: %s", exc)

    return out


def _load_market_history_local(
    symbols: Sequence[str],
    start_d: dt.date,
    end_d: dt.date,
    dao_mod: Any,
) -> pd.DataFrame:
    """Load daily_prices close history strictly locally (allow_ingest=False)."""
    if dao_mod is None or not hasattr(dao_mod, "market"):
        return pd.DataFrame()
    try:
        res = dao_mod.market.ensure_history(
            tuple(symbols),
            start=start_d,
            end=end_d,
            fields=("close_price",),
            allow_ingest=False,
            fresh_as_of=end_d,
        )
        df = getattr(res, "data", None)
        if isinstance(df, pd.DataFrame) and not df.empty:
            out = df.copy()
            out.index = pd.to_datetime(out.index, errors="coerce")
            return out.loc[out.index.notna()].apply(pd.to_numeric, errors="coerce").sort_index()
    except Exception as exc:
        logger.debug("Local daily_prices read failed: %s", exc)
    return pd.DataFrame()


def _load_country_ir_2y_10y(
    country_code: str,
    start_d: dt.date,
    end_d: dt.date,
    dao_mod: Any,
) -> pd.DataFrame:
    """Load 2Y and 10Y benchmark/OIS yields for ``country_code`` from ir_curves + curve_objects."""
    ccys = _COUNTRY_TO_CCY.get((country_code or "US").upper(), ("USD",))
    if dao_mod is None or not hasattr(dao_mod, "canonical_connection"):
        return pd.DataFrame()

    records: dict[pd.Timestamp, tuple[float, float]] = {}
    ph = ", ".join(f":c_{i}" for i in range(len(ccys)))
    base_params: dict[str, Any] = {f"c_{i}": c for i, c in enumerate(ccys)}
    base_params["st"] = start_d
    base_params["en"] = end_d

    try:
        with dao_mod.canonical_connection() as conn:
            # 1. Primary curve_objects (OIS / SOVEREIGN_BENCHMARK / IRS) across all 6 centers
            co_sql = (
                "SELECT currency, curve_type, as_of_date, tenor_rates FROM curve_objects "
                f"WHERE currency IN ({ph}) "
                "AND curve_type IN ('SOVEREIGN_BENCHMARK', 'OIS', 'IRS') "
                "AND as_of_date BETWEEN :st AND :en "
                "ORDER BY as_of_date ASC, "
                "CASE curve_type WHEN 'SOVEREIGN_BENCHMARK' THEN 0 WHEN 'OIS' THEN 1 ELSE 2 END DESC"
            )
            for _ccy, _ctype, as_dt, tr_raw in conn.execute(text(co_sql), base_params).fetchall():
                try:
                    tr = json.loads(tr_raw) if isinstance(tr_raw, str) else tr_raw
                    if isinstance(tr, Mapping) and "2Y" in tr and "10Y" in tr:
                        y2, y10 = float(tr["2Y"]), float(tr["10Y"])
                        if np.isfinite(y2) and np.isfinite(y10):
                            records[pd.Timestamp(as_dt)] = (y2, y10)
                except Exception:
                    continue

            # 2. Supplement USD/CNY from ir_curves (discount_factor column stores % yields)
            ir_sql = (
                "SELECT curve_date, tenor, discount_factor FROM ir_curves "
                f"WHERE ccy IN ({ph}) AND tenor IN ('2Y', '10Y') "
                "AND curve_date BETWEEN :st AND :en ORDER BY curve_date ASC"
            )
            ir_tmp: dict[pd.Timestamp, dict[str, float]] = {}
            for c_dt, tenor, val in conn.execute(text(ir_sql), base_params).fetchall():
                if val is not None and pd.notna(val):
                    ir_tmp.setdefault(pd.Timestamp(c_dt), {})[str(tenor)] = float(val)
            for ts, pair_map in ir_tmp.items():
                if "2Y" in pair_map and "10Y" in pair_map:
                    records[ts] = (pair_map["2Y"], pair_map["10Y"])
    except Exception as exc:
        logger.debug("Local curve_objects/ir_curves read skipped for %s: %s", country_code, exc)
        return pd.DataFrame()

    if not records:
        return pd.DataFrame()
    df = pd.DataFrame.from_dict(records, orient="index", columns=["ir_2y", "ir_10y"]).sort_index()
    df["ir_2s10s"] = df["ir_10y"] - df["ir_2y"]
    return df


def load_cycle_map_orthogonal_inputs(
    lookback_days: int = 365,
    country_code: str = "US",
    *,
    data_access: Any = None,
) -> pd.DataFrame:
    """Return business-day aligned orthogonal inputs for ``MacroMonitorEngine.build_cycle_map``.

    Combines canonical ``daily_prices``, cached/DB FRED macro/credit/liquidity series,
    and local ``ir_curves``/``curve_objects`` 2Y/10Y yields without any live network I/O.
    """
    if data_access is None:
        from src.data import dao as default_dao
        dao_mod = default_dao
    else:
        dao_mod = data_access

    cc = (country_code or "US").upper()
    end_d = dt.date.today()
    # Provide generous 252D+ warm-up history ahead of lookback_days
    fetch_days = max(760, int(lookback_days) + 420)
    start_d = end_d - dt.timedelta(days=fetch_days)
    b_index = pd.bdate_range(start=start_d, end=end_d)
    if b_index.empty:
        return pd.DataFrame()

    # 1. Canonical market daily_prices (strictly allow_ingest=False)
    mkt_raw = _load_market_history_local(CYCLE_MAP_MARKET_SYMBOLS, start_d, end_d, dao_mod)
    out = pd.DataFrame(index=b_index)
    if not mkt_raw.empty:
        for col in mkt_raw.columns:
            out[col] = pd.to_numeric(mkt_raw[col], errors="coerce").reindex(b_index).ffill(limit=10)

    # 2. Orthogonal FRED series (disk parquet LKG -> MariaDB fred_series_data)
    fred_map = _read_fred_parquet_or_db(tuple(FRED_FFILL_LIMITS.keys()), start_d, end_d, dao_mod)
    for sid, limit_days in FRED_FFILL_LIMITS.items():
        s = fred_map.get(sid)
        if s is None or s.empty:
            continue
        # Align calendar-dated releases (e.g. Saturday ICSA, 1st-of-month PAYEMS) onto business days
        combined_idx = b_index.union(s.index).sort_values()
        aligned = s[~s.index.duplicated(keep="last")].reindex(combined_idx).ffill(limit=limit_days)
        out[sid] = pd.to_numeric(aligned.reindex(b_index), errors="coerce")

    # 3. Local country 2Y/10Y curves (ir_curves + curve_objects + daily swap/govt fallback)
    ir_df = _load_country_ir_2y_10y(cc, start_d, end_d, dao_mod)
    if not ir_df.empty:
        for col in ("ir_2y", "ir_10y", "ir_2s10s"):
            out[col] = pd.to_numeric(ir_df[col], errors="coerce").reindex(b_index).ffill(limit=10)

    swap_pair = _COUNTRY_SWAP_PAIRS.get(cc)
    if swap_pair and swap_pair[0] in out.columns and swap_pair[1] in out.columns:
        s2 = pd.to_numeric(out[swap_pair[0]], errors="coerce")
        s10 = pd.to_numeric(out[swap_pair[1]], errors="coerce")
        if "ir_2y" not in out.columns:
            out["ir_2y"] = s2
        else:
            out["ir_2y"] = out["ir_2y"].combine_first(s2)
        if "ir_10y" not in out.columns:
            out["ir_10y"] = s10
        else:
            out["ir_10y"] = out["ir_10y"].combine_first(s10)
        out["ir_2s10s"] = out["ir_10y"] - out["ir_2y"]

    # 4. Derived orthogonal composite convenience series (strictly non-fabricated)
    if {"WALCL", "WTREGEN", "RRPONTSYD"}.issubset(out.columns):
        # WALCL and WTREGEN are in millions USD; RRPONTSYD is in billions USD -> normalize to USD Billions
        out["fed_net_liquidity"] = (
            (out["WALCL"] / 1000.0) - (out["WTREGEN"] / 1000.0) - out["RRPONTSYD"]
        )
    if {"BAMLH0A0HYM2", "BAMLC0A0CM"}.issubset(out.columns):
        out["hy_ig_spread"] = out["BAMLH0A0HYM2"] - out["BAMLC0A0CM"]
    if {"HG1 Comdty", "XAU Curncy"}.issubset(out.columns):
        out["copper_gold_ratio"] = out["HG1 Comdty"] / out["XAU Curncy"].replace(0.0, np.nan)
    if {"RSP US Equity", "SPX Index"}.issubset(out.columns):
        out["breadth_rsp_spx"] = out["RSP US Equity"] / out["SPX Index"].replace(0.0, np.nan)
    if {"IWM US Equity", "SPX Index"}.issubset(out.columns):
        out["breadth_iwm_spx"] = out["IWM US Equity"] / out["SPX Index"].replace(0.0, np.nan)
    if {"VIX Index", "VIX3M Index"}.issubset(out.columns):
        out["vix_term_ratio"] = out["VIX Index"] / out["VIX3M Index"].replace(0.0, np.nan)
    if {"HYG US Equity", "LQD US Equity"}.issubset(out.columns):
        out["hyg_lqd_ratio"] = out["HYG US Equity"] / out["LQD US Equity"].replace(0.0, np.nan)

    out.index.name = "trade_date"
    return out.dropna(how="all")


__all__ = [
    "CYCLE_MAP_MARKET_SYMBOLS",
    "FRED_FFILL_LIMITS",
    "load_cycle_map_orthogonal_inputs",
]
