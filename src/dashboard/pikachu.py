# -*- coding: utf-8 -*-
"""
Pikachu Dashboard - Combined Database Viewer, Worksheet Dashboard, Data Prep & Analysis
Allows switching between different functionality tabs

Usage:
    streamlit run pikachu.py
"""

from __future__ import annotations

import logging
import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import copy
import json
import ast
from datetime import datetime, timedelta, date
from typing import Optional, Dict, List, Any, Tuple, Callable
from scenario_engine import ScenarioShock, TradeIdea
from scenario_optimizer import rank_trades
from ir_curves import (
    CurveSet, DataSource, Currency,
    build_all_curves, get_interest_rate_differential
)

logger = logging.getLogger(__name__)


# Set page config
st.set_page_config(
    page_title="Pikachu Dashboard",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ============================================================================
# Import Required Modules
# ============================================================================

# Database connection
from sqlalchemy import create_engine, text, inspect
import sys
import os
sys.path.append('U:/PythonN')
os.chdir('U:/pythonN')
from cfg_base import sql_string, sql_maria, sql_fast, MINIMAX_API_KEY, MINIMAX_BASE_URL, MINIMAX_MODEL
from s_sql import sql_tbl

# Data Prep & Analysis
from s_data_prep import s_data_prep as sdp
from s_data_analysis import s_data_analysis as sda
import s_data_plot

# Worksheet class
try:
    from c_ws import c_ws
    HAS_CWS = True
except ImportError:
    HAS_CWS = False

# RiskV Pre-Trade Analytics
try:
    from rv_analyzer import RVAnalyzer, get_rv_analyzer
    from riskv_db import init_db as init_riskv_db
    HAS_RISKV = True
except ImportError as e:
    HAS_RISKV = False
    print(f"[pikachu] RiskV not available: {e}")

# CFTC Positioning Engine
try:
    from positioning_engine import PositioningEngine, get_positioning_engine
    HAS_POSITIONING = True
except ImportError as e:
    HAS_POSITIONING = False
    print(f"[pikachu] Positioning engine not available: {e}")

# Event Playbook
try:
    from event_playbook import EventPlaybook, get_event_playbook, list_available_events, list_available_assets, EVENT_CATALOG, DEFAULT_REACTION_ASSETS
    HAS_PLAYBOOK = True
except ImportError as e:
    HAS_PLAYBOOK = False
    print(f"[pikachu] Event Playbook not available: {e}")

# Pre-Trade UI Tabs (Positioning + Event Playbook)
try:
    from pikachu_pretrade_tabs import render_positioning_tab, render_event_playbook_tab
except ImportError as e:
    print(f"[pikachu] Pre-trade tabs not available: {e}")
    def render_positioning_tab():
        st.warning("Positioning tab not available. Check pikachu_pretrade_tabs.py")
    def render_event_playbook_tab():
        st.warning("Event Playbook tab not available. Check pikachu_pretrade_tabs.py")

# Macro Monitor Board
try:
    from src.dashboard.macro_monitor_tab import render_macro_monitor_tab
except ImportError as e:
    print(f"[pikachu] Macro Monitor tab not available: {e}")
    def render_macro_monitor_tab():
        st.warning("Macro Monitor tab not available. Check src/dashboard/macro_monitor_tab.py")

# Session state for caching data across tab switches (much faster than reloading)
if 'db_cache' not in st.session_state:
    st.session_state.db_cache = {}
if 'tables_cache' not in st.session_state:
    st.session_state.tables_cache = None

@st.cache_data(ttl=600)
def load_data_from_db(db_name: str, table_name: str, limit: int = 2000) -> pd.DataFrame:
    """Load data from database table with optimized query."""
    try:
        engine = create_engine(
            f"{sql_maria}{db_name}",
            echo=False,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10
        )

        query = f"SELECT * FROM `{table_name}` ORDER BY datetime DESC LIMIT {limit}"
        df = pd.read_sql(query, engine)
        engine.dispose()

        if not df.empty and 'datetime' in df.columns:
            df['datetime'] = pd.to_datetime(df['datetime'], errors='coerce')
            df = df.set_index('datetime')
            df = df.sort_index()
            df = df[df.index.notna()]

        return df
    except Exception as e:
        st.error(f"Error loading from database: {e}")
        return pd.DataFrame()

def get_cached_tables():
    """Get tables with session state caching."""
    if st.session_state.tables_cache is not None:
        return st.session_state.tables_cache
    
    tables_dict = {}
    for db in ['daily_data', 'minute_data']:
        try:
            engine = create_engine(
                f"{sql_maria}{db}", 
                echo=False,
                pool_pre_ping=True
            )
            inspector = inspect(engine)
            tables = inspector.get_table_names()
            tables = [t for t in tables if not t.endswith('_1')]
            tables_dict[db] = sorted(tables)
            engine.dispose()
        except Exception:
            tables_dict[db] = []
    
    st.session_state.tables_cache = tables_dict
    return tables_dict

# Keep old function for backward compatibility
@st.cache_data(ttl=600)
def get_available_tables():
    """Get all available tables from all databases (cached)."""
    return get_cached_tables()

def get_data_from_cache(db_name, table_name):
    """Get data from session state cache."""
    key = f"{db_name}_{table_name}"
    if key in st.session_state.db_cache:
        return st.session_state.db_cache[key]
    return None

def set_data_to_cache(db_name, table_name, df):
    """Store data in session state cache."""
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

# ============================================================================
# Database Functions (from DBapp)
# ============================================================================

DATABASES = ['daily_data', 'minute_data']

@st.cache_resource
def get_engine(db_name: str, conn_type: str = 'maria'):
    """Create and return database engine."""
    if conn_type == 'maria':
        conn_str = f"{sql_maria}{db_name}"
    elif conn_type == 'string':
        conn_str = f"{sql_string}{db_name}"
    else:
        conn_str = f"{sql_fast}{db_name}"
    return create_engine(conn_str, echo=False)

@st.cache_data(ttl=120)
def get_databases() -> List[str]:
    """Get list of all databases on the server."""
    try:
        engine = get_engine('', 'maria')
        with engine.connect() as conn:
            result = conn.execute(text("SHOW DATABASES"))
            dbs = [row[0] for row in result]
        engine.dispose()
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
        engine.dispose()
        return tables
    except Exception:
        return []

@st.cache_data(ttl=60)
def get_table_data(db_name: str, table_name: str, limit: int = 1000, offset: int = 0) -> pd.DataFrame:
    """Get data from a specific table."""
    try:
        engine = get_engine(db_name)
        query = f"SELECT * FROM `{table_name}` LIMIT {limit} OFFSET {offset}"
        df = pd.read_sql(query, engine)
        engine.dispose()
        return df
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=60)
def get_table_info(db_name: str, table_name: str) -> pd.DataFrame:
    """Get table column information."""
    try:
        engine = get_engine(db_name)
        query = f"SHOW COLUMNS FROM `{table_name}`"
        df = pd.read_sql(query, engine)
        engine.dispose()
        return df
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=60)
def get_table_row_count(db_name: str, table_name: str) -> int:
    """Get total row count for a table."""
    try:
        engine = get_engine(db_name)
        query = f"SELECT COUNT(*) as cnt FROM `{table_name}`"
        result = pd.read_sql(query, engine)
        engine.dispose()
        return result['cnt'].iloc[0] if not result.empty else 0
    except Exception:
        return 0


# ============================================================================
# Tab 1: Database Viewer/Editor
# ============================================================================

def render_database_tab() -> None:
    """Render the Database Viewer/Editor tab."""
    st.markdown('<p class="pika-section">🗄️ Database Viewer</p>', unsafe_allow_html=True)

    # ── Step 1: Show selectors immediately (no DB blocking) ──
    available_dbs = get_databases()
    selected_db = st.selectbox("Database", available_dbs, key="db_select")

    tables = get_tables(selected_db)
    if not tables:
        st.warning("No tables found")
        return
    selected_table = st.selectbox("Table", tables, key="table_select")

    # Cache key based on current selection
    _cache_key = f"db_{selected_db}_{selected_table}"

    # ── Step 2: "Load Data" button defers all slow DB calls ──
    col_btn, col_reset = st.columns([1, 4])
    with col_btn:
        load_clicked = st.button("▶ Load Data", key="db_load_btn")
    with col_reset:
        reset_label = f"Reset: {selected_db}.{selected_table}" if selected_table else "Reset"
        if st.button(f"🔄 Reset {selected_table}", key="db_reset_btn"):
            for k in list(st.session_state.keys()):
                if k.startswith("db_") or k in ["rows_pp", "db_page"]:
                    st.session_state.pop(k, None)
            st.rerun()

    if not load_clicked and _cache_key not in st.session_state:
        st.info("👆 Select a database and table above, then click **Load Data** to fetch results.")
        return

    # ── Step 3: Load data on demand (cached in session state) ──
    if _cache_key not in st.session_state:
        with st.spinner(f"Fetching {selected_table} (first load — may take a moment)..."):
            row_count = get_table_row_count(selected_db, selected_table)
            table_info = get_table_info(selected_db, selected_table)
            # Store in session state keyed by current selection
            st.session_state[_cache_key] = {
                "row_count": row_count,
                "table_info": table_info,
            }
            st.session_state.db_page = 1
            st.session_state.db_rows_pp = 100

    stored = st.session_state[_cache_key]
    row_count = stored["row_count"]
    table_info = stored["table_info"]

    # Display metrics
    col1, col2 = st.columns(2)
    with col1:
        st.metric("Total Rows", f"{row_count:,}")
    with col2:
        st.metric("Columns", len(table_info) if not table_info.empty else 0)

    rows_per_page = st.select_slider("Rows per page", options=[10, 25, 50, 100, 250],
                                     value=st.session_state.get("db_rows_pp", 100),
                                     key="db_rows_pp")
    total_pages = max(1, (row_count - 1) // rows_per_page + 1)

    if "db_page" not in st.session_state:
        st.session_state.db_page = 1

    current_page = st.session_state.db_page

    # ── Page navigation row (buttons only) ──────────────────────
    nav_col1, nav_col2, nav_col3, nav_col4 = st.columns([1, 1, 1, 1])
    with nav_col1:
        st.button("⏮ First", key="db_pg_first",
                  disabled=(current_page <= 1),
                  on_click=lambda: st.session_state.update(db_page=1))
    with nav_col2:
        st.button("◀ Prev", key="db_pg_prev",
                  disabled=(current_page <= 1),
                  on_click=lambda: st.session_state.update(db_page=current_page - 1))
    with nav_col3:
        st.button("Next ▶", key="db_pg_next",
                  disabled=(current_page >= total_pages),
                  on_click=lambda: st.session_state.update(db_page=current_page + 1))
    with nav_col4:
        st.button("Last ⏭", key="db_pg_last",
                  disabled=(current_page >= total_pages),
                  on_click=lambda: st.session_state.update(db_page=total_pages))

    st.caption(f"Page {current_page:,} of {total_pages:,}  ·  "
                f"Rows {((current_page-1)*rows_per_page)+1:,}–{min(current_page*rows_per_page, row_count):,} of {row_count:,}")

    offset = (current_page - 1) * rows_per_page

    df = get_table_data(selected_db, selected_table, limit=rows_per_page, offset=offset)

    if not df.empty:
        st.dataframe(df, use_container_width=True, height=400)

        with st.expander("ℹ️ Table Structure"):
            if not table_info.empty:
                st.dataframe(table_info, use_container_width=True)


# ============================================================================
# Tab 2: c_ws Dashboard (from existing dashboard_app)
# ============================================================================

def render_worksheet_tab():
    """Render the c_ws Worksheet Dashboard tab."""
    st.title("📋 Worksheet Dashboard")
    
    # Option to load from database or Bloomberg
    data_source = st.radio("Data Source", ["Database (Fast)", "Bloomberg (Slow)"], key="ws_source")
    
    if data_source == "Database (Fast)":
        # Load from database
        with st.expander("📂 Select Data from Database", expanded=True):
            tables_dict = get_cached_tables()
            
            col_ws1, col_ws2 = st.columns(2)
            with col_ws1:
                selected_db = st.selectbox("Database", list(tables_dict.keys()), key="ws_db")
            with col_ws2:
                tables = tables_dict.get(selected_db, [])
                selected_table = st.selectbox("Table", tables, key="ws_table") if tables else st.warning("No tables")
            
            if tables and selected_table:
                limit = st.number_input("Rows to load", 100, 10000, 2000, key="ws_limit")
                
                with st.spinner(f"Loading {selected_table}..."):
                    df = load_data_from_db(selected_db, selected_table, limit)
                
                if not df.empty:
                    st.success(f"Loaded {len(df)} rows")
                    st.dataframe(df.head(20), use_container_width=True, height=300)
                    
                    # Chart
                    st.subheader("📈 Chart")
                    if 'close_price' in df.columns:
                        fig = go.Figure()
                        fig.add_trace(go.Scatter(
                            x=df.index,
                            y=df['close_price'],
                            mode='lines',
                            name='close_price'
                        ))
                        fig.update_layout(
                            title=f"{selected_table} - Price Chart",
                            xaxis_title="Date",
                            yaxis_title="Price",
                            template="plotly_white",
                            paper_bgcolor="rgba(0,0,0,0)",
                            plot_bgcolor="rgba(0,0,0,0)"
                        )
                        st.plotly_chart(fig, use_container_width=True)
    else:
        # Bloomberg (original slow method)
        if not HAS_CWS:
            st.warning("c_ws module not available")
            return
        
        # Session state
        if 'ws_initialized' not in st.session_state:
            st.session_state.selected_worksheet = "China_macro"
            st.session_state.selected_ticker = None
            st.session_state.chart_tickers = []
            st.session_state.ws_initialized = True
        
        # Worksheet names
        worksheet_names = [
            "China_macro", "china_Cross_border_etf", "chinanat_team",
            "robotics stocks", "Taiwan lifer", "hks", "USA",
            "bond_futures", "onvol", "cpi_last6"
        ]
        
        selected_worksheet = st.selectbox("Select Worksheet", worksheet_names, 
                                           index=worksheet_names.index(st.session_state.selected_worksheet),
                                           key="ws_selector")
        st.session_state.selected_worksheet = selected_worksheet
        
        # Date range
        days_option = st.select_slider("Timeseries Period", options=[30, 60, 90, 180, 365, 730],
                                        value=365, format_func=lambda x: f"{x} days")
        
        # Load worksheet
        try:
            ws = c_ws(selected_worksheet)
            
            # Configure tickers
            if selected_worksheet == "China_macro":
                ws.tickers = ["CNH Curncy","CNH+12M Curncy",".SCSBA Index","CNRR007 Index",
                              "HI1 Index","FCCNYFIX Index","CNYMUSD Index",".CHGOLD Index"]
            # Add other configs as needed...
            
            with st.spinner("Loading worksheet... (this may take a while)"):
                ws.ref()
                ws.res()
            
            if ws.ressheet is not None:
                st.dataframe(ws.ressheet, use_container_width=True, height=300)
                
                # Simple chart
                st.subheader("📈 Timeseries Chart")
                
                # Ticker input
                ticker_input = st.text_input("Enter ticker for chart (e.g., CNH Curncy)")
                
                if ticker_input:
                    try:
                        from c_vari import c_vari
                        var = c_vari(ticker_input, days1=days_option)
                        var.ref()
                        
                        if var.df_raw is not None:
                            fig = go.Figure()
                            fig.add_trace(go.Scatter(
                                x=var.df_raw.index,
                                y=var.df_raw['close'] if 'close' in var.df_raw.columns else var.df_raw.iloc[:, 0],
                                mode='lines',
                                name=ticker_input
                            ))
                            fig.update_layout(
                                title=f"{ticker_input} - {days_option} days",
                                xaxis_title="Date",
                                yaxis_title="Price",
                                template="plotly_white",
                                paper_bgcolor="rgba(0,0,0,0)",
                                plot_bgcolor="rgba(0,0,0,0)"
                            )
                            st.plotly_chart(fig, use_container_width=True)
                    except Exception as e:
                        st.error(f"Error loading ticker: {e}")
        except Exception as e:
            st.error(f"Error loading worksheet: {e}")


# ============================================================================
# Tab 3: Data Prep — Variable Workshop
# ============================================================================

UNIVERSE_FILE = r"u:\PythonN\json\universes.json"
CUSTOM_VAR_FILE = r"u:\PythonN\json\custom_variables.json"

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

def render_data_prep_tab():
    """3-Stage Variable Workshop: Universe Manager → Chart Explorer → Transform & Save."""
    import json

    # ── stage tabs ──
    stage_labels = ["📚 Universe Manager", "📈 Chart Explorer", "⚗️ Transform & Save"]
    s1, s2, s3 = st.tabs(stage_labels)

    # =========================================================
    # STAGE 1 — Universe Manager
    # =========================================================
    with s1:
        universes = _load_universes()
        custom_vars = _load_custom_vars()

        col_sel, col_edit = st.columns([1, 2])

        with col_sel:
            st.subheader("Universes")
            uni_names = list(universes.keys())
            selected_uni = st.selectbox("Select Universe", uni_names, key="uni_sel")

            st.markdown("**Create new universe**")
            new_name = st.text_input("Name", key="new_uni_name", placeholder="e.g. EM FX")
            if st.button("＋ Create", key="create_uni"):
                if new_name and new_name not in universes:
                    universes[new_name] = []
                    _save_universes(universes)
                    st.success(f"Created '{new_name}'")
                    st.rerun()

            if selected_uni and selected_uni != "Custom":
                if st.button("🗑️ Delete universe", key="del_uni"):
                    del universes[selected_uni]
                    _save_universes(universes)
                    st.rerun()

        with col_edit:
            if selected_uni:
                tickers = universes.get(selected_uni, [])
                # Merge in custom variable names as available pseudo-tickers
                all_available = tickers + [f"[custom] {k}" for k in custom_vars.keys()]

                st.subheader(f"Tickers in '{selected_uni}'")

                # Show current tickers with remove buttons
                if tickers:
                    for i, t in enumerate(tickers):
                        c1, c2 = st.columns([5, 1])
                        c1.text(t)
                        if c2.button("✕", key=f"rm_tk_{i}_{selected_uni}"):
                            universes[selected_uni].remove(t)
                            _save_universes(universes)
                            st.rerun()
                else:
                    st.caption("No tickers yet.")

                # Add ticker
                st.markdown("**Add ticker**")
                ac1, ac2 = st.columns([3, 1])
                with ac1:
                    new_tk = st.text_input("Bloomberg ticker", key="new_ticker_input", placeholder="e.g. USDJPY Curncy")
                with ac2:
                    st.markdown("<br>", unsafe_allow_html=True)
                    if st.button("Add", key="add_ticker_btn"):
                        if new_tk and new_tk not in universes[selected_uni]:
                            universes[selected_uni].append(new_tk.strip())
                            _save_universes(universes)
                            st.rerun()

                # Show last price snapshot
                if tickers:
                    st.markdown("---")
                    st.markdown("**Quick Snapshot**")
                    snap_rows = []
                    for t in tickers:
                        try:
                            from s_data_load import s_data_load as sdl
                            import datetime as _dt
                            df_snap = sdl.load_sql(t, _dt.datetime.now() - _dt.timedelta(days=5), _dt.datetime.now(), 'D')
                            if df_snap is not None and not df_snap.empty:
                                close = _get_close_from_df(df_snap)
                                if not close.empty:
                                    last = close.iloc[-1]
                                    chg = (close.iloc[-1] / close.iloc[-2] - 1) * 100 if len(close) > 1 else 0
                                    snap_rows.append({"Ticker": t, "Last": round(last, 4), "1d Chg %": round(chg, 3), "Source": "SQL"})
                                else:
                                    snap_rows.append({"Ticker": t, "Last": "—", "1d Chg %": "—", "Source": "SQL (Empty)"})
                            else:
                                snap_rows.append({"Ticker": t, "Last": "—", "1d Chg %": "—", "Source": "BBG"})
                        except Exception:
                            snap_rows.append({"Ticker": t, "Last": "—", "1d Chg %": "—", "Source": "—"})
                    st.dataframe(pd.DataFrame(snap_rows), use_container_width=True, hide_index=True)

        # ── Diagnostics expander ─────────────────────────────────
        with st.expander("🧪 Run Diagnostics", expanded=False):
            import time as _time
            results = []

            # 1. DB connectivity
            t0 = _time.time()
            try:
                tdict = get_cached_tables()
                elapsed = _time.time() - t0
                dbs_found = list(tdict.keys())
                results.append({"Test": "DB Connectivity", "Status": "PASS",
                                "Detail": f"{len(dbs_found)} DB(s) found ({', '.join(dbs_found)})",
                                "Time (ms)": round(elapsed * 1000, 1)})
            except Exception as ex:
                results.append({"Test": "DB Connectivity", "Status": "FAIL",
                                "Detail": str(ex)[:80], "Time (ms)": 0})

            # 2. Sample data generation
            sample_df = pd.DataFrame()
            t0 = _time.time()
            try:
                dates = pd.date_range(start="2023-01-01", end="2024-12-31", freq="D")
                np.random.seed(42)
                prices = 100 * np.cumprod(1 + np.random.randn(len(dates)) * 0.02)
                sample_df = pd.DataFrame({
                    "close_price": prices,
                    "open_price": prices * 0.99,
                    "high_price": prices * 1.02,
                    "low_price": prices * 0.98,
                }, index=dates)
                sample_df.index.name = "datetime"
                elapsed = _time.time() - t0
                results.append({"Test": "Sample Data Gen", "Status": "PASS",
                                "Detail": f"{sample_df.shape[0]} rows × {sample_df.shape[1]} cols",
                                "Time (ms)": round(elapsed * 1000, 1)})
            except Exception as ex:
                results.append({"Test": "Sample Data Gen", "Status": "FAIL",
                                "Detail": str(ex)[:80], "Time (ms)": 0})

            # 3. Transform: Z-Score
            t0 = _time.time()
            try:
                close_series = sample_df["close_price"]
                zscore_res = _apply_transform(close_series, "Z-Score", {"period": 30})
                elapsed = _time.time() - t0
                valid_pct = round(zscore_res.notna().mean() * 100, 1)
                results.append({"Test": "Transform: Z-Score", "Status": "PASS",
                                "Detail": f"{valid_pct}% valid values", "Time (ms)": round(elapsed * 1000, 1)})
            except Exception as ex:
                results.append({"Test": "Transform: Z-Score", "Status": "FAIL",
                                "Detail": str(ex)[:80], "Time (ms)": 0})

            # 4. Transform: RSI
            t0 = _time.time()
            try:
                rsi_res = _apply_transform(close_series, "RSI", {"period": 14})
                elapsed = _time.time() - t0
                valid_pct = round(rsi_res.notna().mean() * 100, 1)
                results.append({"Test": "Transform: RSI", "Status": "PASS",
                                "Detail": f"{valid_pct}% valid values", "Time (ms)": round(elapsed * 1000, 1)})
            except Exception as ex:
                results.append({"Test": "Transform: RSI", "Status": "FAIL",
                                "Detail": str(ex)[:80], "Time (ms)": 0})

            # 5. Transform: Momentum
            t0 = _time.time()
            try:
                mom_res = _apply_transform(close_series, "Momentum", {"short": 10, "long": 30})
                elapsed = _time.time() - t0
                valid_pct = round(mom_res.notna().mean() * 100, 1)
                results.append({"Test": "Transform: Momentum", "Status": "PASS",
                                "Detail": f"{valid_pct}% valid values", "Time (ms)": round(elapsed * 1000, 1)})
            except Exception as ex:
                results.append({"Test": "Transform: Momentum", "Status": "FAIL",
                                "Detail": str(ex)[:80], "Time (ms)": 0})

            # 6. Transform: Drawdown
            t0 = _time.time()
            try:
                dd_res = _apply_transform(close_series, "Drawdown", {"period": 30})
                elapsed = _time.time() - t0
                valid_pct = round(dd_res.notna().mean() * 100, 1)
                results.append({"Test": "Transform: Drawdown", "Status": "PASS",
                                "Detail": f"{valid_pct}% valid values", "Time (ms)": round(elapsed * 1000, 1)})
            except Exception as ex:
                results.append({"Test": "Transform: Drawdown", "Status": "FAIL",
                                "Detail": str(ex)[:80], "Time (ms)": 0})

            # 7. _get_close_from_df helper
            t0 = _time.time()
            try:
                close_out = _get_close_from_df(sample_df)
                elapsed = _time.time() - t0
                results.append({"Test": "_get_close_from_df", "Status": "PASS",
                                "Detail": f"returned {close_out.name}", "Time (ms)": round(elapsed * 1000, 1)})
            except Exception as ex:
                results.append({"Test": "_get_close_from_df", "Status": "FAIL",
                                "Detail": str(ex)[:80], "Time (ms)": 0})

            # Summary metrics
            n_pass = sum(1 for r in results if r["Status"] == "PASS")
            n_fail = sum(1 for r in results if r["Status"] == "FAIL")
            total_ms = sum(r["Time (ms)"] for r in results)

            sm_col1, sm_col2, sm_col3, sm_col4 = st.columns(4)
            sm_col1.metric("Total Tests", len(results))
            sm_col2.metric("Passed", n_pass)
            sm_col3.metric("Failed", n_fail)
            sm_col4.metric("Total Time", f"{total_ms:.0f} ms")

            # Results table with colored badges
            def badge_html(status):
                if status == "PASS":
                    return '<span class="badge badge-pass">PASS</span>'
                if status == "FAIL":
                    return '<span class="badge badge-fail">FAIL</span>'
                return f'<span class="badge badge-warn">{status}</span>'

            rows_html = ""
            for r in results:
                rows_html += (
                    f"<tr>"
                    f"<td style='color:#c9d1d9'>{r['Test']}</td>"
                    f"<td style='text-align:center'>{badge_html(r['Status'])}</td>"
                    f"<td style='color:#8b949e;font-size:0.82rem'>{r['Detail']}</td>"
                    f"<td style='color:#58a6ff;text-align:right'>{r['Time (ms)']}</td>"
                    f"</tr>"
                )

            st.markdown(
                f"""
                <table style='width:100%;border-collapse:collapse;font-size:0.875rem'>
                    <thead>
                        <tr style='border-bottom:1px solid #30363d'>
                            <th style='color:#8b949e;text-align:left;padding:4px 8px'>Test</th>
                            <th style='color:#8b949e;text-align:center;padding:4px 8px'>Status</th>
                            <th style='color:#8b949e;text-align:left;padding:4px 8px'>Detail</th>
                            <th style='color:#8b949e;text-align:right;padding:4px 8px'>Time</th>
                        </tr>
                    </thead>
                    <tbody>{rows_html}</tbody>
                </table>
                """,
                unsafe_allow_html=True,
            )

    # =========================================================
    # STAGE 2 — Chart Explorer
    # =========================================================
    with s2:
        universes = _load_universes()
        custom_vars = _load_custom_vars()

        st.subheader("Chart Explorer")
        cc1, cc2, cc3, cc4 = st.columns([2, 1, 1, 1])
        with cc1:
            chart_uni = st.selectbox("Universe", list(universes.keys()), key="chart_uni")
        with cc2:
            lookback_map = {"1M": 30, "3M": 90, "1Y": 365, "3Y": 1095, "Max": 7300}
            lb_label = st.selectbox("Lookback", list(lookback_map.keys()), index=2, key="chart_lb")
            lb_days = lookback_map[lb_label]
        with cc3:
            normalize = st.checkbox("Normalize to 100", key="chart_norm")
        with cc4:
            log_scale = st.checkbox("Log Scale", key="chart_log")

        all_tickers = universes.get(chart_uni, []) + [f"[custom] {k}" for k in custom_vars.keys()]
        selected_tickers = st.multiselect("Select tickers to chart", all_tickers, default=all_tickers[:3] if all_tickers else [], key="chart_tickers")

        if selected_tickers and st.button("📈 Load & Plot", key="chart_plot_btn", type="primary"):
            fig = go.Figure()
            import datetime as _dt
            start_dt = _dt.datetime.now() - _dt.timedelta(days=lb_days)

            for tk in selected_tickers:
                try:
                    if tk.startswith("[custom] "):
                        var_name = tk.replace("[custom] ", "")
                        meta = custom_vars.get(var_name, {})
                        if "values" in meta:
                            series = pd.Series(meta["values"])
                            series.index = pd.to_datetime(series.index)
                        else:
                            continue
                    else:
                        from s_data_load import s_data_load as sdl
                        df_tk = sdl.load_sql(tk, start_dt, _dt.datetime.now(), 'D')
                        if df_tk is None or df_tk.empty:
                            st.warning(f"No data for {tk}")
                            continue
                        series = _get_close_from_df(df_tk)

                    series = series.dropna().iloc[-lb_days:]
                    if not series.empty:
                        if normalize:
                            series = series / series.iloc[0] * 100
                    fig.add_trace(go.Scatter(x=series.index, y=series.values, mode='lines', name=tk, line=dict(width=2)))
                except Exception as e:
                    st.warning(f"{tk}: {e}")

            fig.update_layout(
                template="plotly_white",
                height=520,
                hovermode="x unified",
                yaxis_type="log" if log_scale else "linear",
                paper_bgcolor='rgba(0,0,0,0)',
                plot_bgcolor='rgba(0,0,0,0)',
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
            )
            st.plotly_chart(fig, use_container_width=True)

    # =========================================================
    # STAGE 3 — Transform & Save Custom Variable
    # =========================================================
    with s3:
        universes = _load_universes()
        custom_vars = _load_custom_vars()

        st.subheader("Transform & Save")
        all_tickers_flat = [t for tl in universes.values() for t in tl if not t.startswith("[")]

        tc1, tc2 = st.columns([2, 1])
        with tc1:
            base_ticker = st.selectbox("Base ticker", sorted(set(all_tickers_flat)), key="tx_ticker")
        with tc2:
            transform = st.selectbox("Transformation", TRANSFORM_OPTIONS, key="tx_type")

        # Per-transform params
        params = {}
        p_col1, p_col2 = st.columns(2)
        with p_col1:
            params["period"] = st.number_input("Window / Period", 5, 500, 30, key="tx_period")
        with p_col2:
            if transform in ["Momentum", "MA Crossover Signal"]:
                params["short"] = st.number_input("Short period", 5, 100, 10, key="tx_short")
                params["long"] = st.number_input("Long period", 10, 200, 30, key="tx_long")
            elif transform == "Forward Returns":
                params["fwd"] = st.number_input("Forward days", 1, 60, 5, key="tx_fwd")
            elif transform == "Winsorize":
                params["lower"] = st.slider("Lower clip %", 0.0, 0.1, 0.01, key="tx_wlo")
                params["upper"] = st.slider("Upper clip %", 0.9, 1.0, 0.99, key="tx_whi")

        if "tx_preview_series" not in st.session_state:
            st.session_state.tx_preview_series = None
            st.session_state.tx_preview_name = None

        if st.button("▶ Preview Transformation", key="tx_preview_btn"):
            import datetime as _dt
            try:
                from s_data_load import s_data_load as sdl
                df_base = sdl.load_sql(base_ticker, _dt.datetime.now() - _dt.timedelta(days=1460), _dt.datetime.now(), 'D')
                if df_base is None or df_base.empty:
                    st.error("Could not load base ticker from SQL.")
                else:
                    raw_series = _get_close_from_df(df_base).dropna()
                    result_series = _apply_transform(raw_series, transform, params)

                    st.session_state.tx_preview_series = result_series
                    st.session_state.tx_preview_name = f"{base_ticker.split()[0]}_{transform.replace(' ', '_')}"

                    # Dual chart: raw + transformed
                    fig2 = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.05,
                                         subplot_titles=[f"Raw: {base_ticker}", f"Transformed: {transform}"])
                    fig2.add_trace(go.Scatter(x=raw_series.index, y=raw_series.values, mode='lines',
                                              name="Raw", line=dict(color='#00d2ff', width=2)), row=1, col=1)
                    fig2.add_trace(go.Scatter(x=result_series.index, y=result_series.values, mode='lines',
                                              name=transform, line=dict(color='#ff9f1c', width=2)), row=2, col=1)
                    fig2.update_layout(template="plotly_white", height=560,
                                       paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                                       showlegend=False)
                    st.plotly_chart(fig2, use_container_width=True)
            except Exception as e:
                st.error(f"Preview error: {e}")

        # Save section
        if st.session_state.tx_preview_series is not None:
            st.markdown("---")
            st.markdown("### 💾 Save Custom Variable")
            sv1, sv2 = st.columns([3, 1])
            with sv1:
                save_name = st.text_input("Variable name", value=st.session_state.tx_preview_name, key="tx_save_name")
            with sv2:
                target_uni = st.selectbox("Add to universe", ["(none)"] + list(universes.keys()), key="tx_target_uni")

            if st.button("Save Variable", key="tx_save_btn", type="primary"):
                series = st.session_state.tx_preview_series
                meta = {
                    "source_ticker": base_ticker,
                    "transform": transform,
                    "params": params,
                    "created": pd.Timestamp.now().isoformat(),
                    "values": {str(k.date()): v for k, v in series.dropna().items()}
                }
                _save_custom_var(save_name, meta)

                if target_uni != "(none)":
                    tag = f"[custom] {save_name}"
                    if tag not in universes[target_uni]:
                        universes[target_uni].append(tag)
                        _save_universes(universes)

                st.success(f"✅ Saved '{save_name}' — available in Chart Explorer and Scenario Planner.")
                st.rerun()

        # Show existing custom variables
        if custom_vars:
            st.markdown("---")
            st.markdown("### Saved Custom Variables")
            rows = []
            for name, meta in custom_vars.items():
                rows.append({
                    "Name": name,
                    "Source": meta.get("source_ticker", ""),
                    "Transform": meta.get("transform", ""),
                    "Created": meta.get("created", "")[:10]
                })
            cdf = pd.DataFrame(rows)
            st.dataframe(cdf, use_container_width=True, hide_index=True)


def _clear_dp_data():
    for k in ["dp_data", "dp_source", "dp_transform_result", "dp_transform_type",
              "tx_preview_series", "tx_preview_name", "dp_default_stage"]:
        st.session_state.pop(k, None)



# ============================================================================
# Tab 3b: QuantLib Pricer & Curve Builder
# ============================================================================

def render_quantlib_tab():
    """QuantLib-powered IR curves, FX forward scanner, and options pricer."""
    try:
        import QuantLib as ql
    except ImportError:
        st.error("QuantLib not available. Activate the `b1` conda env and restart.")
        return

    from ql_rates import ql_rates
    from ql_opt import ql_opt
    from ir_curves import IRCurve, Currency, DataSource, MarketData, create_sample_market_data
    import api_bloomberg as bw
    import datetime as _dt

    st.title("📐 QuantLib Pricer")
    st.markdown("Interest rate curves, FX forward analytics, and options pricing — powered by QuantLib.")

    ql_t1, ql_t2, ql_t3, ql_t4, ql_t5, ql_t6 = st.tabs(["📉 IR Curves", "💱 FX Forward Scanner", "🎯 Options Pricer", "⚖️ XVA / Cost Base", "🌐 Cross-Pair Scanner", "🔄 Roll Monitor"])

    # ── Tab 1: IR Curves ──────────────────────────────────────────────────────
    with ql_t1:
        st.subheader("Interest Rate Curve Builder")
        st.caption("Bootstrap deposit + swap rates into a QuantLib yield curve. Supports HKD, USD, CNH, EUR, SGD.")

        ccy_map = {"USD": Currency.USD, "HKD": Currency.HKD, "CNH": Currency.CNH, "EUR": Currency.EUR, "SGD": Currency.SGD}
        interp_map = {"Log-Linear (recommended)": "log_linear", "Linear": "linear", "Cubic": "cubic"}

        ic1, ic2, ic3 = st.columns(3)
        with ic1:
            sel_ccy = st.selectbox("Currency", list(ccy_map.keys()), key="ql_ccy")
        with ic2:
            interp_label = st.selectbox("Interpolation", list(interp_map.keys()), key="ql_interp")
        with ic3:
            data_mode = st.radio("Data Source", ["Sample Data", "Bloomberg Live", "Manual Input"], key="ql_datasrc")

        # ── Manual Input mode ────────────────────────────────────────────────
        if data_mode == "Manual Input":
            _default_manual_rows = [
                {"tenor": "ON",  "rate_pct": 5.30, "instrument": "Deposit"},
                {"tenor": "1M",  "rate_pct": 5.25, "instrument": "Deposit"},
                {"tenor": "3M",  "rate_pct": 5.20, "instrument": "Deposit"},
                {"tenor": "6M",  "rate_pct": 5.10, "instrument": "Deposit"},
                {"tenor": "1Y",  "rate_pct": 4.90, "instrument": "Swap"},
                {"tenor": "2Y",  "rate_pct": 4.70, "instrument": "Swap"},
                {"tenor": "3Y",  "rate_pct": 4.60, "instrument": "Swap"},
                {"tenor": "5Y",  "rate_pct": 4.50, "instrument": "Swap"},
                {"tenor": "10Y", "rate_pct": 4.40, "instrument": "Swap"},
            ]
            if "ql_manual_rows" not in st.session_state:
                st.session_state["ql_manual_rows"] = _default_manual_rows

            st.markdown("**Edit rates below, then click Build Curve.**")
            edited_df = st.data_editor(
                pd.DataFrame(st.session_state["ql_manual_rows"]),
                column_config={
                    "tenor":      st.column_config.TextColumn("Tenor", help="e.g. ON, 1M, 3M, 6M, 1Y, 2Y …"),
                    "rate_pct":   st.column_config.NumberColumn("Rate (%)", min_value=0.0, max_value=50.0, step=0.01, format="%.4f"),
                    "instrument": st.column_config.SelectboxColumn("Instrument", options=["Deposit", "Swap"]),
                },
                num_rows="dynamic",
                use_container_width=True,
                key="ql_manual_editor",
            )
            st.session_state["ql_manual_rows"] = edited_df.to_dict("records")

            if st.button("🔨 Build Curve", key="ql_build_btn_manual", type="primary"):
                with st.spinner("Building curve from manual input…"):
                    try:
                        currency = ccy_map[sel_ccy]
                        interp   = interp_map[interp_label]

                        md = MarketData(
                            currency=currency,
                            valuation_date=_dt.date.today(),
                            source=DataSource.SAMPLE,
                        )
                        for row in st.session_state["ql_manual_rows"]:
                            tenor = str(row.get("tenor", "")).strip()
                            rate  = float(row.get("rate_pct", 0)) / 100.0
                            inst  = str(row.get("instrument", "Deposit"))
                            if not tenor:
                                continue
                            if inst == "Deposit":
                                md.add_deposit(tenor, rate)
                            else:
                                md.add_swap(tenor, rate)

                        curve = IRCurve(currency, md)
                        curve.build_curve(interp)

                        _output_tenors = ["ON", "1M", "3M", "6M", "9M", "1Y", "18M",
                                          "2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "30Y"]
                        _tenor_years = {
                            "ON": 1/365, "1W": 7/365,
                            "1M": 1/12,  "3M": 3/12,  "6M": 6/12,  "9M": 9/12,
                            "12M": 1.0,  "18M": 1.5,
                            "1Y": 1.0,   "2Y": 2.0,   "3Y": 3.0,   "5Y": 5.0,
                            "7Y": 7.0,   "10Y": 10.0, "15Y": 15.0, "20Y": 20.0, "30Y": 30.0,
                        }

                        df_out = curve.get_curve_dataframe(_output_tenors)
                        display_df = df_out[["Tenor", "ZeroRatePct", "DiscountFactor", "ForwardRatePct"]].copy()
                        display_df.columns = ["Tenor", "Zero Rate (%)", "Discount Factor", "Forward Rate (%)"]
                        display_df["Zero Rate (%)"]   = display_df["Zero Rate (%)"].round(4)
                        display_df["Discount Factor"] = display_df["Discount Factor"].round(6)
                        display_df["Forward Rate (%)"] = display_df["Forward Rate (%)"].round(4)

                        st.markdown(f"**{sel_ccy} Curve — {interp_label}**")
                        st.dataframe(display_df, use_container_width=True, hide_index=True)

                        # Zero rate chart
                        fig_z = go.Figure(go.Scatter(
                            x=display_df["Tenor"], y=display_df["Zero Rate (%)"],
                            mode="lines+markers", name="Zero Rate",
                            line=dict(color="#00d2ff", width=3, shape="spline"),
                            marker=dict(size=9, symbol="diamond"),
                        ))
                        fig_z.update_layout(
                            template="plotly_white", height=380,
                            title=f"{sel_ccy} Zero Rate Curve ({interp_label})",
                            paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                            xaxis_title="Tenor", yaxis_title="Zero Rate (%)",
                        )
                        st.plotly_chart(fig_z, use_container_width=True)

                        # Discount factor chart
                        fig_d = go.Figure(go.Scatter(
                            x=display_df["Tenor"], y=display_df["Discount Factor"],
                            mode="lines+markers", name="Discount Factor",
                            line=dict(color="#f7971e", width=3, shape="spline"),
                            marker=dict(size=9, symbol="circle"),
                        ))
                        fig_d.update_layout(
                            template="plotly_white", height=340,
                            title=f"{sel_ccy} Discount Factor Curve",
                            paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                            xaxis_title="Tenor", yaxis_title="Discount Factor",
                        )
                        st.plotly_chart(fig_d, use_container_width=True)

                    except Exception as e:
                        st.error(f"Curve build error: {e}")

        else:
            # ── Bloomberg Live / Sample Data modes (unchanged) ────────────────
            if st.button("🔨 Build Curve", key="ql_build_btn", type="primary"):
                with st.spinner("Building curve..."):
                    try:
                        currency = ccy_map[sel_ccy]
                        interp = interp_map[interp_label]

                        if data_mode == "Bloomberg Live":
                            # Fetch via ql_rates.fetch_curve (Bloomberg bulkref)
                            curve_ticker_map = {
                                "USD": "YCSW0490 Index", "HKD": "YCSW0065 Index",
                                "EUR": "YCSW0045 Index", "CNH": "YCSW0030 Index", "SGD": "YCSW0086 Index"
                            }
                            ct = curve_ticker_map.get(sel_ccy, "YCSW0490 Index")
                            curve_dict = ql_rates.fetch_curve(ct)
                            if curve_dict:
                                md = create_sample_market_data(currency)  # base structure
                                md.swaps = [(k, v / 100) for k, v in curve_dict.items()]
                            else:
                                st.warning("Bloomberg curve fetch failed — falling back to sample data.")
                                md = create_sample_market_data(currency)
                        else:
                            md = create_sample_market_data(currency)

                        curve = IRCurve(currency, md)
                        handle = curve.build_curve(interp)

                        # Display curve table
                        tenors = ["1M", "3M", "6M", "12M", "2Y", "3Y", "5Y", "7Y", "10Y"]
                        rows = []
                        today = _dt.date.today()
                        for t in tenors:
                            try:
                                years_map = {"1M": 1/12, "3M": 0.25, "6M": 0.5, "12M": 1,
                                            "2Y": 2, "3Y": 3, "5Y": 5, "7Y": 7, "10Y": 10}
                                y = years_map[t]
                                df_t = _dt.date.fromordinal(today.toordinal() + int(y * 365))
                                zero = curve.get_zero_rate(df_t) * 100
                                disc = curve.get_discount_factor(df_t)
                                rows.append({"Tenor": t, "Zero Rate (%)": round(zero, 4), "Discount Factor": round(disc, 6)})
                            except Exception:
                                pass

                        df_curve = pd.DataFrame(rows)
                        st.dataframe(df_curve, use_container_width=True, hide_index=True)

                        # Plot zero curve
                        fig_c = go.Figure(go.Scatter(
                            x=df_curve["Tenor"], y=df_curve["Zero Rate (%)"],
                            mode="lines+markers", name="Zero Rate",
                            line=dict(color="#00d2ff", width=3, shape="spline"),
                            marker=dict(size=10, symbol="diamond")
                        ))
                        fig_c.update_layout(
                            template="plotly_white", height=400, title=f"{sel_ccy} Zero Curve",
                            paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                            xaxis_title="Tenor", yaxis_title="Zero Rate (%)"
                        )
                        st.plotly_chart(fig_c, use_container_width=True)

                        # Forward rate matrix
                        st.markdown("**Forward Rate Matrix**")
                        fwd_pairs = [("1M", "3M"), ("3M", "6M"), ("6M", "12M"), ("1Y", "2Y"), ("2Y", "5Y"), ("5Y", "10Y")]
                        fwd_rows = []
                        for s, e in fwd_pairs:
                            try:
                                fwd = curve.get_forward_rate_tenor(s, e) * 100
                                fwd_rows.append({"Period": f"{s}x{e}", "Forward Rate (%)": round(fwd, 4)})
                            except Exception:
                                pass
                        if fwd_rows:
                            st.dataframe(pd.DataFrame(fwd_rows), use_container_width=True, hide_index=True)

                    except Exception as e:
                        st.error(f"Curve build error: {e}")

    # ── Tab 2: FX Forward Scanner ─────────────────────────────────────────────
    with ql_t2:
        st.subheader("FX Forward Scanner")
        st.caption("Fetch FX forward points, compute implied yields vs SOFR benchmark and local rate benchmarks (HIBOR, SORA, ESTR), and identify asymmetric opportunities.")

        fs1, fs2 = st.columns([1, 1])
        with fs1:
            fwd_pair = st.selectbox("FX Pair", ["USDCNH", "EURUSD", "GBPUSD", "USDJPY", "USDSGD", "USDKRW", "USDHKD", "AUDUSD", "NZDUSD", "USDEUR"], key="fwd_pair")
        with fs2:
            shock_spot_pct = st.slider("Spot Shock (%)", -10.0, 10.0, 0.0, 0.5, key="fwd_shock_spot")
            shock_rate_bps = st.slider("Base Rate Shock (bps)", -200, 200, 0, 10, key="fwd_shock_rate")

        if st.button("🔍 Run Forward Scan", key="fwd_scan_btn", type="primary"):
            with st.spinner("Fetching data and running QuantLib analysis..."):
                try:
                    from src.pricing.fwdscanner import ForwardScanner
                    scanner = ForwardScanner(ccy_pair=fwd_pair)
                    df_fwd = scanner.run_analysis()

                    impl_col = f'{scanner.quote_ccy} Implied Yield (%)'
                    base_col = f'{scanner.base_rate_name} Yield (%)'
                    quote_col = f'{scanner.quote_rate_name} (%)'

                    # Apply scenario shocks
                    if shock_spot_pct != 0 or shock_rate_bps != 0:
                        df_fwd = df_fwd.copy()
                        shock_factor = 1 + shock_spot_pct / 100.0
                        df_fwd['Carry Spread'] = df_fwd['Carry Spread'] * shock_factor + shock_rate_bps / 100.0
                        df_fwd[base_col] = df_fwd[base_col] + shock_rate_bps / 100.0
                        df_fwd[impl_col] = df_fwd[base_col] + df_fwd['Carry Spread']

                    # Summary metrics
                    m1, m2, m3, m4 = st.columns(4)
                    m1.metric("Spot", f"{scanner.spot:.4f}" + (f" ({shock_spot_pct:+.1f}%)" if shock_spot_pct != 0 else ""))
                    m2.metric("Base", f"{scanner.base_ccy} ({scanner.base_rate_name})")
                    m3.metric("Quote", f"{scanner.quote_ccy} ({scanner.quote_rate_name})")
                    if not df_fwd.empty:
                        best_carry = df_fwd["Carry Spread"].idxmax()
                        m4.metric("Best Carry Tenor", best_carry, f"{df_fwd.loc[best_carry, 'Carry Spread']:.2f}%")

                    # Display columns
                    display_cols = ["Days", "Points", impl_col, base_col, "Carry Spread",
                                    "Z-Score (1Y)", "Carry-to-Risk", "Roll-Down P&L", "Composite Signal", "Signal Label",
                                    "Forward Momentum 1M"]
                    if quote_col in df_fwd.columns and df_fwd[quote_col].notna().any():
                        display_cols.append(quote_col)
                        display_cols.append("Basis (%)")
                        display_cols.append("Basis Z-Score")

                    available_cols = [c for c in display_cols if c in df_fwd.columns]

                    # Style
                    styled = df_fwd[available_cols].style
                    grad_cols = ["Carry Spread", "Z-Score (1Y)", "Composite Signal"]
                    for gc in grad_cols:
                        if gc in df_fwd.columns:
                            styled = styled.background_gradient(cmap="RdYlGn", subset=[gc])
                    if "Basis Z-Score" in df_fwd.columns and df_fwd["Basis Z-Score"].notna().any():
                        styled = styled.background_gradient(cmap="RdYlGn", subset=["Basis Z-Score"])

                    st.dataframe(styled, use_container_width=True)

                    # Curve Signal banner
                    if scanner.curve_signal and scanner.curve_signal != 'NEUTRAL':
                        sig_color = "#00c853" if scanner.curve_signal == 'FLATTENER' else "#ff1744"
                        st.markdown(
                            f"<div style='padding:8px 16px;background:{sig_color};color:white;border-radius:6px;"
                            f"font-weight:bold'>CURVE TRADE: {scanner.curve_signal} — {fwd_pair} "
                            f"(Slope={scanner.curve_slope}%, Z={scanner.slope_zscore})</div>",
                            unsafe_allow_html=True
                        )

                    # Composite Signal bar chart
                    if 'Composite Signal' in df_fwd.columns:
                        sig_colors = ["#00c853" if v >= 3 else "#ff1744" if v <= -3 else "#ffa000" if abs(v) >= 1 else "#78909c"
                                      for v in df_fwd['Composite Signal']]
                        fig_sig = go.Figure(data=[go.Bar(x=df_fwd.index, y=df_fwd['Composite Signal'],
                                                         marker_color=sig_colors)])
                        fig_sig.update_layout(title=f"Composite Signal Score ({fwd_pair})",
                                              yaxis_title="Signal", height=250, template="plotly_white",
                                              paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                                              yaxis=dict(dtick=2))
                        fig_sig.add_hline(y=3, line_dash="dot", line_color="green")
                        fig_sig.add_hline(y=-3, line_dash="dot", line_color="red")
                        st.plotly_chart(fig_sig, use_container_width=True)

                    has_basis = "Basis Z-Score" in df_fwd.columns and df_fwd["Basis Z-Score"].notna().any()
                    n_rows = 3 if has_basis else 2
                    rh = [0.4, 0.3, 0.3] if has_basis else None
                    fig_fwd = make_subplots(rows=n_rows, cols=1, shared_xaxes=True, vertical_spacing=0.05,
                                           row_heights=rh,
                                           subplot_titles=[f"{scanner.quote_ccy} Implied Yield vs {scanner.base_rate_name} vs {scanner.quote_rate_name}",
                                                           "Z-Score (1Y History)"] + (["Basis Z-Score"] if has_basis else []))
                    fig_fwd.add_trace(go.Scatter(x=df_fwd.index, y=df_fwd[impl_col],
                                                 mode="lines+markers", name=f"{scanner.quote_ccy} Implied Yield",
                                                 line=dict(color="#00d2ff", width=2)), row=1, col=1)
                    fig_fwd.add_trace(go.Scatter(x=df_fwd.index, y=df_fwd[base_col],
                                                 mode="lines+markers", name=scanner.base_rate_name,
                                                 line=dict(color="#ff9f1c", width=2, dash="dash")), row=1, col=1)
                    if quote_col in df_fwd.columns and df_fwd[quote_col].notna().any():
                        fig_fwd.add_trace(go.Scatter(x=df_fwd.index, y=df_fwd[quote_col],
                                                     mode="lines+markers", name=scanner.quote_rate_name,
                                                     line=dict(color="#2ca02c", width=2, dash="dot")), row=1, col=1)
                    fig_fwd.add_trace(go.Bar(x=df_fwd.index, y=df_fwd["Z-Score (1Y)"],
                                            name="Z-Score",
                                            marker_color=["#ff1744" if abs(z) > 1.5 else "#00d2ff"
                                                          for z in df_fwd["Z-Score (1Y)"]]), row=2, col=1)
                    fig_fwd.add_hline(y=1.5, line_dash="dot", line_color="red", row=2, col=1)
                    fig_fwd.add_hline(y=-1.5, line_dash="dot", line_color="red", row=2, col=1)

                    if has_basis:
                        fig_fwd.add_trace(go.Bar(x=df_fwd.index, y=df_fwd["Basis Z-Score"],
                                                   name="Basis Z-Score",
                                                   marker_color=["#ff1744" if z < -1.5 else "#00c853" if z > 1.5 else "#00d2ff"
                                                                 for z in df_fwd["Basis Z-Score"]]), row=3, col=1)
                        fig_fwd.add_hline(y=1.5, line_dash="dot", line_color="green", row=3, col=1)
                        fig_fwd.add_hline(y=-1.5, line_dash="dot", line_color="red", row=3, col=1)
                        fig_fwd.update_layout(height=750)
                    else:
                        fig_fwd.update_layout(height=600)

                    fig_fwd.update_layout(template="plotly_white",
                                         paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
                    st.plotly_chart(fig_fwd, use_container_width=True)

                except Exception as e:
                    st.error(f"Forward scan error: {e}")

    # ── Tab 3: Options Pricer ─────────────────────────────────────────────────
    with ql_t3:
        st.subheader("FX Options Pricer")
        st.caption("Price Vanilla, Digital, or Barrier FX options with QuantLib. Fetch live vol surface from Bloomberg.")

        opt_type_tabs = st.tabs(["Vanilla", "Vol Surface (BBG)", "Implied Volatility"])

        with opt_type_tabs[0]:  # Vanilla
            oc1, oc2, oc3 = st.columns(3)
            with oc1:
                spot = st.number_input("Spot", value=7.25, format="%.4f", key="opt_spot")
                strike = st.number_input("Strike", value=7.30, format="%.4f", key="opt_strike")
                option_type = st.selectbox("Type", ["call", "put"], key="opt_type")
            with oc2:
                val_date = st.date_input("Valuation Date", _dt.date.today(), key="opt_valdate")
                expiry = st.date_input("Expiry", _dt.date.today() + _dt.timedelta(days=90), key="opt_expiry")
                exercise_style = st.selectbox("Exercise", ["european", "american"], key="opt_exercise")
            with oc3:
                vol = st.number_input("Volatility (%)", value=8.5, format="%.2f", key="opt_vol") / 100
                rf = st.number_input("Risk-Free Rate (%)", value=5.25, format="%.2f", key="opt_rf") / 100
                div = st.number_input("Dividend / Foreign Rate (%)", value=2.5, format="%.2f", key="opt_div") / 100

            if st.button("Price Option", key="price_van_btn", type="primary"):
                try:
                    result = ql_opt.van_opt(
                        spot=spot, strike=strike, expiry=expiry, val_date=val_date,
                        option_type=option_type, rf_rate=rf, vol_structure=vol, div_yield=div,
                        exercise=exercise_style
                    )
                    g1, g2, g3, g4, g5 = st.columns(5)
                    g1.metric("Price", f"{result.get('price', 0):.4f}")
                    g2.metric("Delta", f"{result.get('delta', 0):.4f}")
                    g3.metric("Gamma", f"{result.get('gamma', 0):.6f}")
                    g4.metric("Theta (daily)", f"{result.get('theta', 0):.4f}")
                    g5.metric("Vega", f"{result.get('vega', 0):.4f}")
                except Exception as e:
                    st.error(f"Pricing error: {e}")

        with opt_type_tabs[1]:  # Vol Surface from Bloomberg
            st.markdown("**Fetch live FX vol surface (ATM + 25d RR + 25d BF) from Bloomberg**")
            vs1, vs2, vs3 = st.columns(3)
            with vs1:
                vol_pair = st.selectbox("Pair", ["USDCNH", "USDJPY", "EURUSD", "GBPUSD", "USDSGD"], key="vol_pair")
                vol_tenor = st.selectbox("Tenor", ["1M", "3M", "6M", "1Y"], key="vol_tenor")
            with vs2:
                vs_spot = st.number_input("Spot", value=7.25, format="%.4f", key="vs_spot")
                vs_expiry = st.date_input("Expiry", _dt.date.today() + _dt.timedelta(days=90), key="vs_expiry")
            with vs3:
                vs_rf = st.number_input("RF Rate (%)", value=5.25, format="%.2f", key="vs_rf") / 100
                vs_div = st.number_input("Foreign Rate (%)", value=2.5, format="%.2f", key="vs_div") / 100

            if st.button("Fetch Vol Surface", key="vol_surf_btn", type="primary"):
                with st.spinner("Fetching vol quotes from Bloomberg..."):
                    try:
                        surface = ql_opt.create_vol_surface_from_market(
                            pair=vol_pair, tenor=vol_tenor, spot=vs_spot,
                            expiry=vs_expiry, val_date=_dt.date.today(),
                            rf_rate=vs_rf, div_yield=vs_div, include_10d=True
                        )
                        st.success(f"✅ Vol surface built for {vol_pair} {vol_tenor}")
                        st.info("Surface available — price options above by passing to ql_opt.van_opt()")
                    except Exception as e:
                        st.error(f"Vol surface error: {e}")

        with opt_type_tabs[2]:  # Implied Volatility
            st.markdown("**Back-solve implied volatility from a market price**")
            iv1, iv2 = st.columns(2)
            with iv1:
                iv_price = st.number_input("Market Price", value=0.1, format="%.4f", key="iv_price")
                iv_spot = st.number_input("Spot", value=7.25, format="%.4f", key="iv_spot")
                iv_strike = st.number_input("Strike", value=7.30, format="%.4f", key="iv_strike")
            with iv2:
                iv_val_dt = st.date_input("Valuation Date", _dt.date.today(), key="iv_val_dt")
                iv_expiry = st.date_input("Expiry", _dt.date.today() + _dt.timedelta(days=90), key="iv_expiry")
                iv_type = st.selectbox("Option Type", ["call", "put"], key="iv_type")
                iv_rf = st.number_input("RF Rate (%)", value=5.25, format="%.2f", key="iv_rf") / 100

            if st.button("Solve IV", key="solve_iv_btn", type="primary"):
                try:
                    iv = ql_opt.calc_iv(
                        target_price=iv_price, spot=iv_spot, strike=iv_strike,
                        expiry=iv_expiry, val_date=iv_val_dt, option_type=iv_type,
                        rf_rate=iv_rf
                    )
                    st.metric("Implied Volatility", f"{iv*100:.3f}%")
                except Exception as e:
                    st.error(f"IV solve error: {e}")



    
    # ── Tab 4: XVA / Cost Base ────────────────────────────────────────────────
    with ql_t4:
        from src.risk.xva_engine import (
            FXTrade, trades_from_dicts,
            calc_saccr_portfolio, saccr_results_to_dicts,
            calc_fva_portfolio, fva_results_to_dicts,
            DEFAULT_SACCR_TRADES, DEFAULT_FVA_TRADES,
            RATING_RW,
        )

        st.subheader("⚖️ XVA / Cost Base")
        st.caption(
            "SA-CCR (Basel III) capital charges and FVA (Funding Valuation Adjustment) "
            "for uncollateralised FX forwards and swaps. All values in USD millions."
        )

        xva_sec_a, xva_sec_b = st.tabs(["🏦 SA-CCR Calculator", "💸 FVA Calculator"])

        # ── Section A: SA-CCR ─────────────────────────────────────────────────
        with xva_sec_a:
            st.markdown("#### SA-CCR — Standardised Approach for Counterparty Credit Risk")
            st.caption(
                "EAD = α × (RC + PFE)  |  α = 1.4  |  SF_FX = 4%  |  Capital = EAD × RW × 8%"
            )

            # Initialise session state with defaults
            if "xva_saccr_trades" not in st.session_state:
                st.session_state["xva_saccr_trades"] = DEFAULT_SACCR_TRADES.copy()

            rating_options = list(RATING_RW.keys())

            edited_saccr = st.data_editor(
                st.session_state["xva_saccr_trades"],
                num_rows="dynamic",
                use_container_width=True,
                key="saccr_editor",
                column_config={
                    "pair": st.column_config.TextColumn("FX Pair", help="e.g. EURUSD"),
                    "notional_usd": st.column_config.NumberColumn("Notional (USDmm)", min_value=0.0, format="%.2f"),
                    "maturity_days": st.column_config.NumberColumn("Maturity (days)", min_value=1, step=1),
                    "mtm": st.column_config.NumberColumn("MTM (USDmm)", format="%.4f"),
                    "collateral": st.column_config.NumberColumn("Collateral (USDmm)", min_value=0.0, format="%.4f"),
                    "counterparty_name": st.column_config.TextColumn("Counterparty"),
                    "counterparty_rating": st.column_config.SelectboxColumn(
                        "Rating", options=rating_options
                    ),
                    "carry_spread_bps": st.column_config.NumberColumn("Carry (bps)", format="%.1f"),
                },
            )
            st.session_state["xva_saccr_trades"] = edited_saccr

            if st.button("▶ Run SA-CCR", key="run_saccr_btn", type="primary"):
                try:
                    trades = trades_from_dicts(edited_saccr)
                    portfolio = calc_saccr_portfolio(trades)

                    # Summary metrics
                    sm1, sm2, sm3, sm4 = st.columns(4)
                    sm1.metric("Total RC (USDmm)", f"{portfolio.total_rc:.4f}")
                    sm2.metric("Total PFE (USDmm)", f"{portfolio.total_pfe:.4f}")
                    sm3.metric("Total EAD (USDmm)", f"{portfolio.total_ead:.4f}")
                    sm4.metric("Total Capital (USDmm)", f"{portfolio.total_capital:.4f}")

                    # Per-trade results table
                    st.markdown("**Per-Trade Results**")
                    df_saccr = pd.DataFrame(saccr_results_to_dicts(portfolio.trades))
                    st.dataframe(
                        df_saccr.style.background_gradient(
                            cmap="Oranges", subset=["EAD (USDmm)", "Capital Charge (USDmm)"]
                        ),
                        use_container_width=True,
                        hide_index=True,
                    )

                    # EAD by counterparty bar chart
                    st.markdown("**EAD by Counterparty**")
                    fig_ead = go.Figure(go.Bar(
                        x=df_saccr["Counterparty"],
                        y=df_saccr["EAD (USDmm)"],
                        marker_color=[
                            "#ff1744" if v > 5 else "#ff9f1c" if v > 2 else "#00d2ff"
                            for v in df_saccr["EAD (USDmm)"]
                        ],
                        text=df_saccr["EAD (USDmm)"].apply(lambda x: f"{x:.3f}"),
                        textposition="outside",
                    ))
                    fig_ead.update_layout(
                        template="plotly_white",
                        height=380,
                        title="EAD by Counterparty (USDmm)",
                        xaxis_title="Counterparty",
                        yaxis_title="EAD (USDmm)",
                        paper_bgcolor="rgba(0,0,0,0)",
                        plot_bgcolor="rgba(0,0,0,0)",
                    )
                    st.plotly_chart(fig_ead, use_container_width=True)

                    # Capital charge by counterparty
                    fig_cap = go.Figure(go.Bar(
                        x=df_saccr["Counterparty"],
                        y=df_saccr["Capital Charge (USDmm)"],
                        marker_color="#7c4dff",
                        text=df_saccr["Capital Charge (USDmm)"].apply(lambda x: f"{x:.4f}"),
                        textposition="outside",
                        name="Capital Charge",
                    ))
                    fig_cap.update_layout(
                        template="plotly_white",
                        height=340,
                        title="Capital Charge by Counterparty (USDmm)",
                        xaxis_title="Counterparty",
                        yaxis_title="Capital Charge (USDmm)",
                        paper_bgcolor="rgba(0,0,0,0)",
                        plot_bgcolor="rgba(0,0,0,0)",
                    )
                    st.plotly_chart(fig_cap, use_container_width=True)

                except Exception as e:
                    st.error(f"SA-CCR error: {e}")

        # ── Section B: FVA ────────────────────────────────────────────────────
        with xva_sec_b:
            st.markdown("#### FVA — Funding Valuation Adjustment")
            st.caption(
                "FVA ≈ −funding_spread × EPE_integral  |  EPE ≈ |NPV| × duration  |  "
                "All-in P&L = Carry + FVA"
            )

            fva_col1, fva_col2 = st.columns([1, 3])
            with fva_col1:
                funding_spread_bps = st.number_input(
                    "Funding Spread (bps)",
                    min_value=0.0,
                    max_value=500.0,
                    value=st.session_state.get("xva_funding_spread", 80.0),
                    step=5.0,
                    format="%.1f",
                    key="xva_funding_spread_input",
                    help="Own CDS spread + liquidity premium (bps)",
                )
                st.session_state["xva_funding_spread"] = funding_spread_bps
                st.caption(f"= {funding_spread_bps/100:.2f}% p.a. funding cost")

            # Initialise session state with defaults
            if "xva_fva_trades" not in st.session_state:
                st.session_state["xva_fva_trades"] = DEFAULT_FVA_TRADES.copy()

            with fva_col2:
                st.markdown("**FX Forward Book**")

            edited_fva = st.data_editor(
                st.session_state["xva_fva_trades"],
                num_rows="dynamic",
                use_container_width=True,
                key="fva_editor",
                column_config={
                    "pair": st.column_config.TextColumn("FX Pair"),
                    "notional_usd": st.column_config.NumberColumn("Notional (USDmm)", min_value=0.0, format="%.2f"),
                    "maturity_days": st.column_config.NumberColumn("Tenor (days)", min_value=1, step=1),
                    "mtm": st.column_config.NumberColumn("MTM (USDmm)", format="%.4f"),
                    "collateral": st.column_config.NumberColumn("Collateral (USDmm)", min_value=0.0, format="%.4f"),
                    "counterparty_name": st.column_config.TextColumn("Counterparty"),
                    "counterparty_rating": st.column_config.SelectboxColumn(
                        "Rating", options=list(RATING_RW.keys())
                    ),
                    "carry_spread_bps": st.column_config.NumberColumn("Carry (bps)", format="%.1f"),
                },
            )
            st.session_state["xva_fva_trades"] = edited_fva

            if st.button("▶ Run FVA", key="run_fva_btn", type="primary"):
                try:
                    trades = trades_from_dicts(edited_fva)
                    portfolio_fva = calc_fva_portfolio(trades, funding_spread_bps)

                    # Summary metrics
                    fm1, fm2, fm3 = st.columns(3)
                    fm1.metric(
                        "Total Carry (USDmm)",
                        f"{portfolio_fva.total_carry:.4f}",
                        help="Gross carry P&L before funding cost",
                    )
                    fm2.metric(
                        "Total FVA (USDmm)",
                        f"{portfolio_fva.total_fva:.4f}",
                        delta=f"{portfolio_fva.total_fva:.4f}",
                        delta_color="inverse",
                        help="Funding cost (negative = cost to fund)",
                    )
                    fm3.metric(
                        "All-in P&L (USDmm)",
                        f"{portfolio_fva.total_allin:.4f}",
                        delta_color="normal",
                    )

                    # Per-trade results table
                    st.markdown("**Per-Trade FVA Results**")
                    df_fva = pd.DataFrame(fva_results_to_dicts(portfolio_fva.trades))
                    st.dataframe(
                        df_fva.style.background_gradient(
                            cmap="RdYlGn", subset=["All-in P&L (USDmm)"]
                        ),
                        use_container_width=True,
                        hide_index=True,
                    )

                    # Carry vs FVA comparison chart
                    st.markdown("**Carry vs FVA by Trade**")
                    bar_colors_carry = ["#00c853" if r.carry_usd >= 0 else "#ff1744"
                                        for r in portfolio_fva.trades]
                    bar_colors_fva   = ["#ff6d00"] * len(portfolio_fva.trades)
                    bar_colors_allin = ["#00c853" if r.allin_pnl >= 0 else "#ff1744"
                                        for r in portfolio_fva.trades]

                    labels = [r.pair for r in portfolio_fva.trades]

                    fig_fva = go.Figure()
                    fig_fva.add_trace(go.Bar(
                        name="Carry P&L",
                        x=labels,
                        y=[r.carry_usd for r in portfolio_fva.trades],
                        marker_color=bar_colors_carry,
                        text=[f"{r.carry_usd:.4f}" for r in portfolio_fva.trades],
                        textposition="outside",
                    ))
                    fig_fva.add_trace(go.Bar(
                        name="FVA Cost",
                        x=labels,
                        y=[r.fva_usd for r in portfolio_fva.trades],
                        marker_color=bar_colors_fva,
                        text=[f"{r.fva_usd:.4f}" for r in portfolio_fva.trades],
                        textposition="outside",
                    ))
                    fig_fva.add_trace(go.Bar(
                        name="All-in P&L",
                        x=labels,
                        y=[r.allin_pnl for r in portfolio_fva.trades],
                        marker_color=bar_colors_allin,
                        text=[f"{r.allin_pnl:.4f}" for r in portfolio_fva.trades],
                        textposition="outside",
                    ))
                    fig_fva.update_layout(
                        barmode="group",
                        template="plotly_white",
                        height=420,
                        title=f"Carry vs FVA vs All-in P&L (funding spread = {funding_spread_bps:.0f} bps)",
                        xaxis_title="FX Pair",
                        yaxis_title="P&L (USDmm)",
                        paper_bgcolor="rgba(0,0,0,0)",
                        plot_bgcolor="rgba(0,0,0,0)",
                        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                    )
                    fig_fva.add_hline(y=0, line_dash="dash", line_color="grey", line_width=1)
                    st.plotly_chart(fig_fva, use_container_width=True)

                    # Break-even carry table
                    st.markdown("**Break-even Carry Analysis**")
                    be_rows = [
                        {
                            "Pair": r.pair,
                            "Current Carry (bps)": round(r.carry_spread_bps, 1),
                            "Break-even Carry (bps)": round(r.breakeven_carry_bps, 1),
                            "Excess Carry (bps)": round(r.carry_spread_bps - r.breakeven_carry_bps, 1),
                            "Status": "✅ Profitable" if r.carry_spread_bps >= r.breakeven_carry_bps else "❌ FVA exceeds carry",
                        }
                        for r in portfolio_fva.trades
                    ]
                    st.dataframe(pd.DataFrame(be_rows), use_container_width=True, hide_index=True)

                except Exception as e:
                    st.error(f"FVA error: {e}")

    # ── Tab 5: Cross-Pair Scanner ─────────────────────────────────────────────
    with ql_t5:
        st.subheader("🌐 Cross-Pair Forward Scanner")
        st.caption("Run the forward scanner across multiple FX pairs simultaneously and surface the best opportunities.")

        from src.pricing.fwdscanner import run_cross_pair_scan

        xp_pairs_input = st.text_input("FX Pairs (comma-separated)",
                                       value="USDCNH, USDHKD, USDJPY, USDSGD, USDKRW",
                                       key="xp_pairs")
        xp_pairs = [p.strip() for p in xp_pairs_input.split(",") if p.strip()]

        if st.button("🚀 Run Cross-Pair Scan", key="xp_scan_btn", type="primary"):
            with st.spinner(f"Scanning {len(xp_pairs)} pairs... this may take a while."):
                try:
                    df_xp = run_cross_pair_scan(xp_pairs)
                    if df_xp is not None and not df_xp.empty:
                        # Color highlights
                        styled_xp = df_xp.style
                        if "Best Carry (%)" in df_xp.columns:
                            styled_xp = styled_xp.background_gradient(cmap="RdYlGn", subset=["Best Carry (%)"])
                        if "Best Carry-to-Risk" in df_xp.columns:
                            styled_xp = styled_xp.background_gradient(cmap="RdYlGn", subset=["Best Carry-to-Risk"])

                        st.dataframe(styled_xp, use_container_width=True, hide_index=True)

                        # Summary metrics
                        xc1, xc2, xc3, xc4 = st.columns(4)
                        xc1.metric("Pairs Scanned", len(df_xp))
                        xc2.metric("Pairs with BUY Signals",
                                   df_xp["BUY Signals"].astype(str).str.len().gt(0).sum() if "BUY Signals" in df_xp.columns else 0)
                        xc3.metric("Best Carry Pair",
                                   df_xp.loc[df_xp["Best Carry (%)"].idxmax(), "Pair"] if "Best Carry (%)" in df_xp.columns else "",
                                   f"{df_xp['Best Carry (%)'].max():.2f}%")
                        xc4.metric("Best Carry-to-Risk Pair",
                                   df_xp.loc[df_xp["Best Carry-to-Risk"].idxmax(), "Pair"] if "Best Carry-to-Risk" in df_xp.columns else "",
                                   f"{df_xp['Best Carry-to-Risk'].max():.2f}")

                        # Cross-pair chart: best carry comparison
                        if "Best Carry (%)" in df_xp.columns and "Pair" in df_xp.columns:
                            valid = df_xp.dropna(subset=["Best Carry (%)"])
                            if not valid.empty:
                                fig_xp = go.Figure(data=[go.Bar(
                                    x=valid["Pair"], y=valid["Best Carry (%)"],
                                    marker_color=["#00c853" if v > 0 else "#ff1744" for v in valid["Best Carry (%)"]],
                                    text=valid["Best Carry Tenor"],
                                    textposition="outside",
                                )])
                                fig_xp.update_layout(
                                    title="Best Carry Spread by Pair", height=350,
                                    yaxis_title="Carry Spread (%)", template="plotly_white",
                                    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                                )
                                st.plotly_chart(fig_xp, use_container_width=True)

                        # Curve signal banner
                        if "Curve Signal" in df_xp.columns:
                            cs_pairs = df_xp[df_xp["Curve Signal"].isin(["FLATTENER", "STEEPENER"])]
                            if not cs_pairs.empty:
                                for _, row in cs_pairs.iterrows():
                                    c = "#00c853" if row["Curve Signal"] == "FLATTENER" else "#ff1744"
                                    st.markdown(
                                        f"<div style='padding:6px 14px;background:{c};color:white;"
                                        f"border-radius:4px;margin:2px 0;font-weight:bold'>"
                                        f"CURVE {row['Curve Signal']}: {row['Pair']} (Slope={row['Curve Slope (12M-1M)']})</div>",
                                        unsafe_allow_html=True
                                    )

                        # Error summary
                        errors = df_xp[df_xp.get("Error", "").astype(bool)]
                        if not errors.empty:
                            with st.expander(f"⚠️ Errors ({len(errors)} pairs)"):
                                st.dataframe(errors[["Pair", "Error"]], use_container_width=True, hide_index=True)
                    else:
                        st.warning("No results returned.")
                except Exception as e:
                    st.error(f"Cross-pair scan error: {e}")

    # ── Tab 6: Roll Monitor ──────────────────────────────────────────────────
    with ql_t6:
        st.subheader("🔄 FX Roll Monitor")
        st.caption("Time-series comparison: for each historical forward observation, sum the roll tenor points over the same calendar period "
                   "the forward covered. Shows when rolling short-dated tenors (TN, ON, SN) was cheaper or more expensive than locking in.")

        rm1, rm2, rm3, rm4 = st.columns([1, 1, 1, 1])
        with rm1:
            rm_pair = st.selectbox("Pair", ["USDCNH", "EURUSD", "GBPUSD", "USDJPY", "USDSGD", "USDKRW", "USDHKD", "AUDUSD", "NZDUSD"], key="rm_pair")
        with rm2:
            rm_target = st.selectbox("Target Tenor", ["1W", "2W", "1M", "3M", "6M", "12M"], index=0, key="rm_target")
        with rm3:
            rm_roll = st.selectbox("Roll Tenor", ["TN", "ON", "SN", "1W"], index=0, key="rm_roll")
        with rm4:
            rm_lookback = st.slider("Lookback", 90, 365, 180, key="rm_lookback")

        if st.button("🔄 Compute Roll Analysis", key="rm_btn", type="primary"):
            with st.spinner("Fetching historical forward & roll data + settlement dates..."):
                try:
                    from src.pricing.fwdscanner import ForwardScanner
                    scanner = ForwardScanner(ccy_pair=rm_pair)

                    # Cache key based on parameters
                    cache_key = f"roll_{rm_pair}_{rm_roll}_{rm_target}_{rm_lookback}"

                    if cache_key in st.session_state:
                        df_roll = st.session_state[cache_key]
                    else:
                        df_roll = scanner.compute_roll_monitor(roll_tenor=rm_roll, target_tenor=rm_target, lookback_days=rm_lookback)
                        st.session_state[cache_key] = df_roll

                    if df_roll.empty:
                        st.warning(f"No data for {rm_pair} {rm_target} with roll tenor {rm_roll}.")
                    else:
                        st.success(f"Spot: {scanner.spot:.4f}  |  {scanner.quote_ccy}  |  "
                                   f"Target: {rm_target}  |  Roll: {rm_roll}  |  "
                                   f"Obs: {len(df_roll)}  |  "
                                   f"Period: spot → spot+{ {'SN':2,'1W':7,'2W':14,'1M':30,'3M':92,'6M':186,'12M':365}.get(rm_target, 30) }d")

                        # Only show COMPLETED periods (maturity ≤ now)
                        df_complete = df_roll[df_roll['Maturity Date'] <= datetime.now()]
                        df_latest = df_complete.tail(20) if len(df_complete) > 20 else df_complete

                        # Summary metrics for latest complete period
                        if not df_complete.empty:
                            last = df_complete.iloc[-1]
                            mc1, mc2, mc3, mc4 = st.columns(4)
                            mc1.metric("Latest Quoted Pts", f"{last['Quoted Pts']:.2f}")
                            mc2.metric("Latest Realized Pts", f"{last['Realized Pts']:.2f}")
                            mc3.metric("Diff (bps)", f"{last['Diff (bps)']:.1f}",
                                       delta=f"{'Cheaper to roll' if last['Diff (bps)'] > 0 else 'Cheaper to lock'}")
                            mc4.metric("Roll Adv (pts)", f"{last['Roll Adv (pts)']:.2f}")

                        # Styled table (last 20 completed)
                        st.markdown(f"**Last {len(df_latest)} Completed Periods**")
                        disp_cols = ["Spot Date", "Maturity Date", "Days", "N Roll Obs",
                                     "Quoted Pts", "Realized Pts", "Diff (bps)", "Roll Adv (pts)"]
                        avail = [c for c in disp_cols if c in df_latest.columns]
                        styled = df_latest[avail].style
                        if "Diff (bps)" in df_latest.columns:
                            styled = styled.background_gradient(cmap="RdYlGn", subset=["Diff (bps)"])
                        st.dataframe(styled, use_container_width=True)

                        # Time-series chart: Diff(bps) over time
                        if "Diff (bps)" in df_complete.columns and len(df_complete) > 1:
                            d = df_complete["Diff (bps)"].dropna()
                            colors = ["#00c853" if v > 0 else "#ff1744" for v in d]
                            fig_rm = go.Figure(data=[go.Bar(x=d.index, y=d.values, marker_color=colors)])
                            fig_rm.update_layout(
                                title=f"{rm_pair} {rm_target} — Diff (bps): {'positive = rolling cheaper' if rm_roll else ''}",
                                yaxis_title="Diff (bps)", height=300,
                                template="plotly_white",
                                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                            )
                            fig_rm.add_hline(y=0, line_dash="dot", line_color="grey")
                            st.plotly_chart(fig_rm, use_container_width=True)

                            # Rolling average of diff
                            if len(d) >= 20:
                                d_ma = d.rolling(20).mean()
                                fig_ma = go.Figure()
                                fig_ma.add_trace(go.Scatter(x=d.index, y=d.values, mode='markers',
                                                            name='Diff (bps)', marker=dict(size=3, color='#78909c')))
                                fig_ma.add_trace(go.Scatter(x=d_ma.index, y=d_ma.values, mode='lines',
                                                            name='20-period MA', line=dict(color='#ff9f1c', width=2)))
                                fig_ma.update_layout(
                                    title=f"{rm_pair} {rm_target} — Diff (bps) with 20-period MA",
                                    yaxis_title="Diff (bps)", height=300,
                                    template="plotly_white",
                                    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                                )
                                fig_ma.add_hline(y=0, line_dash="dot", line_color="grey")
                                st.plotly_chart(fig_ma, use_container_width=True)

                            # Summary stats
                            avg_diff = d.mean()
                            pos_pct = (d > 0).mean() * 100
                            st.caption(f"Avg Diff: {avg_diff:.1f} bps  |  Rolling cheaper {pos_pct:.0f}% of the time  |  "
                                       f"Last 20: {d.tail(20).mean():.1f} bps avg")

                        # ── Multi-tenor comparison chart ─────────────────
                        st.markdown("---")
                        st.markdown("#### Multi-Tenor Roll Comparison")
                        st.caption("Latest completed period for each tenor — Quoted vs Realized premium and profitability")

                        multi_tenors = ["1W", "2W", "1M", "2M", "3M"]
                        mt_rows = []
                        for mt in multi_tenors:
                            cache_key_mt = f"roll_{rm_pair}_{rm_roll}_{mt}_{rm_lookback}"
                            if cache_key_mt in st.session_state:
                                df_mt = st.session_state[cache_key_mt]
                            else:
                                df_mt = scanner.compute_roll_monitor(roll_tenor=rm_roll, target_tenor=mt, lookback_days=rm_lookback)
                                st.session_state[cache_key_mt] = df_mt
                            if df_mt is not None and not df_mt.empty:
                                dc = df_mt[df_mt['Maturity Date'] <= datetime.now()]
                                if not dc.empty:
                                    r = dc.iloc[-1]
                                    mt_rows.append({
                                        'Tenor': mt,
                                        'Days': r['Days'],
                                        'Rolls': r['N Roll Obs'],
                                        'Quoted Prem (%)': r['Quoted Prem (%)'],
                                        'Realized Prem (%)': r['Realized Prem (%)'],
                                        'Diff (bps)': r['Diff (bps)'],
                                    })

                        if mt_rows:
                            df_multi = pd.DataFrame(mt_rows).set_index('Tenor')

                            # Grouped bar: Quoted vs Realized
                            fig_multi = go.Figure()
                            fig_multi.add_trace(go.Bar(x=df_multi.index, y=df_multi['Quoted Prem (%)'],
                                                       name='Quoted Premium', marker_color='#00d2ff'))
                            fig_multi.add_trace(go.Bar(x=df_multi.index, y=df_multi['Realized Prem (%)'],
                                                       name=f'Realized via {rm_roll}', marker_color='#ff9f1c'))
                            fig_multi.update_layout(
                                title=f"{rm_pair} — Quoted vs Realized Premium by Tenor (Roll={rm_roll})",
                                yaxis_title="Premium (%)", height=350, barmode='group',
                                template="plotly_white",
                                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                            )
                            st.plotly_chart(fig_multi, use_container_width=True)

                            # Diff (bps) bar
                            fig_md = go.Figure(data=[go.Bar(
                                x=df_multi.index, y=df_multi['Diff (bps)'],
                                marker_color=["#00c853" if v > 0 else "#ff1744" for v in df_multi['Diff (bps)']]
                            )])
                            fig_md.update_layout(
                                title=f"Roll Profitability: Diff(bps) by Tenor — positive = rolling cheaper",
                                yaxis_title="Diff (bps)", height=280,
                                template="plotly_white",
                                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                            )
                            fig_md.add_hline(y=0, line_dash="dot", line_color="grey")
                            st.plotly_chart(fig_md, use_container_width=True)

                            # Data table
                            st.dataframe(df_multi.style.background_gradient(cmap="RdYlGn", subset=['Diff (bps)']),
                                         use_container_width=True)

                except Exception as e:
                    st.error(f"Roll monitor error: {e}")

        pass  # QuantLib tab content ends here


# ============================================================================
# Tab 4: Data Analysis
# ============================================================================

def render_data_analysis_tab():
    """Render the Data Analysis tab."""
    st.title("📊 Data Analysis")
    st.markdown("Analyze data using s_data_analysis functions")
    
    # Data input
    st.subheader("1. Load Data")
    
    data_source = st.radio("Data Source", ["Database (Fast)", "Sample Data", "Upload CSV"], key="da_source")
    
    df = None
    
    # Database source - fast loading from MariaDB
    if data_source == "Database (Fast)":
        with st.expander("📂 Select from Database", expanded=True):
            tables_dict = get_cached_tables()
            
            col_db1, col_db2 = st.columns(2)
            with col_db1:
                selected_db = st.selectbox("Database", list(tables_dict.keys()), key="da_db")
            with col_db2:
                tables = tables_dict.get(selected_db, [])
                selected_table = st.selectbox("Table", tables, key="da_table") if tables else st.warning("No tables")
            
            if tables and selected_table:
                col_load1, col_load2 = st.columns(2)
                with col_load1:
                    limit = st.number_input("Rows to load", 100, 10000, 2000, key="da_limit")
                with col_load2:
                    if st.button("Load from Database", key="load_da_db"):
                        with st.spinner(f"Loading {selected_table}..."):
                            df = load_data_from_db(selected_db, selected_table, limit)
                        if not df.empty:
                            st.session_state.da_data = df
                            st.session_state.da_source_val = f"{selected_db}.{selected_table}"
                            st.success(f"Loaded {len(df)} rows from {selected_db}.{selected_table}")

                if st.session_state.get("da_data") is not None and st.session_state.get("da_source_val") == f"{selected_db}.{selected_table}":
                    st.info(f"✓ Using cached data: {len(st.session_state.da_data)} rows")
                    df = st.session_state.da_data
    
    elif data_source == "Sample Data":
        dates = pd.date_range(start='2023-01-01', end='2024-12-31', freq='D')
        np.random.seed(42)
        prices = 100 * np.cumprod(1 + np.random.randn(len(dates)) * 0.02)
        df = pd.DataFrame({
            'open_price': prices * 0.99,
            'high_price': prices * 1.02,
            'low_price': prices * 0.98,
            'close_price': prices,
            'volume': np.random.randint(1000000, 10000000, len(dates))
        }, index=dates)
        df.index.name = 'datetime'
    else:
        uploaded = st.file_uploader("Upload CSV", type="csv", key="da_upload")
        if uploaded:
            df = pd.read_csv(uploaded)
            if 'datetime' in df.columns:
                df['datetime'] = pd.to_datetime(df['datetime'])
                df = df.set_index('datetime')
    
    if df is not None:
        st.dataframe(df.head(5), use_container_width=True)
        
        # Analysis options
        st.subheader("2. Select Analysis")
        
        analysis_type = st.selectbox(
            "Analysis Type",
            [
                "Risk Scoring (VAR)",
                "Bubble Detection",
                "Historical Event Analysis",
                "Momentum Analysis",
                "Stress Test"
            ]
        )
        
        if analysis_type == "Risk Scoring (VAR)":
            st.subheader("VAR Risk Scoring")
            
            col1, col2 = st.columns(2)
            with col1:
                periods = st.multiselect("Lookback Periods", [1, 5, 10, 20, 60], default=[5, 20])
            with col2:
                confidence = st.slider("Confidence Level", 0.90, 0.99, 0.95)
            
            if st.button("Calculate Risk Scores"):
                try:
                    result = sda.risk_scoring(df, periods, confidence)
                    st.dataframe(result, use_container_width=True)
                    
                    # Visualize
                    fig = go.Figure()
                    fig.add_trace(go.Bar(
                        x=result.index[:-1],
                        y=result.iloc[:-1, 0],
                        name='VAR Components'
                    ))
                    fig.update_layout(title="Risk Metrics", template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
                    st.plotly_chart(fig, use_container_width=True)
                except Exception as e:
                    st.error(f"Error: {e}")
        
        elif analysis_type == "Bubble Detection":
            st.subheader("Market Bubble Detection")
            
            col1, col2 = st.columns(2)
            with col1:
                short_ma = st.number_input("Short MA", 5, 50, 20)
            with col2:
                long_ma = st.number_input("Long MA", 20, 200, 50)
            
            if st.button("Detect Bubbles"):
                try:
                    # Bubble indicators
                    indicators = sda.bubble_indicators(df, short_ma, long_ma)
                    st.dataframe(indicators.tail(20), use_container_width=True)
                    
                    # Bubble score
                    score = sda.bubble_score(df, short_ma, long_ma)
                    
                    col_s1, col_s2, col_s3 = st.columns(3)
                    with col_s1:
                        st.metric("Total Score", f"{score['total_score']:.1f}")
                    with col_s2:
                        st.metric("Interpretation", score['interpretation'])
                    with col_s3:
                        st.metric("Momentum", f"{score['momentum_score']:.1f}")
                    
                    # Chart
                    fig = make_subplots(specs=[[{"secondary_y": True}]])
                    fig.add_trace(
                        go.Scatter(x=indicators.index, y=indicators['price'], name="Price"),
                        secondary_y=False
                    )
                    fig.add_trace(
                        go.Scatter(x=indicators.index, y=indicators['ma_long'], name="Long MA", line=dict(dash='dot')),
                        secondary_y=False
                    )
                    fig.add_trace(
                        go.Scatter(x=indicators.index, y=indicators['momentum_3m'] * 100, name="Momentum %"),
                        secondary_y=True
                    )
                    fig.update_layout(title="Bubble Indicators", template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
                    st.plotly_chart(fig, use_container_width=True)
                except Exception as e:
                    st.error(f"Error: {e}")
        
        elif analysis_type == "Historical Event Analysis":
            st.subheader("Historical Event Analysis")
            
            # Simulated event dates
            event_dates = st.text_input("Event Dates (YYYY-MM-DD, comma separated)", 
                                        "2023-06-01, 2023-09-01, 2023-12-01")
            
            period = st.text_input("Period (e.g., [-3,-1,0,1,3,5,10])", "[-3,-1,0,1,3,5,10]")
            
            mode = st.selectbox("Mode", ["A", "M", "C", "SD"])
            
            if st.button("Run Analysis"):
                try:
                    event_list = [pd.to_datetime(d.strip()) for d in event_dates.split(',')]
                    result = sda.hist(df, event_list, period=ast.literal_eval(period), mode=mode)
                    st.dataframe(result, use_container_width=True)
                except Exception as e:
                    st.error(f"Error: {e}")
        
        elif analysis_type == "Momentum Analysis":
            st.subheader("Momentum Analysis")
            
            col1, col2, col3 = st.columns(3)
            with col1:
                lb = st.number_input("Lookback", 500, 5000, 2500)
            with col2:
                zlb = st.number_input("Z-Lookback", 50, 500, 252)
            with col3:
                avg = st.selectbox("Average Type", ["S", "E"])
            
            if st.button("Calculate Momentum"):
                try:
                    result_css, result_out = sda.momentum(df, lb=lb, zlb=zlb, avg=avg)
                    
                    st.subheader("Cross-Sectional Z-Score")
                    st.dataframe(result_css.tail(20), use_container_width=True)
                    
                    # Chart
                    if not result_css.empty:
                        fig = go.Figure()
                        for col in result_css.columns[:5]:
                            fig.add_trace(go.Scatter(
                                x=result_css.index,
                                y=result_css[col],
                                name=col
                            ))
                        fig.update_layout(title="Momentum Signals", template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
                        st.plotly_chart(fig, use_container_width=True)
                except Exception as e:
                    st.error(f"Error: {e}")
        
        elif analysis_type == "Stress Test":
            st.subheader("Stress Test")
            
            shocks = st.text_input("Shock Percentages (comma separated)", "-5, -10, -15, -20, -25")
            
            if st.button("Run Stress Test"):
                try:
                    shock_list = [float(s.strip()) for s in shocks.split(',')]
                    result = sda.stress_test(df, shock_list)
                    st.dataframe(result, use_container_width=True)
                    
                    # Visualize
                    fig = go.Figure()
                    fig.add_trace(go.Bar(
                        x=result['shock_pct'],
                        y=result['loss_amount'],
                        marker_color=['red' if x < 0 else 'green' for x in result['shock_pct']]
                    ))
                    fig.update_layout(title="Stress Test Results",
                                     xaxis_title="Shock %",
                                     yaxis_title="Loss Amount",
                                     template="plotly_white",
                                     paper_bgcolor="rgba(0,0,0,0)",
                                     plot_bgcolor="rgba(0,0,0,0)")
                    st.plotly_chart(fig, use_container_width=True)
                except Exception as e:
                    st.error(f"Error: {e}")


# ============================================================================
# New Tabs Placeholders (Monte Carlo, Scenario Strategy, LLM Assistant)
# ============================================================================

def render_monte_carlo_tab():
    st.title("🎲 Monte Carlo Simulation Hub")
    st.markdown("Run probabilistic paths, portfolio VAR, and FX forward simulations.")
    
    mc_tabs = st.tabs(["Price Paths", "Portfolio Risk", "Options Pricer", "FX Forward MC"])
    
    with mc_tabs[0]:
        st.subheader("Geometric Brownian Motion Paths")
        from src.pricing import mc_price_paths
        
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            ticker = st.text_input("Ticker Symbol", "SPX")
            S0 = st.number_input("Initial Price (S0)", value=100.0)
        with c2:
            mu = st.number_input("Drift (mu)", value=0.08)
            sigma = st.number_input("Volatility (sigma)", value=0.20)
        with c3:
            T = st.number_input("Time horizon (years)", value=1.0)
            n_paths = st.number_input("Paths", value=1000)
        with c4:
            include_jumps = st.checkbox("Include Jumps", value=False)
            if include_jumps:
                lam = st.number_input("Jump Intensity", value=1.0)
            else:
                lam = 1.0
            
        if st.button("Run Path Simulation"):
            with st.spinner("Simulating..."):
                res = mc_price_paths.run_simulation(
                    ticker=ticker, S0=S0, mu=mu, sigma=sigma, T=T,
                    n_paths=int(n_paths), include_jumps=include_jumps, lam=lam
                )
                
                st.plotly_chart(res['fan_chart'], use_container_width=True)
                st.plotly_chart(res['sample_chart'], use_container_width=True)
                st.dataframe(res['stats'], use_container_width=True)
                
    with mc_tabs[1]:
        st.subheader("Portfolio Risk (VaR & CVaR)")
        from src.pricing import mc_portfolio_risk
        from s_data_load import s_data_load as sdl

        c1, c2 = st.columns(2)
        with c1:
            pr_tickers_raw = st.text_input("Tickers (comma-separated)", "CNH Curncy,XAU Curncy,ES1 Index", key="pr_tickers")
            pr_tickers = [t.strip() for t in pr_tickers_raw.split(",") if t.strip()]
            pr_method = st.selectbox("Simulation Method", ["bootstrap", "parametric"], key="pr_method")
            pr_rfr = st.number_input("Risk-Free Rate (annual)", value=0.05, step=0.005, format="%.3f", key="pr_rfr")
        with c2:
            pr_n = st.slider("Simulations", 1000, 50000, 10000, step=1000, key="pr_n")
            pr_horizon = st.slider("Time Horizon (days)", 21, 504, 252, key="pr_horizon")
            pr_lookback = st.slider("Historical Lookback (days)", 252, 1260, 504, key="pr_lookback")

        if st.button("▶ Run Portfolio Simulation", key="pr_run"):
            with st.spinner("Loading price data & simulating..."):
                try:
                    import datetime as _dt
                    _end = _dt.datetime.now()
                    _start = _end - _dt.timedelta(days=pr_lookback)
                    price_data = {}
                    try:
                        bulk = sdl.load_sql_bulk(pr_tickers, _start, _end, 'D', fld='OHLC')
                        for tk, df in bulk.items():
                            if df is not None and not df.empty and 'close_price' in df.columns:
                                price_data[tk] = df['close_price'].dropna()
                    except Exception:
                        pass
                    # fallback: random walk for any missing tickers
                    rng_fb = np.random.default_rng(42)
                    for tk in pr_tickers:
                        if tk not in price_data:
                            idx = pd.date_range(end=_end, periods=pr_lookback, freq='B')
                            price_data[tk] = pd.Series(
                                100 * np.cumprod(1 + rng_fb.normal(0.0003, 0.01, len(idx))),
                                index=idx, name=tk
                            )
                    res = mc_portfolio_risk.run_portfolio_simulation(
                        tickers=pr_tickers,
                        n_simulations=pr_n,
                        time_horizon=pr_horizon,
                        method=pr_method,
                        risk_free_rate=pr_rfr,
                        price_data=price_data,
                        seed=42
                    )
                    st.dataframe(res['metrics_df'], use_container_width=True)
                    for fig_key in ('return_dist_fig', 'drawdown_dist_fig', 'sharpe_dist_fig'):
                        if fig_key in res and res[fig_key] is not None:
                            st.plotly_chart(res[fig_key], use_container_width=True)
                except Exception as e:
                    st.error(f"Portfolio simulation error: {e}")

    with mc_tabs[2]:
        st.subheader("Options Pricer (Monte Carlo)")
        from src.pricing import mc_options_pricer

        c1, c2, c3 = st.columns(3)
        with c1:
            op_S0    = st.number_input("Spot Price (S0)", value=100.0, key="op_s0")
            op_K     = st.number_input("Strike (K)", value=100.0, key="op_k")
            op_T     = st.number_input("Maturity (years)", value=0.25, step=0.083, format="%.3f", key="op_t")
        with c2:
            op_r     = st.number_input("Risk-Free Rate", value=0.05, step=0.005, format="%.3f", key="op_r")
            op_sigma = st.number_input("Volatility (σ)", value=0.20, step=0.01, format="%.2f", key="op_sigma")
            op_type  = st.selectbox("Option Type", ["call", "put"], key="op_type")
        with c3:
            op_n     = st.slider("Paths", 10000, 100000, 50000, step=10000, key="op_n")
            op_steps = st.slider("Steps", 50, 500, 100, key="op_steps")
            op_style = st.selectbox("Style", ["European", "Exotic"], key="op_style")

        op_barrier_type = None
        op_barrier = 0.0
        op_rebate = 0.0

        if op_style == "Exotic":
            ex_c1, ex_c2 = st.columns(2)
            with ex_c1:
                op_barrier_type = st.selectbox("Barrier Type", ["up-and-out", "down-and-out", "up-and-in", "down-and-in"], key="op_btype")
                op_barrier      = st.number_input("Barrier Level", value=110.0, key="op_barrier")
            with ex_c2:
                op_rebate = st.number_input("Rebate", value=0.0, key="op_rebate")

        if st.button("▶ Run Options Simulation", key="op_run"):
            with st.spinner("Simulating option paths..."):
                try:
                    if op_style == "European":
                        res = mc_options_pricer.run_options_simulation(
                            S0=op_S0, K=op_K, T=op_T, r=op_r, sigma=op_sigma,
                            option_type=op_type, n_paths=op_n, n_steps=op_steps, seed=42
                        )
                    else:
                        e_type = "european_barrier_" + str(op_barrier_type).replace('-and-', '_').replace('out', 'knockout').replace('in', 'knockin')
                        res = mc_options_pricer.run_exotic_options_simulation(
                            S0=op_S0, K=op_K, T=op_T, r=op_r, sigma=op_sigma,
                            option_type=op_type, exotic_type=e_type,
                            barrier=op_barrier,
                            n_paths=op_n, n_steps=op_steps, seed=42
                        )
                    col_p, col_e = st.columns(2)
                    col_p.metric("MC Option Price", f"{res['price']:.4f}")
                    col_e.metric("Std Error", f"{res['std_error']:.6f}")
                    st.dataframe(res['summary'], use_container_width=True)
                    st.dataframe(res['greeks_df'], use_container_width=True)
                    for fig_key in ('payoff_fig', 'paths_fig', 'greeks_fig'):
                        if fig_key in res and res[fig_key] is not None:
                            st.plotly_chart(res[fig_key], use_container_width=True)
                except Exception as e:
                    st.error(f"Options simulation error: {e}")

    with mc_tabs[3]:
        st.subheader("FX Forward Monte Carlo")
        from src.pricing import mc_fx_forward

        FX_PAIRS = {
            "USDCNH": ("USD", "CNH", 7.25),
            "USDJPY": ("USD", "JPY", 155.0),
            "USDSGD": ("USD", "SGD", 1.35),
            "USDKRW": ("USD", "KRW", 1350.0),
            "EURUSD": ("EUR", "USD", 1.08),
        }
        c1, c2, c3 = st.columns(3)
        with c1:
            fx_pair   = st.selectbox("FX Pair", list(FX_PAIRS.keys()), key="fx_pair")
            base_ccy, quote_ccy, default_spot = FX_PAIRS[fx_pair]
            fx_spot   = st.number_input("Spot Rate", value=default_spot, format="%.4f", key="fx_spot")
        with c2:
            fx_rbase  = st.number_input(f"{base_ccy} Rate (annual)", value=0.05, step=0.005, format="%.3f", key="fx_rbase")
            fx_rquote = st.number_input(f"{quote_ccy} Rate (annual)", value=0.03, step=0.005, format="%.3f", key="fx_rquote")
            fx_sigma  = st.number_input("FX Volatility (σ)", value=0.06, step=0.005, format="%.3f", key="fx_sigma")
        with c3:
            fx_tenors = st.multiselect("Tenors", ["1M", "3M", "6M", "9M", "1Y"], default=["1M", "3M", "6M", "1Y"], key="fx_tenors")
            fx_n      = st.slider("Paths", 1000, 20000, 10000, step=1000, key="fx_n")

        if st.button("▶ Run FX Forward Simulation", key="fx_run"):
            with st.spinner("Simulating FX forward paths..."):
                try:
                    res = mc_fx_forward.run_fx_forward_simulation(
                        base_ccy=base_ccy, quote_ccy=quote_ccy,
                        spot=fx_spot, r_base=fx_rbase, r_quote=fx_rquote,
                        sigma=fx_sigma, tenors=fx_tenors or ["1M", "3M", "6M", "1Y"],
                        n_paths=fx_n, seed=42
                    )
                    st.dataframe(res['summary_df'], use_container_width=True)
                    for fig_key in ('forward_dist_fig', 'carry_fig', 'paths_fig', 'vol_sensitivity_fig'):
                        if fig_key in res and res[fig_key] is not None:
                            st.plotly_chart(res[fig_key], use_container_width=True)
                except Exception as e:
                    st.error(f"FX forward simulation error: {e}")

def render_scenario_tab():
    st.title("🔮 Scenario Planning & Trade Optimization")
    # Initialize session state
    if "scenarios" not in st.session_state:
        st.session_state.scenarios = []
    if "trades" not in st.session_state:
        st.session_state.trades = []
    if "curve_set" not in st.session_state:
        st.session_state.curve_set = None
    if "curve_df" not in st.session_state:
        st.session_state.curve_df = None

    # Main tabs
    tab1, tab2, tab3, tab4 = st.tabs(["Scenario Builder", "Trade Ideas", "Results", "IR Curves"])

    # ── TAB 1: SCENARIO BUILDER ──
    with tab1:
        st.subheader("Define Market Scenarios")

        col1, col2 = st.columns([2, 1])
        with col1:
            scenario_name = st.text_input("Scenario name", key="scen_name")
        with col2:
            scenario_prob = st.slider("Probability", 0.0, 1.0, 0.25, key="scen_prob")

        st.markdown("#### Asset Shocks")
        shock_cols = st.columns(4)
        shocks = {}
        assets = ["USD_CNH", "US10Y_bps", "SPX", "XAU"]
        for i, asset in enumerate(assets):
            with shock_cols[i % 4]:
                shock_val = st.number_input(f"{asset}", value=0.0, step=0.01, key=f"shock_{asset}")
                shocks[asset] = shock_val

        if st.button("Add Scenario"):
            if scenario_name:
                scenario = ScenarioShock(name=scenario_name, probability=scenario_prob, shocks=shocks)
                st.session_state.scenarios.append(scenario)
                st.success(f"Added: {scenario_name}")

        if st.session_state.scenarios:
            st.markdown("#### Active Scenarios")
            total_prob = sum(s.probability for s in st.session_state.scenarios)
            prob_warning = f"⚠️ Total probability: {total_prob:.2f}" if abs(total_prob - 1.0) > 0.01 else f"✅ Total probability: {total_prob:.2f}"
            st.caption(prob_warning)

            for i, s in enumerate(st.session_state.scenarios):
                col1, col2 = st.columns([4, 1])
                with col1:
                    st.write(f"**{s.name}** ({s.probability:.1%}) — {s.shocks}")
                with col2:
                    if st.button("Delete", key=f"del_scen_{i}"):
                        st.session_state.scenarios.pop(i)
                        st.rerun()

    # ── TAB 2: TRADE IDEAS ──
    with tab2:
        st.subheader("Add Trade Ideas")

        col1, col2, col3 = st.columns(3)
        with col1:
            trade_name = st.text_input("Trade name", key="trade_name")
        with col2:
            instrument = st.selectbox("Instrument", ["USD_CNH", "US10Y_bps", "SPX", "XAU", "EURUSD", "USDJPY"], key="instrument")
        with col3:
            asset_class = st.selectbox("Asset class", ["fx", "rates", "equity", "commodity"], key="asset_class")

        col1, col2, col3 = st.columns(3)
        with col1:
            direction = st.radio("Direction", [1, -1], format_func=lambda x: "Long" if x == 1 else "Short", key="direction")
        with col2:
            notional = st.number_input("Notional (USD)", value=1000000, step=100000, key="notional")
        with col3:
            sensitivity = st.number_input("Sensitivity", value=1.0, step=0.1, key="sensitivity")

        if st.button("Add Trade"):
            if trade_name:
                trade = TradeIdea(name=trade_name, instrument=instrument, asset_class=asset_class, 
                                direction=direction, notional=notional, sensitivity=sensitivity)
                st.session_state.trades.append(trade)
                st.success(f"Added: {trade_name}")

        if st.session_state.trades:
            st.markdown("#### Active Trades")
            for i, t in enumerate(st.session_state.trades):
                col1, col2 = st.columns([4, 1])
                with col1:
                    dir_str = "Long" if t.direction == 1 else "Short"
                    st.write(f"**{t.name}** — {dir_str} {t.instrument} @ ${t.notional:,.0f}")
                with col2:
                    if st.button("Delete", key=f"del_trade_{i}"):
                        st.session_state.trades.pop(i)
                        st.rerun()

    # ── TAB 3: RESULTS ──
    with tab3:
        st.subheader("Trade Rankings")

        if st.session_state.scenarios and st.session_state.trades:
            # Normalize probabilities without mutating session state
            import copy
            total_prob = sum(s.probability for s in st.session_state.scenarios)
            normalized_scenarios = []
            for s in st.session_state.scenarios:
                s_copy = copy.copy(s)
                s_copy.probability /= total_prob
                normalized_scenarios.append(s_copy)

            df_results = rank_trades(st.session_state.trades, normalized_scenarios)

            # Top metric
            if not df_results.empty:
                best_trade = df_results.iloc[0]
                col1, col2, col3 = st.columns(3)
                col1.metric("Best Trade", best_trade["Trade"], f"Sharpe: {best_trade['Scenario Sharpe']:.2f}")
                col2.metric("E[P&L]", f"${best_trade['E[P&L]']:,.0f}")
                col3.metric("P&L Std", f"${best_trade['P&L Std']:,.0f}")

            st.markdown("---")

            # Results table
            st.markdown("#### Ranked Trades")
            display_df = df_results[["Trade", "E[P&L]", "P&L Std", "Scenario Sharpe", "Best Scenario"]].copy()
            display_df["E[P&L]"] = display_df["E[P&L]"].apply(lambda x: f"${x:,.0f}")
            display_df["P&L Std"] = display_df["P&L Std"].apply(lambda x: f"${x:,.0f}")
            display_df["Scenario Sharpe"] = display_df["Scenario Sharpe"].apply(lambda x: f"{x:.2f}")
            st.dataframe(display_df, use_container_width=True)

            st.markdown("---")

            # Heatmap: trades × scenarios
            st.markdown("#### P&L Heatmap (Trades × Scenarios)")
            heatmap_data = []
            for _, row in df_results.iterrows():
                result = row["_result"]
                heatmap_data.append(list(result.pnl_by_scenario.values()))

            fig = go.Figure(data=go.Heatmap(
                z=heatmap_data,
                x=[s.name for s in st.session_state.scenarios],
                y=df_results["Trade"],
                colorscale="RdYlGn",
                text=[[f"${v:,.0f}" for v in row] for row in heatmap_data],
                texttemplate="%{text}",
                textfont={"size": 10}
            ))
            fig.update_layout(height=400, xaxis_title="Scenario", yaxis_title="Trade")
            st.plotly_chart(fig, use_container_width=True)

            # Bar chart: Sharpe ranking
            st.markdown("#### Scenario Sharpe Ranking")
            fig_bar = go.Figure(data=go.Bar(
                x=df_results["Trade"],
                y=df_results["Scenario Sharpe"],
                marker_color=["green" if x > 0 else "red" for x in df_results["Scenario Sharpe"]]
            ))
            fig_bar.update_layout(height=400, xaxis_title="Trade", yaxis_title="Scenario Sharpe")
            st.plotly_chart(fig_bar, use_container_width=True)
        else:
            st.warning("Add scenarios and trades to see results")

    # ── TAB 4: IR CURVES ──
    with tab4:
        st.subheader("Interest Rate Curves - HKD, USD, CNH, EUR, SGD")

        # Sidebar controls within tab
        col1, col2, col3 = st.columns([1, 1, 1])

        with col1:
            data_source = st.selectbox(
                "Data Source",
                ["Sample (Testing)", "Bloomberg API", "SQL Database", "CSV Files"],
                index=0,
                key="ir_source"
            )

        with col2:
            val_date = st.date_input("Valuation Date", value=date.today(), key="ir_date")

        with col3:
            interpolation = st.selectbox(
                "Interpolation",
                ["log_linear", "linear", "cubic"],
                index=0,
                key="ir_interp"
            )

        build_button = st.button("🔄 Build Curves", type="primary", key="build_curves")

        # Build curves on button press
        if build_button:
            with st.spinner("Building curves..."):
                try:
                    # Map selection to DataSource enum
                    source_map = {
                        "Sample (Testing)": DataSource.SAMPLE,
                        "Bloomberg API": DataSource.BLOOMBERG_API,
                        "SQL Database": DataSource.SQL,
                        "CSV Files": DataSource.CSV,
                    }
                    source = source_map[data_source]

                    # Build curves
                    curves = build_all_curves(
                        source=source,
                        val_date=val_date,
                        sql_connection="mssql+pyodbc://..." if source == DataSource.SQL else None,
                        csv_path="./csv" if source == DataSource.CSV else None
                    )

                    st.session_state.curve_set = curves
                    st.session_state.curve_df = curves.get_all_curves_dataframe()
                    st.session_state.curve_last_run = datetime.now()

                    st.success("Curves built successfully!")
                except Exception as e:
                    st.error(f"Error building curves: {e}")
                    st.session_state.curve_set = None

        # Display curves if available
        if st.session_state.curve_set is not None:
            curves = st.session_state.curve_set

            # Currency selection
            currencies = list(curves.curves.keys())
            selected_ccys = st.multiselect(
                "Select Currencies to Display",
                options=currencies,
                default=currencies,
                format_func=lambda x: x.value,
                key="ir_ccy_select"
            )

            # Color map
            color_map = {
                Currency.HKD: "#1f77b4",
                Currency.USD: "#ff7f0e",
                Currency.CNH: "#2ca02c",
                Currency.EUR: "#d62728",
                Currency.SGD: "#9467bd",
            }

            tenors_list = ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "30Y"]

            # Zero Rate Curves
            st.markdown("### Zero Rate Curves")

            fig_zero = go.Figure()
            for ccy in selected_ccys:
                curve = curves.get_curve(ccy)
                if curve:
                    zero_rates = []
                    for tenor in tenors_list:
                        try:
                            rate = curve.get_zero_rate_tenor(tenor) * 100
                            zero_rates.append(rate)
                        except Exception:
                            zero_rates.append(None)

                    fig_zero.add_trace(go.Scatter(
                        x=tenors_list,
                        y=zero_rates,
                        mode="lines+markers",
                        name=ccy.value,
                        line=dict(color=color_map.get(ccy, None), width=2),
                        marker=dict(size=8),
                        hovertemplate=f"{ccy.value}: %{{y:.4f}}%<extra></extra>",
                    ))

            fig_zero.update_layout(
                height=450,
                xaxis_title="Tenor",
                yaxis_title="Zero Rate (%)",
                legend_title="Currency",
                hovermode="x unified",
            )

            st.plotly_chart(fig_zero, use_container_width=True)

            # Forward Rates Chart
            st.markdown("### Forward Rates")

            fwd_matrix = curves.get_forward_rates_matrix(tenors_list)

            fig_fwd = go.Figure()
            for ccy in selected_ccys:
                row = fwd_matrix[fwd_matrix["Currency"] == ccy.value]
                if not row.empty:
                    fwd_cols = [col for col in fwd_matrix.columns if col.startswith("Fwd_")]
                    fwd_values = row[fwd_cols].values[0]

                    fig_fwd.add_trace(go.Scatter(
                        x=tenors_list,
                        y=fwd_values,
                        mode="lines+markers",
                        name=ccy.value,
                        line=dict(color=color_map.get(ccy, None), width=2),
                        marker=dict(size=8),
                    ))

            fig_fwd.update_layout(
                height=400,
                xaxis_title="Tenor",
                yaxis_title="Forward Rate (%)",
                legend_title="Currency",
                hovermode="x unified",
            )

            st.plotly_chart(fig_fwd, use_container_width=True)

            # Two column layout for differentials and carry matrix
            col_diff, col_carry = st.columns(2)

            with col_diff:
                st.markdown("### IR Differentials (vs USD)")
                diff_data = []
                for ccy in currencies:
                    if ccy != Currency.USD:
                        try:
                            diff_1y = get_interest_rate_differential(curves, Currency.USD, ccy, "1Y") * 100
                            diff_5y = get_interest_rate_differential(curves, Currency.USD, ccy, "5Y") * 100
                            diff_10y = get_interest_rate_differential(curves, Currency.USD, ccy, "10Y") * 100
                            diff_data.append({
                                "Currency": ccy.value,
                                "1Y (%)": f"{diff_1y:+.4f}",
                                "5Y (%)": f"{diff_5y:+.4f}",
                                "10Y (%)": f"{diff_10y:+.4f}",
                            })
                        except Exception:
                            diff_data.append({"Currency": ccy.value, "1Y (%)": "N/A", "5Y (%)": "N/A", "10Y (%)": "N/A"})

                if diff_data:
                    st.dataframe(pd.DataFrame(diff_data), use_container_width=True, hide_index=True)

            with col_carry:
                st.markdown("### Carry Trade Matrix (1Y)")
                carry_matrix = []
                for ccy1 in currencies:
                    row = {"Currency": ccy1.value}
                    for ccy2 in currencies:
                        if ccy1 != ccy2:
                            try:
                                diff = get_interest_rate_differential(curves, ccy1, ccy2, "1Y") * 100
                                row[ccy2.value] = round(diff, 2)
                            except Exception:
                                row[ccy2.value] = None
                        else:
                            row[ccy2.value] = 0.0
                    carry_matrix.append(row)

                carry_df = pd.DataFrame(carry_matrix).set_index("Currency")

                fig_heatmap = go.Figure(data=go.Heatmap(
                    z=carry_df.values,
                    x=carry_df.columns,
                    y=carry_df.index,
                    colorscale="RdYlGn",
                    center=dict(z=0),
                    text=carry_df.values,
                    texttemplate="%{text:.2f}%",
                    textfont={"size": 10},
                    hovertemplate="Long %{y} vs %{x}: %{text:.2f}%<extra></extra>",
                ))
                fig_heatmap.update_layout(height=350, margin=dict(l=100, r=50))
                st.plotly_chart(fig_heatmap, use_container_width=True)

            # Detailed Curve Data
            st.markdown("### Detailed Curve Data")
            if st.session_state.curve_df is not None:
                display_df = st.session_state.curve_df[
                    st.session_state.curve_df["Currency"].isin([ccy.value for ccy in selected_ccys])
                ].copy()

                display_df["ZeroRatePct"] = display_df["ZeroRatePct"].apply(lambda x: f"{x:.4f}")
                display_df["ForwardRatePct"] = display_df["ForwardRatePct"].apply(lambda x: f"{x:.4f}")
                display_df["DiscountFactor"] = display_df["DiscountFactor"].apply(lambda x: f"{x:.6f}")

                st.dataframe(
                    display_df[["Currency", "Tenor", "ZeroRatePct", "ForwardRatePct", "DiscountFactor"]],
                    use_container_width=True,
                    hide_index=True
                )

            # Last run timestamp
            if st.session_state.get("curve_last_run"):
                st.caption(f"Curves built: {st.session_state.curve_last_run.strftime('%Y-%m-%d %H:%M:%S')}")

        else:
            st.info("Click '🔄 Build Curves' to generate interest rate curves.")

            st.markdown("""
            **Supported Currencies:** HKD, USD, CNH, EUR, SGD

            **Data Sources:**
            - Sample: Hypothetical rates for testing
            - Bloomberg API: Real-time market data
            - SQL Database: Pre-stored rates
            - CSV Files: Manual rate loading
            """)

def _llm_call(messages: list, model: str, temperature: float, max_tokens: int, api_key: str, base_url: str):
    """Make a streaming call to the OpenAI-compatible MiniMax API."""
    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url=base_url)
    stream = client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        stream=True,
    )
    return stream


def _execute_llm_tool(user_msg: str) -> tuple[str, str]:
    """
    Parse a user message for embedded tool requests and execute them.
    Returns (tool_result_text, remaining_message).
    Tools: list_tables, load_series <ticker> <days>, query_db <sql>
    """
    import re
    result_parts = []
    msg = user_msg

    # list_tables
    if "list_tables" in msg.lower() or "show tables" in msg.lower():
        try:
            tables = get_cached_tables()
            lines = [f"**Databases & Tables:**"]
            for db, tabs in tables.items():
                lines.append(f"- **{db}**: {', '.join(tabs[:20])}" + (" ..." if len(tabs) > 20 else ""))
            result_parts.append("\n".join(lines))
        except Exception as e:
            result_parts.append(f"Error listing tables: {e}")

    # load_series <ticker> <days> — ticker may contain spaces (e.g. "CNH Curncy")
    m = re.search(r"load_series\s+(.+?)\s+(\d+)\s*$", msg, re.IGNORECASE)
    if m:
        ticker, days = m.group(1).strip(), int(m.group(2).strip())
        try:
            import datetime as _dt
            from s_data_load import s_data_load as sdl
            df = sdl.load_sql(ticker, _dt.datetime.now() - _dt.timedelta(days=int(days)), _dt.datetime.now(), "D")
            if df is not None and not df.empty:
                result_parts.append(f"**Loaded {ticker} ({days}d):**\n```\n{df.tail(10).to_string()}\n```")
            else:
                result_parts.append(f"No data returned for {ticker}")
        except Exception as e:
            result_parts.append(f"Error loading {ticker}: {e}")

    # query_db <sql> — multiline SQL supported
    m = re.search(r"query_db\s+(.+)", msg, re.IGNORECASE | re.DOTALL)
    if m:
        sql = m.group(1).strip().rstrip(";")
        if any(kw in sql.upper() for kw in ["DROP", "DELETE", "INSERT", "UPDATE", "ALTER", "CREATE", "GRANT"]):
            result_parts.append("❌ Only SELECT queries are allowed.")
        else:
            try:
                engine = create_engine(f"{sql_maria}market_data", echo=False)
                df = pd.read_sql(sql, engine)
                engine.dispose()
                result_parts.append(f"**Query Result ({len(df)} rows):**\n```\n{df.head(20).to_string()}\n```")
            except Exception as e:
                result_parts.append(f"SQL Error: {e}")

    return "\n\n".join(result_parts) if result_parts else "", msg


LLM_SYSTEM_PROMPT = """You are a senior **Macro Finance Analyst** assistant with access to real-time market data infrastructure.

You have access to the following tools (triggered by user requests):
- **list_tables** → show available databases and tables
- **load_series <ticker> <days>** → e.g. "load_series CNH Curncy 365" → returns recent OHLCV data
- **query_db <SQL>** → e.g. "query_db SELECT * FROM `CNYMUSD Index` LIMIT 10" → returns SQL result

Bloomberg terminal is connected at localhost:8194. MariaDB is available for historical SQL queries.

When the user asks about:
- FX rates → use CNH Curncy, USDJPY, EURUSD, GBPUSD, etc.
- China Macro → use .SCSBA Index, CNRR007 Index, HI1 Index
- Rates → use USGG2YR Index, USGG10YR Index, USSW10 Curncy
- Commodities → use XAU Curncy (gold), XAG Curncy (silver), CO1 Comdty (oil)

Always format outputs clearly: use tables, bullet points, and headings.
If you need to run a tool, execute it by embedding the command in your response and the system will handle it.
"""


def _llm_summarize(text: str, api_key: str, base_url: str, model: str) -> str:
    """Use MiniMax to summarize an article."""
    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url=base_url)
    prompt = (
        "You are a financial research assistant. Summarize the following article "
        "in exactly 3 bullet points, each max 30 words. Focus on key market insights.\n\n"
        + text[:4000]
    )
    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=300,
        )
        return resp.choices[0].message.content.strip()
    except Exception as e:
        return f"Summary unavailable: {e}"


def _fetch_article(url: str) -> tuple[str, str, str]:
    """Fetch article title, date, and text from a URL. Returns (title, date_str, content)."""
    try:
        import requests
        from bs4 import BeautifulSoup
        headers = {"User-Agent": "Mozilla/5.0 (compatible; MarketReader/1.0)"}
        resp = requests.get(url, headers=headers, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        title = soup.title.string.strip() if soup.title else url
        date_str = ""
        date_tag = soup.find("time") or soup.find("span", attrs={"dateTime": True})
        if date_tag:
            date_str = date_tag.get("datetime", "") or date_tag.get_text(strip=True)
        # Remove script/style tags
        for tag in soup(["script", "style", "nav", "header", "footer", "aside"]):
            tag.decompose()
        paragraphs = soup.find_all("p")
        content = " ".join(p.get_text(strip=True) for p in paragraphs if len(p.get_text(strip=True)) > 50)
        return title, date_str, content[:8000]
    except Exception as e:
        return url, "", f"Fetch error: {e}"


OBSIDIAN_FILE = r"u:\pythonN\obsidian\news_records.jsonl"
OBSIDIAN_TAGS = ["FX", "Rates", "Equity", "Commodity", "Macro", "Credit", "Crypto", "Other"]


def _load_articles() -> list:
    if not os.path.exists(OBSIDIAN_FILE):
        return []
    articles = []
    try:
        with open(OBSIDIAN_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        articles.append(json.loads(line))
                    except Exception:
                        pass
    except Exception:
        pass
    return list(reversed(articles))


def _save_article(article: dict):
    with open(OBSIDIAN_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(article, ensure_ascii=False) + "\n")


def _delete_article(article_id: str):
    articles = _load_articles()
    articles = [a for a in articles if a.get("id") != article_id]
    with open(OBSIDIAN_FILE, "w", encoding="utf-8") as f:
        for a in articles:
            f.write(json.dumps(a, ensure_ascii=False) + "\n")


def render_obsidian_tab():
    import uuid
    st.markdown('<p class="pika-section">📓 Obsidian News Vault</p>', unsafe_allow_html=True)

    articles = _load_articles()

    # ── Add Article ─────────────────────────────────────────────
    with st.expander("➕ Add Article", expanded=False):
        url = st.text_input("Article URL", key="obs_url", placeholder="https://...")
        col_fetch, col_tag = st.columns([3, 1])
        with col_fetch:
            fetch_btn = st.button("🔍 Fetch & Save", key="obs_fetch")
        with col_tag:
            selected_tag = st.selectbox("Tag", OBSIDIAN_TAGS, key="obs_tag")

        if fetch_btn and url:
            with st.spinner("Fetching article..."):
                title, date_str, content = _fetch_article(url)
                if content:
                    article = {
                        "id": str(uuid.uuid4())[:8],
                        "url": url,
                        "title": title,
                        "date": date_str,
                        "content": content,
                        "summary": "",
                        "tags": [selected_tag],
                        "saved_at": pd.Timestamp.now().isoformat(),
                    }
                    _save_article(article)
                    st.success(f"Saved: {title[:60]}")
                    st.rerun()
                else:
                    st.error("Could not fetch article content.")

    # ── Search & Filter ─────────────────────────────────────────
    st.markdown("**Saved Articles**")
    search_col, filter_col, export_col = st.columns([3, 1, 1])
    with search_col:
        search = st.text_input("🔍 Search", key="obs_search", placeholder="Keyword search...")
    with filter_col:
        tag_filter = st.selectbox("Filter by tag", ["All"] + OBSIDIAN_TAGS, key="obs_filter")
    with export_col:
        st.download_button(
            "📥 Export CSV",
            data=pd.DataFrame(articles).to_csv(index=False) if articles else "",
            file_name="news_records.csv",
            mime="text/csv",
            key="obs_export_csv",
            disabled=not bool(articles),
        )

    # Filter articles
    filtered = articles
    if search:
        q = search.lower()
        filtered = [a for a in filtered if q in a.get("title", "").lower() or q in a.get("content", "").lower()]
    if tag_filter != "All":
        filtered = [a for a in filtered if tag_filter in a.get("tags", [])]

    st.caption(f"{len(filtered)} article(s)")

    # ── Article list ────────────────────────────────────────────
    if not filtered:
        st.info("No articles yet. Add one above or adjust your search.")

    art_ids = [a["id"] for a in filtered]
    selected_ids = st.session_state.get("obs_selected", [])

    for article in filtered:
        aid = article["id"]
        tag_badges = " ".join(f"`{t}`" for t in article.get("tags", []))
        with st.container():
            col_art, col_del = st.columns([5, 1])
            with col_art:
                checked = aid in selected_ids
                cb = st.checkbox(
                    f"{article['title'][:80]}{'…' if len(article['title']) > 80 else ''} "
                    f"| {article.get('date', 'N/A')} | {tag_badges}",
                    value=checked,
                    key=f"art_cb_{aid}",
                )
            with col_del:
                if st.button("🗑️", key=f"del_{aid}"):
                    _delete_article(aid)
                    st.rerun()

            if checked or aid in selected_ids:
                if aid not in selected_ids:
                    selected_ids.append(aid)
                    st.session_state.obs_selected = selected_ids
                st.markdown(f"**📄 {article['title']}**")
                st.markdown(f"`{article.get('date', 'N/A')}` · [Link]({article['url']})")
                st.markdown(f"**Content:**\n{article.get('content', '')[:1000]}{'…' if len(article.get('content', '')) > 1000 else ''}")

                # Summary
                if article.get("summary"):
                    st.markdown(f"**💬 LLM Summary:**\n_{article['summary']}_")
                else:
                    if st.button(f"🧠 Summarize with LLM", key=f"sum_{aid}"):
                        with st.spinner("Summarizing..."):
                            summary = _llm_summarize(
                                article.get("content", ""),
                                api_key=st.session_state.get("llm_api_key", MINIMAX_API_KEY),
                                base_url=st.session_state.get("llm_base_url", MINIMAX_BASE_URL),
                                model=st.session_state.get("llm_model", MINIMAX_MODEL),
                            )
                            # Update in file
                            allArts = _load_articles()
                            for a in allArts:
                                if a["id"] == aid:
                                    a["summary"] = summary
                            with open(OBSIDIAN_FILE, "w", encoding="utf-8") as f:
                                for a in allArts:
                                    f.write(json.dumps(a, ensure_ascii=False) + "\n")
                            st.rerun()
                st.markdown("---")


def render_cfets_tab():
    """Render the CFETS China Fixing Model tab with 3-component parity model."""
    from src.pricing import bfix_engine
    from datetime import datetime, time
    from scipy import stats as scipy_stats

    st.title("🇨🇳 CFETS Model")
    st.caption("人民币兑美元中间价形成机制: 市场供需 + 篮子稳定 + 逆周期因子")

    cfets_tabs = st.tabs(["📊 Market Status", "🧮 Basket Calculator", "🎯 Parity Predictions", "📈 Sensitivity & CCF"])

    with cfets_tabs[0]:
        st.subheader("Market Status")
        status = bfix_engine.determine_market_status()
        now = datetime.now()

        col1, col2, col3 = st.columns(3)
        with col1:
            status_color = "#00c853" if status == "OPEN" else "#ff9f1c" if status == "PRE" else "#1f77b4"
            st.markdown(f"**Status:** <span style='color:{status_color};font-size:1.5rem'>{status}</span>", unsafe_allow_html=True)
        with col2:
            st.metric("Current Time", now.strftime("%H:%M:%S"))
        with col3:
            session_map = {"PRE": "Pre-Market", "OPEN": "Regular Session", "AFT": "After Hours"}
            st.metric("Session", session_map.get(status, "Unknown"))

        st.markdown("---")
        st.markdown("**Session Hours (China Time)**")
        sess_data = [
            {"Session": "After Hours (AFT)", "Start": "16:30", "End": "03:00"},
            {"Session": "Pre-Market (PRE)", "Start": "03:00", "End": "09:30"},
            {"Session": "Regular Session (OPEN)", "Start": "09:30", "End": "16:30"},
        ]
        st.dataframe(pd.DataFrame(sess_data), use_container_width=True, hide_index=True)

        st.markdown("---")
        st.markdown("**3-Component CFETS Model**")
        st.markdown("""
        | Component | Formula |
        |-----------|---------|
        | **Market Factor (市场供需)** | `(Close_t-1 - Parity_t-1) × weight_a` |
        | **Basket Factor (篮子稳定)** | `(CFETS_stable - Parity_t-1) × weight_b` |
        | **CCF (逆周期因子)** | `(Close_t-1 - Mid_t-1 - Basket_Change × β) / λ` |
        """)

    with cfets_tabs[1]:
        st.subheader("CFETS Basket Calculator")
        st.caption("Calculate intraday basket change based on CFETS weightings")

        weights = bfix_engine.BASKET_WEIGHTS
        ccy_list = list(weights.keys())

        st.markdown("**Basket Component Weights**")
        wdf = pd.DataFrame([{"Currency": k, "Weight (%)": round(v*100, 2)} for k, v in weights.items()])
        st.dataframe(wdf.set_index("Currency"), use_container_width=True)

        st.markdown("---")
        
        st.markdown("**BFIX Data Controls**")
        c1, c2, c3 = st.columns([1, 1, 2])
        with c1:
            target_date = st.date_input("Target Date", value=datetime.today().date(), key="cfets_bfix_date")
        with c2:
            st.write("")
            load_db = st.button("📥 Load from SQL", key="cfets_load_db", use_container_width=True)
        with c3:
            st.write("")
            update_bbg = st.button("🔄 Fetch from Bloomberg", key="cfets_update_bbg", use_container_width=True)

        if update_bbg:
            with st.spinner("Fetching BFIX from Bloomberg (F043 & F193)..."):
                success = bfix_engine.update_bfix_db(target_date)
                if success:
                    st.success(f"Successfully updated SQL database for {target_date}!")
                    # Auto load after fetch
                    st.session_state.cfets_bfix_prices = bfix_engine.load_bfix_from_db(target_date)
                    st.session_state.cfets_bfix_data_loaded = target_date
                else:
                    st.error("Failed to fetch from Bloomberg. Please check capacity/connection.")

        if load_db:
            db_data = bfix_engine.load_bfix_from_db(target_date)
            if db_data:
                st.session_state.cfets_bfix_prices = db_data
                st.session_state.cfets_bfix_data_loaded = target_date
                st.success(f"Loaded prices from SQL for {target_date}")
            else:
                st.warning("No data in SQL for this date. Click 'Fetch from Bloomberg'.")

        db_prices = st.session_state.get('cfets_bfix_prices', {})

        st.markdown("---")
        st.markdown("**Price Input**")

        num_cols = 4
        rows = [ccy_list[i:i+num_cols] for i in range(0, len(ccy_list), num_cols)]

        base_prices = {}
        current_prices = {}

        for row in rows:
            cols = st.columns(num_cols)
            for i, ccy in enumerate(row):
                with cols[i]:
                    ccy_data = db_prices.get(ccy, {})
                    default_base = float(ccy_data.get('base', 1.0))
                    default_curr = float(ccy_data.get('curr', 1.0))
                    is_ndf = ccy_data.get('ndf', False)
                    
                    label = f"**{ccy}** ({weights[ccy]*100:.2f}%)"
                    if is_ndf:
                        label += " <span style='color:#ff9f1c;font-size:0.8em;'>(NDF)</span>"
                        
                    st.markdown(label, unsafe_allow_html=True)
                    base_prices[ccy] = st.number_input(f"Base {ccy}", value=default_base, format="%.6f", key=f"cfets_base_{ccy}")
                    current_prices[ccy] = st.number_input(f"Current {ccy}", value=default_curr, format="%.6f", key=f"cfets_curr_{ccy}")

        if st.button("Calculate Basket Change", key="cfets_calc_basket", type="primary"):
            basket_change = bfix_engine.calculate_basket_change(current_prices, base_prices)
            st.session_state.cfets_basket_change = basket_change
            st.success(f"Basket Change: **{basket_change:+.2f} bps**")

            contrib_data = []
            for ccy in ccy_list:
                if ccy in current_prices and ccy in base_prices and base_prices[ccy] != 0:
                    comp_return = (current_prices[ccy] / base_prices[ccy]) ** weights[ccy]
                    contrib = (comp_return - 1) * 10000
                    contrib_data.append({"Currency": ccy, "Contribution (bps)": round(contrib, 4)})

            st.markdown("**Component Contributions**")
            cdf = pd.DataFrame(contrib_data)
            if not cdf.empty:
                fig = go.Figure(go.Bar(x=cdf["Currency"], y=cdf["Contribution (bps)"],
                                        marker_color=["green" if x >= 0 else "red" for x in cdf["Contribution (bps)"]]))
                fig.update_layout(template="plotly_white", height=350, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
                st.plotly_chart(fig, use_container_width=True)

    with cfets_tabs[2]:
        st.subheader("Parity Predictions (3-Component Model)")
        st.caption("中间价 = 市场供需 + 篮子稳定 + 逆周期因子")

        col1, col2, col3 = st.columns(3)
        with col1:
            prev_close = st.number_input("Prev Close (上日收盘价)", value=7.2500, format="%.4f", key="cfets_prev_close")
        with col2:
            prev_mid = st.number_input("Prev Mid (上日中间价)", value=7.2500, format="%.4f", key="cfets_prev_mid")
        with col3:
            cfets_stable = st.number_input("CFETS Stable (篮子稳定汇率)", value=7.2400, format="%.4f", key="cfets_cfets_stable")

        basket_change = st.session_state.get("cfets_basket_change", 0.0)
        basket_change_input = st.number_input("Basket Change (bps)", value=float(basket_change), format="%.2f", key="cfets_basket_change")

        st.markdown("---")
        st.markdown("**3-Component Coefficients**")

        coef_col1, coef_col2, coef_col3 = st.columns(3)
        with coef_col1:
            st.markdown("**Market Factor**")
            weight_a = st.number_input("weight_a (市场权重)", value=1.0, format="%.4f", key="cfets_weight_a")
        with coef_col2:
            st.markdown("**Basket Factor**")
            weight_b = st.number_input("weight_b (篮子权重)", value=1.0, format="%.4f", key="cfets_weight_b")
            beta_cfets = st.number_input("beta (调整系数)", value=1.0, format="%.4f", key="cfets_beta")
        with coef_col3:
            st.markdown("**Implied CCF Target**")
            target_parity = st.number_input("Target Parity (当日中间价)", value=float(prev_mid), format="%.4f", key="cfets_target_parity")

        if st.button("Compute Parity Prediction", key="cfets_compute", type="primary"):
            market_contribution_bps = (prev_close - prev_mid) * weight_a * 10000.0
            basket_contribution_bps = (cfets_stable - prev_mid) * weight_b * beta_cfets * 10000.0
            
            predicted_parity = prev_mid + (market_contribution_bps + basket_contribution_bps) / 10000.0
            ccf_bps = (target_parity - predicted_parity) * 10000.0

            st.markdown("---")
            st.markdown("**Prediction Result**")

            r1, r2, r3, r4 = st.columns(4)
            with r1:
                st.metric("Predicted/Target Parity", f"{target_parity:.4f}", delta=f"{((target_parity/prev_mid)-1)*10000:+.2f} bps")
            with r2:
                st.metric("Market Factor (市场)", f"{market_contribution_bps:+.2f} bps", delta=None)
            with r3:
                st.metric("Basket Factor (篮子)", f"{basket_contribution_bps:+.2f} bps", delta=None)
            with r4:
                st.metric("CCF (逆周期)", f"{ccf_bps:+.2f} bps", delta=None)

            comp_df = pd.DataFrame([
                {"Component": "Market (市场供需)", "Value (bps)": round(market_contribution_bps, 2), "Formula": "(Close-Prev)×a×10000"},
                {"Component": "Basket (篮子稳定)", "Value (bps)": round(basket_contribution_bps, 2), "Formula": "(CFETS_stable-Prev)×b×β"},
                {"Component": "CCF (逆周期)", "Value (bps)": round(ccf_bps, 2), "Formula": "Target - Predicted"},
                {"Component": "Total ΔParity", "Value (bps)": round(market_contribution_bps+basket_contribution_bps+ccf_bps, 2), "Formula": "Sum"},
            ])
            st.dataframe(comp_df.set_index("Component"), use_container_width=True)

            fig = go.Figure(go.Bar(
                x=["Market", "Basket", "CCF"],
                y=[market_contribution_bps, basket_contribution_bps, ccf_bps],
                marker_color=["#00d2ff", "#ff9f1c", "#ff1744"]
            ))
            fig.update_layout(template="plotly_white", height=300, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                            title="3-Component Breakdown (bps)")
            st.plotly_chart(fig, use_container_width=True)

    with cfets_tabs[3]:
        st.subheader("Sensitivity & CCF Analysis")
        st.caption("Sensitivity analysis to determine Counter-Cyclical Factor (CCF)")

        available_dbs = get_databases()
        default_db = "daily_data" if "daily_data" in available_dbs else available_dbs[0] if available_dbs else None

        if default_db:
            tables = get_tables(default_db)
            fixing_tables = [t for t in tables if "fix" in t.lower() or "cnh" in t.lower() or "cny" in t.lower()]

            col_db, col_tbl = st.columns(2)
            with col_db:
                selected_db = st.selectbox("Database", available_dbs, index=available_dbs.index(default_db) if default_db in available_dbs else 0, key="cfets_hist_db")
            with col_tbl:
                if fixing_tables:
                    selected_table = st.selectbox("Fixing Table", fixing_tables, key="cfets_hist_table")
                else:
                    selected_table = st.selectbox("Fixing Table", tables, key="cfets_hist_table") if tables else None

            rolling_window = st.selectbox("Rolling Window", [5, 10, 21, 60], index=2, key="cfets_rolling_window")

            if selected_table and st.button("Load & Analyze", key="cfets_load_hist", type="primary"):
                with st.spinner("Loading historical data..."):
                    df_hist = get_table_data(selected_db, selected_table, limit=1000)

                if not df_hist.empty:
                    st.success(f"Loaded {len(df_hist)} rows")

                    price_cols = [c for c in df_hist.columns if c not in ['datetime', 'volume']]
                    st.markdown("**Available Columns:**")
                    st.write(list(df_hist.columns))

                    if len(df_hist) >= rolling_window:
                        df_sorted = df_hist.sort_index()

                        rolling_beta = []
                        rolling_ccf = []
                        rolling_r2 = []

                        for i in range(rolling_window, len(df_sorted)):
                            window = df_sorted.iloc[i-rolling_window:i]

                            if 'Fixing_Change' in window.columns and 'Basket_Change' in window.columns:
                                y = window['Fixing_Change'].dropna()
                                x = window['Basket_Change'].dropna()
                                common_idx = y.index.intersection(x.index)

                                if len(common_idx) >= 10:
                                    x_vals = x.loc[common_idx].values
                                    y_vals = y.loc[common_idx].values
                                    slope, intercept, r_value, p_value, std_err = scipy_stats.linregress(x_vals, y_vals)
                                    rolling_beta.append(slope)
                                    rolling_r2.append(r_value**2)

                                    if 'Prev_Mid' in window.columns:
                                        prev_close = window['Close'].iloc[-2] if 'Close' in window.columns else 0
                                        # Fixing_t is the actual parity today. If not explicitly in df, y_vals[-1] + prev_mid usually approximates it
                                        # But intercept captures the residual (CCF) directly if regressions are in bps
                                        rolling_ccf.append(intercept)
                                    else:
                                        rolling_ccf.append(intercept)
                                else:
                                    rolling_beta.append(np.nan)
                                    rolling_ccf.append(np.nan)
                                    rolling_r2.append(np.nan)
                            else:
                                rolling_beta.append(np.nan)
                                rolling_ccf.append(np.nan)
                                rolling_r2.append(np.nan)

                        dates_idx = df_sorted.index[rolling_window:]

                        reg_df = pd.DataFrame({
                            'Rolling_Beta': rolling_beta,
                            'Rolling_CCF': rolling_ccf,
                            'Rolling_R2': rolling_r2
                        }, index=dates_idx)

                        st.markdown("---")
                        st.markdown("**Rolling Regression Results**")

                        fig_reg = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.05,
                                               subplot_titles=["Rolling Beta (Basket Sensitivity)", "Rolling CCF (逆周期因子)", "Rolling R²"])
                        fig_reg.add_trace(go.Scatter(x=reg_df.index, y=reg_df['Rolling_Beta'], mode='lines', name='Beta', line=dict(color='#00d2ff')), row=1, col=1)
                        fig_reg.add_trace(go.Scatter(x=reg_df.index, y=reg_df['Rolling_CCF'], mode='lines', name='CCF', line=dict(color='#ff1744')), row=2, col=1)
                        fig_reg.add_trace(go.Scatter(x=reg_df.index, y=reg_df['Rolling_R2'], mode='lines', name='R²', line=dict(color='#00c853')), row=3, col=1)
                        fig_reg.update_layout(template="plotly_white", height=600, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
                        st.plotly_chart(fig_reg, use_container_width=True)

                        st.markdown("**CCF Statistics**")
                        ccf_stats = pd.DataFrame({
                            "Metric": ["Mean", "Std", "Min", "Max", "Latest"],
                            "CCF (bps)": [
                                f"{np.nanmean(rolling_ccf):.2f}",
                                f"{np.nanstd(rolling_ccf):.2f}",
                                f"{np.nanmin(rolling_ccf):.2f}",
                                f"{np.nanmax(rolling_ccf):.2f}",
                                f"{rolling_ccf[-1]:.2f}" if not np.isnan(rolling_ccf[-1]) else "N/A"
                            ],
                            "Beta": [
                                f"{np.nanmean(rolling_beta):.4f}",
                                f"{np.nanstd(rolling_beta):.4f}",
                                f"{np.nanmin(rolling_beta):.4f}",
                                f"{np.nanmax(rolling_beta):.4f}",
                                f"{rolling_beta[-1]:.4f}" if not np.isnan(rolling_beta[-1]) else "N/A"
                            ]
                        }).set_index("Metric")
                        st.dataframe(ccf_stats, use_container_width=True)

                        st.markdown("---")
                        st.markdown("**Shock Sensitivity Analysis**")
                        shock_col1, shock_col2 = st.columns(2)
                        with shock_col1:
                            shock_basket = st.number_input("Basket Shock (bps)", value=10.0, format="%.1f", key="cfets_shock_basket")
                        with shock_col2:
                            shock_ccf = st.number_input("CCF Shock (bps)", value=5.0, format="%.1f", key="cfets_shock_ccf")

                        shock_impact_basket = shock_basket * (np.nanmean(rolling_beta) if not np.isnan(np.nanmean(rolling_beta)) else 1.0)
                        shock_impact_ccf = shock_ccf

                        s1, s2 = st.columns(2)
                        with s1:
                            st.metric("Basket Shock Impact on Parity", f"{shock_impact_basket:+.2f} bps")
                        with s2:
                            st.metric("CCF Shock Impact on Parity", f"{shock_impact_ccf:+.2f} bps")
                    else:
                        st.info(f"Need at least {rolling_window} data points for rolling regression. Loaded: {len(df_hist)}")
                else:
                    st.warning("No data loaded")
        else:
            st.warning("No database available. Please connect to MariaDB.")


def render_signal_radar_tab():
    """🎯 Signal Radar — Quantitative Signal Generation, Tracking & Performance."""
    from src.strategies import signal_engine as se
    from src.strategies import signal_db as sd
    from src.strategies import signal_planner as spl
    import plotly.express as px

    st.title("🎯 Signal Radar")
    st.caption("Quantitative systematic signals across G10 FX, Asia Equities & Commodities")

    # Ensure DB is initialized
    try:
        sd.init_db()
    except Exception:
        pass

    sig_tabs = st.tabs(["📊 Signal Generator", "📡 Signal Monitor", "📈 Performance", "🔮 → Scenario Planner", "📡 IRS & FX Signals"])

    # ── Sub-tab 1: Signal Generator ───────────────────────────────────────
    with sig_tabs[0]:
        st.subheader("Signal Generator")

        c1, c2, c3 = st.columns([1, 1, 1])
        with c1:
            universes_sel = st.multiselect(
                "Universes",
                list(se.UNIVERSES.keys()),
                default=["G10 FX", "Asia Equities", "Commodities"],
                key="sig_universe"
            )
        with c2:
            min_conf = st.slider("Min Confidence", 0.0, 1.0, 0.6, 0.05, key="sig_min_conf")
        with c3:
            st.write("")
            st.write("")
            run_btn = st.button("🚀 Run Signals", type="primary", use_container_width=True)

        selected_universes = {k: se.UNIVERSES[k] for k in universes_sel} if universes_sel else se.UNIVERSES

        if run_btn:
            with st.spinner("Running all 7 strategies across selected universes..."):
                engine = se.SignalEngine(min_confidence=min_conf)
                signals = engine.run_all_strategies(universes=selected_universes)

                if signals:
                    # Save to DB
                    saved = sd.save_signals_batch(signals)
                    st.success(f"Generated {len(signals)} signals (saved {saved} to DB)")

                    # Display table
                    df_disp = engine.get_signals_df(signals)
                    st.dataframe(
                        df_disp,
                        use_container_width=True,
                        hide_index=False
                    )

                    # Color direction
                    def dir_color(d):
                        return "🟢" if d == "long" else "🔴" if d == "short" else "⚪"
                    st.info(f"Long: {sum(1 for s in signals if s.direction=='long')}, Short: {sum(1 for s in signals if s.direction=='short')}")
                else:
                    st.info("No signals generated. Try lowering confidence threshold.")

        # Strategy info
        with st.expander("📖 Strategy Definitions"):
            st.markdown("""
            | Strategy | Entry Logic |
            |----------|-------------|
            | **Momentum** | Price > 60d MA + 1σ → Long; < 60d MA - 1σ → Short |
            | **ZScore** | 252d Z-score > +2σ → Short (overbought); < -2σ → Long (oversold) |
            | **RSI** | RSI(14) < 30 → Long; > 70 → Short |
            | **Carry** | Annualized return > 50bps threshold → Long; < -50bps → Short |
            | **VolRegime** | Realized vol > 1.2× fair vol → Short; < 0.83× → Long |
            | **Correlation** | Pair correlation diverges > 0.3 from mean → Signal |
            | **Seasonality** | CNY months (Mar/Jun/Sep/Nov/Dec) / FOMC weeks → Elevated signal probability |
            """)

    # ── Sub-tab 2: Signal Monitor ──────────────────────────────────────────
    with sig_tabs[1]:
        st.subheader("Signal Monitor — Active Signals")

        active = sd.get_active_signals()
        if active.empty:
            st.info("No active signals. Run Signal Generator first.")
        else:
            st.dataframe(active, use_container_width=True, hide_index=True)

            st.markdown("**Close a Signal**")
            close_col1, close_col2, close_col3 = st.columns([2, 1, 1])
            with close_col1:
                sid_close = st.selectbox("Signal ID", active['signal_id'].tolist(), key="close_sig_id")
            with close_col2:
                exit_px = st.number_input("Exit Price", value=1.0, format="%.4f", key="close_exit_px")
            with close_col3:
                exit_reason = st.selectbox("Exit Reason", ["target", "stop", "time", "manual"], key="close_exit_reason")

            if st.button("✅ Close Signal", key="close_signal_btn"):
                ok = sd.close_signal(sid_close, exit_px, exit_reason)
                if ok:
                    st.success(f"Signal {sid_close[:8]}... closed at {exit_px}")
                    st.rerun()
                else:
                    st.error("Failed to close signal.")

    # ── Sub-tab 3: Performance ───────────────────────────────────────────
    with sig_tabs[2]:
        st.subheader("Strategy Performance")

        perf = sd.get_strategy_performance()
        if perf.empty:
            st.info("No performance data yet. Close some signals first.")
        else:
            st.dataframe(perf, use_container_width=True, hide_index=True)

        st.markdown("**Equity Curve (Cumulative P&L)**")
        eq_df = sd.get_equity_curve(days=90)
        if eq_df.empty:
            st.info("No closed trades yet.")
        else:
            fig = px.line(eq_df, x='date', y='cum_pnl_bps', title="Cumulative P&L (bps)")
            fig.update_layout(template="plotly_white", height=350,
                             paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
            st.plotly_chart(fig, use_container_width=True)

    # ── Sub-tab 4: Signal → Scenario Planner ────────────────────────────────
    with sig_tabs[3]:
        st.subheader("Push Signals to Scenario Planner")

        active = sd.get_active_signals()
        if active.empty:
            st.info("No active signals to push. Run Signal Generator first.")
        else:
            st.markdown(f"**{len(active)} Active Signals Ready**")

            # Convert to Signal objects
            signal_objs = []
            for _, row in active.iterrows():
                import json
                meta = json.loads(row.get('meta_json', '{}'))
                s = se.Signal(
                    signal_id=str(row['signal_id']),
                    timestamp=row['timestamp'],
                    asset=str(row['asset']),
                    direction=str(row['direction']),
                    strategy=str(row['strategy']),
                    confidence=float(row['confidence']),
                    entry_price=float(row['entry_price']),
                    target_price=float(row['target_price']) if row.get('target_price') else 0.0,
                    stop_price=float(row['stop_price']) if row.get('stop_price') else 0.0,
                    rationale=str(row['rationale']) if row.get('rationale') else '',
                    meta=meta
                )
                signal_objs.append(s)

            trade_ideas = spl.signals_to_trade_ideas(signal_objs)
            ti_df = pd.DataFrame([{
                "Trade Name": ti.name,
                "Instrument": ti.instrument,
                "Asset Class": ti.asset_class,
                "Direction": "Long" if ti.direction > 0 else "Short",
                "Notional (USD mn)": ti.notional,
                "Sensitivity": ti.sensitivity,
            } for ti in trade_ideas])
            st.dataframe(ti_df, use_container_width=True, hide_index=True)

            st.info(f"📤 {len(trade_ideas)} TradeIdeas ready for Scenario Planner. Navigate to 🔮 Scenario Planner to view them as shock scenarios.")

    # ── Sub-tab 5: IRS & FX Signal Digest ───────────────────────────────────
    with sig_tabs[4]:
        st.subheader("Systematic Rates & FX Signal Digest")
        st.caption("Multi-factor composite scores for Asian Rates and FX (Momentum, Value, Carry, Macro)")
        
        try:
            from src.strategies.rates_fx_signals import rates_fx_model
            
            irs_agg, irs_1w, irs_1m = rates_fx_model.get_irs_signals()
            fx_agg, fx_1w = rates_fx_model.get_fx_signals()
            
            def style_signal_df(df):
                if df.empty: return df
                
                def color_val(val):
                    try:
                        v = float(val)
                        if v < 0: return 'color: #ff1744; font-weight: bold'
                        elif v > 0: return 'color: #00c853; font-weight: bold'
                        return ''
                    except ValueError:
                        return ''
                return df.style.map(color_val).format("{:+.1f}")
            
            st.markdown("### 🏦 IRS Multi-Factor Signals")
            irs_tabs = st.tabs(["Absolute Score", "1-Week Change", "1-Month Change"])
            
            with irs_tabs[0]:
                if not irs_agg.empty:
                    st.dataframe(style_signal_df(irs_agg), use_container_width=True)
            with irs_tabs[1]:
                if not irs_1w.empty:
                    st.dataframe(style_signal_df(irs_1w), use_container_width=True)
            with irs_tabs[2]:
                if not irs_1m.empty:
                    st.dataframe(style_signal_df(irs_1m), use_container_width=True)
                    
            st.markdown("### 💱 FX Multi-Factor Signals")
            fx_tabs = st.tabs(["Absolute Score", "1-Week Change"])
            
            with fx_tabs[0]:
                if not fx_agg.empty:
                    st.dataframe(style_signal_df(fx_agg), use_container_width=True)
            with fx_tabs[1]:
                if not fx_1w.empty:
                    st.dataframe(style_signal_df(fx_1w), use_container_width=True)
                    
        except ImportError as e:
            st.warning(f"Failed to load IRS/FX model module: {e}")
        except Exception as e:
            st.error(f"Error rendering IRS/FX signals: {e}")


def render_bond_issuance_tab():
    """Bond Issuance Monitor — CSV upload from Bloomberg, cached to MariaDB."""
    import datetime as _dt

    TABLE_NAME = "bond_issuance"
    DB_NAME = "daily_data"

    ALL_CURRENCIES = ["AUD","NZD","CNY","HKD","JPY","KRW","SGD","USD","EUR","GBP","CAD","CHF","CNH"]
    ALL_COUNTRIES = ['AU','NZ','KZ','KG','TJ','TM','UZ','CN','HK','KP','MO','JP','MN','KR',
                     'TW','AS','CK','FJ','PF','GU','KI','MH','FM','NR','NC','MP','PW','PG',
                     'PN','WS','SB','TK','TO','TV','VU','UM','WF','AF','BD','BT','IN',
                     'MV','NP','PK','LK','BN','KH','ID','LA','MY','MM','PH','SG','TH','TL','VN']
    COUNTRY_NAMES = {
        'AU':'Australia','NZ':'New Zealand','KZ':'Kazakhstan','KG':'Kyrgyzstan',
        'TJ':'Tajikistan','TM':'Turkmenistan','UZ':'Uzbekistan','CN':'China','HK':'Hong Kong',
        'KP':'North Korea','MO':'Macau','JP':'Japan','MN':'Mongolia','KR':'South Korea',
        'TW':'Taiwan','AS':'American Samoa','CK':'Cook Islands','FJ':'Fiji','PF':'French Polynesia',
        'GU':'Guam','KI':'Kiribati','MH':'Marshall Islands','FM':'Micronesia','NR':'Nauru',
        'NC':'New Caledonia','MP':'Northern Mariana Islands','PW':'Palau','PG':'Papua New Guinea',
        'PN':'Pitcairn','WS':'Samoa','TK':'Tokelau','TO':'Tonga','TV':'Tuvalu','VU':'Vanuatu',
        'UM':'US Minor Islands','WF':'Wallis & Futuna','AF':'Afghanistan','BD':'Bangladesh',
        'BT':'Bhutan','IN':'India','MV':'Maldives','NP':'Nepal','PK':'Pakistan','LK':'Sri Lanka',
        'BN':'Brunei','KH':'Cambodia','ID':'Indonesia','LA':'Laos','MY':'Malaysia','MM':'Myanmar',
        'PH':'Philippines','SG':'Singapore','TH':'Thailand','TL':'Timor-Leste','VN':'Vietnam'
    }

    def _get_df_from_cache():
        key = f"bi_{TABLE_NAME}"
        if key in st.session_state:
            return st.session_state[key]
        return None

    def _set_df_to_cache(df):
        key = f"bi_{TABLE_NAME}"
        st.session_state[key] = df

    def _load_from_sql():
        try:
            engine = create_engine(f"{sql_maria}{DB_NAME}", echo=False)
            df = pd.read_sql(f"SELECT * FROM {TABLE_NAME}", engine)
            engine.dispose()
            if not df.empty and 'issue_dt' in df.columns:
                df['issue_dt'] = pd.to_datetime(df['issue_dt'], errors='coerce')
                df['maturity'] = pd.to_datetime(df['maturity'], errors='coerce')
                df['crncy'] = df['crncy'].str.strip()
            return df
        except Exception:
            return pd.DataFrame()

    def _write_to_sql(df):
        try:
            engine = create_engine(f"{sql_maria}{DB_NAME}", echo=False)
            with engine.connect() as conn:
                conn.execute(text(f"DROP TABLE IF EXISTS {TABLE_NAME}"))
                conn.commit()
            df.to_sql(TABLE_NAME, engine, if_exists='replace', index=False)
            engine.dispose()
            return True
        except Exception as e:
            st.error(f"SQL write error: {e}")
            return False

    def _parse_file(file) -> pd.DataFrame:
        """Parse Bloomberg CSV/Excel export into standard bond issuance DataFrame."""
        try:
            # Check file extension from the uploaded file object
            if file.name.lower().endswith(('.xlsx', '.xls')):
                df_raw = pd.read_excel(file, dtype=str)
            else:
                df_raw = pd.read_csv(file, dtype=str)
            
            cols_lower = {str(c).lower().strip(): c for c in df_raw.columns}
            col_map = {}
            for raw, std in [
                ('isin', 'id'), ('cusip', 'id'), ('issue_id', 'id'),
                ('security_des', 'security_des'), ('description', 'security_des'),
                ('issuer', 'security_des'),
                ('issue_dt', 'issue_dt'), ('issue date', 'issue_dt'),
                ('maturity', 'maturity'), ('maturity_dt', 'maturity'),
                ('maturity date', 'maturity'),
                ('amt_issued', 'amt_issued'), ('amount', 'amt_issued'),
                ('amount_issued', 'amt_issued'), ('issue_amt', 'amt_issued'),
                ('crncy', 'crncy'), ('currency', 'crncy'), ('ccy', 'crncy'),
                ('cntry_of_risk', 'cntry_of_risk'), ('country of risk', 'cntry_of_risk'),
                ('country', 'cntry_of_risk'),
                ('yield_ytm_mid', 'yield_ytm_mid'), ('yield', 'yield_ytm_mid'),
                ('ytm', 'yield_ytm_mid'), ('ytm_mid', 'yield_ytm_mid'),
            ]:
                for raw_lc, std_name in [(raw, std)]:
                    if raw_lc in cols_lower:
                        col_map[cols_lower[raw_lc]] = std_name
                        break
            df = df_raw.rename(columns=col_map)
            keep = ['id','security_des','issue_dt','maturity','amt_issued','crncy','cntry_of_risk','yield_ytm_mid']
            df = df[[c for c in keep if c in df.columns]]
            df['issue_dt'] = pd.to_datetime(df['issue_dt'], errors='coerce')
            df['maturity'] = pd.to_datetime(df['maturity'], errors='coerce')
            if 'crncy' in df.columns:
                df['crncy'] = df['crncy'].str.strip().str.upper()
            if 'cntry_of_risk' in df.columns:
                df['cntry_of_risk'] = df['cntry_of_risk'].str.strip().str.upper()
            df['amt_issued'] = pd.to_numeric(df['amt_issued'], errors='coerce')
            if 'yield_ytm_mid' in df.columns:
                df['yield_ytm_mid'] = pd.to_numeric(df['yield_ytm_mid'], errors='coerce')
            df = df.dropna(subset=['issue_dt'])
            return df
        except Exception as e:
            return None

    st.title("📅 Bond Issuance Monitor")
    st.caption("APAC bond issuance — upload CSV or Excel file exported from Bloomberg")

    df_cached = _get_df_from_cache()

    col_upload, col_status = st.columns([2, 3])
    with col_upload:
        st.markdown("**📤 Upload Bloomberg Export**")
        uploaded = st.file_uploader(
            "Upload CSV or Excel (from Bloomberg BQL export)",
            type=["csv", "xlsx", "xls"],
            key="bi_file_upload",
            label_visibility="visible"
        )
        if uploaded:
            with st.spinner("Parsing file..."):
                df_parsed = _parse_file(uploaded)
            if df_parsed is not None and not df_parsed.empty:
                _write_to_sql(df_parsed)
                _set_df_to_cache(df_parsed)
                st.success(f"Imported {len(df_parsed):,} bonds from file")
                st.rerun()
            else:
                st.error("Failed to parse file. Check column headers match Bloomberg export.")

    with col_status:
        if df_cached is not None and not df_cached.empty:
            st.success(f"Loaded: {len(df_cached):,} bonds")
            yr_range = f"{df_cached['issue_dt'].dt.year.min()}–{df_cached['issue_dt'].dt.year.max()}"
            st.caption(f"Issue date range: {yr_range}")
        else:
            st.info("Upload a CSV or load from SQL cache")
        load_from_sql = st.button("📂 Load from SQL", key="bi_load_sql")

    if load_from_sql and df_cached is None:
        df = _load_from_sql()
        if not df.empty:
            _set_df_to_cache(df)
            st.rerun()
        else:
            st.warning("No data in SQL cache.")

    if df_cached is None:
        return

    df = df_cached.copy()
    if df.empty:
        return

    with st.expander("🔍 Filters", expanded=True):
        f1, f2, f3 = st.columns(3)
        with f1:
            sel_crc = st.multiselect("Currencies", sorted(df['crncy'].dropna().unique()),
                                     default=[], key="bi_crc")
        with f2:
            all_countries_in_data = sorted(df['cntry_of_risk'].dropna().unique()) if 'cntry_of_risk' in df.columns else sorted(ALL_COUNTRIES)
            sel_ccy = st.multiselect("Countries of Risk", all_countries_in_data,
                                     default=[], key="bi_ccy")
        with f3:
            tenor_buckets = ["0-1Y","1-3Y","3-5Y","5-7Y","7-10Y","10Y+"]
            sel_tenor = st.multiselect("Maturity Bucket", tenor_buckets, default=[], key="bi_tenor")

        f4, f5, f6 = st.columns(3)
        with f4:
            yield_buckets = ["<2%","2-4%","4-6%","6-8%",">8%"]
            sel_yield = st.multiselect("Yield Bucket", yield_buckets, default=[], key="bi_yield")
        with f5:
            min_amt = st.number_input("Min Amount (USD mn)", 0, 100000, 0, key="bi_min_amt")
        with f6:
            max_amt = st.number_input("Max Amount (USD mn)", 0, 100000, 100000, key="bi_max_amt")

        f7, f8 = st.columns(2)
        with f7:
            issue_dt_from = st.date_input("Issue Date From", value=_dt.date(2016,4,23), key="bi_dt_from")
        with f8:
            issue_dt_to = st.date_input("Issue Date To", value=_dt.date.today(), key="bi_dt_to")

        if st.button("Apply Filters", key="bi_apply"):
            st.session_state.bi_filter_applied = True

    if st.session_state.get("bi_filter_applied"):
        df_f = df.copy()
        if sel_crc:
            df_f = df_f[df_f['crncy'].isin(sel_crc)]
        if sel_ccy:
            df_f = df_f[df_f['cntry_of_risk'].isin(sel_ccy)]
        df_f = df_f[(df_f['amt_issued'] >= min_amt) & (df_f['amt_issued'] <= max_amt)]
        df_f = df_f[(df_f['issue_dt'] >= pd.Timestamp(issue_dt_from)) & (df_f['issue_dt'] <= pd.Timestamp(issue_dt_to))]

        if sel_tenor:
            def _tenor_bucket(row):
                if pd.isna(row['issue_dt']) or pd.isna(row['maturity']):
                    return None
                try:
                    days = (row['maturity'] - row['issue_dt']).days
                    if days < 365: return "0-1Y"
                    elif days < 1095: return "1-3Y"
                    elif days < 1825: return "3-5Y"
                    elif days < 2555: return "5-7Y"
                    elif days < 3650: return "7-10Y"
                    else: return "10Y+"
                except Exception:
                    return None
            df_f['tenor_bucket'] = df_f.apply(_tenor_bucket, axis=1)
            df_f = df_f[df_f['tenor_bucket'].isin(sel_tenor)]

        if sel_yield and 'yield_ytm_mid' in df_f.columns:
            def _yield_bucket(y):
                if pd.isna(y): return None
                if y < 2: return "<2%"
                elif y < 4: return "2-4%"
                elif y < 6: return "4-6%"
                elif y < 8: return "6-8%"
                else: return ">8%"
            df_f['yield_bucket'] = df_f['yield_ytm_mid'].apply(_yield_bucket)
            df_f = df_f[df_f['yield_bucket'].isin(sel_yield)]

        if 'cntry_of_risk' not in df_f.columns:
            df_f['cntry_of_risk'] = 'UNK'
    else:
        df_f = df.copy()

    st.markdown("---")
    st.markdown("### 📊 Issuance Summary")
    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Total Issuance (USD mn)", f"{df_f['amt_issued'].sum()/1e6:,.1f}B")
    s2.metric("Bonds", f"{len(df_f):,}")
    s3.metric("Avg per Bond (USD mn)", f"{df_f['amt_issued'].mean():,.1f}")
    s4.metric("Currencies", df_f['crncy'].nunique())

    s5, s6 = st.columns(2)
    if 'cntry_of_risk' in df_f.columns:
        top_cty = df_f.groupby('cntry_of_risk')['amt_issued'].sum().sort_values(ascending=False).head(5)
        s5.markdown("**Top 5 Countries by Volume**")
        s5.dataframe(pd.DataFrame({"Country": [COUNTRY_NAMES.get(c,c) for c in top_cty.index], "Amount (USD mn)": top_cty.values.round(0)}),
                     use_container_width=True, hide_index=True)
    top_crc = df_f.groupby('crncy')['amt_issued'].sum().sort_values(ascending=False).head(5)
    s6.markdown("**Top 5 Currencies by Volume**")
    s6.dataframe(pd.DataFrame({"Currency": top_crc.index, "Amount (USD mn)": top_crc.values.round(0)}),
                 use_container_width=True, hide_index=True)

    st.markdown("---")
    st.markdown("### 📅 Seasonality")

    if df_f is not None and not df_f.empty and 'issue_dt' in df_f.columns:
        df_ts = df_f.dropna(subset=['issue_dt','amt_issued']).copy()
        df_ts['year'] = df_ts['issue_dt'].dt.year
        df_ts['month'] = df_ts['issue_dt'].dt.month

        seasonality_tabs = st.tabs(["🔥 Heatmap (YoY×Month)", "📊 YoY Bar (by Month)", "📈 Monthly Trend"])

        with seasonality_tabs[0]:
            st.subheader("Issuance Heatmap — Year × Month")
            pivot = df_ts.groupby(['year','month'])['amt_issued'].sum().unstack(fill_value=0)
            pivot.index = pivot.index.astype(str)
            pivot.columns = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"]

            fig_hm = go.Figure(go.Heatmap(
                x=pivot.columns, y=pivot.index, z=pivot.values,
                colorscale="Blues", texttemplate="%{z:,.0f}", textfont={"size": 9},
                hovertemplate="Year: %{y}<br>Month: %{x}<br>Amount: %{z:,.0f} USD mn<extra></extra>"
            ))
            fig_hm.update_layout(height=500, xaxis_title="Month", yaxis_title="Year",
                                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
            st.plotly_chart(fig_hm, use_container_width=True)

        with seasonality_tabs[1]:
            st.subheader("Year-over-Year — Single Month")
            months = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"]
            sel_month = st.selectbox("Select Month", months, index=3, key="bi_sel_month")
            m_num = months.index(sel_month) + 1
            yoy_df = df_ts[df_ts['month'] == m_num].groupby('year')['amt_issued'].sum().reset_index()
            yoy_df['year'] = yoy_df['year'].astype(str)

            fig_bar = go.Figure(go.Bar(x=yoy_df['year'], y=yoy_df['amt_issued'],
                                       marker_color=["#2ca02c" if i == yoy_df['year'].iloc[-1] else "#1f77b4"
                                                     for i in yoy_df['year']],
                                       texttemplate="%{y:,.0f}", textposition="outside"))
            fig_bar.update_layout(height=400, xaxis_title="Year", yaxis_title="Total Issuance (USD mn)",
                                  template="plotly_white", paper_bgcolor="rgba(0,0,0,0)",
                                  plot_bgcolor="rgba(0,0,0,0)",
                                  title=f"{sel_month} — Year-over-Year Issuance")
            st.plotly_chart(fig_bar, use_container_width=True)

        with seasonality_tabs[2]:
            st.subheader("Monthly Trend — All Years Aggregated")
            monthly = df_ts.groupby('month')['amt_issued'].sum().reset_index()
            monthly['month_name'] = monthly['month'].apply(lambda x: months[x-1])

            fig_line = go.Figure()
            fig_line.add_trace(go.Scatter(x=monthly['month_name'], y=monthly['amt_issued'],
                                          mode='lines+markers', line=dict(color="#00d2ff", width=3),
                                          marker=dict(size=10), name="Total"))
            fig_line.update_layout(height=400, xaxis_title="Month", yaxis_title="Total Issuance (USD mn)",
                                  template="plotly_white", paper_bgcolor="rgba(0,0,0,0)",
                                  plot_bgcolor="rgba(0,0,0,0)")
            st.plotly_chart(fig_line, use_container_width=True)

            if df_ts['year'].nunique() >= 2:
                current_year = df_ts['year'].max()
                prior_year = current_year - 1
                cur_m = df_ts[df_ts['year'] == current_year].groupby('month')['amt_issued'].sum()
                pri_m = df_ts[df_ts['year'] == prior_year].groupby('month')['amt_issued'].sum()
                cur_m.index = cur_m.index.map(lambda x: months[x-1])
                pri_m.index = pri_m.index.map(lambda x: months[x-1])
                fig_compare = go.Figure()
                fig_compare.add_trace(go.Scatter(x=list(cur_m.index), y=cur_m.values, mode='lines+markers',
                                                  line=dict(color="#00d2ff", width=2), name=str(current_year)))
                fig_compare.add_trace(go.Scatter(x=list(pri_m.index), y=pri_m.values, mode='lines+markers',
                                                  line=dict(color="#ff9f1c", width=2, dash="dash"), name=str(prior_year)))
                fig_compare.update_layout(height=350, xaxis_title="Month", yaxis_title="Issuance (USD mn)",
                                          template="plotly_white", paper_bgcolor="rgba(0,0,0,0)",
                                          plot_bgcolor="rgba(0,0,0,0)",
                                          title=f"{current_year} vs {prior_year} — by Month")
                st.plotly_chart(fig_compare, use_container_width=True)
    else:
        st.info("No data available for seasonality chart.")


def gather_llm_context() -> str:
    """Gather dynamic context from session state for the LLM."""
    ss = st.session_state
    ctx = []
    
    # 1. Active Tab
    active = ss.get("active_section", "Unknown")
    ctx.append(f"The user is currently viewing the **{active}** section.")
    
    # 2. DB Viewer Context
    if active == "db_viewer":
        db = ss.get("db_select")
        table = ss.get("table_select")
        if db and table:
            ctx.append(f"Currently inspecting database: `{db}`, table: `{table}`.")
            cache_key = f"db_{db}_{table}"
            if cache_key in ss:
                stored = ss[cache_key]
                ctx.append(f"Table has {stored.get('row_count', 0):,} total rows.")
    
    # 3. FX Vol Context
    if active == "fxvol":
        unis = ss.get("fxvol_unis", [])
        pairs = ss.get("fxvol_pairs", [])
        if unis: ctx.append(f"Selected Universes: {', '.join(unis)}")
        if pairs: ctx.append(f"Active FX Pairs: {', '.join(pairs)}")

    # 4. Economics Context
    if active == "economics":
        countries = ss.get("econ_countries", [])
        if countries: ctx.append(f"Analyzing Macro Scores for: {', '.join(countries)}")

    # 5. Pre-trade Analysis
    if active == "positioning":
        ccys = ss.get("pos_ccys", [])
        if ccys: ctx.append(f"Analyzing CFTC Positioning for: {', '.join(ccys)}")
    
    if active == "playbook":
        event = ss.get("pb_event", "None")
        asset = ss.get("pb_asset", "None")
        ctx.append(f"Analyzing Event Playbook for Event: `{event}` on Asset: `{asset}`")

    return "\n".join(ctx)


def render_llm_assistant_tab():
    from src.core.llm_agent import build_messages, stream_agent
    from src.core.llm_providers import PROVIDER_MODELS, PROVIDER_BASE_URLS, load_provider_config

    st.markdown('<p class="pika-section">🤖 LLM Macro Assistant</p>', unsafe_allow_html=True)

    # ── Session state defaults ────────────────────────────────────
    ss = st.session_state
    if "llm_messages"  not in ss: ss.llm_messages  = []
    if "llm_provider"  not in ss: ss.llm_provider  = "minimax"
    if "llm_model"     not in ss: ss.llm_model     = MINIMAX_MODEL
    if "llm_api_key"   not in ss: ss.llm_api_key   = MINIMAX_API_KEY
    if "llm_base_url"  not in ss: ss.llm_base_url  = MINIMAX_BASE_URL
    if "llm_temp"      not in ss: ss.llm_temp      = 0.3
    if "llm_max_tokens" not in ss: ss.llm_max_tokens = 2048

    # ── Settings expander ─────────────────────────────────────────
    with st.expander("⚙️ LLM Settings", expanded=False):
        provider_options = ["minimax", "openai", "anthropic", "gemini", "groq", "deepseek", "ollama"]
        provider = st.selectbox(
            "Provider",
            provider_options,
            index=provider_options.index(ss.llm_provider),
            key="llm_provider_sel",
        )
        if provider != ss.llm_provider:
            ss.llm_provider = provider
            ss.llm_model = PROVIDER_MODELS.get(provider, [""])[0]
            ss.llm_api_key = os.getenv({
                "openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY",
                "gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY",
                "deepseek": "DEEPSEEK_API_KEY", "minimax": "MINIMAX_API_KEY",
            }.get(provider, ""), "") or (MINIMAX_API_KEY if provider == "minimax" else "")
            ss.llm_base_url = PROVIDER_BASE_URLS.get(provider, "")
            st.rerun()

        model_list = PROVIDER_MODELS.get(ss.llm_provider, [ss.llm_model])
        model_idx = model_list.index(ss.llm_model) if ss.llm_model in model_list else 0
        ss.llm_model = st.selectbox("Model", model_list, index=model_idx, key="llm_model_sel")

        ss.llm_api_key = st.text_input(
            "API Key", value=ss.llm_api_key, type="password", key="llm_api_key_inp"
        )
        ss.llm_base_url = st.text_input(
            "Base URL", value=ss.llm_base_url, key="llm_base_url_inp"
        )
        c1, c2 = st.columns(2)
        with c1:
            ss.llm_temp = st.slider("Temperature", 0.0, 1.0, ss.llm_temp, 0.05, key="llm_temp_sl")
        with c2:
            ss.llm_max_tokens = st.number_input(
                "Max Tokens", 256, 8192, ss.llm_max_tokens, 256, key="llm_maxtok_inp"
            )
        if st.button("🗑️ Clear Chat", key="llm_clear"):
            ss.llm_messages = []
            st.rerun()

    # ── Quick action buttons ──────────────────────────────────────
    st.markdown("**Quick Actions**")
    qc1, qc2, qc3, qc4 = st.columns(4)
    with qc1:
        if st.button("📊 DB Tables", key="qa_tables"):
            from src.core.llm_tools import get_registry
            r = get_registry().execute("list_tables", {})
            ss.llm_messages.append({"role": "assistant", "content": r.content})
            st.rerun()
    with qc2:
        if st.button("📈 CNH 365d", key="qa_cnh"):
            from src.core.llm_tools import get_registry
            r = get_registry().execute("load_series", {"ticker": "CNH Curncy", "days": 365})
            ss.llm_messages.append({"role": "assistant", "content": r.content})
            st.rerun()
    with qc3:
        if st.button("🔧 List Tools", key="qa_tools"):
            from src.core.llm_tools import get_registry
            r = get_registry().execute("list_tools", {})
            ss.llm_messages.append({"role": "assistant", "content": r.content})
            st.rerun()
    with qc4:
        if st.button("📋 Universes", key="qa_uni"):
            try:
                uni = _load_universes()
                lines = ["**Ticker Universes:**"]
                for uname, tickers in uni.items():
                    lines.append(f"- **{uname}**: {', '.join(tickers[:10])}")
                ss.llm_messages.append({"role": "assistant", "content": "\n".join(lines)})
            except Exception as e:
                ss.llm_messages.append({"role": "assistant", "content": f"Error: {e}"})
            st.rerun()

    st.markdown("---")

    # ── Chat history ──────────────────────────────────────────────
    for msg in ss.llm_messages:
        role = msg.get("role", "assistant")
        if role in ("user", "assistant"):
            with st.chat_message(role):
                st.markdown(msg["content"])

    # ── Chat input ────────────────────────────────────────────────
    if prompt := st.chat_input("Ask me anything — I can query data, run signals, price options, switch tabs..."):
        with st.chat_message("user"):
            st.markdown(prompt)
        ss.llm_messages.append({"role": "user", "content": prompt})

        config = load_provider_config(
            provider=ss.llm_provider,
            model=ss.llm_model,
            temperature=ss.llm_temp,
            max_tokens=ss.llm_max_tokens,
        )
        # Override key/url from UI (user may have typed custom values)
        config.api_key  = ss.llm_api_key  or config.api_key
        config.base_url = ss.llm_base_url or config.base_url

        # Gather dynamic context from what the user is currently looking at
        extra_ctx = gather_llm_context()
        messages = build_messages(ss.llm_messages, config, extra_context=extra_ctx)

        with st.chat_message("assistant"):
            placeholder = st.empty()
            full_response = ""
            try:
                for chunk in stream_agent(messages, config):
                    full_response += chunk
                    placeholder.markdown(full_response + "▌")
                placeholder.markdown(full_response)
                ss.llm_messages.append({"role": "assistant", "content": full_response})
            except Exception as e:
                err = f"❌ Agent error: {e}"
                placeholder.markdown(err)
                ss.llm_messages.append({"role": "assistant", "content": err})


# ============================================================================
# FX Volatility Tab
# ============================================================================

def render_fxvol_tab():
    """📊 FX Volatility — Vol Monitor, Curve Structure, Vol-Carry, Correlation."""
    from src.risk.vol_analyzer import VolAnalyzer, get_vol_analyzer, get_available_fx_universes, load_fx_pairs_from_universes

    st.markdown("### 📊 FX Volatility Suite")
    st.markdown("*Implied & Historical Vol, Forward Curve Structure, Vol-Carry, and Correlation Analysis*")
    st.markdown("---")

    # ── Universe & pair selection (shared across sub-tabs) ──
    all_unis = get_available_fx_universes()
    if not all_unis:
        all_unis = ["G10 FX"]

    col_uni, col_pair = st.columns([1, 2])
    with col_uni:
        sel_unis = st.multiselect("Universes", all_unis, default=[all_unis[0]], key="fxvol_unis")
    with col_pair:
        pairs = load_fx_pairs_from_universes(sel_unis) if sel_unis else []
        sel_pairs = st.multiselect("FX Pairs", pairs, default=pairs[:6] if len(pairs) > 6 else pairs, key="fxvol_pairs")

    if not sel_pairs:
        st.info("Select at least one FX pair to begin.")
        return

    lookback = st.slider("Lookback (days)", 60, 730, 370, key="fxvol_lb")

    vol_tabs = st.tabs(["📈 Vol Monitor", "📊 Curve Structure", "💹 Vol-Carry", "🔄 Correlation", "🔍 Vanilla Scanner"])

    # ── Tab 1: Vol Monitor ──
    with vol_tabs[0]:
        st.subheader("Implied vs Historical Volatility Monitor")
        st.caption("V1M implied vol vs H1M realized vol with rolling Z-score")

        if st.button("🔄 Refresh Vol Monitor", key="fxvol_mon_refresh"):
            st.rerun()

        with st.spinner("Fetching vol data..."):
            analyzer = get_vol_analyzer()
            df_mon = analyzer.compute_vol_monitor(sel_pairs, lookback)

        if df_mon.empty:
            st.warning("No data available for selected pairs.")
        else:
            show_cols = ["Pair", "Implied V1M", "Hist V1M", "Diff (IV-HV)",
                         "70d Mean", "70d SD", "70d Z-score", "252d Mean", "252d SD", "252d Z-score"]
            display_cols = [c for c in show_cols if c in df_mon.columns]
            st.dataframe(df_mon[display_cols], use_container_width=True, hide_index=True)

            z_col = "252d Z-score" if "252d Z-score" in df_mon.columns else "70d Z-score"
            if z_col in df_mon.columns:
                valid = df_mon.dropna(subset=[z_col])
                if not valid.empty:
                    fig = go.Figure(data=[go.Bar(
                        x=valid["Pair"], y=valid[z_col],
                        marker_color=[
                            "#ff1744" if v < -2 else "#00c853" if v > 2 else "#78909c"
                            for v in valid[z_col]
                        ]
                    )])
                    fig.update_layout(
                        title=f"Z-Score ({z_col}) by Pair",
                        yaxis_title="Z-Score", height=350,
                        template="plotly_white",
                        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                    )
                    fig.add_hline(y=2, line_dash="dot", line_color="red")
                    fig.add_hline(y=-2, line_dash="dot", line_color="red")
                    st.plotly_chart(fig, use_container_width=True)

            if "Diff (IV-HV)" in df_mon.columns:
                pair_chart = st.selectbox("Chart pair", sel_pairs, key="fxvol_mon_pair")
                try:
                    imp = analyzer.fetch_implied_vol([pair_chart], [1], lookback)
                    hist = analyzer.fetch_realized_vol([pair_chart], [1], lookback)
                    iv_df = imp.get(1, pd.DataFrame())
                    hv_df = hist.get(1, pd.DataFrame())
                    if not iv_df.empty and not hv_df.empty:
                        common = iv_df.index.intersection(hv_df.index)
                        iv_s = iv_df[pair_chart].reindex(common)
                        hv_s = hv_df[pair_chart].reindex(common)
                        iv_shifted = iv_s.shift(30)
                        diff_shifted = iv_shifted - hv_s
                        fig2 = go.Figure()
                        fig2.add_trace(go.Scatter(x=common, y=iv_s, mode="lines", name="Implied V1M"))
                        fig2.add_trace(go.Scatter(x=common, y=iv_shifted, mode="lines", name="Implied V1M (lag 30d)", line=dict(dash="dash")))
                        fig2.add_trace(go.Scatter(x=common, y=hv_s, mode="lines", name="Hist V1M"))
                        fig2.add_trace(go.Scatter(x=common, y=diff_shifted, mode="lines", name="Diff (lag IV - HV)", line=dict(dash="dot")))
                        fig2.update_layout(title=f"{pair_chart} — Implied vs Hist Vol", height=400,
                                          template="plotly_white",
                                          paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
                        st.plotly_chart(fig2, use_container_width=True)
                except Exception as e:
                    st.error(f"Chart error: {e}")

    # ── Tab 2: Curve Structure ──
    with vol_tabs[1]:
        st.subheader("Forward Vol Curve Structure")
        st.caption("Implied vol curve across tenors with FVA forward vols and steepness Z-scores")

        tenors_sel = st.multiselect("Tenors (months)", [1, 2, 3, 6, 9, 12],
                                    default=[1, 3, 6, 12], key="fxvol_tenors")

        if st.button("🔄 Build Curve", key="fxvol_curve_refresh"):
            st.rerun()

        with st.spinner("Building vol curves..."):
            df_curve = analyzer.compute_curve_structure(sel_pairs, tenors_sel, lookback=lookback)

        if df_curve.empty:
            st.warning("No curve data available.")
        else:
            st.dataframe(df_curve, use_container_width=True, hide_index=True)

            pair_curve = st.selectbox("Chart pair", sel_pairs, key="fxvol_curve_pair")
            with st.spinner("Fetching curve data..."):
                curve_df = analyzer.get_vol_curve_data(pair_curve, tenors_sel, lookback)
            if not curve_df.empty:
                fig3 = go.Figure()
                fig3.add_trace(go.Scatter(x=curve_df["Tenor"], y=curve_df["Implied Vol"],
                                          mode="lines+markers", name="Implied Vol",
                                          line=dict(color="#00d2ff", width=3)))
                fig3.add_trace(go.Scatter(x=curve_df["Tenor"], y=curve_df["Hist Vol"],
                                          mode="lines+markers", name="Hist Vol",
                                          line=dict(color="#ff9f1c", width=2, dash="dash")))
                fig3.update_layout(title=f"{pair_curve} Vol Curve", height=400,
                                  xaxis_title="Tenor", yaxis_title="Volatility",
                                  template="plotly_white",
                                  paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
                st.plotly_chart(fig3, use_container_width=True)

    # ── Tab 3: Vol-Carry ──
    with vol_tabs[2]:
        st.subheader("Vol-Carry Analysis")
        st.caption("Static carry, vol-carry ratio, and Z-scores across FX pairs")

        carry_tenor = st.selectbox("Tenor", [1, 2, 3, 6, 9], index=2, key="fxvol_carry_tenor")

        if st.button("🔄 Compute Carry", key="fxvol_carry_refresh"):
            st.rerun()

        with st.spinner("Computing vol-carry..."):
            df_carry = analyzer.compute_vol_carry(sel_pairs, tenor=carry_tenor, lookback=lookback)

        if df_carry.empty:
            st.warning("No carry data available for selected pairs/tenor.")
        else:
            carry_cols = ["Pair", "Static Carry (bps)", "Vol-Carry Ratio",
                          "Z-Score Static Carry", "Z-Score Vol-Carry"]
            display_carry = [c for c in carry_cols if c in df_carry.columns]
            st.dataframe(df_carry[display_carry], use_container_width=True, hide_index=True)

            if "Static Carry (bps)" in df_carry.columns and "Vol-Carry Ratio" in df_carry.columns:
                sc = df_carry["Static Carry (bps)"].dropna()
                vcr = df_carry["Vol-Carry Ratio"].dropna()
                if not sc.empty and not vcr.empty and len(sc) == len(vcr):
                    fig4 = go.Figure(data=[go.Scatter(
                        x=sc, y=vcr,
                        mode="markers+text",
                        text=df_carry.loc[sc.index, "Pair"] if "Pair" in df_carry.columns else None,
                        textposition="top center",
                        marker=dict(
                            size=10,
                            color=sc,
                            colorscale="RdYlGn",
                            showscale=True,
                            colorbar=dict(title="Carry (bps)")
                        )
                    )])
                    fig4.update_layout(
                        title=f"Vol-Carry Scatter ({carry_tenor}m)",
                        xaxis_title="Static Carry (bps)",
                        yaxis_title="Vol-Carry Ratio",
                        height=450, template="plotly_white",
                        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                    )
                    fig4.add_hline(y=0, line_dash="dot", line_color="gray")
                    fig4.add_vline(x=0, line_dash="dot", line_color="gray")
                    st.plotly_chart(fig4, use_container_width=True)

    # ── Tab 4: Correlation ──
    with vol_tabs[3]:
        st.subheader("FX Correlation Analysis")
        st.caption("Cross-pair correlation matrix and rolling correlation Z-scores")

        corr_lookback = st.slider("Correlation lookback (days)", 60, 500, 252, key="fxvol_corr_lb")

        if st.button("🔄 Compute Correlation", key="fxvol_corr_refresh"):
            st.rerun()

        with st.spinner("Computing correlations..."):
            df_corr, corr_pivot = analyzer.compute_correlation(sel_pairs, corr_lookback)

        if df_corr is None or df_corr.empty:
            st.warning("Not enough data for correlation. Need at least 2 pairs with sufficient history.")
        else:
            if corr_pivot is not None:
                st.markdown("**Cross-Pair Correlation Matrix**")
                fig5 = go.Figure(data=go.Heatmap(
                    z=corr_pivot.values,
                    x=list(corr_pivot.columns),
                    y=list(corr_pivot.index),
                    colorscale="RdBu_r",
                    zmin=-1, zmax=1,
                    text=corr_pivot.values,
                    texttemplate="%{text:.2f}",
                    textfont={"size": 9},
                ))
                fig5.update_layout(height=450, template="plotly_white",
                                  paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
                st.plotly_chart(fig5, use_container_width=True)

            st.markdown("**Pairwise Correlation Details**")
            corr_display_cols = ["Pair 1", "Pair 2", "Hist Corr (all)", "Corr 30d",
                                 "Corr 60d", "Corr 90d", "90d Z-score"]
            display_corr_cols = [c for c in corr_display_cols if c in df_corr.columns]
            st.dataframe(df_corr[display_corr_cols], use_container_width=True, hide_index=True)

            if "90d Z-score" in df_corr.columns:
                valid_z = df_corr.dropna(subset=["90d Z-score"])
                if not valid_z.empty:
                    labels = valid_z.apply(
                        lambda r: f"{r['Pair 1']}/{r['Pair 2']}", axis=1
                    )
                    fig6 = go.Figure(data=[go.Bar(
                        x=labels, y=valid_z["90d Z-score"],
                        marker_color=[
                            "#ff1744" if v < -2 else "#00c853" if v > 2 else "#78909c"
                            for v in valid_z["90d Z-score"]
                        ]
                    )])
                    fig6.update_layout(
                        title="Correlation Z-Score (90d rolling vs historical)",
                        yaxis_title="Z-Score", height=350,
                        template="plotly_white",
                        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                    )
                    fig6.add_hline(y=2, line_dash="dot", line_color="red")
                    fig6.add_hline(y=-2, line_dash="dot", line_color="red")
                    st.plotly_chart(fig6, use_container_width=True)

    # ── Tab 5: Vanilla Scanner ──
    with vol_tabs[4]:
        st.subheader("Vanilla Options Scanner")
        st.caption("Pricing and metrics for OTM Call and Put options across 3m, 6m, and 1y tenors.")
        
        if st.button("🔄 Compute Vanilla Options", key="fxvol_vanilla_refresh"):
            st.rerun()
            
        with st.spinner("Fetching vol surface and computing prices..."):
            try:
                from src.pricing.options_scanner import get_vanilla_options_scanner
                scanner = get_vanilla_options_scanner()
                df_calls_puts = scanner.calculate_scanner_metrics(sel_pairs)
            except Exception as e:
                st.error(f"Error computing options: {e}")
                df_calls_puts = {}
                
        if not df_calls_puts or (df_calls_puts.get("CALL", pd.DataFrame()).empty and df_calls_puts.get("PUT", pd.DataFrame()).empty):
            st.warning("Not enough data to calculate options pricing metrics.")
        else:
            # Highlight high percentiles mimicking the reference heatmap
            def highlight_percentile(s):
                if "%tile" in s.name:
                    return ['background-color: rgba(0, 128, 0, 0.4)' if type(v) in (float, int) and v > 75 else 
                            'background-color: rgba(255, 0, 0, 0.4)' if type(v) in (float, int) and v < 25 else '' for v in s]
                return ['' for _ in s]
                
            st.markdown("### USD CALL Options")
            st.markdown("3m (2.5% OTM) | 6m (5.0% OTM) | 1y (10.0% OTM)")
            df_call = df_calls_puts.get("CALL", pd.DataFrame())
            if not df_call.empty:
                st.dataframe(df_call.style.apply(highlight_percentile), use_container_width=True, hide_index=True)
                
            st.markdown("---")
            
            st.markdown("### USD PUT Options")
            st.markdown("3m (2.5% OTM) | 6m (5.0% OTM) | 1y (10.0% OTM)")
            df_put = df_calls_puts.get("PUT", pd.DataFrame())
            if not df_put.empty:
                st.dataframe(df_put.style.apply(highlight_percentile), use_container_width=True, hide_index=True)



# ============================================================================
# Main App
# ============================================================================

DARK_THEME_CSS = """
<style>
html, body, [class*="css"] { font-family: 'Inter', 'Segoe UI', sans-serif; }
.stApp { background-color: #f0f2f5; }

/* ── Compact mode overrides ── */
section.main > div { padding-top: 0.5rem !important; padding-bottom: 0.2rem !important; }
div.block-container { padding: 0.5rem 1.5rem 0.5rem !important; max-width: 100% !important; }
.element-container { margin: 0 !important; }
.row-widget.stButton { margin: 0 !important; }
.stSelectbox, .stMultiSelect, .stSlider, .stTextInput, .stNumberInput { margin-bottom: 0.25rem !important; }
div[data-testid="stExpander"] > details { margin-bottom: 0 !important; }
.stAlert, div[data-testid="stNotification"] { margin-bottom: 0.2rem !important; }
div[data-testid="column"] { gap: 0.5rem !important; }

/* ── Hero banner ── */
.pika-hero {
    background: linear-gradient(135deg, #1e3a5f 0%, #2d5f8b 50%, #1a3a5c 100%);
    border: 1px solid #4a90d9;
    border-radius: 10px;
    padding: 0.5rem 1.2rem 0.4rem 1.2rem;
    margin-bottom: 0.5rem;
}
.pika-hero h1 {
    font-size: 1.3rem; font-weight: 800;
    background: linear-gradient(90deg, #ffffff, #a8d8ff);
    -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    margin: 0;
}
.pika-hero p { color: #d0e8ff; font-size: 0.75rem; margin: 0; letter-spacing: 0.02em; }

/* ── Metric cards ── */
div[data-testid="metric-container"] {
    background: #ffffff; border: 1px solid #d0d7e0; border-radius: 8px; padding: 0.3rem 0.7rem !important;
    box-shadow: 0 1px 2px rgba(0,0,0,0.06);
    margin-bottom: 0.3rem !important;
}
div[data-testid="metric-container"] label { color: #5c6b7a !important; font-size: 0.68rem !important; text-transform: uppercase; letter-spacing: 0.06em; }
div[data-testid="metric-container"] div[data-testid="stMetricValue"] { color: #1a3a5c !important; font-size: 1.2rem !important; font-weight: 700; }
div[data-testid="metric-container"] div[data-testid="stMetricDelta"] { font-size: 0.72rem !important; }

/* ── Section headers ── */
.pika-section { color: #1a3a5c; font-size: 0.88rem; font-weight: 600; border-left: 3px solid #4a90d9; padding-left: 0.5rem; margin: 0.5rem 0 0.3rem 0; }

/* ── Sidebar ── */
section[data-testid="stSidebar"] { background: #e8edf3; border-right: 1px solid #c8d4e0; }
section[data-testid="stSidebar"] > div { padding: 0.3rem 0.6rem !important; }
.pika-sidebar-brand { text-align: center; padding: 0.3rem 0 0.2rem 0; }
.pika-sidebar-brand span { font-size: 1.4rem; }
.pika-sidebar-brand h2 { color: #1a3a5c; font-size: 0.88rem; font-weight: 700; margin: 0; letter-spacing: 0.05em; }
.pika-sidebar-brand p { color: #5c6b7a; font-size: 0.62rem; margin: 0; }

/* ── Badges ── */
.badge { display: inline-block; border-radius: 4px; padding: 1px 6px; font-size: 0.7rem; font-weight: 600; }
.badge-pass { background: #d4edda; color: #155724; border: 1px solid #28a745; }
.badge-fail { background: #f8d7da; color: #721c24; border: 1px solid #dc3545; }
.badge-warn { background: #fff3cd; color: #856404; border: 1px solid #ffc107; }

/* ── Sidebar labels ── */
.sidebar-hub-label { color: #1a3a5c; font-size: 0.7rem !important; font-weight: 600; text-transform: uppercase; letter-spacing: 0.06em; padding: 0.15rem 0 0.05rem 0; display: block; }

/* ── Tabs ── */
.stTabs [data-baseweb="tab"] { font-size: 0.75rem !important; padding: 0.25rem 0.6rem !important; }
.stTabs { margin-bottom: 0 !important; }
.stTabs > div:first-child { margin-bottom: 0 !important; }

/* ── Section headers in sidebar ── */
.sidebar-section-header { color: #8899aa; font-size: 0.6rem !important; font-weight: 700 !important; text-transform: uppercase; letter-spacing: 0.08em; padding: 0.3rem 0 0.1rem 0.2rem; border-top: 1px solid #d0d7e0; margin-top: 0.1rem; }
.sidebar-section-header:first-of-type { border-top: none; margin-top: 0; }

/* ── Dataframes ── */
div[data-testid="stDataFrame"] { font-size: 0.78rem !important; margin-bottom: 0 !important; }
div[data-testid="stDataFrame"] td, div[data-testid="stDataFrame"] th { padding: 0.2rem 0.5rem !important; }

/* ── Plotly charts ── */
.js-plotly-plot { margin-bottom: 0 !important; }

/* ── Headings ── */
h1, h2, h3 { margin: 0.3rem 0 0.2rem 0 !important; }
.stMarkdown p { margin: 0 0 0.1rem 0 !important; }
</style>
"""

SECTIONS = [
    ("🗄️ DATA HUB", None),
    ("🗄️ Database Viewer",   "db_viewer"),
    ("📋 Worksheets",        "worksheet"),
    ("🔧 Variable & Universe Workshop", "var_workshop"),
    ("💱 FX",                   None),
    ("📊 FX Volatility",       "fxvol"),
    ("📊 Cross-Asset Corr",    "cross_asset"),
    ("🇨🇳 CFETS Model",        "cfets"),
    ("📐 ANALYSIS",            None),
    ("📐 QuantLib Pricer",     "quantlib"),
    ("📊 Data Analysis",      "data_analysis"),
    ("🌍 Economics",          "economics"),
    ("🌐 Macro Monitor",      "macro_monitor"),
    ("🎲 Monte Carlo",         "monte_carlo"),
    ("🔮 PLANNING",            None),
    ("🔮 Scenario Planner",   "scenario"),
    ("📅 Bond Issuance",      "bond_issuance"),
    ("🎯 Signal Radar",       "signal_radar"),
    ("📈 RiskV",             "riskv"),
    ("📡 COT Positioning",   "positioning"),
    ("📅 Event Playbook",    "playbook"),
    ("🤖 AI",                  None),
    ("🤖 LLM Assistant",        "llm"),
    ("📓 Obsidian",            "obsidian"),
]

SECTION_TITLES = {
    "db_viewer":    "🗄️ Database Viewer",
    "worksheet":    "📋 Worksheet Dashboard",
    "var_workshop": "🔧 Variable & Universe Workshop",
    "fxvol":        "📊 FX Volatility",
    "cfets":        "🇨🇳 CFETS Model",
    "quantlib":     "📐 QuantLib Pricer",
    "data_analysis":"📊 Data Analysis",
    "economics":    "🌍 Economics",
    "macro_monitor":"🌐 Macro Monitor Board",
    "monte_carlo":  "🎲 Monte Carlo",
    "bond_issuance":"📅 Bond Issuance Monitor",
    "signal_radar":  "🎯 Signal Radar",
    "riskv":        "📈 RiskV Pre-Trade Analytics",
    "scenario":     "🔮 Scenario Planner",
    "llm":          "🤖 LLM Macro Assistant",
    "obsidian":     "📓 Obsidian News Vault",
    "cross_asset":  "📊 Cross-Asset Correlation",
    "positioning": "📡 CFTC COT Positioning",
    "playbook":    "📅 Event Playbook",
}


def main():
    """Main function to render the unified dashboard."""
    st.markdown(DARK_THEME_CSS, unsafe_allow_html=True)

    # ── Sidebar navigation ─────────────────────────────────────
    st.sidebar.markdown(
        """<div class="pika-sidebar-brand"><span>⚡</span><h2>PIKACHU</h2><p>Quant Analytics Dashboard</p></div>""",
        unsafe_allow_html=True,
    )

    if "active_section" not in st.session_state:
        st.session_state.active_section = "db_viewer"

    _nav_options  = [label for label, val in SECTIONS if val is not None]
    _label_to_val = {label: val for label, val in SECTIONS if val is not None}

    chosen_label = st.sidebar.selectbox(
        " ",
        options=_nav_options,
        label_visibility="collapsed",
        key="section_sel",
    ) or _nav_options[0]
    chosen_val    = _label_to_val.get(chosen_label, "db_viewer")
    st.session_state.active_section = chosen_val

    if chosen_val == "var_workshop":
        st.session_state.dp_default_stage = "stage1"

    with st.sidebar.expander("⚙️ Cache", expanded=False):
        st.caption(f"Tables: {'✓' if st.session_state.tables_cache else '✗'}  |  Entries: {len(st.session_state.db_cache)}")
        if st.button("🗑️ Clear", key="clear_cache_btn"):
            clear_cache()
            st.rerun()

    # ── Hero header ────────────────────────────────────────────
    title = SECTION_TITLES.get(chosen_val, "Pikachu Dashboard")
    st.markdown(
        f"""
        <div class="pika-hero">
            <h1>⚡ {title}</h1>
            <p>Quant Analytics Dashboard</p>
        </div>""",
        unsafe_allow_html=True,
    )

    # ── Render selected section ────────────────────────────────
    _render_section(chosen_val)


def _render_section(section: str):
    """Render exactly one section — only one is ever called per page load."""
    if section == "db_viewer":
        render_database_tab()
    elif section == "worksheet":
        render_worksheet_tab()
    elif section == "var_workshop":
        render_data_prep_tab()
    elif section == "cfets":
        render_cfets_tab()
    elif section == "fxvol":
        render_fxvol_tab()
    elif section == "quantlib":
        render_quantlib_tab()
    elif section == "data_analysis":
        render_data_analysis_tab()
    elif section == "monte_carlo":
        render_monte_carlo_tab()
    elif section == "scenario":
        render_scenario_tab()
    elif section == "llm":
        render_llm_assistant_tab()
    elif section == "obsidian":
        render_obsidian_tab()
    elif section == "bond_issuance":
        render_bond_issuance_tab()
    elif section == "signal_radar":
        render_signal_radar_tab()
    elif section == "riskv":
        render_riskv_tab()
    elif section == "economics":
        render_economics_tab()
    elif section == "macro_monitor":
        render_macro_monitor_tab()
    elif section == "cross_asset":
        render_cross_asset_tab()
    elif section == "positioning":
        render_positioning_tab()
    elif section == "playbook":
        render_event_playbook_tab()

# =============================================================================
# Economics Tab - Macro Framework
# =============================================================================

def render_economics_tab():
    """Render Economics: Macro Framework Tab (9-angle country scoring)."""
    st.markdown("### 🌍 Economics")
    st.markdown("*Macro Framework: 9-Angle Country Scoring for Cross-Asset Trading*")
    st.markdown("---")

    # Import macro framework
    try:
        from macro_runner import MacroRunner, load_cached_scores
        from macro_framework import COUNTRY_INFO, DEFAULT_WEIGHTS, ANGLE_INFO, ANGLE_DISPLAY_NAMES
        from macro_tickers import MACRO_COUNTRIES_LIST
        HAS_MACRO = True
    except ImportError as e:
        st.error(f"Macro framework not available: {e}")
        HAS_MACRO = False
        return

    # Default: all 20 countries
    countries = MACRO_COUNTRIES_LIST if 'MACRO_COUNTRIES_LIST' in dir() else ["CN", "KR", "US", "SG", "TH"]

    # Weights display
    st.markdown("**Angle Weights** (BOP prioritized):")
    weight_cols = st.columns(9)
    weights_display = [
        ("BOP", 25),
        ("Inflation", 15),
        ("Growth", 15),
        ("Financial", 15),
        ("Monetary", 10),
        ("Fiscal", 5),
        ("ToT", 5),
        ("Cap Flows", 5),
        ("Political", 5),
    ]
    for i, (name, w) in enumerate(weights_display):
        weight_cols[i].metric(name, f"{w}%")

    st.markdown("---")

    # Controls
    col1, col2, col3 = st.columns([2, 1, 1])
    with col1:
        selected_countries = st.multiselect(
            "Countries",
            options=countries,
            default=countries,
            key="econ_countries",
        )
    with col2:
        if st.button("🔄 Refresh Data", key="econ_refresh"):
            with st.spinner("Fetching macro data..."):
                runner = MacroRunner(countries=selected_countries)
                try:
                    scores, df = runner.run_full_pipeline()
                    st.success(f"Updated {len(scores)} country scores")
                    st.session_state["macro_scores_df"] = df
                except Exception as e:
                    st.error(f"Refresh failed: {e}")
    with col3:
        st.caption(f"Last update: {st.session_state.get('macro_last_run', 'Never')}")

    # Load cached scores
    scores_df = st.session_state.get("macro_scores_df")
    if scores_df is None:
        with st.spinner("Loading cached scores..."):
            try:
                scores_df = load_cached_scores(countries=selected_countries)
                if not scores_df.empty:
                    st.session_state["macro_scores_df"] = scores_df
                    st.info(f"Loaded {len(scores_df)} cached records. Click 'Refresh Data' to update.")
                else:
                    st.info("No cached data. Click 'Refresh Data' to fetch.")
            except Exception as e:
                st.warning(f"Could not load cached data: {e}")

    if scores_df is not None and not scores_df.empty:
        # Filter by selected countries
        if selected_countries:
            scores_df = scores_df[scores_df["country_code"].isin(selected_countries)]

        if not scores_df.empty:
            # Composite Score Table
            st.markdown("#### 📊 Composite Macro Scores")
            display_df = scores_df[[
                "country_code", "country_name", "composite_score", "overall_sentiment"
            ]].copy()
            display_df = display_df.sort_values("composite_score", ascending=False)

            # Color code sentiment
            def sentiment_color(sent):
                if sent == "bullish":
                    return "🟢"
                elif sent == "bearish":
                    return "🔴"
                return "🟡"

            display_df["Status"] = display_df["overall_sentiment"].apply(sentiment_color)
            display_df.columns = ["Code", "Country", "Score", "Sentiment", "Status"]

            st.dataframe(
                display_df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Score": st.column_config.NumberColumn(format="%.1f"),
                }
            )

            # Per-Angle Comparison
            st.markdown("#### 🎯 Angle Comparison")

            angle_tabs = st.tabs(["CA", "CPI", "Growth", "FCI", "MON",
                                  "GFS", "ToT", "KA", "WGI"])

            angle_keys = ["CA", "CPI", "GROWTH", "FCI", "MON",
                          "GFS", "TOT", "KA", "WGI"]

            for i, (tab, angle) in enumerate(zip(angle_tabs, angle_keys)):
                with tab:
                    score_col = f"{angle}_score"
                    if score_col in scores_df.columns:
                        angle_df = scores_df[["country_code", "country_name", score_col]].copy()
                        angle_df = angle_df.sort_values(score_col, ascending=False)
                        angle_df.columns = ["Code", "Country", "Score"]
                        st.dataframe(angle_df, use_container_width=True, hide_index=True)
                    else:
                        st.info(f"No data for {angle}")

            # Top Countries by Angle
            st.markdown("#### 🏆 Top Country by Angle")
            top_cols = st.columns(3)
            angle_list = [
                ("CA (BOP)", "CA"),
                ("CPI", "CPI"),
                ("Growth", "GROWTH"),
                ("FCI", "FCI"),
                ("MON", "MON"),
                ("GFS", "GFS"),
                ("ToT", "TOT"),
                ("KA", "KA"),
                ("WGI", "WGI"),
            ]

            for i, (name, angle) in enumerate(angle_list):
                with top_cols[i % 3]:
                    score_col = f"{angle}_score"
                    if score_col in scores_df.columns:
                        best = scores_df.loc[scores_df[score_col].idxmax()]
                        sentiment_emoji = "🟢" if best[f"{angle}_sentiment"] == "bullish" else (
                            "🔴" if best[f"{angle}_sentiment"] == "bearish" else "🟡"
                        )
                        st.metric(
                            label=name,
                            value=f"{best[score_col]:.1f}",
                            delta=f"{COUNTRY_INFO.get(best['country_code'], {}).get('name', best['country_code'])} {sentiment_emoji}"
                        )
        else:
            st.warning("No data for selected countries")
    else:
        st.info("Click 'Refresh Data' to fetch macro framework data from World Bank, IMF, and FRED.")

# =============================================================================
# RiskV Tab - Pre-Trade Analytics
# =============================================================================

def render_riskv_tab():
    """Render RiskV: Pre-Trade Analytics Tab (Tab 11)."""
    st.markdown("### 📈 RiskV: Pre-Trade Analytics")
    st.markdown("*Cross-Asset Relative Value, Carry Analysis & Risk Decomposition*")
    st.markdown("---")
    
    if not HAS_RISKV:
        st.warning("⚠️ RiskV modules not available. Please check installation.")
        st.info("Run `python riskv_db.py` to initialize the RiskV database.")
        return
    
    sub_tabs = st.tabs([
        "📊 RV Monitor",
        "💹 Carry Analyzer",
        "🪣 Bucket Risk",
        "🎯 Scenario What-If",
        "🎲 Signal Ensemble"
    ])
    
    with sub_tabs[0]:
        render_rv_monitor()
    with sub_tabs[1]:
        render_carry_analyzer()
    with sub_tabs[2]:
        render_bucket_risk()
    with sub_tabs[3]:
        render_scenario_whatif()
    with sub_tabs[4]:
        render_signal_ensemble()


def render_rv_monitor():
    """Sub-tab 1: Relative Value Monitor - curve spreads and z-scores."""
    st.markdown("#### 📊 Relative Value Monitor")
    st.markdown("*Curve Spreads & Z-Score Heatmap*")
    
    col1, col2 = st.columns([1, 2])
    
    with col1:
        ccy = st.selectbox("Currency", ["USD", "HKD", "CNH", "EUR", "SGD"], index=0)
        metric = st.selectbox("Metric", ["carry_bps", "carry_zscore", "fwd_zscore", "basis_zscore"])
        lookback = st.slider("Lookback (days)", 30, 500, 252)
        
        if st.button("🔄 Refresh Data", key="rv_refresh"):
            st.rerun()
    
    with col2:
        try:
            analyzer = get_rv_analyzer()
            zscore_df = analyzer.compute_zscore_table(metric=metric, lookback=lookback)
            
            if not zscore_df.empty:
                st.markdown("**Z-Score Table:**")
                st.dataframe(zscore_df, use_container_width=True)
                
                fig = go.Figure(data=[
                    go.Bar(x=zscore_df['pair'], y=zscore_df['zscore'],
                           marker_color=['red' if z < -2 else 'green' if z > 2 else 'gray' 
                                         for z in zscore_df['zscore']])
                ])
                fig.update_layout(title=f"{metric} Z-Scores by Pair",
                                 yaxis_title="Z-Score", height=300)
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("No data available. Run riskv_db.py to initialize database.")
        except Exception as e:
            st.error(f"Error loading RV data: {e}")
    
    st.markdown("---")
    
    col3, col4 = st.columns(2)
    with col3:
        st.markdown("**Carry Matrix:**")
        try:
            analyzer = get_rv_analyzer()
            carry_matrix = analyzer.get_carry_matrix()
            if not carry_matrix.empty:
                st.dataframe(carry_matrix, use_container_width=True)
            else:
                st.info("No carry data available.")
        except Exception as e:
            st.error(f"Error: {e}")
    
    with col4:
        st.markdown("**Curve Spreads:**")
        try:
            spreads = analyzer.compute_curve_spreads(ccy)
            if not spreads.empty:
                st.dataframe(spreads, use_container_width=True)
            else:
                st.info("No curve spread data available.")
        except Exception as e:
            st.error(f"Error: {e}")


def render_carry_analyzer():
    """Sub-tab 2: Carry Analyzer - forward parity and carry-to-risk."""
    st.markdown("#### 💹 Carry Analyzer")
    st.markdown("*Forward Parity Deviations & Carry-to-Risk*")
    
    pair = st.selectbox("Currency Pair", ["USDCNH", "USDHKD", "USDJPY", "USDSGD", "USDKRW", "USDEUR"], index=0)
    tenor = st.selectbox("Tenor", ["1M", "3M", "6M", "12M"], index=1)
    
    col1, col2 = st.columns(2)
    
    with col1:
        st.markdown("**Forward Parity Deviation:**")
        try:
            analyzer = get_rv_analyzer()
            fwd_dev = analyzer.get_forward_parity_deviation(pair)
            if fwd_dev:
                st.metric("Spot Rate", f"{fwd_dev.get('spot', 0):.4f}")
                st.metric("Forward Points", f"{fwd_dev.get('forward_points', 0):.1f}")
                st.metric("Deviation (bps)", f"{fwd_dev.get('deviation_bps', 0):.2f}")
                
                alert = "🔴 OVERvalued" if fwd_dev.get('deviation_bps', 0) > 50 else "🟢 UNDERvalued" if fwd_dev.get('deviation_bps', 0) < -50 else "⚪ FAIR"
                st.markdown(f"**Status:** {alert}")
            else:
                st.info("No forward parity data available.")
        except Exception as e:
            st.error(f"Error: {e}")
    
    with col2:
        st.markdown("**Carry History:**")
        try:
            analyzer = get_rv_analyzer()
            carry_df = analyzer.compute_carry_to_risk(pair)
            if not carry_df.empty:
                fig = go.Figure()
                fig.add_trace(go.Scatter(x=carry_df['analysis_date'], y=carry_df['carry_bps'],
                                        mode='lines', name='Carry (bps)'))
                fig.add_trace(go.Scatter(x=carry_df['analysis_date'], y=carry_df['ma'],
                                        mode='lines', name='MA', line=dict(dash='dash')))
                fig.update_layout(title=f"{pair} Carry (bps)", height=250)
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("No carry history available.")
        except Exception as e:
            st.error(f"Error: {e}")
    
    st.markdown("---")
    
    col3, col4 = st.columns(2)
    with col3:
        st.markdown("**Carry Matrix:**")
        try:
            analyzer = get_rv_analyzer()
            carry_matrix = analyzer.get_carry_matrix()
            if not carry_matrix.empty:
                st.dataframe(carry_matrix, use_container_width=True)
            else:
                st.info("No carry matrix data.")
        except Exception as e:
            st.error(f"Error: {e}")
    
    with col4:
        st.markdown("**Z-Score Alerts:**")
        try:
            zscore_df = analyzer.compute_zscore_table(metric='carry_bps')
            if not zscore_df.empty:
                alerts = zscore_df[zscore_df['alert'] != 'NORMAL']
                if not alerts.empty:
                    st.dataframe(alerts, use_container_width=True)
                else:
                    st.success("All pairs within normal range (±2σ)")
            else:
                st.info("No z-score data available.")
        except Exception as e:
            st.error(f"Error: {e}")


def render_bucket_risk():
    """Sub-tab 3: Bucket Risk - DV01, VaR/CVaR, factor attribution."""
    st.markdown("#### 🪣 Bucket Risk Dashboard")
    st.markdown("*Risk Decomposition, VaR/CVaR & Factor Attribution*")
    
    portfolio = st.text_input("Portfolio ID", value="default")
    lookback = st.slider("Lookback (days)", 30, 500, 252)
    
    col1, col2, col3, col4 = st.columns(4)
    
    with col1:
        st.markdown("**VaR (95%):**")
        try:
            analyzer = get_rv_analyzer()
            risk = analyzer.get_risk_metrics_summary(portfolio)
            if risk:
                st.metric("95% VaR", f"{risk.get('var_95', 0):.2f}%")
            else:
                st.info("No data")
        except Exception as e:
            st.error(f"Error: {e}")
    
    with col2:
        st.markdown("**VaR (99%):**")
        try:
            if risk:
                st.metric("99% VaR", f"{risk.get('var_99', 0):.2f}%")
            else:
                st.info("No data")
        except Exception as e:
            st.error(f"Error: {e}")
    
    with col3:
        st.markdown("**CVaR (95%):**")
        try:
            if risk:
                st.metric("95% CVaR", f"{risk.get('cvar_95', 0):.2f}%")
            else:
                st.info("No data")
        except Exception as e:
            st.error(f"Error: {e}")
    
    with col4:
        st.markdown("**Max Drawdown:**")
        try:
            if risk:
                st.metric("Max DD", f"{risk.get('max_drawdown', 0):.2f}%")
            else:
                st.info("No data")
        except Exception as e:
            st.error(f"Error: {e}")
    
    st.markdown("---")
    
    col5, col6 = st.columns(2)
    with col5:
        st.markdown("**Risk Metrics History:**")
        try:
            from s_data_load import load_risk_metrics_duckdb
            risk_df = load_risk_metrics_duckdb(portfolio_id=portfolio, lookback_days=lookback)
            if not risk_df.empty:
                fig = go.Figure()
                fig.add_trace(go.Scatter(x=risk_df['metric_date'], y=risk_df['var_95'],
                                        mode='lines', name='VaR 95%'))
                fig.add_trace(go.Scatter(x=risk_df['metric_date'], y=risk_df['cvar_95'],
                                        mode='lines', name='CVaR 95%'))
                fig.update_layout(title="VaR/CVaR Over Time", height=300)
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("No risk metrics history available.")
        except Exception as e:
            st.error(f"Error: {e}")
    
    with col6:
        st.markdown("**Sharpe Ratio History:**")
        try:
            if not risk_df.empty and 'sharpe_ratio' in risk_df.columns:
                fig = go.Figure()
                fig.add_trace(go.Scatter(x=risk_df['metric_date'], y=risk_df['sharpe_ratio'],
                                        mode='lines', name='Sharpe Ratio'))
                fig.update_layout(title="Sharpe Ratio Over Time", height=300)
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("No Sharpe data available.")
        except Exception as e:
            st.error(f"Error: {e}")


def render_scenario_whatif():
    """Sub-tab 4: Scenario What-If Engine - shock scenarios and trade ranking."""
    st.markdown("#### 🎯 Scenario What-If Engine")
    st.markdown("*Shock Scenarios & Trade Ranking*")
    
    st.info("This module reuses the Scenario Planner infrastructure. Scenarios are defined and managed there.")
    
    col1, col2 = st.columns(2)
    
    with col1:
        st.markdown("**Active Scenarios:**")
        try:
            if 'scenarios' in st.session_state and st.session_state.scenarios:
                for s in st.session_state.scenarios:
                    st.write(f"• {s.name} (prob: {s.probability:.1%})")
            else:
                st.info("No active scenarios. Create in Scenario Planner.")
        except Exception as e:
            st.error(f"Error: {e}")
    
    with col2:
        st.markdown("**Active Trade Ideas:**")
        try:
            if 'trades' in st.session_state and st.session_state.trades:
                for t in st.session_state.trades:
                    st.write(f"• {t.instrument} | {t.direction:.0f} | ${t.notional:,.0f}")
            else:
                st.info("No active trades. Create in Scenario Planner.")
        except Exception as e:
            st.error(f"Error: {e}")
    
    st.markdown("---")
    
    col3, col4 = st.columns(2)
    with col3:
        st.markdown("**Scenario Shock Definitions:**")
        if 'scenarios' in st.session_state and st.session_state.scenarios:
            for s in st.session_state.scenarios:
                with st.expander(f"📋 {s.name}"):
                    for inst, shock in s.shocks.items():
                        st.write(f"  {inst}: {shock:+.1f}")
        else:
            st.info("No scenarios defined.")
    
    with col4:
        st.markdown("**Quick Actions:**")
        if st.button("📊 Run All Scenarios"):
            st.info("Run from Scenario Planner for full analysis.")
        
        if st.button("🔄 Sync to DuckDB"):
            try:
                from s_data_load import sync_riskv_to_duckdb
                sync_riskv_to_duckdb()
                st.success("Synced to DuckDB!")
            except Exception as e:
                st.error(f"Sync failed: {e}")


def render_signal_ensemble():
    """Sub-tab 5: Signal Ensemble - combine 7 strategies into confidence score."""
    st.markdown("#### 🎲 Signal Ensemble")
    st.markdown("*7-Strategy Combination & Confidence Weighting*")
    
    st.info("Signal ensemble uses the Signal Radar infrastructure for combined strategy signals.")
    
    col1, col2 = st.columns(2)
    
    with col1:
        st.markdown("**Strategy Performance:**")
        try:
            from src.strategies.signal_db import get_strategy_performance
            perf_df = get_strategy_performance()
            if not perf_df.empty:
                st.dataframe(perf_df, use_container_width=True)
            else:
                st.info("No strategy performance data.")
        except Exception as e:
            st.error(f"Error: {e}")
    
    with col2:
        st.markdown("**Active Signals:**")
        signals_df = pd.DataFrame()
        try:
            from src.strategies.signal_db import get_active_signals
            signals_df = get_active_signals()
            if not signals_df.empty:
                st.dataframe(signals_df.head(10), use_container_width=True)
            else:
                st.info("No active signals.")
        except Exception as e:
            st.error(f"Error: {e}")
    
    st.markdown("---")
    
    col3, col4 = st.columns(2)
    with col3:
        st.markdown("**Ensemble Confidence Gauge:**")
        try:
            if not signals_df.empty:
                avg_confidence = signals_df['confidence'].mean() if 'confidence' in signals_df.columns else 0
                st.metric("Avg Confidence", f"{avg_confidence:.1%}")
                
                fig = go.Figure(go.Indicator(
                    mode="gauge+number",
                    value=avg_confidence * 100,
                    gauge={
                        'axis': {'range': [0, 100]},
                        'bar': {'color': "darkblue"},
                        'steps': [
                            {'range': [0, 30], 'color': 'red'},
                            {'range': [30, 70], 'color': 'yellow'},
                            {'range': [70, 100], 'color': 'green'}
                        ]
                    }
                ))
                fig.update_layout(height=250)
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("No signals for ensemble calculation.")
        except Exception as e:
            st.error(f"Error: {e}")
    
    with col4:
        st.markdown("**Quick Actions:**")
        if st.button("🔄 Refresh Signals"):
            st.rerun()
        
        if st.button("📈 Run All Strategies"):
            try:
                from src.strategies.signal_engine import generate_signals
                signals = generate_signals(min_confidence=0.6)
                st.success(f"Generated {len(signals)} signals")
            except Exception as e:
                st.error(f"Signal generation failed: {e}")

# =============================================================================
# Cross-Asset Correlation / Regime Detection + Funding Monitor
# =============================================================================

def render_cross_asset_tab():
    """Cross-asset rolling correlations, vol regime detection, and funding carry monitor."""
    st.markdown("### 📊 Cross-Asset Correlation & Regime Detection")
    st.markdown("*Rolling correlations, volatility regime classification, risk-on/off index, and funding monitor across standard tenors*")
    st.markdown("---")

    ca_t1, ca_t2, ca_t3 = st.tabs(["🔗 Correlation Matrix", "🌡️ Regime Detection", "💰 Funding Monitor"])

    # ── Shared: define asset universe ────────────────────────────────────────
    ASSET_UNIVERSE = {
        "FX": ["USDCNH Curncy", "EURUSD Curncy", "GBPUSD Curncy", "USDJPY Curncy", "AUDUSD Curncy", "USDSGD Curncy", "USDKRW Curncy", "NZDUSD Curncy"],
        "Rates": ["USGG10YR Index", "USGG2YR Index", "GJGB10 Index", "GECU10YR Index", "GJGB2 Index", "GECU2YR Index"],
        "Equity": ["SPX Index", "NKY Index", "HSI Index", "SHSZ300 Index", "SX5E Index", "AS51 Index"],
        "Commodity": ["XAU Curncy", "XAG Curncy", "CO1 Comdty", "CL1 Comdty", "HG1 Comdty"],
    }

    # ── Correlation Tab ──────────────────────────────────────────────────────
    with ca_t1:
        col1, col2 = st.columns([1, 1])
        with col1:
            sel_classes = st.multiselect("Asset Classes", list(ASSET_UNIVERSE.keys()), default=["FX", "Rates"], key="ca_classes")
        with col2:
            lookback = st.select_slider("Lookback (days)", options=[30, 60, 90, 180, 365, 730], value=365, key="ca_lb")
            roll_window = st.select_slider("Rolling Window (days)", options=[20, 30, 60, 90], value=60, key="ca_rollwin")

        tickers = []
        for cls in sel_classes:
            tickers.extend(ASSET_UNIVERSE.get(cls, []))

        if st.button("🔄 Fetch & Compute Correlations", key="ca_corr_btn", type="primary"):
            with st.spinner(f"Fetching {len(tickers)} tickers ({lookback}d)..."):
                try:
                    import api_bloomberg as bw
                    import datetime as _dt
                    end = _dt.datetime.now().strftime("%Y%m%d")
                    start = (_dt.datetime.now() - _dt.timedelta(days=lookback)).strftime("%Y%m%d")
                    hist = bw.bdh(tickers, "PX_LAST", start, end)

                    if hist is None or hist.empty:
                        st.warning("No data returned. Check Bloomberg connection.")
                    else:
                        # Build price DataFrame
                        prices = pd.DataFrame(index=hist.index)
                        for t in tickers:
                            if t in hist.columns:
                                prices[t.split()[0]] = hist[t].astype(float)
                        prices = prices.dropna(how='all', axis=1).dropna(how='any').ffill()
                        if prices.empty or len(prices.columns) < 2:
                            st.warning("Need at least 2 tickers with overlapping data.")
                        else:
                            # Rolling correlation matrix (latest)
                            roll_corr = prices.rolling(roll_window).corr().iloc[-len(prices.columns):]
                            latest_corr = prices.pct_change().rolling(roll_window).corr().iloc[-len(prices.columns):]
                            # Latest pairwise correlation matrix
                            corr_matrix = prices.pct_change().rolling(roll_window).corr().iloc[-len(prices.columns):].groupby(level=0).last()

                            fig_corr = go.Figure(data=go.Heatmap(
                                z=corr_matrix.values,
                                x=corr_matrix.columns.tolist(),
                                y=corr_matrix.columns.tolist(),
                                colorscale="RdBu_r",
                                zmin=-1, zmax=1,
                                text=[[f"{v:.2f}" for v in row] for row in corr_matrix.values],
                                texttemplate="%{text}",
                                textfont=dict(size=9),
                            ))
                            fig_corr.update_layout(
                                title=f"Rolling {roll_window}d Correlation Matrix (latest)",
                                height=500, template="plotly_white",
                                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                                xaxis=dict(tickangle=45),
                            )
                            st.plotly_chart(fig_corr, use_container_width=True)

                            # Average correlation over time
                            # For each date, get the rolling corr matrix, extract upper triangle, average
                            def _avg_corr(df):
                                vals = df.values
                                n = vals.shape[0]
                                tri = [vals[i, j] for i in range(n) for j in range(i+1, n)]
                                return np.mean(tri) if tri else 0

                            corr_over_time = prices.pct_change().rolling(roll_window).corr()
                            dates = sorted(set(corr_over_time.index))
                            avg_corrs = []
                            for d in dates:
                                m = corr_over_time.loc[d]
                                avg_corrs.append(_avg_corr(m))

                            fig_avg = go.Figure()
                            fig_avg.add_trace(go.Scatter(x=dates, y=avg_corrs, mode='lines',
                                                         name=f'Avg {roll_window}d Correlation',
                                                         line=dict(color='#4a90d9', width=2)))
                            fig_avg.update_layout(
                                title=f"Average Pairwise Correlation ({roll_window}d rolling)",
                                yaxis_title="Avg Correlation", yaxis_range=[-1, 1], height=300,
                                template="plotly_white",
                                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                            )
                            fig_avg.add_hline(y=0, line_dash="dot", line_color="grey")
                            st.plotly_chart(fig_avg, use_container_width=True)

                except Exception as e:
                    st.error(f"Correlation error: {e}")

    # ── Regime Detection Tab ─────────────────────────────────────────────────
    with ca_t2:
        st.markdown("#### Volatility Regime Classification")
        st.caption("Classifies each asset into LOW / MEDIUM / HIGH vol regime based on trailing volatility percentiles vs 1Y history.")

        regime_tickers_input = st.text_input("Tickers (comma-separated, or leave blank for defaults)",
                                             value="USDCNH Curncy, EURUSD Curncy, SPX Index, USGG10YR Index, XAU Curncy",
                                             key="ca_regime_tickers")
        regime_tickers = [t.strip() for t in regime_tickers_input.split(",") if t.strip()]

        if st.button("🌡️ Detect Regimes", key="ca_regime_btn", type="primary"):
            with st.spinner("Computing volatility regimes..."):
                try:
                    import api_bloomberg as bw
                    import datetime as _dt
                    end = _dt.datetime.now().strftime("%Y%m%d")
                    start = (_dt.datetime.now() - _dt.timedelta(days=365)).strftime("%Y%m%d")
                    hist = bw.bdh(regime_tickers, "PX_LAST", start, end)

                    if hist is None or hist.empty:
                        st.warning("No data returned.")
                    else:
                        prices = pd.DataFrame(index=hist.index)
                        for t in regime_tickers:
                            if t in hist.columns:
                                prices[t.split()[0]] = hist[t].astype(float)
                        prices = prices.dropna(how='all', axis=1).dropna(how='any').ffill()

                        if prices.empty or len(prices.columns) < 1:
                            st.warning("No valid data.")
                        else:
                            # Daily returns
                            rets = prices.pct_change().dropna()
                            # Rolling 21d vol (annualized)
                            vol = rets.rolling(21).std() * (252 ** 0.5) * 100
                            # Regime thresholds based on full-sample percentiles
                            regimes = pd.DataFrame(index=vol.index)
                            for c in vol.columns:
                                lo = vol[c].quantile(0.33)
                                hi = vol[c].quantile(0.67)
                                regimes[c] = pd.cut(vol[c], bins=[-np.inf, lo, hi, np.inf],
                                                    labels=["LOW", "MEDIUM", "HIGH"])

                            # Latest regime state
                            latest = regimes.iloc[-1].to_frame('Regime').reset_index()
                            latest.columns = ['Asset', 'Regime']
                            colors = {"LOW": "#00c853", "MEDIUM": "#ffa000", "HIGH": "#ff1744"}
                            latest['Color'] = latest['Regime'].map(colors)
                            st.dataframe(latest.style.apply(lambda row: [f"background: {row['Color']}; color: white" if row.name == row.name else '' for _ in row], axis=1),
                                         use_container_width=True, hide_index=True)

                            # Regime chart
                            fig_reg = go.Figure()
                            for c in regimes.columns:
                                fig_reg.add_trace(go.Scatter(
                                    x=regimes.index, y=vol[c], mode='lines',
                                    name=f"{c} ({latest[latest['Asset']==c]['Regime'].values[0]})",
                                    line=dict(width=2),
                                ))
                                # Add threshold lines
                                lo = vol[c].quantile(0.33)
                                hi = vol[c].quantile(0.67)
                            fig_reg.update_layout(
                                title="Rolling 21d Annualized Vol (%) with Regime Thresholds",
                                yaxis_title="Vol %", height=400,
                                template="plotly_white",
                                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                            )
                            st.plotly_chart(fig_reg, use_container_width=True)

                            # Risk-on/off index
                            st.markdown("#### Risk-On / Risk-Off Index")
                            st.caption("Composite: positive = risk-on (equities up, FX vol down, rates up), negative = risk-off")

                            # Simple risk index: equal-weight SPX return + inverse of avg vol
                            risk_idx = pd.DataFrame(index=rets.index)
                            has_spx = any('SPX' in c for c in rets.columns)
                            if has_spx:
                                spx_col = [c for c in rets.columns if 'SPX' in c][0]
                                risk_idx['SPX Mom'] = rets[spx_col].rolling(21).mean() * 100
                            # Inverse vol component
                            vol_cols = [c for c in vol.columns if 'SPX' not in c]
                            if vol_cols:
                                avg_vol = vol[vol_cols].mean(axis=1)
                                risk_idx['Vol Inv'] = -avg_vol / avg_vol.mean()
                            risk_idx['Risk Index'] = risk_idx.sum(axis=1)
                            risk_idx['Risk Label'] = pd.cut(risk_idx['Risk Index'],
                                                            bins=[-np.inf, -0.5, 0.5, np.inf],
                                                            labels=["RISK OFF", "NEUTRAL", "RISK ON"])

                            r_colors = {"RISK OFF": "#ff1744", "NEUTRAL": "#ffa000", "RISK ON": "#00c853"}
                            fig_ri = go.Figure()
                            fig_ri.add_trace(go.Scatter(x=risk_idx.index, y=risk_idx['Risk Index'], mode='lines',
                                                        name='Risk Index', line=dict(color='#4a90d9', width=2),
                                                        fill='tozeroy'))
                            fig_ri.add_hline(y=0.5, line_dash="dot", line_color="green")
                            fig_ri.add_hline(y=-0.5, line_dash="dot", line_color="red")
                            fig_ri.update_layout(
                                title="Risk-On / Risk-Off Index", yaxis_title="Index", height=300,
                                template="plotly_white",
                                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                            )
                            st.plotly_chart(fig_ri, use_container_width=True)

                            latest_label = risk_idx['Risk Label'].iloc[-1]
                            c = r_colors.get(latest_label, "#78909c")
                            st.markdown(
                                f"<div style='padding:8px 16px;background:{c};color:white;border-radius:6px;font-weight:bold;text-align:center'>"
                                f"Current Regime: {latest_label}  |  Risk Index: {risk_idx['Risk Index'].iloc[-1]:.2f}</div>",
                                unsafe_allow_html=True
                            )

                except Exception as e:
                    st.error(f"Regime detection error: {e}")

    # ── Funding Monitor (multi-tenor) ────────────────────────────────────────
    with ca_t3:
        st.markdown("#### 💰 Funding Monitor — All Standard Tenors")
        st.caption("For each standard tenor (1W to 12M), compares the quoted forward points vs the realized cost of rolling a short-dated tenor "
                   "(TN/ON) over the same period. Positive Diff(bps) = rolling is cheaper than locking in.")

        fm_pair = st.selectbox("FX Pair", ["USDCNH", "EURUSD", "GBPUSD", "USDJPY", "USDSGD", "USDKRW", "USDHKD"], key="fm_pair")
        fm_roll = st.selectbox("Roll Tenor", ["TN", "ON", "SN", "1W"], index=0, key="fm_roll")
        fm_lookback = st.slider("Lookback (days)", 90, 365, 180, key="fm_lookback")

        if st.button("💵 Run Funding Monitor", key="fm_btn", type="primary"):
            with st.spinner(f"Computing roll analysis for all tenors..."):
                try:
                    from src.pricing.fwdscanner import ForwardScanner
                    scanner = ForwardScanner(ccy_pair=fm_pair)

                    all_tenors = ["1W", "2W", "1M", "3M", "6M", "12M"]
                    rows = []
                    for tenor in all_tenors:
                        df_t = scanner.compute_roll_monitor(roll_tenor=fm_roll, target_tenor=tenor, lookback_days=fm_lookback)
                        if df_t is not None and not df_t.empty:
                            df_c = df_t[df_t['Maturity Date'] <= datetime.now()]
                            if not df_c.empty:
                                last = df_c.iloc[-1]
                                rows.append({
                                    'Tenor': tenor,
                                    'Days': int(last['Days']),
                                    'N Roll Obs': int(last['N Roll Obs']),
                                    'Quoted Pts': last['Quoted Pts'],
                                    'Realized Pts': last['Realized Pts'],
                                    'Diff (bps)': last['Diff (bps)'],
                                    'Roll Adv (pts)': last['Roll Adv (pts)'],
                                })

                    if rows:
                        df_fm = pd.DataFrame(rows).set_index('Tenor')
                        st.success(f"Spot: {scanner.spot:.4f}  |  {scanner.quote_ccy}  |  Roll: {fm_roll}  |  "
                                   f"Latest completed period for each tenor")

                        styled = df_fm.style
                        if 'Diff (bps)' in df_fm.columns:
                            styled = styled.background_gradient(cmap="RdYlGn", subset=['Diff (bps)'])
                        st.dataframe(styled, use_container_width=True)

                        # Chart
                        fig_fm = go.Figure()
                        fig_fm.add_trace(go.Bar(x=df_fm.index, y=df_fm['Diff (bps)'],
                                                marker_color=["#00c853" if v > 0 else "#ff1744" for v in df_fm['Diff (bps)']]))
                        fig_fm.update_layout(
                            title=f"{fm_pair} Funding Monitor — Diff(bps) by Tenor (roll={fm_roll})",
                            yaxis_title="Diff (bps)", height=350,
                            template="plotly_white",
                            paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                        )
                        fig_fm.add_hline(y=0, line_dash="dot", line_color="grey")
                        st.plotly_chart(fig_fm, use_container_width=True)

                        # Interpretation
                        total_pos = (df_fm['Diff (bps)'] > 0).sum()
                        total_neg = (df_fm['Diff (bps)'] < 0).sum()
                        if total_pos > total_neg:
                            st.info(f"📌 Rolling {fm_roll} is cheaper than locking in for {total_pos}/{len(df_fm)} tenors")
                        else:
                            st.info(f"📌 Locking in forward is cheaper than rolling {fm_roll} for {total_neg}/{len(df_fm)} tenors")
                    else:
                        st.warning("No completed periods found. Try a longer lookback.")

                except Exception as e:
                    st.error(f"Funding monitor error: {e}")


if __name__ == "__main__":
    main()
