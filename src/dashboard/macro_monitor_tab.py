# -*- coding: utf-8 -*-
"""
Macro Monitor Board
Tracks Fed policy expectations, inflation metrics, and business cycle.
"""

import streamlit as st
import pandas as pd
import numpy as np
import datetime as _dt
import plotly.graph_objects as go
import src.core.api_bloomberg as bw

def fetch_fed_funds_futures():
    """Fetch Fed Funds Futures implied policy rates."""
    # FF1 Comdty through FF12 Comdty
    tickers = [f"FF{i} Comdty" for i in range(1, 13)]
    
    # 100 - Price = Implied Rate for Fed Funds
    df = bw.bdp(tickers, ["PX_LAST"])
    if df is not None and not df.empty:
        df["Implied Rate"] = 100 - df["PX_LAST"]
        df["Contract"] = df.index
        # Try to parse contract month/year if possible, or just keep ticker
        return df[["Contract", "Implied Rate", "PX_LAST"]]
    return pd.DataFrame()

def fetch_inflation_metrics():
    """Fetch US CPI and Wage Growth metrics."""
    # USCPI YoY Index, USURTOT Index, etc.
    tickers = [
        "USCPI YoY Index",    # US CPI YoY
        "USCPCore YoY Index", # US Core CPI YoY
        "AHE YOY% Index",     # Average Hourly Earnings YoY
        "ECCPEYOY Index",     # Eurozone CPI YoY
    ]
    df = bw.bdh(tickers, ["PX_LAST"], 
                _dt.datetime.now() - _dt.timedelta(days=730), 
                _dt.datetime.now())
    if df is not None and not df.empty:
        # Resample to monthly end to align prints
        df = df.resample('M').last().dropna(how='all')
        return df.tail(12).sort_index(ascending=False) # Last 12 months
    return pd.DataFrame()

def render_macro_monitor_tab():
    st.markdown('<p class="pika-section">🌐 Macro Monitor</p>', unsafe_allow_html=True)
    
    col1, col2 = st.columns([1, 1])
    
    with col1:
        st.subheader("🏦 Fed Funds Implied Policy Rate")
        with st.spinner("Fetching Fed Funds Futures..."):
            ff_df = fetch_fed_funds_futures()
        
        if not ff_df.empty:
            # Chart
            fig = go.Figure()
            fig.add_trace(go.Scatter(
                x=[f"Month {i}" for i in range(1, len(ff_df)+1)], 
                y=ff_df["Implied Rate"],
                mode='lines+markers',
                name='Implied Rate',
                line=dict(color='royalblue', width=3),
                marker=dict(size=8)
            ))
            fig.update_layout(
                title="Fed Funds Futures Curve",
                yaxis_title="Implied Rate (%)",
                xaxis_title="Contract Horizon",
                template="plotly_dark" if st.get_option("theme.base") == "dark" else "plotly_white",
                height=350,
                margin=dict(l=0, r=0, t=40, b=0)
            )
            st.plotly_chart(fig, use_container_width=True)
            
            st.dataframe(ff_df, use_container_width=True)
        else:
            st.info("Fed Funds data unavailable.")
            
    with col2:
        st.subheader("📈 Inflation & Wage Monitor")
        with st.spinner("Fetching CPI Data..."):
            inf_df = fetch_inflation_metrics()
            
        if not inf_df.empty:
            # Format datetime index to string for nicer display
            display_df = inf_df.copy()
            display_df.index = display_df.index.strftime('%Y-%b')
            
            # Highlight columns using pandas styling
            def highlight_high_inflation(s):
                return ['background-color: rgba(255, 0, 0, 0.2)' if type(v) in (float, int) and v > 3.0 else '' for v in s]
                
            st.dataframe(
                display_df.style.apply(highlight_high_inflation, subset=display_df.columns),
                use_container_width=True,
                height=400
            )
        else:
            st.info("Inflation data unavailable.")

    st.markdown("---")
    st.subheader("🔄 Business Cycle Tracker")
    
    # Business cycle static table mimicking the image
    cycle_data = {
        "Business Cycle": ["Growth", "Inflation", "Capacity Utilization", "Liquidity", "Valuations", "Risk Aversion", "Policy"],
        "Recovery": ["Low but Improving", "Low", "Low", "Improving", "Cheap", "High", "Fiscal and Monetary Easing"],
        "Expansion": ["Accelerating", "Medium", "Rising", "Abundant", "Moderate", "Low", "Easy"],
        "Slowdown": ["High but Slowing", "Elevated", "High", "Abundant", "Rich", "Medium", "Tightening Commences"],
        "Contraction": ["Low and Falling", "Low", "Falling", "Scarce", "Falling", "High", "Tight But Calls For Easing"]
    }
    
    cycle_df = pd.DataFrame(cycle_data).set_index("Business Cycle")
    
    # Highlight the current phase (Mock logic: assume Slowdown for now)
    current_phase = "Slowdown"
    
    def highlight_current_phase(s):
        is_current = s.name == current_phase
        return ['background-color: rgba(255, 165, 0, 0.3); border: 2px solid orange' if is_current else '' for _ in s]

    st.dataframe(
        cycle_df.style.apply(highlight_current_phase, axis=0),
        use_container_width=True
    )
    st.caption(f"Current Estimated Phase: **{current_phase}**")
