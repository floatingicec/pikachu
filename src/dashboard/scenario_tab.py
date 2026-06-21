# -*- coding: utf-8 -*-
"""
Scenario Planning & Trade Optimization Tab for Pikachu Dashboard.
"""

import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import copy
from datetime import datetime, date

from src.risk.scenario_engine import ScenarioShock, TradeIdea
from src.risk.scenario_optimizer import rank_trades
from src.pricing.ir_curves import (
    CurveSet, DataSource, Currency,
    build_all_curves, get_interest_rate_differential
)
from src.dashboard.utils import apply_plotly_theme

def render_scenario_tab():
    st.title("🔮 Scenario Planning & Trade Optimization")
    
    # Initialize session state
    if "scenarios" not in st.session_state:
        st.session_state.scenarios = []
    if "trades" not in st.session_state:
        st.session_state.trades = []
    if "curve_set" not in st.session_state:
        st.session_state.curve_set = None
    if "curve_df" not in st.session_state:
        st.session_state.curve_df = None

    # Main tabs
    tab1, tab2, tab3, tab4 = st.tabs(["Scenario Builder", "Trade Ideas", "Results", "IR Curves"])

    # ── TAB 1: SCENARIO BUILDER ──
    with tab1:
        st.subheader("Define Market Scenarios")

        st.markdown("### 📋 Pre-Loaded Tail Scenarios")
        st.caption("Click to instantly load a predefined tail risk scenario.")

        preset_cols = st.columns(4)
        presets = [
            {
                "label": "🇨🇳 China Hard Landing",
                "prob": 0.15,
                "shocks": {"USD_CNH": 5.0, "US10Y_bps": -50.0, "SPX": -15.0, "XAU": 10.0},
            },
            {
                "label": "🏦 Fed Panic Easing",
                "prob": 0.20,
                "shocks": {"USD_CNH": -3.0, "US10Y_bps": -80.0, "SPX": 8.0, "XAU": 15.0},
            },
            {
                "label": "🌍 Global Recession",
                "prob": 0.25,
                "shocks": {"USD_CNH": 2.0, "US10Y_bps": -100.0, "SPX": -20.0, "XAU": 12.0},
            },
            {
                "label": "💥 FX Liquidity Crisis",
                "prob": 0.10,
                "shocks": {"USD_CNH": 8.0, "US10Y_bps": 30.0, "SPX": -25.0, "XAU": 20.0},
            },
        ]
        for idx, preset in enumerate(presets):
            with preset_cols[idx]:
                if st.button(preset["label"], key=f"preset_{idx}", use_container_width=True):
                    scenario = ScenarioShock(name=preset["label"], probability=preset["prob"], shocks=preset["shocks"])
                    st.session_state.scenarios.append(scenario)
                    st.success(f"Loaded: {preset['label']}")

        st.markdown("---")

        col1, col2 = st.columns([2, 1])
        with col1:
            scenario_name = st.text_input("Scenario name", key="scen_name")
        with col2:
            scenario_prob = st.slider("Probability", 0.0, 1.0, 0.25, key="scen_prob")

        st.markdown("#### Asset Shocks")
        shock_cols = st.columns(4)
        shocks = {}
        assets = ["USD_CNH", "US10Y_bps", "SPX", "XAU"]
        for i, asset in enumerate(assets):
            with shock_cols[i % 4]:
                shock_val = st.number_input(f"{asset}", value=0.0, step=0.01, key=f"shock_{asset}")
                shocks[asset] = shock_val

        if st.button("Add Scenario"):
            if scenario_name:
                scenario = ScenarioShock(name=scenario_name, probability=scenario_prob, shocks=shocks)
                st.session_state.scenarios.append(scenario)
                st.success(f"Added: {scenario_name}")

        if st.session_state.scenarios:
            st.markdown("#### Active Scenarios")
            total_prob = sum(s.probability for s in st.session_state.scenarios)
            prob_warning = f"⚠️ Total probability: {total_prob:.2f}" if abs(total_prob - 1.0) > 0.01 else f"✅ Total probability: {total_prob:.2f}"
            st.caption(prob_warning)

            for i, s in enumerate(st.session_state.scenarios):
                col1, col2 = st.columns([4, 1])
                with col1:
                    st.write(f"**{s.name}** ({s.probability:.1%}) — {s.shocks}")
                with col2:
                    if st.button("Delete", key=f"del_scen_{i}"):
                        st.session_state.scenarios.pop(i)
                        st.rerun()

    # ── TAB 2: TRADE IDEAS ──
    with tab2:
        st.subheader("Add Trade Ideas")

        col1, col2, col3 = st.columns(3)
        with col1:
            trade_name = st.text_input("Trade name", key="trade_name")
        with col2:
            instrument = st.selectbox("Instrument", ["USD_CNH", "US10Y_bps", "SPX", "XAU", "EURUSD", "USDJPY"], key="instrument")
        with col3:
            asset_class = st.selectbox("Asset class", ["fx", "rates", "equity", "commodity"], key="asset_class")

        col1, col2, col3 = st.columns(3)
        with col1:
            direction = st.radio("Direction", [1, -1], format_func=lambda x: "Long" if x == 1 else "Short", key="direction")
        with col2:
            notional = st.number_input("Notional (USD)", value=1000000, step=100000, key="notional")
        with col3:
            sensitivity = st.number_input("Sensitivity", value=1.0, step=0.1, key="sensitivity")

        if st.button("Add Trade"):
            if trade_name:
                trade = TradeIdea(name=trade_name, instrument=instrument, asset_class=asset_class, 
                                direction=direction, notional=notional, sensitivity=sensitivity)
                st.session_state.trades.append(trade)
                st.success(f"Added: {trade_name}")

        if st.session_state.trades:
            st.markdown("#### Active Trades")
            for i, t in enumerate(st.session_state.trades):
                col1, col2 = st.columns([4, 1])
                with col1:
                    dir_str = "Long" if t.direction == 1 else "Short"
                    st.write(f"**{t.name}** — {dir_str} {t.instrument} @ ${t.notional:,.0f}")
                with col2:
                    if st.button("Delete", key=f"del_trade_{i}"):
                        st.session_state.trades.pop(i)
                        st.rerun()

    # ── TAB 3: RESULTS ──
    with tab3:
        st.subheader("Trade Rankings")

        if st.session_state.scenarios and st.session_state.trades:
            total_prob = sum(s.probability for s in st.session_state.scenarios)
            normalized_scenarios = []
            for s in st.session_state.scenarios:
                s_copy = copy.copy(s)
                s_copy.probability /= total_prob
                normalized_scenarios.append(s_copy)

            df_results = rank_trades(st.session_state.trades, normalized_scenarios)

            if not df_results.empty:
                best_trade = df_results.iloc[0]
                col1, col2, col3 = st.columns(3)
                col1.metric("Best Trade", best_trade["Trade"], f"Sharpe: {best_trade['Scenario Sharpe']:.2f}")
                col2.metric("E[P&L]", f"${best_trade['E[P&L]']:,.0f}")
                col3.metric("P&L Std", f"${best_trade['P&L Std']:,.0f}")

            st.markdown("---")

            st.markdown("#### Ranked Trades")
            display_df = df_results[["Trade", "E[P&L]", "P&L Std", "Scenario Sharpe", "Best Scenario"]].copy()
            display_df["E[P&L]"] = display_df["E[P&L]"].apply(lambda x: f"${x:,.0f}")
            display_df["P&L Std"] = display_df["P&L Std"].apply(lambda x: f"${x:,.0f}")
            display_df["Scenario Sharpe"] = display_df["Scenario Sharpe"].apply(lambda x: f"{x:.2f}")
            st.dataframe(display_df, width='stretch')

            st.markdown("---")

            st.markdown("#### P&L Heatmap (Trades × Scenarios)")
            heatmap_data = [
                list(res.pnl_by_scenario.values())
                for res in df_results["_result"]
            ]

            fig = go.Figure(data=go.Heatmap(
                z=heatmap_data,
                x=[s.name for s in st.session_state.scenarios],
                y=df_results["Trade"],
                colorscale="RdYlGn",
                text=[[f"${v:,.0f}" for v in row] for row in heatmap_data],
                texttemplate="%{text}",
                textfont={"size": 10}
            ))
            apply_plotly_theme(fig)
            fig.update_layout(height=400, xaxis_title="Scenario", yaxis_title="Trade")
            st.plotly_chart(fig, width='stretch')

            st.markdown("#### Scenario Sharpe Ranking")
            fig_bar = go.Figure(data=go.Bar(
                x=df_results["Trade"],
                y=df_results["Scenario Sharpe"],
                marker_color=["green" if x > 0 else "red" for x in df_results["Scenario Sharpe"]]
            ))
            apply_plotly_theme(fig_bar)
            fig_bar.update_layout(height=400, xaxis_title="Trade", yaxis_title="Scenario Sharpe")
            st.plotly_chart(fig_bar, width='stretch')
        else:
            st.warning("Add scenarios and trades to see results")

    # ── TAB 4: IR CURVES ──
    with tab4:
        st.subheader("Interest Rate Curves - HKD, USD, CNH, EUR, SGD")

        col1, col2, col3 = st.columns([1, 1, 1])

        with col1:
            data_source = st.selectbox(
                "Data Source",
                ["Sample (Testing)", "Bloomberg API", "SQL Database", "CSV Files"],
                index=0,
                key="ir_source"
            )

        with col2:
            ir_val_date = st.date_input("Valuation Date", value=date.today(), key="ir_date")

        with col3:
            interpolation = st.selectbox(
                "Interpolation",
                ["log_linear", "linear", "cubic"],
                index=0,
                key="ir_interp"
            )

        build_button = st.button("🔄 Build Curves", type="primary", key="build_curves")

        if build_button:
            with st.spinner("Building curves..."):
                try:
                    source_map = {
                        "Sample (Testing)": DataSource.SAMPLE,
                        "Bloomberg API": DataSource.BLOOMBERG_API,
                        "SQL Database": DataSource.SQL,
                        "CSV Files": DataSource.CSV,
                    }
                    source = source_map[data_source]

                    curves = build_all_curves(
                        source=source,
                        val_date=ir_val_date,
                        sql_connection="mssql+pyodbc://..." if source == DataSource.SQL else None,
                        csv_path="./csv" if source == DataSource.CSV else None
                    )

                    st.session_state.curve_set = curves
                    st.session_state.curve_df = curves.get_all_curves_dataframe()
                    st.session_state.curve_last_run = datetime.now()

                    st.success("Curves built successfully!")
                except Exception as e:
                    st.error(f"Error building curves: {e}")
                    st.session_state.curve_set = None

        if st.session_state.curve_set is not None:
            curves = st.session_state.curve_set

            currencies = list(curves.curves.keys())
            selected_ccys = st.multiselect(
                "Select Currencies to Display",
                options=currencies,
                default=currencies,
                format_func=lambda x: x.value,
                key="ir_ccy_select"
            )

            color_map = {
                Currency.HKD: "#1f77b4",
                Currency.USD: "#ff7f0e",
                Currency.CNH: "#2ca02c",
                Currency.EUR: "#d62728",
                Currency.SGD: "#9467bd",
            }

            tenors_list = ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "30Y"]

            st.markdown("### Zero Rate Curves")

            fig_zero = go.Figure()
            for ccy in selected_ccys:
                curve = curves.get_curve(ccy)
                if curve:
                    zero_rates = []
                    for tenor in tenors_list:
                        try:
                            rate = curve.get_zero_rate_tenor(tenor) * 100
                            zero_rates.append(rate)
                        except Exception:
                            zero_rates.append(None)

                    fig_zero.add_trace(go.Scatter(
                        x=tenors_list,
                        y=zero_rates,
                        mode="lines+markers",
                        name=ccy.value,
                        line=dict(color=color_map.get(ccy, None), width=2),
                        marker=dict(size=8),
                        hovertemplate=f"{ccy.value}: %{{y:.4f}}%<extra></extra>",
                    ))

            apply_plotly_theme(fig_zero)
            fig_zero.update_layout(
                height=450,
                xaxis_title="Tenor",
                yaxis_title="Zero Rate (%)",
                legend_title="Currency",
                hovermode="x unified",
            )
            st.plotly_chart(fig_zero, width='stretch')

            st.markdown("### Forward Rates")

            fwd_matrix = curves.get_forward_rates_matrix(tenors_list)

            fig_fwd = go.Figure()
            for ccy in selected_ccys:
                row = fwd_matrix[fwd_matrix["Currency"] == ccy.value]
                if not row.empty:
                    fwd_cols = [col for col in fwd_matrix.columns if col.startswith("Fwd_")]
                    fwd_values = row[fwd_cols].values[0]

                    fig_fwd.add_trace(go.Scatter(
                        x=tenors_list,
                        y=fwd_values,
                        mode="lines+markers",
                        name=ccy.value,
                        line=dict(color=color_map.get(ccy, None), width=2),
                        marker=dict(size=8),
                    ))

            apply_plotly_theme(fig_fwd)
            fig_fwd.update_layout(
                height=400,
                xaxis_title="Tenor",
                yaxis_title="Forward Rate (%)",
                legend_title="Currency",
                hovermode="x unified",
            )
            st.plotly_chart(fig_fwd, width='stretch')

            col_diff, col_carry = st.columns(2)

            with col_diff:
                st.markdown("### IR Differentials (vs USD)")
                diff_data = []
                for ccy in currencies:
                    if ccy != Currency.USD:
                        try:
                            diff_1y = get_interest_rate_differential(curves, Currency.USD, ccy, "1Y") * 100
                            diff_5y = get_interest_rate_differential(curves, Currency.USD, ccy, "5Y") * 100
                            diff_10y = get_interest_rate_differential(curves, Currency.USD, ccy, "10Y") * 100
                            diff_data.append({
                                "Currency": ccy.value,
                                "1Y (%)": f"{diff_1y:+.4f}",
                                "5Y (%)": f"{diff_5y:+.4f}",
                                "10Y (%)": f"{diff_10y:+.4f}",
                            })
                        except Exception:
                            diff_data.append({"Currency": ccy.value, "1Y (%)": "N/A", "5Y (%)": "N/A", "10Y (%)": "N/A"})

                if diff_data:
                    st.dataframe(pd.DataFrame(diff_data), width='stretch', hide_index=True)

            with col_carry:
                st.markdown("### Carry Trade Matrix (1Y)")
                carry_matrix = []
                for ccy1 in currencies:
                    row = {"Currency": ccy1.value}
                    for ccy2 in currencies:
                        if ccy1 != ccy2:
                            try:
                                diff = get_interest_rate_differential(curves, ccy1, ccy2, "1Y") * 100
                                row[ccy2.value] = round(diff, 2)
                            except Exception:
                                row[ccy2.value] = None
                        else:
                            row[ccy2.value] = 0.0
                    carry_matrix.append(row)

                carry_df = pd.DataFrame(carry_matrix).set_index("Currency")

                fig_heatmap = go.Figure(data=go.Heatmap(
                    z=carry_df.values,
                    x=carry_df.columns,
                    y=carry_df.index,
                    colorscale="RdYlGn",
                    center=dict(z=0),
                    text=carry_df.values,
                    texttemplate="%{text:.2f}%",
                    textfont={"size": 10},
                    hovertemplate="Long %{y} vs %{x}: %{text:.2f}%<extra></extra>",
                ))
                apply_plotly_theme(fig_heatmap)
                fig_heatmap.update_layout(height=350, margin=dict(l=100, r=50))
                st.plotly_chart(fig_heatmap, width='stretch')

            st.markdown("### Detailed Curve Data")
            if st.session_state.curve_df is not None:
                display_df = st.session_state.curve_df[
                    st.session_state.curve_df["Currency"].isin([ccy.value for ccy in selected_ccys])
                ].copy()

                display_df["ZeroRatePct"] = display_df["ZeroRatePct"].apply(lambda x: f"{x:.4f}")
                display_df["ForwardRatePct"] = display_df["ForwardRatePct"].apply(lambda x: f"{x:.4f}")
                display_df["DiscountFactor"] = display_df["DiscountFactor"].apply(lambda x: f"{x:.6f}")

                st.dataframe(
                    display_df[["Currency", "Tenor", "ZeroRatePct", "ForwardRatePct", "DiscountFactor"]],
                    width='stretch',
                    hide_index=True
                )

            if st.session_state.get("curve_last_run"):
                st.caption(f"Curves built: {st.session_state.curve_last_run.strftime('%Y-%m-%d %H:%M:%S')}")
        else:
            st.info("Click '🔄 Build Curves' to generate interest rate curves.")

            st.markdown("""
            **Supported Currencies:** HKD, USD, CNH, EUR, SGD

            **Data Sources:**
            - Sample: Hypothetical rates for testing
            - Bloomberg API: Real-time market data
            - SQL Database: Pre-stored rates
            - CSV Files: Manual rate loading
            """)
