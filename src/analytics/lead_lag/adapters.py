# -*- coding: utf-8 -*-
"""Read-only, point-in-time (PIT) data adapters for LeadLagEngine."""
from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Optional, Sequence

import pandas as pd
from sqlalchemy import inspect as sa_inspect, text

from src.analytics.lead_lag.registry import SeriesSpec, bfix_cut_utc_hour

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_KOREA_DB = _PROJECT_ROOT / "data" / "db" / "korea_flows.duckdb"
_FIELD_PRIORITY: dict[str, int] = {"close_price": 0, "OHLC": 1, "value": 2}
_EOD_TOKENS: frozenset[str] = frozenset({"", "EOD", "BGN", "DAILY_CLOSE", "GENERIC"})
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_FREQ_ORDER: dict[str, int] = {"D": 0, "W": 1, "M": 2}


def _reject_fx_forwards(spec: SeriesSpec) -> None:
    """Hard-reject any reference to synthetic ``fx_forwards``."""
    if "fx_forwards" in str(spec.source).lower() or "fx_forwards" in str(spec.db_key).lower():
        raise ValueError("Synthetic table 'fx_forwards' is rejected for lead-lag analysis")


def _get_sql_engine(engine: Any | None) -> Any:
    """Return injected SQLAlchemy engine or shared pooled MariaDB engine."""
    if engine is not None:
        return engine
    from src.core.db_pool import get_pooled_engine
    return get_pooled_engine("pikachu_v2")


def _to_naive_ts(val: Any) -> Optional[pd.Timestamp]:
    """Convert date-like input into a tz-naive midnight Timestamp."""
    if val is None or (isinstance(val, str) and not val.strip()):
        return None
    ts = pd.Timestamp(val)
    if ts.tzinfo is not None:
        ts = ts.tz_convert(None)
    return ts.normalize()


def _normalize_series(dates: Any, values: Any, name: str) -> pd.Series:
    """Build sorted float Series with tz-naive midnight DatetimeIndex and no NaNs."""
    idx = pd.DatetimeIndex(pd.to_datetime(dates, errors="coerce"))
    if idx.tz is not None:
        idx = idx.tz_convert(None)
    ser = pd.Series(pd.to_numeric(values, errors="coerce").to_numpy(dtype=float), index=idx.normalize(), name=name)
    ser = ser[ser.index.notna()].dropna()
    return ser[~ser.index.duplicated(keep="last")].sort_index()


def _resolve_daily_symbol(spec: SeriesSpec, bfix_cut: Optional[str]) -> str:
    """Resolve EOD or explicit Bloomberg BFIX spot symbol for ``daily_prices``."""
    if bfix_cut is None:
        return spec.db_key
    token = str(bfix_cut).strip().upper()
    if token in _EOD_TOKENS:
        return spec.db_key
    if bfix_cut_utc_hour(token) is None:
        raise ValueError(f"Unsupported or invalid BFIX cut code: {bfix_cut!r}")
    if spec.bfix_prefix:
        return f"{spec.bfix_prefix} {token} Curncy"
    return spec.db_key


def _load_daily_prices(spec: SeriesSpec, eng: Any, bfix_cut: Optional[str]) -> pd.Series:
    """Load ``daily_prices`` deduplicated by field priority (close_price > OHLC > value)."""
    sym = _resolve_daily_symbol(spec, bfix_cut)
    sql = text("SELECT trade_date, field, close_price FROM daily_prices WHERE symbol = :sym")
    with eng.connect() as conn:
        rows = conn.execute(sql, {"sym": sym}).fetchall()
    if not rows:
        return pd.Series(dtype=float, name=spec.series_id)
    df = pd.DataFrame(rows, columns=["trade_date", "field", "close_price"])
    df["dt"] = pd.to_datetime(df["trade_date"], errors="coerce").dt.normalize()
    df["val"] = pd.to_numeric(df["close_price"], errors="coerce")
    df["prio"] = df["field"].astype(str).map(lambda f: _FIELD_PRIORITY.get(f, 3))
    df = df.dropna(subset=["dt", "val"]).sort_values(["dt", "prio"])
    df = df.drop_duplicates(subset=["dt"], keep="first")
    return pd.Series(df["val"].to_numpy(dtype=float), index=pd.DatetimeIndex(df["dt"]), name=spec.series_id).sort_index()


def _load_single_curve(ccy: str, tenor: str, eng: Any, name: str) -> pd.Series:
    """Load a single (ccy, tenor) yield series from ``ir_curves.discount_factor``."""
    sql = text(
        "SELECT curve_date, discount_factor FROM ir_curves "
        "WHERE ccy = :ccy AND tenor = :tenor"
    )
    with eng.connect() as conn:
        rows = conn.execute(sql, {"ccy": ccy, "tenor": tenor}).fetchall()
    if not rows:
        return pd.Series(dtype=float, name=name)
    df = pd.DataFrame(rows, columns=["curve_date", "val"])
    return _normalize_series(df["curve_date"], df["val"], name)


def _load_ir_curves(spec: SeriesSpec, eng: Any) -> pd.Series:
    """Load ``ir_curves`` tenor or spread (`CCY:LONG-SHORT`, no forward-fill)."""
    ccy, tenor_expr = spec.db_key.split(":", 1)
    if "-" in tenor_expr:
        long_t, short_t = tenor_expr.split("-", 1)
        s_long = _load_single_curve(ccy, long_t, eng, "long")
        s_short = _load_single_curve(ccy, short_t, eng, "short")
        joined = pd.concat([s_long, s_short], axis=1, join="inner").dropna()
        if joined.empty:
            return pd.Series(dtype=float, name=spec.series_id)
        return (joined["long"] - joined["short"]).rename(spec.series_id).sort_index()
    return _load_single_curve(ccy, tenor_expr, eng, spec.series_id)


def _load_cot_data(spec: SeriesSpec, eng: Any) -> pd.Series:
    """Load CFTC COT ``net_pct_oi``, de-expanding weekday copies and shifting +3d to Friday."""
    sql = text("SELECT report_date, net_pct_oi FROM cot_data WHERE ccy = :ccy")
    with eng.connect() as conn:
        rows = conn.execute(sql, {"ccy": spec.db_key}).fetchall()
    if not rows:
        return pd.Series(dtype=float, name=spec.series_id)
    df = pd.DataFrame(rows, columns=["report_date", "val"])
    ser = _normalize_series(df["report_date"], df["val"], spec.series_id)
    if len(ser) >= 5:
        median_gap = pd.Series(ser.index).diff().dt.days.median()
        if pd.notna(median_gap) and float(median_gap) < 5.0 and (ser.index.weekday == 1).any():
            ser = ser[ser.index.weekday == 1]
    lag = int(spec.pub_lag_days) if spec.pub_lag_days > 0 else 3
    ser.index = ser.index + pd.Timedelta(days=lag)
    return ser[~ser.index.duplicated(keep="last")].sort_index()


def _load_macro_data(spec: SeriesSpec, eng: Any) -> pd.Series:
    """Load ``macro_data`` indexed strictly by PIT ``release_date`` (fallback report_date + lag)."""
    col_names = {c["name"] for c in sa_inspect(eng).get_columns("macro_data")}
    has_rel = "release_date" in col_names
    sel = "report_date, release_date, metric_value" if has_rel else "report_date, metric_value"
    if ":" in spec.db_key:
        cc, code = spec.db_key.split(":", 1)
        sql = text(f"SELECT {sel} FROM macro_data WHERE country_code = :cc AND indicator_code = :code")
        params: dict[str, Any] = {"cc": cc, "code": code}
    else:
        sql = text(f"SELECT {sel} FROM macro_data WHERE indicator_code = :code")
        params = {"code": spec.db_key}
    with eng.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    if not rows:
        return pd.Series(dtype=float, name=spec.series_id)
    cols = ["report_date", "release_date", "val"] if has_rel else ["report_date", "val"]
    df = pd.DataFrame(rows, columns=cols).sort_values("report_date")
    rep_dt = pd.to_datetime(df["report_date"], errors="coerce").dt.normalize()
    fallback_dt = rep_dt + pd.Timedelta(days=int(spec.pub_lag_days))
    eff_dt = pd.to_datetime(df["release_date"], errors="coerce").dt.normalize().fillna(fallback_dt) if has_rel else fallback_dt
    return _normalize_series(eff_dt, df["val"], spec.series_id)


def _shift_pub_lag(index: pd.DatetimeIndex, spec: SeriesSpec) -> pd.DatetimeIndex:
    """Shift observation dates to PIT availability (BDay for daily T+k, calendar days for W/M)."""
    lag = int(spec.pub_lag_days)
    if lag <= 0:
        return index
    if str(spec.frequency).upper() == "D":
        return pd.DatetimeIndex(index + pd.offsets.BDay(lag)).normalize()
    return pd.DatetimeIndex(index + pd.Timedelta(days=lag)).normalize()


def _load_china_table(spec: SeriesSpec, eng: Any, table_name: str) -> pd.Series:
    """Load ``china_property_data`` or ``china_fiscal_data`` shifted by ``pub_lag_days``."""
    sql = text(f"SELECT report_date, metric_value FROM {table_name} WHERE indicator_code = :code")
    with eng.connect() as conn:
        rows = conn.execute(sql, {"code": spec.db_key}).fetchall()
    if not rows:
        return pd.Series(dtype=float, name=spec.series_id)
    df = pd.DataFrame(rows, columns=["report_date", "val"])
    ser = _normalize_series(df["report_date"], df["val"], spec.series_id)
    ser.index = _shift_pub_lag(ser.index, spec)
    return ser[~ser.index.duplicated(keep="last")].sort_index()


def _query_korea_duckdb(tmp_path: str, table: str, target: str) -> pd.DataFrame:
    """Query a copied DuckDB snapshot strictly in read-only mode."""
    import duckdb

    con = duckdb.connect(tmp_path, read_only=True)
    try:
        cols = [r[0] for r in con.execute(f'DESCRIBE "{table}"').fetchall()]
        dcol = "report_date" if "report_date" in cols else ("date" if "date" in cols else None)
        if dcol is None:
            return pd.DataFrame()
        if table == "bok_bop_bpm6_monthly":
            q = f'SELECT "{dcol}" AS dt, value_usd_mn AS val FROM "{table}" WHERE item_key = ?'
            return con.execute(q, [target]).fetchdf()
        if target not in cols:
            return pd.DataFrame()
        return con.execute(f'SELECT "{dcol}" AS dt, "{target}" AS val FROM "{table}"').fetchdf()
    finally:
        con.close()


def _load_korea_flows(spec: SeriesSpec, korea_db_path: str | Path | None) -> pd.Series:
    """Load a series from ``korea_flows.duckdb`` via temp snapshot copy (lock-safe)."""
    db_file = Path(korea_db_path) if korea_db_path is not None else _DEFAULT_KOREA_DB
    if not db_file.exists():
        logger.warning("Korea flows DuckDB unavailable: %s", db_file)
        return pd.Series(dtype=float, name=spec.series_id)
    table, target = spec.db_key.split(":", 1)
    if not (_IDENT_RE.match(table) and _IDENT_RE.match(target)):
        raise ValueError(f"Unsafe korea_flows identifier in db_key: {spec.db_key!r}")
    tmp = tempfile.NamedTemporaryFile(suffix=".duckdb", delete=False)
    tmp.close()
    try:
        shutil.copy2(str(db_file), tmp.name)
        df = _query_korea_duckdb(tmp.name, table, target)
    except Exception as exc:
        logger.warning("Failed loading korea_flows %s: %s", spec.db_key, exc)
        return pd.Series(dtype=float, name=spec.series_id)
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)
    if df.empty:
        return pd.Series(dtype=float, name=spec.series_id)
    ser = _normalize_series(df["dt"], df["val"], spec.series_id)
    if spec.pub_lag_days > 0:
        ser.index = _shift_pub_lag(ser.index, spec)
    return ser[~ser.index.duplicated(keep="last")].sort_index()


def _resample_causal(ser: pd.Series, freq: str) -> pd.Series:
    """Resample ``ser`` strictly causally (zero ``bfill``, zero daily price ``ffill``)."""
    if ser.empty:
        return ser
    f = str(freq or "D").strip().upper()
    if f == "D":
        return ser.sort_index()
    if f == "W":
        return ser.resample("W-FRI").last().dropna()
    if f == "M":
        try:
            return ser.resample("ME").last().dropna()
        except ValueError:
            return ser.resample("M").last().dropna()
    raise ValueError(f"Unsupported resampling frequency: {freq!r}")


def _slice_window(
    ser: pd.Series,
    start: Any | None,
    end: Any | None,
    as_of: Any | None,
) -> pd.Series:
    """Apply strict PIT ``as_of`` cutoff first, then ``[start, end]`` window."""
    if ser.empty:
        return ser
    out = ser
    as_of_ts = _to_naive_ts(as_of)
    if as_of_ts is not None:
        out = out.loc[out.index <= as_of_ts]
    start_ts = _to_naive_ts(start)
    if start_ts is not None:
        out = out.loc[out.index >= start_ts]
    end_ts = _to_naive_ts(end)
    if end_ts is not None:
        out = out.loc[out.index <= end_ts]
    return out


def load_series(
    spec: SeriesSpec,
    *,
    start: Any | None = None,
    end: Any | None = None,
    as_of: Any | None = None,
    bfix_cut: Optional[str] = None,
    engine: Any | None = None,
    korea_db_path: str | Path | None = None,
) -> pd.Series:
    """Load a single canonical series with strict PIT alignment and ``as_of`` cutoff."""
    _reject_fx_forwards(spec)
    src = spec.source.strip().lower()
    if src == "korea_flows":
        raw = _load_korea_flows(spec, korea_db_path)
    else:
        eng = _get_sql_engine(engine)
        if src == "daily_prices":
            raw = _load_daily_prices(spec, eng, bfix_cut)
        elif src == "ir_curves":
            raw = _load_ir_curves(spec, eng)
        elif src == "cot_data":
            raw = _load_cot_data(spec, eng)
        elif src == "macro_data":
            raw = _load_macro_data(spec, eng)
        elif src == "china_property":
            raw = _load_china_table(spec, eng, "china_property_data")
        elif src == "china_fiscal":
            raw = _load_china_table(spec, eng, "china_fiscal_data")
        else:
            raise ValueError(f"Unsupported lead-lag data source: {spec.source!r}")
    return _slice_window(raw, start=start, end=end, as_of=as_of)


def _resolve_effective_freq(requested: str, freq_x: str, freq_y: str) -> str:
    """Pick the coarsest frequency among requested, ``freq_x``, and ``freq_y``."""
    req = str(requested or "D").strip().upper()
    if req not in _FREQ_ORDER:
        raise ValueError(f"Unsupported frequency: {requested!r}")
    best_rank = max(_FREQ_ORDER[req], _FREQ_ORDER.get(freq_x, 0), _FREQ_ORDER.get(freq_y, 0))
    return {v: k for k, v in _FREQ_ORDER.items()}[best_rank]


def load_pair_panel(
    spec_x: SeriesSpec,
    spec_y: SeriesSpec,
    *,
    freq: str = "D",
    start: Any | None = None,
    end: Any | None = None,
    as_of: Any | None = None,
    bfix_cut: Optional[str] = None,
    engine: Any | None = None,
    korea_db_path: str | Path | None = None,
) -> pd.DataFrame:
    """Load and causally align an ``(x, y)`` level panel with zero forward/back-fill."""
    eff_freq = _resolve_effective_freq(freq, spec_x.frequency, spec_y.frequency)
    sx = load_series(spec_x, start=start, end=end, as_of=as_of, bfix_cut=bfix_cut, engine=engine, korea_db_path=korea_db_path)
    sy = load_series(spec_y, start=start, end=end, as_of=as_of, bfix_cut=bfix_cut, engine=engine, korea_db_path=korea_db_path)
    rx = _resample_causal(sx, eff_freq).rename("x")
    ry = _resample_causal(sy, eff_freq).rename("y")
    panel = pd.concat([rx, ry], axis=1, join="inner").dropna().sort_index()
    panel.attrs["effective_freq"] = eff_freq
    return panel


def load_universe_panel(
    specs: Sequence[SeriesSpec],
    *,
    freq: str = "D",
    start: Any | None = None,
    end: Any | None = None,
    as_of: Any | None = None,
    bfix_cut: Optional[str] = None,
    engine: Any | None = None,
    korea_db_path: str | Path | None = None,
) -> pd.DataFrame:
    """Load multiple series into a wide aligned panel (no forward/back-fill)."""
    cols: dict[str, pd.Series] = {}
    for sp in specs:
        s = load_series(sp, start=start, end=end, as_of=as_of, bfix_cut=bfix_cut, engine=engine, korea_db_path=korea_db_path)
        cols[sp.series_id] = _resample_causal(s, freq)
    if not cols:
        return pd.DataFrame()
    return pd.DataFrame(cols).sort_index()
