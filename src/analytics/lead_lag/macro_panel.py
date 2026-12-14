# -*- coding: utf-8 -*-
"""Unified point-in-time (PIT) multi-source macro & cross-asset wide panel builder."""
from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any, Optional, Sequence

import duckdb
import numpy as np
import pandas as pd
import pyarrow.parquet as _pq  # noqa: F401 - warm parquet reader at module import time
from sqlalchemy import bindparam, inspect as sa_inspect, text

from src.analytics.lead_lag.registry import SERIES_CATALOG, SeriesSpec

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_KOREA_DB = _PROJECT_ROOT / "data" / "db" / "korea_flows.duckdb"
_DEFAULT_FRED_DIR = _PROJECT_ROOT / "data" / "cache" / "macro"
_DEFAULT_GTRENDS_DIR = _PROJECT_ROOT / "data" / "cache" / "google_trends"

_FIELD_PRIORITY: dict[str, int] = {"close_price": 0, "OHLC": 1, "value": 2}
_VALID_FREQS: frozenset[str] = frozenset({"D", "W", "M"})
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_NOISY_DP_RE = re.compile(
    r"(V\d+[DWMY]|25[RB]|10[RB]|H\d+[MW]|T\d{2,3}|L0|F043|F193|CMPN|BGN|FMD|\bON\b|\bSN\b|\bTN\b|VON CMPT|COMB Comdty|^FF[A-Z]\d)"
)
_FWD_CURNCY_RE = re.compile(r"(\+\d+|\d+[DWMY]|ON|SN|TN)\s+Curncy$")
_STRIP_FUT_RE = re.compile(r"^[A-Z]+\s*(?:[2-9]|1\d|2\d)\s+Comdty$")
_MICRO_SWAP_RE = re.compile(r"^(?:ADSW|BPSWS|CCSWNI|EESWE|HDSW|JYSOA|KWSW|SDSOA|THBOS|USSW|USOSFR)(?:1[A-Z]?|[A-Z])\s+Curncy$")
_KEEP_NUM_EQUITY: frozenset[str] = frozenset({
    "159919 CH Equity", "510050 CH Equity", "510300 CH Equity", "513000 CH Equity", "513180 CH Equity",
})

_SKIP_DP_DUPLICATES: frozenset[str] = frozenset({
    "AUD Curncy", "EUR Curncy", "USD Curncy", "GBP Curncy", "JPY Curncy", "CHF Curncy",
    "HKD Curncy", "SGD Curncy", "KRW Curncy", "CNH Curncy", "TWD Curncy", "THB Curncy",
    "INR Curncy", "IDR Curncy", "MYR Curncy", "PHP Curncy", "NZD Curncy",
    "XAU Curncy", "XAG Curncy", "XPD Curncy", "XPT Curncy",
    "SPY Index", "C 1 Index",
})

# Curated metadata for cached FRED parquets: (label, category, freq, transform, pub_lag_days)
_FRED_META: dict[str, tuple[str, str, str, str, int]] = {
    "ADPMNUSNERSA": ("US ADP Private Payrolls", "US Macro", "M", "logret", 4),
    "BABATOTALSAUS": ("US Business Applications", "US Macro", "M", "logret", 15),
    "BAMLC0A0CM": ("US IG Corporate OAS (ICE BofA)", "Credit", "D", "diff", 1),
    "BAMLH0A0HYM2": ("US HY Corporate OAS (ICE BofA)", "Credit", "D", "diff", 1),
    "CES0500000003": ("US Avg Hourly Earnings Private", "US Macro", "M", "logret", 35),
    "CES0800000001": ("US Private Service Payrolls", "US Macro", "M", "logret", 35),
    "CPILFESL": ("US Core CPI (ex Food & Energy)", "US Macro", "M", "logret", 42),
    "DFII10": ("US 10Y TIPS Real Yield (FRED)", "Rates", "D", "diff", 1),
    "DRTSCILM": ("Fed SLOOS C&I Tightening Net %", "Credit", "M", "diff", 45),
    "EFFR": ("Effective Federal Funds Rate", "Rates", "D", "diff", 1),
    "GACDFSA066MSFRBPHI": ("Philly Fed Manufacturing Index", "US Macro", "M", "diff", 18),
    "ICSA": ("US Initial Jobless Claims", "US Macro", "W", "logret", 5),
    "INDPRO": ("US Industrial Production Index", "US Macro", "M", "logret", 46),
    "JTSJOL": ("US JOLTS Job Openings", "US Macro", "M", "logret", 62),
    "MORTGAGE30US": ("US 30Y Fixed Mortgage Rate", "Rates", "W", "diff", 1),
    "NFCI": ("Chicago Fed National Fin Cond", "Credit", "W", "diff", 5),
    "NFCICREDIT": ("Chicago Fed NFCI Credit Subindex", "Credit", "W", "diff", 5),
    "NFCILEVERAGE": ("Chicago Fed NFCI Leverage Subindex", "Credit", "W", "diff", 5),
    "NFCIRISK": ("Chicago Fed NFCI Risk Subindex", "Credit", "W", "diff", 5),
    "PAYEMS": ("US Total Nonfarm Payrolls", "US Macro", "M", "logret", 35),
    "PPIACO": ("US PPI All Commodities", "US Macro", "M", "logret", 45),
    "RRPONTSYD": ("Fed ON RRP Facility ($B)", "Liquidity", "D", "diff", 1),
    "T10Y2Y": ("US 10Y-2Y Treasury Spread (FRED)", "Rates", "D", "diff", 1),
    "T10Y3M": ("US 10Y-3M Treasury Spread (FRED)", "Rates", "D", "diff", 1),
    "T10YIE": ("US 10Y Breakeven Inflation (FRED)", "Rates", "D", "diff", 1),
    "UNEMPLOY": ("US Unemployment Level", "US Macro", "M", "logret", 35),
    "USGOOD": ("US Goods-Producing Payrolls", "US Macro", "M", "logret", 35),
    "USGOVT": ("US Government Payrolls", "US Macro", "M", "logret", 35),
    "WALCL": ("Fed Total Assets ($M)", "Liquidity", "W", "logret", 1),
    "WTREGEN": ("US Treasury General Account ($M)", "Liquidity", "W", "logret", 1),
}

_META_COLUMNS: list[str] = [
    "series_id", "label", "source", "db_key", "category", "frequency",
    "transform", "close_clock_utc", "pub_lag_days", "is_matrix_priced",
    "bfix_prefix", "obs_count", "start_date", "end_date",
]

_DEFAULT_LOOKBACK_DAYS = 1950


def _get_sql_engine(engine: Any | None) -> Any:
    if engine is not None:
        return engine
    from src.core.db_pool import get_pooled_engine
    return get_pooled_engine("pikachu_v2")


def _to_naive_ts(val: Any) -> Optional[pd.Timestamp]:
    if val is None or (isinstance(val, str) and not val.strip()):
        return None
    ts = pd.Timestamp(val)
    if ts.tzinfo is not None:
        ts = ts.tz_convert(None)
    return ts.normalize()


def _to_fast_dt_index(dates: Any) -> pd.DatetimeIndex:
    if isinstance(dates, pd.DatetimeIndex):
        return (dates.tz_convert(None) if dates.tz is not None else dates).normalize()
    try:
        idx = pd.DatetimeIndex(dates)
        return (idx.tz_convert(None) if idx.tz is not None else idx).normalize()
    except Exception:
        idx = pd.DatetimeIndex(pd.to_datetime(dates, errors="coerce"))
        return (idx.tz_convert(None) if idx.tz is not None else idx).normalize()


def _to_fast_float(values: Any) -> np.ndarray:
    try:
        return np.asarray(values, dtype=float)
    except (TypeError, ValueError):
        return pd.to_numeric(values, errors="coerce").to_numpy(dtype=float)


def _normalize_series(dates: Any, values: Any, name: str) -> pd.Series:
    idx = _to_fast_dt_index(dates)
    vals = _to_fast_float(values)
    mask = idx.notna() & np.isfinite(vals)
    if not mask.any():
        return pd.Series(dtype=float, name=name)
    ser = pd.Series(vals[mask], index=idx[mask], name=name)
    if not ser.index.is_monotonic_increasing:
        ser = ser.sort_index()
    if ser.index.has_duplicates:
        ser = ser[~ser.index.duplicated(keep="last")]
    return ser


def _shift_pub_lag(index: pd.DatetimeIndex, frequency: str, pub_lag_days: int) -> pd.DatetimeIndex:
    lag = int(pub_lag_days)
    if lag <= 0 or len(index) == 0:
        return index
    if str(frequency).upper() == "D":
        return pd.DatetimeIndex(index + pd.offsets.BDay(lag)).normalize()
    return pd.DatetimeIndex(index + pd.Timedelta(days=lag)).normalize()


def _slugify_id(raw: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]+", "_", str(raw).strip()).strip("_").upper()


def _is_eligible_dp_symbol(sym: str) -> bool:
    if not sym or sym in _SKIP_DP_DUPLICATES:
        return False
    if re.match(r"^\d", sym) and sym not in _KEEP_NUM_EQUITY:
        return False
    if _NOISY_DP_RE.search(sym) or _FWD_CURNCY_RE.search(sym):
        return False
    if _STRIP_FUT_RE.search(sym) or _MICRO_SWAP_RE.search(sym):
        return False
    return True


def _infer_dp_metadata(symbol: str) -> tuple[str, str, str, float, int]:
    """Infer ``(series_id, category, transform, close_clock_utc, pub_lag_days)``."""
    s = symbol.strip()
    su = s.upper()
    if su.startswith("CTOT") and su.endswith("INDEX"):
        return s.split()[0].upper(), "Terms of Trade", "diff", 21.0, 0
    if su.startswith("IMM0") and su.endswith("INDEX"):
        parts = s.split()
        sid = f"IMM_{parts[0][4:].upper()}_{parts[1].upper()}" if len(parts) >= 2 else _slugify_id(s)
        return sid, "Positioning", "diff", 20.5, 3
    if any(k in su for k in ("USGG", "USGGBE", "USGGT", "SWS", "SWE", "USSW", "USOSFR", "CCSWNI", "JYSOA", "KWSW", "HDSW", "THBOS", "SDSOA", "GDBR", "GUKG", "GJGB", "GACGB", "GCAN", "GCNY", "GSWISS", "GT10", "EFBF3M", "HIHD", "HKDI", "CNRR007", "LF98OAS", "MKTINLIQ", "MKTIWB", "USSO3Z")):
        sid = s.split()[0].upper()
        clock = 15.0 if any(k in su for k in ("KWSW", "JYSOA", "GCNY", "GJGB", "GACGB", "CNRR", "CCSWNI", "HDSW", "THBOS", "SDSOA", "HIHD", "HKDI")) else 21.0
        cat = "Credit" if ("LF98" in su or "MKT" in su) else "Rates"
        return sid, cat, "diff", clock, 0
    if any(su.startswith(p) for p in ("VIX", "VXN", "MOVE", "CVIX", "OVX", "GVZ", "V2X")):
        return s.split()[0].upper(), "Volatility", "diff", 21.0, 0
    if su.endswith("CURNCY"):
        return s.split()[0].upper(), "FX", "logret", 22.0, 0
    if su.endswith("COMDTY") or su.startswith("CRK321"):
        parts = s.split()
        sid = f"{parts[0].upper()}_{parts[1]}" if len(parts) >= 2 and parts[1].isdigit() else parts[0].upper()
        if sid.endswith("_1"):
            sid = sid[:-2] + "1"
        return sid, "Commodities", ("diff" if su.startswith("CRK") else "logret"), 21.0, 0
    if su.endswith("US EQUITY") and s.split()[0].upper() in {"HYG", "LQD", "JNK", "SHYG", "EMB", "BKLN", "AGG", "BND", "TLT", "IEF", "SHY", "TIP", "MUB"}:
        return s.split()[0].upper(), "Credit", "logret", 21.0, 0
    if "EQUITY" in su or "INDEX" in su:
        parts = s.split()
        sid = _slugify_id("_".join(parts[:2])) if (len(parts) >= 2 and parts[1].upper() in {"KS", "CH", "HK", "TT"}) else _slugify_id(parts[0])
        is_asia = any(k in su for k in ("NKY", "KOSPI", "TWSE", "SHCOMP", "HSI", "HSCEI", "AS51", "ASX", "NIFTY", "SENSEX", "SET", "STI", "CH ", "HK ", "KS ", "TT ", "CFTC", "FCCNY", "ASIADOLR", "RBICRR"))
        tfm = "diff" if any(k in su for k in ("CFTC", "RBICRR", ".USS", ".SCS", "INRPYLPD", "IMSFRATE", "IMSF")) else "logret"
        return sid, ("Global Macro" if tfm == "diff" else "Equities"), tfm, (7.0 if is_asia else 21.0), 0
    return _slugify_id(s), "Global Macro", "logret", 21.0, 0


def _make_stationary_series(ser: pd.Series, requested_transform: str) -> tuple[pd.Series, str]:
    if len(ser) < 2:
        return pd.Series(dtype=float, name=ser.name), requested_transform
    vals = ser.to_numpy(dtype=float, copy=False)
    idx = ser.index
    if not idx.is_monotonic_increasing:
        order = np.argsort(idx.to_numpy())
        idx = idx[order]
        vals = vals[order]
    fin = np.isfinite(vals)
    if fin.sum() < 2:
        return pd.Series(dtype=float, name=ser.name), requested_transform
    vals = vals[fin]
    idx = idx[fin]
    mode = str(requested_transform or "diff").strip().lower()
    if mode == "logret" and bool((vals > 0.0).all()):
        with np.errstate(divide="ignore", invalid="ignore"):
            diffs = np.diff(np.log(vals))
    else:
        mode = "diff"
        diffs = np.diff(vals)
    good = np.isfinite(diffs)
    if not good.any():
        return pd.Series(dtype=float, name=ser.name), mode
    return pd.Series(diffs[good], index=idx[1:][good], name=ser.name), mode


def _resample_rule(freq: str) -> str:
    if freq == "W":
        return "W-FRI"
    if freq == "M":
        try:
            pd.Series([1.0], index=pd.DatetimeIndex(["2024-01-15"])).resample("ME").last()
            return "ME"
        except ValueError:
            return "M"
    return "D"


def _snap_weekly_friday(wide_df: pd.DataFrame) -> pd.DataFrame:
    """Resample a wide numeric DataFrame to ``W-FRI`` cleanly using vectorized period mapping."""
    if wide_df.empty:
        return wide_df
    idx = wide_df.index
    w_idx = idx + pd.to_timedelta((4 - idx.weekday) % 7, unit="D")
    return wide_df.groupby(w_idx, sort=True).last()


def _snap_series_weekly_friday(ser: pd.Series) -> pd.Series:
    """Fast O(N) ``W-FRI`` snap matching ``ser.resample('W-FRI').last().dropna()``."""
    if ser.empty:
        return ser
    s = ser.dropna().sort_index()
    if s.empty:
        return s
    idx = s.index
    w_idx = idx + pd.to_timedelta((4 - idx.weekday) % 7, unit="D")
    out = s.copy()
    out.index = w_idx
    return out[~out.index.duplicated(keep="last")]


def _stationary_matrix_from_wide(
    df: pd.DataFrame, log_cols: list[str], diff_cols: list[str]
) -> pd.DataFrame:
    """Compute exact dropna-then-diff / dropna-then-logret per column into one aligned DataFrame."""
    idx = df.index
    n_rows = len(idx)
    out_cols: dict[str, np.ndarray] = {}
    for is_log, cols in ((True, log_cols), (False, diff_cols)):
        if not cols:
            continue
        mat = df[cols].to_numpy(dtype=float, copy=False)
        for j, sid in enumerate(cols):
            col = mat[:, j]
            valid = np.flatnonzero(np.isfinite(col))
            if valid.size < 2:
                continue
            vals = col[valid]
            if is_log:
                with np.errstate(divide="ignore", invalid="ignore"):
                    diffs = np.diff(np.log(vals))
            else:
                diffs = np.diff(vals)
            good = np.isfinite(diffs)
            if not good.any():
                continue
            arr = np.full(n_rows, np.nan, dtype=float)
            arr[valid[1:][good]] = diffs[good]
            out_cols[sid] = arr
    if not out_cols:
        return pd.DataFrame(index=idx)
    return pd.DataFrame(out_cols, index=idx)


class UnifiedMacroPanel:
    """Multi-source PIT-safe macro & cross-asset indicator discovery and wide-panel builder."""

    def __init__(
        self,
        engine: Any | None = None,
        *,
        korea_db_path: str | Path | None = None,
        fred_dir: str | Path | None = None,
        google_trends_dir: str | Path | None = None,
        cache_ttl_sec: float = 300.0,
        max_cache_entries: int = 16,
    ) -> None:
        self._engine = engine
        self._korea_db_path = Path(korea_db_path) if korea_db_path is not None else _DEFAULT_KOREA_DB
        self._fred_dir = Path(fred_dir) if fred_dir is not None else _DEFAULT_FRED_DIR
        self._gtrends_dir = Path(google_trends_dir) if google_trends_dir is not None else _DEFAULT_GTRENDS_DIR
        self._ttl = max(0.0, float(cache_ttl_sec))
        self._max_entries = max(1, int(max_cache_entries))
        self._catalog_cache: tuple[float, dict[str, SeriesSpec]] | None = None
        self._panel_cache: dict[tuple[Any, ...], tuple[float, tuple[pd.DataFrame, pd.DataFrame]]] = {}

    def _cache_get(self, key: tuple[Any, ...]) -> Optional[tuple[pd.DataFrame, pd.DataFrame]]:
        entry = self._panel_cache.get(key)
        if entry is None:
            return None
        ts, (wdf, mdf) = entry
        if (time.time() - ts) > self._ttl:
            self._panel_cache.pop(key, None)
            return None
        return wdf.copy(), mdf.copy()

    def _cache_put(self, key: tuple[Any, ...], payload: tuple[pd.DataFrame, pd.DataFrame]) -> None:
        if self._ttl <= 0:
            return
        now = time.time()
        for k in [k for k, (ts, _) in self._panel_cache.items() if (now - ts) > self._ttl]:
            self._panel_cache.pop(k, None)
        while len(self._panel_cache) >= self._max_entries:
            oldest = min(self._panel_cache.items(), key=lambda kv: kv[1][0])[0]
            self._panel_cache.pop(oldest, None)
        self._panel_cache[key] = (now, (payload[0].copy(), payload[1].copy()))

    @staticmethod
    def _allocate_id(base_id: str, catalog: dict[str, SeriesSpec]) -> str:
        if base_id not in catalog:
            return base_id
        suffix = 2
        while f"{base_id}_{suffix}" in catalog:
            suffix += 1
        return f"{base_id}_{suffix}"

    def _discover_daily_prices(self, eng: Any, tables: set[str], catalog: dict[str, SeriesSpec], claimed: set[tuple[str, str]]) -> None:
        if "daily_prices" not in tables:
            return
        try:
            # Loose index scan in MariaDB (~22 ms) vs full table GROUP BY (~900 ms)
            with eng.connect() as conn:
                rows = conn.execute(text("SELECT DISTINCT symbol FROM daily_prices")).fetchall()
        except Exception as exc:
            logger.warning("daily_prices discovery failed: %s", exc)
            return
        for (sym,) in sorted(rows, key=lambda r: str(r[0])):
            if not _is_eligible_dp_symbol(str(sym)):
                continue
            if ("daily_prices", sym) in claimed:
                continue
            base_id, cat, tfm, clock, lag = _infer_dp_metadata(sym)
            sid = self._allocate_id(base_id, catalog)
            catalog[sid] = SeriesSpec(
                series_id=sid, label=sym, source="daily_prices", db_key=sym,
                frequency="D", transform=tfm, close_clock_utc=clock,
                pub_lag_days=lag, category=cat,
            )
            claimed.add(("daily_prices", sym))

    def _discover_macro_data(self, eng: Any, tables: set[str], catalog: dict[str, SeriesSpec], claimed: set[tuple[str, str]]) -> None:
        if "macro_data" not in tables:
            return
        try:
            with eng.connect() as conn:
                rows = conn.execute(
                    text("SELECT country_code, indicator_code, MAX(metric_name) FROM macro_data GROUP BY country_code, indicator_code")
                ).fetchall()
        except Exception as exc:
            logger.warning("macro_data discovery failed: %s", exc)
            return
        for cc, code, mname in sorted(rows, key=lambda r: (str(r[0]), str(r[1]))):
            db_key = f"{cc}:{code}"
            if ("macro_data", db_key) in claimed:
                continue
            base_id = _slugify_id(code if str(code).upper().startswith(f"{str(cc).upper()}_") else f"{cc}_{code}")
            sid = self._allocate_id(base_id, catalog)
            cat = "China Macro" if str(cc).upper() == "CN" else "Global Macro"
            catalog[sid] = SeriesSpec(
                series_id=sid, label=str(mname or f"{cc} {code}"), source="macro_data",
                db_key=db_key, frequency="M", transform="diff",
                close_clock_utc=10.0, pub_lag_days=35, category=cat,
            )
            claimed.add(("macro_data", db_key))

    def _discover_china_tables(self, eng: Any, tables: set[str], catalog: dict[str, SeriesSpec], claimed: set[tuple[str, str]]) -> None:
        for tbl, src, cat, freq, lag in (
            ("china_property_data", "china_property", "China Property", "D", 1),
            ("china_fiscal_data", "china_fiscal", "China Fiscal", "M", 20),
        ):
            if tbl not in tables:
                continue
            try:
                with eng.connect() as conn:
                    rows = conn.execute(text(f"SELECT DISTINCT indicator_code FROM {tbl}")).fetchall()
            except Exception as exc:
                logger.warning("%s discovery failed: %s", tbl, exc)
                continue
            for (code,) in sorted(rows, key=lambda r: str(r[0])):
                if (src, code) in claimed:
                    continue
                sid = self._allocate_id(_slugify_id(code), catalog)
                tfm = "diff" if "YOY" in str(code).upper() else "logret"
                catalog[sid] = SeriesSpec(
                    series_id=sid, label=str(code).replace("_", " "), source=src,
                    db_key=str(code), frequency=freq, transform=tfm,
                    close_clock_utc=7.0, pub_lag_days=lag, category=cat,
                )
                claimed.add((src, str(code)))

    def _discover_fred(self, catalog: dict[str, SeriesSpec], claimed: set[tuple[str, str]]) -> None:
        if not self._fred_dir.exists():
            return
        for path in sorted(self._fred_dir.glob("fred_*.parquet")):
            fred_id = path.stem.removeprefix("fred_").upper()
            if ("fred", fred_id) in claimed:
                continue
            label, cat, freq, tfm, lag = _FRED_META.get(fred_id, (f"FRED {fred_id}", "US Macro", "M", "diff", 30))
            sid = self._allocate_id(f"FRED_{fred_id}", catalog)
            catalog[sid] = SeriesSpec(
                series_id=sid, label=label, source="fred", db_key=fred_id,
                frequency=freq, transform=tfm, close_clock_utc=21.0,
                pub_lag_days=lag, category=cat,
            )
            claimed.add(("fred", fred_id))

    def _discover_korea_duckdb(self, catalog: dict[str, SeriesSpec], claimed: set[tuple[str, str]]) -> None:
        if not self._korea_db_path.exists():
            return

        tmp = tempfile.NamedTemporaryFile(suffix=".duckdb", delete=False)
        tmp.close()
        try:
            shutil.copy2(str(self._korea_db_path), tmp.name)
            con = duckdb.connect(tmp.name, read_only=True)
            try:
                tables = [r[0] for r in con.execute("SHOW TABLES").fetchall()]
                skip_cols = {"report_date", "date", "ym", "item_code", "item_key", "period", "period_type", "fiscal_year", "quarter", "source", "as_of_timestamp"}
                for tbl in sorted(tables):
                    cols = [r[0] for r in con.execute(f'DESCRIBE "{tbl}"').fetchall()]
                    if tbl == "bok_bop_bpm6_monthly":
                        items = con.execute("SELECT DISTINCT item_key FROM bok_bop_bpm6_monthly ORDER BY item_key").fetchall()
                        for (ik,) in items:
                            db_key = f"{tbl}:{ik}"
                            if ("korea_flows", db_key) in claimed:
                                continue
                            sid = self._allocate_id(_slugify_id(f"KR_BOP_{ik}"), catalog)
                            catalog[sid] = SeriesSpec(
                                series_id=sid, label=f"Korea BoP {ik}", source="korea_flows",
                                db_key=db_key, frequency="M", transform="diff",
                                close_clock_utc=0.0, pub_lag_days=35, category="Korea Flows",
                            )
                            claimed.add(("korea_flows", db_key))
                        continue
                    freq = "D" if any(k in tbl for k in ("krx_", "seibro_", "kofia_")) else "M"
                    lag = 1 if freq == "D" else (45 if "quarterly" in tbl else 30)
                    short_tbl = tbl.replace("bok_", "").replace("_monthly_hist", "").replace("_monthly", "")
                    for col in cols:
                        if col in skip_cols:
                            continue
                        db_key = f"{tbl}:{col}"
                        if ("korea_flows", db_key) in claimed:
                            continue
                        sid = self._allocate_id(_slugify_id(f"KR_{short_tbl}_{col}"), catalog)
                        tfm = "diff" if any(k in col for k in ("net", "bal", "pct", "share", "tot", "iip")) else "logret"
                        catalog[sid] = SeriesSpec(
                            series_id=sid, label=f"Korea {short_tbl} {col}", source="korea_flows",
                            db_key=db_key, frequency=freq, transform=tfm,
                            close_clock_utc=6.5, pub_lag_days=lag, category="Korea Flows",
                        )
                        claimed.add(("korea_flows", db_key))
            finally:
                con.close()
        except Exception as exc:
            logger.warning("korea_flows DuckDB discovery failed: %s", exc)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)

    def _discover_google_trends(self, catalog: dict[str, SeriesSpec], claimed: set[tuple[str, str]]) -> None:
        if not self._gtrends_dir.exists():
            return
        for path in sorted(self._gtrends_dir.glob("*.parquet")):
            try:
                df = pd.read_parquet(path)
            except Exception:
                continue
            for col in [str(c) for c in df.select_dtypes(include=[np.number]).columns]:
                db_key = f"{path.name}:{col}"
                if ("google_trends", db_key) in claimed:
                    continue
                sid = self._allocate_id(_slugify_id(f"GT_{path.stem}_{col}"), catalog)
                catalog[sid] = SeriesSpec(
                    series_id=sid, label=f"Google Trends {path.stem} {col}", source="google_trends",
                    db_key=db_key, frequency="W", transform="diff",
                    close_clock_utc=21.0, pub_lag_days=2, category="Sentiment",
                )
                claimed.add(("google_trends", db_key))

    def discover_catalog(self, *, refresh: bool = False) -> dict[str, SeriesSpec]:
        """Discover all available local macro & cross-asset indicators across 6 sources."""
        if not refresh and self._catalog_cache is not None:
            ts, cached = self._catalog_cache
            if (time.time() - ts) <= self._ttl:
                return dict(cached)

        catalog: dict[str, SeriesSpec] = dict(SERIES_CATALOG)
        claimed: set[tuple[str, str]] = {(s.source, s.db_key) for s in catalog.values()}

        eng = _get_sql_engine(self._engine)
        tables = set(sa_inspect(eng).get_table_names())
        self._discover_daily_prices(eng, tables, catalog, claimed)
        self._discover_macro_data(eng, tables, catalog, claimed)
        self._discover_china_tables(eng, tables, catalog, claimed)
        self._discover_fred(catalog, claimed)
        self._discover_korea_duckdb(catalog, claimed)
        self._discover_google_trends(catalog, claimed)

        self._catalog_cache = (time.time(), dict(catalog))
        return catalog

    def _batch_load_daily_prices_wide(
        self,
        eng: Any,
        tables: set[str],
        specs: list[SeriesSpec],
        fetch_start: Optional[pd.Timestamp],
        end_ts: Optional[pd.Timestamp],
        *,
        weekly_sql_trim: bool = False,
    ) -> pd.DataFrame:
        """Load ``daily_prices`` into a wide daily DataFrame ``[dt x series_id]`` in one batched query."""
        if not specs or "daily_prices" not in tables:
            return pd.DataFrame()
        syms = sorted({sp.db_key for sp in specs})
        rows: list[Any] = []
        fallback_syms: list[str] = []
        try:
            if eng.dialect.name != "sqlite":
                raw = eng.raw_connection()
                try:
                    cur = raw.cursor()
                    ph = ",".join(["%s"] * len(syms))
                    sql = [f"SELECT symbol, trade_date, close_price FROM daily_prices WHERE symbol IN ({ph}) AND field = 'close_price'"]
                    args: list[Any] = list(syms)
                    if fetch_start is not None:
                        sql.append("AND trade_date >= %s")
                        args.append(fetch_start.date())
                    if end_ts is not None:
                        sql.append("AND trade_date <= %s")
                        args.append(end_ts.date())
                    if weekly_sql_trim:
                        sql.append("AND WEEKDAY(trade_date) >= 2")
                    cur.execute(" ".join(sql), tuple(args))
                    rows = cur.fetchall()
                    got_syms = {r[0] for r in rows}
                    fallback_syms = [s for s in syms if s not in got_syms]
                    if fallback_syms:
                        ph2 = ",".join(["%s"] * len(fallback_syms))
                        sql2 = [f"SELECT symbol, trade_date, field, close_price FROM daily_prices WHERE symbol IN ({ph2})"]
                        args2: list[Any] = list(fallback_syms)
                        if fetch_start is not None:
                            sql2.append("AND trade_date >= %s")
                            args2.append(fetch_start.date())
                        if end_ts is not None:
                            sql2.append("AND trade_date <= %s")
                            args2.append(end_ts.date())
                        if weekly_sql_trim:
                            sql2.append("AND WEEKDAY(trade_date) >= 2")
                        cur.execute(" ".join(sql2), tuple(args2))
                        fb_rows = cur.fetchall()
                    else:
                        fb_rows = []
                finally:
                    raw.close()
            else:
                clauses = ["symbol IN :syms"]
                params: dict[str, Any] = {"syms": syms}
                if fetch_start is not None:
                    clauses.append("trade_date >= :min_dt")
                    params["min_dt"] = fetch_start.date()
                if end_ts is not None:
                    clauses.append("trade_date <= :max_dt")
                    params["max_dt"] = end_ts.date()
                stmt = text(f"SELECT symbol, trade_date, field, close_price FROM daily_prices WHERE {' AND '.join(clauses)}").bindparams(
                    bindparam("syms", expanding=True)
                )
                with eng.connect() as conn:
                    fb_rows = conn.execute(stmt, params).fetchall()
                rows = []
        except Exception as exc:
            logger.warning("Batch daily_prices load failed: %s", exc)
            return pd.DataFrame()

        frames: list[pd.DataFrame] = []
        if rows:
            df1 = pd.DataFrame(rows, columns=["symbol", "trade_date", "close_price"])
            df1["dt"] = _to_fast_dt_index(df1["trade_date"])
            df1["val"] = _to_fast_float(df1["close_price"])
            df1 = df1[df1["dt"].notna() & np.isfinite(df1["val"])][["symbol", "dt", "val"]]
            frames.append(df1)
        if fb_rows:
            df2 = pd.DataFrame(fb_rows, columns=["symbol", "trade_date", "field", "close_price"])
            df2["dt"] = _to_fast_dt_index(df2["trade_date"])
            df2["val"] = _to_fast_float(df2["close_price"])
            df2["prio"] = df2["field"].astype(str).map(lambda f: _FIELD_PRIORITY.get(f, 3))
            df2 = df2[df2["dt"].notna() & np.isfinite(df2["val"])].sort_values(["dt", "prio"]).drop_duplicates(subset=["symbol", "dt"], keep="first")
            frames.append(df2[["symbol", "dt", "val"]])

        if not frames:
            return pd.DataFrame()
        if len(frames) == 1 and rows:
            wide_sym = frames[0].pivot(index="dt", columns="symbol", values="val")
        else:
            all_df = pd.concat(frames, ignore_index=True).drop_duplicates(subset=["symbol", "dt"], keep="first")
            wide_sym = all_df.pivot(index="dt", columns="symbol", values="val")
        if not wide_sym.index.is_monotonic_increasing:
            wide_sym = wide_sym.sort_index()
        wide_sym = wide_sym.replace([np.inf, -np.inf], np.nan)
        no_lag_specs = [sp for sp in specs if sp.pub_lag_days <= 0 and sp.db_key in wide_sym.columns]
        lag_specs = [sp for sp in specs if sp.pub_lag_days > 0 and sp.db_key in wide_sym.columns]
        parts: list[pd.DataFrame] = []
        if no_lag_specs:
            # Preserve 1-to-many db_key aliases if any without mutating wide_sym in place
            keys = [sp.db_key for sp in no_lag_specs]
            base_df = wide_sym[keys].copy()
            base_df.columns = [sp.series_id for sp in no_lag_specs]
            parts.append(base_df)
        if lag_specs:
            lag_cols: dict[str, pd.Series] = {}
            for sp in lag_specs:
                s = wide_sym[sp.db_key].dropna()
                s.index = _shift_pub_lag(s.index, sp.frequency, sp.pub_lag_days)
                lag_cols[sp.series_id] = s[~s.index.duplicated(keep="last")].sort_index()
            parts.append(pd.DataFrame(lag_cols).sort_index())
        if not parts:
            return pd.DataFrame()
        return parts[0] if len(parts) == 1 else parts[0].join(parts[1:], how="outer").sort_index()

    def _batch_load_macro_data(self, eng: Any, tables: set[str], specs: list[SeriesSpec]) -> dict[str, pd.Series]:
        out: dict[str, pd.Series] = {}
        if not specs or "macro_data" not in tables:
            return out
        cols = {c["name"] for c in sa_inspect(eng).get_columns("macro_data")}
        has_rel = "release_date" in cols
        has_avail = "available_at" in cols
        sel = ["country_code", "indicator_code", "report_date", "metric_value"]
        if has_rel:
            sel.append("release_date")
        if has_avail:
            sel.append("available_at")
        with eng.connect() as conn:
            rows = conn.execute(text(f"SELECT {', '.join(sel)} FROM macro_data")).fetchall()
        if not rows:
            return out
        df = pd.DataFrame(rows, columns=sel)
        df["key"] = df["country_code"].astype(str) + ":" + df["indicator_code"].astype(str)
        df["rep_dt"] = pd.to_datetime(df["report_date"], errors="coerce").dt.normalize()
        rel = pd.to_datetime(df["release_date"], errors="coerce").dt.normalize() if has_rel else pd.Series(pd.NaT, index=df.index)
        if has_avail:
            rel = rel.fillna(pd.to_datetime(df["available_at"], errors="coerce").dt.normalize())
        df["pit_dt"] = rel
        key_to_specs: dict[str, list[SeriesSpec]] = {}
        for sp in specs:
            key_to_specs.setdefault(sp.db_key, []).append(sp)
        for key, grp in df.groupby("key", sort=False):
            for sp in key_to_specs.get(str(key), []):
                eff = grp["pit_dt"].fillna(grp["rep_dt"] + pd.Timedelta(days=int(sp.pub_lag_days)))
                out[sp.series_id] = _normalize_series(eff, grp["metric_value"], sp.series_id)
        return out

    def _batch_load_china_tables_wide(self, eng: Any, tables: set[str], specs: list[SeriesSpec], fetch_start: Optional[pd.Timestamp], effective_end: pd.Timestamp) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Load ``china_property_data`` (daily) and ``china_fiscal_data`` (monthly) directly as wide DataFrames."""
        wide_d = pd.DataFrame()
        wide_m = pd.DataFrame()
        for src, tbl in (("china_property", "china_property_data"), ("china_fiscal", "china_fiscal_data")):
            sub = [sp for sp in specs if sp.source == src]
            if not sub or tbl not in tables:
                continue
            sql = f"SELECT indicator_code, report_date, metric_value FROM {tbl}"
            params: dict[str, Any] = {}
            if fetch_start is not None:
                sql += " WHERE report_date >= :min_dt"
                params["min_dt"] = fetch_start.date()
            with eng.connect() as conn:
                rows = conn.execute(text(sql), params).fetchall()
            if not rows:
                continue
            df = pd.DataFrame(rows, columns=["code", "report_date", "val"])
            df["dt"] = _to_fast_dt_index(df["report_date"])
            df["val"] = _to_fast_float(df["val"])
            df = df[df["dt"].notna() & np.isfinite(df["val"])].drop_duplicates(subset=["code", "dt"], keep="last")
            wide_c = df.pivot(index="dt", columns="code", values="val").sort_index()
            keep_cols = [sp.db_key for sp in sub if sp.db_key in wide_c.columns]
            if not keep_cols:
                continue
            sub_df = wide_c[keep_cols].copy()
            sub_df.columns = [sp.series_id for sp in sub if sp.db_key in wide_c.columns]
            lag = sub[0].pub_lag_days
            if lag > 0:
                sub_df.index = _shift_pub_lag(sub_df.index, sub[0].frequency, lag)
                sub_df = sub_df[~sub_df.index.duplicated(keep="last")].sort_index()
            sub_df = sub_df.loc[sub_df.index <= effective_end]
            if src == "china_property":
                wide_d = sub_df
            else:
                wide_m = sub_df
        return wide_d, wide_m

    def _batch_load_ir_and_cot(self, eng: Any, tables: set[str], specs: list[SeriesSpec]) -> dict[str, pd.Series]:
        out: dict[str, pd.Series] = {}
        ir_specs = [sp for sp in specs if sp.source == "ir_curves"]
        if ir_specs and "ir_curves" in tables:
            with eng.connect() as conn:
                rows = conn.execute(text("SELECT ccy, tenor, curve_date, discount_factor FROM ir_curves")).fetchall()
            if rows:
                df = pd.DataFrame(rows, columns=["ccy", "tenor", "curve_date", "val"])
                curves = {
                    (str(c), str(t)): _normalize_series(g["curve_date"], g["val"], f"{c}:{t}")
                    for (c, t), g in df.groupby(["ccy", "tenor"], sort=False)
                }
                for sp in ir_specs:
                    ccy, tex = sp.db_key.split(":", 1)
                    if "-" in tex:
                        lt, st = tex.split("-", 1)
                        sl, ss = curves.get((ccy, lt)), curves.get((ccy, st))
                        if sl is not None and ss is not None:
                            j = pd.concat([sl, ss], axis=1, join="inner").dropna()
                            if not j.empty:
                                out[sp.series_id] = (j.iloc[:, 0] - j.iloc[:, 1]).rename(sp.series_id).sort_index()
                    elif (ccy, tex) in curves:
                        out[sp.series_id] = curves[(ccy, tex)].rename(sp.series_id)

        cot_specs = [sp for sp in specs if sp.source == "cot_data"]
        if cot_specs and "cot_data" in tables:
            with eng.connect() as conn:
                rows = conn.execute(text("SELECT ccy, report_date, net_pct_oi FROM cot_data")).fetchall()
            if rows:
                df = pd.DataFrame(rows, columns=["ccy", "report_date", "val"])
                by_ccy = {str(c): _normalize_series(g["report_date"], g["val"], str(c)) for c, g in df.groupby("ccy", sort=False)}
                for sp in cot_specs:
                    ser = by_ccy.get(sp.db_key)
                    if ser is None or ser.empty:
                        continue
                    if len(ser) >= 5:
                        mgap = pd.Series(ser.index).diff().dt.days.median()
                        if pd.notna(mgap) and float(mgap) < 5.0 and (ser.index.weekday == 1).any():
                            ser = ser[ser.index.weekday == 1]
                    lag = int(sp.pub_lag_days) if sp.pub_lag_days > 0 else 3
                    ser.index = ser.index + pd.Timedelta(days=lag)
                    out[sp.series_id] = ser[~ser.index.duplicated(keep="last")].sort_index().rename(sp.series_id)
        return out

    def _batch_load_fred(self, specs: list[SeriesSpec]) -> dict[str, pd.Series]:
        out: dict[str, pd.Series] = {}
        if not specs or not self._fred_dir.exists():
            return out
        for sp in specs:
            fp = self._fred_dir / f"fred_{sp.db_key}.parquet"
            if not fp.exists():
                continue
            try:
                df = pd.read_parquet(fp)
            except Exception as exc:
                logger.warning("Failed reading %s: %s", fp, exc)
                continue
            if df.empty:
                continue
            val_col = "value" if "value" in df.columns else df.select_dtypes(include=[np.number]).columns[0]
            dates = df.index if isinstance(df.index, pd.DatetimeIndex) else df["date"]
            ser = _normalize_series(dates, df[val_col], sp.series_id)
            if sp.pub_lag_days > 0:
                ser.index = _shift_pub_lag(ser.index, sp.frequency, sp.pub_lag_days)
                ser = ser[~ser.index.duplicated(keep="last")].sort_index()
            out[sp.series_id] = ser
        return out

    def _batch_load_korea_duckdb(self, specs: list[SeriesSpec]) -> dict[str, pd.Series]:
        out: dict[str, pd.Series] = {}
        if not specs or not self._korea_db_path.exists():
            return out

        tmp = tempfile.NamedTemporaryFile(suffix=".duckdb", delete=False)
        tmp.close()
        try:
            shutil.copy2(str(self._korea_db_path), tmp.name)
            con = duckdb.connect(tmp.name, read_only=True)
            try:
                by_table: dict[str, list[tuple[SeriesSpec, str]]] = {}
                for sp in specs:
                    tbl, target = sp.db_key.split(":", 1)
                    if _IDENT_RE.match(tbl) and _IDENT_RE.match(target):
                        by_table.setdefault(tbl, []).append((sp, target))
                for tbl, pairs in by_table.items():
                    tdf = con.execute(f'SELECT * FROM "{tbl}"').fetchdf()
                    if tdf.empty:
                        continue
                    dcol = "report_date" if "report_date" in tdf.columns else ("date" if "date" in tdf.columns else None)
                    if dcol is None:
                        continue
                    if tbl == "bok_bop_bpm6_monthly":
                        target_map = {tgt: sp for sp, tgt in pairs}
                        for ik, grp in tdf.groupby("item_key", sort=False):
                            sp = target_map.get(str(ik))
                            if sp is None:
                                continue
                            ser = _normalize_series(grp[dcol], grp["value_usd_mn"], sp.series_id)
                            if sp.pub_lag_days > 0:
                                ser.index = _shift_pub_lag(ser.index, sp.frequency, sp.pub_lag_days)
                                ser = ser[~ser.index.duplicated(keep="last")].sort_index()
                            out[sp.series_id] = ser
                    else:
                        for sp, tgt in pairs:
                            if tgt not in tdf.columns:
                                continue
                            ser = _normalize_series(tdf[dcol], tdf[tgt], sp.series_id)
                            if sp.pub_lag_days > 0:
                                ser.index = _shift_pub_lag(ser.index, sp.frequency, sp.pub_lag_days)
                                ser = ser[~ser.index.duplicated(keep="last")].sort_index()
                            out[sp.series_id] = ser
            finally:
                con.close()
        except Exception as exc:
            logger.warning("Batch korea_flows DuckDB load failed: %s", exc)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)
        return out

    def _batch_load_google_trends(self, specs: list[SeriesSpec]) -> dict[str, pd.Series]:
        out: dict[str, pd.Series] = {}
        if not specs or not self._gtrends_dir.exists():
            return out
        by_file: dict[str, list[tuple[SeriesSpec, str]]] = {}
        for sp in specs:
            fname, col = sp.db_key.split(":", 1)
            by_file.setdefault(fname, []).append((sp, col))
        for fname, pairs in by_file.items():
            fp = self._gtrends_dir / fname
            if not fp.exists():
                continue
            try:
                df = pd.read_parquet(fp)
            except Exception:
                continue
            dates = df.index if isinstance(df.index, pd.DatetimeIndex) else df.iloc[:, 0]
            for sp, col in pairs:
                if col not in df.columns:
                    continue
                ser = _normalize_series(dates, df[col], sp.series_id)
                if sp.pub_lag_days > 0:
                    ser.index = _shift_pub_lag(ser.index, sp.frequency, sp.pub_lag_days)
                    ser = ser[~ser.index.duplicated(keep="last")].sort_index()
                out[sp.series_id] = ser
        return out

    @staticmethod
    def _vectorize_wide_stationarity(
        wide_levels: pd.DataFrame,
        specs: Sequence[SeriesSpec],
        *,
        freq: str,
        grid_rule: str,
        win_start: Optional[pd.Timestamp],
        effective_end: Optional[pd.Timestamp],
    ) -> tuple[pd.DataFrame, dict[str, str]]:
        """Vectorized causal resample + logret/diff across homogeneous daily DataFrames."""
        tfms_out: dict[str, str] = {}
        if wide_levels.empty:
            return pd.DataFrame(), tfms_out

        df = wide_levels
        if effective_end is not None:
            df = df.loc[df.index <= effective_end]
        if df.empty:
            return pd.DataFrame(), tfms_out
        if freq == "W":
            df = _snap_weekly_friday(df)
        elif freq == "M":
            df = df.resample(grid_rule).last()

        if df.empty:
            return pd.DataFrame(), tfms_out

        spec_map = {sp.series_id: sp for sp in specs if sp.series_id in df.columns}
        log_cols: list[str] = []
        diff_cols: list[str] = []
        arr_all = df.to_numpy(dtype=float, copy=False)
        col_pos = {c: i for i, c in enumerate(df.columns)}
        for sid, sp in spec_map.items():
            col_arr = arr_all[:, col_pos[sid]]
            fin = np.isfinite(col_arr)
            if int(fin.sum()) < 2:
                continue
            vals = col_arr[fin]
            if str(sp.transform).lower() == "logret" and bool((vals > 0.0).all()):
                log_cols.append(sid)
                tfms_out[sid] = "logret"
            else:
                diff_cols.append(sid)
                tfms_out[sid] = "diff"

        stat_df = _stationary_matrix_from_wide(df, log_cols, diff_cols)
        if win_start is not None and not stat_df.empty:
            stat_df = stat_df.loc[stat_df.index >= win_start]
        if effective_end is not None and not stat_df.empty:
            stat_df = stat_df.loc[stat_df.index <= effective_end]
        return stat_df, tfms_out

    def build_wide_panel(
        self,
        series_ids: Optional[Sequence[str]] = None,
        *,
        freq: str = "W",
        start: Optional[date] = None,
        end: Optional[date] = None,
        min_obs: int = 36,
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Build stationary, PIT-safe aligned ``(stationary_wide_df, metadata_df)``."""
        f = str(freq or "W").strip().upper()
        if f not in _VALID_FREQS:
            raise ValueError(f"Unsupported frequency {freq!r}; expected one of {sorted(_VALID_FREQS)}")
        ids_key = tuple(series_ids) if series_ids is not None else None
        ckey = (ids_key, f, str(start), str(end), int(min_obs))
        cached = self._cache_get(ckey)
        if cached is not None:
            return cached

        catalog = self.discover_catalog()
        selected_specs = [catalog[sid] for sid in series_ids if sid in catalog] if series_ids is not None else list(catalog.values())
        if not selected_specs:
            return pd.DataFrame(), pd.DataFrame(columns=_META_COLUMNS)

        eng = _get_sql_engine(self._engine)
        tables = set(sa_inspect(eng).get_table_names())
        end_ts = _to_naive_ts(end)
        start_ts = _to_naive_ts(start)

        anchor_ts = end_ts
        if anchor_ts is None and "daily_prices" in tables:
            try:
                with eng.connect() as conn:
                    mx = conn.execute(text("SELECT MAX(trade_date) FROM daily_prices")).scalar()
                if mx is not None:
                    anchor_ts = _to_naive_ts(mx)
            except Exception:
                anchor_ts = None

        # Never project shifted PIT timestamps past caller's end_ts or today/market anchor
        effective_end = end_ts if end_ts is not None else (
            anchor_ts if anchor_ts is not None else pd.Timestamp.now().normalize()
        )
        fetch_start = (start_ts - pd.Timedelta(days=400)) if start_ts is not None else (
            (anchor_ts - pd.Timedelta(days=_DEFAULT_LOOKBACK_DAYS)) if anchor_ts is not None else None
        )

        by_source: dict[str, list[SeriesSpec]] = {}
        for sp in selected_specs:
            by_source.setdefault(sp.source, []).append(sp)

        dp_specs = by_source.get("daily_prices", [])
        cp_specs = by_source.get("china_property", [])
        cf_specs = by_source.get("china_fiscal", [])
        raw_map: dict[str, pd.Series] = {}
        if eng.dialect.name != "sqlite":
            with ThreadPoolExecutor(max_workers=2) as pool:
                fut_fred = pool.submit(self._batch_load_fred, by_source.get("fred", []))
                fut_korea = pool.submit(self._batch_load_korea_duckdb, by_source.get("korea_flows", []))
                fut_gt = pool.submit(self._batch_load_google_trends, by_source.get("google_trends", []))
                dp_wide = self._batch_load_daily_prices_wide(eng, tables, dp_specs, fetch_start, effective_end, weekly_sql_trim=(f == "W"))
                raw_map.update(self._batch_load_macro_data(eng, tables, by_source.get("macro_data", [])))
                cp_wide, cf_wide = self._batch_load_china_tables_wide(eng, tables, cp_specs + cf_specs, fetch_start, effective_end)
                raw_map.update(self._batch_load_ir_and_cot(eng, tables, by_source.get("ir_curves", []) + by_source.get("cot_data", [])))
                for fut in (fut_fred, fut_korea, fut_gt):
                    raw_map.update(fut.result())
        else:
            dp_wide = self._batch_load_daily_prices_wide(eng, tables, dp_specs, fetch_start, effective_end)
            raw_map.update(self._batch_load_macro_data(eng, tables, by_source.get("macro_data", [])))
            cp_wide, cf_wide = self._batch_load_china_tables_wide(eng, tables, cp_specs + cf_specs, fetch_start, effective_end)
            raw_map.update(self._batch_load_ir_and_cot(eng, tables, by_source.get("ir_curves", []) + by_source.get("cot_data", [])))
            raw_map.update(self._batch_load_fred(by_source.get("fred", [])))
            raw_map.update(self._batch_load_korea_duckdb(by_source.get("korea_flows", [])))
            raw_map.update(self._batch_load_google_trends(by_source.get("google_trends", [])))

        grid_rule = _resample_rule(f)
        win_start = start_ts if start_ts is not None else (fetch_start + pd.Timedelta(days=120) if fetch_start is not None else None)

        dp_stat_df, used_tfms = self._vectorize_wide_stationarity(
            dp_wide, dp_specs, freq=f, grid_rule=grid_rule, win_start=win_start, effective_end=effective_end
        )
        cp_stat_df, cp_tfms = self._vectorize_wide_stationarity(
            cp_wide, cp_specs, freq=f, grid_rule=grid_rule, win_start=win_start, effective_end=effective_end
        )
        used_tfms.update(cp_tfms)
        # China fiscal is monthly: compute native MoM stationary diff/logret first, then snap to W-FRI when freq='W'
        cf_stat_df, cf_tfms = self._vectorize_wide_stationarity(
            cf_wide, cf_specs, freq=("D" if f == "W" else f), grid_rule=grid_rule, win_start=None, effective_end=effective_end
        )
        if not cf_stat_df.empty:
            if f == "W":
                cf_stat_df = _snap_weekly_friday(cf_stat_df)
            if win_start is not None:
                cf_stat_df = cf_stat_df.loc[cf_stat_df.index >= win_start]
            cf_stat_df = cf_stat_df.loc[cf_stat_df.index <= effective_end]
        used_tfms.update(cf_tfms)
        if not cp_stat_df.empty:
            dp_stat_df = cp_stat_df if dp_stat_df.empty else dp_stat_df.join(cp_stat_df, how="outer")
        if not cf_stat_df.empty:
            dp_stat_df = cf_stat_df if dp_stat_df.empty else dp_stat_df.join(cf_stat_df, how="outer")

        other_cols: dict[str, pd.Series] = {}
        for sp in selected_specs:
            if sp.source in ("daily_prices", "china_property", "china_fiscal"):
                continue
            ser = raw_map.get(sp.series_id)
            if ser is None or ser.empty:
                continue
            ser = ser.loc[ser.index <= effective_end]
            if fetch_start is not None:
                ser = ser.loc[ser.index >= fetch_start]
            if len(ser) < 2:
                continue

            sp_freq = str(sp.frequency).upper()
            if f == "D" or (f == "W" and sp_freq == "M"):
                st, used_tfm = _make_stationary_series(ser, sp.transform)
                if f == "W" and not st.empty:
                    st = _snap_series_weekly_friday(st)
            else:
                if f == "D":
                    res = ser
                elif f == "W":
                    res = _snap_series_weekly_friday(ser)
                else:
                    res = ser.resample(grid_rule).last().dropna()
                st, used_tfm = _make_stationary_series(res, sp.transform)

            if win_start is not None and not st.empty:
                st = st.loc[st.index >= win_start]
            if not st.empty:
                st = st.loc[st.index <= effective_end]
            if not st.empty:
                other_cols[sp.series_id] = st
                used_tfms[sp.series_id] = used_tfm

        min_n = int(min_obs)
        dp_keep: list[str] = []
        other_keep: dict[str, pd.Series] = {}
        meta_rows: list[dict[str, Any]] = []

        dp_cols_set = set(dp_stat_df.columns) if not dp_stat_df.empty else set()
        for sp in selected_specs:
            if sp.series_id in dp_cols_set:
                col_s = dp_stat_df[sp.series_id]
                arr = col_s.to_numpy(dtype=float, copy=False)
                fin = np.isfinite(arr)
                n_obs = int(fin.sum())
                if n_obs < min_n or float(np.std(arr[fin])) <= 1e-12:
                    continue
                dp_keep.append(sp.series_id)
                v_idx = dp_stat_df.index[fin]
                start_d, end_d = v_idx[0].strftime("%Y-%m-%d"), v_idx[-1].strftime("%Y-%m-%d")
            else:
                st = other_cols.get(sp.series_id)
                if st is None or len(st) < min_n or float(st.std(ddof=0)) <= 1e-12:
                    continue
                other_keep[sp.series_id] = st
                n_obs = int(len(st))
                start_d, end_d = st.index[0].strftime("%Y-%m-%d"), st.index[-1].strftime("%Y-%m-%d")

            meta_rows.append({
                "series_id": sp.series_id,
                "label": sp.label,
                "source": sp.source,
                "db_key": sp.db_key,
                "category": sp.category,
                "frequency": sp.frequency,
                "transform": used_tfms.get(sp.series_id, sp.transform),
                "close_clock_utc": float(sp.close_clock_utc),
                "pub_lag_days": int(sp.pub_lag_days),
                "is_matrix_priced": bool(sp.is_matrix_priced),
                "bfix_prefix": sp.bfix_prefix,
                "obs_count": n_obs,
                "start_date": start_d,
                "end_date": end_d,
            })

        if not dp_keep and not other_keep:
            return pd.DataFrame(), pd.DataFrame(columns=_META_COLUMNS)

        parts_out: list[pd.DataFrame] = []
        if dp_keep:
            parts_out.append(dp_stat_df[dp_keep])
        if other_keep:
            parts_out.append(pd.DataFrame(other_keep).sort_index())
        wide_df = parts_out[0] if len(parts_out) == 1 else pd.concat(parts_out, axis=1).sort_index()
        wide_df = wide_df.dropna(how="all").replace([np.inf, -np.inf], np.nan)
        meta_df = pd.DataFrame(meta_rows, columns=_META_COLUMNS)
        self._cache_put(ckey, (wide_df, meta_df))
        return wide_df, meta_df


__all__ = ["UnifiedMacroPanel"]
