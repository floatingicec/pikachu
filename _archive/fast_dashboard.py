
import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import datetime, timedelta
import time
import builtins
import sys, os

sys.path.append('U:/PythonN')
os.chdir('U:/pythonN')

import api_bloomberg as bw
from cfg_base import bbg_fx_dict, bbg_eq_dict, bbg_fi_dict, bbg_cm_dict, bbg_code_dict

# ============================================================================
# Page Configuration & Styling
# ============================================================================
st.set_page_config(
    page_title="ANTIGRAVITY | PM Command Center",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="collapsed"
)

# Custom CSS — Glassmorphism + Premium Dark Theme
st.markdown("""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;500;600;700&display=swap');
    
    :root {
        --glass-bg: rgba(255, 255, 255, 0.04);
        --glass-border: rgba(255, 255, 255, 0.08);
        --accent-cyan: #00d2ff;
        --accent-orange: #ff9f1c;
        --accent-green: #00c853;
        --accent-red: #ff1744;
        --accent-purple: #7c4dff;
        --surface: #0e1117;
        --surface-elevated: #161b22;
    }

    html, body, [class*="css"] {
        font-family: 'Outfit', sans-serif;
        color: #e0e0e0;
    }

    .main { background-color: var(--surface); }

    .stMetric, .stDataFrame, .stPlotlyChart, div[data-testid="stExpander"] {
        background: var(--glass-bg);
        backdrop-filter: blur(12px);
        border: 1px solid var(--glass-border);
        border-radius: 15px;
        padding: 20px;
        box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.37);
        transition: transform 0.3s ease;
    }

    h1, h2, h3 {
        background: linear-gradient(90deg, #00d2ff 0%, #3a7bd5 50%, #7c4dff 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        font-weight: 600;
    }

    .stButton>button {
        background: linear-gradient(135deg, #00c6ff, #0072ff);
        color: white;
        border: none;
        border-radius: 10px;
        padding: 10px 25px;
        font-weight: 600;
        box-shadow: 0 4px 15px rgba(0, 198, 255, 0.3);
        transition: all 0.3s ease;
    }
    .stButton>button:hover {
        transform: translateY(-2px);
        box-shadow: 0 8px 25px rgba(0, 198, 255, 0.5);
    }

    .header-bar {
        padding: 1rem 1.5rem;
        background: rgba(14, 17, 23, 0.9);
        backdrop-filter: blur(20px);
        border-bottom: 1px solid var(--glass-border);
        display: flex;
        justify-content: space-between;
        align-items: center;
    }

    /* Signal Badges */
    .signal-buy { color: #00c853; font-weight: 700; font-size: 1.1em; }
    .signal-sell { color: #ff1744; font-weight: 700; font-size: 1.1em; }
    .signal-hold { color: #666; font-weight: 400; }

    /* Trade Idea Cards */
    .idea-card {
        background: linear-gradient(135deg, rgba(0,210,255,0.08), rgba(122,77,255,0.08));
        border: 1px solid rgba(0,210,255,0.2);
        border-radius: 15px;
        padding: 1.2rem;
        margin-bottom: 1rem;
        transition: transform 0.2s ease;
    }
    .idea-card:hover { transform: translateY(-3px); }

    .conviction-stars { color: #ff9f1c; font-size: 1.2em; letter-spacing: 2px; }

    /* Tabs */
    .stTabs [data-baseweb="tab-list"] {
        gap: 8px;
    }
    .stTabs [data-baseweb="tab"] {
        background: var(--glass-bg);
        border-radius: 8px;
        padding: 8px 16px;
        border: 1px solid var(--glass-border);
    }
    .stTabs [data-baseweb="tab"][aria-selected="true"] {
        border-bottom: 2px solid #e05c2a;
        color: #fff;
    }

    /* Two-column layout: left nav panel */
    div[data-testid="stVerticalBlock"] > div:first-child > div:first-child > div:first-child > div:first-child > div:first-child {
        display: flex;
        flex-direction: row;
        gap: 0;
    }
    div[data-testid="column"]:nth-child(1) {
        background: #161b22;
        border-right: 1px solid rgba(255,255,255,0.08);
        min-height: 100vh;
        padding: 0;
        width: 240px !important;
        flex-shrink: 0;
    }
    div[data-testid="column"]:nth-child(2) {
        padding: 1rem;
    }

    /* Left nav: group headers */
    .nav-group {
        color: #888;
        font-size: 0.7rem;
        text-transform: uppercase;
        padding: 12px 16px 4px;
        font-weight: 600;
        letter-spacing: 1px;
    }

    /* Left nav: item buttons */
    div[data-testid="column"]:nth-child(1) .stButton > button {
        background: transparent;
        border: none;
        color: #bbb;
        text-align: left;
        padding: 6px 16px 6px 24px;
        border-radius: 0;
        font-size: 0.85rem;
        width: 100%;
        display: block;
    }
    div[data-testid="column"]:nth-child(1) .stButton > button:hover {
        background: rgba(255,255,255,0.06);
        color: #fff;
    }
    div[data-testid="column"]:nth-child(1) .stButton > button:focus {
        box-shadow: none;
    }

    /* Active nav item */
    .nav-active button {
        background: rgba(0,210,255,0.1) !important;
        color: #00d2ff !important;
        border-left: 3px solid #00d2ff !important;
    }

    /* Left nav collapse expanders */
    div[data-testid="column"]:nth-child(1) .streamlit-expanderContent {
        padding-left: 0;
    }
    div[data-testid="column"]:nth-child(1) .streamlit-expanderHeader {
        background: rgba(255,255,255,0.03);
        color: #aaa;
        padding: 8px 16px;
        font-size: 0.8rem;
    }
    </style>
    """, unsafe_allow_html=True)

# ============================================================================
# Constants & Ticker Universes
# ============================================================================
MACRO_MAP = {
    "US": {"GDP": "GDP CYOY Index", "CPI": "CPI YOY Index", "IP": "IP  YOY Index", "UNE": "USURTOT Index"},
    "CN": {"GDP": "CNGDPYOY Index", "CPI": "CN CPI CYOY Index", "IP": "CN IP CYOY Index", "UNE": "CN UERATE Index"},
    "HK": {"GDP": "HK GDP CYOY Index", "CPI": "HK CPI CYOY Index", "IP": "HK IP CYOY Index", "UNE": "HK UERATE Index"},
    "JP": {"GDP": "JP GDP CYOY Index", "CPI": "JP CPI CYOY Index", "IP": "JP IP CYOY Index", "UNE": "JP UERATE Index"},
    "SG": {"GDP": "SG GDP CYOY Index", "CPI": "SG CPI CYOY Index", "IP": "SG IP CYOY Index", "UNE": "SG UERATE Index"},
    "KR": {"GDP": "KR GDP CYOY Index", "CPI": "KR CPI CYOY Index", "IP": "KR IP CYOY Index", "UNE": "KR UERATE Index"},
}

SIGNAL_UNIVERSES = {
    "G10 FX": ["CNH Curncy", "JPY Curncy", "EUR Curncy", "GBP Curncy", "AUD Curncy",
               "NZD Curncy", "SGD Curncy", "KRW Curncy", "THB Curncy"],
    "Asia Equity Indices": ["HSI Index", "SHCOMP Index", "KOSPI Index", "TWSE Index",
                            "NKY Index", "AS51 Index", "SENSEX Index"],
    "US Rates & Spreads": ["USSW10 Curncy", "USGG2YR Index", "USGG10YR Index",
                           "USGGBE10 Index", "MOVE Index"],
    "Commodities": ["XAU Curncy", "XAG Curncy", "CO1 Comdty", "HG1 Comdty", "CL1 Comdty"],
    "Custom": []
}

WORKSHEET_CONFIGS = {
    "China Macro": {
        "tickers": ["CNH Curncy", "CNH+12M Curncy", ".SCSBA Index", "CNRR007 Index",
                     "HI1 Index", "FCCNYFIX Index", "CNYMUSD Index", ".CHGOLD Index"],
        "dec": [4, 4, 0, 2, 0, 4, 4, 4],
        "fields": [["close"], ["EMA", 10], ["SMA", 22], ["SMA", 100], ["SMA", 252], ['mtdsum'], ['ytdsum']]
    },
    "HK Rates": {
        "tickers": ["EFBF3M Index", "HKDI3M Index", "HIHD03M Index", "HDDR1T Curncy",
                     "HKD+3M FMD Curncy", "HKD+6M FMD Curncy", "HKD+12M FMD Curncy", "HKTURN Index"],
        "dec": [4] * 8,
        "fields": [["close"], ["EMA", 10], ["SMA", 22], ["SMA", 100], ["SMA", 252], ['mtdsum'], ['ytdsum']]
    },
    "Bond Futures": {
        "tickers": ["TFS1 Comdty", "TFC1 Comdty", "TFT1 Comdty", "TU1 Comdty", "FV1 Comdty",
                     "TY1 Comdty", "UXY1 Comdty", "WN1 Comdty", "RX1 Comdty"],
        "dec": [2] * 9,
        "fields": [["close"], ["FUT_IMPLIED_REPO_RT"], ["FUT_CTD_NET_BASIS"], ["CTD_FORWARD_YTM_LAST"]]
    },
    "ON Implied Vol": {
        "tickers": ["EURUSDVON Curncy", "GBPUSDVON Curncy", "USDJPYVON Curncy", "USDCHFVON Curncy",
                     "AUDUSDVON Curncy", "NZDUSDVON Curncy", "USDCNHVON Curncy", "USDKRWVON Curncy",
                     "USDSGDVON Curncy", "USDINRVON Curncy", "XAUUSDVON Curncy"],
        "dec": [2] * 11,
        "fields": [["close"]]
    }
}

# ============================================================================
# Country Explorer — Ticker Configuration
# ============================================================================
COUNTRY_CURVES = {
    "USA": {
        "flag": "🇺🇸",
        "ccy": "USD",
        "money_market": {
            "O/N": "FEDL01 Index",
            "SOFR": "SOFRRATE Index",
            "1M": "US0001M Index",
            "3M": "US0003M Index",
            "6M": "US0006M Index",
            "12M": "US0012M Index",
        },
        "irs_curve": {
            "1Y": "USSW1 Curncy",
            "2Y": "USSW2 Curncy",
            "3Y": "USSW3 Curncy",
            "5Y": "USSW5 Curncy",
            "7Y": "USSW7 Curncy",
            "10Y": "USSW10 Curncy",
            "15Y": "USSW15 Curncy",
            "20Y": "USSW20 Curncy",
            "30Y": "USSW30 Curncy",
        },
        "fx_pair": None,
        "fx_fwd_ccy": None,
        "xccy_basis": {},
        "curve_ticker": "YCSW0490 Index",
    },
    "China (CNH)": {
        "flag": "🇨🇳",
        "ccy": "CNH",
        "money_market": {
            "O/N": "CCFDON Index",
            "1W": "CCFD1W Index",
            "1M": "CCFD1M Index",
            "3M": "CCFD3M Index",
            "6M": "CCFD6M Index",
            "12M": "CCFD1Y Index",
        },
        "irs_curve": {
            "1Y": "CCSWNI1 Curncy",
            "2Y": "CCSWNI2 Curncy",
            "3Y": "CCSWNI3 Curncy",
            "5Y": "CCSWNI5 Curncy",
            "7Y": "CCSWNI7 Curncy",
            "10Y": "CCSWNI10 Curncy",
        },
        "fx_pair": "USDCNH",
        "fx_fwd_ccy": "CNH",
        "xccy_basis": {
            "1Y": "CCBSU1 Curncy",
            "2Y": "CCBSU2 Curncy",
            "3Y": "CCBSU3 Curncy",
            "5Y": "CCBSU5 Curncy",
            "10Y": "CCBS10 Curncy",
        },
        "curve_ticker": "YCSW0045 Index",
    },
}

COUNTRY_FX_FWD_TENORS = ["SN", "1W", "1M", "2M", "3M", "4M", "5M", "6M", "9M", "1Y", "2Y"]

# ============================================================================
# Data Loading Helpers
# ============================================================================
@st.cache_data(ttl=300)
def load_ticker_data(ticker, days=365):
    """Load ticker data via unified hub (cache → SQL pool → BBG singleton)."""
    try:
        from s_data_hub import hub
        df = hub.get(ticker, days=days)
        if df is not None and not df.empty:
            return df
    except Exception as e:
        st.warning(f"Hub load failed for {ticker}: {e}")
    return None

@st.cache_data(ttl=300)
def fetch_fx_curve(base_ccy, target_ccy):
    pair = f"{base_ccy}{target_ccy}"
    start = time.time()
    tenors = ["SN", "1W", "1M", "2M", "3M", "4M", "5M", "6M", "9M", "1Y", "2Y"]
    df_pts = bw.bql_fx_fwd_curve(pair, tenors=tenors, quote_type='POINTS')
    df_yld = bw.bql_fx_fwd_curve(pair, tenors=tenors, quote_type='IMPLIED_YIELD')
    df_ppd = bw.bql_fx_fwd_curve(pair, tenors=tenors, quote_type='POINTS_PER_DAY')
    return df_pts, df_yld, df_ppd, time.time() - start

@st.cache_data(ttl=600)
def fetch_hsi_options():
    start = time.time()
    query = "get(PX_LAST, VOLATILITY_20D, OPEN_INT) for(options('HSI Index'))"
    df = bw.bql(query)
    return df, time.time() - start

def tenor_to_days(t):
    t = str(t).upper()
    if t in ('SN', 'O/N', 'ON', 'SOFR'): return 1
    if t == '1W': return 7
    if t == '2W': return 14
    if t == '3W': return 21
    if 'M' in t: return int(t.replace('M', '')) * 30
    if 'Y' in t: return int(t.replace('Y', '')) * 365
    return 0

# ============================================================================
# Country Explorer — Data Fetching
# ============================================================================
@st.cache_data(ttl=300)
def fetch_country_curve_snapshot(country_name, curve_type, days_hist=365):
    """Fetch current levels and historical data for a country's curve tickers.
    curve_type: 'money_market', 'irs_curve', or 'xccy_basis'
    Returns: dict of {tenor: {'current': float, 'ts': pd.Series}}
    """
    config = COUNTRY_CURVES.get(country_name)
    if not config:
        return {}
    tickers_map = config.get(curve_type, {})
    if not tickers_map:
        return {}

    result = {}
    from s_data_hub import hub
    for tenor, ticker in tickers_map.items():
        try:
            df = hub.get(ticker, days=days_hist)
            if df is not None and not df.empty:
                # Extract close price series
                if 'close_price' in df.columns:
                    ts = df['close_price']
                elif 'close' in df.columns:
                    ts = df['close']
                else:
                    ts = df.iloc[:, 0]
                current = float(ts.iloc[-1]) if len(ts) > 0 else None
                result[tenor] = {'current': current, 'ts': ts}
        except Exception as e:
            st.warning(f"Failed to load {ticker}: {e}")
    return result

@st.cache_data(ttl=300)
def fetch_fx_implied_curve(fx_pair, tenors=None):
    """Fetch FX forward points and implied yields for a currency pair.
    Returns: (df_pts, df_yld, df_ppd, elapsed)
    """
    if tenors is None:
        tenors = COUNTRY_FX_FWD_TENORS
    start = time.time()
    df_pts = bw.bql_fx_fwd_curve(fx_pair, tenors=tenors, quote_type='POINTS')
    df_yld = bw.bql_fx_fwd_curve(fx_pair, tenors=tenors, quote_type='IMPLIED_YIELD')
    df_ppd = bw.bql_fx_fwd_curve(fx_pair, tenors=tenors, quote_type='POINTS_PER_DAY')
    return df_pts, df_yld, df_ppd, time.time() - start

@st.cache_data(ttl=300)
def fetch_fx_fwd_tenor_history(ccy_code, tenor, days=365):
    """Fetch historical data for a single FX forward tenor.
    e.g., ccy_code='CNH', tenor='3M' -> ticker 'CNH+3M Curncy'
    """
    ticker = f"{ccy_code}+{tenor} Curncy"
    from s_data_hub import hub
    df = hub.get(ticker, days=days)
    if df is not None and not df.empty:
        if 'close_price' in df.columns:
            return df['close_price']
        elif 'close' in df.columns:
            return df['close']
        return df.iloc[:, 0]
    return None

# ============================================================================
# Signal Computation Engine (self-contained — no external signal library needed)
# ============================================================================
def _get_close(df_raw):
    """Extract close price series from various DataFrame formats."""
    if isinstance(df_raw, pd.Series):
        return df_raw
    if 'close_price' in df_raw.columns:
        return df_raw['close_price']
    if 'close' in df_raw.columns:
        return df_raw['close']
    return df_raw.iloc[:, 0]


def _ma_crossover(close, short_period=10, long_period=30):
    """MA crossover signal: +1 if short MA > long MA, -1 if below, 0 otherwise."""
    short_ma = close.rolling(short_period).mean()
    long_ma = close.rolling(long_period).mean()
    if pd.isna(short_ma.iloc[-1]) or pd.isna(long_ma.iloc[-1]):
        return 0
    return 1 if short_ma.iloc[-1] > long_ma.iloc[-1] else -1


def _rsi(close, period=14):
    """Compute RSI and generate signal: +1 if oversold (<30), -1 if overbought (>70)."""
    delta = close.diff()
    gain = delta.where(delta > 0, 0).rolling(period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(period).mean()
    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))
    last_rsi = rsi.iloc[-1]
    if pd.isna(last_rsi):
        return 0, 50.0
    signal = 1 if last_rsi < 30 else (-1 if last_rsi > 70 else 0)
    return signal, round(float(last_rsi), 1)


def _mean_reversion(close, period=30, std_dev=2):
    """Z-score mean reversion: +1 if z < -2, -1 if z > 2."""
    rolling_mean = close.rolling(period).mean()
    rolling_std = close.rolling(period).std()
    z = (close.iloc[-1] - rolling_mean.iloc[-1]) / rolling_std.iloc[-1] if rolling_std.iloc[-1] != 0 else 0
    if pd.isna(z):
        return 0, 0.0
    signal = 1 if z < -std_dev else (-1 if z > std_dev else 0)
    return signal, round(float(z), 2)


def _momentum(close, period=20, threshold=0.05):
    """Momentum (rate of change): +1 if RoC > threshold, -1 if < -threshold."""
    roc = (close.iloc[-1] / close.iloc[-period] - 1) if len(close) > period else 0
    if pd.isna(roc):
        return 0
    return 1 if roc > threshold else (-1 if roc < -threshold else 0)


def compute_all_signals(df_raw, short_ma=10, long_ma=30, rsi_period=14, mom_period=20):
    """Run all signal engines on a single ticker's OHLC data. Returns dict."""
    results = {}
    close = _get_close(df_raw)

    # MA Crossover
    try:
        results['MA_Crossover'] = _ma_crossover(close, short_ma, long_ma)
    except:
        results['MA_Crossover'] = 0

    # RSI
    try:
        rsi_sig, rsi_val = _rsi(close, rsi_period)
        results['RSI'] = rsi_sig
        results['RSI_Value'] = rsi_val
    except:
        results['RSI'] = 0
        results['RSI_Value'] = 50.0

    # Mean Reversion (Z-Score)
    try:
        mr_sig, z_val = _mean_reversion(close, long_ma)
        results['Mean_Rev'] = mr_sig
        results['Z_Score'] = z_val
    except:
        results['Mean_Rev'] = 0
        results['Z_Score'] = 0.0

    # Momentum
    try:
        results['Momentum'] = _momentum(close, mom_period)
    except:
        results['Momentum'] = 0

    return results


def composite_score(signals, weights=None):
    """Compute weighted composite score from signal dict. Returns -1 to +1 float."""
    if weights is None:
        weights = {'MA_Crossover': 0.25, 'RSI': 0.20, 'Mean_Rev': 0.25, 'Momentum': 0.30}
    score = 0.0
    for key, w in weights.items():
        score += signals.get(key, 0) * w
    return round(score, 3)


def signal_to_html(val):
    if val > 0:
        return '<span class="signal-buy">▲ BUY</span>'
    elif val < 0:
        return '<span class="signal-sell">▼ SELL</span>'
    return '<span class="signal-hold">— HOLD</span>'


def conviction_stars(score):
    """Convert composite score to 1-5 star rating."""
    abs_score = abs(score)
    if abs_score >= 0.8: stars = 5
    elif abs_score >= 0.6: stars = 4
    elif abs_score >= 0.4: stars = 3
    elif abs_score >= 0.2: stars = 2
    else: stars = 1
    return "★" * stars + "☆" * (5 - stars)


# ============================================================================
# Header
# ============================================================================
st.markdown("""
<div class="header-bar">
    <h2 style="margin: 0;">⚡ ANTIGRAVITY <span style="font-weight: 300; font-size: 1.2rem;">PM COMMAND CENTER</span></h2>
    <div style="font-size: 0.9rem; color: #888;">BQL Real-Time · Signal Engine · Trade Ideas</div>
</div>
""", unsafe_allow_html=True)

# ============================================================================
# Session State & Navigation
# ============================================================================
if "active_view" not in st.session_state:
    st.session_state["active_view"] = "fx_fwds"

# Navigation: define groups and items
NAV_GROUPS = {
    "Data Management": [
        ("screener", "Screener"),
        ("worksheets", "Cross-Asset"),
    ],
    "Monitors": [
        ("signal_radar", "Signal Radar"),
        ("cross_asset", "Cross-Asset Monitor"),
    ],
    "Analytical Tools": [
        ("country_explorer", "Country Explorer"),
        ("fx_fwds", "FX Forwards"),
        ("bfix_model", "BFIX Model"),
        ("momentum", "Momentum"),
        ("trade_ideas", "Trade Ideas"),
        ("hsi_options", "HSI Options"),
        ("macro_matrix", "Macro Matrix"),
        ("fx_carry", "FX Carry"),
        ("scenario", "Scenario"),
        ("monte_carlo", "Monte Carlo"),
    ],
}

# Build flat list for tabs
TAB_ORDER = [item[0] for group in NAV_GROUPS.values() for item in group]
TAB_LABELS = [item[1] for group in NAV_GROUPS.values() for item in group]

# ============================================================================
# Two-Column Layout: Left Nav + Right Content
# ============================================================================
col_nav, col_main = st.columns([1, 5])

with col_nav:
    st.markdown('<div class="nav-group">NAVIGATION</div>', unsafe_allow_html=True)
    
    # Render each group as expander with buttons
    for group_name, items in NAV_GROUPS.items():
        with st.expander(group_name, expanded=True):
            for view_key, view_label in items:
                # Determine if active
                is_active = st.session_state["active_view"] == view_key
                btn_key = f"nav_btn_{view_key}"
                
                # Use container to apply active styling
                if is_active:
                    st.markdown('<div class="nav-active">', unsafe_allow_html=True)
                
                if st.button(view_label, key=btn_key, use_container_width=True):
                    st.session_state["active_view"] = view_key
                    st.rerun()
                
                if is_active:
                    st.markdown('</div>', unsafe_allow_html=True)
    
    st.markdown("---")
    if st.button("🔄 Force Data Sync", type="primary", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

with col_main:
    # Horizontal tab bar — matches left nav
    active_idx = TAB_ORDER.index(st.session_state["active_view"]) if st.session_state["active_view"] in TAB_ORDER else 0
    tabs = st.tabs(TAB_LABELS)
    
    # Render content in the active tab
    with tabs[active_idx]:
        # ==================== VIEW: FX Forwards ====================
        if st.session_state["active_view"] == "fx_fwds":
            st.subheader("🌐 FX Forward Analytics (Points & Yield)")
            c1, c2, c3 = st.columns([1, 1, 1])
            with c1: base_ccy = st.selectbox("Base", ["USD", "EUR", "GBP"])
            with c2: target_ccy = st.selectbox("Counter", ["CNH", "HKD", "JPY", "SGD"])
    
            df_pts, df_yld, df_ppd, elapsed = fetch_fx_curve(base_ccy, target_ccy)
            with c3: st.metric("BQL Latency", f"{elapsed:.2f}s")
    
            if df_pts is not None and df_yld is not None:
                def clean_bql_curve(df, name):
                    sub = df[df['secondary_name'] == 'CURRENCY'].copy()
                    sub['Tenor'] = sub['security'].str.extract(r'([0-9A-Z]{1,3})')[0]
                    sub['Days'] = sub['Tenor'].apply(tenor_to_days)
                    return sub.sort_values('Days').rename(columns={'value': name})
    
                pts_c = clean_bql_curve(df_pts, 'Points')
                yld_c = clean_bql_curve(df_yld, 'Yield')
                ppd_c = clean_bql_curve(df_ppd, 'Pips_Day')
    
                st.markdown("#### Forward Term Structure")
                fig = make_subplots(specs=[[{"secondary_y": True}]])
    
                fig.add_trace(go.Scatter(
                    x=pts_c['Tenor'], y=pts_c['Points'],
                    name="Forward Points", mode='lines+markers',
                    line=dict(color='#00d2ff', width=3, shape='spline'),
                    marker=dict(size=10, symbol='diamond')
                ), secondary_y=False)
    
                fig.add_trace(go.Scatter(
                    x=yld_c['Tenor'], y=yld_c['Yield'],
                    name="Implied Yield (%)", mode='lines+markers',
                    line=dict(color='#ff9f1c', width=3, shape='spline'),
                    marker=dict(size=10, symbol='circle')
                ), secondary_y=True)
    
                fig.update_layout(
                    template="plotly_dark", height=500,
                    hovermode="x unified",
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                    paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                    xaxis=dict(title="Tenor", showgrid=False),
                    yaxis=dict(title="Forward Points", side="left", showgrid=False),
                    yaxis2=dict(title="Implied Yield (%)", side="right", showgrid=True,
                                gridcolor='rgba(255,255,255,0.1)')
                )
                st.plotly_chart(fig, use_container_width=True)
    
                st.markdown("#### Analytics Matrix")
                merged = pts_c[['Tenor', 'Points']].merge(yld_c[['Tenor', 'Yield']], on='Tenor')\
                                                   .merge(ppd_c[['Tenor', 'Pips_Day']], on='Tenor')
                if 'Yield' in merged.columns:
                    merged['Ann. Carry (%)'] = merged['Yield'].apply(
                        lambda y: round(float(y) * 100, 2) if pd.notna(y) else 0
                    )
                st.dataframe(merged.set_index('Tenor').style.format(
                    {'Points': '{:,.2f}', 'Yield': '{:.4f}%', 'Pips_Day': '{:,.4f}', 'Ann. Carry (%)': '{:.2f}%'}
                ), use_container_width=True)

        # ==================== VIEW: BFIX Model ====================
        elif st.session_state["active_view"] == "bfix_model":
            st.subheader("🇨🇳 BFIX Custom Fixing Model")
            st.caption("Live currency basket fixing model & prediction engines")
            
            import bfix_engine
            
            # Simulated previous market state
            prev_close = 7.1500 # Would normally be fetched from SQL/Bloomberg
            
            c1, c2 = st.columns([1, 1])
            with c1:
                st.markdown("### Market Status")
                status = bfix_engine.determine_market_status()
                color = "#00c853" if status == "OPEN" else "#ff9f1c"
                st.markdown(f"<h2 style='color: {color};'>{status}</h2>", unsafe_allow_html=True)
                
            with c2:
                # Mock basket data to show functionality
                live_basket_change = st.number_input("Input Intraday Basket Change (bps)", value=0.0)
            
            st.markdown("### 📊 Model Predictions")
            
            # Stubbed historical coefficients for UI mockup
            coefficients = {
                '1M_WO_I': {'beta_basket': 0.85},
                'With_Intercept': {'alpha': -0.0005, 'beta_basket': 0.82},
                '5D_With_Intercept': {'alpha': -0.0001, 'beta_basket': 0.90}
            }
            
            preds = bfix_engine.compute_fixing_predictions(live_basket_change, coefficients, prev_close)
            
            m1, m2, m3 = st.columns(3)
            with m1: st.metric("1M Without Intercept", f"{preds['1M_WO_I']:.4f}")
            with m2: st.metric("With Intercept", f"{preds['With_Intercept']:.4f}")
            with m3: st.metric("5D With Intercept", f"{preds['5D_With_Intercept']:.4f}")
            
            st.info("Full regression training from historical data is pending wiring to s_data_hub.")

        # ==================== VIEW: HSI Options ====================
        elif st.session_state["active_view"] == "hsi_options":
            st.subheader("🔥 HSI Exchange Options")
            df_opt, elapsed = fetch_hsi_options()
            if df_opt is not None:
                st.metric("Chain Size", len(df_opt), delta=f"{elapsed:.2f}s Load Time")
                pivot_df = df_opt.pivot(index='security', columns='field', values='value')
                st.dataframe(pivot_df.head(200), use_container_width=True, height=600)

        # ==================== VIEW: Macro Matrix ====================
        elif view_key == "macro_matrix":
            st.subheader("📊 Global Macro Matrix")
            sel_countries = st.multiselect("Countries", list(MACRO_MAP.keys()), default=["US", "CN", "HK", "JP"])
    
            if st.button("Compute Real-Time Matrix"):
                start = time.time()
                tickers = []
                labels = []
                for c in sel_countries:
                    for ind in ["GDP", "CPI", "UNE"]:
                        tick = MACRO_MAP[c].get(ind)
                        if tick:
                            tickers.append(tick)
                            labels.append(f"{c}_{ind}")
    
                if tickers:
                    df = bw.bql_list(tickers, "PX_LAST")
                    st.success(f"BQL Batch Success in {time.time()-start:.2f}s")
                    st.dataframe(df, use_container_width=True)

        # ==================== VIEW: Screener ====================
        elif view_key == "screener":
            st.subheader("🔍 Real-Time Universe Screener")
            universe = st.text_input("Index Ticker (e.g., HSI Index, INDU Index)", value="HSI Index")
            fields = st.multiselect("Scan Fields",
                                    ["PX_LAST", "CUR_MKT_CAP", "PE_RATIO", "DIVIDEND_YIELD",
                                     "VOLUME_AVG_20D", "RSI_14D", "CHG_PCT_1D"],
                                    default=["PX_LAST", "CUR_MKT_CAP", "PE_RATIO"])
    
            if st.button("Run Global BQL Scan"):
                start = time.time()
                clean_fields = [f for f in fields if f not in ["RSI_14D", "CHG_PCT_1D"]]
                if not clean_fields:
                    clean_fields = ["PX_LAST"]
                df = bw.bql_members(universe, clean_fields)
                elapsed = time.time() - start
                if df is not None:
                    st.metric("Members Scanned", len(df['security'].unique()), delta=f"{elapsed:.2f}s")
                    pivot_df = df.pivot(index='security', columns='field', values='value')
                    st.dataframe(pivot_df, use_container_width=True, height=600)

        # ==================== VIEW: Signal Radar ====================
        elif view_key == "signal_radar":
            st.subheader("📡 Signal Radar — Multi-Factor Signal Heatmap")
            st.caption("Real-time quantitative signals across your chosen universe")
    
            col_u, col_p = st.columns([2, 1])
            with col_u:
                universe_name = st.selectbox("Select Universe", list(SIGNAL_UNIVERSES.keys()))
            with col_p:
                lookback = st.selectbox("Lookback", [180, 365, 730], index=1, format_func=lambda x: f"{x}d")
    
            tickers = SIGNAL_UNIVERSES[universe_name]
            if universe_name == "Custom":
                custom_input = st.text_area("Enter tickers (one per line)", "CNH Curncy\nJPY Curncy\nHSI Index")
                tickers = [t.strip() for t in custom_input.strip().split('\n') if t.strip()]
    
            if tickers and st.button("🔍 Scan Signals", type="primary"):
                progress = st.progress(0, text="Scanning...")
                radar_rows = []
    
                for i, ticker in enumerate(tickers):
                    progress.progress((i + 1) / len(tickers), text=f"Scanning {ticker}...")
                    df_raw = load_ticker_data(ticker, days=lookback)
                    if df_raw is not None and not df_raw.empty:
                        signals = compute_all_signals(df_raw)
                        signals['Ticker'] = ticker
                        signals['Composite'] = composite_score(signals)
                        signals['Direction'] = "LONG" if signals['Composite'] > 0 else ("SHORT" if signals['Composite'] < 0 else "FLAT")
                        radar_rows.append(signals)
    
                progress.empty()
    
                if radar_rows:
                    radar_df = pd.DataFrame(radar_rows)
                    radar_df = radar_df[['Ticker', 'MA_Crossover', 'RSI', 'RSI_Value', 'Mean_Rev',
                                          'Z_Score', 'Momentum', 'Composite', 'Direction']]
                    radar_df = radar_df.sort_values('Composite', ascending=False)
    
                    # Summary metrics
                    m1, m2, m3, m4 = st.columns(4)
                    longs = len(radar_df[radar_df['Composite'] > 0])
                    shorts = len(radar_df[radar_df['Composite'] < 0])
                    avg_score = radar_df['Composite'].mean()
                    with m1: st.metric("Tickers Scanned", len(radar_df))
                    with m2: st.metric("Long Signals", longs, delta=f"{longs}/{len(radar_df)}")
                    with m3: st.metric("Short Signals", shorts)
                    with m4: st.metric("Avg Composite", f"{avg_score:.3f}")
    
                    # Color-coded heatmap table
                    def color_signal(val):
                        if isinstance(val, (int, float)):
                            if val > 0: return 'color: #00c853; font-weight: bold'
                            elif val < 0: return 'color: #ff1744; font-weight: bold'
                        return 'color: #666'
    
                    def color_composite(val):
                        try:
                            v = float(val)
                            if v > 0.3: return 'background: rgba(0,200,83,0.2); color: #00c853; font-weight: bold'
                            elif v < -0.3: return 'background: rgba(255,23,68,0.2); color: #ff1744; font-weight: bold'
                            elif v > 0: return 'color: #66bb6a'
                            elif v < 0: return 'color: #ef5350'
                        except:
                            pass
                        return 'color: #666'
    
                    styled = radar_df.set_index('Ticker').style\
                        .map(color_signal, subset=['MA_Crossover', 'RSI', 'Mean_Rev', 'Momentum'])\
                        .map(color_composite, subset=['Composite'])\
                        .format({'RSI_Value': '{:.1f}', 'Z_Score': '{:.2f}', 'Composite': '{:.3f}'})
    
                    st.dataframe(styled, use_container_width=True, height=450)
                else:
                    st.warning("No data returned. Check Bloomberg connection.")

        # ==================== VIEW: Momentum ====================
        elif view_key == "momentum":
            st.subheader("🚀 Momentum Dashboard — Cross-Sectional Z-Score Ranking")
            st.caption("Multi-timeframe momentum scoring with cross-asset relative value")
    
            default_tickers = "HSI Index\nNKY Index\nSPX Index\nSHCOMP Index\nKOSPI Index"
            ticker_input = st.text_area("Enter tickers (one per line, 3-8 recommended)", default_tickers)
            tickers = [t.strip() for t in ticker_input.strip().split('\n') if t.strip()]
    
            col_lb, col_zl = st.columns(2)
            with col_lb: lb = st.number_input("Lookback (days)", 500, 5000, 2500)
            with col_zl: zlb = st.number_input("Z-Score Lookback", 60, 504, 252)
    
            if len(tickers) >= 2 and st.button("⚡ Compute Momentum Scores", type="primary"):
                from s_data_analysis import s_data_analysis as sda
    
                with st.spinner("Loading data & computing momentum scores..."):
                    df_list = []
                    valid_tickers = []
                    for t in tickers:
                        df = load_ticker_data(t, days=lb + 600)
                        if df is not None and not df.empty:
                            df_list.append(df)
                            valid_tickers.append(t)
    
                if len(df_list) >= 2:
                    with st.spinner("Running cross-sectional momentum analysis..."):
                        try:
                            css_df, ts_list = sda.momentum(df_list, lb=lb, zlb=zlb)
                        except Exception as e:
                            st.error(f"Momentum computation error: {e}")
                            css_df, ts_list = None, None
    
                    if css_df is not None and ts_list is not None:
                        # Current Snapshot: Ranked Table
                        st.markdown("#### 📊 Current Cross-Sectional Scores")
                        snapshot_rows = []
                        for i, t in enumerate(valid_tickers):
                            ts = ts_list[i]
                            last_agg = float(ts['aggSZ'].iloc[-1]) if 'aggSZ' in ts.columns else 0
                            last_cs = float(ts['csZ'].iloc[-1]) if 'csZ' in ts.columns else 0
                            avg_20 = float(ts['csZ'].rolling(20).mean().iloc[-1]) if 'csZ' in ts.columns else 0
                            snapshot_rows.append({
                                'Ticker': t,
                                'AggZ': round(last_agg, 3),
                                'csZ (Relative)': round(last_cs, 3),
                                'csZ 20d Avg': round(avg_20, 3),
                                'Signal': "LONG" if last_cs > 0.5 else ("SHORT" if last_cs < -0.5 else "NEUTRAL")
                            })
    
                        snap_df = pd.DataFrame(snapshot_rows).sort_values('csZ (Relative)', ascending=False)
    
                        def color_csz(val):
                            try:
                                v = float(val)
                                if v > 0.5: return 'color: #00c853; font-weight: bold'
                                elif v < -0.5: return 'color: #ff1744; font-weight: bold'
                            except:
                                pass
                            return ''
    
                        st.dataframe(
                            snap_df.set_index('Ticker').style
                                .map(color_csz, subset=['csZ (Relative)', 'csZ 20d Avg'])
                                .format({'AggZ': '{:.3f}', 'csZ (Relative)': '{:.3f}', 'csZ 20d Avg': '{:.3f}'}),
                            use_container_width=True
                        )
    
                        # Time-Series Chart
                        st.markdown("#### 📈 Momentum Z-Score Evolution")
                        fig_mom = go.Figure()
                        colors = ['#00d2ff', '#ff9f1c', '#00c853', '#ff1744', '#7c4dff',
                                  '#e377c2', '#bcbd22', '#17becf']
                        for i, t in enumerate(valid_tickers):
                            ts = ts_list[i]
                            if 'csZ' in ts.columns:
                                plot_data = ts['csZ'].dropna().iloc[-lb:]
                                fig_mom.add_trace(go.Scatter(
                                    x=plot_data.index, y=plot_data.values,
                                    name=t, mode='lines',
                                    line=dict(width=2, color=colors[i % len(colors)])
                                ))
                        fig_mom.add_hline(y=0, line_dash="dot", line_color="rgba(255,255,255,0.3)")
                        fig_mom.add_hline(y=1, line_dash="dash", line_color="rgba(0,200,83,0.3)")
                        fig_mom.add_hline(y=-1, line_dash="dash", line_color="rgba(255,23,68,0.3)")
                        fig_mom.update_layout(
                            template="plotly_dark", height=500,
                            paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                            yaxis_title="Cross-Sectional Z-Score",
                            hovermode="x unified",
                            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
                        )
                        st.plotly_chart(fig_mom, use_container_width=True)
                else:
                    st.warning(f"Only {len(df_list)} tickers loaded. Need at least 2.")

        # ==================== VIEW: Cross-Asset ====================
        elif view_key == "cross_asset":
            st.subheader("🌡️ Cross-Asset Monitor — Worksheets, Risk & Correlation")
    
            ws_name = st.selectbox("Select Worksheet", list(WORKSHEET_CONFIGS.keys()))
            config = WORKSHEET_CONFIGS[ws_name]
            tickers = config['tickers']
    
            tab1, tab2, tab3 = st.tabs(["📋 Data Table", "📊 Correlation & Risk", "📉 Drawdown"])
    
            with tab1:
                if st.button("Load Worksheet Data", type="primary"):
                    try:
                        from c_ws import c_ws
                        ws = c_ws(ws_name)
                        ws.tickers = tickers
                        ws.dec = config['dec']
                        ws.fields = config['fields']
                        with st.spinner(f"Loading {ws_name}..."):
                            ws.ref(days=365)
                            ws.res()
                        if ws.ressheet is not None and not ws.ressheet.empty:
                            fig_tbl = ws.to_plotly()
                            fig_tbl.update_layout(height=400)
                            st.plotly_chart(fig_tbl, use_container_width=True)
                            st.session_state['cam_ws'] = ws
                            st.session_state['cam_tickers'] = tickers
                    except Exception as e:
                        st.error(f"Worksheet load error: {e}")
    
            with tab2:
                st.markdown("#### Rolling 30d Correlation & Sharpe")
                if st.button("Compute Risk Metrics"):
                    with st.spinner("Computing correlations..."):
                        dfs = {}
                        for t in tickers[:6]:
                            df = load_ticker_data(t, days=365)
                            if df is not None and 'close_price' in df.columns:
                                dfs[t[:8]] = df['close_price'].pct_change()
    
                        if len(dfs) >= 2:
                            ret_df = pd.DataFrame(dfs).dropna()
                            corr_matrix = ret_df.corr()
    
                            fig_corr = go.Figure(go.Heatmap(
                                z=corr_matrix.values,
                                x=corr_matrix.columns,
                                y=corr_matrix.index,
                                colorscale='RdBu_r',
                                zmid=0,
                                text=np.round(corr_matrix.values, 2),
                                texttemplate='%{text}',
                                textfont=dict(size=11)
                            ))
                            fig_corr.update_layout(
                                title="Correlation Matrix (30d Returns)",
                                template="plotly_dark", height=450,
                                paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)'
                            )
                            st.plotly_chart(fig_corr, use_container_width=True)
    
                            st.markdown("#### Rolling 60d Sharpe Ratios")
                            fig_sharpe = go.Figure()
                            colors = ['#00d2ff', '#ff9f1c', '#00c853', '#ff1744', '#7c4dff', '#e377c2']
                            for i, (name, rets) in enumerate(dfs.items()):
                                roll_sharpe = (rets.rolling(60).mean() / rets.rolling(60).std()) * np.sqrt(252)
                                fig_sharpe.add_trace(go.Scatter(
                                    x=roll_sharpe.index, y=roll_sharpe.values,
                                    name=name, mode='lines',
                                    line=dict(width=2, color=colors[i % len(colors)])
                                ))
                            fig_sharpe.add_hline(y=0, line_dash="dot", line_color="rgba(255,255,255,0.3)")
                            fig_sharpe.update_layout(
                                template="plotly_dark", height=400,
                                paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                                yaxis_title="Annualized Sharpe",
                                hovermode="x unified",
                                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
                            )
                            st.plotly_chart(fig_sharpe, use_container_width=True)
    
            with tab3:
                st.markdown("#### Drawdown Analysis")
                if st.button("Compute Drawdowns"):
                    with st.spinner("Computing drawdowns..."):
                        fig_dd = go.Figure()
                        colors = ['#00d2ff', '#ff9f1c', '#00c853', '#ff1744', '#7c4dff', '#e377c2']
                        for i, t in enumerate(tickers[:6]):
                            df = load_ticker_data(t, days=365)
                            if df is not None and 'close_price' in df.columns:
                                prices = df['close_price']
                                running_max = prices.expanding().max()
                                drawdown = (prices - running_max) / running_max * 100
                                fig_dd.add_trace(go.Scatter(
                                    x=drawdown.index, y=drawdown.values,
                                    name=t[:12], mode='lines', fill='tozeroy',
                                    line=dict(width=1.5, color=colors[i % len(colors)]),
                                    fillcolor=f'rgba({int(colors[i % len(colors)][1:3], 16)},{int(colors[i % len(colors)][3:5], 16)},{int(colors[i % len(colors)][5:7], 16)},0.1)'
                                ))
                        fig_dd.update_layout(
                            template="plotly_dark", height=400,
                            paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                            yaxis_title="Drawdown (%)",
                            hovermode="x unified",
                            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
                        )
                        st.plotly_chart(fig_dd, use_container_width=True)

        # ==================== VIEW: Trade Ideas ====================
        elif view_key == "trade_ideas":
            st.subheader("💡 Trade Idea Generator — Signal Aggregation & Ranking")
            st.caption("Composite scoring across multiple quantitative factors → actionable trade ideas")
    
            col_u, col_lb = st.columns([2, 1])
            with col_u:
                universe_name = st.selectbox("Universe", list(SIGNAL_UNIVERSES.keys()), key="ti_univ")
            with col_lb:
                lookback = st.selectbox("History", [180, 365, 730], index=1, format_func=lambda x: f"{x}d", key="ti_lb")
    
            tickers = SIGNAL_UNIVERSES[universe_name]
            if universe_name == "Custom":
                custom_input = st.text_area("Enter tickers", "CNH Curncy\nJPY Curncy\nHSI Index", key="ti_custom")
                tickers = [t.strip() for t in custom_input.strip().split('\n') if t.strip()]
    
            # Weight sliders
            with st.expander("⚙️ Signal Weights (must sum to ~1.0)"):
                w1, w2, w3, w4 = st.columns(4)
                with w1: wt_ma = st.slider("MA Crossover", 0.0, 0.5, 0.25, 0.05)
                with w2: wt_rsi = st.slider("RSI", 0.0, 0.5, 0.20, 0.05)
                with w3: wt_mr = st.slider("Mean Reversion", 0.0, 0.5, 0.25, 0.05)
                with w4: wt_mom = st.slider("Momentum", 0.0, 0.5, 0.30, 0.05)
                weights = {'MA_Crossover': wt_ma, 'RSI': wt_rsi, 'Mean_Rev': wt_mr, 'Momentum': wt_mom}
    
            if tickers and st.button("⚡ Generate Trade Ideas", type="primary"):
                progress = st.progress(0, text="Generating ideas...")
                ideas = []
    
                for i, ticker in enumerate(tickers):
                    progress.progress((i + 1) / len(tickers), text=f"Analyzing {ticker}...")
                    df_raw = load_ticker_data(ticker, days=lookback)
                    if df_raw is not None and not df_raw.empty:
                        signals = compute_all_signals(df_raw)
                        comp = composite_score(signals, weights)
                        ideas.append({
                            'Ticker': ticker,
                            'Direction': "🟢 LONG" if comp > 0.1 else ("🔴 SHORT" if comp < -0.1 else "⚪ FLAT"),
                            'Composite': comp,
                            'Conviction': conviction_stars(comp),
                            'MA': signals['MA_Crossover'],
                            'RSI_Sig': signals['RSI'],
                            'RSI_Val': signals['RSI_Value'],
                            'MR': signals['Mean_Rev'],
                            'Z': signals['Z_Score'],
                            'Mom': signals['Momentum'],
                            'df_raw': df_raw
                        })
    
                progress.empty()
    
                if ideas:
                    ideas_sorted = sorted(ideas, key=lambda x: abs(x['Composite']), reverse=True)
    
                    # Summary Metrics
                    m1, m2, m3, m4 = st.columns(4)
                    n_long = sum(1 for i in ideas_sorted if i['Composite'] > 0.1)
                    n_short = sum(1 for i in ideas_sorted if i['Composite'] < -0.1)
                    consensus = (n_long + n_short) / len(ideas_sorted) * 100 if ideas_sorted else 0
                    avg_str = np.mean([abs(i['Composite']) for i in ideas_sorted])
                    with m1: st.metric("Ideas Generated", len(ideas_sorted))
                    with m2: st.metric("Long / Short", f"{n_long} / {n_short}")
                    with m3: st.metric("Signal Consensus", f"{consensus:.0f}%")
                    with m4: st.metric("Avg Signal Strength", f"{avg_str:.3f}")
    
                    st.markdown("---")
    
                    # Render each trade idea as a card
                    for idx, idea in enumerate(ideas_sorted[:10]):
                        with st.container():
                            st.markdown(f"""
                            <div class="idea-card">
                                <div style="display: flex; justify-content: space-between; align-items: center;">
                                    <div>
                                        <span style="font-size: 1.3em; font-weight: 600;">{idea['Ticker']}</span>
                                        <span style="margin-left: 15px; font-size: 1.1em;">{idea['Direction']}</span>
                                    </div>
                                    <div>
                                        <span class="conviction-stars">{idea['Conviction']}</span>
                                        <span style="margin-left: 10px; font-size: 1.1em; color: {'#00c853' if idea['Composite'] > 0 else '#ff1744'};">
                                            Score: {idea['Composite']:.3f}
                                        </span>
                                    </div>
                                </div>
                            </div>
                            """, unsafe_allow_html=True)
    
                            # Signal breakdown + mini chart
                            sc1, sc2 = st.columns([1, 2])
                            with sc1:
                                signal_data = {
                                    'Signal': ['MA Cross', 'RSI', 'Mean Rev', 'Momentum'],
                                    'Value': [idea['MA'], idea['RSI_Sig'], idea['MR'], idea['Mom']],
                                    'Detail': [
                                        "Bullish" if idea['MA'] > 0 else ("Bearish" if idea['MA'] < 0 else "Neutral"),
                                        f"RSI={idea['RSI_Val']:.0f}",
                                        f"Z={idea['Z']:.2f}",
                                        "Strong" if abs(idea['Mom']) > 0 else "Weak"
                                    ]
                                }
                                sig_df = pd.DataFrame(signal_data)
                                st.dataframe(sig_df.set_index('Signal'), use_container_width=True, height=180)
    
                            with sc2:
                                df_chart = idea['df_raw']
                                if 'close_price' in df_chart.columns:
                                    fig_mini = go.Figure()
                                    fig_mini.add_trace(go.Scatter(
                                        x=df_chart.index[-120:], y=df_chart['close_price'].iloc[-120:],
                                        mode='lines', showlegend=False,
                                        line=dict(width=2,
                                                  color='#00c853' if idea['Composite'] > 0 else '#ff1744')
                                    ))
                                    ma20 = df_chart['close_price'].rolling(20).mean()
                                    ma50 = df_chart['close_price'].rolling(50).mean()
                                    fig_mini.add_trace(go.Scatter(
                                        x=ma20.index[-120:], y=ma20.iloc[-120:],
                                        mode='lines', name='MA20', showlegend=False,
                                        line=dict(width=1, color='rgba(0,210,255,0.5)', dash='dot')
                                    ))
                                    fig_mini.add_trace(go.Scatter(
                                        x=ma50.index[-120:], y=ma50.iloc[-120:],
                                        mode='lines', name='MA50', showlegend=False,
                                        line=dict(width=1, color='rgba(255,159,28,0.5)', dash='dot')
                                    ))
                                    fig_mini.update_layout(
                                        template="plotly_dark", height=180,
                                        margin=dict(l=0, r=0, t=10, b=0),
                                        paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                                        xaxis=dict(showgrid=False, showticklabels=False),
                                        yaxis=dict(showgrid=False, side='right')
                                    )
                                    st.plotly_chart(fig_mini, use_container_width=True)
                            st.markdown("---")
                else:
                    st.warning("No data returned. Check Bloomberg connection.")

        # ==================== VIEW: FX Carry ====================
        elif view_key == "fx_carry":
            st.subheader("📊 FX Carry Model — Macro-Differential Regression")
            
            if "results_df" not in st.session_state:
                st.session_state.results_df = None
                st.session_state.last_run = None
            
            run_button = st.button("Run Model", type="primary")
            st.caption("Fetches 10Y monthly data from Bloomberg, runs OLS per pair.")
            
            if run_button:
                with st.spinner("Running regressions..."):
                    from fx_carry_model import run_all_regressions, results_to_dataframe
                    results = run_all_regressions()
                    if results:
                        st.session_state.results_df = results_to_dataframe(results)
                        st.session_state.last_run = datetime.now()
                        st.success(f"Completed — {len(results)} pairs processed")
                    else:
                        st.error("No results returned")
            
            if st.session_state.results_df is not None:
                df = st.session_state.results_df
                st.markdown("#### Results Table")
                # Color-code % diff column
                def color_pct_diff(val):
                    if pd.isna(val): return ''
                    if val > 0: return 'color: #00c853; font-weight: bold'
                    return 'color: #ff1744'
                styled = df.style.map(color_pct_diff, subset=['% diff']).format({
                    'R²': '{:.3f}',
                    '% diff': '{:.2f}%',
                    'Swap_coef': '{:.4f}',
                    'CPI_coef': '{:.4f}',
                    'RGDP_coef': '{:.4f}',
                })
                st.dataframe(styled, use_container_width=True, height=400)

        # ==================== VIEW: Scenario ====================
        elif view_key == "scenario":
            st.subheader("📊 Scenario Planning & Trade Optimizer")
            
            if "scenarios" not in st.session_state:
                st.session_state.scenarios = []
            if "trades" not in st.session_state:
                st.session_state.trades = []
    
            tab1, tab2, tab3 = st.tabs(["Scenario Builder", "Trade Ideas", "Results"])
    
            with tab1:
                st.markdown("#### Define Market Scenarios")
                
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
                        from scenario_engine import ScenarioShock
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
                            st.markdown(f"**{s.name}** — P={s.probability:.2f}")
                        with col2:
                            if st.button("Remove", key=f"rem_scen_{i}"):
                                st.session_state.scenarios.pop(i)
                                st.rerun()
    
            with tab2:
                st.markdown("#### Trade Ideas")
                t_col1, t_col2 = st.columns(2)
                with t_col1:
                    trade_name = st.text_input("Trade name", key="trade_name")
                with t_col2:
                    trade_pnl = st.number_input("PnL (% per 100% shock)", value=0.0, step=0.1, key="trade_pnl")
                
                if st.button("Add Trade"):
                    if trade_name:
                        from scenario_engine import TradeIdea
                        trade = TradeIdea(name=trade_name, pnl_per_100pct=trade_pnl)
                        st.session_state.trades.append(trade)
                        st.success(f"Added trade: {trade_name}")
                
                if st.session_state.trades:
                    trade_df = pd.DataFrame([{'Name': t.name, 'PnL per 100%': t.pnl_per_100pct} for t in st.session_state.trades])
                    st.dataframe(trade_df, use_container_width=True)
    
            with tab3:
                st.markdown("#### Scenario Results")
                if st.button("Run Optimizer"):
                    if st.session_state.scenarios and st.session_state.trades:
                        from scenario_optimizer import rank_trades
                        ranked = rank_trades(st.session_state.scenarios, st.session_state.trades)
                        result_df = pd.DataFrame(ranked)
                        st.dataframe(result_df, use_container_width=True)
                    else:
                        st.warning("Add scenarios and trades first.")

        # ==================== Fallback ====================
        else:
            st.info(f"View '{view_key}' selected — content coming soon.")

    # Render content in the active tab
    with tabs[active_idx]:
        # ==================== VIEW: FX Forwards ====================
        if st.session_state["active_view"] == "fx_fwds":
            st.subheader("🌐 FX Forward Analytics (Points & Yield)")
            c1, c2, c3 = st.columns([1, 1, 1])
            with c1: base_ccy = st.selectbox("Base", ["USD", "EUR", "GBP"])
            with c2: target_ccy = st.selectbox("Counter", ["CNH", "HKD", "JPY", "SGD"])

            df_pts, df_yld, df_ppd, elapsed = fetch_fx_curve(base_ccy, target_ccy)
            with c3: st.metric("BQL Latency", f"{elapsed:.2f}s")

            if df_pts is not None and df_yld is not None:
                def clean_bql_curve(df, name):
                    sub = df[df['secondary_name'] == 'CURRENCY'].copy()
                    sub['Tenor'] = sub['security'].str.extract(r'([0-9A-Z]{1,3})')[0]
                    sub['Days'] = sub['Tenor'].apply(tenor_to_days)
                    return sub.sort_values('Days').rename(columns={'value': name})

                pts_c = clean_bql_curve(df_pts, 'Points')
                yld_c = clean_bql_curve(df_yld, 'Yield')
                ppd_c = clean_bql_curve(df_ppd, 'Pips_Day')

                st.markdown("#### Forward Term Structure")
                fig = make_subplots(specs=[[{"secondary_y": True}]])

                fig.add_trace(go.Scatter(
                    x=pts_c['Tenor'], y=pts_c['Points'],
                    name="Forward Points", mode='lines+markers',
                    line=dict(color='#00d2ff', width=3, shape='spline'),
                    marker=dict(size=10, symbol='diamond')
                ), secondary_y=False)

                fig.add_trace(go.Scatter(
                    x=yld_c['Tenor'], y=yld_c['Yield'],
                    name="Implied Yield (%)", mode='lines+markers',
                    line=dict(color='#ff9f1c', width=3, shape='spline'),
                    marker=dict(size=10, symbol='circle')
                ), secondary_y=True)

                fig.update_layout(
                    template="plotly_dark", height=500,
                    hovermode="x unified",
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                    paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                    xaxis=dict(title="Tenor", showgrid=False),
                    yaxis=dict(title="Forward Points", side="left", showgrid=False),
                    yaxis2=dict(title="Implied Yield (%)", side="right", showgrid=True,
                                gridcolor='rgba(255,255,255,0.1)')
                )
                st.plotly_chart(fig, use_container_width=True)

                st.markdown("#### Analytics Matrix")
                merged = pts_c[['Tenor', 'Points']].merge(yld_c[['Tenor', 'Yield']], on='Tenor')\
                                                   .merge(ppd_c[['Tenor', 'Pips_Day']], on='Tenor')
                if 'Yield' in merged.columns:
                    merged['Ann. Carry (%)'] = merged['Yield'].apply(
                        lambda y: round(float(y) * 100, 2) if pd.notna(y) else 0
                    )
                st.dataframe(merged.set_index('Tenor').style.format(
                    {'Points': '{:,.2f}', 'Yield': '{:.4f}%', 'Pips_Day': '{:,.4f}', 'Ann. Carry (%)': '{:.2f}%'}
                ), use_container_width=True)

        # ==================== VIEW: HSI Options ====================
        elif st.session_state["active_view"] == "hsi_options":
            st.subheader("🔥 HSI Exchange Options")
            df_opt, elapsed = fetch_hsi_options()
            if df_opt is not None:
                st.metric("Chain Size", len(df_opt), delta=f"{elapsed:.2f}s Load Time")
                pivot_df = df_opt.pivot(index='security', columns='field', values='value')
                st.dataframe(pivot_df.head(200), use_container_width=True, height=600)

        # ==================== VIEW: Macro Matrix ====================
        elif st.session_state["active_view"] == "macro_matrix":
            st.subheader("📊 Global Macro Matrix")
            sel_countries = st.multiselect("Countries", list(MACRO_MAP.keys()), default=["US", "CN", "HK", "JP"])

            if st.button("Compute Real-Time Matrix"):
                start = time.time()
                tickers = []
                labels = []
                for c in sel_countries:
                    for ind in ["GDP", "CPI", "UNE"]:
                        tick = MACRO_MAP[c].get(ind)
                        if tick:
                            tickers.append(tick)
                            labels.append(f"{c}_{ind}")

                if tickers:
                    df = bw.bql_list(tickers, "PX_LAST")
                    st.success(f"BQL Batch Success in {time.time()-start:.2f}s")
                    st.dataframe(df, use_container_width=True)

        # ==================== VIEW: Screener ====================
        elif st.session_state["active_view"] == "screener":
            st.subheader("🔍 Real-Time Universe Screener")
            universe = st.text_input("Index Ticker (e.g., HSI Index, INDU Index)", value="HSI Index")
            fields = st.multiselect("Scan Fields",
                                    ["PX_LAST", "CUR_MKT_CAP", "PE_RATIO", "DIVIDEND_YIELD",
                                     "VOLUME_AVG_20D", "RSI_14D", "CHG_PCT_1D"],
                                    default=["PX_LAST", "CUR_MKT_CAP", "PE_RATIO"])

            if st.button("Run Global BQL Scan"):
                start = time.time()
                clean_fields = [f for f in fields if f not in ["RSI_14D", "CHG_PCT_1D"]]
                if not clean_fields:
                    clean_fields = ["PX_LAST"]
                df = bw.bql_members(universe, clean_fields)
                elapsed = time.time() - start
                if df is not None:
                    st.metric("Members Scanned", len(df['security'].unique()), delta=f"{elapsed:.2f}s")
                    pivot_df = df.pivot(index='security', columns='field', values='value')
                    st.dataframe(pivot_df, use_container_width=True, height=600)

        # ==================== VIEW: Signal Radar ====================
        elif st.session_state["active_view"] == "signal_radar":
            st.subheader("📡 Signal Radar — Multi-Factor Signal Heatmap")
            st.caption("Real-time quantitative signals across your chosen universe")

            col_u, col_p = st.columns([2, 1])
            with col_u:
                universe_name = st.selectbox("Select Universe", list(SIGNAL_UNIVERSES.keys()))
            with col_p:
                lookback = st.selectbox("Lookback", [180, 365, 730], index=1, format_func=lambda x: f"{x}d")

            tickers = SIGNAL_UNIVERSES[universe_name]
            if universe_name == "Custom":
                custom_input = st.text_area("Enter tickers (one per line)", "CNH Curncy\nJPY Curncy\nHSI Index")
                tickers = [t.strip() for t in custom_input.strip().split('\n') if t.strip()]

            if tickers and st.button("🔍 Scan Signals", type="primary"):
                progress = st.progress(0, text="Scanning...")
                radar_rows = []

                for i, ticker in enumerate(tickers):
                    progress.progress((i + 1) / len(tickers), text=f"Scanning {ticker}...")
                    df_raw = load_ticker_data(ticker, days=lookback)
                    if df_raw is not None and not df_raw.empty:
                        signals = compute_all_signals(df_raw)
                        signals['Ticker'] = ticker
                        signals['Composite'] = composite_score(signals)
                        signals['Direction'] = "LONG" if signals['Composite'] > 0 else ("SHORT" if signals['Composite'] < 0 else "FLAT")
                        radar_rows.append(signals)

                progress.empty()

                if radar_rows:
                    radar_df = pd.DataFrame(radar_rows)
                    radar_df = radar_df[['Ticker', 'MA_Crossover', 'RSI', 'RSI_Value', 'Mean_Rev',
                                          'Z_Score', 'Momentum', 'Composite', 'Direction']]
                    radar_df = radar_df.sort_values('Composite', ascending=False)

                    # Summary metrics
                    m1, m2, m3, m4 = st.columns(4)
                    longs = len(radar_df[radar_df['Composite'] > 0])
                    shorts = len(radar_df[radar_df['Composite'] < 0])
                    avg_score = radar_df['Composite'].mean()
                    with m1: st.metric("Tickers Scanned", len(radar_df))
                    with m2: st.metric("Long Signals", longs, delta=f"{longs}/{len(radar_df)}")
                    with m3: st.metric("Short Signals", shorts)
                    with m4: st.metric("Avg Composite", f"{avg_score:.3f}")

                    # Color-coded heatmap table
                    def color_signal(val):
                        if isinstance(val, (int, float)):
                            if val > 0: return 'color: #00c853; font-weight: bold'
                            elif val < 0: return 'color: #ff1744; font-weight: bold'
                        return 'color: #666'

                    def color_composite(val):
                        try:
                            v = float(val)
                            if v > 0.3: return 'background: rgba(0,200,83,0.2); color: #00c853; font-weight: bold'
                            elif v < -0.3: return 'background: rgba(255,23,68,0.2); color: #ff1744; font-weight: bold'
                            elif v > 0: return 'color: #66bb6a'
                            elif v < 0: return 'color: #ef5350'
                        except:
                            pass
                        return 'color: #666'

                    styled = radar_df.set_index('Ticker').style\
                        .map(color_signal, subset=['MA_Crossover', 'RSI', 'Mean_Rev', 'Momentum'])\
                        .map(color_composite, subset=['Composite'])\
                        .format({'RSI_Value': '{:.1f}', 'Z_Score': '{:.2f}', 'Composite': '{:.3f}'})

                    st.dataframe(styled, use_container_width=True, height=450)
                else:
                    st.warning("No data returned. Check Bloomberg connection.")

        # ==================== VIEW: Momentum ====================
        elif st.session_state["active_view"] == "momentum":
            st.subheader("🚀 Momentum Dashboard — Cross-Sectional Z-Score Ranking")
            st.caption("Multi-timeframe momentum scoring with cross-asset relative value")

            default_tickers = "HSI Index\nNKY Index\nSPX Index\nSHCOMP Index\nKOSPI Index"
            ticker_input = st.text_area("Enter tickers (one per line, 3-8 recommended)", default_tickers)
            tickers = [t.strip() for t in ticker_input.strip().split('\n') if t.strip()]

            col_lb, col_zl = st.columns(2)
            with col_lb: lb = st.number_input("Lookback (days)", 500, 5000, 2500)
            with col_zl: zlb = st.number_input("Z-Score Lookback", 60, 504, 252)

            if len(tickers) >= 2 and st.button("⚡ Compute Momentum Scores", type="primary"):
                from s_data_analysis import s_data_analysis as sda

                with st.spinner("Loading data & computing momentum scores..."):
                    df_list = []
                    valid_tickers = []
                    for t in tickers:
                        df = load_ticker_data(t, days=lb + 600)
                        if df is not None and not df.empty:
                            df_list.append(df)
                            valid_tickers.append(t)

                if len(df_list) >= 2:
                    with st.spinner("Running cross-sectional momentum analysis..."):
                        try:
                            css_df, ts_list = sda.momentum(df_list, lb=lb, zlb=zlb)
                        except Exception as e:
                            st.error(f"Momentum computation error: {e}")
                            css_df, ts_list = None, None

                    if css_df is not None and ts_list is not None:
                        # Current Snapshot: Ranked Table
                        st.markdown("#### 📊 Current Cross-Sectional Scores")
                        snapshot_rows = []
                        for i, t in enumerate(valid_tickers):
                            ts = ts_list[i]
                            last_agg = float(ts['aggSZ'].iloc[-1]) if 'aggSZ' in ts.columns else 0
                            last_cs = float(ts['csZ'].iloc[-1]) if 'csZ' in ts.columns else 0
                            avg_20 = float(ts['csZ'].rolling(20).mean().iloc[-1]) if 'csZ' in ts.columns else 0
                            snapshot_rows.append({
                                'Ticker': t,
                                'AggZ': round(last_agg, 3),
                                'csZ (Relative)': round(last_cs, 3),
                                'csZ 20d Avg': round(avg_20, 3),
                                'Signal': "LONG" if last_cs > 0.5 else ("SHORT" if last_cs < -0.5 else "NEUTRAL")
                            })

                        snap_df = pd.DataFrame(snapshot_rows).sort_values('csZ (Relative)', ascending=False)

                        def color_csz(val):
                            try:
                                v = float(val)
                                if v > 0.5: return 'color: #00c853; font-weight: bold'
                                elif v < -0.5: return 'color: #ff1744; font-weight: bold'
                            except:
                                pass
                            return ''

                        st.dataframe(
                            snap_df.set_index('Ticker').style
                                .map(color_csz, subset=['csZ (Relative)', 'csZ 20d Avg'])
                                .format({'AggZ': '{:.3f}', 'csZ (Relative)': '{:.3f}', 'csZ 20d Avg': '{:.3f}'}),
                            use_container_width=True
                        )

                        # Time-Series Chart
                        st.markdown("#### 📈 Momentum Z-Score Evolution")
                        fig_mom = go.Figure()
                        colors = ['#00d2ff', '#ff9f1c', '#00c853', '#ff1744', '#7c4dff',
                                  '#e377c2', '#bcbd22', '#17becf']
                        for i, t in enumerate(valid_tickers):
                            ts = ts_list[i]
                            if 'csZ' in ts.columns:
                                plot_data = ts['csZ'].dropna().iloc[-lb:]
                                fig_mom.add_trace(go.Scatter(
                                    x=plot_data.index, y=plot_data.values,
                                    name=t, mode='lines',
                                    line=dict(width=2, color=colors[i % len(colors)])
                                ))
                        fig_mom.add_hline(y=0, line_dash="dot", line_color="rgba(255,255,255,0.3)")
                        fig_mom.add_hline(y=1, line_dash="dash", line_color="rgba(0,200,83,0.3)")
                        fig_mom.add_hline(y=-1, line_dash="dash", line_color="rgba(255,23,68,0.3)")
                        fig_mom.update_layout(
                            template="plotly_dark", height=500,
                            paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                            yaxis_title="Cross-Sectional Z-Score",
                            hovermode="x unified",
                            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
                        )
                        st.plotly_chart(fig_mom, use_container_width=True)
                else:
                    st.warning(f"Only {len(df_list)} tickers loaded. Need at least 2.")

        # ==================== VIEW: Cross-Asset ====================
        elif st.session_state["active_view"] == "cross_asset":
            st.subheader("🌡️ Cross-Asset Monitor — Worksheets, Risk & Correlation")

            ws_name = st.selectbox("Select Worksheet", list(WORKSHEET_CONFIGS.keys()))
            config = WORKSHEET_CONFIGS[ws_name]
            tickers = config['tickers']

            tab1, tab2, tab3 = st.tabs(["📋 Data Table", "📊 Correlation & Risk", "📉 Drawdown"])

            with tab1:
                if st.button("Load Worksheet Data", type="primary"):
                    try:
                        from c_ws import c_ws
                        ws = c_ws(ws_name)
                        ws.tickers = tickers
                        ws.dec = config['dec']
                        ws.fields = config['fields']
                        with st.spinner(f"Loading {ws_name}..."):
                            ws.ref(days=365)
                            ws.res()
                        if ws.ressheet is not None and not ws.ressheet.empty:
                            fig_tbl = ws.to_plotly()
                            fig_tbl.update_layout(height=400)
                            st.plotly_chart(fig_tbl, use_container_width=True)
                            st.session_state['cam_ws'] = ws
                            st.session_state['cam_tickers'] = tickers
                    except Exception as e:
                        st.error(f"Worksheet load error: {e}")

            with tab2:
                st.markdown("#### Rolling 30d Correlation & Sharpe")
                if st.button("Compute Risk Metrics"):
                    with st.spinner("Computing correlations..."):
                        dfs = {}
                        for t in tickers[:6]:
                            df = load_ticker_data(t, days=365)
                            if df is not None and 'close_price' in df.columns:
                                dfs[t[:8]] = df['close_price'].pct_change()

                        if len(dfs) >= 2:
                            ret_df = pd.DataFrame(dfs).dropna()
                            corr_matrix = ret_df.corr()

                            fig_corr = go.Figure(go.Heatmap(
                                z=corr_matrix.values,
                                x=corr_matrix.columns,
                                y=corr_matrix.index,
                                colorscale='RdBu_r',
                                zmid=0,
                                text=np.round(corr_matrix.values, 2),
                                texttemplate='%{text}',
                                textfont=dict(size=11)
                            ))
                            fig_corr.update_layout(
                                title="Correlation Matrix (30d Returns)",
                                template="plotly_dark", height=450,
                                paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)'
                            )
                            st.plotly_chart(fig_corr, use_container_width=True)

                            st.markdown("#### Rolling 60d Sharpe Ratios")
                            fig_sharpe = go.Figure()
                            colors = ['#00d2ff', '#ff9f1c', '#00c853', '#ff1744', '#7c4dff', '#e377c2']
                            for i, (name, rets) in enumerate(dfs.items()):
                                roll_sharpe = (rets.rolling(60).mean() / rets.rolling(60).std()) * np.sqrt(252)
                                fig_sharpe.add_trace(go.Scatter(
                                    x=roll_sharpe.index, y=roll_sharpe.values,
                                    name=name, mode='lines',
                                    line=dict(width=2, color=colors[i % len(colors)])
                                ))
                            fig_sharpe.add_hline(y=0, line_dash="dot", line_color="rgba(255,255,255,0.3)")
                            fig_sharpe.update_layout(
                                template="plotly_dark", height=400,
                                paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                                yaxis_title="Annualized Sharpe",
                                hovermode="x unified",
                                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
                            )
                            st.plotly_chart(fig_sharpe, use_container_width=True)

            with tab3:
                st.markdown("#### Drawdown Analysis")
                if st.button("Compute Drawdowns"):
                    with st.spinner("Computing drawdowns..."):
                        fig_dd = go.Figure()
                        colors = ['#00d2ff', '#ff9f1c', '#00c853', '#ff1744', '#7c4dff', '#e377c2']
                        for i, t in enumerate(tickers[:6]):
                            df = load_ticker_data(t, days=365)
                            if df is not None and 'close_price' in df.columns:
                                prices = df['close_price']
                                running_max = prices.expanding().max()
                                drawdown = (prices - running_max) / running_max * 100
                                fig_dd.add_trace(go.Scatter(
                                    x=drawdown.index, y=drawdown.values,
                                    name=t[:12], mode='lines', fill='tozeroy',
                                    line=dict(width=1.5, color=colors[i % len(colors)]),
                                    fillcolor=f'rgba({int(colors[i % len(colors)][1:3], 16)},{int(colors[i % len(colors)][3:5], 16)},{int(colors[i % len(colors)][5:7], 16)},0.1)'
                                ))
                        fig_dd.update_layout(
                            template="plotly_dark", height=400,
                            paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                            yaxis_title="Drawdown (%)",
                            hovermode="x unified",
                            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
                        )
                        st.plotly_chart(fig_dd, use_container_width=True)

        # ==================== VIEW: Trade Ideas ====================
        elif st.session_state["active_view"] == "trade_ideas":
            st.subheader("💡 Trade Idea Generator — Signal Aggregation & Ranking")
            st.caption("Composite scoring across multiple quantitative factors → actionable trade ideas")

            col_u, col_lb = st.columns([2, 1])
            with col_u:
                universe_name = st.selectbox("Universe", list(SIGNAL_UNIVERSES.keys()), key="ti_univ")
            with col_lb:
                lookback = st.selectbox("History", [180, 365, 730], index=1, format_func=lambda x: f"{x}d", key="ti_lb")

            tickers = SIGNAL_UNIVERSES[universe_name]
            if universe_name == "Custom":
                custom_input = st.text_area("Enter tickers", "CNH Curncy\nJPY Curncy\nHSI Index", key="ti_custom")
                tickers = [t.strip() for t in custom_input.strip().split('\n') if t.strip()]

            # Weight sliders
            with st.expander("⚙️ Signal Weights (must sum to ~1.0)"):
                w1, w2, w3, w4 = st.columns(4)
                with w1: wt_ma = st.slider("MA Crossover", 0.0, 0.5, 0.25, 0.05)
                with w2: wt_rsi = st.slider("RSI", 0.0, 0.5, 0.20, 0.05)
                with w3: wt_mr = st.slider("Mean Reversion", 0.0, 0.5, 0.25, 0.05)
                with w4: wt_mom = st.slider("Momentum", 0.0, 0.5, 0.30, 0.05)
                weights = {'MA_Crossover': wt_ma, 'RSI': wt_rsi, 'Mean_Rev': wt_mr, 'Momentum': wt_mom}

            if tickers and st.button("⚡ Generate Trade Ideas", type="primary"):
                progress = st.progress(0, text="Generating ideas...")
                ideas = []

                for i, ticker in enumerate(tickers):
                    progress.progress((i + 1) / len(tickers), text=f"Analyzing {ticker}...")
                    df_raw = load_ticker_data(ticker, days=lookback)
                    if df_raw is not None and not df_raw.empty:
                        signals = compute_all_signals(df_raw)
                        comp = composite_score(signals, weights)
                        ideas.append({
                            'Ticker': ticker,
                            'Direction': "🟢 LONG" if comp > 0.1 else ("🔴 SHORT" if comp < -0.1 else "⚪ FLAT"),
                            'Composite': comp,
                            'Conviction': conviction_stars(comp),
                            'MA': signals['MA_Crossover'],
                            'RSI_Sig': signals['RSI'],
                            'RSI_Val': signals['RSI_Value'],
                            'MR': signals['Mean_Rev'],
                            'Z': signals['Z_Score'],
                            'Mom': signals['Momentum'],
                            'df_raw': df_raw
                        })

                progress.empty()

                if ideas:
                    ideas_sorted = sorted(ideas, key=lambda x: abs(x['Composite']), reverse=True)

                    # Summary Metrics
                    m1, m2, m3, m4 = st.columns(4)
                    n_long = sum(1 for i in ideas_sorted if i['Composite'] > 0.1)
                    n_short = sum(1 for i in ideas_sorted if i['Composite'] < -0.1)
                    consensus = (n_long + n_short) / len(ideas_sorted) * 100 if ideas_sorted else 0
                    avg_str = np.mean([abs(i['Composite']) for i in ideas_sorted])
                    with m1: st.metric("Ideas Generated", len(ideas_sorted))
                    with m2: st.metric("Long / Short", f"{n_long} / {n_short}")
                    with m3: st.metric("Signal Consensus", f"{consensus:.0f}%")
                    with m4: st.metric("Avg Signal Strength", f"{avg_str:.3f}")

                    st.markdown("---")

                    # Render each trade idea as a card
                    for idx, idea in enumerate(ideas_sorted[:10]):
                        with st.container():
                            st.markdown(f"""
                            <div class="idea-card">
                                <div style="display: flex; justify-content: space-between; align-items: center;">
                                    <div>
                                        <span style="font-size: 1.3em; font-weight: 600;">{idea['Ticker']}</span>
                                        <span style="margin-left: 15px; font-size: 1.1em;">{idea['Direction']}</span>
                                    </div>
                                    <div>
                                        <span class="conviction-stars">{idea['Conviction']}</span>
                                        <span style="margin-left: 10px; font-size: 1.1em; color: {'#00c853' if idea['Composite'] > 0 else '#ff1744'};">
                                            Score: {idea['Composite']:.3f}
                                        </span>
                                    </div>
                                </div>
                            </div>
                            """, unsafe_allow_html=True)

                            # Signal breakdown + mini chart
                            sc1, sc2 = st.columns([1, 2])
                            with sc1:
                                signal_data = {
                                    'Signal': ['MA Cross', 'RSI', 'Mean Rev', 'Momentum'],
                                    'Value': [idea['MA'], idea['RSI_Sig'], idea['MR'], idea['Mom']],
                                    'Detail': [
                                        "Bullish" if idea['MA'] > 0 else ("Bearish" if idea['MA'] < 0 else "Neutral"),
                                        f"RSI={idea['RSI_Val']:.0f}",
                                        f"Z={idea['Z']:.2f}",
                                        "Strong" if abs(idea['Mom']) > 0 else "Weak"
                                    ]
                                }
                                sig_df = pd.DataFrame(signal_data)
                                st.dataframe(sig_df.set_index('Signal'), use_container_width=True, height=180)

                            with sc2:
                                df_chart = idea['df_raw']
                                if 'close_price' in df_chart.columns:
                                    fig_mini = go.Figure()
                                    fig_mini.add_trace(go.Scatter(
                                        x=df_chart.index[-120:], y=df_chart['close_price'].iloc[-120:],
                                        mode='lines', showlegend=False,
                                        line=dict(width=2,
                                                  color='#00c853' if idea['Composite'] > 0 else '#ff1744')
                                    ))
                                    ma20 = df_chart['close_price'].rolling(20).mean()
                                    ma50 = df_chart['close_price'].rolling(50).mean()
                                    fig_mini.add_trace(go.Scatter(
                                        x=ma20.index[-120:], y=ma20.iloc[-120:],
                                        mode='lines', name='MA20', showlegend=False,
                                        line=dict(width=1, color='rgba(0,210,255,0.5)', dash='dot')
                                    ))
                                    fig_mini.add_trace(go.Scatter(
                                        x=ma50.index[-120:], y=ma50.iloc[-120:],
                                        mode='lines', name='MA50', showlegend=False,
                                        line=dict(width=1, color='rgba(255,159,28,0.5)', dash='dot')
                                    ))
                                    fig_mini.update_layout(
                                        template="plotly_dark", height=180,
                                        margin=dict(l=0, r=0, t=10, b=0),
                                        paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                                        xaxis=dict(showgrid=False, showticklabels=False),
                                        yaxis=dict(showgrid=False, side='right')
                                    )
                                    st.plotly_chart(fig_mini, use_container_width=True)
                            st.markdown("---")
                else:
                    st.warning("No data returned. Check Bloomberg connection.")

        # ==================== VIEW: FX Carry ====================
        elif st.session_state["active_view"] == "fx_carry":
            st.subheader("📊 FX Carry Model — Macro-Differential Regression")

            if "results_df" not in st.session_state:
                st.session_state.results_df = None
                st.session_state.last_run = None

            run_button = st.button("Run Model", type="primary")
            st.caption("Fetches 10Y monthly data from Bloomberg, runs OLS per pair.")

            if run_button:
                with st.spinner("Running regressions..."):
                    from fx_carry_model import run_all_regressions, results_to_dataframe
                    results = run_all_regressions()
                    if results:
                        st.session_state.results_df = results_to_dataframe(results)
                        st.session_state.last_run = datetime.now()
                        st.success(f"Completed — {len(results)} pairs processed")
                    else:
                        st.error("No results returned")

            if st.session_state.results_df is not None:
                df = st.session_state.results_df
                st.markdown("#### Results Table")
                # Color-code % diff column
                def color_pct_diff(val):
                    if pd.isna(val): return ''
                    if val > 0: return 'color: #00c853; font-weight: bold'
                    return 'color: #ff1744'
                styled = df.style.map(color_pct_diff, subset=['% diff']).format({
                    'R²': '{:.3f}',
                    '% diff': '{:.2f}%',
                    'Swap_coef': '{:.4f}',
                    'CPI_coef': '{:.4f}',
                    'RGDP_coef': '{:.4f}',
                })
                st.dataframe(styled, use_container_width=True, height=400)

        # ==================== VIEW: Scenario ====================
        elif st.session_state["active_view"] == "scenario":
            st.subheader("📊 Scenario Planning & Trade Optimizer")

            if "scenarios" not in st.session_state:
                st.session_state.scenarios = []
            if "trades" not in st.session_state:
                st.session_state.trades = []

            tab1, tab2, tab3 = st.tabs(["Scenario Builder", "Trade Ideas", "Results"])

            with tab1:
                st.markdown("#### Define Market Scenarios")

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
                        from scenario_engine import ScenarioShock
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
                            st.markdown(f"**{s.name}** — P={s.probability:.2f}")
                        with col2:
                            if st.button("Remove", key=f"rem_scen_{i}"):
                                st.session_state.scenarios.pop(i)
                                st.rerun()

            with tab2:
                st.markdown("#### Trade Ideas")
                t_col1, t_col2 = st.columns(2)
                with t_col1:
                    trade_name = st.text_input("Trade name", key="trade_name")
                with t_col2:
                    trade_pnl = st.number_input("PnL (% per 100% shock)", value=0.0, step=0.1, key="trade_pnl")

                if st.button("Add Trade"):
                    if trade_name:
                        from scenario_engine import TradeIdea
                        trade = TradeIdea(name=trade_name, pnl_per_100pct=trade_pnl)
                        st.session_state.trades.append(trade)
                        st.success(f"Added trade: {trade_name}")

                if st.session_state.trades:
                    trade_df = pd.DataFrame([{'Name': t.name, 'PnL per 100%': t.pnl_per_100pct} for t in st.session_state.trades])
                    st.dataframe(trade_df, use_container_width=True)

            with tab3:
                st.markdown("#### Scenario Results")
                if st.button("Run Optimizer"):
                    if st.session_state.scenarios and st.session_state.trades:
                        from scenario_optimizer import rank_trades
                        ranked = rank_trades(st.session_state.scenarios, st.session_state.trades)
                        result_df = pd.DataFrame(ranked)
                        st.dataframe(result_df, use_container_width=True)
                    else:
                        st.warning("Add scenarios and trades first.")

        # ==================== VIEW: Worksheets (Cross-Asset) ====================
        elif st.session_state["active_view"] == "worksheets":
            st.subheader("📋 Cross-Asset Worksheets")
            st.caption("Load and view worksheet data")

            ws_name = st.selectbox("Select Worksheet", list(WORKSHEET_CONFIGS.keys()), key="ws_select")
            config = WORKSHEET_CONFIGS[ws_name]
            tickers = config['tickers']

            if st.button("Load Worksheet Data", type="primary", key="ws_load"):
                try:
                    from c_ws import c_ws
                    ws = c_ws(ws_name)
                    ws.tickers = tickers
                    ws.dec = config['dec']
                    ws.fields = config['fields']
                    with st.spinner(f"Loading {ws_name}..."):
                        ws.ref(days=365)
                        ws.res()
                    if ws.ressheet is not None and not ws.ressheet.empty:
                        fig_tbl = ws.to_plotly()
                        fig_tbl.update_layout(height=500)
                        st.plotly_chart(fig_tbl, use_container_width=True)
                        st.session_state['ws_data'] = ws.ressheet
                except Exception as e:
                    st.error(f"Worksheet load error: {e}")

        # ==================== VIEW: Monte Carlo Simulation ====================
        elif st.session_state["active_view"] == "monte_carlo":
            st.subheader("🎲 Monte Carlo Simulation Hub")
            st.caption("Stochastic simulation for risk analysis and pricing")

            # Sub-tabs for different MC functions
            mc_tabs = st.tabs(["📈 Price Paths", "📊 Portfolio Risk", "💰 Options Pricing", "🌐 FX Forward"])

            # ========== Tab 1: Price Paths ==========
            with mc_tabs[0]:
                st.markdown("#### Price Path Simulation - GBM")
                c1, c2, c3 = st.columns(3)
                with c1:
                    mc_ticker = st.text_input("Ticker", value="SPY", key="mc_path_ticker")
                with c2:
                    mc_S0 = st.number_input("Initial Price", value=100.0, key="mc_path_S0")
                with c3:
                    mc_n_paths = st.selectbox("Simulations", [100, 500, 1000, 5000], index=2, key="mc_path_n")

                c4, c5, c6 = st.columns(3)
                with c4:
                    mc_mu = st.number_input("Drift (annual %)", value=8.0, key="mc_path_mu") / 100
                with c5:
                    mc_sigma = st.number_input("Volatility (annual %)", value=20.0, key="mc_path_sigma") / 100
                with c6:
                    mc_T = st.number_input("Horizon (years)", value=1.0, key="mc_path_T")

                if st.button("🚀 Run Simulation", type="primary", key="mc_path_run"):
                    try:
                        from mc_price_paths import run_simulation as run_path_sim
                        with st.spinner("Simulating price paths..."):
                            result = run_path_sim(
                                ticker=mc_ticker,
                                S0=mc_S0,
                                mu=mc_mu,
                                sigma=mc_sigma,
                                T=mc_T,
                                n_paths=mc_n_paths,
                                seed=42
                            )
                        st.success(f"Completed {mc_n_paths} simulations")
                        
                        st.plotly_chart(result['fan_chart'], use_container_width=True)
                        st.plotly_chart(result['sample_chart'], use_container_width=True)
                        
                        st.markdown("#### Statistics at Key Horizons")
                        st.dataframe(result['stats'].style.format({
                            'Mean': '{:.2f}', 'Std': '{:.2f}', 'Min': '{:.2f}', 'Max': '{:.2f}',
                            'p5': '{:.2f}', 'p25': '{:.2f}', 'p50': '{:.2f}', 'p75': '{:.2f}', 'p95': '{:.2f}'
                        }), use_container_width=True)
                    except Exception as e:
                        st.error(f"Simulation error: {e}")

            # ========== Tab 2: Portfolio Risk ==========
            with mc_tabs[1]:
                st.markdown("#### Portfolio Risk - VaR/CVaR Simulation")
                
                # Portfolio inputs
                c1, c2 = st.columns(2)
                with c1:
                    mc_port_tickers = st.text_area("Tickers (one per line)", "SPY\nTLT\nGLD\n", key="mc_port_tickers")
                with c2:
                    mc_port_n_sim = st.selectbox("Simulations", [1000, 5000, 10000], index=1, key="mc_port_n")
                
                mc_port_horizon = st.selectbox("Time Horizon", [21, 63, 126, 252], index=3, key="mc_port_horizon")
                mc_port_method = st.selectbox("Method", ["bootstrap", "parametric"], key="mc_port_method")
                mc_rf = st.number_input("Risk-Free Rate (%)", value=2.0, key="mc_port_rf") / 100

                if st.button("🎯 Run Risk Sim", type="primary", key="mc_port_run"):
                    try:
                        tickers_list = [t.strip() for t in mc_port_tickers.strip().split('\n') if t.strip()]
                        
                        # Try to load price data from hub
                        from s_data_hub import hub
                        price_data = {}
                        for t in tickers_list:
                            df = hub.get(t, days=365)
                            if df is not None and not df.empty:
                                if 'close_price' in df.columns:
                                    price_data[t] = df['close_price']
                                elif 'close' in df.columns:
                                    price_data[t] = df['close']
                        
                        if price_data:
                            from mc_portfolio_risk import run_portfolio_simulation
                            with st.spinner("Running portfolio simulations..."):
                                result = run_portfolio_simulation(
                                    tickers=tickers_list,
                                    weights=None,
                                    n_simulations=mc_port_n_sim,
                                    time_horizon=mc_port_horizon,
                                    method=mc_port_method,
                                    risk_free_rate=mc_rf,
                                    seed=42,
                                    price_data=price_data
                                )
                            st.success("Risk simulation complete")
                            
                            # Metrics
                            m1, m2, m3, m4 = st.columns(4)
                            with m1: st.metric("VaR 95%", f"{result['var_95']*100:.2f}%")
                            with m2: st.metric("VaR 99%", f"{result['var_99']*100:.2f}%")
                            with m3: st.metric("CVaR 95%", f"{result['cvar_95']*100:.2f}%")
                            with m4: st.metric("Mean Sharpe", f"{np.mean(result['sharpe']):.2f}")
                            
                            st.plotly_chart(result['distribution_chart'], use_container_width=True)
                            
                            c1, c2 = st.columns(2)
                            with c1: st.plotly_chart(result['drawdown_chart'], use_container_width=True)
                            with c2: st.plotly_chart(result['sharpe_chart'], use_container_width=True)
                            
                            st.dataframe(result['summary'], use_container_width=True)
                        else:
                            st.warning("No price data loaded. Add tickers with available data.")
                    except Exception as e:
                        st.error(f"Risk simulation error: {e}")

            # ========== Tab 3: Options Pricing ==========
            with mc_tabs[2]:
                st.markdown("#### Options Pricing - Monte Carlo")
                
                # Option type selector: Vanilla vs Exotic
                opt_category = st.radio("Option Category", ["Vanilla", "Exotic"], horizontal=True, key="opt_cat")
                
                if opt_category == "Vanilla":
                    # Vanilla European Option Inputs
                    c1, c2, c3 = st.columns(3)
                    with c1:
                        mc_opt_S0 = st.number_input("Spot Price", value=100.0, key="mc_opt_S0")
                    with c2:
                        mc_opt_K = st.number_input("Strike Price", value=100.0, key="mc_opt_K")
                    with c3:
                        mc_opt_type = st.selectbox("Type", ["call", "put"], key="mc_opt_type")
                    
                    c4, c5, c6 = st.columns(3)
                    with c4:
                        mc_opt_T = st.number_input("Maturity (years)", value=1.0, key="mc_opt_T")
                    with c5:
                        mc_opt_r = st.number_input("Risk-Free Rate (%)", value=5.0, key="mc_opt_r") / 100
                    with c6:
                        mc_opt_sigma = st.number_input("Volatility (%)", value=20.0, key="mc_opt_sigma") / 100
                    
                    mc_opt_n = st.selectbox("Simulations", [10000, 25000, 50000, 100000], index=1, key="mc_opt_n")

                    if st.button("💰 Price Option", type="primary", key="mc_opt_run"):
                        try:
                            from mc_options_pricer import run_options_simulation
                            with st.spinner("Pricing option..."):
                                result = run_options_simulation(
                                    S0=mc_opt_S0,
                                    K=mc_opt_K,
                                    T=mc_opt_T,
                                    r=mc_opt_r,
                                    sigma=mc_opt_sigma,
                                    option_type=mc_opt_type,
                                    n_paths=mc_opt_n,
                                    seed=42
                                )
                            
                            # Display results
                            st.success(f"Option Price: {result['price']:.4f} ± {result['std_error']:.6f}")
                            
                            m1, m2, m3, m4, m5 = st.columns(5)
                            with m1: st.metric("Delta", f"{result['greeks']['Delta']:.4f}")
                            with m2: st.metric("Gamma", f"{result['greeks']['Gamma']:.4f}")
                            with m3: st.metric("Vega", f"{result['greeks']['Vega']:.4f}")
                            with m4: st.metric("Theta", f"{result['greeks']['Theta']:.4f}")
                            with m5: st.metric("Rho", f"{result['greeks']['Rho']:.4f}")
                            
                            st.plotly_chart(result['paths_chart'], use_container_width=True)
                            st.plotly_chart(result['payoff_chart'], use_container_width=True)
                            st.plotly_chart(result['greeks_chart'], use_container_width=True)
                            
                        except Exception as e:
                            st.error(f"Options pricing error: {e}")
                            
                else:  # Exotic Options
                    st.markdown("##### Exotic Option Parameters")
                    
                    ex_c1, ex_c2, ex_c3 = st.columns(3)
                    with ex_c1:
                        ex_S0 = st.number_input("Spot Price", value=100.0, key="ex_opt_S0")
                    with ex_c2:
                        ex_K = st.number_input("Strike Price", value=100.0, key="ex_opt_K")
                    with ex_c3:
                        ex_type = st.selectbox("Call/Put", ["call", "put"], key="ex_opt_type")
                    
                    ex_c4, ex_c5, ex_c6 = st.columns(3)
                    with ex_c4:
                        ex_T = st.number_input("Maturity (years)", value=1.0, key="ex_opt_T")
                    with ex_c5:
                        ex_r = st.number_input("Risk-Free Rate (%)", value=5.0, key="ex_opt_r") / 100
                    with ex_c6:
                        ex_sigma = st.number_input("Volatility (%)", value=20.0, key="ex_opt_sigma") / 100
                    
                    # Exotic type selector
                    exotic_options = [
                        "digital_cash", "digital_asset", "dual_outcome",
                        "european_barrier_up_knockout", "european_barrier_down_knockout",
                        "european_barrier_up_knockin", "european_barrier_down_knockin",
                        "american_barrier_up_knockout", "american_barrier_down_knockout",
                        "window_knockout", "window_knockin"
                    ]
                    exotic_labels = {
                        "digital_cash": "Digital (Cash-or-Nothing)",
                        "digital_asset": "Digital (Asset-or-Nothing)",
                        "dual_outcome": "Dual Outcome (Binary)",
                        "european_barrier_up_knockout": "European Up-and-Out",
                        "european_barrier_down_knockout": "European Down-and-Out",
                        "european_barrier_up_knockin": "European Up-and-In",
                        "european_barrier_down_knockin": "European Down-and-In",
                        "american_barrier_up_knockout": "American Up-and-Out",
                        "american_barrier_down_knockout": "American Down-and-Out",
                        "window_knockout": "Window Knockout",
                        "window_knockin": "Window Knockin"
                    }
                    
                    ex_type_sel = st.selectbox("Exotic Type", exotic_options, 
                                              format_func=lambda x: exotic_labels.get(x, x), key="exotic_type_sel")
                    
                    # Barrier parameters (if applicable)
                    barrier_options = ["european_barrier", "american_barrier", "window"]
                    has_barrier = any(x in ex_type_sel for x in barrier_options)
                    
                    if has_barrier:
                        st.markdown("##### Barrier Parameters")
                        bc1, bc2 = st.columns(2)
                        with bc1:
                            ex_barrier = st.number_input("Barrier Level", value=ex_S0 * 1.1, key="ex_barrier")
                        with bc2:
                            ex_digital_cash = st.number_input("Digital Cash Payout", value=1.0, key="ex_digital")
                        
                        if "window" in ex_type_sel:
                            wc1, wc2 = st.columns(2)
                            with wc1:
                                window_start = st.number_input("Window Start (%)", value=20.0, key="win_start") / 100
                            with wc2:
                                window_end = st.number_input("Window End (%)", value=80.0, key="win_end") / 100
                        else:
                            window_start = None
                            window_end = None
                    else:
                        ex_barrier = None
                        ex_digital_cash = None
                        window_start = None
                        window_end = None
                    
                    ex_n = st.selectbox("Simulations", [10000, 25000, 50000, 100000], index=1, key="ex_opt_n")

                    if st.button("🎯 Price Exotic", type="primary", key="ex_opt_run"):
                        try:
                            from mc_options_pricer import run_exotic_options_simulation
                            with st.spinner("Pricing exotic option..."):
                                result = run_exotic_options_simulation(
                                    S0=ex_S0,
                                    K=ex_K,
                                    T=ex_T,
                                    r=ex_r,
                                    sigma=ex_sigma,
                                    option_type=ex_type,
                                    exotic_type=ex_type_sel,
                                    barrier=ex_barrier,
                                    window_start=window_start,
                                    window_end=window_end,
                                    digital_cash=ex_digital_cash,
                                    n_paths=ex_n,
                                    n_steps=100,
                                    seed=42
                                )
                            
                            st.success(f"Exotic Price: {result['price']:.4f} ± {result['std_error']:.6f}")
                            
                            # Display summary
                            st.dataframe(result['summary'], use_container_width=True)
                            
                            # Greeks
                            st.markdown("##### Greeks")
                            greeks_cols = st.columns(5)
                            for i, (g, v) in enumerate(result['greeks'].items()):
                                with greeks_cols[i % 5]:
                                    st.metric(g, f"{v:.6f}")
                            
                            st.plotly_chart(result['paths_chart'], use_container_width=True)
                            st.plotly_chart(result['payoff_chart'], use_container_width=True)
                            
                        except Exception as e:
                            st.error(f"Exotic pricing error: {e}")

            # ========== Tab 4: FX Forward ==========
            with mc_tabs[3]:
                st.markdown("#### FX Forward Monte Carlo")
                
                c1, c2 = st.columns(2)
                with c1:
                    mc_fx_pair = st.selectbox("Currency Pair", 
                        ["USD/CNH", "USD/JPY", "EUR/USD", "GBP/USD", "USD/SGD"], key="mc_fx_pair")
                with c2:
                    mc_fx_spot = st.number_input("Spot Rate", value=7.25, key="mc_fx_spot")
                
                c3, c4, c5 = st.columns(3)
                with c3:
                    mc_fx_r_base = st.number_input(f"{mc_fx_pair[:3]} Rate (%)", value=4.5, key="mc_fx_r1") / 100
                with c4:
                    mc_fx_r_quote = st.number_input(f"{mc_fx_pair[4:]} Rate (%)", value=1.8, key="mc_fx_r2") / 100
                with c5:
                    mc_fx_sigma = st.number_input("Volatility (%)", value=8.0, key="mc_fx_sigma") / 100
                
                mc_fx_n = st.selectbox("Simulations", [1000, 5000, 10000], index=1, key="mc_fx_n")
                mc_fx_tenors = st.multiselect("Tenors", ["1M", "3M", "6M", "9M", "1Y", "2Y"], 
                                              default=["1M", "3M", "6M", "1Y"], key="mc_fx_tenors")

                if st.button("🌐 Run FX Sim", type="primary", key="mc_fx_run"):
                    try:
                        from mc_fx_forward import run_fx_forward_simulation
                        base_ccy = mc_fx_pair[:3]
                        quote_ccy = mc_fx_pair[4:]
                        
                        with st.spinner("Running FX forward simulation..."):
                            result = run_fx_forward_simulation(
                                base_ccy=base_ccy,
                                quote_ccy=quote_ccy,
                                spot=mc_fx_spot,
                                r_base=mc_fx_r_base,
                                r_quote=mc_fx_r_quote,
                                sigma=mc_fx_sigma,
                                tenors=mc_fx_tenors,
                                n_paths=mc_fx_n,
                                seed=42
                            )
                        
                        st.success(f"Simulation complete for {base_ccy}/{quote_ccy}")
                        
                        # Display forward points
                        st.markdown("#### Current Forward Points")
                        for k, v in result['current_points'].items():
                            st.metric(k, f"{v:.0f}")
                        
                        st.plotly_chart(result['forward_dist_chart'], use_container_width=True)
                        st.plotly_chart(result['carry_chart'], use_container_width=True)
                        st.plotly_chart(result['paths_chart'], use_container_width=True)
                        
                        st.markdown("#### Forward Points Summary")
                        st.dataframe(result['summary'], use_container_width=True)
                        
                    except Exception as e:
                        st.error(f"FX simulation error: {e}")


        # ==================== VIEW: Country Explorer ====================
        elif st.session_state["active_view"] == "country_explorer":
            st.subheader("🌍 Country Explorer — Rates & Curve Dashboard")
            st.caption("Money market, IRS, FX implied yield & cross-currency basis curves with historical drill-down")

            # Country selector
            ce_c1, ce_c2, ce_c3 = st.columns([2, 1, 1])
            with ce_c1:
                selected_country = st.selectbox(
                    "Select Country",
                    list(COUNTRY_CURVES.keys()),
                    format_func=lambda x: f"{COUNTRY_CURVES[x]['flag']} {x} ({COUNTRY_CURVES[x]['ccy']})",
                    key="ce_country"
                )
            with ce_c2:
                ce_hist_days = st.selectbox("History", [180, 365, 730, 1095], index=1,
                                           format_func=lambda x: f"{x}d", key="ce_hist_days")
            with ce_c3:
                ce_compare = st.checkbox("Compare both countries", key="ce_compare")

            config = COUNTRY_CURVES[selected_country]

            # Color palette for tenors
            CE_COLORS = ['#00d2ff', '#ff9f1c', '#00c853', '#ff1744', '#7c4dff',
                         '#e377c2', '#bcbd22', '#17becf', '#ff6b6b', '#4ecdc4', '#45b7d1', '#f7dc6f']
            CE_COMPARE_COLORS = ['#ff6b6b', '#ffa07a', '#ff8c00', '#ff69b4', '#da70d6', '#ba55d3']

            # Sub-tabs
            ce_tabs = st.tabs(["💰 Money Market", "📈 IRS Curve", "🌐 FX Implied Yield", "🔗 Cross-Currency Basis"])

            # ======= Helper: render a generic curve tab =======
            def _render_curve_tab(curve_type, country_name, hist_days, compare_mode):
                """Render a curve sub-tab with snapshot chart, data table, and time-series drill-down."""
                cfg = COUNTRY_CURVES[country_name]
                tickers_map = cfg.get(curve_type, {})

                if not tickers_map:
                    st.info(f"No {curve_type.replace('_', ' ')} tickers configured for {country_name}")
                    return

                if st.button(f"🔄 Load {curve_type.replace('_', ' ').title()} Data", key=f"ce_load_{curve_type}_{country_name}", type="primary"):
                    with st.spinner(f"Fetching {curve_type.replace('_', ' ')} data for {country_name}..."):
                        data = fetch_country_curve_snapshot(country_name, curve_type, days_hist=hist_days)
                        if data:
                            st.session_state[f'ce_{curve_type}_{country_name}'] = data

                            # If compare mode, also fetch other country
                            if compare_mode:
                                other_countries = [c for c in COUNTRY_CURVES.keys() if c != country_name]
                                for oc in other_countries:
                                    oc_data = fetch_country_curve_snapshot(oc, curve_type, days_hist=hist_days)
                                    if oc_data:
                                        st.session_state[f'ce_{curve_type}_{oc}'] = oc_data
                        else:
                            st.warning("No data returned. Check Bloomberg connection.")

                # Show cached data
                cache_key = f'ce_{curve_type}_{country_name}'
                if cache_key not in st.session_state:
                    return

                data = st.session_state[cache_key]
                tenors = list(data.keys())
                current_rates = [data[t]['current'] for t in tenors]

                # Build change metrics
                changes_1d = []
                changes_1w = []
                changes_1m = []
                for t in tenors:
                    ts = data[t]['ts']
                    curr = data[t]['current']
                    if curr is not None and len(ts) > 1:
                        prev_1d = float(ts.iloc[-2]) if len(ts) >= 2 else curr
                        prev_1w = float(ts.iloc[-5]) if len(ts) >= 5 else curr
                        prev_1m = float(ts.iloc[-22]) if len(ts) >= 22 else curr
                        changes_1d.append(round(curr - prev_1d, 4))
                        changes_1w.append(round(curr - prev_1w, 4))
                        changes_1m.append(round(curr - prev_1m, 4))
                    else:
                        changes_1d.append(None)
                        changes_1w.append(None)
                        changes_1m.append(None)

                # -- Snapshot Curve Chart --
                st.markdown(f"#### {cfg['flag']} {country_name} — {curve_type.replace('_', ' ').title()} Term Structure")
                fig_curve = go.Figure()

                # Sort tenors by days
                tenor_days = [(t, tenor_to_days(t)) for t in tenors]
                tenor_days_sorted = sorted(tenor_days, key=lambda x: x[1])
                sorted_tenors = [t for t, _ in tenor_days_sorted]
                sorted_rates = [data[t]['current'] for t in sorted_tenors]

                fig_curve.add_trace(go.Scatter(
                    x=sorted_tenors, y=sorted_rates,
                    name=f"{country_name} ({cfg['ccy']})",
                    mode='lines+markers',
                    line=dict(color='#00d2ff', width=3, shape='spline'),
                    marker=dict(size=10, symbol='diamond', line=dict(width=1, color='white')),
                    fill='tozeroy',
                    fillcolor='rgba(0,210,255,0.08)'
                ))

                # Comparison overlay
                if compare_mode:
                    for ci, other_c in enumerate([c for c in COUNTRY_CURVES.keys() if c != country_name]):
                        other_key = f'ce_{curve_type}_{other_c}'
                        if other_key in st.session_state:
                            other_data = st.session_state[other_key]
                            other_tenors = list(other_data.keys())
                            ot_sorted = sorted(other_tenors, key=lambda t: tenor_to_days(t))
                            ot_rates = [other_data[t]['current'] for t in ot_sorted]
                            oc_cfg = COUNTRY_CURVES[other_c]
                            fig_curve.add_trace(go.Scatter(
                                x=ot_sorted, y=ot_rates,
                                name=f"{other_c} ({oc_cfg['ccy']})",
                                mode='lines+markers',
                                line=dict(color=CE_COMPARE_COLORS[ci % len(CE_COMPARE_COLORS)], width=3, shape='spline', dash='dash'),
                                marker=dict(size=8, symbol='circle')
                            ))

                fig_curve.update_layout(
                    template="plotly_dark", height=420,
                    hovermode="x unified",
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                    paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                    xaxis=dict(title="Tenor", showgrid=False),
                    yaxis=dict(title="Rate (%)", showgrid=True, gridcolor='rgba(255,255,255,0.06)'),
                    margin=dict(l=50, r=20, t=30, b=50)
                )
                st.plotly_chart(fig_curve, use_container_width=True)

                # -- Data Table --
                st.markdown("#### Curve Data")
                table_data = {
                    'Tenor': sorted_tenors,
                    'Rate (%)': [data[t]['current'] for t in sorted_tenors],
                    '1d Chg': [changes_1d[tenors.index(t)] if t in tenors else None for t in sorted_tenors],
                    '1w Chg': [changes_1w[tenors.index(t)] if t in tenors else None for t in sorted_tenors],
                    '1m Chg': [changes_1m[tenors.index(t)] if t in tenors else None for t in sorted_tenors],
                }
                tbl_df = pd.DataFrame(table_data)

                def color_change(val):
                    if val is None or pd.isna(val): return 'color: #666'
                    if val > 0: return 'color: #ff1744; font-weight: bold'
                    elif val < 0: return 'color: #00c853; font-weight: bold'
                    return 'color: #666'

                styled_tbl = tbl_df.set_index('Tenor').style \
                    .map(color_change, subset=['1d Chg', '1w Chg', '1m Chg']) \
                    .format({'Rate (%)': '{:.4f}', '1d Chg': '{:+.4f}', '1w Chg': '{:+.4f}', '1m Chg': '{:+.4f}'}, na_rep='—')
                st.dataframe(styled_tbl, use_container_width=True)

                # -- Time-Series Drill-Down --
                st.markdown("#### 📈 Historical Time-Series Drill-Down")
                selected_tenors = st.multiselect(
                    "Select tenors to chart", sorted_tenors,
                    default=sorted_tenors[:3] if len(sorted_tenors) >= 3 else sorted_tenors,
                    key=f"ce_ts_sel_{curve_type}_{country_name}"
                )

                if selected_tenors:
                    fig_ts = go.Figure()
                    for i, t in enumerate(selected_tenors):
                        if t in data and data[t]['ts'] is not None:
                            ts = data[t]['ts']
                            fig_ts.add_trace(go.Scatter(
                                x=ts.index, y=ts.values,
                                name=f"{t}",
                                mode='lines',
                                line=dict(width=2, color=CE_COLORS[i % len(CE_COLORS)])
                            ))

                    fig_ts.update_layout(
                        template="plotly_dark", height=400,
                        hovermode="x unified",
                        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                        paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                        xaxis=dict(title="Date", showgrid=False, rangeslider=dict(visible=True, thickness=0.05)),
                        yaxis=dict(title="Rate (%)", showgrid=True, gridcolor='rgba(255,255,255,0.06)'),
                        margin=dict(l=50, r=20, t=30, b=50)
                    )
                    st.plotly_chart(fig_ts, use_container_width=True)

            # ======= Tab 1: Money Market =======
            with ce_tabs[0]:
                _render_curve_tab("money_market", selected_country, ce_hist_days, ce_compare)

            # ======= Tab 2: IRS Curve =======
            with ce_tabs[1]:
                _render_curve_tab("irs_curve", selected_country, ce_hist_days, ce_compare)

            # ======= Tab 3: FX Implied Yield =======
            with ce_tabs[2]:
                fx_pair = config.get("fx_pair")
                fx_fwd_ccy = config.get("fx_fwd_ccy")

                if not fx_pair:
                    # For USA, allow user to pick counter currency
                    fx_counter = st.selectbox("Select counter currency", ["CNH", "JPY", "HKD", "SGD", "KRW"], key="ce_fx_counter")
                    fx_pair = f"USD{fx_counter}"
                    fx_fwd_ccy = fx_counter

                st.markdown(f"#### FX Forward Implied Yield — {fx_pair}")

                if st.button("🔄 Load FX Implied Yield", key="ce_load_fx_implied", type="primary"):
                    with st.spinner(f"Fetching FX forward curve for {fx_pair}..."):
                        df_pts, df_yld, df_ppd, elapsed = fetch_fx_implied_curve(fx_pair)
                        st.session_state['ce_fx_pts'] = df_pts
                        st.session_state['ce_fx_yld'] = df_yld
                        st.session_state['ce_fx_ppd'] = df_ppd
                        st.session_state['ce_fx_pair'] = fx_pair
                        st.session_state['ce_fx_fwd_ccy'] = fx_fwd_ccy
                        st.metric("BQL Latency", f"{elapsed:.2f}s")

                if 'ce_fx_yld' in st.session_state and st.session_state.get('ce_fx_pair') == fx_pair:
                    df_pts = st.session_state['ce_fx_pts']
                    df_yld = st.session_state['ce_fx_yld']
                    df_ppd = st.session_state['ce_fx_ppd']

                    if df_pts is not None and df_yld is not None:
                        def _clean_bql_fwd(df, name):
                            sub = df[df['secondary_name'] == 'CURRENCY'].copy()
                            sub['Tenor'] = sub['security'].str.extract(r'([0-9A-Z]{1,3})')[0]
                            sub['Days'] = sub['Tenor'].apply(tenor_to_days)
                            return sub.sort_values('Days').rename(columns={'value': name})

                        pts_c = _clean_bql_fwd(df_pts, 'Points')
                        yld_c = _clean_bql_fwd(df_yld, 'Yield')
                        ppd_c = _clean_bql_fwd(df_ppd, 'Pips_Day')

                        # Dual-axis chart: points + implied yield
                        fig_fx = make_subplots(specs=[[{"secondary_y": True}]])
                        fig_fx.add_trace(go.Scatter(
                            x=pts_c['Tenor'], y=pts_c['Points'],
                            name="Forward Points", mode='lines+markers',
                            line=dict(color='#00d2ff', width=3, shape='spline'),
                            marker=dict(size=10, symbol='diamond')
                        ), secondary_y=False)
                        fig_fx.add_trace(go.Scatter(
                            x=yld_c['Tenor'], y=yld_c['Yield'],
                            name="Implied Yield (%)", mode='lines+markers',
                            line=dict(color='#ff9f1c', width=3, shape='spline'),
                            marker=dict(size=10, symbol='circle')
                        ), secondary_y=True)
                        fig_fx.update_layout(
                            template="plotly_dark", height=450,
                            hovermode="x unified",
                            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                            paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                            xaxis=dict(title="Tenor", showgrid=False),
                            yaxis=dict(title="Forward Points", side="left", showgrid=False),
                            yaxis2=dict(title="Implied Yield (%)", side="right", showgrid=True,
                                        gridcolor='rgba(255,255,255,0.06)')
                        )
                        st.plotly_chart(fig_fx, use_container_width=True)

                        # Data table
                        merged = pts_c[['Tenor', 'Points']].merge(yld_c[['Tenor', 'Yield']], on='Tenor') \
                                                           .merge(ppd_c[['Tenor', 'Pips_Day']], on='Tenor')
                        if 'Yield' in merged.columns:
                            merged['Ann. Carry (%)'] = merged['Yield'].apply(
                                lambda y: round(float(y) * 100, 2) if pd.notna(y) else 0
                            )
                        st.dataframe(merged.set_index('Tenor').style.format(
                            {'Points': '{:,.2f}', 'Yield': '{:.4f}%', 'Pips_Day': '{:,.4f}', 'Ann. Carry (%)': '{:.2f}%'}
                        ), use_container_width=True)

                        # Historical drill-down for FX fwd tenors
                        st.markdown("#### 📈 FX Forward Tenor History")
                        fx_sel_tenors = st.multiselect(
                            "Select FX forward tenors", list(pts_c['Tenor']),
                            default=list(pts_c['Tenor'])[:4],
                            key="ce_fx_ts_sel"
                        )

                        if fx_sel_tenors and fx_fwd_ccy:
                            fig_fx_ts = go.Figure()
                            for i, t in enumerate(fx_sel_tenors):
                                ts = fetch_fx_fwd_tenor_history(fx_fwd_ccy, t, days=ce_hist_days)
                                if ts is not None:
                                    fig_fx_ts.add_trace(go.Scatter(
                                        x=ts.index, y=ts.values,
                                        name=f"{fx_fwd_ccy}+{t}",
                                        mode='lines',
                                        line=dict(width=2, color=CE_COLORS[i % len(CE_COLORS)])
                                    ))

                            fig_fx_ts.update_layout(
                                template="plotly_dark", height=400,
                                hovermode="x unified",
                                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                                paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                                xaxis=dict(title="Date", showgrid=False, rangeslider=dict(visible=True, thickness=0.05)),
                                yaxis=dict(title="Forward Points", showgrid=True, gridcolor='rgba(255,255,255,0.06)'),
                                margin=dict(l=50, r=20, t=30, b=50)
                            )
                            st.plotly_chart(fig_fx_ts, use_container_width=True)

            # ======= Tab 4: Cross-Currency Basis =======
            with ce_tabs[3]:
                xccy = config.get("xccy_basis", {})
                if xccy:
                    _render_curve_tab("xccy_basis", selected_country, ce_hist_days, ce_compare)
                else:
                    st.info(f"Cross-currency basis is not applicable for {selected_country} (base currency). "
                            f"Select a non-USD country to view basis spreads.")
                    # Allow viewing the other country's basis
                    other_countries = [c for c in COUNTRY_CURVES.keys()
                                       if c != selected_country and COUNTRY_CURVES[c].get("xccy_basis")]
                    if other_countries:
                        alt_country = st.selectbox("View xccy basis for", other_countries, key="ce_xccy_alt")
                        _render_curve_tab("xccy_basis", alt_country, ce_hist_days, False)

        # ==================== Fallback ====================
        else:
            st.info(f"View '{st.session_state['active_view']}' selected — content coming soon.")

# Footer
st.markdown("---")
st.caption("⚡ ANTIGRAVITY PM COMMAND CENTER | BUILD 2026.03.24 | Signals are quantitative indicators, not investment advice.")
