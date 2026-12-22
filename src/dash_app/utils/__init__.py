# -*- coding: utf-8 -*-
"""Shared utilities, database helper functions, and styling functions for Dash application."""

from __future__ import annotations

import functools
import os
import re
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from src.data import dao
from .cache import CacheManager, cached_data, cached_resource


# Constants
DATABASES = ["pikachu_v2", "minute_data"]


def database_probe_enabled() -> bool:
    """Return whether UI callbacks may perform live database calls."""
    return os.environ.get("PIKACHU_PROBE_DATABASE", "").strip().lower() in {"1", "true", "yes", "on"}


# Tables that use trade_date instead of datetime as their date column
_DATE_COL_MAP: dict[str, str] = {
    "daily_prices": "trade_date",
    "minute_prices": "trade_date",
    "hourly_prices": "trade_date",
}


def _date_col(table: str) -> str:
    """Return the date/timestamp column name for a given table."""
    return _DATE_COL_MAP.get(table, "datetime")


_ALLOWED_TABLES = frozenset(
    {
        "daily_prices",
        "minute_prices",
        "hourly_prices",
        "ir_deposits",
        "ir_swaps",
        "ir_curves",
        "fx_forwards",
        "fx_carry_analysis",
        "risk_metrics",
        "vol_surfaces",
        "signals",
        "signal_performance",
        "macro_data",
        "macro_scores",
        "event_price_cache",
        "event_indicator_cache",
        "cot_cache",
        "bfix_prices",
        "market_day_count_conventions",
        "benchmark_rates",
        "HIA Index",
    }
)


def _validate_table(table_name: str) -> str:
    """Validate table name against allowlist to prevent SQL injection."""
    if table_name in _ALLOWED_TABLES:
        return table_name
    # Allow alphanumeric tables and standard Bloomberg ticker names (dots, spaces, hyphens, underscores)
    if re.match(r"^[a-zA-Z0-9_\.\- ]+$", table_name):
        return table_name
    raise ValueError(f"Table '{table_name}' not in allowlist and contains unsafe characters")


@functools.lru_cache(maxsize=32)
def get_engine(db_name: str, conn_type: str = "maria"):
    """Create and return database engine from global pool."""
    from src.core.db_pool import get_pooled_engine

    return get_pooled_engine(db_name, conn_type)


def _parse_date_series(xs: Any) -> Optional[pd.DatetimeIndex]:
    """Return a clean sorted DatetimeIndex if *xs* represents real calendar timestamps, else None."""
    if xs is None:
        return None
    try:
        arr = list(xs)
    except TypeError:
        return None
    if len(arr) < 4:
        return None
    sample = [v for v in arr[: min(len(arr), 20)] if v is not None]
    if not sample:
        return None
    # Reject numeric, categorical tenor/label strings, or HH:MM time-of-day strings
    first = sample[0]
    if isinstance(first, (int, float, np.number, bool)):
        return None
    if isinstance(first, str):
        s = first.strip()
        if not re.match(r"^\d{4}-\d{2}-\d{2}", s):
            return None
    try:
        parsed = pd.to_datetime(arr, errors="coerce")
    except Exception:
        return None
    valid = parsed[~parsed.isna()]
    if len(valid) < max(4, int(0.8 * len(arr))):
        return None
    idx = pd.DatetimeIndex(valid)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    return idx.unique().sort_values()


def apply_weekend_continuity(
    fig,
    *,
    add_separators: bool = True,
    max_separators: int = 35,
    separator_color: str = "rgba(148, 163, 184, 0.28)",
):
    """Collapse non-trading weekend gaps on Plotly time-series charts and draw subtle weekend separators.

    Automatically detects daily vs. 24/5 intraday (e.g. FX SGT) series:
    - Intraday (median spacing < 12h): computes exact closed-weekend `[start, end]`
      bounds from actual bar timestamps so Friday NY afternoon (Sat 00:00–05:45 SGT)
      stays visible while the closed ~47h weekend flat bridge is removed.
    - Daily (12h <= median spacing < 20d): applies `rangebreaks=[dict(bounds=['sat', 'mon'])]`.
    - Skips non-date axes, heatmaps/surfaces/pies, monthly/quarterly series (>= 20d step),
      24/7 weekend-trading series (e.g. crypto), or figures that already configure rangebreaks.
    """
    if fig is None or not hasattr(fig, "data") or not fig.data:
        return fig

    try:
        meta = dict(fig.layout.meta) if isinstance(getattr(fig.layout, "meta", None), dict) else {}
        if meta.get("weekend_continuity"):
            return fig

        # Group timestamps per x-axis (e.g. 'x', 'x2')
        axis_timestamps: Dict[str, List[pd.DatetimeIndex]] = {}
        cartesian_types = {"scatter", "scattergl", "candlestick", "ohlc", "bar"}
        for tr in fig.data:
            tr_type = str(getattr(tr, "type", "") or "").lower()
            if tr_type not in cartesian_types:
                continue
            x_vals = getattr(tr, "x", None)
            ts_idx = _parse_date_series(x_vals)
            if ts_idx is None or len(ts_idx) < 4:
                continue
            xaxis_ref = str(getattr(tr, "xaxis", None) or "x")
            axis_timestamps.setdefault(xaxis_ref, []).append(ts_idx)

        if not axis_timestamps:
            return fig

        applied_any = False
        new_shapes = list(getattr(fig.layout, "shapes", ()) or ())
        existing_sep_xs = {
            str(getattr(sh, "x0", ""))
            for sh in new_shapes
            if getattr(sh, "name", None) == "__weekend_sep__"
        }

        for xaxis_ref, idx_list in axis_timestamps.items():
            layout_axis_name = "xaxis" if xaxis_ref == "x" else f"xaxis{xaxis_ref[1:]}"
            ax_obj = getattr(fig.layout, layout_axis_name, None)
            if ax_obj is not None:
                if getattr(ax_obj, "rangebreaks", None):
                    continue
                ax_type = str(getattr(ax_obj, "type", "") or "").lower()
                if ax_type in {"category", "linear", "log", "multicategory"}:
                    continue

            combined = idx_list[0]
            for extra in idx_list[1:]:
                combined = combined.union(extra)
            combined = combined.unique().sort_values()
            if len(combined) < 4:
                continue

            diffs_h = combined.to_series().diff().dt.total_seconds().dropna() / 3600.0
            pos_diffs = diffs_h[diffs_h > 0]
            if pos_diffs.empty:
                continue
            median_h = float(pos_diffs.median())

            # Skip monthly/quarterly/annual macro series
            if median_h >= 20.0 * 24.0:
                continue

            # Skip 24/7 assets (e.g. crypto) that actively trade on Sunday / Sat midday
            sunday_share = float((combined.dayofweek == 6).mean())
            sat_midday_share = float(((combined.dayofweek == 5) & (combined.hour >= 9)).mean())
            if sunday_share > 0.08 or sat_midday_share > 0.08:
                continue

            rangebreaks: List[Dict[str, Any]] = []
            separator_xs: List[pd.Timestamp] = []

            if median_h < 12.0:
                # Intraday 24/5 series: derive exact closed-weekend gaps directly from data
                step_td = pd.Timedelta(hours=median_h)
                ts_vals = combined.to_list()
                for i in range(1, len(ts_vals)):
                    t_prev = pd.Timestamp(ts_vals[i - 1])
                    t_curr = pd.Timestamp(ts_vals[i])
                    gap_h = (t_curr - t_prev).total_seconds() / 3600.0
                    # Weekend closure is >= 18h and crosses Saturday or Sunday
                    if gap_h >= 18.0:
                        days_spanned = {
                            (t_prev + pd.Timedelta(hours=h)).dayofweek
                            for h in range(0, int(gap_h) + 1, 6)
                        }
                        if 5 in days_spanned or 6 in days_spanned:
                            b_start = t_prev + step_td
                            b_end = t_curr - pd.Timedelta(seconds=1)
                            if b_start < b_end:
                                rangebreaks.append(dict(bounds=[b_start.isoformat(), b_end.isoformat()]))
                                separator_xs.append(t_curr)
                if not rangebreaks and (combined[-1] - combined[0]).total_seconds() > 3 * 86400:
                    # Fallback if no gaps detected inside a multi-day slice without Sat morning bars
                    if not bool((combined.dayofweek == 5).any()):
                        rangebreaks.append(dict(bounds=["sat", "mon"]))
            else:
                # Daily weekday market series
                rangebreaks.append(dict(bounds=["sat", "mon"]))
                ts_vals = combined.to_list()
                for i in range(1, len(ts_vals)):
                    t_prev = pd.Timestamp(ts_vals[i - 1])
                    t_curr = pd.Timestamp(ts_vals[i])
                    gap_d = (t_curr - t_prev).days
                    if gap_d >= 2 and (t_curr.dayofweek == 0 or t_prev.dayofweek == 4):
                        separator_xs.append(t_curr)

            if not rangebreaks:
                continue

            fig.update_layout({layout_axis_name: dict(rangebreaks=rangebreaks)})
            applied_any = True

            # Add subtle dotted vertical weekend separators when week count is clean/readable
            if add_separators and 0 < len(separator_xs) <= int(max_separators):
                y_domain_ref = "y domain" if xaxis_ref == "x" else f"y{xaxis_ref[1:]} domain"
                # Verify subplot y-axis exists, else fall back to 'paper'
                y_layout_name = "yaxis" if xaxis_ref == "x" else f"yaxis{xaxis_ref[1:]}"
                yref = y_domain_ref if getattr(fig.layout, y_layout_name, None) is not None else "paper"
                for sep_ts in separator_xs:
                    x_iso = sep_ts.isoformat()
                    if x_iso in existing_sep_xs:
                        continue
                    existing_sep_xs.add(x_iso)
                    new_shapes.append(
                        dict(
                            type="line",
                            name="__weekend_sep__",
                            xref=xaxis_ref,
                            yref=yref,
                            x0=x_iso,
                            x1=x_iso,
                            y0=0,
                            y1=1,
                            layer="below",
                            line=dict(color=separator_color, width=1, dash="dot"),
                        )
                    )

        if applied_any:
            meta["weekend_continuity"] = True
            fig.update_layout(meta=meta, shapes=new_shapes)
    except Exception:
        pass
    return fig


def apply_plotly_theme(fig, *, collapse_weekends: bool = True):
    """Apply a premium dark terminal theme (and weekend-gap continuity) to Plotly figures."""
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, -apple-system, sans-serif", size=11, color="#8b949e"),
        margin=dict(l=40, r=20, t=40, b=40),
        xaxis=dict(gridcolor="#1c2333", zerolinecolor="#1c2333"),
        yaxis=dict(gridcolor="#1c2333", zerolinecolor="#1c2333"),
        colorway=["#4361ee", "#00d4ff", "#00f5d4", "#ff6b6b", "#ffbe0b"],
    )
    if collapse_weekends:
        apply_weekend_continuity(fig)
    return fig


def get_services_status() -> dict[str, bool]:
    """Check connectivity to core external services."""
    import socket

    # 1. Check SQL Server
    sql_online = False
    try:
        from sqlalchemy import text

        engine = get_engine("pikachu_v2")
        with engine.connect() as conn:
            conn.execute(text("SELECT 1")).fetchone()
        sql_online = True
    except Exception:
        pass

    # 2. Check Bloomberg
    bbg_online = False
    try:
        with socket.create_connection(("127.0.0.1", 8194), timeout=1.0):
            bbg_online = True
    except Exception:
        pass

    # 3. Check Wind
    wind_online = False
    try:
        import os as _os
        if hasattr(_os, "add_dll_directory"):
            for _wp in (r"C:\Wind\Wind.NET.Client\WindNET\x64", r"C:\Wind\Wind.NET.Client\WindNET\bin"):
                if _os.path.exists(_wp):
                    try:
                        _os.add_dll_directory(_wp)
                    except Exception:
                        pass
        from WindPy import w

        if w.isconnected():
            wind_online = True
        else:
            w.start(waitTime=2)
            wind_online = bool(w.isconnected())
    except Exception:
        pass

    return {
        "sql": sql_online,
        "bloomberg": bbg_online,
        "wind": wind_online,
    }


def sanitize_metric_value(
    val: Any,
    na_rep: str = "—",
    is_pct: bool = False,
    is_bps: bool = False,
    decimal_places: int = 2,
) -> str:
    """Format numeric metrics safely, avoiding NaN / None / undefined strings."""
    if val is None or (isinstance(val, (float, np.floating)) and (np.isnan(val) or np.isinf(val))):
        return na_rep
    try:
        fval = float(val)
        if not np.isfinite(fval):
            return na_rep
        if is_bps:
            return f"{fval:+.{decimal_places}f} bp"
        if is_pct:
            return f"{fval * 100.0:.{decimal_places}f}%"
        return f"{fval:.{decimal_places}f}"
    except (TypeError, ValueError):
        sval = str(val).strip()
        return na_rep if sval.lower() in {"nan", "none", "null", "undefined", "none%"} else sval


def sanitize_display_df(df: pd.DataFrame, decimal_places: int = 4, na_rep: str = "—") -> pd.DataFrame:
    """Sanitize DataFrames for Dash DataTable display: round floats and replace NaN tokens."""
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_float_dtype(out[col]):
            out[col] = out[col].round(decimal_places).fillna(na_rep)
        elif pd.api.types.is_numeric_dtype(out[col]):
            out[col] = out[col].fillna(na_rep)
    return out


# ---------------------------------------------------------------------------
# Universe & Custom Variables Helpers (backward-compatible shims)
# ---------------------------------------------------------------------------

def _get_vw_engine():
    from src.analytics.engines.variable_workshop_engine import VariableWorkshopEngine

    return VariableWorkshopEngine()


def _load_universes() -> dict:
    """Shim: delegates to VariableWorkshopEngine.load_universes()."""
    return _get_vw_engine().load_universes()


def _save_universes(data: dict) -> None:
    """Shim: delegates to VariableWorkshopEngine.save_universes()."""
    _get_vw_engine().save_universes(data)


def _load_custom_vars() -> dict:
    """Shim: delegates to VariableWorkshopEngine.load_custom_vars()."""
    return _get_vw_engine().load_custom_vars()


def _save_custom_var(name: str, meta: dict) -> None:
    """Shim: delegates to VariableWorkshopEngine.save_custom_var()."""
    _get_vw_engine().save_custom_var(name, meta)


def _apply_transform(series, transform: str, params: dict):
    """Shim: delegates to VariableWorkshopEngine.apply_transform()."""
    return _get_vw_engine().apply_transform(series, transform, params)


TRANSFORM_OPTIONS = [
    "Z-Score", "Pct Change", "Log Returns", "Momentum",
    "Rolling Sharpe", "Drawdown", "RSI", "MA Crossover Signal",
    "Mean Reversion Signal", "Percentile Rank", "Cumulative Return",
    "Min-Max Normalization", "Log Transform", "Standardize",
    "Winsorize", "Forward Returns"
]

WORKSHEET_TRANSFORM_OPTIONS = [
    "None", "close", "SMA", "EMA", "pct_chg", "diff", "mtdsum", "ytdsum", "Custom..."
]


def worksheet_transform_options_for(existing_rows: list[list]) -> list[str]:
    opts = list(WORKSHEET_TRANSFORM_OPTIONS)
    for row in existing_rows:
        if not row:
            continue
        val = str(row[0]).strip()
        if val and val not in opts:
            opts.append(val)
    return opts


def _get_close_from_df(df: pd.DataFrame) -> pd.Series:
    for col in ["close_price", "close", "Close", "CLOSE"]:
        if col in df.columns:
            return df[col]
    return df.iloc[:, 0]


# ---------------------------------------------------------------------------
# Economic Event Label Annotations
# ---------------------------------------------------------------------------

DEFAULT_EVENT_TYPES = ["FOMC", "NFP"]

ALL_EVENT_TYPES = [
    "FOMC", "NFP", "CPI", "PPI", "PCE", "ECB", "BOJ", "BOE", "RBA", "PBOC",
    "BOC", "RBNZ", "BOK", "BCB", "BANXICO", "CBRT", "SARB", "CN_DATA", "CN_PMI",
    "OPEC", "QEND", "CME", "FME", "USELEC"
]

_EVENT_EMOJI = {
    "FOMC": "🏛", "NFP": "💼", "CPI": "📊", "PPI": "🏭", "PCE": "🛒",
    "ECB": "🇪🇺", "BOJ": "🗾", "BOE": "🇬🇧", "RBA": "🇦🇺",
    "PBOC": "🇨🇳", "OPEC": "🛢", "QEND": "📅", "CME": "🏢",
    "FME": "🏦", "USELEC": "🗳️",
    "BOC": "🇨🇦", "RBNZ": "🇳🇿", "BOK": "🇰🇷", "BCB": "🇧🇷",
    "BANXICO": "🇲🇽", "CBRT": "🇹🇷", "SARB": "🇿🇦", "CN_DATA": "📈", "CN_PMI": "🏭"
}


def _hex_to_rgba(hex_color: str, alpha: float = 1.0) -> str:
    """Convert a hex color string to rgba(r,g,b,a) for Plotly."""
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except Exception:
        r, g, b = 255, 255, 255
    return f"rgba({r},{g},{b},{alpha:.2f})"


def add_event_labels(
    fig,
    start_date=None,
    end_date=None,
    event_types=None,
    custom_events=None,
    opacity: float = 0.75,
    show_labels: bool = True,
    line_width: float = 1.2,
    stagger_levels: int = 3,
    annotation_y: float = 1.02,
) -> None:
    """Annotate a Plotly figure with economic event markers."""
    import datetime as _dt
    import logging
    _logger = logging.getLogger(__name__)

    if event_types is None:
        event_types = DEFAULT_EVENT_TYPES

    if not event_types and not custom_events:
        return

    if start_date is None or end_date is None:
        all_x = []
        for trace in fig.data:
            x = getattr(trace, "x", None)
            if x is not None and len(x) > 0:
                try:
                    all_x.extend([xi for xi in x if xi is not None])
                except Exception:
                    pass
        if all_x:
            try:
                xs = pd.to_datetime(all_x)
                if start_date is None:
                    start_date = xs.min().date()
                if end_date is None:
                    end_date = xs.max().date()
            except Exception:
                pass

    if start_date is None:
        start_date = _dt.date.today() - _dt.timedelta(days=730)
    if end_date is None:
        end_date = _dt.date.today() + _dt.timedelta(days=365)

    try:
        from src.core.economic_calendar import get_events
        events = get_events(
            start=start_date,
            end=end_date,
            types=event_types if event_types else None,
            include_custom=custom_events,
            try_bloomberg=False,
        )
    except Exception as exc:
        _logger.warning(f"add_event_labels: could not fetch events: {exc}")
        return

    if not events:
        return

    stagger_offsets = [annotation_y + 0.04 * i for i in range(stagger_levels)]

    for idx, ev in enumerate(events):
        ev_dt_str = ev.dt.strftime("%Y-%m-%d %H:%M")
        stagger_y = stagger_offsets[idx % stagger_levels]
        rgba_line = _hex_to_rgba(ev.color, opacity)
        rgba_text = _hex_to_rgba(ev.color, min(opacity + 0.2, 1.0))

        fig.add_vline(
            x=ev_dt_str,
            line=dict(color=rgba_line, width=line_width, dash="dot"),
            annotation=None,
        )

        if show_labels:
            fig.add_annotation(
                x=ev_dt_str,
                y=stagger_y,
                xref="x",
                yref="paper",
                text=f"{ev.emoji} {ev.short_label}",
                showarrow=False,
                font=dict(size=9, color=rgba_text),
                bgcolor="rgba(13,17,23,0.7)",
                bordercolor=rgba_line,
                borderwidth=1,
                borderpad=2,
                xanchor="center",
                yanchor="bottom",
            )


def event_label_controls(
    key_prefix: str = "evlbl",
    default_types=None,
    label: str = "📅 Event Markers",
    collapsed: bool = True,
) -> tuple[bool, list[str], list[dict]]:
    """Widget block placeholder for event label configuration."""
    return False, [], []


# ---------------------------------------------------------------------------
# Database and Table Caching
# ---------------------------------------------------------------------------

_IN_MEMORY_CACHE: dict[str, Any] = {}


def get_databases() -> List[str]:
    """Return available databases."""
    if not database_probe_enabled():
        return list(DATABASES)
    return list(dao.admin.databases().require_usable())


@functools.lru_cache(maxsize=64)
def get_tables(db_name: str) -> List[str]:
    """Return available tables in the specified database."""
    if not database_probe_enabled():
        return sorted(_ALLOWED_TABLES)
    return list(dao.admin.tables(db_name).require_usable())


@functools.lru_cache(maxsize=128)
def get_table_data(
    db_name: str,
    table_name: str,
    limit: int = 1000,
    offset: int = 0,
    last_seen_date: str | None = None,
) -> pd.DataFrame:
    """Fetch table data with LRU caching."""
    filters = {"datetime__lt": last_seen_date} if last_seen_date is not None else None
    return dao.admin.browse(
        database=db_name,
        table=table_name,
        filters=filters,
        limit=limit,
        offset=offset,
    ).require_usable()


@functools.lru_cache(maxsize=64)
def get_table_info(db_name: str, table_name: str) -> pd.DataFrame:
    """Fetch table metadata info."""
    return dao.admin.table_info(db_name, table_name).require_usable()


@functools.lru_cache(maxsize=64)
def get_table_row_count(db_name: str, table_name: str) -> int:
    """Fetch total row count of table."""
    return dao.admin.row_count(db_name, table_name).require_usable()


@functools.lru_cache(maxsize=64)
def load_data_from_db(db_name: str, table_name: str, limit: int = 2000) -> pd.DataFrame:
    """Browse table rows up to limit."""
    return dao.admin.browse(
        database=db_name,
        table=table_name,
        limit=limit,
    ).require_usable()


def get_cached_tables() -> dict[str, list[str]]:
    """Get tables with in-memory caching."""
    if "tables_cache" in _IN_MEMORY_CACHE and _IN_MEMORY_CACHE["tables_cache"]:
        return _IN_MEMORY_CACHE["tables_cache"]

    tables_dict = {}
    for db in ["pikachu_v2", "minute_data"]:
        try:
            from sqlalchemy import inspect
            engine = get_engine(db)
            inspector = inspect(engine)
            tables = inspector.get_table_names()
            tables = [t for t in tables if not t.endswith("_1")]
            tables_dict[db] = sorted(tables)
        except Exception:
            tables_dict[db] = []

    _IN_MEMORY_CACHE["tables_cache"] = tables_dict
    return tables_dict


@functools.lru_cache(maxsize=16)
def get_available_tables() -> dict[str, list[str]]:
    """Get all available tables from all databases (cached)."""
    return get_cached_tables()


@functools.lru_cache(maxsize=128)
def get_table_data_cached(db_name: str, table_name: str, limit: int = 1000) -> pd.DataFrame:
    """Wrapper to cache direct table fetches."""
    return get_table_data(db_name, table_name, limit=limit)


def get_data_from_cache(db_name: str, table_name: str) -> Optional[pd.DataFrame]:
    """Get data from in-memory cache."""
    return _IN_MEMORY_CACHE.get(f"{db_name}_{table_name}")


def set_data_to_cache(db_name: str, table_name: str, df: pd.DataFrame) -> None:
    """Store data in in-memory cache."""
    _IN_MEMORY_CACHE[f"{db_name}_{table_name}"] = df


def clear_cache() -> None:
    """Clear all cached data."""
    _IN_MEMORY_CACHE.clear()
    get_engine.cache_clear()
    get_tables.cache_clear()
    get_table_data.cache_clear()
    get_table_info.cache_clear()
    get_table_row_count.cache_clear()
    load_data_from_db.cache_clear()
    get_available_tables.cache_clear()
    get_table_data_cached.cache_clear()


def clear_dp_data() -> None:
    """Clear data prep in-memory cache."""
    _IN_MEMORY_CACHE.pop("dp_data", None)
    _IN_MEMORY_CACHE.pop("dp_source", None)
    _IN_MEMORY_CACHE.pop("dp_transform_result", None)
    _IN_MEMORY_CACHE.pop("dp_transform_type", None)
