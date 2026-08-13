# -*- coding: utf-8 -*-
"""
Pikachu Dashboard - Combined Database Viewer, Worksheet Dashboard, Data Prep & Analysis
Allows switching between different functionality tabs

Usage:
    streamlit run pikachu.py
"""

from __future__ import annotations

# Monkey patch sqlalchemy.create_engine to always include pool_pre_ping=True and pool_recycle=3600
import sqlalchemy
_orig_create_engine = sqlalchemy.create_engine
def _patched_create_engine(*args, **kwargs):
    kwargs.setdefault("pool_pre_ping", True)
    kwargs.setdefault("pool_recycle", 3600)
    return _orig_create_engine(*args, **kwargs)
sqlalchemy.create_engine = _patched_create_engine

import sys, os
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '../..'))
if project_root not in sys.path: sys.path.insert(0, project_root)

import logging
import streamlit as st
import pandas as pd
import numpy as np
# Dynamic patch for NumPy 2.0 compatibility with pdblp library
if not hasattr(np, "NaN"):
    np.NaN = np.nan
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import copy
import json
import ast
from datetime import datetime, timedelta, date
from typing import Optional, Dict, List, Any, Tuple, Callable
from src.risk.scenario_engine import ScenarioShock, TradeIdea
from src.risk.scenario_optimizer import rank_trades
from src.pricing.ir_curves import (
    CurveSet, DataSource, Currency,
    build_all_curves, get_interest_rate_differential
)

logger = logging.getLogger(__name__)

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
    import re
    # Allow alphanumeric tables and standard Bloomberg ticker names (dots, spaces, hyphens, underscores)
    if re.match(r"^[a-zA-Z0-9_\.\- ]+$", table_name):
        return table_name
    raise ValueError(f"Table '{table_name}' not in allowlist and contains unsafe characters")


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
from pathlib import Path
PROJECT_ROOT = str(Path(__file__).resolve().parent.parent.parent)
sys.path.append(PROJECT_ROOT)
os.chdir(PROJECT_ROOT)
from src.core.cfg_base import sql_string, sql_maria, sql_fast, MINIMAX_API_KEY, MINIMAX_BASE_URL, MINIMAX_MODEL

# Data Prep & Analysis
from src.data.s_data_prep import s_data_prep as sdp
from src.data.s_data_analysis import s_data_analysis as sda
import src.data.s_data_plot as s_data_plot

# Worksheet class
try:
    from src.backtest.c_ws import c_ws
    HAS_CWS = True
except ImportError:
    HAS_CWS = False

# RiskV Pre-Trade Analytics
try:
    from src.risk.rv_analyzer import RVAnalyzer, get_rv_analyzer
    from src.risk.riskv_db import init_db as init_riskv_db
    HAS_RISKV = True
except ImportError as e:
    HAS_RISKV = False
    print(f"[pikachu] RiskV not available: {e}")

# CFTC Positioning Engine
try:
    from src.risk.positioning_engine import PositioningEngine, get_positioning_engine
    HAS_POSITIONING = True
except ImportError as e:
    HAS_POSITIONING = False
    print(f"[pikachu] Positioning engine not available: {e}")

# Event Playbook
try:
    from src.strategies.event_playbook import EventPlaybook, get_event_playbook, list_available_events, list_available_assets, EVENT_CATALOG, DEFAULT_REACTION_ASSETS
    HAS_PLAYBOOK = True
except ImportError as e:
    HAS_PLAYBOOK = False
    print(f"[pikachu] Event Playbook not available: {e}")

# Pre-Trade UI Tabs (Positioning + Event Playbook)
try:
    from src.dashboard.pikachu_pretrade_tabs import render_positioning_tab, render_event_playbook_tab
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

# Macro Surprise Momentum
try:
    from src.dashboard.macro_surprise_tab import render_macro_surprise_tab
except ImportError as e:
    print(f"[pikachu] Macro Surprise tab not available: {e}")
    def render_macro_surprise_tab():
        st.warning("Macro Surprise tab not available. Check src/dashboard/macro_surprise_tab.py")

# Seasonality Scanner
try:
    from src.dashboard.seasonality_tab import render_seasonality_scanner
except ImportError as e:
    print(f"[pikachu] Seasonality tab not available: {e}")
    def render_seasonality_scanner():
        st.warning("Seasonality tab not available.")

# Central Bank Policy Divergence
try:
    from src.dashboard.cb_policy_tab import render_cb_policy_tab
except ImportError as e:
    print(f"[pikachu] CB Policy tab not available: {e}")
    def render_cb_policy_tab():
        st.warning("CB Policy tab not available. Check src/dashboard/cb_policy_tab.py")

# Strategy Backtester
try:
    from src.dashboard.backtest_tab import render_backtest_tab
except ImportError as e:
    print(f"[pikachu] Backtest tab not available: {e}")
    def render_backtest_tab():
        st.warning("Backtest tab not available.")

# Vision Quant Scorer
try:
    from src.dashboard.vision_quant_tab import render_vision_quant_tab
except ImportError as e:
    print(f"[pikachu] Vision Quant tab not available: {e}")
    def render_vision_quant_tab():
        st.warning("Vision Quant tab not available.")

# Session state for caching data across tab switches (much faster than reloading)
if 'db_cache' not in st.session_state:
    st.session_state.db_cache = {}
if 'tables_cache' not in st.session_state:
    st.session_state.tables_cache = None

from src.dashboard.utils import (
    get_engine,
    get_cached_tables,
    get_available_tables,
    load_data_from_db,
    get_databases,
    get_tables,
    get_table_row_count,
    get_table_info,
    get_table_data,
    clear_cache,
    clear_dp_data,
    apply_plotly_theme,
    _load_universes,
    _save_universes,
    _load_custom_vars,
    _save_custom_var,
    _apply_transform,
    _get_close_from_df,
    TRANSFORM_OPTIONS
)

from src.dashboard.database_tab import render_database_tab
from src.dashboard.curve_browser_tab import render_curve_browser_tab
from src.dashboard.curve_monitor_tab import render_curve_monitor_tab
from src.dashboard.curve_cache_manager import preload_curves


# ============================================================================
# Tab 2: c_ws Dashboard (from existing dashboard_app)
# ============================================================================

def render_worksheet_tab():
    """Render the c_ws Worksheet Dashboard tab."""
    st.title("📋 Worksheet Dashboard")
    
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
    
    # Option to load from database or Bloomberg
    data_source = st.radio("Data Source Options", ["Database Cache (Fast)", "Force Bloomberg Update (Slow)"], key="ws_source")
    
    # Date range
    days_option = st.select_slider("Timeseries Period", options=[30, 60, 90, 180, 365, 730],
                                    value=365, format_func=lambda x: f"{x} days")
    
    # Load Worksheet Configs from JSON
    import json
    import os
    from pathlib import Path
    PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
    worksheet_json_path = os.path.join(str(PROJECT_ROOT), "json", "worksheets.json")
    
    try:
        with open(worksheet_json_path, "r") as f:
            worksheet_configs = json.load(f)
    except Exception:
        worksheet_configs = {}
        st.error("Could not load worksheets.json")

    # Worksheet Configuration UI (Collapsible)
    current_cfg = worksheet_configs.get(selected_worksheet, {})
    if isinstance(current_cfg, dict):
        current_tickers = current_cfg.get("tickers", [])
        current_fields = current_cfg.get("fields", [])
    else:
        current_tickers = current_cfg
        current_fields = []

    with st.expander("?? Edit Worksheet Config (Tickers & Column Names/Fields)", expanded=False):
        col1, col2 = st.columns(2)
        
        with col1:
            st.write(f"**Tickers for {selected_worksheet}**")
            # Collect all tickers from all worksheets to populate dropdown options
            all_cfg_tickers = []
            for cfg in worksheet_configs.values():
                if isinstance(cfg, dict):
                    all_cfg_tickers.extend(cfg.get("tickers", []))
                elif isinstance(cfg, list):
                    all_cfg_tickers.extend(cfg)
            
            # Try to query additional symbols from daily_prices table
            db_symbols = []
            try:
                from sqlalchemy import text
                from src.dashboard.utils import get_engine
                engine = get_engine("pikachu_v2")
                with engine.connect() as conn:
                    res = conn.execute(text("SELECT DISTINCT symbol FROM daily_prices")).fetchall()
                    db_symbols = [r[0] for r in res]
            except Exception:
                pass
                
            allowed_tickers = sorted(list(set(all_cfg_tickers + db_symbols + current_tickers)))
            if not allowed_tickers:
                allowed_tickers = ["CNH Curncy"]
                
            # Use Streamlit's native data_editor for an Excel-like grid experience
            ticker_df = pd.DataFrame({"Ticker": current_tickers})
            
            edited_df = st.data_editor(
                ticker_df, 
                num_rows="dynamic", 
                width="stretch",
                column_config={
                    "Ticker": st.column_config.SelectboxColumn(
                        "Ticker",
                        help="Select Bloomberg/Wind Ticker from pool",
                        options=allowed_tickers,
                        required=True,
                        width="large"
                    )
                },
                key=f"editor_ticker_{selected_worksheet}"
            )
            
        with col2:
            st.write(f"**Column Names (Fields) for {selected_worksheet}**")
            
            # All transformation functions (parametric + non-parametric)
            FUNCTIONS = {"SMA", "EMA", "pct_chg", "diff", "RSI", "MACD", "BBANDS", "STDDEV", "mtdsum", "ytdsum", "mtda", "ytda", "ATR", "ADX"}
            
            # Collect all ticker fields (simple fields) from all worksheets
            all_cfg_ticker_fields = []
            for cfg in worksheet_configs.values():
                if isinstance(cfg, dict) and "fields" in cfg:
                    for fld in cfg["fields"]:
                        if isinstance(fld, list) and len(fld) > 0:
                            func = str(fld[0]).strip()
                            if func not in FUNCTIONS:
                                all_cfg_ticker_fields.append(func)
                        else:
                            fld_str = str(fld).strip()
                            if fld_str not in FUNCTIONS:
                                all_cfg_ticker_fields.append(fld_str)
            
            # Common defaults for Ticker Field dropdown
            common_ticker_fields = [
                "close", "open", "high", "low", "volume", "Custom..."
            ]
            
            allowed_ticker_fields = sorted(list(set(all_cfg_ticker_fields + common_ticker_fields)))
            if "Custom..." not in allowed_ticker_fields:
                allowed_ticker_fields.append("Custom...")
                
            allowed_transformations = [
                "None", "SMA", "EMA", "pct_chg", "diff", "RSI", "MACD", "BBANDS", "STDDEV", "mtdsum", "ytdsum", "mtda", "ytda", "ATR", "ADX"
            ]
            
            # Format current fields as rows for the split editor
            field_rows = []
            for fld in current_fields:
                if isinstance(fld, list) and len(fld) > 0:
                    func = str(fld[0]).strip()
                    param = fld[1] if len(fld) > 1 else None
                    
                    if func in FUNCTIONS:
                        field_rows.append({
                            "Ticker Field": "close",
                            "Custom Field": "",
                            "Transformation": func,
                            "Parameter": param
                        })
                    elif func in allowed_ticker_fields:
                        if func == "Custom...":
                            field_rows.append({
                                "Ticker Field": "Custom...",
                                "Custom Field": "Custom...",
                                "Transformation": "None",
                                "Parameter": param
                            })
                        else:
                            field_rows.append({
                                "Ticker Field": func,
                                "Custom Field": "",
                                "Transformation": "None",
                                "Parameter": param
                            })
                    else:
                        field_rows.append({
                            "Ticker Field": "Custom...",
                            "Custom Field": func,
                            "Transformation": "None",
                            "Parameter": param
                        })
                else:
                    func = str(fld).strip()
                    if func in FUNCTIONS:
                        field_rows.append({
                            "Ticker Field": "close",
                            "Custom Field": "",
                            "Transformation": func,
                            "Parameter": None
                        })
                    elif func in allowed_ticker_fields:
                        if func == "Custom...":
                            field_rows.append({
                                "Ticker Field": "Custom...",
                                "Custom Field": "Custom...",
                                "Transformation": "None",
                                "Parameter": None
                            })
                        else:
                            field_rows.append({
                                "Ticker Field": func,
                                "Custom Field": "",
                                "Transformation": "None",
                                "Parameter": None
                            })
                    else:
                        field_rows.append({
                            "Ticker Field": "Custom...",
                            "Custom Field": func,
                            "Transformation": "None",
                            "Parameter": None
                        })
            
            field_df = pd.DataFrame(field_rows)
            if field_df.empty:
                field_df = pd.DataFrame(columns=["Ticker Field", "Custom Field", "Transformation", "Parameter"])
            else:
                # Ensure columns are ordered correctly
                for col in ["Ticker Field", "Custom Field", "Transformation", "Parameter"]:
                    if col not in field_df.columns:
                        field_df[col] = None
                field_df = field_df[["Ticker Field", "Custom Field", "Transformation", "Parameter"]]
                
            edited_field_df = st.data_editor(
                field_df,
                num_rows="dynamic",
                width="stretch",
                column_config={
                    "Ticker Field": st.column_config.SelectboxColumn(
                        "Ticker Field",
                        help="Select standard ticker field (e.g. close, open, volume) or 'Custom...'",
                        options=allowed_ticker_fields,
                        required=True,
                        width="medium"
                    ),
                    "Custom Field": st.column_config.TextColumn(
                        "Custom Field Name",
                        help="Type custom field name if you selected 'Custom...'",
                        width="medium"
                    ),
                    "Transformation": st.column_config.SelectboxColumn(
                        "Transformation",
                        help="Select calculation function to apply",
                        options=allowed_transformations,
                        required=True,
                        width="medium"
                    ),
                    "Parameter": st.column_config.NumberColumn(
                        "Parameter",
                        help="Optional parameter for the transformation (e.g. window size)",
                        min_value=1,
                        max_value=1000,
                        step=1,
                        format="%d",
                        width="small"
                    )
                },
                key=f"editor_field_split_v5_{selected_worksheet}"
            )
            
        if st.button("Save & Reload Worksheet"):
            # Extract cleaned list from the edited dataframe
            new_tickers = edited_df["Ticker"].dropna().astype(str).str.strip().tolist()
            new_tickers = [t for t in new_tickers if t] # remove empty strings
            
            # Extract cleaned list of fields and parse back to list format
            new_fields = []
            for _, row in edited_field_df.iterrows():
                ticker_field = row.get("Ticker Field")
                custom_field = row.get("Custom Field")
                transformation = row.get("Transformation")
                parameter = row.get("Parameter")
                
                # Determine Ticker Field
                if ticker_field == "Custom...":
                    t_field = str(custom_field).strip() if not pd.isna(custom_field) else ""
                else:
                    t_field = str(ticker_field).strip() if not pd.isna(ticker_field) else ""
                
                # Try to parse parameter
                try:
                    p_val = int(float(parameter)) if parameter is not None and not pd.isna(parameter) else None
                except (ValueError, TypeError):
                    p_val = None
                    
                if transformation == "None" or pd.isna(transformation) or not str(transformation).strip():
                    if t_field:
                        new_fields.append([t_field])
                else:
                    trans = str(transformation).strip()
                    if p_val is not None:
                        new_fields.append([trans, p_val])
                    else:
                        new_fields.append([trans])
            
            worksheet_configs[selected_worksheet] = {
                "tickers": new_tickers,
                "fields": new_fields
            }
            
            try:
                with open(worksheet_json_path, "w") as f:
                    json.dump(worksheet_configs, f, indent=4)
                st.rerun() # Instantly reload the app with the new data
            except Exception as e:
                st.error(f"Failed to save: {e}")

    # Load worksheet via a cached function
    @st.cache_resource(show_spinner=False)
    @st.cache_resource(ttl=3600, show_spinner=False)
    def load_worksheet(worksheet_name, ds, days, tickers_tuple, fields_tuple=None):
        ws = c_ws(worksheet_name)
        if tickers_tuple:
            ws.tickers = list(tickers_tuple)
        if fields_tuple:
            ws.fields = [list(f) for f in fields_tuple]
            
        if ds == "Force Bloomberg Update (Slow)":
            ws.ref1(upload=True, days=days)
        else:
            ws.ref(upload=False, days=days)
        ws.res()
        return ws

    try:
        current_tickers_tuple = tuple(current_tickers)
        current_fields_tuple = tuple(tuple(f) for f in current_fields) if current_fields else None
        
        with st.spinner(f"Loading worksheet {selected_worksheet} ({data_source})..."):
            ws = load_worksheet(selected_worksheet, data_source, days_option, current_tickers_tuple, current_fields_tuple)
        
        if ws.ressheet is not None:
            st.dataframe(ws.ressheet, width='stretch', height=300)
            
            # Simple chart
            st.subheader("📈 Timeseries Chart")
            
            # Ticker input
            ticker_input = st.text_input("Enter ticker for chart (e.g., CNH Curncy)")
            
            if ticker_input:
                try:
                    from src.pricing.c_vari import c_vari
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
                        st.plotly_chart(fig, width='stretch')
                except Exception as e:
                    st.error(f"Error loading ticker: {e}")
    except Exception as e:
        st.error(f"Error loading worksheet: {e}")


# ============================================================================
# Tab 3: Data Prep — Variable Workshop
# ============================================================================

from src.dashboard.variable_workshop_tab import render_variable_workshop_tab



# ============================================================================
# Tab 3b: QuantLib Pricer & Curve Builder
# ============================================================================

from src.dashboard.quantlib_tab import render_quantlib_tab


# ============================================================================
# Tab 4: Data Analysis
# ============================================================================

@st.fragment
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
        @st.cache_data
        def load_sample_data():
            from src.dashboard.engines.data_analysis_engine import DataAnalysisEngine
            engine = DataAnalysisEngine()
            return engine.generate_sample_data()
        df = load_sample_data()
    else:
        uploaded = st.file_uploader("Upload CSV", type="csv", key="da_upload")
        if uploaded:
            @st.cache_data
            def load_uploaded_csv(uploaded_file):
                df_up = pd.read_csv(uploaded_file)
                if 'datetime' in df_up.columns:
                    df_up['datetime'] = pd.to_datetime(df_up['datetime'])
                    df_up = df_up.set_index('datetime')
                return df_up
            df = load_uploaded_csv(uploaded)
    
    if df is not None:
        # PERFORMANCE FIX (Issue #6): Use proper dataframe pagination via column config
        # This prevents Streamlit from trying to load 10,000+ DOM elements at once.
        st.dataframe(
            df, 
            width='stretch', 
            height=300, # Constrains height to enforce virtual scrolling
        )
        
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
                with st.spinner("Calculating Risk Scores..."):
                    try:
                        from src.dashboard.engines.data_analysis_engine import DataAnalysisEngine
                        engine = DataAnalysisEngine()
                        result = engine.run_risk_scoring(df, periods, confidence)
                        st.dataframe(result, width='stretch')
                        
                        # Visualize
                        fig = go.Figure()
                        fig.add_trace(go.Bar(
                            x=result.index,
                            y=result['VAR'],
                            name='VAR Components'
                        ))
                        fig.update_layout(
                            title="Risk Metrics", 
                            template="plotly_white", 
                            paper_bgcolor="rgba(0,0,0,0)", 
                            plot_bgcolor="rgba(0,0,0,0)",
                            margin=dict(l=20, r=20, t=40, b=20)
                        )
                        st.plotly_chart(fig, width='stretch')
                    except Exception as e:
                        st.error(f"Error calculating Risk Scores: {e}")
        
        elif analysis_type == "Bubble Detection":
            st.subheader("Market Bubble Detection")
            st.info("Bubble detection has been migrated to src/strategies/implementations")
            try:
                from src.strategies.implementations.bubble_detection import run_bubble_detection
                if st.button("Run Bubble Detection"):
                    with st.spinner("Running bubble detection..."):
                        res = run_bubble_detection(df)
                        st.dataframe(res, width='stretch')
            except ImportError:
                st.error("Bubble detection module not found in src/strategies/implementations/bubble_detection.py")
        
        elif analysis_type == "Historical Event Analysis":
            st.subheader("Historical Event Analysis")
            
            # Simulated event dates
            event_dates = st.text_input("Event Dates (YYYY-MM-DD, comma separated)", 
                                        "2023-06-01, 2023-09-01, 2023-12-01")
            
            period = st.text_input("Period (e.g., [-3,-1,0,1,3,5,10])", "[-3,-1,0,1,3,5,10]")
            
            mode = st.selectbox("Mode", ["A", "M", "C", "SD"])
            
            if st.button("Run Analysis"):
                try:
                    from src.dashboard.engines.data_analysis_engine import DataAnalysisEngine
                    engine = DataAnalysisEngine()
                    dates_list = [d.strip() for d in event_dates.split(',')]
                    result = engine.run_historical_event_analysis(df, dates_list, ast.literal_eval(period), mode)
                    st.dataframe(result, width='stretch')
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
                    from src.dashboard.engines.data_analysis_engine import DataAnalysisEngine
                    engine = DataAnalysisEngine()
                    result_css = engine.run_momentum_analysis(df, lb, zlb, avg)
                    
                    st.subheader("Cross-Sectional Z-Score")
                    st.dataframe(result_css.tail(20), width='stretch')
                    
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
                        st.plotly_chart(fig, width='stretch')
                except Exception as e:
                    st.error(f"Error: {e}")
        
        elif analysis_type == "Stress Test":
            st.subheader("Stress Test")
            
            shocks = st.text_input("Shock Percentages (comma separated)", "-5, -10, -15, -20, -25")
            
            if st.button("Run Stress Test"):
                try:
                    from src.dashboard.engines.data_analysis_engine import DataAnalysisEngine
                    engine = DataAnalysisEngine()
                    shock_list = [float(s.strip()) for s in shocks.split(',')]
                    result = engine.run_stress_test(df, shock_list)
                    st.dataframe(result, width='stretch')
                    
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
                    st.plotly_chart(fig, width='stretch')
                except Exception as e:
                    st.error(f"Error: {e}")


# ============================================================================
# New Tabs (Monte Carlo, Scenario Strategy, LLM Assistant)
# ============================================================================

from src.dashboard.monte_carlo_tab import render_monte_carlo_tab
from src.dashboard.scenario_tab import render_scenario_tab
from src.dashboard.fxvol_tab import render_fxvol_tab
from src.dashboard.macro_scoring_tab import render_macro_scoring_tab
from src.dashboard.vol_lab_tab import render_vol_lab_tab
from src.dashboard.quantamental_tab import render_quantamental_tab
from src.dashboard.trade_scanner_tab import render_trade_scanner_tab
from src.dashboard.event_study_tab import render_event_study_tab


# ============================================================================
# Main App
# ============================================================================

def load_css():
    """Load custom CSS from assets file."""
    css_path = os.path.join(os.path.dirname(__file__), "assets", "styles.css")
    try:
        with open(css_path, "r", encoding="utf-8") as f:
            st.markdown(f"<style>{f.read()}</style>", unsafe_allow_html=True)
    except Exception as e:
        logger.error(f"Failed to load CSS: {e}")

load_css()

from src.dashboard.theme_manager import get_theme_names, build_theme_css, DEFAULT_THEME

from src.dashboard.llm_tab import render_llm_agent_tab
from src.dashboard.kronos_tab import render_kronos_tab
from src.dashboard.obsidian_tab import render_obsidian_tab
from src.dashboard.ai_command_center_tab import render_ai_command_center_tab
from src.dashboard.ai_reference_library_tab import render_ai_reference_library_tab
from src.dashboard.tagents_tab import render_tagents_tab
from src.dashboard.bond_issuance_tab import render_bond_issuance_tab
from src.dashboard.signal_radar_tab import render_signal_radar_tab
from src.dashboard.cfets_tab import render_cfets_tab
from src.dashboard.cross_asset_tab import render_cross_asset_tab
from src.dashboard.xva_tab import render_xva_tab
from src.dashboard.bfix_tab import render_bfix_tab
from src.dashboard.fx_carry_tab import render_fx_carry_tab
from src.dashboard.demark_tab import render_demark_tab
from src.dashboard.cbbc_tab import render_cbbc_tab
from src.dashboard.commodity_tab import render_commodity_tab
from src.dashboard.rates_tab import render_rates_tab
from src.dashboard.portfolio_tab import render_portfolio_tab
from src.dashboard.equity_tab import render_equity_tab
from src.dashboard.trade_expression_tab import render_trade_expression_tab
from src.dashboard.trade_idea_funnel_tab import render_trade_idea_funnel_tab
from src.dashboard.korea_flows_tab import render_korea_flows_tab


SECTIONS = [
    ("🗄️ DATA HUB", None),
    ("🗄️ Database Viewer",   "db_viewer"),
    ("📊 Curve Browser",     "curve_browser"),
    ("🔋 Curve Cache",       "curve_cache"),
    ("📋 Worksheets",        "worksheet"),
    ("🔧 Variable & Universe Workshop", "var_workshop"),
    ("📈 EQUITIES",            None),
    ("📈 Equities Monitor",    "equities"),
    ("📈 RATES",               None),
    ("📈 Rates Analytics",     "rates"),
    ("💱 FX",                   None),
    ("📊 FX Volatility",       "fxvol"),
    ("📊 Cross-Asset Corr",    "cross_asset"),
    ("🇨🇳 CFETS Model",        "cfets"),
    ("📐 ANALYSIS",            None),
    ("📐 QuantLib Pricer",     "quantlib"),
    ("📊 Data Analysis",      "data_analysis"),
    ("🌍 Economics",          "economics"),
    ("🌐 Macro Monitor",      "macro_monitor"),
    ("📊 Macro Surprise",     "macro_surprise"),
    ("🏦 CB Policy",           "cb_policy"),
    ("🎲 Monte Carlo",         "monte_carlo"),
    ("📸 Vision Quant",        "vision_quant"),
    ("🔮 PLANNING",            None),
    ("🔮 Scenario Planner",   "scenario"),
    (">> FX Trade Scanner", "trade_scanner"),
    ("🎯 Event Study Analyzer", "event_study"),
    ("📅 Bond Issuance",      "bond_issuance"),
    ("🎯 Signal Radar",       "signal_radar"),
    ("📈 RiskV",             "riskv"),
    ("📡 COT Positioning",   "positioning"),
    ("📅 Event Playbook",    "playbook"),
    ("💡 Trade Expression",   "trade_expression"),
    ("🎯 Seasonality Scanner","seasonality"),
    ("🌎 Macro Scoring",     "macro_scoring"),
    ("🔄 Strategy Backtester", "backtest"),
    ("🇰🇷 KOREA",              None),
    ("🇰🇷 Korea Flows",        "korea_flows"),
    ("🛢️ COMMODITIES",        None),
    ("🛢️ Commodity Monitor",  "commodity_monitor"),
    ("🤖 T-Agents (Quant Mind)", "tagents"),
    ("🤖 AI", None),
    ("🤖 Quantamental",           "quantamental"),
    ("🤖 LLM Assistant",        "llm"),
    ("🤖 Kronos AI Forecast",   "kronos"),
    ("📓 Obsidian",            "obsidian"),
    ("💻 OTHER ENGINES",        None),
    ("⚖️ XVA",                 "xva"),
    ("💹 BFIX",                "bfix"),
    ("💱 FX Carry Model",      "fx_carry"),
    ("📈 DeMark",              "demark"),
    ("🐂 CBBC",                "cbbc"),
]

def _realign_sections(sections):
    """Group existing dashboard pages by the PM workflow they support."""
    by_key = {entry[1]: entry for entry in sections if entry[1] is not None}

    def entries(*keys):
        return [by_key[key] for key in keys]

    return [
        ("DATA HUB", None),
        *entries("db_viewer", "curve_browser", "curve_cache", "worksheet", "var_workshop"),
        ("EQUITIES", None),
        *entries("equities"),
        ("KOREA", None),
        *entries("korea_flows"),
        ("RATES", None),
        *entries("rates"),
        ("FX", None),
        *entries("fxvol", "cfets"),
        ("ANALYSIS: MACRO CONTEXT", None),
        *entries("economics", "macro_monitor", "macro_surprise", "cb_policy", "macro_scoring"),
        ("ANALYSIS: MARKET EVIDENCE", None),
        *entries("data_analysis", "cross_asset", "positioning", "event_study", "bond_issuance", "seasonality", "vision_quant"),
        ("PLANNING: IDEA SOURCING", None),
        *entries("trade_scanner", "signal_radar", "playbook"),
        ("PLANNING: TRADE DESIGN & RISK", None),
        ("Trade Idea Funnel", "trade_funnel"),
        *entries("trade_expression", "quantlib", "scenario", "riskv", "monte_carlo"),
        ("PLANNING: VALIDATION", None),
        *entries("backtest"),
        ("COMMODITIES", None),
        *entries("commodity_monitor", "tagents"),
        ("AI", None),
        ("AI Command Center", "ai_command_center"),
        ("Reference Library", "ai_reference_library"),
        *entries("quantamental", "llm", "kronos", "obsidian"),
        ("OTHER ENGINES", None),
        *entries("xva", "bfix", "fx_carry", "demark", "cbbc"),
    ]


SECTIONS = _realign_sections(SECTIONS)
# Keep the first Streamlit run lightweight.  Analytics pages perform governed
# data reads when selected; doing that work before navigation makes a cold
# launch appear hung and prevents operators from reaching the controls.
SECTIONS.insert(0, ("HOME", "home"))


SECTION_TITLES = {
    "db_viewer":    "🗄️ Database Viewer",
    "curve_browser": "📊 Curve Browser",
    "curve_cache":  "🔋 Curve Cache Monitor",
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
    "trade_funnel": "Trade Idea Funnel",
    "ai_command_center": "AI Command Center",
    "ai_reference_library": "Reference Library",
    "llm":          "🤖 LLM Macro Assistant",
    "kronos": "🤖 Kronos AI Forecast",
    "tagents": "🤖 T-Agents (Quant Mind)",
    "obsidian":     "📓 Obsidian News Vault",
    "vision_quant": "📸 Vision Quant Scorer",
    "cross_asset":  "📊 Cross-Asset Correlation",
    "positioning": "📡 CFTC COT Positioning",
    "playbook":    "📅 Event Playbook",
    "trade_expression": "💡 Trade Expression Optimizer",
    "seasonality": "🎯 Seasonality Scanner",
    "macro_scoring": "🌎 9-Angle Macro Scoring",
    "backtest":    "🔄 Strategy Backtester & Optimizer",
    "commodity_monitor": "🛢️ Commodity Monitor",
    "xva":         "⚖️ XVA",
    "bfix":        "💹 BFIX",
    "fx_carry":    "💱 FX Carry Model",
    "demark":      "📈 DeMark",
    "cbbc":        "🐂 CBBC",
}

def _render_section(section: str):
    """Render exactly one section — only one is ever called per page load."""
    if section == "home":
        st.title("Pikachu Macro & Risk Terminal")
        st.info("Select an analytics module from the sidebar to begin.")
        st.caption("Data reads and provider refreshes are performed only after a module is selected.")
    elif section == "db_viewer":
        render_database_tab()
    elif section == "curve_browser":
        render_curve_browser_tab()
    elif section == "curve_cache":
        render_curve_monitor_tab()
    elif section == "worksheet":
        render_worksheet_tab()
    elif section == "var_workshop":
        render_variable_workshop_tab()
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
    elif section == "trade_funnel":
        render_trade_idea_funnel_tab()
    elif section == "trade_expression":
        render_trade_expression_tab()
    elif section == "trade_scanner":
        render_trade_scanner_tab()
    elif section == "event_study":
        render_event_study_tab()
    elif section == "ai_command_center":
        render_ai_command_center_tab()
    elif section == "ai_reference_library":
        render_ai_reference_library_tab()
    elif section == "quantamental":
        render_quantamental_tab()
    elif section == "llm":
        render_llm_agent_tab()
    elif section == "kronos":
        render_kronos_tab()
    elif section == "obsidian":
        render_obsidian_tab()
    elif section == "tagents":
        render_tagents_tab()
    elif section == "vision_quant":
        render_vision_quant_tab()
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
    elif section == "macro_surprise":
        render_macro_surprise_tab()
    elif section == "cb_policy":
        render_cb_policy_tab()
    elif section == "cross_asset":
        render_cross_asset_tab()
    elif section == "positioning":
        render_positioning_tab()
    elif section == "playbook":
        render_event_playbook_tab()
    elif section == "seasonality":
        render_seasonality_scanner()
    elif section == "macro_scoring":
        render_macro_scoring_tab()
    elif section == "backtest":
        render_backtest_tab()
    elif section == "xva":
        render_xva_tab()
    elif section == "bfix":
        render_bfix_tab()
    elif section == "fx_carry":
        render_fx_carry_tab()
    elif section == "demark":
        render_demark_tab()
    elif section == "cbbc":
        render_cbbc_tab()
    elif section == "commodity_monitor":
        render_commodity_tab()
    elif section == "rates":
        render_rates_tab()
    elif section == "equities":
        render_equity_tab()
    elif section == "korea_flows":
        render_korea_flows_tab()
    elif section == "portfolio":
        render_portfolio_tab()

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
        from src.strategies.macro_runner import MacroRunner, load_cached_scores
        from src.strategies.macro_framework import COUNTRY_INFO, DEFAULT_WEIGHTS, ANGLE_INFO, ANGLE_DISPLAY_NAMES
        from src.strategies.macro_tickers import MACRO_COUNTRIES_LIST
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
                width='stretch',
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
                        st.dataframe(angle_df, width='stretch', hide_index=True)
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


@st.fragment
def render_rv_monitor():
    """Sub-tab 1: Relative Value Monitor - curve spreads and z-scores."""
    st.markdown("#### 📊 Relative Value Monitor")
    st.markdown("*Curve Spreads & Z-Score Heatmap*")
    
    col1, col2 = st.columns([1, 2])
    
    with col1:
        ccy = st.selectbox("Currency", ["USD", "HKD", "CNH", "EUR", "SGD"], index=0)
        metric = st.selectbox("Metric", ["carry_bps", "carry_zscore", "fwd_zscore", "basis_zscore"])
        lookback = st.slider("Lookback (days)", 30, 500, 252, key="riskv_rv_lookback")
        
        if st.button("🔄 Refresh Data", key="rv_refresh"):
            st.rerun()
    
    with col2:
        try:
            analyzer = get_rv_analyzer()
            zscore_df = analyzer.compute_zscore_table(metric=metric, lookback=lookback)
            
            if not zscore_df.empty:
                st.markdown("**Z-Score Table:**")
                st.dataframe(zscore_df, width='stretch')
                
                fig = go.Figure(data=[
                    go.Bar(x=zscore_df['pair'], y=zscore_df['zscore'],
                           marker_color=['red' if z < -2 else 'green' if z > 2 else 'gray' 
                                         for z in zscore_df['zscore']])
                ])
                fig.update_layout(title=f"{metric} Z-Scores by Pair",
                                 yaxis_title="Z-Score", height=300)
                st.plotly_chart(fig, width='stretch')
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
                st.dataframe(carry_matrix, width='stretch')
            else:
                st.info("No carry data available.")
        except Exception as e:
            st.error(f"Error: {e}")
    
    with col4:
        st.markdown("**Curve Spreads:**")
        try:
            spreads = analyzer.compute_curve_spreads(ccy)
            if not spreads.empty:
                st.dataframe(spreads, width='stretch')
            else:
                st.info("No curve spread data available.")
        except Exception as e:
            st.error(f"Error: {e}")

    st.markdown("---")
    st.markdown("#### ⚖️ Pair Trading Analysis (Statistical Arbitrage)")
    st.caption("Cointegration, hedge ratios, and mean-reversion half-life for relative value pair trading.")
    
    pt1, pt2, pt3 = st.columns([1,1,2])
    with pt1:
        asset1 = st.selectbox("Asset 1 (Y)", ["USGG10YR Index", "USGG2YR Index", "EURUSD Curncy", "GBPUSD Curncy", "SPX Index", "XAU Curncy"])
    with pt2:
        asset2 = st.selectbox("Asset 2 (X)", ["USGG2YR Index", "USGG10YR Index", "GBPUSD Curncy", "EURUSD Curncy", "NDX Index", "XAG Curncy"])
    with pt3:
        pt_lookback = st.slider("Lookback Window (Days)", 100, 1000, 500)
        
    if st.button("🔍 Run Pair Analysis"):
        with st.spinner(f"Testing cointegration between {asset1} and {asset2}..."):
            try:
                from src.dashboard.engines.relative_value_engine import RelativeValueEngine
                engine = RelativeValueEngine()
                res = engine.get_pair_analysis(asset1, asset2, pt_lookback)
                
                if not res['success']:
                    st.warning(res['msg'])
                else:
                    m = res['metrics']
                    c1, c2, c3, c4, c5 = st.columns(5)
                    c1.metric("Cointegrated?", m['coint'], "ADF p=" + str(m['adf_pval']))
                    c2.metric("Hedge Ratio (β)", m['hedge_ratio'])
                    c3.metric("Half-Life (Days)", f"{m['half_life']}d" if m['half_life'] < 999 else ">999d")
                    c4.metric("Current Z-Score", m['zscore'], m['trade_dir'] if m['trade_dir'] != "N/A" else "")
                    c5.metric("Spread Percentile", f"{m['percentile']}%")
                    
                    st.plotly_chart(res['fig_spread'], width='stretch')
                    
                    ch1, ch2 = st.columns(2)
                    with ch1: st.plotly_chart(res['fig_hr'], width='stretch')
                    with ch2: st.plotly_chart(res['fig_corr'], width='stretch')
            except Exception as e:
                st.error(f"Pair analysis error: {e}")


@st.fragment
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
                st.plotly_chart(fig, width='stretch')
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
                st.dataframe(carry_matrix, width='stretch')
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
                    st.dataframe(alerts, width='stretch')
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
    lookback = st.slider("Lookback (days)", 30, 500, 252, key="riskv_bucket_lookback")
    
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
            from src.data import dao
            risk_df = load_risk_metrics_duckdb(portfolio_id=portfolio, lookback_days=lookback)
            if not risk_df.empty:
                fig = go.Figure()
                fig.add_trace(go.Scatter(x=risk_df['metric_date'], y=risk_df['var_95'],
                                        mode='lines', name='VaR 95%'))
                fig.add_trace(go.Scatter(x=risk_df['metric_date'], y=risk_df['cvar_95'],
                                        mode='lines', name='CVaR 95%'))
                fig.update_layout(title="VaR/CVaR Over Time", height=300)
                st.plotly_chart(fig, width='stretch')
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
                st.plotly_chart(fig, width='stretch')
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
                from src.data import dao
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
            from src.data import dao

            perf_df = dao.trading.performance().require_usable()
            if not perf_df.empty:
                st.dataframe(perf_df, width='stretch')
            else:
                st.info("No strategy performance data.")
        except Exception as e:
            st.error(f"Error: {e}")
    
    with col2:
        st.markdown("**Active Signals:**")
        signals_df = pd.DataFrame()
        try:
            from src.data import dao

            signals_df = dao.trading.signals().require_usable()
            if not signals_df.empty:
                st.dataframe(signals_df.head(10), width='stretch')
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
                st.plotly_chart(fig, width='stretch')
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
# NOTE: render_cross_asset_tab is imported from src.dashboard.cross_asset_tab above.
# The local duplicate was removed to avoid shadowing the import.


# Initialize theme in session state
if "theme" not in st.session_state:
    st.session_state.theme = DEFAULT_THEME

DARK_THEME_CSS = """
<style>
/* Pikachu Custom Dark Theme UI Optimizations */
.pika-sidebar-brand {
    padding: 10px;
    margin-bottom: 20px;
    background: rgba(255, 204, 0, 0.1);
    border-left: 4px solid #ffcc00;
    border-radius: 4px;
}
.pika-sidebar-brand h2 {
    color: #ffcc00 !important;
    margin: 0;
    font-weight: 800;
}
.pika-sidebar-brand p {
    color: #a0aec0;
    margin: 0;
    font-size: 0.8em;
    text-transform: uppercase;
    letter-spacing: 1px;
}
.brand-version {
    font-size: 0.7em;
    background: #ffcc00;
    color: #1a202c;
    padding: 2px 6px;
    border-radius: 10px;
    font-weight: bold;
    float: right;
    margin-top: -30px;
}
.stTabs [data-baseweb="tab-list"] {
    gap: 2px;
}
.stTabs [data-baseweb="tab"] {
    background-color: #2d3748;
    border-radius: 4px 4px 0px 0px;
    padding: 10px 16px;
}
.stTabs [aria-selected="true"] {
    background-color: #4a5568 !important;
    color: #ffcc00 !important;
}
/* Optimize tables and dataframes for faster rendering */
div[data-testid="stDataFrame"] {
    width: 100%;
}
</style>
"""
@st.cache_data(ttl=30)
def get_services_status() -> dict[str, bool]:
    import socket
    import subprocess
    import sys

    probe_services = os.environ.get("PIKACHU_PROBE_SERVICES", "").strip().lower() in {"1", "true", "yes", "on"}
    if not probe_services:
        return {"sql": False, "bloomberg": False, "wind": False}
    
    # 1. Check SQL Server.  A database connect can block for a long time when
    # the configured host is offline, which stalls every Streamlit rerun.
    # Keep the interactive default deterministic and allow an operator to
    # opt into the live probe during deployment diagnostics.
    sql_online = False
    if probe_services:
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
        with socket.create_connection(("127.0.0.1", 8194), timeout=2.0):
            bbg_online = True
    except Exception:
        import time
        bbcomm_path = r"C:\blp\DAPI\bbcomm.exe"
        if os.path.exists(bbcomm_path):
            try:
                # CREATE_NO_WINDOW is 0x08000000
                subprocess.Popen([bbcomm_path], creationflags=0x08000000)
                time.sleep(0.5)
                with socket.create_connection(("127.0.0.1", 8194), timeout=2.0):
                    bbg_online = True
            except Exception:
                pass

    # 3. Check Wind
    wind_online = False
    try:
        import psutil
        wind_online = any(p.name().lower() in ("wmain.exe", "wbox.exe") for p in psutil.process_iter())
    except Exception:
        pass
        
    if not wind_online:
        try:
            python_exe = sys.executable
            cmd = [python_exe, "-c", "from WindPy import w; w.start(); print(w.isconnected())"]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3.0)
            wind_online = "True" in proc.stdout
        except Exception:
            pass

    return {
        "sql": sql_online,
        "bloomberg": bbg_online,
        "wind": wind_online
    }

def main():
    """Main execution block for the Streamlit app."""
    # Initialize theme in session state
    if "theme" not in st.session_state:
        from src.dashboard.theme_manager import DEFAULT_THEME
        st.session_state.theme = DEFAULT_THEME
    # Inject selected theme CSS variables
    theme_css = build_theme_css(st.session_state.theme)
    st.markdown(theme_css, unsafe_allow_html=True)
    # Custom CSS injection for dark theme (uses CSS vars from theme)
    st.markdown(DARK_THEME_CSS, unsafe_allow_html=True)
    
    # Curve preloading performs governed provider/DAO refreshes and can take
    # minutes or block while a provider is unavailable.  It must not run on
    # the interactive app's first render; operators can opt in explicitly
    # for a warm-cache deployment.
    if "curves_preloaded" not in st.session_state:
        if os.environ.get("PIKACHU_PRELOAD_CURVES", "").strip().lower() in {"1", "true", "yes", "on"}:
            try:
                fetched = preload_curves(parallel=True)
                if fetched:
                    logger.info("Curve cache preloaded: %s", fetched)
            except Exception as e:
                logger.warning("Curve cache preload failed: %s", e)
        st.session_state.curves_preloaded = True
    
    # Initialize session state for navigation
    if "current_section" not in st.session_state:
        st.session_state.current_section = "home"
        
    # Build Sidebar
    with st.sidebar:
        st.markdown("<div class='pika-sidebar-brand'><span class='brand-icon'>⚡</span><h2>PIKACHU</h2><p>Macro & Risk Terminal</p><span class='brand-version'>v2.5</span></div>", unsafe_allow_html=True)

        # ── Theme Selector ──
        selected_theme = st.selectbox(
            "🎨 Theme",
            options=get_theme_names(),
            index=get_theme_names().index(st.session_state.theme),
            key="theme_selector",
        )
        if selected_theme != st.session_state.theme:
            st.session_state.theme = selected_theme
            st.rerun()

        # \U0001F4F6 DataHub Status ??
        status = get_services_status()
        sql_icon = "\U0001F7E2" if status["sql"] else "\U0001F534"
        bbg_icon = "\U0001F7E2" if status["bloomberg"] else "\U0001F534"
        wind_icon = "\U0001F7E2" if status["wind"] else "\U0001F534"
        
        st.markdown(
            f"""
            <div style='margin-bottom: 20px; padding: 12px; background-color: var(--bg-card); border-radius: 6px; border: 1px solid var(--border-subtle); color: var(--text-primary);'>
                <div style='font-size: 0.85em; font-weight: bold; color: var(--accent-amber); margin-bottom: 8px; text-transform: uppercase; letter-spacing: 0.5px;'>\U0001F4F6 DataHub Status</div>
                <div style='font-size: 0.85em; display: flex; justify-content: space-between; margin-bottom: 4px; color: var(--text-secondary);'>
                    <span>SQL Server</span> <span style='font-weight: bold;'>{sql_icon} {"Online" if status["sql"] else "Offline"}</span>
                </div>
                <div style='font-size: 0.85em; display: flex; justify-content: space-between; margin-bottom: 4px; color: var(--text-secondary);'>
                    <span>Bloomberg</span> <span style='font-weight: bold;'>{bbg_icon} {"Online" if status["bloomberg"] else "Offline"}</span>
                </div>
                <div style='font-size: 0.85em; display: flex; justify-content: space-between; color: var(--text-secondary);'>
                    <span>Wind API</span> <span style='font-weight: bold;'>{wind_icon} {"Online" if status["wind"] else "Offline"}</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True
        )

        # Group sections for a collapsible menu
        section_groups = {}
        current_group = "Menu"
        for name, key in SECTIONS:
            if key is None:
                current_group = name
                section_groups[current_group] = []
            else:
                if current_group not in section_groups:
                    section_groups[current_group] = []
                section_groups[current_group].append((name, key))
                
        # Render each group inside an expander to save space
        for group_name, items in section_groups.items():
            # Automatically expand the group containing the currently active tab
            is_group_active = any(st.session_state.current_section == key for _, key in items)
            
            with st.expander(group_name, expanded=is_group_active):
                for name, key in items:
                    is_active = st.session_state.current_section == key
                    btn_type = "primary" if is_active else "secondary"
                    
                    if st.button(name, key=f"nav_{key}", use_container_width=True, type=btn_type):
                        st.session_state.current_section = key
                        st.rerun()

    # Render main content
    _render_section(st.session_state.current_section)

if __name__ == "__main__":
    main()


