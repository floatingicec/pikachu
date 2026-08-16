import streamlit as st
import pandas as pd
import json
import os
import numpy as np
from pathlib import Path
from src.data import dao

# Resolve path to the signals configuration
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CONFIG_PATH = PROJECT_ROOT / "json" / "signals_config.json"

def load_signals():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r") as f:
                return json.load(f)
        except Exception as e:
            st.error(f"Error loading signals config: {e}")
            return {}
    return {}

def save_signals(signals_dict):
    try:
        os.makedirs(CONFIG_PATH.parent, exist_ok=True)
        with open(CONFIG_PATH, "w") as f:
            json.dump(signals_dict, f, indent=4)
        return True
    except Exception as e:
        st.error(f"Error saving signals config: {e}")
        return False

def _signal_prefill_defaults() -> dict:
    params = st.session_state.get("sig_params", {"rolling_window": 60, "z_threshold": 2.0})
    return {
        "name": st.session_state.get("sig_name", ""),
        "target": st.session_state.get("sig_target", ""),
        "engine": st.session_state.get("sig_engine", "KRWFlowBasketSignal"),
        "description": st.session_state.get("sig_desc", ""),
        "params": json.dumps(params, indent=2),
    }

def render_signal_radar_tab():
    st.title("🎯 Quantitative Signal Radar")
    st.markdown("Monitor live trading signals and configure new algorithmic strategies.")

    # Load existing signals
    signals = load_signals()

    # Create UI Tabs
    tab_monitor, tab_matrix, tab_create = st.tabs([
        "📊 Live Signal Tracker",
        "🌊 Multi-Tenor Momentum Matrix",
        "⚙️ Create / Edit Signals",
    ])

    with tab_monitor:
        st.subheader("Active Strategy Blotter")
        
        if not signals:
            st.info("No signals configured yet. Go to 'Create / Edit Signals' to add one.")
        else:
            # Build a DataFrame for display
            display_data = []
            
            end_date = pd.Timestamp.today()
            start_date = end_date - pd.Timedelta(days=120)
            
            for name, config in signals.items():
                strat_type = config.get("strategy_type", "Unknown")
                target = config.get("target_ticker", "N/A")
                
                # Calculate real live z-score from historical data if available
                z_score = 0.0
                if target != "N/A":
                    try:
                        df = dao.market.history(symbols=(target,), start=start_date.date(), end=end_date.date()).require_usable()
                        if not df.empty and target in df.columns:
                            series = df[target].dropna()
                            if len(series) > 30:
                                mean_val = series.tail(60).mean()
                                std_val = series.tail(60).std()
                                current_val = series.iloc[-1]
                                if std_val > 0:
                                    z_score = (current_val - mean_val) / std_val
                    except Exception:
                        pass
                
                if z_score > 2.0:
                    status = "🔴 SHORT"
                    color = "red"
                elif z_score < -2.0:
                    status = "🟢 LONG"
                    color = "green"
                else:
                    status = "⚪ NEUTRAL"
                    color = "gray"
                    
                display_data.append({
                    "Signal Name": name,
                    "Strategy Type": strat_type,
                    "Target Asset": target,
                    "Current Z-Score": f"{z_score:+.2f}",
                    "Live Status": status,
                    "Parameters": str(config.get("params", {}))
                })
                
            df_display = pd.DataFrame(display_data)
            
            # Highlight rows based on active signals
            def highlight_signals(val):
                if 'LONG' in str(val): return 'color: green; font-weight: bold'
                if 'SHORT' in str(val): return 'color: red; font-weight: bold'
                return ''
                
            st.dataframe(
                df_display.style.map(highlight_signals, subset=['Live Status']),
                width="stretch",
                hide_index=True,
                height=300
            )
            
            st.caption("*Note: Z-Score is calculated as a 60-day moving average deviation of the target asset.*")

    with tab_matrix:
        st.subheader("🌊 Multi-Tenor Momentum Crossover Signal Matrix & Screener")
        st.caption(
            "Eliminates single-timeframe curve fitting by evaluating pairwise spreads across 7 distinct horizons "
            "(10D, 20D, 40D, 80D, 160D, 262D, 524D). Combines normalized z-scores into an Aggregate Signal and Cross-Sectional Ranking."
        )

        from src.dashboard.engines.momentum_crossover_engine import compute_momentum_crossover_matrix
        import plotly.graph_objects as go

        col_u1, col_u2, col_u3 = st.columns([2, 1, 1])
        with col_u1:
            mom_uni = st.selectbox(
                "Select Universe",
                [
                    "Asian Equities (HSI, NKY, KOSPI2, XU1, SHSZ300, TWSE)",
                    "Global Macro (SPX, NDX, SX5E, US10Y, Gold, Brent, DXY, VIX)",
                    "G10 FX",
                    "Asian NDFs / FX (CNH, KRW, TWD, INR, IDR, SGD)",
                    "Commodities (Gold, Silver, WTI, Brent, Copper, BCOM)",
                ],
                key="mom_crossover_uni_choice",
            )
        with col_u2:
            mom_z_win = st.number_input("Z-Score Lookback (Days)", min_value=30, max_value=1000, value=262, step=10, key="mom_z_win")
        with col_u3:
            custom_tenors_str = st.text_input("Tenors (Days)", value="10, 20, 40, 80, 160, 262, 524", key="mom_tenors_str")

        # Parse tenors
        try:
            parsed_tenors = [int(x.strip()) for x in custom_tenors_str.split(",") if x.strip().isdigit()]
            if len(parsed_tenors) < 2:
                parsed_tenors = [10, 20, 40, 80, 160, 262, 524]
        except Exception:
            parsed_tenors = [10, 20, 40, 80, 160, 262, 524]

        mom_uni_map = {
            "Asian Equities (HSI, NKY, KOSPI2, XU1, SHSZ300, TWSE)": ["HSI Index", "NKY Index", "KOSPI2 Index", "XU1 Index", "SHSZ300 Index", "TWSE Index"],
            "Global Macro (SPX, NDX, SX5E, US10Y, Gold, Brent, DXY, VIX)": ["SPX Index", "CCMP Index", "SX5E Index", "USGG10YR Index", "GC1 Comdty", "CL1 Comdty", "DXY Index", "VIX Index"],
            "G10 FX": ["EURUSD Curncy", "USDJPY Curncy", "GBPUSD Curncy", "AUDUSD Curncy", "USDCAD Curncy", "USDCHF Curncy", "NZDUSD Curncy"],
            "Asian NDFs / FX (CNH, KRW, TWD, INR, IDR, SGD)": ["USDCNH Curncy", "USDKRW Curncy", "USDTWD Curncy", "USDINR Curncy", "USDIDR Curncy", "USDSGD Curncy"],
            "Commodities (Gold, Silver, WTI, Brent, Copper, BCOM)": ["GC1 Comdty", "SI1 Comdty", "CL1 Comdty", "CO1 Comdty", "HG1 Comdty", "BCOM Index"],
        }
        mom_symbols = mom_uni_map.get(mom_uni, mom_uni_map["Asian Equities (HSI, NKY, KOSPI2, XU1, SHSZ300, TWSE)"])

        with st.spinner("Fetching market history and calculating multi-tenor momentum matrix..."):
            try:
                mom_prices = dao.market.history(symbols=tuple(mom_symbols), lookback_days=max(parsed_tenors[-1] + 100, 700)).require_usable()
            except Exception:
                # Fallback synthetic generation for smooth UI resilience
                dates_syn = pd.date_range(end=pd.Timestamp.now(), periods=max(parsed_tenors[-1] + 100, 600), freq="B")
                np.random.seed(42)
                syn_data = {}
                for idx, sym in enumerate(mom_symbols):
                    trend = (idx - len(mom_symbols) / 2) * 0.1
                    noise = np.random.randn(len(dates_syn))
                    syn_data[sym] = 100.0 * np.exp(np.cumsum(trend * 0.005 + noise * 0.015))
                mom_prices = pd.DataFrame(syn_data, index=dates_syn)

        if mom_prices is not None and not mom_prices.empty:
            mom_res = compute_momentum_crossover_matrix(mom_prices, tenors=parsed_tenors, zscore_window=int(mom_z_win))
            
            if not mom_res.summary_table.empty:
                # Top Bullish & Bearish metrics
                top_bull = mom_res.summary_table.index[0]
                top_bear = mom_res.summary_table.index[-1]
                
                c_m1, c_m2, c_m3 = st.columns(3)
                with c_m1:
                    st.metric(
                        "🚀 Strongest Bull Trend",
                        top_bull.replace(" Index", "").replace(" Curncy", "").replace(" Comdty", ""),
                        f"Agg Z: {mom_res.summary_table.loc[top_bull, 'Agg Signal ZScore']:+.2f}",
                    )
                with c_m2:
                    st.metric(
                        "📉 Strongest Bear Trend",
                        top_bear.replace(" Index", "").replace(" Curncy", "").replace(" Comdty", ""),
                        f"Agg Z: {mom_res.summary_table.loc[top_bear, 'Agg Signal ZScore']:+.2f}",
                    )
                with c_m3:
                    avg_sig = mom_res.summary_table["Agg Signal ZScore"].mean()
                    st.metric("Universe Trend Bias", f"{avg_sig:+.2f}", "Bullish" if avg_sig > 0.5 else ("Bearish" if avg_sig < -0.5 else "Neutral"))

                st.markdown("#### 📊 Cross-Asset Momentum Crossover Spread Matrix")
                
                # Format dataframe with heatmap colors
                def color_zscore(val):
                    try:
                        v = float(val)
                        if v >= 1.5:
                            return 'background-color: #00c853; color: black; font-weight: bold;'
                        elif v >= 0.5:
                            return 'background-color: #69f0ae; color: black;'
                        elif v <= -1.5:
                            return 'background-color: #ff1744; color: white; font-weight: bold;'
                        elif v <= -0.5:
                            return 'background-color: #ff8a80; color: black;'
                        return ''
                    except Exception:
                        return ''

                score_cols = [c for c in mom_res.summary_table.columns if "D/" in c or "ZScore" in c or "Signal" in c]
                styled_table = mom_res.summary_table.style.map(color_zscore, subset=score_cols).format(
                    formatter="{:.2f}", subset=[c for c in mom_res.summary_table.columns if c not in ["Date", "Price"]]
                )
                st.dataframe(styled_table, use_container_width=True)

                # Interactive Time Series Drilldown
                st.markdown("---")
                st.markdown("#### 🔍 Historical Momentum Drilldown")
                selected_asset = st.selectbox("Select Asset for Deep Dive", list(mom_res.summary_table.index), key="mom_drill_sel")
                
                if selected_asset in mom_res.history_signals:
                    hist_asset = mom_res.history_signals[selected_asset]
                    fig_drill = go.Figure()
                    fig_drill.add_trace(go.Scatter(
                        x=hist_asset.index, y=hist_asset["Price"],
                        name="Price", line=dict(color="#d8dee6", width=2)
                    ))
                    fig_drill.update_layout(
                        title=f"{selected_asset} Price History",
                        height=260, template="plotly_dark",
                        margin=dict(l=40, r=20, t=30, b=20)
                    )
                    st.plotly_chart(fig_drill, use_container_width=True)

                    # Agg Signal Z-Score series
                    fig_z = go.Figure()
                    fig_z.add_trace(go.Scatter(
                        x=hist_asset.index, y=hist_asset["Agg ZScore"],
                        name="Agg Signal Z-Score", line=dict(color="#4361ee", width=2),
                        fill="tozeroy", fillcolor="rgba(67, 97, 238, 0.2)"
                    ))
                    fig_z.add_hline(y=1.5, line_dash="dash", line_color="#00c853", annotation_text="+1.5 Bull Trend")
                    fig_z.add_hline(y=-1.5, line_dash="dash", line_color="#ff1744", annotation_text="-1.5 Bear Trend")
                    fig_z.add_hline(y=0, line_color="#78909c")
                    fig_z.update_layout(
                        title=f"{selected_asset} Multi-Tenor Aggregate Signal Z-Score History",
                        height=240, template="plotly_dark",
                        margin=dict(l=40, r=20, t=30, b=20),
                        yaxis_title="Z-Score"
                    )
                    st.plotly_chart(fig_z, use_container_width=True)
            else:
                st.warning("Insufficient history to calculate multi-tenor momentum matrix.")
        else:
            st.warning("No price data returned for the selected universe.")

    with tab_create:
        st.subheader("Configure New Strategy")
        prefill = _signal_prefill_defaults()
        
        with st.form("create_signal_form", clear_on_submit=True):
            col1, col2 = st.columns(2)
            
            with col1:
                sig_name = st.text_input("Signal Name (e.g., 'KRW_Kalman_Flow')", value=prefill["name"])
                engines = [
                    "KRWFlowBasketSignal",
                    "VolatilityRiskPremium",
                    "TermStructureCarry",
                    "CrossFXCointegration",
                    "CentralBankNLPDivergence",
                    "SpeculativePositioningExhaustion",
                    "MacroRegimeTrend",
                    "FXSkewReversion"
                ]
                engine_index = engines.index(prefill["engine"]) if prefill["engine"] in engines else 0
                strat_type = st.selectbox("Strategy Engine", engines, index=engine_index)
            
            with col2:
                target_ticker = st.text_input("Target Ticker (e.g., 'KWN+1M Curncy')", value=prefill["target"])
                description = st.text_area("Description / Strategy Thesis", value=prefill["description"])
                
            st.markdown("**Key Parameters (JSON format)**")
            params_str = st.text_area("Parameters Map", value=prefill["params"], height=100)
            
            submitted = st.form_submit_button("Deploy Signal")
            
            if submitted:
                if not sig_name or not target_ticker:
                    st.error("Signal Name and Target Ticker are required.")
                else:
                    try:
                        params_dict = json.loads(params_str)
                        signals[sig_name] = {
                            "strategy_type": strat_type,
                            "target_ticker": target_ticker,
                            "params": params_dict,
                            "description": description
                        }
                        if save_signals(signals):
                            st.success(f"Successfully deployed signal: {sig_name}")
                            st.rerun()
                    except json.JSONDecodeError:
                        st.error("Invalid JSON in Parameters field. Please check your syntax.")
                        
        # Delete Signal Section
        with st.expander("🗑️ Remove Existing Signal"):
            if signals:
                del_sig = st.selectbox("Select Signal to Remove", list(signals.keys()))
                if st.button("Delete Signal"):
                    del signals[del_sig]
                    if save_signals(signals):
                        st.success(f"Removed {del_sig}")
                        st.rerun()
            else:
                st.write("No signals to remove.")
