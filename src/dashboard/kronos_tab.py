# -*- coding: utf-8 -*-
"""
kronos_tab.py (Streamlit) — Multi-Engine AI Financial Forecast & Foundation Models
"""

import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import numpy as np
from datetime import date, timedelta

from src.data import dao
from src.dashboard.engines.chronos_bolt_engine import ChronosBoltEngine
from src.pricing.stats_forecast_engine import StatsForecastEngine


def render_kronos_tab():
    st.markdown("### 🤖 AI Time-Series & Foundation Model Forecasts")
    st.caption("Multi-engine probabilistic forecasting powered by Amazon Chronos-Bolt, Nixtla StatsForecast, and Kronos Foundation Models.")
    st.markdown("---")
    
    # UI controls
    col1, col2, col3 = st.columns(3)
    with col1:
        ticker = st.text_input("Ticker Symbol", value="EURUSD Curncy", help="Must match a table/ticker in your daily_data database")
        engine_type = st.selectbox(
            "Forecasting Engine",
            ["Amazon Chronos-Bolt (Fast Foundation Model)", "Nixtla StatsForecast (AutoARIMA/ETS)", "Kronos K-Lines (Deep Pattern Recognition)"],
            index=0
        )
        if "Chronos-Bolt" in engine_type:
            model_name = st.selectbox("Model Size", ["bolt-tiny (9M - Ultra Fast)", "bolt-mini (20M)", "bolt-small (46M - Balanced)", "bolt-base (205M)"], index=0)
            model_key = model_name.split()[0]
        elif "Nixtla" in engine_type:
            model_name = st.selectbox("Statistical Model", ["AutoARIMA", "AutoETS", "AutoTheta", "SeasonalNaive"], index=0)
            model_key = model_name
        else:
            model_name = st.selectbox("Kronos Model Size", ["mini", "small", "base"], index=1)
            model_key = model_name

    with col2:
        lookback = st.slider("Lookback Context (Days)", min_value=60, max_value=512, value=250, step=10, help="How much history to feed the AI.")
        predict_days = st.slider("Forecast Horizon (Days)", min_value=5, max_value=60, value=15, step=1, help="How far into the future to predict.")
    with col3:
        temperature = st.slider("Temperature / Variance", min_value=0.1, max_value=2.0, value=1.0, step=0.1, help="Higher = more variance in probabilistic sampling.")
        samples = st.slider("Monte Carlo Paths", min_value=1, max_value=10, value=3, step=1, help="Number of paths to sample.")

    if st.button("🚀 Generate AI Forecast", type="primary"):
        with st.spinner(f"Loading database history and running {engine_type} ({model_name})..."):
            try:
                from src.dashboard.utils import apply_plotly_theme
                
                result = dao.market.history(
                    symbols=(ticker,),
                    start=date.today() - timedelta(days=(lookback + 60) * 2),
                    end=date.today(),
                    fields=(
                        "open_price",
                        "high_price",
                        "low_price",
                        "close_price",
                    ),
                )
                for warning in result.warnings:
                    st.warning(warning.message)
                df = result.require_usable().rename(
                    columns={
                        "trade_date": "datetime",
                        "open_price": "open",
                        "high_price": "high",
                        "low_price": "low",
                        "close_price": "close",
                    }
                )
                df = df.sort_values("datetime", ascending=False).head(lookback + 60)
                        
                if df.empty:
                    st.warning(f"No historical data found for {ticker}")
                    return
                    
                df = df.sort_values('datetime').reset_index(drop=True)
                
                # Execute selected engine
                if "Chronos-Bolt" in engine_type:
                    engine = ChronosBoltEngine(model_size=model_key)
                    res = engine.forecast(df_prices=df, predict_days=predict_days, lookback_days=lookback)
                elif "Nixtla" in engine_type:
                    engine = StatsForecastEngine(model_name=model_key)
                    res = engine.forecast(df_prices=df, horizon=predict_days, lookback_days=lookback)
                else:
                    from src.dashboard.engines.kronos_engine import KronosEngine
                    kronos = KronosEngine(model_size=model_key, max_context=512)
                    res = kronos.forecast(
                        df_prices=df,
                        lookback_days=lookback,
                        predict_days=predict_days,
                        temperature=temperature,
                        samples=samples
                    )
                
                if not res or not res.get("success", False):
                    st.error(f"Forecast Error: {res.get('msg', 'Unknown error')}")
                    return
                    
                # Visualization
                hist_df = res['historical_df']
                pred_df = res['forecast_df']
                
                fig = go.Figure()
                visible_hist = hist_df.tail(60)
                
                fig.add_trace(go.Candlestick(
                    x=visible_hist.index,
                    open=visible_hist['open'],
                    high=visible_hist['high'],
                    low=visible_hist['low'],
                    close=visible_hist['close'],
                    name='Historical',
                    increasing_line_color='#26a69a',
                    decreasing_line_color='#ef5350'
                ))
                
                # Confidence cones
                if 'q10' in pred_df.columns and 'q90' in pred_df.columns:
                    fig.add_trace(go.Scatter(
                        x=list(pred_df.index) + list(pred_df.index)[::-1],
                        y=list(pred_df['q90']) + list(pred_df['q10'])[::-1],
                        fill='toself',
                        fillcolor='rgba(255, 159, 28, 0.12)',
                        line=dict(color='rgba(255, 159, 28, 0)'),
                        hoverinfo="skip",
                        name='90% Confidence Cone'
                    ))
                if 'q25' in pred_df.columns and 'q75' in pred_df.columns:
                    fig.add_trace(go.Scatter(
                        x=list(pred_df.index) + list(pred_df.index)[::-1],
                        y=list(pred_df['q75']) + list(pred_df['q25'])[::-1],
                        fill='toself',
                        fillcolor='rgba(255, 159, 28, 0.22)',
                        line=dict(color='rgba(255, 159, 28, 0)'),
                        hoverinfo="skip",
                        name='50% Confidence Cone'
                    ))
                elif 'high' in pred_df.columns and 'low' in pred_df.columns:
                    fig.add_trace(go.Scatter(
                        x=list(pred_df.index) + list(pred_df.index)[::-1],
                        y=list(pred_df['high']) + list(pred_df['low'])[::-1],
                        fill='toself',
                        fillcolor='rgba(255, 159, 28, 0.15)',
                        line=dict(color='rgba(255,255,255,0)'),
                        hoverinfo="skip",
                        name='Projected Range'
                    ))
                
                conn_x = [visible_hist.index[-1], pred_df.index[0]]
                conn_y = [visible_hist['close'].iloc[-1], pred_df['close'].iloc[0]]
                fig.add_trace(go.Scatter(
                    x=conn_x, y=conn_y, mode='lines', 
                    line=dict(color='#ff9f1c', width=3, dash='dashdot'), 
                    showlegend=False
                ))

                fig.add_trace(go.Scatter(
                    x=pred_df.index, y=pred_df['close'],
                    mode='lines+markers', name=f'{model_name} Forecast',
                    line=dict(color='#ff9f1c', width=3, dash='dashdot'),
                    marker=dict(size=6, color='#ff9f1c')
                ))

                apply_plotly_theme(fig)
                fig.update_layout(
                    title=dict(
                        text=f"<b>{ticker}</b> — {predict_days} Day Forecast ({model_name})",
                        font=dict(size=18)
                    ),
                    yaxis_title="Price",
                    xaxis_title="Date",
                    height=600,
                    hovermode="x unified",
                    xaxis_rangeslider_visible=False,
                    legend=dict(
                        orientation="h",
                        yanchor="bottom",
                        y=1.02,
                        xanchor="right",
                        x=1
                    ),
                    margin=dict(l=40, r=40, t=80, b=40)
                )
                
                st.plotly_chart(fig, use_container_width=True)
                
                # Metrics
                ret = (res['forecast_target'] - res['last_price']) / res['last_price'] * 100
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Last Spot Price", f"{res['last_price']:.4f}")
                m2.metric("Target Price", f"{res['forecast_target']:.4f}", f"{ret:+.2f}%")
                
                expected_high = pred_df['high'].max() if 'high' in pred_df.columns else pred_df['close'].max()
                expected_low = pred_df['low'].min() if 'low' in pred_df.columns else pred_df['close'].min()
                m3.metric("Projected Peak", f"{expected_high:.4f}", f"{(expected_high-res['last_price'])/res['last_price']*100:+.2f}%")
                m4.metric("Projected Trough", f"{expected_low:.4f}", f"{(expected_low-res['last_price'])/res['last_price']*100:+.2f}%")
                
                with st.expander("Show Raw Forecast Data"):
                    st.dataframe(pred_df.style.format("{:.4f}"))

            except Exception as e:
                st.error(f"Error executing forecast: {e}")

