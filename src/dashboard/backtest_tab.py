# -*- coding: utf-8 -*-
"""
Streamlit Dashboard Tab: Strategy Backtester
Allows Portfolio Managers to select strategies, parameters, assets, run backtests, 
and optimize parameters with interactive visualisations.
"""

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from datetime import datetime, timedelta, date
import time
import os
import sys

# Ensure project root is in path
sys.path.append('U:/PythonN')

# Unified data access
from src.data import dao


def _render_portfolio_trade_builder():
    """Render portfolio trade creation, attribution, and stress controls."""
    try:
        from src.backtest.portfolio_backtester import PortfolioBacktester
    except Exception as exc:
        st.error(f"Portfolio backtester unavailable: {exc}")
        return

    st.markdown("#### Portfolio Trade Builder")
    st.caption("Create FX outrights, swaps, or options with explicit roll and execution-cost assumptions.")
    with st.expander("Trade creation and scenario controls", expanded=True):
        c1, c2, c3 = st.columns(3)
        with c1:
            trade_type = st.selectbox("Trade Type", ["FX Outright", "Swap", "Option"], key="bt_port_trade_type")
            pair = st.text_input("Underlying / Pair", "EURUSD", key="bt_port_pair")
        with c2:
            roll_policy = st.selectbox("Roll Policy", ["hold_to_expiry", "auto_roll", "constant_maturity"], key="bt_port_roll_policy")
            notional = st.number_input("Notional", min_value=1.0, value=1_000_000.0, step=100_000.0, key="bt_port_notional")
        with c3:
            slippage_bps = st.number_input("Execution Slippage (bps)", min_value=0.0, value=1.0, step=0.5, key="bt_port_slippage")
            roll_days = st.number_input("Roll Days", min_value=0, value=3, step=1, key="bt_port_roll_days")
            expiry = st.date_input("Expiry", value=date.today() + timedelta(days=90), key="bt_port_expiry")

        if trade_type == "Swap":
            fixed_rate = st.number_input("Fixed Rate (%)", value=4.0, step=0.01, key="bt_port_fixed_rate")
            swap_tenor = st.number_input("Swap Tenor (Years)", min_value=1.0, value=10.0, step=1.0, key="bt_port_swap_tenor")
            swap_direction = st.selectbox("Swap Direction", ["payer", "receiver"], key="bt_port_swap_direction")
        elif trade_type == "Option":
            strike = st.number_input("Strike", value=1.0, step=0.01, key="bt_port_strike")
            multiplier = st.number_input("Multiplier", min_value=0.0001, value=1.0, step=1.0, key="bt_port_multiplier")
            option_type = st.selectbox("Option Type", ["call", "put"], key="bt_port_option_type")

        if st.button("Add Portfolio Trade", key="bt_port_add_trade"):
            if notional <= 0 or slippage_bps < 0:
                st.error("Notional must be positive and slippage cannot be negative.")
            else:
                if trade_type == "FX Outright":
                    spec = {"entry_date": date.today(), "expiry": expiry, "contract_rate": 1.0, "notional": notional, "spot_ticker": f"{pair} Curncy", "p1m_ticker": f"{pair}1M Curncy", "p3m_ticker": f"{pair}3M Curncy", "roll_policy": roll_policy, "roll_days": roll_days, "slippage_bps": slippage_bps}
                elif trade_type == "Swap":
                    spec = {"entry_date": date.today(), "fixed_rate": fixed_rate, "tenor": swap_tenor, "notional": notional, "type": swap_direction, "s2_ticker": "USOSFR2 Curncy", "s10_ticker": "USOSFR10 Curncy", "roll_policy": roll_policy, "roll_days": roll_days, "slippage_bps": slippage_bps}
                else:
                    spec = {"entry_date": date.today(), "expiry": expiry, "strike": strike, "option_type": option_type, "notional": notional, "multiplier": multiplier, "spot_ticker": f"{pair} Curncy", "rf_ticker": "USSO3Z Curncy", "vol": 0.20, "roll_policy": roll_policy, "roll_days": roll_days, "slippage_bps": slippage_bps}
                st.session_state.setdefault("bt_portfolio_trades", []).append({"trade_type": trade_type, "spec": spec})
                st.success(f"Added {trade_type} trade with {roll_policy} and {slippage_bps:.1f} bps slippage.")

        trades = st.session_state.get("bt_portfolio_trades", [])
        if trades:
            st.dataframe(pd.DataFrame([{"Trade Type": x["trade_type"], "Roll Policy": x["spec"].get("roll_policy"), "Notional": x["spec"].get("notional"), "Slippage (bps)": x["spec"].get("slippage_bps")} for x in trades]), width="stretch", hide_index=True)
            if st.button("Run Portfolio Backtest", key="bt_port_run"):
                st.session_state.bt_portfolio_attempted = True
                try:
                    engine = PortfolioBacktester(date.today() - timedelta(days=365), date.today(), default_slippage_bps=slippage_bps)
                    for idx, item in enumerate(trades, 1):
                        engine.add_trade(f"Trade_{idx}", item["trade_type"].split()[0], dict(item["spec"]))
                    engine.run_backtest()
                    agg = pd.DataFrame(engine.get_aggregated_results())
                    if agg.empty:
                        st.warning("Portfolio backtest produced no valuation rows; governed historical inputs are unavailable for the selected trade.")
                    else:
                        st.session_state.bt_portfolio_result = agg
                        st.session_state.bt_portfolio_engine = engine
                        st.success(f"Portfolio backtest completed with {len(agg):,} valuation rows.")
                except Exception as exc:
                    st.warning(f"Portfolio backtest could not complete with current data: {exc}")

            result = st.session_state.get("bt_portfolio_result")
            if result is not None and not result.empty:
                st.markdown("##### PnL Attribution")
                st.dataframe(result[[c for c in ["date", "portfolio_pnl", "portfolio_npv"] if c in result.columns]], width="stretch", hide_index=True)
                st.line_chart(result.set_index("date")["portfolio_pnl"].cumsum())
                st.markdown("##### Stress Grid Revaluation")
                if st.button("Run 2D Stress Test", key="bt_port_stress"):
                    try:
                        stress = st.session_state.bt_portfolio_engine.run_stress_grid(date.today())
                        st.dataframe(stress, use_container_width=True, hide_index=True)
                    except Exception as exc:
                        st.warning(f"Stress-grid revaluation could not complete with current data: {exc}")
            elif st.session_state.get("bt_portfolio_attempted"):
                st.markdown("##### Stress Grid Revaluation")
                st.caption("The stress action remains available even when the selected trade has no governed valuation rows.")
                if st.button("Run 2D Stress Test", key="bt_port_stress_empty"):
                    st.warning("Stress-grid revaluation is blocked because the portfolio backtest has no governed valuation rows.")

# Import backtest package
try:
    from src.backtest.data import BacktestData
    from src.backtest.engine import run_backtest, BacktestEngine, VectorizedBacktestEngine
    from src.backtest.strategy import create_strategy, STRATEGY_REGISTRY
    from src.backtest.optimization import optimize_parameters
    from src.backtest.visualization import BacktestVisualizer
    HAS_BACKTEST = True
except ImportError as e:
    HAS_BACKTEST = False
    BACKTEST_ERROR = str(e)

@st.cache_data(ttl=3600)
def get_available_symbols():
    frame = dao.reference.instruments().require_usable()
    return frame["symbol"].dropna().astype(str).tolist()


def render_backtest_tab():
    """Main rendering entrypoint for the Strategy Backtester Tab."""
    st.markdown('<p class="pika-section">🔄 Strategy Backtester & Optimizer</p>', unsafe_allow_html=True)
    _render_portfolio_trade_builder()

    if not HAS_BACKTEST:
        st.error(f"⚠️ Strategy Backtesting module failed to load: {BACKTEST_ERROR}")
        st.info("Ensure the `backtest` package is correctly installed in `U:/PythonN/backtest`.")
        return

    # ── Sidebar/Control Layout ──
    # Using columns for settings to keep the main view clean
    ctrl_col, main_col = st.columns([1, 3])
    
    with ctrl_col:
        st.markdown("#### ⚙️ Configuration")
        
        # 1. Asset selection
        available_symbols = get_available_symbols()
        prefill_symbol = st.session_state.get("bt_symbol")
        symbol_index = 0
        if prefill_symbol in available_symbols:
            symbol_index = available_symbols.index(prefill_symbol)
        elif "EURUSD Curncy" in available_symbols:
            symbol_index = available_symbols.index("EURUSD Curncy")
        selected_symbol = st.selectbox(
            "Ticker Symbol",
            options=available_symbols,
            index=symbol_index,
            help="Select historical pricing series from MariaDB daily_prices table."
        )
        
        # 2. Date Pickers
        max_end_date = date.today()
        default_start_date = max_end_date - timedelta(days=365 * 3) # 3 years lookback
        
        start_date = st.date_input("Start Date", value=default_start_date, max_value=max_end_date)
        end_date = st.date_input("End Date", value=max_end_date, min_value=start_date, max_value=max_end_date)
        
        # 3. Strategy Selection
        prefill_strategy = st.session_state.get("bt_strategy")
        strategy_display_options = ["SMA Crossover", "RSI Oscillator", "Momentum", "Mean Reversion", "Price Breakout", "KRW Idiosyncratic Flow Basket", "Volatility Risk Premium", "Global Rates PCA (Yield Curve)", "Cross-FX Cointegration (VECM)"]
        strategy_mapping = {
            "SMA Crossover": "sma_crossover",
            "RSI Oscillator": "rsi_oscillator",
            "Momentum": "momentum",
            "Mean Reversion": "mean_reversion",
            "Price Breakout": "breakout",
            "KRW Idiosyncratic Flow Basket": "krw_flow",
            "Volatility Risk Premium": "vol_risk",
            "Global Rates PCA (Yield Curve)": "global_rates_pca",
            "Cross-FX Cointegration (VECM)": "cross_fx_vecm"
        }
        strategy_index = next(
            (
                idx
                for idx, label in enumerate(strategy_display_options)
                if strategy_mapping[label] == prefill_strategy
            ),
            0,
        )
        strategy_display = st.selectbox(
            "Strategy Type",
            options=strategy_display_options,
            index=strategy_index,
            help="SMA Crossover: trend following | RSI: counter-trend mean reversion | Momentum: trend strength | Mean Reversion: Bollinger Bands | Price Breakout: channel breakout | KRW Flow Basket: Idiosyncratic flow residual | Vol Risk Premium: VRP strategies | Global Rates PCA: Yield curve level/slope changes | Cross-FX VECM: Statistical arbitrage between two cointegrated pairs."
        )
        internal_strategy = strategy_mapping[strategy_display]
        prefill_params = st.session_state.get("bt_params", {}) if internal_strategy == prefill_strategy else {}
        if st.session_state.get("bt_validation_note"):
            st.info(st.session_state["bt_validation_note"])
        
        # 4. Strategy Parameters (Dynamic Sliders)
        st.markdown("##### Parameters")
        params = {}
        if strategy_display == "SMA Crossover":
            params["fast_period"] = st.slider("Fast SMA Period", min_value=2, max_value=100, value=int(prefill_params.get("fast_period", 10)))
            params["slow_period"] = st.slider("Slow SMA Period", min_value=5, max_value=200, value=int(prefill_params.get("slow_period", 20)))
            if params["fast_period"] >= params["slow_period"]:
                st.warning("Fast period should be less than Slow period.")
        elif strategy_display == "RSI Oscillator":
            params["rsi_period"] = st.slider("RSI Lookback Period", min_value=2, max_value=50, value=int(prefill_params.get("rsi_period", 14)))
            params["upper_bound"] = st.slider("Overbought Threshold", min_value=50, max_value=95, value=int(prefill_params.get("upper_bound", 70)))
            params["lower_bound"] = st.slider("Oversold Threshold", min_value=5, max_value=50, value=int(prefill_params.get("lower_bound", 30)))
        elif strategy_display == "Momentum":
            params["mom_period"] = st.slider("Momentum Lookback Period", min_value=2, max_value=50, value=int(prefill_params.get("mom_period", 10)))
            params["threshold"] = st.slider("Momentum Threshold (%)", min_value=0.0, max_value=5.0, value=float(prefill_params.get("threshold", 0.002)) * 100.0, step=0.1) / 100.0
            st.caption("Note: Lower price assets like EURUSD require smaller thresholds.")
        elif strategy_display == "Mean Reversion":
            params["bb_period"] = st.slider("Bollinger Band Period", min_value=5, max_value=100, value=int(prefill_params.get("bb_period", 20)))
            params["bb_std"] = st.slider("Band Width (Std Dev)", min_value=0.5, max_value=4.0, value=float(prefill_params.get("bb_std", 2.0)), step=0.1)
        elif strategy_display == "Price Breakout":
            params["lookback"] = st.slider("Channel Lookback Period", min_value=5, max_value=100, value=int(prefill_params.get("lookback", 20)))
        elif strategy_display == "KRW Idiosyncratic Flow Basket":
            params["method"] = st.selectbox("Residual Engine", options=["ridge", "pca", "kalman"], index=0)
            params["rolling_window"] = st.slider("Beta Rolling Window", min_value=20, max_value=252, value=60)
            params["z_window"] = st.slider("Z-Score Window", min_value=10, max_value=100, value=21)
        elif strategy_display == "Volatility Risk Premium":
            params["rv_window"] = st.slider("Realized Vol Window", min_value=10, max_value=100, value=int(prefill_params.get("rv_window", 20)))
            params["z_threshold"] = st.slider("Z-Score Entry Threshold", min_value=1.0, max_value=4.0, value=float(prefill_params.get("z_threshold", 1.5)), step=0.1)
        elif strategy_display == "Global Rates PCA (Yield Curve)":
            params["rolling_window"] = st.slider("Rolling Window", min_value=30, max_value=252, value=int(prefill_params.get("rolling_window", 120)))
            params["variance_threshold"] = st.slider("Variance Threshold", min_value=0.80, max_value=0.99, value=float(prefill_params.get("variance_threshold", 0.95)), step=0.01)
            params["z_window"] = st.slider("Z-Score Window", min_value=20, max_value=120, value=int(prefill_params.get("z_window", 60)))
        elif strategy_display == "Cross-FX Cointegration (VECM)":
            params["window"] = st.slider("Cointegration Lookback Window", min_value=30, max_value=252, value=90)
            params["z_threshold"] = st.slider("Z-Score Threshold", min_value=1.0, max_value=3.0, value=2.0, step=0.1)
            params["leg2"] = st.selectbox("Hedge Leg (Leg 2)", options=available_symbols, index=available_symbols.index('USDTWD Curncy') if 'USDTWD Curncy' in available_symbols else 0)

        st.markdown("##### Execution & Costs")
        
        # 5. Backtester settings
        mode = st.radio("Engine Mode", options=["vectorized", "event"], index=0, format_func=lambda x: "Vectorized (Fast)" if x == "vectorized" else "Event-Driven (Detailed)")
        initial_capital = st.number_input("Initial Capital ($)", min_value=1000, value=100000, step=5000)
        commission_bps = st.slider("Commission (bps)", min_value=0.0, max_value=100.0, value=2.0, step=0.5, help="1 bp = 0.01% of trade value")
        slippage_bps = st.slider("Slippage (bps)", min_value=0.0, max_value=100.0, value=1.0, step=0.5, help="Slippage added to execution price")
        
        commission_rate = commission_bps / 10000.0
        slippage_rate = slippage_bps / 10000.0
        
        # Run Button
        run_clicked = st.button("🚀 Run Backtest", type="primary", width='stretch')

    with main_col:
        # Determine symbols to load
        symbols_to_load = [selected_symbol]
        if internal_strategy == "cross_fx_vecm" and "leg2" in params:
            if params["leg2"] not in symbols_to_load:
                symbols_to_load.append(params["leg2"])
                
        # Load and Cache Pricing Data
        with st.spinner(f"Loading {', '.join(symbols_to_load)} pricing history..."):
            try:
                # Setup BacktestData and pull SQL
                bt_data = BacktestData()
                bt_data.load_from_sql(symbols_to_load, start_date.strftime("%Y-%m-%d"), end_date.strftime("%Y-%m-%d"))
            except Exception as e:
                st.error(f"Error fetching data from database: {e}")
                st.info("Check database connectivity or select another ticker.")
                return
        
        symbol_df = bt_data.get_symbol_data(selected_symbol)
        
        if symbol_df.empty:
            st.warning(f"No pricing records found for {selected_symbol} between {start_date} and {end_date}.")
            st.info("Please expand the date range or choose a different ticker.")
            return
            
        if internal_strategy == "cross_fx_vecm":
            leg2_df = bt_data.get_symbol_data(params["leg2"])
            if leg2_df.empty:
                st.warning(f"No pricing records found for hedge leg {params['leg2']} between {start_date} and {end_date}.")
                return
            
        st.caption(f"Loaded {len(symbol_df)} historical trading days for **{selected_symbol}**.")
        
        # Store results in Session State to prevent loss on page refresh/re-renders
        result_key = f"bt_res_{selected_symbol}_{internal_strategy}"
        
        if run_clicked or result_key not in st.session_state:
            # Recreate strategy instance with selected parameters to bypass engine parameter binding limit
            try:
                from src.strategies.backtest_adapters import create_strategy_with_adapters
                strategy_instance = create_strategy_with_adapters(internal_strategy, params, bt_data, selected_symbol)
                
                # Perform backtest run
                with st.spinner("Executing backtest calculations..."):
                    t_start = time.time()
                    res = run_backtest(
                        data=bt_data,
                        strategy=strategy_instance,
                        initial_capital=initial_capital,
                        commission_rate=commission_rate,
                        slippage=slippage_rate,
                        mode=mode,
                        symbol=selected_symbol,
                        verbose=False
                    )
                    t_elapsed = time.time() - t_start
                    
                    st.session_state[result_key] = {
                        "result": res,
                        "time_ms": int(t_elapsed * 1000),
                        "params": params,
                        "mode": mode
                    }
            except Exception as e:
                st.error(f"Failed to execute strategy: {e}")
                return
                
        # Render Results
        saved = st.session_state[result_key]
        res = saved["result"]
        
        if res is None or res.performance_metrics is None:
            st.error("Engine completed but no performance metrics were generated.")
            return
            
        pm = res.performance_metrics
        
        # 1. Row of Metric Cards
        col1, col2, col3, col4, col5 = st.columns(5)
        
        col1.metric("Total Return", f"{pm.total_return:.2%}", 
                   delta=f"{(pm.total_return - (symbol_df['close_price'].iloc[-1] / symbol_df['close_price'].iloc[0] - 1)):.2%} vs Buy&Hold",
                   delta_color="normal")
        col2.metric("Annualized Return", f"{pm.annualized_return:.2%}")
        col3.metric("Sharpe Ratio", f"{pm.sharpe_ratio:.2f}")
        col4.metric("Sortino Ratio", f"{pm.sortino_ratio:.2f}")
        col5.metric("Max Drawdown", f"{pm.max_drawdown:.2%}", delta=None, delta_color="inverse")
        
        col6, col7, col8, col9, col10 = st.columns(5)
        col6.metric("Win Rate", f"{pm.win_rate:.1%}")
        col7.metric("Profit Factor", f"{pm.profit_factor:.2f}" if hasattr(pm, 'profit_factor') and pm.profit_factor is not None else "N/A")
        col8.metric("Total Trades", f"{pm.total_trades}")
        col9.metric("Avg Trade Return", f"{pm.avg_trade_return:.2%}" if hasattr(pm, 'avg_trade_return') and pm.avg_trade_return is not None else f"{res.returns.mean():.4%}")
        col10.metric("Compute Time", f"{saved['time_ms']} ms")
        
        # 2. Main Performance Chart
        st.markdown("#### 📈 Portfolio Performance & Drawdown")
        visualizer = BacktestVisualizer(res)
        fig = visualizer.create_interactive_chart(title=f"{selected_symbol} - {strategy_display} Performance")
        
        if fig is not None:
            # Customize chart styling to match Pikachu dashboard theme
            fig.update_layout(
                template="plotly_white",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                height=500
            )
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.warning("Plotly is not configured or failed to generate interactive charts.")
            
        # 3. Sub-Tab Panel (Trade Log, Metrics Table, Parameter Optimization)
        tab_log, tab_stats, tab_opt = st.tabs(["📋 Trade Log", "📊 Detailed Statistics", "⚡ Parameter Sweep Optimizer"])
        
        with tab_log:
            st.markdown("##### Historical Executions Log")
            if res.trades is not None and not res.trades.empty:
                # Format dataframe for clean display
                log_df = res.trades.copy()
                
                # Check for timestamp
                if 'timestamp' in log_df.columns:
                    log_df['timestamp'] = pd.to_datetime(log_df['timestamp']).dt.strftime('%Y-%m-%d %H:%M:%S')
                elif 'datetime' in log_df.columns:
                    log_df['datetime'] = pd.to_datetime(log_df['datetime']).dt.strftime('%Y-%m-%d %H:%M:%S')
                
                # Format floating points
                float_cols = ['price', 'pnl', 'realized_pnl', 'quantity', 'commission', 'slippage', 'equity']
                for col in float_cols:
                    if col in log_df.columns:
                        log_df[col] = log_df[col].apply(lambda x: f"{x:,.4f}" if abs(x) < 1.0 else f"{x:,.2f}")
                
                st.dataframe(log_df, use_container_width=True)
            else:
                if saved["mode"] == "vectorized":
                    st.info("ℹ️ Trade logs and transaction details are only tracked in **Event-Driven (Detailed)** execution mode. Vectorized mode executes instantaneous mathematical calculations for speed.")
                else:
                    st.info("No trades were executed during this backtest window.")
                    
        with tab_stats:
            st.markdown("##### Performance Breakdown Metrics")
            metrics_dict = pm.to_dict()
            
            # Map clean metric names
            clean_metrics = []
            for k, v in metrics_dict.items():
                name_clean = k.replace('_', ' ').title()
                if isinstance(v, float):
                    if 'Return' in name_clean or 'Drawdown' in name_clean or 'Rate' in name_clean:
                        v_str = f"{v:.2%}"
                    else:
                        v_str = f"{v:.4f}"
                else:
                    v_str = str(v)
                clean_metrics.append({"Metric": name_clean, "Value": v_str})
                
            st.dataframe(pd.DataFrame(clean_metrics), use_container_width=True, hide_index=True)
            
        with tab_opt:
            st.markdown("##### ⚡ Strategy Parameter Optimization Grid")
            st.caption("Runs a quick Parameter Grid Search sweep across parameter ranges to find optimal settings maximizing the Sharpe Ratio.")
            
            # Select Parameter Grid Ranges dynamically based on current strategy
            opt_run = st.button("⚙️ Run Parameter Sweep Optimization", key="opt_run_btn")
            
            if opt_run:
                # Define grids based on Strategy
                from src.strategies.backtest_adapters import get_strategy_grid
                grid = get_strategy_grid(internal_strategy)
                    
                st.markdown(f"Running grid search sweep over **{np.prod([len(v) for v in grid.values()])} configurations**...")
                
                progress_bar = st.progress(0)
                
                # Perform parameter sweep
                try:
                    # Let's perform Grid Search
                    from src.backtest.optimization import GridSearch
                    
                    optimizer = GridSearch(
                        data=bt_data,
                        strategy_type=internal_strategy,
                        metric="sharpe_ratio",
                        maximize=True,
                        initial_capital=initial_capital,
                        commission_rate=commission_rate
                    )
                    
                    # We run it using the optimizer.optimize function
                    opt_res = optimizer.optimize(grid, verbose=False, symbol=selected_symbol)
                    
                    progress_bar.progress(100)
                    
                    st.success(f"🏆 Optimization complete! Best Sharpe Ratio: **{opt_res.best_score:.3f}**")
                    
                    # Display best parameters in metric cards
                    best_cols = st.columns(len(opt_res.best_params))
                    for idx, (p_name, p_val) in enumerate(opt_res.best_params.items()):
                        best_cols[idx].metric(f"Best {p_name.replace('_', ' ').title()}", str(p_val))
                        
                    # Show dataframe of all runs
                    st.markdown("##### Full Parameters Scanned Summary")
                    results_df = opt_res.to_dataframe()
                    if not results_df.empty:
                        # Extract params into columns
                        params_expanded = pd.json_normalize(results_df['params'])
                        results_df = pd.concat([params_expanded, results_df.drop(columns=['params'])], axis=1)
                        results_df = results_df.sort_values('score', ascending=False)
                        
                        # Style formatting
                        format_dict = {'score': '{:.3f}', 'return': '{:.2%}', 'sharpe': '{:.3f}', 'max_drawdown': '{:.2%}', 'total_trades': '{:.0f}'}
                        st.dataframe(results_df.style.format(format_dict), use_container_width=True, hide_index=True)
                except Exception as e:
                    st.error(f"Optimization Sweep failed: {e}")
                    
if __name__ == "__main__":
    # Test stub
    st.set_page_config(layout="wide")
    render_backtest_tab()


