import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from src.dashboard.engines.trade_expression_engine import TradeExpressionEngine
from src.dashboard.macro_configs import MacroConfigs
import datetime

def render_trade_expression_tab():
    st.markdown("### 💡 Trade Expression Optimizer")
    st.markdown("*Compare Spot, Forward, and Option expressions for macro views*")
    st.markdown("---")
    
    col1, col2, col3 = st.columns(3)
    
    with col1:
        asset = st.selectbox("Asset", ["SPX Index", "EURUSD Curncy", "US GG10YR Index", "XAU Curncy", "CL1 Comdty"])
    with col2:
        view = st.selectbox("Macro View", ["bullish", "bearish"])
    with col3:
        horizon_days = st.number_input("Horizon (Days)", min_value=1, max_value=365, value=90)
        
    target_price = st.number_input("Target Price (Optional, 0 for auto)", value=0.0)
    
    configs = MacroConfigs()
    saved_views = list(configs.get_all_views().keys())
    
    col_save, col_load = st.columns(2)
    with col_save:
        save_name = st.text_input("Save View As", placeholder="e.g., Q3 Tech Rally")
        if st.button("Save View Configuration"):
            if save_name:
                configs.save_view(save_name, {
                    "asset": asset,
                    "view": view,
                    "horizon_days": horizon_days,
                    "target_price": target_price,
                    "date": datetime.date.today().strftime("%Y-%m-%d")
                })
                st.success(f"Saved view: {save_name}")
            else:
                st.warning("Please provide a name to save the view.")
                
    with col_load:
        if saved_views:
            load_name = st.selectbox("Load Saved View", [""] + saved_views)
            if st.button("Load View Configuration"):
                if load_name:
                    view_data = configs.load_view(load_name)
                    st.success(f"Loaded view: {load_name}")
                    st.json(view_data)
                
    if st.button("Evaluate Expressions", type="primary"):
        with st.spinner("Optimizing trade expressions..."):
            optimizer = TradeExpressionEngine()
            df = optimizer.evaluate_expressions(view, asset, target_price, horizon_days)
            
            st.markdown("#### 📊 Expected Return vs Cost Profile")
            st.dataframe(df, use_container_width=True, hide_index=True)
            
            # Simple chart
            fig = go.Figure()
            fig.add_trace(go.Bar(
                x=df["Instrument"],
                y=df["Expected Return (%)"],
                name="Expected Return (%)",
                marker_color='royalblue'
            ))
            fig.add_trace(go.Bar(
                x=df["Instrument"],
                y=df["Cost/Premium (%)"],
                name="Cost/Premium (%)",
                marker_color='lightcoral'
            ))
            fig.update_layout(
                title=f"{asset} - {view.capitalize()} View ({horizon_days}D)",
                barmode='group',
                template="plotly_white",
                yaxis_title="Percentage (%)"
            )
            st.plotly_chart(fig, use_container_width=True)
            
            st.divider()
            st.markdown("#### ⚡ One-Click Portfolio Execution")
            st.markdown("Select an optimized expression to automatically stage and execute it in your live portfolio journal.")
            
            try:
                from src.dashboard.engines.portfolio_engine import PortfolioEngine
                engine = PortfolioEngine()
                ports = engine.get_portfolios()
                port_names = ports['name'].tolist() if not ports.empty else ["Global Macro Fund"]
                
                col_e1, col_e2, col_e3, col_e4 = st.columns(4)
                with col_e1:
                    sel_port = st.selectbox("Target Portfolio", port_names)
                with col_e2:
                    sel_instr = st.selectbox("Instrument to Execute", df["Instrument"].tolist())
                with col_e3:
                    quantity = st.number_input("Position Size / Notional", min_value=1.0, value=100000.0, step=10000.0)
                with col_e4:
                    st.write("")
                    st.write("")
                    # Use a unique key for the button to avoid duplication if rerun
                    if st.button("Execute Trade", type="primary", key="btn_execute_trade"):
                        port_id = 1
                        if not ports.empty:
                            port_id = int(ports.loc[ports['name'] == sel_port, 'portfolio_id'].values[0])
                            
                        row = df[df["Instrument"] == sel_instr].iloc[0]
                        exec_ticker = row["Execution Ticker"]
                        exec_price = float(row["Execution Price"])
                        trade_dir = "BUY" if view == "bullish" or "Option" in sel_instr else "SELL"
                        
                        ok = engine.add_trade(
                            portfolio_id=port_id,
                            ticker=exec_ticker,
                            trade_type=trade_dir,
                            quantity=float(quantity),
                            price=exec_price,
                            notes=f"Auto-executed from Trade Expression Optimizer ({view} view on {asset} over {horizon_days} days)"
                        )
                        if ok:
                            st.success(f"✅ Successfully executed {trade_dir} {quantity:,.0f} {exec_ticker} @ {exec_price} into {sel_port}")
                        else:
                            st.error("❌ Execution failed (database offline or error).")
            except Exception as e:
                st.warning(f"Could not load portfolio engine for execution: {e}")


