# -*- coding: utf-8 -*-
"""
Shared utilities, database helper functions, and styling functions for Pikachu Dashboard.
"""

from __future__ import annotations

import re
import streamlit as st
import pandas as pd
import numpy as np
from sqlalchemy import create_engine, text, inspect
from typing import List, Dict, Any, Optional

# Constants
DATABASES = ['pikachu_v2', 'minute_data']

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
    """Get list of all databases on the server."""
    try:
        engine = get_engine('', 'maria')
        with engine.connect() as conn:
            result = conn.execute(text("SHOW DATABASES"))
            dbs = [row[0] for row in result]
        return [db for db in dbs if db not in ['information_schema', 'mysql', 'performance_schema', 'sys']]
    except Exception:
        return DATABASES

@st.cache_data(ttl=60)
def get_tables(db_name: str) -> List[str]:
    """Get list of tables in the selected database."""
    try:
        engine = get_engine(db_name)
        inspector = inspect(engine)
        tables = inspector.get_table_names()
        tables = [t for t in tables if not t.endswith('_1')]
        return tables
    except Exception:
        return []

@st.cache_data(ttl=60)
def get_table_data(db_name: str, table_name: str, limit: int = 1000, offset: int = 0, last_seen_date: str = None) -> pd.DataFrame:
    """Get data from a specific table. Uses Keyset Pagination if last_seen_date is provided."""
    try:
        engine = get_engine(db_name)
        safe_table = _validate_table(table_name)
        if last_seen_date:
            dc = _date_col(safe_table)
            query = text(f"SELECT * FROM `{safe_table}` WHERE `{dc}` < :last_seen ORDER BY `{dc}` DESC LIMIT :limit")
            params = {"limit": limit, "last_seen": last_seen_date}
        else:
            query = text(f"SELECT * FROM `{safe_table}` LIMIT :limit OFFSET :offset")
            params = {"limit": limit, "offset": offset}
            
        with engine.connect() as conn:
            res = conn.execute(query, params)
            df = pd.DataFrame(res.fetchall(), columns=res.keys())
        return df
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=60)
def get_table_info(db_name: str, table_name: str) -> pd.DataFrame:
    """Get table column information."""
    try:
        engine = get_engine(db_name)
        safe_table = _validate_table(table_name)
        query = text(f"SHOW COLUMNS FROM `{safe_table}`")
        with engine.connect() as conn:
            res = conn.execute(query)
            df = pd.DataFrame(res.fetchall(), columns=res.keys())
        return df
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=60)
def get_table_row_count(db_name: str, table_name: str) -> int:
    """Get total row count for a table."""
    try:
        engine = get_engine(db_name)
        safe_table = _validate_table(table_name)
        query = text(f"SELECT COUNT(*) as cnt FROM `{safe_table}`")
        with engine.connect() as conn:
            cnt = conn.execute(query).scalar()
        return int(cnt) if cnt else 0
    except Exception:
        return 0

@st.cache_data(ttl=600)
def load_data_from_db(db_name: str, table_name: str, limit: int = 2000) -> pd.DataFrame:
    """Load data from database table with optimized query."""
    try:
        engine = get_engine(db_name)
        safe_table = _validate_table(table_name)
        dc = _date_col(safe_table)
        query = text(f"SELECT * FROM `{safe_table}` ORDER BY `{dc}` DESC LIMIT :limit")
        with engine.connect() as conn:
            res = conn.execute(query, {"limit": limit})
            df = pd.DataFrame(res.fetchall(), columns=res.keys())

        if not df.empty and dc in df.columns:
            df[dc] = pd.to_datetime(df[dc], errors='coerce')
            df = df.set_index(dc)
            df = df.sort_index()
            df = df[df.index.notna()]

        return df
    except Exception as e:
        st.error(f"Error loading from database: {e}")
        return pd.DataFrame()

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

# Universe & Custom Variables Helpers
UNIVERSE_FILE = r"u:\PythonN\json\universes.json"
CUSTOM_VAR_FILE = r"u:\PythonN\json\custom_variables.json"
import os
import json

TRANSFORM_OPTIONS = [
    "Z-Score", "Pct Change", "Log Returns", "Momentum",
    "Rolling Sharpe", "Drawdown", "RSI", "MA Crossover Signal",
    "Mean Reversion Signal", "Percentile Rank", "Cumulative Return",
    "Min-Max Normalization", "Log Transform", "Standardize",
    "Winsorize", "Forward Returns"
]

def _load_universes():
    try:
        with open(UNIVERSE_FILE, "r") as f:
            return json.load(f)
    except Exception:
        try:
            fallback_path = r"u:\PythonN\config\data\universes.json"
            with open(fallback_path, "r") as f:
                data = json.load(f)
            try:
                os.makedirs(os.path.dirname(UNIVERSE_FILE), exist_ok=True)
                with open(UNIVERSE_FILE, "w") as f:
                    json.dump(data, f, indent=2)
            except Exception:
                pass
            return data
        except Exception:
            return {"Custom": []}

def _save_universes(data):
    with open(UNIVERSE_FILE, "w") as f:
        json.dump(data, f, indent=2)

def _load_custom_vars():
    try:
        with open(CUSTOM_VAR_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return {}

def _save_custom_var(name, meta):
    data = _load_custom_vars()
    data[name] = meta
    with open(CUSTOM_VAR_FILE, "w") as f:
        json.dump(data, f, indent=2)

def _apply_transform(series: pd.Series, transform: str, params: dict) -> pd.Series:
    p = params.get("period", 30)
    if transform == "Z-Score":
        return ((series - series.rolling(p).mean()) / series.rolling(p).std()).round(4)
    elif transform == "Pct Change":
        return series.pct_change(params.get("period", 1)).round(4)
    elif transform == "Log Returns":
        return np.log(series / series.shift(1)).round(4)
    elif transform == "Momentum":
        return (series.rolling(params.get("long", 30)).mean() - series.rolling(params.get("short", 10)).mean()).round(4)
    elif transform == "Rolling Sharpe":
        ret = series.pct_change()
        return (ret.rolling(p).mean() / ret.rolling(p).std()).round(4)
    elif transform == "Drawdown":
        return ((series - series.expanding().max()) / series.expanding().max() * 100).round(4)
    elif transform == "RSI":
        delta = series.diff()
        gain = delta.where(delta > 0, 0).rolling(p).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(p).mean()
        rs = gain / loss
        return (100 - (100 / (1 + rs))).round(2)
    elif transform == "MA Crossover Signal":
        sma = series.rolling(params.get("short", 10)).mean()
        lma = series.rolling(params.get("long", 30)).mean()
        return pd.Series(np.where(sma > lma, 1, np.where(sma < lma, -1, 0)), index=series.index)
    elif transform == "Mean Reversion Signal":
        z = ((series - series.rolling(p).mean()) / series.rolling(p).std())
        return pd.Series(np.where(z < -2, 1, np.where(z > 2, -1, 0)), index=series.index)
    elif transform == "Percentile Rank":
        return series.rolling(p).apply(lambda x: pd.Series(x).rank(pct=True).iloc[-1] * 100, raw=False).round(2)
    elif transform == "Cumulative Return":
        return ((1 + series.pct_change()).cumprod() - 1).round(4)
    elif transform == "Min-Max Normalization":
        mn = series.rolling(p).min(); mx = series.rolling(p).max()
        return ((series - mn) / (mx - mn)).round(4)
    elif transform == "Log Transform":
        return np.log(series).round(4)
    elif transform == "Standardize":
        return ((series - series.rolling(p).mean()) / series.rolling(p).std()).round(4)
    elif transform == "Winsorize":
        lo, hi = params.get("lower", 0.01), params.get("upper", 0.99)
        return series.clip(series.quantile(lo), series.quantile(hi)).round(4)
    elif transform == "Forward Returns":
        return series.pct_change(params.get("fwd", 5)).shift(-params.get("fwd", 5)).round(4)
    return series

def _get_close_from_df(df: pd.DataFrame) -> pd.Series:
    for col in ["close_price", "close", "Close", "CLOSE"]:
        if col in df.columns:
            return df[col]
    return df.iloc[:, 0]

