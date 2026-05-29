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
sys.path.append('U:/PythonN')
os.chdir('U:/pythonN')
from src.core.cfg_base import sql_string, sql_maria, sql_fast, MINIMAX_API_KEY, MINIMAX_BASE_URL, MINIMAX_MODEL
from src.data.s_sql import sql_tbl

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

# Seasonality Scanner
try:
    from src.dashboard.seasonality_tab import render_seasonality_scanner
except ImportError as e:
    print(f"[pikachu] Seasonality tab not available: {e}")
    def render_seasonality_scanner():
        st.warning("Seasonality tab not available.")

# Strategy Backtester
try:
    from src.dashboard.backtest_tab import render_backtest_tab
except ImportError as e:
    print(f"[pikachu] Backtest tab not available: {e}")
    def render_backtest_tab():
        st.warning("Backtest tab not available.")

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
                            st.plotly_chart(fig, use_container_width=True)
                    except Exception as e:
                        st.error(f"Error loading ticker: {e}")
        except Exception as e:
            st.error(f"Error loading worksheet: {e}")


# ============================================================================
# Tab 3: Data Prep — Variable Workshop
# ============================================================================

from src.dashboard.data_prep_tab import render_data_prep_tab



# ============================================================================
# Tab 3b: QuantLib Pricer & Curve Builder
# ============================================================================

from src.dashboard.quantlib_tab import render_quantlib_tab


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
        from src.dashboard.engines.data_analysis_engine import DataAnalysisEngine
        engine = DataAnalysisEngine()
        df = engine.generate_sample_data()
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
                    from src.dashboard.engines.data_analysis_engine import DataAnalysisEngine
                    engine = DataAnalysisEngine()
                    result = engine.run_risk_scoring(df, periods, confidence)
                    st.dataframe(result, use_container_width=True)
                    
                    # Visualize
                    fig = go.Figure()
                    fig.add_trace(go.Bar(
                        x=result.index,
                        y=result['VAR'],
                        name='VAR Components'
                    ))
                    fig.update_layout(title="Risk Metrics", template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
                    st.plotly_chart(fig, use_container_width=True)
                except Exception as e:
                    st.error(f"Error: {e}")
        
        elif analysis_type == "Bubble Detection":
            st.subheader("Market Bubble Detection")
            st.info("Bubble detection has been migrated to src/strategies/implementations")
        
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
                    from src.dashboard.engines.data_analysis_engine import DataAnalysisEngine
                    engine = DataAnalysisEngine()
                    result_css = engine.run_momentum_analysis(df, lb, zlb, avg)
                    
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
                    from src.dashboard.engines.data_analysis_engine import DataAnalysisEngine
                    engine = DataAnalysisEngine()
                    shock_list = [float(s.strip()) for s in shocks.split(',')]
                    result = engine.run_stress_test(df, shock_list)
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
# New Tabs (Monte Carlo, Scenario Strategy, LLM Assistant)
# ============================================================================

from src.dashboard.monte_carlo_tab import render_monte_carlo_tab
from src.dashboard.scenario_tab import render_scenario_tab
from src.dashboard.fxvol_tab import render_fxvol_tab
from src.dashboard.macro_scoring_tab import render_macro_scoring_tab


# ============================================================================
# Main App
# ============================================================================

DARK_THEME_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap');

/* ══════════════════════════════════════════════════════════════
   PIKACHU DARK THEME — Premium Hedge-Fund Terminal Aesthetic
   ══════════════════════════════════════════════════════════════ */

/* ── CSS Custom Properties ── */
:root {
    --bg-primary:    #0f1117;
    --bg-secondary:  #161b22;
    --bg-tertiary:   #1c2333;
    --bg-card:       rgba(255, 255, 255, 0.035);
    --bg-card-hover: rgba(255, 255, 255, 0.06);
    --border-subtle: rgba(255, 255, 255, 0.06);
    --border-accent: rgba(67, 97, 238, 0.3);
    --text-primary:  #e6edf3;
    --text-secondary:#8b949e;
    --text-muted:    #5a6370;
    --accent-blue:   #4361ee;
    --accent-cyan:   #00d4ff;
    --accent-green:  #00f5d4;
    --accent-red:    #ff6b6b;
    --accent-amber:  #ffbe0b;
    --glow-blue:     0 0 20px rgba(67, 97, 238, 0.15);
    --glow-cyan:     0 0 15px rgba(0, 212, 255, 0.1);
}

/* ── Global Foundations ── */
html, body, [class*="css"] {
    font-family: 'Inter', -apple-system, 'Segoe UI', sans-serif !important;
    color: var(--text-primary) !important;
}
.stApp {
    background: var(--bg-primary) !important;
}

/* ── Compact Layout ── */
section.main > div { padding-top: 0.5rem !important; padding-bottom: 0.2rem !important; }
div.block-container { padding: 0.5rem 1.5rem 0.5rem !important; max-width: 100% !important; }
.element-container { margin: 0 !important; }
.row-widget.stButton { margin: 0 !important; }
.stSelectbox, .stMultiSelect, .stSlider, .stTextInput, .stNumberInput { margin-bottom: 0.25rem !important; }
div[data-testid="stExpander"] > details { margin-bottom: 0 !important; }
.stAlert, div[data-testid="stNotification"] { margin-bottom: 0.2rem !important; }
div[data-testid="column"] { gap: 0.5rem !important; }

/* ── Hero Banner with Shimmer ── */
@keyframes pika-shimmer {
    0%   { background-position: -200% center; }
    100% { background-position: 200% center; }
}
.pika-hero {
    background: linear-gradient(135deg, #0d1b2a 0%, #1b2838 30%, #1a2744 60%, #0d1b2a 100%);
    border: 1px solid var(--border-accent);
    border-radius: 12px;
    padding: 0.7rem 1.4rem 0.5rem 1.4rem;
    margin-bottom: 0.6rem;
    position: relative;
    overflow: hidden;
    box-shadow: var(--glow-blue);
}
.pika-hero::before {
    content: '';
    position: absolute; inset: 0;
    background: linear-gradient(90deg, transparent 25%, rgba(67,97,238,0.06) 50%, transparent 75%);
    background-size: 200% 100%;
    animation: pika-shimmer 6s ease-in-out infinite;
    pointer-events: none;
}
.pika-hero h1 {
    font-size: 1.35rem; font-weight: 800;
    background: linear-gradient(90deg, #ffffff, var(--accent-cyan));
    -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    margin: 0; position: relative; z-index: 1;
    letter-spacing: -0.01em;
}
.pika-hero p {
    color: var(--text-secondary); font-size: 0.72rem;
    margin: 0; letter-spacing: 0.04em; position: relative; z-index: 1;
    text-transform: uppercase;
}

/* ── Glassmorphism Metric Cards ── */
div[data-testid="metric-container"] {
    background: var(--bg-card) !important;
    backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px);
    border: 1px solid var(--border-subtle) !important;
    border-radius: 10px;
    padding: 0.5rem 0.8rem !important;
    box-shadow: var(--glow-cyan);
    margin-bottom: 0.4rem !important;
    transition: border-color 0.25s ease, box-shadow 0.25s ease;
}
div[data-testid="metric-container"]:hover {
    border-color: var(--border-accent) !important;
    box-shadow: var(--glow-blue);
}
div[data-testid="metric-container"] label {
    color: var(--text-secondary) !important;
    font-size: 0.66rem !important; font-weight: 500;
    text-transform: uppercase; letter-spacing: 0.08em;
}
div[data-testid="metric-container"] div[data-testid="stMetricValue"] {
    color: var(--accent-cyan) !important;
    font-size: 1.25rem !important; font-weight: 700;
}
div[data-testid="metric-container"] div[data-testid="stMetricDelta"] {
    font-size: 0.72rem !important;
}
div[data-testid="metric-container"] div[data-testid="stMetricDelta"] svg { display: inline; }
div[data-testid="metric-container"] [data-testid="stMetricDelta"][style*="color: rgb(9, 171, 59)"],
div[data-testid="metric-container"] [data-testid="stMetricDelta"][style*="color: green"] {
    color: var(--accent-green) !important;
}
div[data-testid="metric-container"] [data-testid="stMetricDelta"][style*="color: rgb(255, 43, 43)"],
div[data-testid="metric-container"] [data-testid="stMetricDelta"][style*="color: red"] {
    color: var(--accent-red) !important;
}

/* ── Section Headers ── */
.pika-section {
    color: var(--text-primary); font-size: 0.88rem; font-weight: 600;
    border-left: 3px solid var(--accent-blue);
    padding-left: 0.6rem; margin: 0.5rem 0 0.3rem 0;
}

/* ── Sidebar ── */
section[data-testid="stSidebar"] {
    background: var(--bg-secondary) !important;
    border-right: 1px solid var(--border-subtle) !important;
}
section[data-testid="stSidebar"] > div { padding: 0.3rem 0.6rem !important; }
section[data-testid="stSidebar"] .stSelectbox label,
section[data-testid="stSidebar"] .stMultiSelect label,
section[data-testid="stSidebar"] .stTextInput label,
section[data-testid="stSidebar"] .stNumberInput label,
section[data-testid="stSidebar"] .stSlider label {
    color: var(--text-secondary) !important;
}

/* ── Sidebar Brand ── */
.pika-sidebar-brand {
    text-align: center; padding: 0.6rem 0 0.5rem 0;
    border-bottom: 1px solid var(--border-subtle);
    margin-bottom: 0.4rem;
}
.pika-sidebar-brand .brand-icon {
    font-size: 2rem; display: block; line-height: 1;
    filter: drop-shadow(0 0 8px rgba(0, 212, 255, 0.5));
    margin-bottom: 0.2rem;
}
.pika-sidebar-brand h2 {
    color: var(--text-primary) !important; font-size: 1rem; font-weight: 800;
    margin: 0; letter-spacing: 0.12em;
}
.pika-sidebar-brand p {
    color: var(--text-muted); font-size: 0.6rem; margin: 0.1rem 0 0 0;
    text-transform: uppercase; letter-spacing: 0.06em;
}
.pika-sidebar-brand .brand-version {
    display: inline-block; background: var(--bg-card); border: 1px solid var(--border-subtle);
    border-radius: 4px; padding: 0 5px; font-size: 0.55rem; color: var(--accent-cyan);
    margin-top: 0.2rem; font-weight: 500;
}

/* ── Badges (Dark Mode) ── */
.badge { display: inline-block; border-radius: 4px; padding: 2px 8px; font-size: 0.7rem; font-weight: 600; }
.badge-pass { background: rgba(0,245,212,0.12); color: var(--accent-green); border: 1px solid rgba(0,245,212,0.3); }
.badge-fail { background: rgba(255,107,107,0.12); color: var(--accent-red); border: 1px solid rgba(255,107,107,0.3); }
.badge-warn { background: rgba(255,190,11,0.12); color: var(--accent-amber); border: 1px solid rgba(255,190,11,0.3); }

/* ── Sidebar Labels ── */
.sidebar-hub-label {
    color: var(--text-secondary); font-size: 0.7rem !important; font-weight: 600;
    text-transform: uppercase; letter-spacing: 0.06em;
    padding: 0.15rem 0 0.05rem 0; display: block;
}
.sidebar-section-header {
    color: var(--text-muted); font-size: 0.58rem !important; font-weight: 700 !important;
    text-transform: uppercase; letter-spacing: 0.1em;
    padding: 0.3rem 0 0.1rem 0.2rem;
    border-top: 1px solid var(--border-subtle); margin-top: 0.1rem;
}
.sidebar-section-header:first-of-type { border-top: none; margin-top: 0; }

/* ── Tabs — Pill Style ── */
.stTabs [data-baseweb="tab-list"] {
    background: var(--bg-card); border-radius: 8px;
    padding: 3px; gap: 2px;
    border: 1px solid var(--border-subtle);
}
.stTabs [data-baseweb="tab"] {
    font-size: 0.74rem !important; padding: 0.3rem 0.7rem !important;
    border-radius: 6px !important;
    color: var(--text-secondary) !important;
    background: transparent !important;
    border: none !important;
    transition: all 0.2s ease;
}
.stTabs [data-baseweb="tab"]:hover {
    color: var(--text-primary) !important;
    background: rgba(255,255,255,0.04) !important;
}
.stTabs [data-baseweb="tab"][aria-selected="true"] {
    color: var(--accent-cyan) !important;
    background: rgba(67, 97, 238, 0.12) !important;
    font-weight: 600;
    box-shadow: 0 0 10px rgba(67, 97, 238, 0.08);
}
.stTabs [data-baseweb="tab-highlight"] {
    background-color: var(--accent-blue) !important;
    height: 2px !important; border-radius: 1px;
}
.stTabs { margin-bottom: 0 !important; }
.stTabs > div:first-child { margin-bottom: 0 !important; }

/* ── Buttons ── */
button[kind="primary"], .stButton > button[kind="primary"],
button[data-testid="stBaseButton-primary"] {
    background: linear-gradient(135deg, var(--accent-blue), #6366f1) !important;
    color: #ffffff !important; border: none !important;
    border-radius: 8px; font-weight: 600; font-size: 0.78rem;
    box-shadow: 0 2px 8px rgba(67, 97, 238, 0.25);
    transition: transform 0.15s ease, box-shadow 0.15s ease;
}
button[kind="primary"]:hover, .stButton > button[kind="primary"]:hover,
button[data-testid="stBaseButton-primary"]:hover {
    transform: translateY(-1px);
    box-shadow: 0 4px 14px rgba(67, 97, 238, 0.35) !important;
}
button[kind="secondary"], .stButton > button[kind="secondary"],
button[data-testid="stBaseButton-secondary"],
.stButton > button {
    background: var(--bg-card) !important;
    color: var(--text-primary) !important;
    border: 1px solid var(--border-subtle) !important;
    border-radius: 8px; font-weight: 500; font-size: 0.76rem;
    transition: border-color 0.2s ease, background 0.2s ease;
}
button[kind="secondary"]:hover, .stButton > button[kind="secondary"]:hover,
button[data-testid="stBaseButton-secondary"]:hover,
.stButton > button:hover {
    border-color: var(--border-accent) !important;
    background: var(--bg-card-hover) !important;
}

/* ── Form Inputs (Dark) ── */
div[data-baseweb="select"] > div,
div[data-baseweb="input"] > div,
div[data-baseweb="textarea"] > div {
    background-color: var(--bg-tertiary) !important;
    border-color: var(--border-subtle) !important;
    color: var(--text-primary) !important;
    border-radius: 8px !important;
}
div[data-baseweb="select"] > div:focus-within,
div[data-baseweb="input"] > div:focus-within {
    border-color: var(--accent-blue) !important;
    box-shadow: 0 0 0 1px var(--accent-blue) !important;
}
div[data-baseweb="popover"] > div {
    background-color: var(--bg-secondary) !important;
    border: 1px solid var(--border-subtle) !important;
}
li[role="option"] {
    color: var(--text-primary) !important;
}
li[role="option"]:hover, li[role="option"][aria-selected="true"] {
    background-color: rgba(67, 97, 238, 0.15) !important;
}

/* ── Slider (Dark) ── */
div[data-baseweb="slider"] div[role="slider"] {
    background-color: var(--accent-blue) !important;
    border-color: var(--accent-blue) !important;
}
div[data-baseweb="slider"] div[data-testid="stTickBar"] > div {
    background: var(--text-muted) !important;
}

/* ── Multiselect Tags ── */
span[data-baseweb="tag"] {
    background-color: rgba(67, 97, 238, 0.18) !important;
    border: 1px solid rgba(67, 97, 238, 0.35) !important;
    color: var(--accent-cyan) !important;
    border-radius: 5px !important;
}
span[data-baseweb="tag"] span { color: var(--text-secondary) !important; }

/* ── Expanders ── */
div[data-testid="stExpander"] > details {
    background: var(--bg-card) !important;
    border: 1px solid var(--border-subtle) !important;
    border-radius: 10px !important;
}
div[data-testid="stExpander"] > details > summary {
    color: var(--text-primary) !important;
    font-weight: 500;
}
div[data-testid="stExpander"] > details[open] {
    border-color: var(--border-accent) !important;
}

/* ── Alerts & Notifications ── */
div[data-testid="stNotification"],
.stAlert {
    background: var(--bg-card) !important;
    border-radius: 8px !important;
    color: var(--text-primary) !important;
}

/* ── Dataframes ── */
div[data-testid="stDataFrame"] { font-size: 0.78rem !important; margin-bottom: 0 !important; }
div[data-testid="stDataFrame"] td, div[data-testid="stDataFrame"] th { padding: 0.2rem 0.5rem !important; }

/* ── Plotly Charts ── */
.js-plotly-plot { margin-bottom: 0 !important; }

/* ── Headings ── */
h1, h2, h3 { margin: 0.3rem 0 0.2rem 0 !important; color: var(--text-primary) !important; }
.stMarkdown p { margin: 0 0 0.1rem 0 !important; color: var(--text-primary) !important; }
.stMarkdown a { color: var(--accent-cyan) !important; }

/* ── Caption & Small Text ── */
.stCaption, div[data-testid="stCaptionContainer"] span {
    color: var(--text-muted) !important;
}

/* ── Custom Scrollbar ── */
::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: var(--bg-primary); }
::-webkit-scrollbar-thumb { background: var(--text-muted); border-radius: 3px; }
::-webkit-scrollbar-thumb:hover { background: var(--text-secondary); }

/* ── Dividers ── */
hr { border-color: var(--border-subtle) !important; }

/* ── Toast / Spinner ── */
div[data-testid="stStatusWidget"] label {
    color: var(--text-secondary) !important;
}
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
    ("🎯 Seasonality Scanner","seasonality"),
    ("🌎 Macro Scoring",     "macro_scoring"),
    ("🔄 Strategy Backtester", "backtest"),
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
    "seasonality": "🎯 Seasonality Scanner",
    "macro_scoring": "🌎 9-Angle Macro Scoring",
    "backtest":    "🔄 Strategy Backtester & Optimizer",
}


def main():
    """Main function to render the unified dashboard."""
    st.markdown(DARK_THEME_CSS, unsafe_allow_html=True)

    # ── Sidebar navigation ─────────────────────────────────────
    st.sidebar.markdown(
        """<div class="pika-sidebar-brand">
            <span class="brand-icon">⚡</span>
            <h2>PIKACHU</h2>
            <p>Quant Analytics Dashboard</p>
            <span class="brand-version">v2.0</span>
        </div>""",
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
    elif section == "seasonality":
        render_seasonality_scanner()
    elif section == "macro_scoring":
        render_macro_scoring_tab()
    elif section == "backtest":
        render_backtest_tab()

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
        lookback = st.slider("Lookback (days)", 30, 500, 252, key="riskv_rv_lookback")
        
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
                    
                    st.plotly_chart(res['fig_spread'], use_container_width=True)
                    
                    ch1, ch2 = st.columns(2)
                    with ch1: st.plotly_chart(res['fig_hr'], use_container_width=True)
                    with ch2: st.plotly_chart(res['fig_corr'], use_container_width=True)
            except Exception as e:
                st.error(f"Pair analysis error: {e}")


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
            from src.data.s_data_load import load_risk_metrics_duckdb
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
                from src.data.s_data_load import sync_riskv_to_duckdb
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
                    from src.core import api_bloomberg as bw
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
                    from src.core import api_bloomberg as bw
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
                    from src.dashboard.engines.fx_points_engine import FXPointsEngine
                    engine = FXPointsEngine()
                    res = engine.get_funding_monitor(fm_pair, fm_roll, fm_lookback)
                    
                    if not res['success']:
                        st.warning(res['msg'])
                    else:
                        st.success(f"Spot: {res['spot']:.4f}  |  {res['quote_ccy']}  |  Roll: {fm_roll}  |  "
                                   f"Latest completed period for each tenor")

                        st.dataframe(res['df_styled'], use_container_width=True)
                        st.plotly_chart(res['fig'], use_container_width=True)
                        st.info("📌 " + res['insight'])

                except Exception as e:
                    st.error(f"Funding monitor error: {e}")


if __name__ == "__main__":
    main()
