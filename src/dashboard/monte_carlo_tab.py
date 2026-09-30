# -*- coding: utf-8 -*-
"""
Monte Carlo Simulation Hub Tab for Pikachu Dashboard.
"""

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import datetime as _dt

from src.dashboard.utils import apply_plotly_theme

@st.fragment
def render_gbm_paths():
    """GBM paths fragment."""
    st.subheader("Geometric Brownian Motion Paths")
    from src.pricing import mc_price_paths
    
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        ticker = st.text_input("Ticker Symbol", "SPX")
        S0 = st.number_input("Initial Price (S0)", value=100.0)
    with c2:
        mu = st.number_input("Drift (mu)", value=0.08)
        sigma = st.number_input("Volatility (sigma)", value=0.20)
    with c3:
        T = st.number_input("Time horizon (years)", value=1.0)
        n_paths = st.number_input("Paths", value=1000)
    with c4:
        include_jumps = st.checkbox("Include Jumps", value=False)
        if include_jumps:
            lam = st.number_input("Jump Intensity", value=1.0)
        else:
            lam = 1.0
        
    if st.button("Run Path Simulation"):
        with st.spinner("Simulating..."):
            res = mc_price_paths.run_simulation(
                ticker=ticker, S0=S0, mu=mu, sigma=sigma, T=T,
                n_paths=int(n_paths), include_jumps=include_jumps, lam=lam
            )
            
            apply_plotly_theme(res['fan_chart'])
            apply_plotly_theme(res['sample_chart'])
            st.plotly_chart(res['fan_chart'], use_container_width=True)
            st.plotly_chart(res['sample_chart'], use_container_width=True)
            st.dataframe(res['stats'], use_container_width=True)


@st.fragment
def render_portfolio_risk():
    """Portfolio risk fragment."""
    st.subheader("Portfolio Risk (VaR & CVaR)")
    from src.risk import mc_portfolio_risk
    from src.data import dao

    c1, c2 = st.columns(2)
    with c1:
        pr_tickers_raw = st.text_input("Tickers (comma-separated)", "CNH Curncy,XAU Curncy,ES1 Index", key="pr_tickers")
        pr_tickers = [t.strip() for t in pr_tickers_raw.split(",") if t.strip()]
        pr_method = st.selectbox("Simulation Method", ["bootstrap", "parametric"], key="pr_method")
        pr_rfr = st.number_input("Risk-Free Rate (annual)", value=0.05, step=0.005, format="%.3f", key="pr_rfr")
    with c2:
        pr_n = st.slider("Simulations", 1000, 50000, 10000, step=1000, key="pr_n")
        pr_horizon = st.slider("Time Horizon (days)", 21, 504, 252, key="pr_horizon")
        pr_lookback = st.slider("Historical Lookback (days)", 252, 1260, 504, key="pr_lookback")

    if st.button("▶ Run Portfolio Simulation", key="pr_run"):
        with st.spinner("Loading price data & simulating..."):
            try:
                _end = _dt.datetime.now()
                _start = _end - _dt.timedelta(days=pr_lookback)
                price_data = {}
                try:
                    bulk = sdl.load_sql_bulk(pr_tickers, _start, _end, 'D', fld='OHLC')
                    for tk, df in bulk.items():
                        if df is not None and not df.empty and 'close_price' in df.columns:
                            price_data[tk] = df['close_price'].dropna()
                except Exception:
                    pass
                # fallback: random walk for any missing tickers
                rng_fb = np.random.default_rng(42)
                for tk in pr_tickers:
                    if tk not in price_data:
                        idx = pd.date_range(end=_end, periods=pr_lookback, freq='B')
                        price_data[tk] = pd.Series(
                            100 * np.cumprod(1 + rng_fb.normal(0.0003, 0.01, len(idx))),
                            index=idx, name=tk
                        )
                res = mc_portfolio_risk.run_portfolio_simulation(
                    tickers=pr_tickers,
                    n_simulations=pr_n,
                    time_horizon=pr_horizon,
                    method=pr_method,
                    risk_free_rate=pr_rfr,
                    price_data=price_data,
                    seed=42
                )
                st.dataframe(res['metrics_df'], use_container_width=True)
                for fig_key in ('return_dist_fig', 'drawdown_dist_fig', 'sharpe_dist_fig'):
                    if fig_key in res and res[fig_key] is not None:
                        apply_plotly_theme(res[fig_key])
                        st.plotly_chart(res[fig_key], use_container_width=True)
            except Exception as e:
                st.error(f"Portfolio simulation error: {e}")


@st.fragment
def render_options_pricer():
    """Options pricer fragment."""
    st.subheader("Options Pricer (Monte Carlo)")
    from src.pricing import mc_options_pricer

    c1, c2, c3 = st.columns(3)
    with c1:
        op_S0    = st.number_input("Spot Price (S0)", value=100.0, key="op_s0")
        op_K     = st.number_input("Strike (K)", value=100.0, key="op_k")
        op_T     = st.number_input("Maturity (years)", value=0.25, step=0.083, format="%.3f", key="op_t")
    with c2:
        op_r     = st.number_input("Risk-Free Rate", value=0.05, step=0.005, format="%.3f", key="op_r")
        op_sigma = st.number_input("Volatility (σ)", value=0.20, step=0.01, format="%.2f", key="op_sigma")
        op_type  = st.selectbox("Option Type", ["call", "put"], key="op_type")
    with c3:
        op_n     = st.slider("Paths", 10000, 100000, 50000, step=10000, key="op_n")
        op_steps = st.slider("Steps", 50, 500, 100, key="op_steps")
        op_style = st.selectbox("Style", ["European", "Exotic"], key="op_style")

    op_barrier_type = None
    op_barrier = 0.0
    op_rebate = 0.0

    if op_style == "Exotic":
        ex_c1, ex_c2 = st.columns(2)
        with ex_c1:
            op_barrier_type = st.selectbox("Barrier Type", ["up-and-out", "down-and-out", "up-and-in", "down-and-in"], key="op_btype")
            op_barrier      = st.number_input("Barrier Level", value=110.0, key="op_barrier")
        with ex_c2:
            op_rebate = st.number_input("Rebate", value=0.0, key="op_rebate")

    if st.button("▶ Run Options Simulation", key="op_run"):
        with st.spinner("Simulating option paths..."):
            try:
                if op_style == "European":
                    res = mc_options_pricer.run_options_simulation(
                        S0=op_S0, K=op_K, T=op_T, r=op_r, sigma=op_sigma,
                        option_type=op_type, n_paths=op_n, n_steps=op_steps, seed=42
                    )
                else:
                    e_type = "european_barrier_" + str(op_barrier_type).replace('-and-', '_').replace('out', 'knockout').replace('in', 'knockin')
                    res = mc_options_pricer.run_exotic_options_simulation(
                        S0=op_S0, K=op_K, T=op_T, r=op_r, sigma=op_sigma,
                        option_type=op_type, exotic_type=e_type,
                        barrier=op_barrier,
                        n_paths=op_n, n_steps=op_steps, seed=42
                    )
                col_p, col_e = st.columns(2)
                col_p.metric("MC Option Price", f"{res['price']:.4f}")
                col_e.metric("Std Error", f"{res['std_error']:.6f}")
                st.dataframe(res['summary'], use_container_width=True)
                st.dataframe(res['greeks_df'], use_container_width=True)
                for fig_key in ('payoff_fig', 'paths_fig', 'greeks_fig'):
                    if fig_key in res and res[fig_key] is not None:
                        apply_plotly_theme(res[fig_key])
                        st.plotly_chart(res[fig_key], use_container_width=True)
            except Exception as e:
                st.error(f"Options simulation error: {e}")


@st.fragment
def render_fx_forward():
    """FX Forward fragment."""
    st.subheader("FX Forward Monte Carlo")
    from src.pricing import mc_fx_forward

    FX_PAIRS = {
        "USDCNH": ("USD", "CNH", 7.25),
        "USDJPY": ("USD", "JPY", 155.0),
        "USDSGD": ("USD", "SGD", 1.35),
        "USDKRW": ("USD", "KRW", 1350.0),
        "EURUSD": ("EUR", "USD", 1.08),
    }
    c1, c2, c3 = st.columns(3)
    with c1:
        fx_pair   = st.selectbox("FX Pair", list(FX_PAIRS.keys()), key="fx_pair")
        base_ccy, quote_ccy, default_spot = FX_PAIRS[fx_pair]
        fx_spot   = st.number_input("Spot Rate", value=default_spot, format="%.4f", key="fx_spot")
    with c2:
        fx_rbase  = st.number_input(f"{base_ccy} Rate (annual)", value=0.05, step=0.005, format="%.3f", key="fx_rbase")
        fx_rquote = st.number_input(f"{quote_ccy} Rate (annual)", value=0.03, step=0.005, format="%.3f", key="fx_rquote")
        fx_sigma  = st.number_input("FX Volatility (σ)", value=0.06, step=0.005, format="%.3f", key="fx_sigma")
    with c3:
        fx_tenors = st.multiselect("Tenors", ["1M", "3M", "6M", "9M", "1Y"], default=["1M", "3M", "6M", "1Y"], key="fx_tenors")
        fx_n      = st.slider("Paths", 1000, 20000, 10000, step=1000, key="fx_n")

    if st.button("▶ Run FX Forward Simulation", key="fx_run"):
        with st.spinner("Simulating FX forward paths..."):
            try:
                res = mc_fx_forward.run_fx_forward_simulation(
                    base_ccy=base_ccy, quote_ccy=quote_ccy,
                    spot=fx_spot, r_base=fx_rbase, r_quote=fx_rquote,
                    sigma=fx_sigma, tenors=fx_tenors or ["1M", "3M", "6M", "1Y"],
                    n_paths=fx_n, seed=42
                )
                st.dataframe(res['summary_df'], use_container_width=True)
                for fig_key in ('forward_dist_fig', 'carry_fig', 'paths_fig', 'vol_sensitivity_fig'):
                    if fig_key in res and res[fig_key] is not None:
                        apply_plotly_theme(res[fig_key])
                        st.plotly_chart(res[fig_key], use_container_width=True)
            except Exception as e:
                st.error(f"FX forward simulation error: {e}")


def render_monte_carlo_tab():
    """Render the main Monte Carlo Simulation hub page."""
    st.title("🎲 Monte Carlo Simulation Hub")
    st.markdown("Run probabilistic paths, portfolio VAR, and FX forward simulations.")
    
    mc_tabs = st.tabs(["Price Paths", "Portfolio Risk", "Options Pricer", "FX Forward MC"])
    
    with mc_tabs[0]:
        render_gbm_paths()
        
    with mc_tabs[1]:
        render_portfolio_risk()
        
    with mc_tabs[2]:
        render_options_pricer()
        
    with mc_tabs[3]:
        render_fx_forward()


