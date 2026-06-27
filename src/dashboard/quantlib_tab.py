# -*- coding: utf-8 -*-
"""
QuantLib-powered Tab for Pikachu Dashboard.
"""

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import datetime as _dt
from datetime import datetime

from src.dashboard.utils import apply_plotly_theme

@st.fragment
def render_manual_curve_builder(sel_ccy, interp_label):
    """Isolated manual curve builder to prevent full page reload on rates editing."""
    _default_manual_rows = [
        {"tenor": "ON",  "rate_pct": 5.30, "instrument": "Deposit"},
        {"tenor": "1M",  "rate_pct": 5.25, "instrument": "Deposit"},
        {"tenor": "3M",  "rate_pct": 5.20, "instrument": "Deposit"},
        {"tenor": "6M",  "rate_pct": 5.10, "instrument": "Deposit"},
        {"tenor": "1Y",  "rate_pct": 4.90, "instrument": "Swap"},
        {"tenor": "2Y",  "rate_pct": 4.70, "instrument": "Swap"},
        {"tenor": "3Y",  "rate_pct": 4.60, "instrument": "Swap"},
        {"tenor": "5Y",  "rate_pct": 4.50, "instrument": "Swap"},
        {"tenor": "10Y", "rate_pct": 4.40, "instrument": "Swap"},
    ]
    if "ql_manual_rows" not in st.session_state:
        st.session_state["ql_manual_rows"] = _default_manual_rows

    st.markdown("**Edit rates below, then click Build Curve.**")
    edited_df = st.data_editor(
        pd.DataFrame(st.session_state["ql_manual_rows"]),
        column_config={
            "tenor":      st.column_config.TextColumn("Tenor", help="e.g. ON, 1M, 3M, 6M, 1Y, 2Y â€¦"),
            "rate_pct":   st.column_config.NumberColumn("Rate (%)", min_value=0.0, max_value=50.0, step=0.01, format="%.4f"),
            "instrument": st.column_config.SelectboxColumn("Instrument", options=["Deposit", "Swap"]),
        },
        num_rows="dynamic",
        use_container_width=True,
        key="ql_manual_editor",
    )
    st.session_state["ql_manual_rows"] = edited_df.to_dict("records")

    if st.button("ðŸ”¨ Build Curve", key="ql_build_btn_manual", type="primary"):
        with st.spinner("Building curve from manual inputâ€¦"):
            from src.dashboard.engines.rates_curve_engine import RatesCurveEngine
            engine = RatesCurveEngine()
            res = engine.build_manual_curve(sel_ccy, interp_label, st.session_state["ql_manual_rows"])
            
            if not res['success']:
                st.error(f"Curve build error: {res['msg']}")
            else:
                st.markdown(f"**{sel_ccy} Curve â€” {interp_label}**")
                st.dataframe(res['df'], use_container_width=True, hide_index=True)
                apply_plotly_theme(res['fig_z'])
                apply_plotly_theme(res['fig_d'])
                st.plotly_chart(res['fig_z'], use_container_width=True)
                st.plotly_chart(res['fig_d'], use_container_width=True)


@st.fragment
def render_vanilla_pricer(ql_opt):
    """Isolated vanilla options pricer to execute pricing without reloading the dashboard."""
    oc1, oc2, oc3 = st.columns(3)
    with oc1:
        spot = st.number_input("Spot", value=7.25, format="%.4f", key="opt_spot")
        strike = st.number_input("Strike", value=7.30, format="%.4f", key="opt_strike")
        option_type = st.selectbox("Type", ["call", "put"], key="opt_type")
    with oc2:
        val_date = st.date_input("Valuation Date", _dt.date.today(), key="opt_valdate")
        expiry = st.date_input("Expiry", _dt.date.today() + _dt.timedelta(days=90), key="opt_expiry")
        exercise_style = st.selectbox("Exercise", ["european", "american"], key="opt_exercise")
    with oc3:
        vol = st.number_input("Volatility (%)", value=8.5, format="%.2f", key="opt_vol") / 100
        rf = st.number_input("Risk-Free Rate (%)", value=5.25, format="%.2f", key="opt_rf") / 100
        div = st.number_input("Dividend / Foreign Rate (%)", value=2.5, format="%.2f", key="opt_div") / 100

    if st.button("Price Option", key="price_van_btn", type="primary"):
        try:
            result = ql_opt.van_opt(
                spot=spot, strike=strike, expiry=expiry, val_date=val_date,
                option_type=option_type, rf_rate=rf, vol_structure=vol, div_yield=div,
                exercise=exercise_style
            )
            g1, g2, g3, g4, g5 = st.columns(5)
            g1.metric("Price", f"{result.get('price', 0):.4f}")
            g2.metric("Delta", f"{result.get('delta', 0):.4f}")
            g3.metric("Gamma", f"{result.get('gamma', 0):.6f}")
            g4.metric("Theta (daily)", f"{result.get('theta', 0):.4f}")
            g5.metric("Vega", f"{result.get('vega', 0):.4f}")
        except Exception as e:
            st.error(f"Pricing error: {e}")


@st.fragment
def render_solved_iv(ql_opt):
    """Isolated IV solver fragment."""
    iv1, iv2 = st.columns(2)
    with iv1:
        iv_price = st.number_input("Market Price", value=0.1, format="%.4f", key="iv_price")
        iv_spot = st.number_input("Spot", value=7.25, format="%.4f", key="iv_spot")
        iv_strike = st.number_input("Strike", value=7.30, format="%.4f", key="iv_strike")
    with iv2:
        iv_val_dt = st.date_input("Valuation Date", _dt.date.today(), key="iv_val_dt")
        iv_expiry = st.date_input("Expiry", _dt.date.today() + _dt.timedelta(days=90), key="iv_expiry")
        iv_type = st.selectbox("Option Type", ["call", "put"], key="iv_type")
        iv_rf = st.number_input("RF Rate (%)", value=5.25, format="%.2f", key="iv_rf") / 100

    if st.button("Solve IV", key="solve_iv_btn", type="primary"):
        try:
            iv = ql_opt.calc_iv(
                target_price=iv_price, spot=iv_spot, strike=iv_strike,
                expiry=iv_expiry, val_date=iv_val_dt, option_type=iv_type,
                rf_rate=iv_rf
            )
            st.metric("Implied Volatility", f"{iv*100:.3f}%")
        except Exception as e:
            st.error(f"IV solve error: {e}")


def render_quantlib_tab():
    """QuantLib-powered IR curves, FX forward scanner, and options pricer."""
    try:
        import QuantLib as ql
    except ImportError:
        st.error("QuantLib not available. Activate the `b1` conda env and restart.")
        return

    from src.pricing.ql_rates import ql_rates
    from src.pricing.ql_opt import ql_opt
    from src.pricing.ir_curves import IRCurve, Currency, DataSource, MarketData, create_sample_market_data
    from src.core import api_bloomberg as bw

    st.title("ðŸ“ QuantLib Pricer")
    st.markdown("Interest rate curves, FX forward analytics, and options pricing â€” powered by QuantLib.")

    ql_t1, ql_t2, ql_t3, ql_t4, ql_t5, ql_t6 = st.tabs(["ðŸ“‰ IR Curves", "ðŸ’± FX Forward Scanner", "ðŸŽ¯ Options Pricer", "âš–ï¸ XVA / Cost Base", "ðŸŒ Cross-Pair Scanner", "ðŸ”„ Roll Monitor"])

    # â”€â”€ Tab 1: IR Curves â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    with ql_t1:
        st.subheader("Interest Rate Curve Builder")
        st.caption("Bootstrap deposit + swap rates into a QuantLib yield curve. Supports HKD, USD, CNH, EUR, SGD.")

        ccy_map = {"USD": Currency.USD, "HKD": Currency.HKD, "CNH": Currency.CNH, "EUR": Currency.EUR, "SGD": Currency.SGD}
        interp_map = {"Log-Linear (recommended)": "log_linear", "Linear": "linear", "Cubic": "cubic"}

        ic1, ic2, ic3 = st.columns(3)
        with ic1:
            sel_ccy = st.selectbox("Currency", list(ccy_map.keys()), key="ql_ccy")
        with ic2:
            interp_label = st.selectbox("Interpolation", list(interp_map.keys()), key="ql_interp")
        with ic3:
            data_mode = st.radio("Data Source", ["Sample Data", "Bloomberg Live", "Manual Input"], key="ql_datasrc")

        if data_mode == "Manual Input":
            render_manual_curve_builder(sel_ccy, interp_label)
        else:
            if st.button("ðŸ”¨ Build Curve", key="ql_build_btn", type="primary"):
                with st.spinner("Building curve..."):
                    from src.dashboard.engines.rates_curve_engine import RatesCurveEngine
                    engine = RatesCurveEngine()
                    res = engine.build_auto_curve(sel_ccy, interp_label, data_mode)

                    if not res['success']:
                        st.error(f"Curve build error: {res['msg']}")
                    else:
                        if res.get('fallback_msg'):
                            st.info(res['fallback_msg'])
                        st.dataframe(res['df_curve'], use_container_width=True, hide_index=True)
                        apply_plotly_theme(res['fig_c'])
                        st.plotly_chart(res['fig_c'], use_container_width=True)

                        st.markdown("**Forward Rate Matrix**")
                        if not res['df_fwd'].empty:
                            st.dataframe(res['df_fwd'], use_container_width=True, hide_index=True)

    # â”€â”€ Tab 2: FX Forward Scanner â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    with ql_t2:
        st.subheader("FX Forward Scanner")
        st.caption("Fetch FX forward points, compute implied yields vs SOFR benchmark and local rate benchmarks (HIBOR, SORA, ESTR), and identify asymmetric opportunities.")

        fs1, fs2, fs3, fs4, fs5 = st.columns([1, 1, 1, 1, 1])
        with fs1:
            fwd_pair = st.selectbox("FX Pair", ["USDCNH", "EURUSD", "GBPUSD", "USDJPY", "USDSGD", "USDKRW", "USDHKD", "AUDUSD", "NZDUSD", "USDEUR"], key="fwd_pair")
        with fs2:
            imply_leg = st.radio("Imply", ["quote", "base"], index=0, horizontal=True, key="fwd_imply", help="Which leg to imply the unknown rate for. 'quote' is standard (USD-quoted pairs). 'base' is for non-USD majors like EURGBP.")
        with fs3:
            turn_types_choice = st.multiselect(
                "Show turn types",
                options=["Month-End", "Quarter-End", "Year-End", "IMM", "Holiday"],
                default=["Month-End", "Quarter-End", "Year-End", "IMM", "Holiday"],
                key="fwd_turn_types",
                help="Calendar windows where seasonal flows distort forward points.",
            )
        with fs4:
            shock_spot_pct = st.slider("Spot Shock (%)", -10.0, 10.0, 0.0, 0.5, key="fwd_shock_spot")
        with fs5:
            shock_rate_bps = st.slider("Base Rate Shock (bps)", -200, 200, 0, 10, key="fwd_shock_rate")

        if st.button("ðŸ” Run Forward Scan", key="fwd_scan_btn", type="primary"):
            with st.spinner("Fetching data and running QuantLib analysis..."):
                try:
                    from src.dashboard.engines.fx_points_engine import FXPointsEngine
                    engine = FXPointsEngine()
                    res = engine.get_forward_scanner_analysis(
                        fwd_pair, shock_spot_pct, shock_rate_bps,
                        imply_leg=imply_leg,
                        turn_types=turn_types_choice if turn_types_choice else None,
                    )

                    if not res['success']:
                        st.warning(res['msg'])
                    else:
                        m1, m2, m3, m4 = st.columns(4)
                        m1.metric("Spot", f"{res['spot']:.4f}" + (f" ({shock_spot_pct:+.1f}%)" if shock_spot_pct != 0 else ""))
                        m2.metric("Base", res['base_info'])
                        m3.metric("Quote", res['quote_info'])

                        best_tenor, best_val = res['best_carry']
                        m4.metric("Best Carry Tenor", best_tenor, f"{best_val:.2f}%")

                        # Turn banner
                        if res.get('turn_banner'):
                            st.info(res['turn_banner'])

                        st.dataframe(res['df_styled'], use_container_width=True)

                        # SN/TN/ON caption
                        st.caption(res['sn_caption'])

                        if res['curve_signal'] and res['curve_signal'] != 'NEUTRAL':
                            sig_color = "#00c853" if res['curve_signal'] == 'FLATTENER' else "#ff1744"
                            st.markdown(
                                f"<div style='padding:8px 16px;background:{sig_color};color:white;border-radius:6px;"
                                f"font-weight:bold'>CURVE TRADE: {res['curve_signal']} â€” {fwd_pair} "
                                f"(Slope={res['curve_slope']}%, Z={res['slope_zscore']})</div>",
                                unsafe_allow_html=True
                            )

                        if res['fig_comp']:
                            apply_plotly_theme(res['fig_comp'])
                            st.plotly_chart(res['fig_comp'], use_container_width=True)

                        apply_plotly_theme(res['fig_yld'])
                        st.plotly_chart(res['fig_yld'], use_container_width=True)

                except Exception as e:
                    st.error(f"Scanner error: {e}")

    # â”€â”€ Tab 3: Options Pricer â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    with ql_t3:
        st.subheader("FX Options Pricer")
        st.caption("Price Vanilla, Digital, or Barrier FX options with QuantLib. Fetch live vol surface from Bloomberg.")

        opt_type_tabs = st.tabs(["Vanilla", "Vol Surface (BBG)", "Implied Volatility"])

        with opt_type_tabs[0]:  # Vanilla
            render_vanilla_pricer(ql_opt)

        with opt_type_tabs[1]:  # Vol Surface from Bloomberg
            st.markdown("**Fetch live FX vol surface (ATM + 25d RR + 25d BF) from Bloomberg**")
            vs1, vs2, vs3 = st.columns(3)
            with vs1:
                vol_pair = st.selectbox("Pair", ["USDCNH", "USDJPY", "EURUSD", "GBPUSD", "USDSGD"], key="vol_pair")
                vol_tenor = st.selectbox("Tenor", ["1M", "3M", "6M", "1Y"], key="vol_tenor")
            with vs2:
                vs_spot = st.number_input("Spot", value=7.25, format="%.4f", key="vs_spot")
                vs_expiry = st.date_input("Expiry", _dt.date.today() + _dt.timedelta(days=90), key="vs_expiry")
            with vs3:
                vs_rf = st.number_input("RF Rate (%)", value=5.25, format="%.2f", key="vs_rf") / 100
                vs_div = st.number_input("Foreign Rate (%)", value=2.5, format="%.2f", key="vs_div") / 100

            if st.button("Fetch Vol Surface", key="vol_surf_btn", type="primary"):
                with st.spinner("Fetching vol quotes from Bloomberg..."):
                    try:
                        surface = ql_opt.create_vol_surface_from_market(
                            pair=vol_pair, tenor=vol_tenor, spot=vs_spot,
                            expiry=vs_expiry, val_date=_dt.date.today(),
                            rf_rate=vs_rf, div_yield=vs_div, include_10d=True
                        )
                        st.success(f"âœ… Vol surface built for {vol_pair} {vol_tenor}")
                        st.info("Surface available â€” price options above by passing to ql_opt.van_opt()")
                    except Exception as e:
                        st.error(f"Vol surface error: {e}")

        with opt_type_tabs[2]:  # Implied Volatility
            render_solved_iv(ql_opt)

    # â”€â”€ Tab 4: XVA / Cost Base â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    with ql_t4:
        from src.risk.xva_engine import (
            trades_from_dicts,
            calc_saccr_portfolio, saccr_results_to_dicts,
            calc_fva_portfolio, fva_results_to_dicts,
            DEFAULT_SACCR_TRADES, DEFAULT_FVA_TRADES,
            RATING_RW,
        )

        st.subheader("âš–ï¸ XVA / Cost Base")
        st.caption(
            "SA-CCR (Basel III) capital charges and FVA (Funding Valuation Adjustment) "
            "for uncollateralised FX forwards and swaps. All values in USD millions."
        )

        xva_sec_a, xva_sec_b = st.tabs(["ðŸ¦ SA-CCR Calculator", "ðŸ’¸ FVA Calculator"])

        # â”€â”€ Section A: SA-CCR â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
        with xva_sec_a:
            st.markdown("#### SA-CCR â€” Standardised Approach for Counterparty Credit Risk")
            st.caption(
                "EAD = Î± Ã— (RC + PFE)  |  Î± = 1.4  |  SF_FX = 4%  |  Capital = EAD Ã— RW Ã— 8%"
            )

            if "xva_saccr_trades" not in st.session_state:
                st.session_state["xva_saccr_trades"] = DEFAULT_SACCR_TRADES.copy()

            rating_options = list(RATING_RW.keys())

            edited_saccr = st.data_editor(
                st.session_state["xva_saccr_trades"],
                num_rows="dynamic",
                use_container_width=True,
                key="saccr_editor",
                column_config={
                    "pair": st.column_config.TextColumn("FX Pair", help="e.g. EURUSD"),
                    "notional_usd": st.column_config.NumberColumn("Notional (USDmm)", min_value=0.0, format="%.2f"),
                    "maturity_days": st.column_config.NumberColumn("Maturity (days)", min_value=1, step=1),
                    "mtm": st.column_config.NumberColumn("MTM (USDmm)", format="%.4f"),
                    "collateral": st.column_config.NumberColumn("Collateral (USDmm)", min_value=0.0, format="%.4f"),
                    "counterparty_name": st.column_config.TextColumn("Counterparty"),
                    "counterparty_rating": st.column_config.SelectboxColumn(
                        "Rating", options=rating_options
                    ),
                    "carry_spread_bps": st.column_config.NumberColumn("Carry (bps)", format="%.1f"),
                },
            )
            st.session_state["xva_saccr_trades"] = edited_saccr

            if st.button("â–¶ Run SA-CCR", key="run_saccr_btn", type="primary"):
                try:
                    trades = trades_from_dicts(edited_saccr)
                    portfolio = calc_saccr_portfolio(trades)

                    sm1, sm2, sm3, sm4 = st.columns(4)
                    sm1.metric("Total RC (USDmm)", f"{portfolio.total_rc:.4f}")
                    sm2.metric("Total PFE (USDmm)", f"{portfolio.total_pfe:.4f}")
                    sm3.metric("Total EAD (USDmm)", f"{portfolio.total_ead:.4f}")
                    sm4.metric("Total Capital (USDmm)", f"{portfolio.total_capital:.4f}")

                    st.markdown("**Per-Trade Results**")
                    df_saccr = pd.DataFrame(saccr_results_to_dicts(portfolio.trades))
                    st.dataframe(
                        df_saccr.style.background_gradient(
                            cmap="Oranges", subset=["EAD (USDmm)", "Capital Charge (USDmm)"]
                        ),
                        use_container_width=True,
                        hide_index=True,
                    )

                    st.markdown("**EAD by Counterparty**")
                    fig_ead = go.Figure(go.Bar(
                        x=df_saccr["Counterparty"],
                        y=df_saccr["EAD (USDmm)"],
                        marker_color=[
                            "#ff1744" if v > 5 else "#ff9f1c" if v > 2 else "#00d2ff"
                            for v in df_saccr["EAD (USDmm)"]
                        ],
                        text=df_saccr["EAD (USDmm)"].apply(lambda x: f"{x:.3f}"),
                        textposition="outside",
                    ))
                    apply_plotly_theme(fig_ead)
                    fig_ead.update_layout(
                        height=380,
                        title="EAD by Counterparty (USDmm)",
                        xaxis_title="Counterparty",
                        yaxis_title="EAD (USDmm)"
                    )
                    st.plotly_chart(fig_ead, use_container_width=True)

                    fig_cap = go.Figure(go.Bar(
                        x=df_saccr["Counterparty"],
                        y=df_saccr["Capital Charge (USDmm)"],
                        marker_color="#7c4dff",
                        text=df_saccr["Capital Charge (USDmm)"].apply(lambda x: f"{x:.4f}"),
                        textposition="outside",
                        name="Capital Charge",
                    ))
                    apply_plotly_theme(fig_cap)
                    fig_cap.update_layout(
                        height=340,
                        title="Capital Charge by Counterparty (USDmm)",
                        xaxis_title="Counterparty",
                        yaxis_title="Capital Charge (USDmm)"
                    )
                    st.plotly_chart(fig_cap, use_container_width=True)

                except Exception as e:
                    st.error(f"SA-CCR error: {e}")

        # â”€â”€ Section B: FVA â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
        with xva_sec_b:
            st.markdown("#### FVA â€” Funding Valuation Adjustment")
            st.caption(
                "FVA â‰ˆ âˆ’funding_spread Ã— EPE_integral  |  EPE â‰ˆ |NPV| Ã— duration  |  "
                "All-in P&L = Carry + FVA"
            )

            fva_col1, fva_col2 = st.columns([1, 3])
            with fva_col1:
                funding_spread_bps = st.number_input(
                    "Funding Spread (bps)",
                    min_value=0.0,
                    max_value=500.0,
                    value=st.session_state.get("xva_funding_spread", 80.0),
                    step=5.0,
                    format="%.1f",
                    key="xva_funding_spread_input",
                    help="Own CDS spread + liquidity premium (bps)",
                )
                st.session_state["xva_funding_spread"] = funding_spread_bps
                st.caption(f"= {funding_spread_bps/100:.2f}% p.a. funding cost")

            if "xva_fva_trades" not in st.session_state:
                st.session_state["xva_fva_trades"] = DEFAULT_FVA_TRADES.copy()

            with fva_col2:
                st.markdown("**FX Forward Book**")

            edited_fva = st.data_editor(
                st.session_state["xva_fva_trades"],
                num_rows="dynamic",
                use_container_width=True,
                key="fva_editor",
                column_config={
                    "pair": st.column_config.TextColumn("FX Pair"),
                    "notional_usd": st.column_config.NumberColumn("Notional (USDmm)", min_value=0.0, format="%.2f"),
                    "maturity_days": st.column_config.NumberColumn("Tenor (days)", min_value=1, step=1),
                    "mtm": st.column_config.NumberColumn("MTM (USDmm)", format="%.4f"),
                    "collateral": st.column_config.NumberColumn("Collateral (USDmm)", min_value=0.0, format="%.4f"),
                    "counterparty_name": st.column_config.TextColumn("Counterparty"),
                    "counterparty_rating": st.column_config.SelectboxColumn(
                        "Rating", options=list(RATING_RW.keys())
                    ),
                    "carry_spread_bps": st.column_config.NumberColumn("Carry (bps)", format="%.1f"),
                },
            )
            st.session_state["xva_fva_trades"] = edited_fva

            if st.button("â–¶ Run FVA", key="run_fva_btn", type="primary"):
                try:
                    trades = trades_from_dicts(edited_fva)
                    portfolio_fva = calc_fva_portfolio(trades, funding_spread_bps)

                    fm1, fm2, fm3 = st.columns(3)
                    fm1.metric(
                        "Total Carry (USDmm)",
                        f"{portfolio_fva.total_carry:.4f}",
                        help="Gross carry P&L before funding cost",
                    )
                    fm2.metric(
                        "Total FVA (USDmm)",
                        f"{portfolio_fva.total_fva:.4f}",
                        delta=f"{portfolio_fva.total_fva:.4f}",
                        delta_color="inverse",
                        help="Funding cost (negative = cost to fund)",
                    )
                    fm3.metric(
                        "All-in P&L (USDmm)",
                        f"{portfolio_fva.total_allin:.4f}",
                        delta_color="normal",
                    )

                    st.markdown("**Per-Trade FVA Results**")
                    df_fva = pd.DataFrame(fva_results_to_dicts(portfolio_fva.trades))
                    st.dataframe(
                        df_fva.style.background_gradient(
                            cmap="RdYlGn", subset=["All-in P&L (USDmm)"]
                        ),
                        use_container_width=True,
                        hide_index=True,
                    )

                    st.markdown("**Carry vs FVA by Trade**")
                    bar_colors_carry = ["#00c853" if r.carry_usd >= 0 else "#ff1744"
                                        for r in portfolio_fva.trades]
                    bar_colors_fva   = ["#ff6d00"] * len(portfolio_fva.trades)
                    bar_colors_allin = ["#00c853" if r.allin_pnl >= 0 else "#ff1744"
                                        for r in portfolio_fva.trades]

                    labels = [r.pair for r in portfolio_fva.trades]

                    fig_fva = go.Figure()
                    fig_fva.add_trace(go.Bar(
                        name="Carry P&L",
                        x=labels,
                        y=[r.carry_usd for r in portfolio_fva.trades],
                        marker_color=bar_colors_carry,
                        text=[f"{r.carry_usd:.4f}" for r in portfolio_fva.trades],
                        textposition="outside",
                    ))
                    fig_fva.add_trace(go.Bar(
                        name="FVA Cost",
                        x=labels,
                        y=[r.fva_usd for r in portfolio_fva.trades],
                        marker_color=bar_colors_fva,
                        text=[f"{r.fva_usd:.4f}" for r in portfolio_fva.trades],
                        textposition="outside",
                    ))
                    fig_fva.add_trace(go.Bar(
                        name="All-in P&L",
                        x=labels,
                        y=[r.allin_pnl for r in portfolio_fva.trades],
                        marker_color=bar_colors_allin,
                        text=[f"{r.allin_pnl:.4f}" for r in portfolio_fva.trades],
                        textposition="outside",
                    ))
                    apply_plotly_theme(fig_fva)
                    fig_fva.update_layout(
                        barmode="group",
                        height=420,
                        title=f"Carry vs FVA vs All-in P&L (funding spread = {funding_spread_bps:.0f} bps)",
                        xaxis_title="FX Pair",
                        yaxis_title="P&L (USDmm)",
                        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                    )
                    fig_fva.add_hline(y=0, line_dash="dash", line_color="grey", line_width=1)
                    st.plotly_chart(fig_fva, use_container_width=True)

                    st.markdown("**Break-even Carry Analysis**")
                    be_rows = [
                        {
                            "Pair": r.pair,
                            "Current Carry (bps)": round(r.carry_spread_bps, 1),
                            "Break-even Carry (bps)": round(r.breakeven_carry_bps, 1),
                            "Excess Carry (bps)": round(r.carry_spread_bps - r.breakeven_carry_bps, 1),
                            "Status": "âœ… Profitable" if r.carry_spread_bps >= r.breakeven_carry_bps else "âŒ FVA exceeds carry",
                        }
                        for r in portfolio_fva.trades
                    ]
                    st.dataframe(pd.DataFrame(be_rows), use_container_width=True, hide_index=True)

                except Exception as e:
                    st.error(f"FVA error: {e}")

    # â”€â”€ Tab 5: Cross-Pair Scanner â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    with ql_t5:
        st.subheader("ðŸŒ Cross-Pair Forward Scanner")
        st.caption("Run the forward scanner across multiple FX pairs simultaneously and surface the best opportunities.")

        from src.strategies.fwdscanner import run_cross_pair_scan

        xp_pairs_input = st.text_input("FX Pairs (comma-separated)",
                                       value="USDCNH, USDHKD, USDJPY, USDSGD, USDKRW",
                                       key="xp_pairs")
        xp_pairs = [p.strip() for p in xp_pairs_input.split(",") if p.strip()]

        if st.button("ðŸš€ Run Cross-Pair Scan", key="xp_scan_btn", type="primary"):
            with st.spinner(f"Scanning {len(xp_pairs)} pairs... this may take a while."):
                try:
                    df_xp = run_cross_pair_scan(xp_pairs)
                    if df_xp is not None and not df_xp.empty:
                        styled_xp = df_xp.style
                        if "Best Carry (%)" in df_xp.columns:
                            styled_xp = styled_xp.background_gradient(cmap="RdYlGn", subset=["Best Carry (%)"])
                        if "Best Carry-to-Risk" in df_xp.columns:
                            styled_xp = styled_xp.background_gradient(cmap="RdYlGn", subset=["Best Carry-to-Risk"])

                        st.dataframe(styled_xp, use_container_width=True, hide_index=True)

                        xc1, xc2, xc3, xc4 = st.columns(4)
                        xc1.metric("Pairs Scanned", len(df_xp))
                        xc2.metric("Pairs with BUY Signals",
                                   df_xp["BUY Signals"].astype(str).str.len().gt(0).sum() if "BUY Signals" in df_xp.columns else 0)
                        xc3.metric("Best Carry Pair",
                                   df_xp.loc[df_xp["Best Carry (%)"].idxmax(), "Pair"] if "Best Carry (%)" in df_xp.columns else "",
                                   f"{df_xp['Best Carry (%)'].max():.2f}%")
                        xc4.metric("Best Carry-to-Risk Pair",
                                   df_xp.loc[df_xp["Best Carry-to-Risk"].idxmax(), "Pair"] if "Best Carry-to-Risk" in df_xp.columns else "",
                                   f"{df_xp['Best Carry-to-Risk'].max():.2f}")

                        if "Best Carry (%)" in df_xp.columns and "Pair" in df_xp.columns:
                            valid = df_xp.dropna(subset=["Best Carry (%)"])
                            if not valid.empty:
                                fig_xp = go.Figure(data=[go.Bar(
                                    x=valid["Pair"], y=valid["Best Carry (%)"],
                                    marker_color=["#00c853" if v > 0 else "#ff1744" for v in valid["Best Carry (%)"]],
                                    text=valid["Best Carry Tenor"],
                                    textposition="outside",
                                )])
                                apply_plotly_theme(fig_xp)
                                fig_xp.update_layout(
                                    title="Best Carry Spread by Pair", height=350,
                                    yaxis_title="Carry Spread (%)"
                                )
                                st.plotly_chart(fig_xp, use_container_width=True)

                        if "Curve Signal" in df_xp.columns:
                            cs_pairs = df_xp[df_xp["Curve Signal"].isin(["FLATTENER", "STEEPENER"])]
                            if not cs_pairs.empty:
                                for d in cs_pairs.to_dict(orient="records"):
                                    c = "#00c853" if d["Curve Signal"] == "FLATTENER" else "#ff1744"
                                    st.markdown(
                                        f"<div style='padding:6px 14px;background:{c};color:white;"
                                        f"border-radius:4px;margin:2px 0;font-weight:bold'>"
                                        f"CURVE {d['Curve Signal']}: {d['Pair']} (Slope={d['Curve Slope (12M-1M)']})</div>",
                                        unsafe_allow_html=True
                                    )

                        errors = df_xp[df_xp.get("Error", "").astype(bool)]
                        if not errors.empty:
                            with st.expander(f"âš ï¸ Errors ({len(errors)} pairs)"):
                                st.dataframe(errors[["Pair", "Error"]], use_container_width=True, hide_index=True)
                    else:
                        st.warning("No results returned.")
                except Exception as e:
                    st.error(f"Cross-pair scan error: {e}")

    # â”€â”€ Tab 6: Roll Monitor â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    with ql_t6:
        st.subheader("ðŸ”„ FX Roll Monitor")
        st.caption("Time-series comparison: for each historical forward observation, sum the roll tenor points over the same calendar period "
                   "the forward covered. Shows when rolling short-dated tenors (TN, ON, SN) was cheaper or more expensive than locking in.")

        rm1, rm2, rm3, rm4 = st.columns([1, 1, 1, 1])
        with rm1:
            rm_pair = st.selectbox("Pair", ["USDCNH", "EURUSD", "GBPUSD", "USDJPY", "USDSGD", "USDKRW", "USDHKD", "AUDUSD", "NZDUSD"], key="rm_pair")
        with rm2:
            rm_target = st.selectbox("Target Tenor", ["1W", "2W", "1M", "3M", "6M", "12M"], index=0, key="rm_target")
        with rm3:
            rm_roll = st.selectbox("Roll Tenor", ["TN", "ON", "SN", "1W"], index=0, key="rm_roll")
        with rm4:
            rm_lookback = st.slider("Lookback", 90, 365, 180, key="rm_lookback")

        if st.button("ðŸ”„ Compute Roll Analysis", key="rm_btn", type="primary"):
            with st.spinner("Fetching historical forward & roll data + settlement dates..."):
                try:
                    from src.dashboard.engines.roll_monitor_engine import RollMonitorEngine
                    engine = RollMonitorEngine()
                    
                    res = engine.get_single_roll_analysis(rm_pair, rm_target, rm_roll, rm_lookback)
                    
                    if not res['success']:
                        st.warning(res['msg'])
                    else:
                        st.success(f"Spot: {res['spot']:.4f}  |  {res['quote_ccy']}  |  "
                                   f"Target: {rm_target}  |  Roll: {rm_roll}  |  "
                                   f"Obs: {len(res['df_complete'])}  |  "
                                   f"Period: spot â†’ spot+{res['period_days']}d")

                        if res['last_metrics']:
                            m = res['last_metrics']
                            mc1, mc2, mc3, mc4 = st.columns(4)
                            mc1.metric("Latest Quoted Pts", f"{m['quoted_pts']:.2f}")
                            mc2.metric("Latest Realized Pts", f"{m['realized_pts']:.2f}")
                            mc3.metric("Diff (bps)", f"{m['diff_bps']:.1f}",
                                       delta=f"{'Cheaper to roll' if m['diff_bps'] > 0 else 'Cheaper to lock'}")
                            mc4.metric("Roll Adv (pts)", f"{m['roll_adv']:.2f}")

                        df_latest = res['df_latest']
                        st.markdown(f"**Last {len(df_latest)} Completed Periods**")
                        disp_cols = ["Spot Date", "Maturity Date", "Days", "N Roll Obs",
                                     "Quoted Pts", "Realized Pts", "Diff (bps)", "Roll Adv (pts)"]
                        avail = [c for c in disp_cols if c in df_latest.columns]
                        styled = df_latest[avail].style
                        if "Diff (bps)" in df_latest.columns:
                            styled = styled.background_gradient(cmap="RdYlGn", subset=["Diff (bps)"])
                        st.dataframe(styled, use_container_width=True)

                        df_complete = res['df_complete']
                        if "Diff (bps)" in df_complete.columns and len(df_complete) > 1:
                            d = df_complete["Diff (bps)"].dropna()
                            colors = ["#00c853" if v > 0 else "#ff1744" for v in d]
                            fig_rm = go.Figure(data=[go.Bar(x=d.index, y=d.values, marker_color=colors)])
                            apply_plotly_theme(fig_rm)
                            fig_rm.update_layout(
                                title=f"{rm_pair} {rm_target} â€” Diff (bps): {'positive = rolling cheaper' if rm_roll else ''}",
                                yaxis_title="Diff (bps)", height=300,
                            )
                            fig_rm.add_hline(y=0, line_dash="dot", line_color="grey")
                            st.plotly_chart(fig_rm, use_container_width=True)

                            if len(d) >= 20:
                                d_ma = d.rolling(20).mean()
                                fig_ma = go.Figure()
                                fig_ma.add_trace(go.Scatter(x=d.index, y=d.values, mode='markers',
                                                            name='Diff (bps)', marker=dict(size=3, color='#78909c')))
                                fig_ma.add_trace(go.Scatter(x=d_ma.index, y=d_ma.values, mode='lines',
                                                            name='20-period MA', line=dict(color='#ff9f1c', width=2)))
                                apply_plotly_theme(fig_ma)
                                fig_ma.update_layout(
                                    title=f"{rm_pair} {rm_target} â€” Diff (bps) with 20-period MA",
                                    yaxis_title="Diff (bps)", height=300,
                                )
                                fig_ma.add_hline(y=0, line_dash="dot", line_color="grey")
                                st.plotly_chart(fig_ma, use_container_width=True)

                            avg_diff = d.mean()
                            pos_pct = (d > 0).mean() * 100
                            st.caption(f"Avg Diff: {avg_diff:.1f} bps  |  Rolling cheaper {pos_pct:.0f}% of the time  |  "
                                       f"Last 20: {d.tail(20).mean():.1f} bps avg")

                        st.markdown("---")
                        st.markdown("#### Multi-Tenor Roll Comparison")
                        st.caption("Latest completed period for each tenor â€” Quoted vs Realized premium and profitability")

                        multi_res = engine.get_multi_tenor_analysis(rm_pair, rm_roll, rm_lookback)
                        if multi_res['success']:
                            df_multi = multi_res['df_multi']
                            
                            fig_multi = go.Figure()
                            fig_multi.add_trace(go.Bar(x=df_multi.index, y=df_multi['Quoted Prem (%)'],
                                                       name='Quoted Premium', marker_color='#00d2ff'))
                            fig_multi.add_trace(go.Bar(x=df_multi.index, y=df_multi['Realized Prem (%)'],
                                                       name=f'Realized via {rm_roll}', marker_color='#ff9f1c'))
                            apply_plotly_theme(fig_multi)
                            fig_multi.update_layout(
                                title=f"{rm_pair} â€” Quoted vs Realized Premium by Tenor (Roll={rm_roll})",
                                yaxis_title="Premium (%)", height=350, barmode='group',
                            )
                            st.plotly_chart(fig_multi, use_container_width=True)

                            fig_md = go.Figure(data=[go.Bar(
                                x=df_multi.index, y=df_multi['Diff (bps)'],
                                marker_color=["#00c853" if v > 0 else "#ff1744" for v in df_multi['Diff (bps)']]
                            )])
                            apply_plotly_theme(fig_md)
                            fig_md.update_layout(
                                title=f"Roll Profitability: Diff(bps) by Tenor â€” positive = rolling cheaper",
                                yaxis_title="Diff (bps)", height=280,
                            )
                            fig_md.add_hline(y=0, line_dash="dot", line_color="grey")
                            st.plotly_chart(fig_md, use_container_width=True)

                            st.dataframe(df_multi.style.background_gradient(cmap="RdYlGn", subset=['Diff (bps)']),
                                         use_container_width=True)
                        else:
                            st.warning(multi_res['msg'])

                except Exception as e:
                    st.error(f"Roll monitor error: {e}")
