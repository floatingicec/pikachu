"""
Streamlit dashboard tab for CTA Positioning and Trend-Following Analytics.
"""

import pandas as pd
import numpy as np
import streamlit as st
import plotly.graph_objects as go
import plotly.express as px

from src.risk.cta_momentum_engine import get_cta_positioning, CTA_UNIVERSE, fetch_cta_prices, calculate_cta_signals
from src.dashboard.widgets.regime_badge import render_regime_badge

def render_cta_analysis_tab() -> None:
    """Render the CTA Positioning & Trend Analytics tab."""
    render_regime_badge()
    st.title("📐 CTA Positioning & Trend Analytics")
    st.caption(
        "Proxy of systemic trend-following (CTA) positioning, sizing, and expected 2-week flows. "
        "Replicated using a multi-horizon EWMA signal engine [1M/3M/6M/12M] from SQL daily prices."
    )
    
    # Sidebar or page control for parameters
    col_c1, col_c2 = st.columns([2, 1])
    with col_c1:
        target_vol = st.slider("Target Volatility (Annualized)", min_value=0.05, max_value=0.30, value=0.15, step=0.01)
    with col_c2:
        refresh = st.button("🔄 Refresh Data", key="cta_refresh_btn", type="secondary")
        if refresh:
            st.cache_data.clear()
            st.rerun()

    # Load positioning data
    with st.spinner("Calculating CTA positioning from SQL daily prices..."):
        df = get_cta_positioning(target_vol=target_vol)
        
    if df.empty:
        st.warning("No price data available in SQL database for CTA symbols.")
        return

    # Overview Cards
    longs = df[df["Signal(t)"] > 0.1]
    shorts = df[df["Signal(t)"] < -0.1]
    neutrals = df[df["Signal(t)"].abs() <= 0.1]
    
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Long Positioning", f"{len(longs)} Assets", delta=f"{len(longs)/len(df)*100:.1f}%")
    col2.metric("Short Positioning", f"{len(shorts)} Assets", delta=f"-{len(shorts)/len(df)*100:.1f}%", delta_color="inverse")
    col3.metric("Neutral/Stalled", f"{len(neutrals)} Assets")
    avg_conv = df["Signal(t)"].abs().mean()
    col4.metric("Avg Trend Conviction", f"{avg_conv:.2f}", help="Mean absolute signal strength (0 to 1)")

    # High Conviction vs Contrarian Trades (UBS categories)
    st.subheader("💡 Replicated Trade Setups")
    
    # Going with the momentum: signal and expected flow same sign
    m_longs = df[(df["Signal(t)"] > 0.1) & (df["Expected Flow % ADV"] > 0.05)]
    m_shorts = df[(df["Signal(t)"] < -0.1) & (df["Expected Flow % ADV"] < -0.05)]
    momentum_trades = pd.concat([m_longs, m_shorts])
    
    # Contrarian: signal and expected flow opposite signs (turning points/unwinding)
    c_longs = df[(df["Signal(t)"] > 0.2) & (df["Expected Flow % ADV"] < -0.1)]
    c_shorts = df[(df["Signal(t)"] < -0.2) & (df["Expected Flow % ADV"] > 0.1)]
    contrarian_trades = pd.concat([c_longs, c_shorts])
    
    col_t1, col_t2 = st.columns(2)
    with col_t1:
        st.success("🔥 Going with Momentum (Adding/Building)")
        if not momentum_trades.empty:
            for _, row in momentum_trades.iterrows():
                direction = "Long" if row["Signal(t)"] > 0 else "Short"
                action = "Buying" if row["Expected Flow % ADV"] > 0 else "Selling"
                st.markdown(f"**{row['Symbol']}** ({row['Asset Class']}): Currently **{direction}** and CTA is expected to keep **{action}** ({row['Expected Flow % ADV']:.2f}% ADV)")
        else:
            st.info("No high-conviction momentum additions expected.")
            
    with col_t2:
        st.warning("⚠️ Turning Points / Contrarian (Unwinding/Reversing)")
        if not contrarian_trades.empty:
            for _, row in contrarian_trades.iterrows():
                direction = "Long" if row["Signal(t)"] > 0 else "Short"
                action = "Selling/Trimming" if row["Expected Flow % ADV"] < 0 else "Covering/Buying"
                st.markdown(f"**{row['Symbol']}** ({row['Asset Class']}): Extended **{direction}** but CTA expected to start **{action}** ({row['Expected Flow % ADV']:.2f}% ADV)")
        else:
            st.info("No contrarian reversal flows expected.")

    st.divider()

    # Core Positioning Table
    st.subheader("📊 Replicated Positioning & Flow Matrix")
    
    # Style styling for signals
    def color_signal(val):
        color = 'red' if val < -0.1 else 'green' if val > 0.1 else 'grey'
        return f'color: {color}'
        
    df_disp = df.copy()
    # Format percentages and floats
    df_styled = df_disp.style.format({
        "Price": "{:,.4f}",
        "Signal(t)": "{:.2f}",
        "Signal(t-2w)": "{:.2f}",
        "Exp Signal(t+2w)": "{:.2f}",
        "Realized Vol": "{:.2%}",
        "Position": "{:.2f}",
        "Position % ADV": "{:+.2f}%",
        "Expected Flow % ADV": "{:+.2f}%"
    }).map(color_signal, subset=["Signal(t)", "Signal(t-2w)", "Exp Signal(t+2w)"])
    
    st.dataframe(df_styled, use_container_width=True, hide_index=True)

    # Position vs. Flow Chart
    st.subheader("📈 Current Positions & 2-Week Expected Flows")
    
    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=df["Symbol"],
        y=df["Position % ADV"],
        name="Position (% ADV)",
        marker_color=["rgba(46, 204, 113, 0.7)" if p > 0 else "rgba(231, 76, 60, 0.7)" for p in df["Position % ADV"]],
        yaxis="y"
    ))
    fig.add_trace(go.Scatter(
        x=df["Symbol"],
        y=df["Expected Flow % ADV"],
        name="Expected Flow (% ADV)",
        mode="markers+lines",
        marker=dict(size=10, color="orange"),
        line=dict(color="orange", width=1.5, dash="dash"),
        yaxis="y2"
    ))
    
    fig.update_layout(
        title="Estimated Positioning vs. Expected 2-Week Net Flows (% ADV)",
        height=450,
        template="plotly_white",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        yaxis=dict(title="Current Position (% ADV)"),
        yaxis2=dict(title="Expected Flow (% ADV)", overlaying="y", side="right", showgrid=False)
    )
    st.plotly_chart(fig, use_container_width=True)

    # Asset Class Drill-down
    st.subheader("🔍 Asset Class Details")
    ac_tabs = st.tabs(list(CTA_UNIVERSE.keys()))
    
    for i, ac in enumerate(CTA_UNIVERSE.keys()):
        with ac_tabs[i]:
            df_ac = df[df["Asset Class"] == ac]
            if df_ac.empty:
                st.info(f"No pricing data for {ac} in the database.")
                continue
                
            col_chart, col_stats = st.columns([2, 1])
            with col_chart:
                fig_ac = px.bar(
                    df_ac, x="Symbol", y="Signal(t)",
                    color="Signal(t)", color_continuous_scale="RdYlGn",
                    range_color=[-1, 1], title=f"{ac} Signal Strengths"
                )
                fig_ac.update_layout(template="plotly_white", height=300)
                st.plotly_chart(fig_ac, use_container_width=True)
                
            with col_stats:
                st.write(f"**{ac} Summary**")
                st.write(f"Total Assets: **{len(df_ac)}**")
                st.write(f"Average Signal: **{df_ac['Signal(t)'].mean():.2f}**")
                st.write(f"Max Position % ADV: **{df_ac['Position % ADV'].abs().max():.2f}%**")
