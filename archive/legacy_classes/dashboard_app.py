# -*- coding: utf-8 -*-
"""
Hedge Fund Manager Dashboard - Bloomberg-style multi-tab layout
Usage: streamlit run dashboard_app.py
"""

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import datetime
import pytz
import sys, os

sys.path.append('U:/PythonN')
os.chdir('U:/pythonN')

from c_ws import WORKSHEETS
from c_vari import c_vari
import api_bloomberg as bw

st.set_page_config(page_title="HF Dashboard", page_icon="📊", layout="wide", initial_sidebar_state="collapsed")

# ── Session State ──────────────────────────────────────────────────────────────
if 'initialized' not in st.session_state:
    st.session_state.chart_tickers = []
    st.session_state.last_refresh = None
    st.session_state.tab_data = {}
    st.session_state.initialized = True

# ── Helpers ────────────────────────────────────────────────────────────────────
@st.cache_data(ttl=300)
def load_ws(ws_name, days=365):
    ws = WORKSHEETS[ws_name]
    ws.ref(days=days)
    ws.res()
    return ws

@st.cache_data(ttl=300)
def get_ticker_ts(ticker, days=365):
    try:
        var = c_vari(ticker, days1=days)
        var.ref()
        return var.df_raw if var.df_raw is not None and not var.df_raw.empty else None
    except:
        return None

def format_cell(val, decimals=2):
    if pd.isna(val):
        return ""
    try:
        return f"{float(val):.{decimals}f}"
    except:
        return str(val)

def color_change(val):
    """Return color style for positive/negative values"""
    if pd.isna(val):
        return ""
    try:
        v = float(val)
        if v > 0:
            return "color: green; font-weight: bold"
        elif v < 0:
            return "color: red; font-weight: bold"
    except:
        pass
    return ""

@st.cache_data(ttl=300)
def get_macro_indicators():
    """Fetch Asia macro indicators"""
    Asia_ED = {
        "CN": {"GDP": "CNGDPYOY Index", "CPI": "CN CPI CYOY Index", "IND": "CN IP CYOY Index"},
        "HK": {"GDP": "HK GDP CYOY Index", "CPI": "HK CPI CYOY Index", "IND": "HK IP CYOY Index"},
        "JP": {"GDP": "JP GDP CYOY Index", "CPI": "JP CPI CYOY Index", "IND": "JP IP CYOY Index"},
        "SG": {"GDP": "SG GDP CYOY Index", "CPI": "SG CPI CYOY Index", "IND": "SG IP CYOY Index"},
        "TH": {"GDP": "TH GDP CYOY Index", "CPI": "TH CPI CYOY Index", "IND": "TH IP CYOY Index"},
        "IN": {"GDP": "IN GDP CYOY Index", "CPI": "IN CPI CYOY Index", "IND": "IN IP CYOY Index"},
    }
    
    macro_data = {}
    for country, indicators in Asia_ED.items():
        tickers = list(indicators.values())
        try:
            df = bw.bdp(tickers, ["px_last"])
            macro_data[country] = df.iloc[:, 0].to_dict() if not df.empty else {}
        except:
            macro_data[country] = {}
    return macro_data

# ── Header ─────────────────────────────────────────────────────────────────────
col1, col2, col3 = st.columns([3, 1, 1])
sgt = pytz.timezone('Asia/Singapore')
now_sgt = datetime.now(sgt).strftime("%Y-%m-%d %H:%M:%S SGT")
col1.markdown(f"### 📊 Hedge Fund Dashboard")
col2.caption(f"🕐 {now_sgt}")
if col3.button("🔄 Refresh", use_container_width=True):
    st.cache_data.clear()
    st.session_state.last_refresh = datetime.now(sgt).strftime("%H:%M:%S")
    st.rerun()

if st.session_state.last_refresh:
    st.caption(f"Last refresh: {st.session_state.last_refresh}")
st.markdown("---")

# ── Tabs ───────────────────────────────────────────────────────────────────────
tab_overview, tab_fx, tab_rates, tab_eq, tab_macro, tab_chart = st.tabs(
    ["📈 Overview", "💱 FX & Vol", "📊 Rates", "🏢 Equities", "🌍 Macro", "📉 Chart"]
)

# ── TAB: OVERVIEW ──────────────────────────────────────────────────────────────
with tab_overview:
    st.subheader("Market Snapshot")
    
    # Key metrics row
    m1, m2, m3, m4, m5, m6 = st.columns(6)
    key_tickers = {
        "DXY": "DXY Curncy",
        "CNH": "CNH Curncy",
        "JPY": "JPY Curncy",
        "Gold": "XAU Curncy",
        "SPX": "SPX Index",
        "UST10Y": "USGG10YR Curncy"
    }
    
    metrics = {}
    for ticker_name, bbg_ticker in key_tickers.items():
        ts = get_ticker_ts(bbg_ticker, days=5)
        if ts is not None and not ts.empty:
            close_col = 'close' if 'close' in ts.columns else ts.columns[0]
            last = ts[close_col].iloc[-1]
            prev = ts[close_col].iloc[-2] if len(ts) > 1 else last
            chg = last - prev
            metrics[ticker_name] = {"last": last, "chg": chg}
    
    cols = [m1, m2, m3, m4, m5, m6]
    for i, (name, col) in enumerate(zip(key_tickers.keys(), cols)):
        if name in metrics:
            m = metrics[name]
            chg_str = f"{m['chg']:+.2f}" if m['chg'] != 0 else "0.00"
            color = "🟢" if m['chg'] > 0 else "🔴" if m['chg'] < 0 else "⚪"
            col.metric(name, f"{m['last']:.2f}", f"{chg_str} {color}")
    
    st.markdown("---")
    st.subheader("FX Overnight Vol & Implied Moves")
    
    try:
        onvol_ws = load_ws('onvol', days=1)
        if onvol_ws.ressheet is not None and not onvol_ws.ressheet.empty:
            st.dataframe(onvol_ws.to_streamlit(), use_container_width=True, height=300)
    except Exception as e:
        st.warning(f"Could not load onvol: {e}")

# ── TAB: FX & VOL ──────────────────────────────────────────────────────────────
with tab_fx:
    st.subheader("FX & Rates")
    
    col1, col2 = st.columns(2)
    
    with col1:
        st.markdown("#### China Macro")
        try:
            china_ws = load_ws('china', days=1)
            if china_ws.ressheet is not None and not china_ws.ressheet.empty:
                st.dataframe(china_ws.to_streamlit(), use_container_width=True, height=250)
        except Exception as e:
            st.warning(f"Error: {e}")
    
    with col2:
        st.markdown("#### HKD Rates & Forwards")
        try:
            hks_ws = load_ws('sheet2', days=1)
            if hks_ws.ressheet is not None and not hks_ws.ressheet.empty:
                st.dataframe(hks_ws.to_streamlit(), use_container_width=True, height=250)
        except Exception as e:
            st.warning(f"Error: {e}")
    
    st.markdown("---")
    st.markdown("#### FX Overnight Vol")
    try:
        onvol_ws = load_ws('onvol', days=1)
        if onvol_ws.ressheet is not None and not onvol_ws.ressheet.empty:
            st.dataframe(onvol_ws.to_streamlit(), use_container_width=True, height=300)
    except Exception as e:
        st.warning(f"Error: {e}")

# ── TAB: RATES ─────────────────────────────────────────────────────────────────
with tab_rates:
    st.subheader("Fixed Income")
    
    col1, col2 = st.columns(2)
    
    with col1:
        st.markdown("#### US Rates & Spreads")
        try:
            usa_ws = load_ws('usa', days=10)
            if usa_ws.ressheet is not None and not usa_ws.ressheet.empty:
                st.dataframe(usa_ws.to_streamlit(), use_container_width=True, height=250)
        except Exception as e:
            st.warning(f"Error: {e}")
    
    with col2:
        st.markdown("#### Bond Futures")
        try:
            bf_ws = load_ws('bond_futures', days=10)
            if bf_ws.ressheet is not None and not bf_ws.ressheet.empty:
                st.dataframe(bf_ws.ressheet, use_container_width=True, height=250)
        except Exception as e:
            st.warning(f"Error: {e}")
    
    st.markdown("---")
    st.markdown("#### Implied Vol & Moves")
    try:
        fv_ws = load_ws('fut_vol', days=1)
        if fv_ws.ressheet is not None and not fv_ws.ressheet.empty:
            st.dataframe(fv_ws.to_streamlit(), use_container_width=True, height=250)
    except Exception as e:
        st.warning(f"Error: {e}")

# ── TAB: EQUITIES ──────────────────────────────────────────────────────────────
with tab_eq:
    st.subheader("Equity Markets")
    
    with st.expander("🇨🇳 China Cross-Border ETFs", expanded=True):
        try:
            etf_ws = load_ws('chinaetf', days=1)
            if etf_ws.ressheet is not None and not etf_ws.ressheet.empty:
                st.dataframe(etf_ws.to_streamlit(), use_container_width=True, height=250)
        except Exception as e:
            st.warning(f"Error: {e}")
    
    with st.expander("🇨🇳 National Team ETFs", expanded=False):
        try:
            nat_ws = load_ws('chinant', days=100)
            if nat_ws.ressheet is not None and not nat_ws.ressheet.empty:
                st.dataframe(nat_ws.to_streamlit(), use_container_width=True, height=250)
        except Exception as e:
            st.warning(f"Error: {e}")
    
    with st.expander("🤖 Robotics Stocks", expanded=False):
        try:
            robot_ws = load_ws('robot', days=100)
            if robot_ws.ressheet is not None and not robot_ws.ressheet.empty:
                st.dataframe(robot_ws.to_streamlit(), use_container_width=True, height=250)
        except Exception as e:
            st.warning(f"Error: {e}")
    
    with st.expander("🇹🇼 Taiwan Insurers", expanded=False):
        try:
            tw_ws = load_ws('twlifer', days=10)
            if tw_ws.ressheet is not None and not tw_ws.ressheet.empty:
                st.dataframe(tw_ws.to_streamlit(), use_container_width=True, height=250)
        except Exception as e:
            st.warning(f"Error: {e}")

# ── TAB: MACRO ─────────────────────────────────────────────────────────────────
with tab_macro:
    st.subheader("Macro Indicators by Country")
    
    col1, col2 = st.columns(2)
    
    with col1:
        st.markdown("#### CPI Last 6M Annualized")
        try:
            cpi_ws = load_ws('cpi_last6', days=1)
            if cpi_ws.ressheet is not None and not cpi_ws.ressheet.empty:
                st.dataframe(cpi_ws.to_streamlit(), use_container_width=True, height=250)
        except Exception as e:
            st.warning(f"Error: {e}")
    
    with col2:
        st.markdown("#### Asia Macro Heatmap")
        try:
            macro_data = get_macro_indicators()
            heatmap_df = pd.DataFrame(macro_data).T
            heatmap_df = heatmap_df.fillna(0)
            
            def style_heatmap(val):
                if pd.isna(val) or val == 0:
                    return ""
                try:
                    v = float(val)
                    if v > 0:
                        intensity = min(abs(v) / 10, 1)
                        return f"background-color: rgba(0, 200, 0, {intensity * 0.7}); color: black"
                    else:
                        intensity = min(abs(v) / 10, 1)
                        return f"background-color: rgba(200, 0, 0, {intensity * 0.7}); color: white"
                except:
                    return ""
            
            styled = heatmap_df.style.map(style_heatmap)
            st.dataframe(styled, use_container_width=True, height=250)
        except Exception as e:
            st.warning(f"Could not load macro data: {e}")

# ── TAB: CHART ─────────────────────────────────────────────────────────────────
with tab_chart:
    st.subheader("Multi-Ticker Chart")
    
    col1, col2, col3 = st.columns(3)
    with col1:
        days_option = st.select_slider("Period", options=[30, 60, 90, 180, 365, 730], value=365)
    with col2:
        chart_type = st.radio("Type", ["Line", "Candlestick"], horizontal=True)
    with col3:
        normalize_100 = st.toggle("Normalize to 100", value=False)
    
    ticker_input = st.text_input("Add ticker (Bloomberg format)", placeholder="e.g., CNH Curncy")
    if ticker_input and st.button("➕ Add"):
        if ticker_input not in st.session_state.chart_tickers:
            st.session_state.chart_tickers.append(ticker_input)
            st.rerun()
    
    if st.session_state.chart_tickers:
        cols = st.columns([4, 1])
        for i, t in enumerate(st.session_state.chart_tickers):
            c1, c2 = cols
            c1.text(f"• {t}")
            if c2.button("✕", key=f"rm_{i}"):
                st.session_state.chart_tickers.pop(i)
                st.rerun()
        
        if st.button("🗑️ Clear All"):
            st.session_state.chart_tickers = []
            st.rerun()
        
        st.markdown("---")
        
        COLORS = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd', '#8c564b']
        fig = go.Figure()
        
        for idx, ticker in enumerate(st.session_state.chart_tickers):
            ts = get_ticker_ts(ticker, days=days_option)
            if ts is None or ts.empty:
                continue
            
            y_col = 'close' if 'close' in ts.columns else ts.columns[0]
            ts = ts.copy()
            
            if normalize_100:
                base = ts[y_col].iloc[0]
                if base and not pd.isna(base):
                    ts[y_col] = (ts[y_col] / base) * 100
                label = f"{ticker} (rebased)"
            else:
                label = ticker
            
            color = COLORS[idx % len(COLORS)]
            
            if chart_type == "Candlestick" and all(c in ts.columns for c in ['open', 'high', 'low', 'close']):
                trace = go.Candlestick(
                    x=ts.index, open=ts['open'], high=ts['high'],
                    low=ts['low'], close=ts['close'], name=ticker
                )
            else:
                trace = go.Scatter(
                    x=ts.index, y=ts[y_col], mode='lines', name=label,
                    line=dict(width=2, color=color)
                )
            
            fig.add_trace(trace)
        
        fig.update_layout(
            title="Timeseries",
            xaxis_title="Date",
            yaxis_title="Value (Rebased)" if normalize_100 else "Price",
            hovermode="x unified",
            template="plotly_white",
            height=600,
            margin=dict(l=40, r=60, t=80, b=40)
        )
        fig.update_xaxes(rangeslider_visible=True)
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("👈 Enter a ticker and click Add to display chart")

st.markdown("---")
st.caption("💻 HF Dashboard | Streamlit + Plotly | Data from Bloomberg")
