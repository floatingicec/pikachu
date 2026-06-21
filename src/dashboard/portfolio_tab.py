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

    portfolios_df = engine.get_portfolios()
    if portfolios_df is None or portfolios_df.empty:
        st.error("No portfolios available — could not read `portfolios` table from pikachu_v2.")
        return

    portfolio_names = portfolios_df["name"].tolist()
    selected_portfolio = st.selectbox("Select Portfolio", portfolio_names)
    portfolio_id = int(
        portfolios_df.loc[portfolios_df["name"] == selected_portfolio, "portfolio_id"].values[0]
    )

    tab1, tab2, tab3, tab4 = st.tabs(["Blotter", "P&L Dashboard", "Risk Monitor", "Trade Journal"])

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
            st.plotly_chart(fig, width="stretch")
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
