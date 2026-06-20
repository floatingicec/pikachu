import streamlit as st
import pandas as pd

def render():
    st.header("FX Trade Scanner & Initiation")
    st.markdown("Combines historical backtesting, risk/reward overlays, and seasonality to recommend optimal FX trades.")
    
    # Global Controls
    st.subheader("Global Control Panel")
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.text_input("Universe", value="G10 FX, EM Asia FX", disabled=True)
    with col2:
        st.text_input("Roll Model", value="Scheduled Roll (Default)", disabled=True)
    with col3:
        st.text_input("Backtest Horizon", value="5 Years", disabled=True)
    with col4:
        st.button("Run On-Demand Scan", type="primary", use_container_width=True)

    st.markdown("---")

    tab1, tab2 = st.tabs(["Recommended Trades (Optimal)", "Paper Trading & Signal Log"])
    
    with tab1:
        st.subheader("Optimal Signals")
        st.markdown("Signals with confidence $\ge$ 60% and positive Net Carry. Risk-Parity sizes pre-computed.")
        
        # Mock DataFrame
        df = pd.DataFrame([
            {"Pair": "USDCNH", "Theme": "CARRY", "Net Carry (bps)": "+182 bps", "Sharpe": 1.6, "Risk Size": "$12.5M"},
            {"Pair": "EURUSD", "Theme": "SEASONAL", "Net Carry (bps)": "+41 bps", "Sharpe": 1.2, "Risk Size": "$8.2M"}
        ])
        
        st.dataframe(df, use_container_width=True, hide_index=True)
        
        st.markdown("### Initiate Trade")
        trade_col1, trade_col2 = st.columns([3, 1])
        with trade_col1:
            st.info("**One-Click Trade Ticket: USDCNH**\n\n**Legs:** Buy 3M Outright | **Size:** $12,500,000 | **Entry:** Fwd Points +450")
        with trade_col2:
            if st.button("Confirm Initiation", key="init_usdcnh", type="primary", use_container_width=True):
                st.success("Trade Ticket Initiated for USDCNH!")
            
    with tab2:
        st.subheader("Complete Audit Log")
        st.markdown("Log of every generated signal, including sub-optimal trades for out-of-sample forward tracking.")
        
        # Mock DataFrame
        log_df = pd.DataFrame([
            {"Timestamp": "14:12", "Pair": "USDCNH", "Strategy": "carry", "Type": "OPTIMAL", "Conf%": "82%", "Forward PnL": "+140 pips"},
            {"Timestamp": "14:12", "Pair": "USDJPY", "Strategy": "rsi", "Type": "SUB-OPTIMAL", "Conf%": "45%", "Forward PnL": "-12 pips"},
            {"Timestamp": "14:12", "Pair": "USDZAR", "Strategy": "carry", "Type": "SUB-OPTIMAL", "Conf%": "30%", "Forward PnL": "-250 pips"}
        ])
        
        def color_pnl(val):
            color = 'green' if '+' in val else 'red' if '-' in val else 'black'
            return f'color: {color}'
            
        st.dataframe(log_df.style.map(color_pnl, subset=['Forward PnL']), use_container_width=True, hide_index=True)
