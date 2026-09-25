# -*- coding: utf-8 -*-
"""
Shared utilities, database helper functions, and styling functions for Pikachu Dashboard.
"""

from __future__ import annotations

import re
import os
import pandas as pd
import numpy as np
from src.data import dao
from typing import List, Dict, Any, Optional

# Mocking streamlit to allow Dash usage
class MockStreamlit:
    def __getattr__(self, name):
        return lambda *args, **kwargs: None
    def cache_data(self, *args, **kwargs):
        return lambda f: f
    @property
    def session_state(self):
        class SessionState:
            def __init__(self):
                self.db_cache = {}
                self.tables_cache = None
        return SessionState()

# st = MockStreamlit() 
# Commented out: The original code relies on `import streamlit as st`
# I will instead provide a minimal shim that is only used if called.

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

# Remaining shim functions...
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
    return out


def apply_plotly_theme(fig):
    """Apply a premium dark terminal theme to Plotly figures."""
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, -apple-system, sans-serif", size=11, color="#8b949e"),
        margin=dict(l=40, r=20, t=40, b=40),
        xaxis=dict(gridcolor="#1c2333", zerolinecolor="#1c2333"),
        yaxis=dict(gridcolor="#1c2333", zerolinecolor="#1c2333"),
        colorway=["#4361ee", "#00d4ff", "#00f5d4", "#ff6b6b", "#ffbe0b"]
    )
    return fig


# ---------------------------------------------------------------------------
# Universe & Custom Variables Helpers (backward-compatible shims)
# ---------------------------------------------------------------------------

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

