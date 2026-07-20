# -*- coding: utf-8 -*-
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import numpy as np
from datetime import datetime

from src.backtest.event_study_engine import EventStudyEngine
from src.dashboard.utils import apply_plotly_theme

def render_event_study_tab():
    st.title("🎯 World-Class Multi-Asset Trade P&L Vector Analyzer")
    st.markdown("Quantify complete realized Spot + Carry/Roll P&L vectors across asset classes following historical events.")
    st.markdown("---")

    # Inputs layout
    col1, col2, col3 = st.columns(3)
    
    with col1:
        asset_class = st.selectbox(
            "Asset Class",
            ["FX", "Commodities", "Equities"],
            index=0,
            key="ev_ac"
        )
        
        # Dynamic ticker options
        if asset_class == "FX":
            ticker_options = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "NZDUSD", "USDSGD", "USDKRW"]
            default_ticker_idx = 2  # USDJPY
        elif asset_class == "Commodities":
            ticker_options = ["GOLD", "SILVER", "COPPER", "ALUMINUM", "CO2"]
            default_ticker_idx = 0  # GOLD
        else:
            ticker_options = ["SPX", "NASDAQ", "HSI", "KOSPI"]
            default_ticker_idx = 0  # SPX
            
        ticker = st.selectbox(
            f"Select {asset_class} Ticker",
            ticker_options,
            index=default_ticker_idx,
            key="ev_ticker"
        )

    with col2:
        direction = st.radio(
            "Direction",
            ["Long", "Short"],
            horizontal=True,
            key="ev_dir"
        )
        holding_months = st.slider(
            "Holding Horizon (Months)",
            1, 6, 3,
            key="ev_horizon"
        )

    with col3:
        event_type = st.selectbox(
            "Trigger Event Type",
            ["Central Bank Rate Changes", "Macro Surprise Peak (>1.5)", "Custom Event Dates"],
            index=0,
            key="ev_type"
        )
        roll_time_cut = st.selectbox(
            "Daily Roll pricing Cut",
            ["9am_london", "4pm_london", "5pm_ny"],
            index=2,
            key="ev_cut",
            help="Daily Tom-Next roll points fluctuate based on intraday liquidity cuts."
        )

    # Predefined events dates setup
    if event_type == "Central Bank Rate Changes":
        trigger_dates = [
            "2022-03-16", "2022-05-04", "2022-06-15", "2022-07-27", 
            "2022-09-21", "2022-11-02", "2022-12-14", "2023-02-01", 
            "2023-03-22", "2023-05-03", "2023-07-26"
        ]
        st.info(f"Loaded {len(trigger_dates)} major policy rate change dates (Fed rate hikes cycle 2022-2023).")
    elif event_type == "Macro Surprise Peak (>1.5)":
        trigger_dates = [
            "2021-02-15", "2021-06-18", "2022-04-12", "2023-01-27",
            "2023-07-14", "2024-01-19", "2024-05-10"
        ]
        st.info(f"Loaded {len(trigger_dates)} periods where the Macro Surprise z-score crossed > 1.5.")
    else:
        custom_input = st.text_area(
            "Enter Custom Dates (YYYY-MM-DD, comma separated)",
            value="2022-06-15, 2023-05-03, 2024-01-19",
            key="ev_custom_dates"
        )
        trigger_dates = [d.strip() for d in custom_input.split(",") if d.strip()]

    # Run analysis
    if st.button("🚀 Run Vector Backtest", type="primary", use_container_width=True):
        with st.spinner("Reconstructing daily spot rates and carry roll vectors..."):
            engine = EventStudyEngine()
            res = engine.run_event_study(
                asset_class=asset_class,
                ticker=ticker,
                trigger_dates=trigger_dates,
                direction=direction.lower(),
                holding_months=holding_months,
                roll_time_cut=roll_time_cut
            )

            if not res.get("success", False):
                st.error(res.get("msg", "Backtest failed."))
                return

            summary = res["summary"]
            results_df = res["results_df"]
            avg_path = res["avg_path"]
            std_path = res["std_path"]
            drawdown_path = res["drawdown_path"]

            # 1. Advanced Metrics Dashboard
            st.markdown("### 📊 Performance & Risk Metrics")
            stat_cols = st.columns(5)
            with stat_cols[0]:
                st.metric("Total Trades", f"{summary['Total Trades']}")
                st.metric("Win Rate", f"{summary['Hit Rate (%)']}%")
            with stat_cols[1]:
                st.metric("Avg P&L (bps)", f"{summary['Average Return (bps)']} bps")
                st.metric("Sharpe Ratio", f"{summary['Sharpe Ratio']}")
            with stat_cols[2]:
                st.metric("Profit Factor", f"{summary['Profit Factor']}")
                st.metric("Sortino Ratio", f"{summary['Sortino Ratio']}")
            with stat_cols[3]:
                # Custom VaR and CVaR calculated from your existing s_data_analysis class
                st.metric("VaR (95%, bps)", f"{summary['Historical VaR (95%, bps)']} bps", help="Computed via s_data_analysis.var_historical")
                st.metric("CVaR (95%, bps)", f"{summary['CVaR (95%, bps)']} bps", help="Computed via s_data_analysis.cvar")
            with stat_cols[4]:
                st.metric("Max Profit (bps)", f"{summary['Max Return (bps)']} bps")
                st.metric("Time Under Water", f"{summary['Time Under Water (%)']}%", help="Percentage of horizon spent in drawdown")

            st.markdown("---")

            # 2. Return Path & Underwater Drawdown Visualizations
            st.markdown("### 📈 Cumulative Return Path Profile (Bps)")
            chart_tab1, chart_tab2 = st.tabs(["Mean Return Path", "Underwater Drawdowns"])
            
            x_days = list(range(len(avg_path)))
            
            with chart_tab1:
                fig1 = go.Figure()
                y_upper = [avg_path[i] + std_path[i] for i in range(len(avg_path))]
                y_lower = [avg_path[i] - std_path[i] for i in range(len(avg_path))]
                
                # Standard deviation shading
                fig1.add_trace(go.Scatter(
                    x=x_days + x_days[::-1],
                    y=y_upper + y_lower[::-1],
                    fill='toself',
                    fillcolor='rgba(0, 210, 255, 0.1)',
                    line=dict(color='rgba(255,255,255,0)'),
                    hoverinfo="skip",
                    name='1 Standard Deviation'
                ))
                # Mean path
                fig1.add_trace(go.Scatter(
                    x=x_days,
                    y=avg_path,
                    mode='lines',
                    line=dict(color='#00d2ff', width=3),
                    name='Mean Return Path'
                ))
                apply_plotly_theme(fig1)
                fig1.update_layout(
                    xaxis_title="Trading Days from Event Trigger",
                    yaxis_title="Total Return (Spot + Roll, bps)",
                    height=350
                )
                st.plotly_chart(fig1, use_container_width=True)

            with chart_tab2:
                fig2 = go.Figure()
                fig2.add_trace(go.Scatter(
                    x=x_days,
                    y=drawdown_path,
                    fill='tozeroy',
                    fillcolor='rgba(255, 50, 50, 0.15)',
                    line=dict(color='#ff3232', width=2),
                    name='Drawdown'
                ))
                apply_plotly_theme(fig2)
                fig2.update_layout(
                    xaxis_title="Trading Days from Event Trigger",
                    yaxis_title="Drawdown from Peak (bps)",
                    height=350
                )
                st.plotly_chart(fig2, use_container_width=True)

            st.markdown("---")

            # 3. Individual Trade Inspector
            st.markdown("### 🔍 Specific Trade Vector Inspector")
            trade_names = [f"Trade #{i+1} (Entry: {row['Entry Date']})" for i, row in results_df.iterrows()]
            selected_trade_idx = st.selectbox(
                "Select a specific simulated trade to inspect daily vector components:",
                range(len(trade_names)),
                format_func=lambda x: trade_names[x]
            )
            
            selected_row = results_df.iloc[selected_trade_idx]
            trade_vector = selected_row["P&L Path"]
            
            # Reconstruct components for the specific trade
            spot_pct = float(selected_row["Spot Return (%)"])
            roll_bps = float(selected_row["Roll Return (bps)"])
            total_bps = float(selected_row["Total Return (bps)"])
            
            # Daily linear scale of roll points for component chart
            step_roll = roll_bps / len(trade_vector)
            roll_comp_path = [step_roll * idx for idx in range(len(trade_vector))]
            spot_comp_path = [trade_vector[idx] - roll_comp_path[idx] for idx in range(len(trade_vector))]
            
            fig3 = go.Figure()
            # Total Path
            fig3.add_trace(go.Scatter(
                x=list(range(len(trade_vector))),
                y=trade_vector,
                mode='lines',
                line=dict(color='#00ffcc', width=3),
                name='Total P&L (Spot + Carry)'
            ))
            # Spot component
            fig3.add_trace(go.Scatter(
                x=list(range(len(trade_vector))),
                y=spot_comp_path,
                mode='lines',
                line=dict(color='#00d2ff', width=1.5, dash='dash'),
                name='Spot P&L component'
            ))
            # Roll component
            fig3.add_trace(go.Scatter(
                x=list(range(len(trade_vector))),
                y=roll_comp_path,
                mode='lines',
                line=dict(color='#ffaa00', width=1.5, dash='dot'),
                name='Roll/Carry component'
            ))
            apply_plotly_theme(fig3)
            fig3.update_layout(
                xaxis_title="Trading Days",
                yaxis_title="Accrued P&L (bps)",
                height=350
            )
            st.plotly_chart(fig3, use_container_width=True)

            st.markdown("---")

            # 4. Detailed Trades Blotter
            st.markdown("### 📋 Simulated Trades blotter")
            st.dataframe(
                results_df.drop(columns=["P&L Path"]).style.format({
                    "Entry Spot": "{:.4f}",
                    "Exit Spot": "{:.4f}",
                    "Spot Return (%)": "{:+.2f}%",
                    "Roll Return (bps)": "{:+.1f} bps",
                    "Total Return (bps)": "{:+.1f} bps"
                }),
                use_container_width=True,
                hide_index=True
            )
