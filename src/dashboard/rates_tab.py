import streamlit as st
import pandas as pd
import numpy as np

def render_vanilla_swaps():
    st.subheader("Vanilla IRS & DV01 Ladder")

    from src.pricing.swap_pricer import SwapPricer
    pricer = SwapPricer()
    
    col1, col2 = st.columns(2)
    with col1:
        notional = st.number_input("Notional (M)", min_value=1.0, value=10.0, step=1.0) * 1_000_000
        maturity = st.slider("Maturity (Years)", min_value=1, max_value=30, value=5)
    with col2:
        fixed_rate = st.number_input("Fixed Rate (%)", min_value=-2.0, max_value=10.0, value=3.0, step=0.1) / 100
        currency = st.selectbox("Currency", ["USD", "EUR", "GBP"])
        
    if st.button("Price Vanilla Swap"):
        res = pricer.price_vanilla_swap(notional, fixed_rate, maturity, currency)
        st.write(f"**Par Rate:** {res['par_rate']*100:.3f}%")
        st.write(f"**NPV:** ${res['npv']:,.2f}")
        st.write(f"**DV01:** ${res['dv01']:,.2f}")
        
    st.divider()
    st.write("### Portfolio DV01 Ladder")
    
    # Generate calculated portfolio using pricer
    portfolio = [
        {"maturity": "5Y", "dv01": pricer.price_vanilla_swap(10000000, 0.03, 5, "USD")['dv01'] * 0.5},
        {"maturity": "10Y", "dv01": pricer.price_vanilla_swap(10000000, 0.03, 10, "USD")['dv01'] * -0.25},
        {"maturity": "30Y", "dv01": pricer.price_vanilla_swap(10000000, 0.03, 30, "USD")['dv01'] * 0.12}
    ]
    ladder = pricer.generate_dv01_ladder(portfolio)
    if not ladder.empty:
        st.dataframe(ladder, use_container_width=True)
    else:
        st.info("DV01 ladder data not available.")

def render_swaptions():
    st.subheader("Swaption Volatility Cube & Pricing")
    
    from src.pricing.swaption_pricer import SwaptionPricer
    pricer = SwaptionPricer()
    st.write("### Implied Normal Volatility (bps)")
    st.dataframe(pricer.vol_data, use_container_width=True)
    
    st.divider()
    st.write("### Price Swaption (Normal/Bachelier)")
    col1, col2 = st.columns(2)
    with col1:
        notional = st.number_input("Notional (M)", min_value=1.0, value=10.0, key="swpt_not") * 1_000_000
        strike = st.number_input("Strike Rate (%)", value=3.0, key="swpt_strk") / 100
        fwd_rate = st.number_input("Fwd Rate (%)", value=3.2, key="swpt_fwd") / 100
    with col2:
        expiry = st.slider("Expiry (Years)", min_value=0.25, max_value=10.0, value=1.0, step=0.25)
        tenor = st.slider("Tenor (Years)", min_value=1.0, max_value=30.0, value=5.0, step=1.0)
        payer = st.checkbox("Payer (Receive Fixed)?", value=True)
        
    if st.button("Price Swaption"):
        # Match nearest vol
        vol = pricer.get_vol(f"{int(expiry)}Y" if expiry.is_integer() else "1Y", f"{int(tenor)}Y")
        res = pricer.price_swaption(notional, strike, fwd_rate, expiry, tenor, payer, vol_bps=vol)
        
        st.write(f"**Vol Used:** {res['vol_bps']} bps")
        st.write(f"**Premium:** ${res['premium']:,.2f}")
        st.write(f"**Vega (per 1% Vol):** ${res['vega']:,.2f}")

def render_inflation():
    st.subheader("Inflation Engine (Breakevens & ZCIS)")
    
    from src.pricing.inflation_engine import InflationEngine
    engine = InflationEngine()
    
    col1, col2 = st.columns([2, 1])
    with col1:
        st.write("### Breakeven Curve")
        curve_df = engine.generate_breakeven_curve()
        if not curve_df.empty and "Tenor" in curve_df.columns:
            # Use Plotly instead of st.line_chart (Vega-Lite) to avoid
            # "Infinite extent" warnings in certain environments.
            import plotly.graph_objects as go
            fig = go.Figure()
            for col in ["Nominal", "Real", "Breakeven"]:
                fig.add_trace(go.Scatter(
                    x=curve_df["Tenor"], y=curve_df[col],
                    mode='lines+markers', name=col,
                ))
            fig.update_layout(
                title="Breakeven Curve", height=350,
                template="plotly_white", yaxis_title="Rate (%)",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            )
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("Breakeven curve data not available (Bloomberg offline).")
    
    with col2:
        st.write("### Price ZCIS")
        maturity = st.selectbox("Maturity", [1, 2, 5, 10, 30], index=2)
        notional = st.number_input("Notional (M)", value=10.0, key="inf_not") * 1_000_000
        fixed = st.number_input("Fixed Rate (%)", value=2.5, key="inf_fix") / 100
        
        if st.button("Price ZCIS"):
            res = engine.price_zc_inflation_swap(notional, fixed, maturity)
            st.write(f"**Breakeven:** {res['breakeven_rate']*100:.3f}%")
            st.write(f"**NPV:** ${res['npv']:,.2f}")

def render_bond_rv():
    st.subheader("Bond Relative Value (ASW, CTD)")
    
    from src.pricing.bond_rv import BondRVEngine
    engine = BondRVEngine()
    
    st.write("### Asset Swap Spread (ASW)")
    col1, col2, col3, col4 = st.columns(4)
    price = col1.number_input("Bond Price", value=98.5)
    coupon = col2.number_input("Coupon (%)", value=3.0) / 100
    mat = col3.number_input("Maturity (Y)", value=10.0)
    swap = col4.number_input("Swap Rate (%)", value=3.2) / 100
    
    if st.button("Calc ASW"):
        asw = engine.compute_asw(price, coupon, mat, swap)
        st.write(f"**Calculated ASW:** {asw:.1f} bps")
        
    st.divider()
    st.write("### Cheapest-to-Deliver (CTD) Analysis")
    fut_price = st.number_input("Futures Price", value=112.5)
    
    st.caption("Sample CTD analysis using hardcoded bond data. Replace with real deliverable basket for production use.")
    bonds = [
        {"isin": "US1234567890", "coupon": 2.5, "maturity": "2030-05-15", "clean_price": 95.0, "cf": 0.85},
        {"isin": "US0987654321", "coupon": 3.0, "maturity": "2031-11-15", "clean_price": 98.0, "cf": 0.89},
        {"isin": "US1122334455", "coupon": 4.5, "maturity": "2032-02-15", "clean_price": 105.0, "cf": 0.95},
    ]
    
    ctd_df = engine.analyze_ctd(fut_price, bonds)
    st.dataframe(ctd_df, use_container_width=True)

def render_cb_pricing():
    st.subheader("Central Bank Rate Decisions")
    
    from src.strategies.rate_decision import RateDecisionEngine
    engine = RateDecisionEngine()
    
    col1, col2 = st.columns(2)
    
    with col1:
        st.write("### FedWatch Probabilities (Mock)")
        probs = engine.get_cme_fedwatch_probs()
        st.dataframe(probs, use_container_width=True)
        
    with col2:
        st.write("### FOMC Dot Plot")
        dots = engine.get_fomc_dot_plot()
        if not dots.empty and "Year" in dots.columns:
            st.dataframe(dots, use_container_width=True)
            if dots[["Median", "High", "Low"]].notna().any().any():
                import plotly.graph_objects as go
                fig = go.Figure()
                for col_name in ["Median", "High", "Low"]:
                    fig.add_trace(go.Scatter(
                        x=dots["Year"], y=dots[col_name],
                        mode='lines+markers', name=col_name,
                    ))
                fig.update_layout(
                    title="FOMC Dot Plot Projections", height=300,
                    template="plotly_white", yaxis_title="Rate (%)",
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                )
                st.plotly_chart(fig, use_container_width=True)
        else:
            st.warning("FOMC Dot Plot data currently unavailable from Bloomberg.")

def render_cycle_regime():
    """Yield Curve Cycle Regime Clock — derived from ir_curves."""
    import plotly.graph_objects as go
    st.subheader("Yield Curve Cycle Regime Clock")
    st.caption("Regime classification based on 2s10s slope, yield level percentiles, and weekly momentum.")

    try:
        from src.risk.cycle_regime_clock import get_regime_dataframe, get_current_regime
    except ImportError:
        st.warning("Cycle Regime Clock module not available.")
        return

    if st.button("🔄 Refresh Regime Clock", key="rates_cycle_refresh"):
        st.rerun()

    df = get_regime_dataframe()
    if df.empty:
        st.info("No yield curve data available for regime classification.")
        return

    st.dataframe(df, use_container_width=True, hide_index=True)

    # Regime color bar chart
    fig = go.Figure()
    regime_colors = {
        'Bull Steepener': '#00c853', 'Bear Steepener': '#ff1744',
        'Bull Flattener': '#69f0ae', 'Bear Flattener': '#d50000',
        'Inverted': '#ff9100', 'Normal': '#78909c', 'Mixed': '#78909c',
    }
    phase_colors = {
        'Expansion': '#00c853', 'Peak / Late Cycle': '#ff9100',
        'Contraction': '#ff1744', 'Trough / Recovery': '#2979ff',
        'Unknown': '#78909c',
    }
    currencies = df['Currency'].tolist()

    col1, col2 = st.columns(2)
    with col1:
        fig1 = go.Figure(data=[go.Bar(
            x=currencies, y=df['2s10s'].str.rstrip('%').astype(float),
            marker_color=[regime_colors.get(r, '#78909c') for r in df['Regime']],
            text=df['Regime'], textposition='outside',
        )])
        fig1.update_layout(title='2s10s Slope by Currency', height=300,
                           template='plotly_white', yaxis_title='Slope (%)')
        fig1.add_hline(y=0, line_dash='solid', line_color='grey')
        st.plotly_chart(fig1, use_container_width=True)

    with col2:
        fig2 = go.Figure(data=[go.Bar(
            x=currencies, y=df['2Y %ile'].str.rstrip('%').astype(float),
            marker_color=[phase_colors.get(p, '#78909c') for p in df['Cycle Phase']],
            text=df['Cycle Phase'], textposition='outside',
        )])
        fig2.update_layout(title='2Y Yield Percentile (1yr range) by Currency',
                           height=300, template='plotly_white',
                           yaxis_title='Percentile')
        fig2.add_hline(y=75, line_dash='dot', line_color='red',
                       annotation_text='High')
        fig2.add_hline(y=25, line_dash='dot', line_color='blue',
                       annotation_text='Low')
        st.plotly_chart(fig2, use_container_width=True)

    # Detailed view per currency
    with st.expander("Historical 2s10s Slope & Regime Changes"):
        try:
            from src.risk.cycle_regime_clock import load_curve_data, compute_key_spreads
            sel_ccy = st.selectbox("Currency", currencies, key="rates_cycle_ccy")
            data = load_curve_data(sel_ccy)
            spreads = compute_key_spreads(data)
            if not spreads.empty:
                fig3 = go.Figure()
                fig3.add_trace(go.Scatter(
                    x=spreads['date'], y=spreads['s2s10'],
                    mode='lines', name='2s10s', line=dict(width=2),
                    fill='tozeroy',
                ))
                fig3.update_layout(
                    title=f'{sel_ccy} 2s10s Slope History', height=300,
                    template='plotly_white', yaxis_title='Slope (%)',
                )
                fig3.add_hline(y=0, line_dash='solid', line_color='grey')
                st.plotly_chart(fig3, use_container_width=True)
        except Exception as e:
            st.warning(f"Could not load historical data: {e}")


def render_rates_tab():
    from src.dashboard.widgets.regime_badge import render_regime_badge
    render_regime_badge()
    st.title("Rates Analytics")
    
    tab_names = [
        "Vanilla IRS", 
        "Swaptions", 
        "Inflation", 
        "Bond RV", 
        "CB Pricing",
        "Cycle Regime"
    ]
    # Track active tab via session state key. Clicking a tab triggers a rerun
    # via on_change="rerun", so only the active tab's content runs below.
    tabs = st.tabs(tab_names, key="rates_tab", on_change="rerun")

    # Determine active tab index from session state.
    active_label = st.session_state.get("rates_tab", tab_names[0])
    active_idx = tab_names.index(active_label) if active_label in tab_names else 0
    
    with tabs[0]: render_vanilla_swaps()
    with tabs[1]: render_swaptions()
    with tabs[2]: render_inflation()
    with tabs[3]: render_bond_rv()
    with tabs[4]: render_cb_pricing()
    with tabs[5]: render_cycle_regime()
