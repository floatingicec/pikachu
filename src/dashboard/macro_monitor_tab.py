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
from src.data import dao
from src.risk.market_driver_engine import MarketDriverEngine

from src.dashboard.engines.macro_monitor_engine import MacroMonitorEngine

def render_macro_monitor_tab():
    st.markdown('<p class="pika-section">🌐 Macro Monitor</p>', unsafe_allow_html=True)
    
    tab1, tab2, tab3, tab4 = st.tabs(["Macro Data", "Regime Model", "FCI Model", "🧠 Market Driver Attribution"])
    
    with tab1:
        col1, col2 = st.columns([1, 1])
        
        with col1:
            st.subheader("🏦 Fed Funds Implied Policy Rate")
            with st.spinner("Fetching Fed Funds Futures..."):
                ff_df = MacroMonitorEngine.fetch_fed_funds_futures()
            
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
                inf_df = MacroMonitorEngine.fetch_inflation_metrics()
                
            if not inf_df.empty:
                # Format datetime index to string for nicer display
                display_df = inf_df.copy()
                display_df.index = display_df.index.strftime('%Y-%b')
                
                # Highlight columns using pandas styling
                def highlight_high_inflation(s):
                    return ['background-color: rgba(255, 0, 0, 0.2)' if type(v) in (float, int) and v > 3.0 else '' for v in s]
                    
                st.dataframe(
                    display_df.style.apply(highlight_high_inflation, subset=display_df.columns),
                    width='stretch',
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
        
        # Use regime model to find the actual current phase
        regime_df = MacroMonitorEngine.get_regime_probabilities(30)
        current_phase = regime_df['Dominant_Regime'].iloc[-1] if not regime_df.empty else "Slowdown"
        
        def highlight_current_phase(s):
            is_current = s.name == current_phase
            return ['background-color: rgba(255, 165, 0, 0.3); border: 2px solid orange' if is_current else '' for _ in s]

        st.dataframe(
            cycle_df.style.apply(highlight_current_phase, axis=0),
            width='stretch'
        )
        st.caption(f"Current Estimated Phase (from Regime Model): **{current_phase}**")

    with tab2:
        st.subheader("Markov Regime-Switching Model")
        regime_df = MacroMonitorEngine.get_regime_probabilities(365)
        
        # Plot probabilities
        fig = go.Figure()
        colors = {'Recovery': 'blue', 'Expansion': 'green', 'Slowdown': 'orange', 'Contraction': 'red'}
        for col in ['Recovery', 'Expansion', 'Slowdown', 'Contraction']:
            fig.add_trace(go.Scatter(
                x=regime_df.index, 
                y=regime_df[col], 
                mode='lines', 
                name=col, 
                line=dict(color=colors[col]), 
                stackgroup='one'
            ))
        
        fig.update_layout(
            title="Regime Probabilities (1Y Lookback)", 
            yaxis_title="Probability", 
            template="plotly_dark" if st.get_option("theme.base") == "dark" else "plotly_white"
        )
        st.plotly_chart(fig, use_container_width=True)
        
        st.write("Current Dominant Regime:", f"**{regime_df['Dominant_Regime'].iloc[-1]}**")

    with tab3:
        st.subheader("Global Financial Conditions Index (FCI)")
        fci_df = MacroMonitorEngine.get_fci_data(365)
        
        fig2 = go.Figure()
        fig2.add_trace(go.Scatter(
            x=fci_df.index, 
            y=fci_df['FCI'], 
            mode='lines', 
            name='FCI (Total)', 
            line=dict(color='white' if st.get_option("theme.base") == "dark" else 'black', width=3)
        ))
        
        # Add bar contributions
        for col in ['Short_Rates_Contrib', 'Long_Rates_Contrib', 'Credit_Contrib', 'Equity_Contrib', 'FX_Contrib']:
            fig2.add_trace(go.Bar(
                x=fci_df.index, 
                y=fci_df[col], 
                name=col
            ))
            
        fig2.update_layout(
            title="FCI and Component Contributions", 
            yaxis_title="Standard Deviations (Tight+ / Loose-)", 
            barmode='relative', 
            template="plotly_dark" if st.get_option("theme.base") == "dark" else "plotly_white"
        )
        st.plotly_chart(fig2, use_container_width=True)

    with tab4:
        st.subheader("🧠 Market Driver Attribution")
        st.markdown("Decompose daily asset movements into macroeconomic drivers using ElasticNet regression.")
        
        col1, col2 = st.columns([1, 1])
        with col1:
            target_asset = st.text_input("Target Asset Ticker (e.g., KRW Curncy, SPX Index)", value="KRW Curncy")
            window_size = st.number_input("Rolling Window (Days)", min_value=30, max_value=252, value=60, step=10)
        
        with col2:
            st.markdown("<br>", unsafe_allow_html=True)
            decompose_btn = st.button("Decompose Drivers", width='stretch', type="primary")
            
        if decompose_btn and target_asset:
            with st.spinner(f"Decomposing drivers for {target_asset}..."):
                try:
                    decomposition_df = MacroMonitorEngine.compute_market_drivers(target_asset, window_size)
                    
                    # Render Chart
                    fig3 = go.Figure()
                    
                    # Add trace for each component
                    for col in decomposition_df.columns:
                        fig3.add_trace(go.Bar(
                            x=decomposition_df.index,
                            y=decomposition_df[col] * 100,  # Convert to percentage
                            name=col
                        ))
                    
                    fig3.update_layout(
                        title=f"{target_asset} - Variance Decomposition (Rolling {window_size}d)",
                        yaxis_title="% Variance Explained",
                        xaxis_title="Date",
                        barmode="relative",
                        template="plotly_dark" if st.get_option("theme.base") == "dark" else "plotly_white",
                        hovermode="x unified",
                        height=500
                    )
                    
                    st.plotly_chart(fig3, use_container_width=True)
                    
                    # Display latest snapshot
                    st.write("### Latest Attribution Snapshot")
                    latest = decomposition_df.iloc[-1].sort_values(ascending=False) * 100
                    st.dataframe(latest.to_frame(name="% Attribution").style.format("{:.1f}%"), use_container_width=True)
                    
                except Exception as e:
                    st.error(f"Error during decomposition: {str(e)}")


