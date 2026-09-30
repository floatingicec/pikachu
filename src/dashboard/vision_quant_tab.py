# -*- coding: utf-8 -*-
"""
Streamlit Dashboard Tab: Vision Quant
Multi-factor scorer combining Vision (pattern win rate), Fundamental (P/E & ROE), and Technical (MA, RSI, MACD).
"""

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from datetime import datetime, date, timezone
import datetime as dt
import uuid
from loguru import logger

from src.data import dao
from src.data.access.requests import SignalPublishRequest

# Import the scorer functions
try:
    from src.vision_quant.scorer import compute_scorecard, compute_vision_score, compute_fundamental_score, compute_technical_score
    HAS_VISION_QUANT = True
except ImportError as e:
    HAS_VISION_QUANT = False
    VISION_QUANT_ERROR = str(e)


def render_vision_quant_tab():
    st.markdown("### 📸 Vision Quant - Multi-Factor Scorer")
    st.caption("Combines Pattern Recognition (Vision), Value/Profitability (Fundamental), and Trend/Momentum (Technical) into a composite institutional scorecard.")
    st.markdown("---")

    if not HAS_VISION_QUANT:
        st.error(f"⚠️ Vision Quant module failed to load: {VISION_QUANT_ERROR}")
        return

    tab1, tab2 = st.tabs(["🎯 Single Asset Scorer", "📋 Batch Universe Scanner"])

    with tab1:
        st.markdown("#### Analyze Single Instrument")
        col1, col2, col3 = st.columns([1, 1, 1])
        
        with col1:
            symbol = st.text_input("Ticker Symbol", value="AAPL", help="e.g. AAPL, MSFT, or EURUSD Curncy (Bloomberg)")
            date_input = st.date_input("Analysis Date", value=date.today())
            
        with col2:
            win_rate = st.slider("Pattern Win Rate (%)", min_value=0.0, max_value=100.0, value=55.0, step=0.5,
                                 help="Historical win rate of similar candlestick patterns (manual input or search result)")
            
        with col3:
            st.write("")
            st.write("")
            run_score = st.button("▶ Run Scorecard", type="primary", width='stretch')

        if run_score:
            with st.spinner(f"Computing scorecard for {symbol}..."):
                try:
                    res = compute_scorecard(
                        symbol=symbol,
                        win_rate=win_rate,
                        date_str=date_input.strftime("%Y-%m-%d")
                    )
                    # Layout scorecard results
                    total_score = res["total_score"]
                    action = res["action"]
                    
                    logger.info(f"Successfully computed scorecard for {symbol} (Action: {action}, Score: {total_score})")
                    
                    # Action Color styling
                    color = "#26a69a" if action == "BUY" else ("#ff9f1c" if action == "WAIT" else "#ef5350")
                    
                    # Summary metrics
                    m1, m2, m3, m4 = st.columns(4)
                    with m1:
                        st.metric("Total Score", f"{total_score} / 10")
                    with m2:
                        st.markdown(f"**Recommended Action:** <span style='color:{color}; font-size:24px; font-weight:bold;'>{action}</span>", unsafe_allow_html=True)
                    with m3:
                        st.metric("Vision Score", f"{res['vision']['score']} / 3", help=f"Win Rate: {res['vision']['win_rate']}% ({res['vision']['label']})")
                    with m4:
                        st.metric("Fundamental Score", f"{res['fundamental']['score']} / 4", help=f"P/E: {res['fundamental']['pe']}, ROE: {res['fundamental']['roe']}%")

                    # Draw gauge
                    fig = go.Figure(go.Indicator(
                        mode="gauge+number",
                        value=total_score,
                        domain={'x': [0, 1], 'y': [0, 1]},
                        title={'text': "Composite V-F-Q Score", 'font': {'size': 20}},
                        gauge={
                            'axis': {'range': [0, 10], 'tickwidth': 1, 'tickcolor': "darkblue"},
                            'bar': {'color': color},
                            'bgcolor': "white",
                            'borderwidth': 2,
                            'bordercolor': "gray",
                            'steps': [
                                {'range': [0, 5], 'color': '#ffcdd2'},
                                {'range': [5, 7], 'color': '#ffe0b2'},
                                {'range': [7, 10], 'color': '#c8e6c9'}
                            ],
                            'threshold': {
                                'line': {'color': "red", 'width': 4},
                                'thickness': 0.75,
                                'value': 7
                            }
                        }
                    ))
                    fig.update_layout(height=280, margin=dict(t=30, b=10, l=10, r=10))
                    st.plotly_chart(fig, use_container_width=True)

                    # Breakdown Details Table
                    st.markdown("#### Detail Breakdown")
                    
                    breakdown_data = [
                        {
                            "Dimension": "Vision (V)",
                            "Score": f"{res['vision']['score']} / 3.0",
                            "Metric / Signal Details": f"Candlestick Win Rate: {res['vision']['win_rate']}% | Classification: {res['vision']['label']}"
                        },
                        {
                            "Dimension": "Fundamental (F)",
                            "Score": f"{res['fundamental']['score']} / 4.0",
                            "Metric / Signal Details": f"Trailing/Forward P/E: {res['fundamental']['pe'] or 'N/A'} | ROE: {res['fundamental']['roe'] or 'N/A'}%"
                        },
                        {
                            "Dimension": "Technical (Q)",
                            "Score": f"{res['technical']['score']} / 3.0",
                            "Metric / Signal Details": f"MA60 Signal: {res['technical']['ma60_signal']} | RSI (14): {res['technical']['rsi']} | MACD Hist: {res['technical']['macd_hist']}"
                        }
                    ]
                    st.table(pd.DataFrame(breakdown_data))
                    
                    # Option to push to Signal Radar DB
                    st.markdown("---")
                    col_p1, col_p2 = st.columns([2, 1])
                    with col_p1:
                        st.write("Push this scored asset scorecard to the Signal Radar DB for tracking and pre-trade planning.")
                    with col_p2:
                        if st.button("➕ Push to Signal DB", width='stretch'):
                            try:
                                end_d = date_input
                                start_d = end_d - dt.timedelta(days=365)
                                px_df = dao.market.history(
                                    symbols=(symbol,),
                                    start=start_d,
                                    end=end_d,
                                    fields=("close_price",),
                                ).require_usable()
                                prices = px_df.sort_values("trade_date")[
                                    "close_price"
                                ].dropna()
                                if prices.empty:
                                    raise ValueError(
                                        f"Latest entry price is missing for {symbol!r}"
                                    )
                                entry_price = float(prices.iloc[-1])

                                direction = "long" if action == "BUY" else ("short" if action == "SELL" else "neutral")
                                request = SignalPublishRequest(
                                    signal_id=uuid.uuid4().hex,
                                    timestamp=datetime.now(timezone.utc),
                                    asset=symbol,
                                    direction=direction,
                                    strategy="vision_quant_vfq",
                                    confidence=total_score / 10.0,
                                    entry_price=entry_price,
                                    rationale=f"V:{res['vision']['score']} F:{res['fundamental']['score']} Q:{res['technical']['score']} recommended {action}",
                                    metadata={
                                        "vfq_score": total_score,
                                        "win_rate": win_rate,
                                    },
                                )
                                publish_result = dao.trading.publish_signal(request)
                                if publish_result.records_updated:
                                    st.success(f"Successfully pushed signal for {symbol} to database!")
                                else:
                                    st.error("Failed to save signal.")
                            except Exception as e:
                                st.error(f"Error saving signal: {e}")
                                
                except Exception as e:
                    st.error(f"Error running scorecard: {e}")

    with tab2:
        st.markdown("#### Batch Universe Scanner")
        
        # Load universes
        from src.core.dao.registry import get_available_universes
        universes = get_available_universes()

        universe_name = st.selectbox("Select Universe", list(universes.keys()))
        assets = universes[universe_name]

        st.write(f"This will scan {len(assets)} assets in **{universe_name}** universe using a default pattern win rate of 55% (customizable below).")
        
        scan_win_rate = st.slider("Scan Win Rate (%)", min_value=0.0, max_value=100.0, value=55.0, step=0.5, key="scan_win_rate")
        
        if st.button("▶ Run Batch Scan", type="primary"):
            from src.data.computed_registry import ComputedRegistry
            from src.core.dao.registry import TickerRegistry
            
            comp_reg = ComputedRegistry()
            tick_reg = TickerRegistry()
            
            progress_bar = st.progress(0.0)
            results = []
            
            for idx, asset in enumerate(assets):
                try:
                    # Check if asset is computed
                    if asset in comp_reg.names:
                        # If computed, resolve it; this is a placeholder path for the engine
                        _ = comp_reg.resolve(asset)
                        res = compute_scorecard(symbol=asset, win_rate=scan_win_rate)
                    else:
                        res = compute_scorecard(symbol=asset, win_rate=scan_win_rate)
                    
                    results.append({
                        "Asset": asset,
                        "Total Score": res["total_score"],
                        "Action": res["action"],
                        "V Score": res["vision"]["score"],
                        "F Score": res["fundamental"]["score"],
                        "Q Score": res["technical"]["score"],
                        "P/E": res["fundamental"]["pe"],
                        "ROE (%)": res["fundamental"]["roe"]
                    })
                except Exception as e:
                    logger.error(f"Failed to compute scorecard for {asset}: {e}")
                    results.append({
                        "Asset": asset,
                        "Total Score": 0.0,
                        "Action": "ERROR",
                        "V Score": 0.0,
                        "F Score": 0.0,
                        "Q Score": 0.0,
                        "P/E": None,
                        "ROE (%)": None
                    })
                progress_bar.progress((idx + 1) / len(assets))
                
            df_results = pd.DataFrame(results)
            if not df_results.empty:
                df_results = df_results.sort_values(by="Total Score", ascending=False)
                st.markdown("##### Scan Leaderboard")
                
                # Apply color styling to the actions
                def color_action(val):
                    color = "color: #26a69a; font-weight: bold;" if val == "BUY" else ("color: #ff9f1c; font-weight: bold;" if val == "WAIT" else "color: #ef5350; font-weight: bold;")
                    return color

                st.dataframe(df_results.style.map(color_action, subset=["Action"]), width='stretch')
            else:
                st.warning("No assets could be scanned.")



class VisionQuantEngine:
    """Engine for Vision Quant universe resolution and price history retrieval."""

    def __init__(self, lookback: int = 365):
        self.lookback = lookback

    def get_assets_universe(self, universe: list[str]) -> list[str]:
        resolved = []
        for ticker in universe:
            res = dao.registry.resolve_ticker(ticker)
            resolved.append(res)
        return resolved

    def compute_price_history(self, symbol: str, lookback: int | None = None):
        lb = lookback if lookback is not None else self.lookback
        end_d = date.today()
        start_d = end_d - dt.timedelta(days=lb)
        return dao.market.history(
            symbols=(symbol,),
            start=start_d,
            end=end_d,
            fields=("close_price",),
            lookback=lb,
        )
