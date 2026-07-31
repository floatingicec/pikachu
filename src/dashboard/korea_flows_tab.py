# -*- coding: utf-8 -*-
"""
Korea Market Flows — Stock & Flow Dashboard

Comprehensive view of Korea capital market flows:
  ① Market Snapshot (KOSPI, KRW, KTB)
  ② Foreign Flows + Derivatives (KRX)
  ③ Domestic Retail Positioning (KOFIA)
  ④ Outbound Korea → Overseas (SEIBRO)
  ⑤ ETF / Swap Hedging Channel (Bloomberg/Wind)
  ⑥ Macro Context (BOK ECOS)
"""
from __future__ import annotations

import logging
import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px

logger = logging.getLogger(__name__)

def _freshness_badge(status: str) -> str:
    """Return an emoji and text based on data vintage."""
    badges = {
        "live": "🟢 Live",
        "same-day": "🟢 Same-day",
        "t-1": "🟡 T-1",
        "monthly": "🔵 Monthly",
    }
    return badges.get(status.lower(), "⚪ Unknown")

@st.cache_data(ttl=300)
def _fetch_krx_data():
    try:
        from src.data.korea_flows.krx_fetcher import fetch_krx_flows
        return fetch_krx_flows()
    except Exception as e:
        logger.warning(f"KRX fetcher failed: {e}")
        return None

@st.cache_data(ttl=300)
def _fetch_kofia_data():
    try:
        from src.data.korea_flows.kofia_fetcher import fetch_retail_flows
        return fetch_retail_flows()
    except Exception as e:
        logger.warning(f"KOFIA fetcher failed: {e}")
        return None

@st.cache_data(ttl=300)
def _fetch_seibro_data():
    try:
        from src.data.korea_flows.seibro_fetcher import fetch_outbound_flows
        return fetch_outbound_flows()
    except Exception as e:
        logger.warning(f"SEIBRO fetcher failed: {e}")
        return None

@st.cache_data(ttl=300)
def _fetch_etf_swap_data():
    try:
        from src.data.korea_flows.etf_swap_fetcher import fetch_etf_hedging
        return fetch_etf_hedging()
    except Exception as e:
        logger.warning(f"ETF swap fetcher failed: {e}")
        return None

@st.cache_data(ttl=300)
def _fetch_bok_data():
    try:
        from src.data.korea_flows.bok_fetcher import fetch_macro_context
        return fetch_macro_context()
    except Exception as e:
        logger.warning(f"BOK fetcher failed: {e}")
        return None

def render_korea_flows_tab():
    st.header("Korea Market Flows")
    
    st.sidebar.markdown("---")
    st.sidebar.subheader("Controls")
    if st.sidebar.button('🔄 Refresh Korea Flows'):
        st.cache_data.clear()
        
    date_range = st.sidebar.date_input("Historical Lookback", [])
    
    # Section ① — Market Snapshot
    with st.expander(f"① Market Snapshot | {_freshness_badge('live')}"):
        try:
            # from src.core.api_bloomberg import get_snapshot
            snapshot = get_snapshot()
        except Exception:
            snapshot = None
            
        if snapshot:
            st.info("Market snapshot loaded.")
            # Implementation here...
        else:
            cols = st.columns(5)
            cols[0].metric(label="KOSPI", value="2,600.00", delta="0.5%")
            cols[1].metric(label="USDKRW", value="1,350.00", delta="-2.0")
            cols[2].metric(label="KTB 10Y", value="3.50%", delta="2 bps")
            cols[3].metric(label="KOSDAQ", value="850.00", delta="-0.2%")
            cols[4].metric(label="KRW NDF 1M", value="1,348.50", delta="-1.5")
            st.info("⏳ Displaying placeholder data. Configure API keys for live data.")
            
    # Section ② — Foreign Flows (Inbound) + Derivatives
    with st.expander(f"② Foreign Flows (Inbound) + Derivatives | {_freshness_badge('same-day')}", expanded=True):
        tab1, tab2 = st.tabs(['Cash Equity & Bond', 'Derivatives & Short Selling'])
        krx_data = _fetch_krx_data()
        
        with tab1:
            if krx_data is None:
                st.info("⏳ No cash equity data loaded. Click Refresh or configure API keys.")
            else:
                st.success("Cash data loaded.")
                
        with tab2:
            if krx_data is None:
                st.info("⏳ No derivatives data loaded. Click Refresh or configure API keys.")
            else:
                st.success("Derivatives data loaded.")

    # Section ③ — Domestic Retail Positioning
    with st.expander(f"③ Domestic Retail Positioning | {_freshness_badge('t-1')}"):
        kofia_data = _fetch_kofia_data()
        if kofia_data is None:
            st.info("⏳ No retail positioning data loaded. Click Refresh or configure API keys.")
        else:
            st.success("KOFIA data loaded.")
            
    # Section ④ — Outbound (Korea → Overseas)
    with st.expander(f"④ Outbound (Korea → Overseas) | {_freshness_badge('t-1')}"):
        seibro_data = _fetch_seibro_data()
        if seibro_data is None:
            st.info("⏳ No outbound data loaded. Click Refresh or configure API keys.")
        else:
            st.success("SEIBRO data loaded.")

    # Section ⑤ — ETF / Swap Hedging Channel
    with st.expander(f"⑤ ETF / Swap Hedging Channel | {_freshness_badge('same-day')}"):
        etf_data = _fetch_etf_swap_data()
        if etf_data is None:
            st.info("⏳ No ETF hedging data loaded. Click Refresh or configure API keys.")
        else:
            st.success("ETF hedging data loaded.")

    # Section ⑥ — Macro Context
    with st.expander(f"⑥ Macro Context | {_freshness_badge('monthly')}"):
        bok_data = _fetch_bok_data()
        if bok_data is None:
            st.info("⏳ No macro context data loaded. Click Refresh or configure API keys.")
        else:
            st.success("BOK data loaded.")
