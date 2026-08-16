# -*- coding: utf-8 -*-
"""
Dedicated UI Test Runner App for BQNT Migrated Tabs.
Renders all 4 migrated tabs cleanly for browser automation.
"""

import sys
from pathlib import Path
PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import streamlit as st

st.set_page_config(
    page_title="BQNT Migrated Tabs Test Harness",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom Dark Theme styling
st.markdown("""
<style>
.stApp { background-color: #0d1117; color: #c9d1d9; }
h1, h2, h3, h4 { color: #58a6ff !important; }
</style>
""", unsafe_allow_html=True)

from src.dashboard.trade_scoring_tab import render_trade_scoring_tab
from src.dashboard.signal_radar_tab import render_signal_radar_tab
from src.dashboard.rates_rv_scanner_tab import render_rates_rv_scanner_tab
from src.dashboard.cross_asset_tab import render_cross_asset_tab

st.sidebar.title("⚡ BQNT Tools Suite")
selected_tool = st.sidebar.radio(
    "Select Migrated Module",
    [
        "🎯 Trade Scoring",
        "🌊 Multi-Tenor Momentum Matrix",
        "🌐 Global Rates Forward RV",
        "⚡ Correlation Breakdown Radar",
    ],
    key="bqnt_test_nav"
)

if selected_tool == "🎯 Trade Scoring":
    render_trade_scoring_tab()
elif selected_tool == "🌊 Multi-Tenor Momentum Matrix":
    render_signal_radar_tab()
elif selected_tool == "🌐 Global Rates Forward RV":
    render_rates_rv_scanner_tab()
elif selected_tool == "⚡ Correlation Breakdown Radar":
    render_cross_asset_tab()
