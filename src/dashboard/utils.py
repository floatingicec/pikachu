# -*- coding: utf-8 -*-
"""
Shared utilities, database helper functions, and styling functions for Pikachu Dashboard.
"""

from __future__ import annotations

import re
import os
import streamlit as st
import pandas as pd
import numpy as np
from src.data import dao
from typing import List, Dict, Any, Optional

# Constants
DATABASES = ['pikachu_v2', 'minute_data']

def database_probe_enabled() -> bool:
    """Return whether UI callbacks may perform live database calls."""
    return os.environ.get("PIKACHU_PROBE_DATABASE", "").strip().lower() in {"1", "true", "yes", "on"}

# Tables that use trade_date instead of datetime as their date column
_DATE_COL_MAP: dict[str, str] = {
    'daily_prices':  'trade_date',
    'minute_prices': 'trade_date',
    'hourly_prices': 'trade_date',
}

def _date_col(table: str) -> str:
    """Return the date/timestamp column name for a given table."""
    return _DATE_COL_MAP.get(table, 'datetime')

_ALLOWED_TABLES = frozenset({
    'daily_prices', 'minute_prices', 'hourly_prices',
    'ir_deposits', 'ir_swaps', 'ir_curves', 'fx_forwards',
    'fx_carry_analysis', 'risk_metrics', 'vol_surfaces',
    'signals', 'signal_performance', 'macro_data', 'macro_scores',
    'event_price_cache', 'event_indicator_cache',
    'cot_cache', 'bfix_prices', 'market_day_count_conventions',
    'benchmark_rates', 'HIA Index',
})

def _validate_table(table_name: str) -> str:
    """Validate table name against allowlist to prevent SQL injection."""
    if table_name in _ALLOWED_TABLES:
        return table_name
    # Allow alphanumeric tables and standard Bloomberg ticker names (dots, spaces, hyphens, underscores)
    if re.match(r"^[a-zA-Z0-9_\.\- ]+$", table_name):
        return table_name
    raise ValueError(f"Table '{table_name}' not in allowlist and contains unsafe characters")

def get_engine(db_name: str, conn_type: str = 'maria'):
    """Create and return database engine from global pool."""
    from src.core.db_pool import get_pooled_engine
    return get_pooled_engine(db_name, conn_type)

@st.cache_data(ttl=120)
def get_databases() -> List[str]:
    if not database_probe_enabled():
        return list(DATABASES)
    return list(dao.admin.databases().require_usable())

@st.cache_data(ttl=60)
def get_tables(db_name: str) -> List[str]:
    if not database_probe_enabled():
        return sorted(_ALLOWED_TABLES)
    return list(dao.admin.tables(db_name).require_usable())

@st.cache_data(ttl=60)
def get_table_data(db_name: str, table_name: str, limit: int = 1000, offset: int = 0, last_seen_date: str = None) -> pd.DataFrame:
    filters = {"datetime__lt": last_seen_date} if last_seen_date is not None else None
    return dao.admin.browse(
        database=db_name,
        table=table_name,
        filters=filters,
        limit=limit,
        offset=offset,
    ).require_usable()

@st.cache_data(ttl=60)
def get_table_info(db_name: str, table_name: str) -> pd.DataFrame:
    return dao.admin.table_info(db_name, table_name).require_usable()

@st.cache_data(ttl=60)
def get_table_row_count(db_name: str, table_name: str) -> int:
    return dao.admin.row_count(db_name, table_name).require_usable()

@st.cache_data(ttl=600)
def load_data_from_db(db_name: str, table_name: str, limit: int = 2000) -> pd.DataFrame:
    return dao.admin.browse(
        database=db_name,
        table=table_name,
        limit=limit,
    ).require_usable()

def get_cached_tables():
    """Get tables with session state caching."""
    if 'tables_cache' not in st.session_state:
        st.session_state.tables_cache = None
        
    if st.session_state.tables_cache is not None:
        return st.session_state.tables_cache
    
    tables_dict = {}
    for db in ['pikachu_v2', 'minute_data']:
        try:
            engine = get_engine(db)
            inspector = inspect(engine)
            tables = inspector.get_table_names()
            tables = [t for t in tables if not t.endswith('_1')]
            tables_dict[db] = sorted(tables)
        except Exception:
            tables_dict[db] = []
    
    st.session_state.tables_cache = tables_dict
    return tables_dict

@st.cache_data(ttl=600)
def get_available_tables():
    """Get all available tables from all databases (cached)."""
    return get_cached_tables()

@st.cache_data(ttl=3600) # Cache for 1 hour within the Streamlit session
def get_table_data_cached(db_name: str, table_name: str, limit: int = 1000) -> pd.DataFrame:
    """Wrapper to cache direct table fetches in Streamlit session memory."""
    return get_table_data(db_name, table_name, limit=limit)

def get_data_from_cache(db_name: str, table_name: str) -> Optional[pd.DataFrame]:
    """Get data from session state cache (Legacy manual cache)."""
    if 'db_cache' not in st.session_state:
        st.session_state.db_cache = {}
    key = f"{db_name}_{table_name}"
    return st.session_state.db_cache.get(key)

def set_data_to_cache(db_name: str, table_name: str, df: pd.DataFrame) -> None:
    """Store data in session state cache."""
    if 'db_cache' not in st.session_state:
        st.session_state.db_cache = {}
    key = f"{db_name}_{table_name}"
    st.session_state.db_cache[key] = df

def clear_cache():
    """Clear all cached data."""
    st.session_state.db_cache = {}
    st.session_state.tables_cache = None
    st.session_state.da_data = None
    st.session_state.da_source_val = None
    st.session_state.dp_default_stage = None
    st.session_state.dp_stage = "stage1"
    st.session_state.hub_selection = "🗄️ Database Viewer"
    st.cache_data.clear()

def clear_dp_data():
    """Clear data prep session state."""
    st.session_state.dp_data = None
    st.session_state.dp_source = None
    st.session_state.dp_transform_result = None
    st.session_state.dp_transform_type = None

def apply_plotly_theme(fig):
    """Apply a premium dark terminal theme to Plotly figures."""
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",  # Transparent background
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, -apple-system, sans-serif", size=11, color="#8b949e"),
        margin=dict(l=40, r=20, t=40, b=40),
        xaxis=dict(
            gridcolor="#1c2333",  # Subtle grid lines
            zerolinecolor="#1c2333"
        ),
        yaxis=dict(
            gridcolor="#1c2333",
            zerolinecolor="#1c2333"
        ),
        colorway=["#4361ee", "#00d4ff", "#00f5d4", "#ff6b6b", "#ffbe0b"] # Palette matching CSS custom properties
    )
    return fig

# Universe & Custom Variables Helpers have been moved to src.dashboard.engines.variable_workshop_engine.VariableWorkshopEngine
# The shims below keep backward-compatible imports working for tabs that still use `from src.dashboard.utils import _load_universes` etc.

def _get_vw_engine():
    from src.dashboard.engines.variable_workshop_engine import VariableWorkshopEngine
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

# TRANSFORM_OPTIONS alias for backward compatibility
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



def get_services_status() -> dict[str, bool]:
    import socket
    
    # 1. Check SQL Server
    sql_online = False
    try:
        from src.dashboard.utils import get_engine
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
        from WindPy import w
        if w.isconnected():
            wind_online = True
        else:
            w.start(waitTime=1)
            wind_online = w.isconnected()
    except Exception:
        pass

    return {
        "sql": sql_online,
        "bloomberg": bbg_online,
        "wind": wind_online
    }


# ---------------------------------------------------------------------------
# Economic Event Label Annotations
# ---------------------------------------------------------------------------

#: Default event types shown on charts (user can expand).
DEFAULT_EVENT_TYPES = ["FOMC", "NFP"]

#: All available event types the user can select.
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
    """
    Annotate a Plotly figure with economic event markers.

    Adds vertical dashed lines + floating text flags at exact event
    datetimes. Color-coded by central bank / release type.

    Parameters
    ----------
    fig : plotly.graph_objects.Figure
        The figure to annotate. Modified in-place.
    start_date : str or date-like, optional
        Start of window to fetch events (inferred from fig.data if None).
    end_date : str or date-like, optional
        End of window (inferred from fig.data if None).
    event_types : list[str], optional
        Event type keys to display, e.g. ["FOMC", "NFP"].
        Defaults to DEFAULT_EVENT_TYPES.
    custom_events : list[dict], optional
        User-defined events: [{"date": "YYYY-MM-DD", "label": "...", "color": "#hex"}]
    opacity : float
        Line and annotation opacity (0–1).
    show_labels : bool
        Whether to show text labels; if False only draws vertical lines.
    line_width : float
        Width of the vertical lines.
    stagger_levels : int
        Number of vertical offsets to cycle through for label staggering.
    annotation_y : float
        Base y position for annotations (paper coordinates, >1 = above plot).
    """
    import datetime as _dt

    if event_types is None:
        event_types = DEFAULT_EVENT_TYPES

    if not event_types and not custom_events:
        return

    # Auto-detect date range from figure data if not provided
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
        import datetime as _dt2
        start_date = _dt2.date.today() - _dt2.timedelta(days=730)
    if end_date is None:
        import datetime as _dt3
        end_date = _dt3.date.today() + _dt3.timedelta(days=365)

    try:
        from src.core.economic_calendar import get_events
        events = get_events(
            start=start_date,
            end=end_date,
            types=event_types if event_types else None,
            include_custom=custom_events,
            try_bloomberg=False,  # Sync call — keep fast
        )
    except Exception as exc:
        logger.warning(f"add_event_labels: could not fetch events: {exc}")
        return

    if not events:
        return

    # Stagger annotation y positions to reduce overlap when events cluster
    stagger_offsets = [annotation_y + 0.04 * i for i in range(stagger_levels)]

    for idx, ev in enumerate(events):
        ev_dt_str = ev.dt.strftime("%Y-%m-%d %H:%M")
        stagger_y = stagger_offsets[idx % stagger_levels]
        rgba_line = _hex_to_rgba(ev.color, opacity)
        rgba_text = _hex_to_rgba(ev.color, min(opacity + 0.2, 1.0))

        # Vertical dashed line
        fig.add_vline(
            x=ev_dt_str,
            line=dict(color=rgba_line, width=line_width, dash="dot"),
            annotation=None,
        )

        # Floating text flag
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


def event_label_controls(
    key_prefix: str = "evlbl",
    default_types=None,
    label: str = "📅 Event Markers",
    collapsed: bool = True,
) -> tuple[bool, list[str], list[dict]]:
    """
    Streamlit widget block for event label configuration.

    Returns
    -------
    (show_events, selected_types, custom_events)
        show_events   : bool  — master toggle
        selected_types: list  — e.g. ["FOMC","NFP"]
        custom_events : list  — user-defined [{date, label, color}]

    Usage
    -----
        show, types, custom = event_label_controls("fxvol")
        if show:
            add_event_labels(fig, event_types=types, custom_events=custom)
    """
    if default_types is None:
        default_types = DEFAULT_EVENT_TYPES

    with st.expander(label, expanded=not collapsed):
        show = st.checkbox(
            "Show event markers on charts",
            value=True,
            key=f"{key_prefix}_show",
        )
        if show:
            selected = st.multiselect(
                "Event types",
                options=ALL_EVENT_TYPES,
                default=[t for t in default_types if t in ALL_EVENT_TYPES],
                format_func=lambda t: f"{_EVENT_EMOJI.get(t, '')} {t}",
                key=f"{key_prefix}_types",
            )
            with st.expander("➕ Add custom event", expanded=False):
                c1, c2, c3 = st.columns([2, 2, 1])
                custom_date = c1.text_input("Date (YYYY-MM-DD)", key=f"{key_prefix}_cdate")
                custom_label = c2.text_input("Label", key=f"{key_prefix}_clabel")
                custom_color = c3.color_picker("Color", value="#ffffff", key=f"{key_prefix}_ccolor")
                custom_events = []
                if custom_date and custom_label:
                    custom_events = [{"date": custom_date, "label": custom_label, "color": custom_color}]
            return show, selected, custom_events
    return False, [], []

# ---------------------------------------------------------------------------
# UI Formatting & Token Sanitation Helpers
# ---------------------------------------------------------------------------

def sanitize_metric_value(val: Any, na_rep: str = "—", is_pct: bool = False, is_bps: bool = False, decimal_places: int = 2) -> str:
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
        else:
            out[col] = out[col].astype(str).replace({"nan": na_rep, "None": na_rep, "null": na_rep, "None%": na_rep})
    return out
