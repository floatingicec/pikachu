import streamlit as st
import pandas as pd
import json
import os
import numpy as np
from pathlib import Path
from src.data.data_loader import data_loader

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
    tab_monitor, tab_create = st.tabs(["📊 Live Signal Tracker", "⚙️ Create / Edit Signals"])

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
                        df = data_loader.get_history([target], start_date, end_date, return_clean_names=False)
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
