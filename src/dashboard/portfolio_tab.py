import streamlit as st
import pandas as pd
import plotly.express as px
from src.dashboard.engines.portfolio_engine import PortfolioEngine
from src.core.alert_engine import AlertEngine


def _fmt_money(x):
    try:
        return f"${x:,.2f}"
    except Exception:
        return x


def render_portfolio_tab():
    st.header("💼 Portfolio Management")

    engine = PortfolioEngine()
    alert_engine = AlertEngine()

    from src.core.llm_providers import ProviderConfig
    from src.core.agent_graph import run_agent_graph


    portfolios_df = engine.get_portfolios()
    if portfolios_df is None or portfolios_df.empty:
        st.error("No portfolios available — could not read `portfolios` table from pikachu_v2.")
        return

    portfolio_names = portfolios_df["name"].tolist()
    selected_portfolio = st.selectbox("Select Portfolio", portfolio_names)
    portfolio_id = int(
        portfolios_df.loc[portfolios_df["name"] == selected_portfolio, "portfolio_id"].values[0]
    )

    tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs(["Blotter", "P&L Dashboard", "Risk Monitor", "Trade Journal", "Optimizer", "AI Analyst"])

    # --- Blotter Tab ---
    with tab1:
        st.subheader("Current Positions (Mark-to-Market)")
        if st.button("Refresh Market Data 🔄"):
            st.rerun()

        mtm_df = engine.mark_to_market(portfolio_id)

        if mtm_df.empty:
            st.info("No positions in this portfolio — add a trade in the Trade Journal tab to start.")
        else:
            display_cols = [
                "ticker", "asset_class", "quantity",
                "average_cost", "current_price", "price_source",
                "market_value", "unrealized_pnl", "realized_pnl",
            ]
            display_df = mtm_df[[c for c in display_cols if c in mtm_df.columns]].copy()

            missing_tickers = display_df.loc[
                display_df["current_price"].fillna(0) == 0, "ticker"
            ].tolist()
            if missing_tickers:
                st.warning(
                    f"⚠️ No live price for: {', '.join(missing_tickers)} — "
                    f"these rows show cost basis only."
                )

            def color_pnl(val):
                if pd.isna(val):
                    return "color: gray"
                color = "green" if val > 0 else "red" if val < 0 else "gray"
                return f"color: {color}"

            st.dataframe(
                display_df.style
                .applymap(color_pnl, subset=["unrealized_pnl", "realized_pnl"])
                .format({
                    "average_cost": "${:.2f}",
                    "current_price": "${:.2f}",
                    "market_value": "${:,.2f}",
                    "unrealized_pnl": "${:,.2f}",
                    "realized_pnl": "${:,.2f}",
                }),
                width="stretch",
            )

            col1, col2, col3 = st.columns(3)
            col1.metric("Total Market Value", _fmt_money(mtm_df["market_value"].sum()))
            col2.metric("Total Unrealized PnL", _fmt_money(mtm_df["unrealized_pnl"].sum()))
            col3.metric("Total Realized PnL", _fmt_money(mtm_df["realized_pnl"].sum()))

    # --- P&L Dashboard Tab ---
    with tab2:
        st.subheader("PnL Attribution")
        attribution = engine.get_pnl_attribution(portfolio_id)
        if attribution:
            attr_df = pd.DataFrame(list(attribution.items()), columns=["Asset Class", "Unrealized PnL"])
            fig = px.bar(
                attr_df, x="Asset Class", y="Unrealized PnL",
                title="PnL by Asset Class",
                color="Unrealized PnL",
                color_continuous_scale=px.colors.diverging.RdYlGn,
            )
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("Not enough data for PnL attribution.")

    # --- Risk Monitor Tab ---
    with tab3:
        st.subheader("Risk & Limits")

        current_positions = engine.mark_to_market(portfolio_id)
        breaches = alert_engine.check_limits(portfolio_id, current_positions)

        if breaches:
            st.markdown(alert_engine.format_breach_report(breaches))
        else:
            st.success("✅ All risk limits are currently within acceptable bounds.")

        st.divider()

        st.subheader("Marginal VaR (1-day, 95%)")
        var_df = engine.compute_marginal_var(portfolio_id)
        if var_df is not None and not var_df.empty:
            show_cols = [c for c in ["ticker", "market_value", "Volatility (ann)", "Marginal_VaR"] if c in var_df.columns]
            st.dataframe(
                var_df[show_cols].style.format({
                    "market_value": "${:,.2f}",
                    "Volatility (ann)": "{:.2%}",
                    "Marginal_VaR": "${:,.2f}",
                }),
                width="stretch",
            )
        else:
            st.info("No VaR data — add positions with market data to enable.")

        st.subheader("Position Sensitivities (Computed)")
        greeks_df = engine.compute_greeks(portfolio_id)
        if greeks_df is not None and not greeks_df.empty:
            st.dataframe(
                greeks_df.style.format({
                    "Delta": "${:,.2f}",
                    "Beta": "{:.3f}",
                    "Theta_Drift": "${:,.2f}",
                    "Vega": "${:,.2f}",
                }),
                width="stretch",
            )
            st.caption(
                "Delta / Vega / Theta_Drift are linear approximations derived from "
                "1-year return history via data_loader.  Beta is computed against "
                "SPX Index when available."
            )
        else:
            st.info("No sensitivity data available.")

        st.divider()
        st.subheader("Interactive Stress Testing")
        st.markdown("Apply macro shock scenarios directly to the active portfolio to compute stressed PnL using structural option models and betas.")

        try:
            from src.risk.scenario_engine import ScenarioShock, TradeIdea
            from src.risk.scenario_pricer import price_trade
            from src.dashboard.engines.portfolio_engine import parse_option_ticker

            st_scenarios = [
                ScenarioShock("1987 Black Monday", 0.05, {"Equity": -20.0, "Fixed Income": -100.0, "FX": 5.0}),
                ScenarioShock("2008 Lehman Collapse", 0.10, {"Equity": -30.0, "Fixed Income": -200.0, "FX": 10.0}),
                ScenarioShock("COVID-19 Shock", 0.10, {"Equity": -15.0, "Fixed Income": -150.0, "FX": 8.0}),
                ScenarioShock("Inflation / +100bps Rates", 0.30, {"Equity": -5.0, "Fixed Income": 100.0, "FX": -2.0}),
                ScenarioShock("Soft Landing / Base Case", 0.45, {"Equity": 5.0, "Fixed Income": 10.0, "FX": 1.0})
            ]
            
            sel_scen_name = st.selectbox("Select Macro Scenario", [s.name for s in st_scenarios])
            sel_scen = next(s for s in st_scenarios if s.name == sel_scen_name)

            if st.button("Run Stress Test", type="primary", key="btn_run_stress"):
                with st.spinner("Applying shocks to portfolio..."):
                    if current_positions.empty:
                        st.warning("Portfolio is empty.")
                    else:
                        total_stress_pnl = 0.0
                        stress_details = []

                        for _, row in current_positions.iterrows():
                            tk = row["ticker"]
                            ac = str(row["asset_class"]).title() if pd.notna(row["asset_class"]) else "Equity"
                            mv = float(row["market_value"])
                            qty = float(row["quantity"])
                            
                            # Shock mapping based on Asset Class
                            shock_val = sel_scen.shocks.get(ac, sel_scen.shocks.get("Equity", 0.0))
                            
                            # Build TradeIdea
                            opt_data = parse_option_ticker(tk)
                            if opt_data:
                                trade = TradeIdea(
                                    name=tk, instrument=opt_data["underlying"], asset_class=ac.lower(),
                                    direction=1.0 if qty >= 0 else -1.0, notional=abs(qty * opt_data["strike"]),
                                    instrument_type="Option", strike=opt_data["strike"],
                                    expiry=opt_data["expiry"], option_type=opt_data["type"]
                                )
                                # Map shock to the specific option underlying
                                s_custom = ScenarioShock(sel_scen.name, sel_scen.probability, {opt_data["underlying"]: shock_val})
                            else:
                                trade = TradeIdea(
                                    name=tk, instrument=tk, asset_class=ac.lower(),
                                    direction=1.0 if qty >= 0 else -1.0, notional=abs(mv),
                                    instrument_type="Spot", sensitivity=1.0
                                )
                                s_custom = ScenarioShock(sel_scen.name, sel_scen.probability, {tk: shock_val})

                            res = price_trade(trade, [s_custom])
                            pnl = res.pnl_by_scenario.get(sel_scen.name, 0.0)
                            
                            # Adjust rates proxy
                            if ac == "Fixed Income":
                                pnl = (mv * (shock_val / 100.0) * -5.0) # Mock duration of 5 for bonds/rates
                                
                            total_stress_pnl += pnl
                            stress_details.append({
                                "Position": tk,
                                "Asset Class": ac,
                                "Market Value": mv,
                                "Applied Shock (%)": shock_val,
                                "Stressed PnL": pnl
                            })
                            
                        df_stress = pd.DataFrame(stress_details)
                        total_mv = df_stress["Market Value"].sum()
                        
                        col_s1, col_s2, col_s3 = st.columns(3)
                        col_s1.metric("Current Portfolio NPV", f"${total_mv:,.2f}")
                        col_s2.metric("Stressed PnL", f"${total_stress_pnl:,.2f}", f"{(total_stress_pnl/total_mv)*100:.1f}%" if total_mv else "0%")
                        col_s3.metric("Post-Shock NPV", f"${(total_mv + total_stress_pnl):,.2f}")
                        
                        st.dataframe(
                            df_stress.style.format({
                                "Market Value": "${:,.2f}",
                                "Applied Shock (%)": "{:.1f}%",
                                "Stressed PnL": "${:,.2f}"
                            }).background_gradient(subset=["Stressed PnL"], cmap="RdYlGn"),
                            width="stretch"
                        )
                        st.error(f"⚠️ Under the **{sel_scen.name}** scenario, the portfolio is projected to shift by **${total_stress_pnl:,.2f}**.")

        except Exception as e:
            st.warning(f"Scenario Engine unavailable: {e}")

    # --- Trade Journal Tab ---
    with tab4:
        st.subheader("Enter New Trade")
        with st.form("trade_form"):
            col1, col2, col3 = st.columns(3)
            with col1:
                ticker = st.text_input("Ticker (Bloomberg format, e.g. AAPL, EURUSD Curncy)")
                trade_type = st.selectbox("Type", ["BUY", "SELL", "SHORT", "COVER"])
            with col2:
                quantity = st.number_input("Quantity", min_value=0.0, step=1.0)
                price = st.number_input("Price", min_value=0.0, step=0.01)
            with col3:
                notes = st.text_area("Rationale / Notes")

            submitted = st.form_submit_button("Record Trade")
            if submitted:
                if not ticker:
                    st.error("Ticker is required.")
                else:
                    ok = engine.add_trade(portfolio_id, ticker, trade_type, quantity, price, notes)
                    if ok:
                        st.success(f"Trade for {quantity} {ticker} @ {price} recorded.")
                        st.rerun()
                    else:
                        st.error("Failed to record trade — database unavailable.")

        st.divider()
        st.subheader("Recent Trades")
        trades_df = engine.get_trades(portfolio_id, limit=100)
        if trades_df is None or trades_df.empty:
            st.info("No trades recorded for this portfolio yet.")
        else:
            st.dataframe(
                trades_df.style.format({"quantity": "{:,.2f}", "price": "${:,.4f}"}),
                width="stretch",
            )

    # --- Optimizer Tab ---
    with tab5:
        st.subheader("Algorithmic Portfolio Rebalancing")
        st.markdown("Run Mean-Variance (Markowitz) optimization to compute optimal position weights and generate rebalancing trades.")
        
        target_vol = st.slider("Target Portfolio Volatility (%)", 5, 30, 10) / 100.0
        
        if st.button("Generate Rebalancing Plan", type="primary"):
            with st.spinner("Running optimizer..."):
                rebal_df = engine.generate_rebalance_trades(portfolio_id, target_vol)
                if rebal_df is not None and not rebal_df.empty:
                    st.success("Optimization Complete.")
                    st.dataframe(
                        rebal_df.style.format({
                            "target_weight": "{:.2f}%",
                            "current_weight": "{:.2f}%",
                            "estimated_value": "${:,.2f}"
                        }),
                        width="stretch"
                    )
                    
                    st.warning("Clicking 'Execute Plan' will automatically post these trades to the Trade Journal.")
                    if st.button("Execute Plan"):
                        for _, row in rebal_df.iterrows():
                            engine.add_trade(portfolio_id, row["ticker"], row["action"], row["trade_quantity"], 0.0, "Algorithmic Rebalance")
                        st.success("Rebalancing plan executed.")
                else:
                    st.info("Portfolio is already optimal or insufficient data for covariance matrix.")

    # --- AI Analyst Tab ---
    with tab6:
        st.subheader("Agentic Research Synthesis")
        st.markdown("Synthesize macro news and current portfolio positions using the LLM Analyst.")
        
        news_input = st.text_area("Macro News / Market Update", "e.g. Fed unexpectedly cuts rates by 50bps.")
        
        if st.button("Generate Impact Alert", type="primary"):
            with st.spinner("AI Analyst is thinking..."):
                try:
                    mtm_df = engine.mark_to_market(portfolio_id)
                    positions_str = "Empty Portfolio"
                    if not mtm_df.empty:
                        positions_str = mtm_df[["ticker", "quantity", "market_value"]].to_string()
                    
                    system_prompt = "You are a portfolio management AI analyst. Evaluate the market news against the current portfolio positions and provide a concise, bulleted Impact Alert summarizing risks and recommended actions."
                    user_prompt = f"News: {news_input}\n\nCurrent Positions:\n{positions_str}"
                    
                    from src.core.llm_profiles import get_active_profile, profile_to_provider_config
                    config = profile_to_provider_config(get_active_profile())
                    messages = [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}
                    ]
                    
                    final_text, _ = run_agent_graph(messages, config)
                    
                    st.success("Synthesis Complete")
                    st.markdown(final_text)
                    
                except Exception as e:
                    st.error(f"Failed to generate alert: {e}")

