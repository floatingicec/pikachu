import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from src.risk.vol_surface_fitting import fit_sabr, fit_svi, interpolate_vol, compute_local_vol, render_fitted_vs_market
from src.pricing.option_strategy_builder import build_strategy, compute_net_premium, compute_strategy_greeks, compute_breakevens, render_payoff_diagram, preset_strategy
from src.pricing.variance_swap import compute_fair_var_strike, compute_var_swap_mtm, compute_vol_swap_convexity
from src.risk.cross_asset_vol import normalize_vol_across_assets, compute_vol_of_vol, compute_vol_correlation_matrix, detect_vol_regime

def render_vol_lab_tab():
    st.title("🔬 Vol Lab")
    st.markdown("Cross-asset volatility analytics, surface fitting, and exotic option pricing.")

    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        "Surface Fitting", 
        "Strategy Builder", 
        "Var/Vol Swaps", 
        "Cross-Asset Vol",
        "Skew Analytics"
    ])

    with tab1:
        st.header("SABR / SVI Surface Calibration")
        col1, col2 = st.columns([1, 3])
        with col1:
            asset = st.selectbox("Asset", ["SPX", "EURUSD", "US10Y", "Brent"])
            model_type = st.radio("Model", ["SABR", "SVI"])
            calibrate = st.button("Calibrate")
        
        with col2:
            if calibrate:
                try:
                    from src.data.data_loader import data_loader
                    end_date = pd.Timestamp.today()
                    start_date = end_date - pd.Timedelta(days=30)
                    df = data_loader.get_history([asset], start_date, end_date)
                    current_price = df[asset].iloc[-1] if not df.empty and asset in df.columns else 100.0
                    
                    forward = current_price
                    # Create deterministic strikes around ATM
                    strikes = pd.Series([forward * m for m in [0.85, 0.90, 0.95, 1.0, 1.05, 1.10, 1.15]])
                    # Create a standard volatility smile
                    atm_vol = 0.15
                    market_vols = pd.Series([atm_vol + 0.5 * (s/forward - 1)**2 for s in strikes])
                    expiry = 1.0
                except Exception:
                    market_vols = pd.Series([0.18, 0.16, 0.15, 0.145, 0.155, 0.165, 0.185])
                    strikes = pd.Series([85, 90, 95, 100, 105, 110, 115])
                    forward = 100.0
                    expiry = 1.0
                
                if model_type == "SABR":
                    params = fit_sabr(market_vols, strikes, forward, expiry)
                    st.write("### Calibrated SABR Parameters")
                    st.json(params)
                    fig = render_fitted_vs_market(params, pd.DataFrame())
                    st.plotly_chart(fig, width='stretch')
                else:
                    params = fit_svi(market_vols, strikes, forward)
                    st.write("### Calibrated SVI Parameters")
                    st.json(params)
                    # mock SVI plot reuse
                    fig = render_fitted_vs_market(params, pd.DataFrame())
                    fig.update_layout(title="Fitted SVI vs Market Volatility")
                    st.plotly_chart(fig, width='stretch')

    with tab2:
        st.header("Multi-Leg Option Strategy Builder")
        col1, col2 = st.columns([1, 2])
        
        with col1:
            preset = st.selectbox("Preset Strategy", ["Custom", "Straddle", "Risk Reversal"])
            spot_price = st.number_input("Spot Price", value=100.0)
            
            if preset != "Custom":
                legs = preset_strategy(preset, spot_price)
            else:
                legs = [
                    {"type": "call", "direction": "buy", "strike": 105.0, "quantity": 1, "premium": 2.0},
                    {"type": "call", "direction": "sell", "strike": 110.0, "quantity": 1, "premium": 0.5}
                ]
                st.write("Using default mock custom legs: Bull Call Spread")
            
            strategy = build_strategy(legs)
            st.write("**Net Premium:**", f"{compute_net_premium(strategy):.2f}")
            st.write("**Breakevens:**", compute_breakevens(strategy))
            st.write("**Greeks:**")
            st.json(compute_strategy_greeks(strategy))
            
        with col2:
            fig = render_payoff_diagram(strategy, [spot_price*0.7, spot_price*1.3])
            st.plotly_chart(fig, width='stretch')

    with tab3:
        st.header("Variance & Volatility Swaps")
        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("Fair Variance Strike", f"{compute_fair_var_strike(pd.DataFrame()):.4f}")
        with col2:
            st.metric("Fair Volatility Strike", f"{np.sqrt(compute_fair_var_strike(pd.DataFrame())):.4f}")
        with col3:
            st.metric("Convexity Adjustment", f"{compute_vol_swap_convexity(compute_fair_var_strike(pd.DataFrame())):.4f}")
            
        st.subheader("Mark-to-Market Simulator")
        strike = st.number_input("Contract Strike (Var)", value=0.04)
        realized = st.number_input("Realized Var", value=0.045)
        notional = st.number_input("Vega Notional", value=100000)
        days = st.slider("Days Elapsed", 0, 252, 126)
        
        mtm = compute_var_swap_mtm(strike, realized, notional, days, 252)
        st.metric("Current MTM", f"${mtm:,.2f}")

    with tab4:
        st.header("Cross-Asset Volatility Regime")
        
        try:
            from src.data.data_loader import data_loader
            end_date = pd.Timestamp.today()
            start_date = end_date - pd.Timedelta(days=365)
            # Fetch proxy volatility trackers
            tickers = ["VIX Index", "CVIX Index", "MOVE Index", "GVZ Index"]
            df_vols = data_loader.get_history(tickers, start_date, end_date)
            
            eq_vols = df_vols["VIX Index"].ffill().fillna(15.0) / 100 if "VIX Index" in df_vols.columns else pd.Series(0.15, index=df_vols.index)
            fx_vols = df_vols["CVIX Index"].ffill().fillna(8.0) / 100 if "CVIX Index" in df_vols.columns else pd.Series(0.08, index=df_vols.index)
            rates_vols = df_vols["MOVE Index"].ffill().fillna(100.0) / 1000 if "MOVE Index" in df_vols.columns else pd.Series(0.10, index=df_vols.index)
            cmd_vols = df_vols["GVZ Index"].ffill().fillna(20.0) / 100 if "GVZ Index" in df_vols.columns else pd.Series(0.20, index=df_vols.index)
            dates = df_vols.index
        except Exception:
            dates = pd.date_range("2025-01-01", periods=100)
            fx_vols = pd.Series(0.08, index=dates)
            eq_vols = pd.Series(0.15, index=dates)
            rates_vols = pd.Series(0.05, index=dates)
            cmd_vols = pd.Series(0.20, index=dates)
        
        norm_vols = normalize_vol_across_assets(fx_vols, eq_vols, rates_vols, cmd_vols)
        
        col1, col2 = st.columns(2)
        with col1:
            st.subheader("Percentile Ranks (Current)")
            st.dataframe(norm_vols.iloc[-1].to_frame(name="Percentile").style.format("{:.1%}"))
            
            vol_dict = {'FX': fx_vols, 'Equity': eq_vols, 'Rates': rates_vols, 'Commodity': cmd_vols}
            corr_mat = compute_vol_correlation_matrix(vol_dict)
            st.subheader("Vol Correlation Matrix")
            st.dataframe(corr_mat.style.background_gradient(cmap='coolwarm'))
            
        with col2:
            st.subheader("Composite Volatility Regime")
            composite = eq_vols # mock composite
            regime = detect_vol_regime(composite)
            
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=dates, y=composite, mode='lines', name='Composite Vol'))
            
            # Add regime shading mock
            fig.update_layout(title=f"Current Regime: {regime.iloc[-1]}")
            st.plotly_chart(fig, width='stretch')

    with tab5:
        st.header("Skew & Smile Analytics")
        st.info("Skew richness scoring and RR/BF time series integrated from latest data")
        
        try:
            from src.data.data_loader import data_loader
            end_date = pd.Timestamp.today()
            start_date = end_date - pd.Timedelta(days=120)
            df_skew = data_loader.get_history(["EURUSD25R1M Curncy", "EURUSD25B1M Curncy"], start_date, end_date)
            
            if not df_skew.empty:
                fig = go.Figure()
                if "EURUSD25R1M Curncy" in df_skew.columns:
                    fig.add_trace(go.Scatter(x=df_skew.index, y=df_skew["EURUSD25R1M Curncy"].ffill(), name="EURUSD 25D Risk Reversal"))
                if "EURUSD25B1M Curncy" in df_skew.columns:
                    fig.add_trace(go.Scatter(x=df_skew.index, y=df_skew["EURUSD25B1M Curncy"].ffill(), name="EURUSD 25D Butterfly"))
                fig.update_layout(title="Historical Skew Dynamics")
                st.plotly_chart(fig, width='stretch')
            else:
                st.warning("Skew data unavailable for requested time period.")
        except Exception:
            st.error("Failed to load historical skew dynamics.")
