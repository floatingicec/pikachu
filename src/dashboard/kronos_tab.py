import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import numpy as np
from datetime import date, timedelta

from src.data import dao

def render_kronos_tab():
    st.markdown("### 🤖 Kronos AI Financial Forecast")
    st.caption("Foundation Model for the Language of Financial Markets (K-Lines). Predicts future price paths based on deep learning pattern recognition across 45+ global exchanges.")
    st.markdown("---")
    
    # UI controls
    col1, col2, col3 = st.columns(3)
    with col1:
        ticker = st.text_input("Ticker Symbol", value="EURUSD Curncy", help="Must match a table/ticker in your daily_data database")
        model_size = st.selectbox("Model Size", ["mini", "small", "base"], index=1, help="'small' is standard. 'base' is smarter but uses more memory.")
    with col2:
        lookback = st.slider("Lookback Context (Days)", min_value=100, max_value=512, value=400, step=10, help="How much history to feed the AI.")
        predict_days = st.slider("Forecast Horizon (Days)", min_value=5, max_value=60, value=10, step=1, help="How far into the future to predict.")
    with col3:
        temperature = st.slider("Temperature (Variance)", min_value=0.1, max_value=2.0, value=1.0, step=0.1, help="Higher = more creative/random paths.")
        samples = st.slider("Monte Carlo Paths", min_value=1, max_value=10, value=3, step=1, help="Number of paths to average together.")

    if st.button("🚀 Generate AI Forecast", type="primary"):
        with st.spinner(f"Loading database history and running Kronos-{model_size} (this may take a moment on CPU)..."):
            try:
                from src.dashboard.utils import apply_plotly_theme
                from src.dashboard.engines.kronos_engine import KronosEngine
                
                result = dao.market.history(
                    symbols=(ticker,),
                    start=date.today() - timedelta(days=(lookback + 50) * 2),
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
                df = df.sort_values("datetime", ascending=False).head(lookback + 50)
                        
                if df.empty:
                    st.warning(f"No historical data found for {ticker}")
                    return
                    
                # Sort ascending for chronological order
                df = df.sort_values('datetime').reset_index(drop=True)
                
                # Execute AI Forecast
                kronos = KronosEngine(model_size=model_size, max_context=512)
                res = kronos.forecast(
                    df_prices=df,
                    lookback_days=lookback,
                    predict_days=predict_days,
                    temperature=temperature,
                    samples=samples
                )
                
                if not res.get("success", False):
                    st.error(f"Forecast Error: {res.get('msg')}")
                    return
                    
                # Visualization
                hist_df = res['historical_df']
                pred_df = res['forecast_df']
                
                fig = go.Figure()
                
                # Plot OHLC candles for history instead of just a line
                # Sample the last 60 days of history for better visibility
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
                
                # Forecast Close Line (keep as dashed line to distinguish from actuals)
                fig.add_trace(go.Scatter(
                    x=pred_df.index, y=pred_df['close'],
                    mode='lines+markers', name='Kronos AI Forecast',
                    line=dict(color='#ff9f1c', width=3, dash='dashdot'),
                    marker=dict(size=6, color='#ff9f1c')
                ))
                
                # Connection segment for seamless plotting
                conn_x = [visible_hist.index[-1], pred_df.index[0]]
                conn_y = [visible_hist['close'].iloc[-1], pred_df['close'].iloc[0]]
                fig.add_trace(go.Scatter(
                    x=conn_x, y=conn_y, mode='lines', 
                    line=dict(color='#ff9f1c', width=3, dash='dashdot'), 
                    showlegend=False
                ))

                # Add a shaded confidence/range band based on predicted Highs/Lows
                fig.add_trace(go.Scatter(
                    x=list(pred_df.index) + list(pred_df.index)[::-1],
                    y=list(pred_df['high']) + list(pred_df['low'])[::-1],
                    fill='toself',
                    fillcolor='rgba(255, 159, 28, 0.15)',
                    line=dict(color='rgba(255,255,255,0)'),
                    hoverinfo="skip",
                    name='Projected Range'
                ))

                apply_plotly_theme(fig)
                fig.update_layout(
                    title=dict(
                        text=f"<b>{ticker}</b> - {predict_days} Day Forecast using Kronos-{model_size}",
                        font=dict(size=20)
                    ),
                    yaxis_title="Price",
                    xaxis_title="Date",
                    height=600, # Taller chart for better candlestick visibility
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
                
                st.plotly_chart(fig, width='stretch')
                
                # Metrics Output
                ret = (res['forecast_target'] - res['last_price']) / res['last_price'] * 100
                
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Last Spot Price", f"{res['last_price']:.4f}")
                m2.metric("Target Price", f"{res['forecast_target']:.4f}", f"{ret:+.2f}%")
                
                # Convert volatility/range to approximate risk
                expected_high = pred_df['high'].max()
                expected_low = pred_df['low'].min()
                m3.metric("Projected Peak", f"{expected_high:.4f}", f"{(expected_high-res['last_price'])/res['last_price']*100:+.2f}%")
                m4.metric("Projected Trough", f"{expected_low:.4f}", f"{(expected_low-res['last_price'])/res['last_price']*100:+.2f}%")
                
                with st.expander("Show Raw Forecast Data"):
                    st.dataframe(pred_df.style.format("{:.4f}"))

            except Exception as e:
                st.error(f"Error executing forecast: {e}")
