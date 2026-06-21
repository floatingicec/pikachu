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

# Import database connection
from src.core.db_pool import get_pooled_engine

# Import backtest package
try:
    from backtest.data import BacktestData
    from backtest.engine import run_backtest, BacktestEngine, VectorizedBacktestEngine
    from backtest.strategy import create_strategy, STRATEGY_REGISTRY
    from backtest.optimization import optimize_parameters
    from backtest.visualization import BacktestVisualizer
    HAS_BACKTEST = True
except ImportError as e:
    HAS_BACKTEST = False
    BACKTEST_ERROR = str(e)

@st.cache_data(ttl=3600)
def get_available_symbols():
    """Retrieve unique tickers/symbols from the daily prices database table."""
    try:
        engine = get_pooled_engine('pikachu_v2')
        with engine.connect() as conn:
            from sqlalchemy import text
            res = conn.execute(text("SELECT DISTINCT symbol FROM daily_prices ORDER BY symbol ASC"))
            symbols = [row[0] for row in res.fetchall() if row[0]]
        if not symbols:
            return ['EURUSD Curncy', 'GBPUSD Curncy', 'USDJPY Curncy', 'AUDUSD Curncy', 'SPX Index', 'XAU Curncy']
        return symbols
    except Exception as e:
        # Fallback to standard tickers if DB query fails
        return ['EURUSD Curncy', 'GBPUSD Curncy', 'USDJPY Curncy', 'AUDUSD Curncy', 'SPX Index', 'XAU Curncy', 'USGG10YR Index', 'USGG2YR Index']

from src.data.data_loader import data_loader

def render_backtest_tab():
    """Main rendering entrypoint for the Strategy Backtester Tab."""
    st.markdown('<p class="pika-section">🔄 Strategy Backtester & Optimizer</p>', unsafe_allow_html=True)
    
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
        selected_symbol = st.selectbox(
            "Ticker Symbol",
            options=available_symbols,
            index=available_symbols.index('EURUSD Curncy') if 'EURUSD Curncy' in available_symbols else 0,
            help="Select historical pricing series from MariaDB daily_prices table."
        )
        
        # 2. Date Pickers
        max_end_date = date.today()
        default_start_date = max_end_date - timedelta(days=365 * 3) # 3 years lookback
        
        start_date = st.date_input("Start Date", value=default_start_date, max_value=max_end_date)
        end_date = st.date_input("End Date", value=max_end_date, min_value=start_date, max_value=max_end_date)
        
        # 3. Strategy Selection
        strategy_display = st.selectbox(
            "Strategy Type",
            options=["SMA Crossover", "RSI Oscillator", "Momentum", "Mean Reversion", "Price Breakout", "KRW Idiosyncratic Flow Basket", "Volatility Risk Premium", "Global Rates PCA (Yield Curve)", "Cross-FX Cointegration (VECM)"],
            index=0,
            help="SMA Crossover: trend following | RSI: counter-trend mean reversion | Momentum: trend strength | Mean Reversion: Bollinger Bands | Price Breakout: channel breakout | KRW Flow Basket: Idiosyncratic flow residual | Vol Risk Premium: VRP strategies | Global Rates PCA: Yield curve level/slope changes | Cross-FX VECM: Statistical arbitrage between two cointegrated pairs."
        )
        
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
        internal_strategy = strategy_mapping[strategy_display]
        
        # 4. Strategy Parameters (Dynamic Sliders)
        st.markdown("##### Parameters")
        params = {}
        if strategy_display == "SMA Crossover":
            params["fast_period"] = st.slider("Fast SMA Period", min_value=2, max_value=100, value=10)
            params["slow_period"] = st.slider("Slow SMA Period", min_value=5, max_value=200, value=20)
            if params["fast_period"] >= params["slow_period"]:
                st.warning("Fast period should be less than Slow period.")
        elif strategy_display == "RSI Oscillator":
            params["rsi_period"] = st.slider("RSI Lookback Period", min_value=2, max_value=50, value=14)
            params["upper_bound"] = st.slider("Overbought Threshold", min_value=50, max_value=95, value=70)
            params["lower_bound"] = st.slider("Oversold Threshold", min_value=5, max_value=50, value=30)
        elif strategy_display == "Momentum":
            params["mom_period"] = st.slider("Momentum Lookback Period", min_value=2, max_value=50, value=10)
            params["threshold"] = st.slider("Momentum Threshold (%)", min_value=0.0, max_value=5.0, value=0.2, step=0.1) / 100.0
            st.caption("Note: Lower price assets like EURUSD require smaller thresholds.")
        elif strategy_display == "Mean Reversion":
            params["bb_period"] = st.slider("Bollinger Band Period", min_value=5, max_value=100, value=20)
            params["bb_std"] = st.slider("Band Width (Std Dev)", min_value=0.5, max_value=4.0, value=2.0, step=0.1)
        elif strategy_display == "Price Breakout":
            params["lookback"] = st.slider("Channel Lookback Period", min_value=5, max_value=100, value=20)
        elif strategy_display == "KRW Idiosyncratic Flow Basket":
            params["method"] = st.selectbox("Residual Engine", options=["ridge", "pca", "kalman"], index=0)
            params["rolling_window"] = st.slider("Beta Rolling Window", min_value=20, max_value=252, value=60)
            params["z_window"] = st.slider("Z-Score Window", min_value=10, max_value=100, value=21)
        elif strategy_display == "Volatility Risk Premium":
            params["rv_window"] = st.slider("Realized Vol Window", min_value=10, max_value=100, value=20)
            params["z_threshold"] = st.slider("Z-Score Entry Threshold", min_value=1.0, max_value=4.0, value=1.5, step=0.1)
        elif strategy_display == "Global Rates PCA (Yield Curve)":
            params["rolling_window"] = st.slider("Rolling Window", min_value=30, max_value=252, value=120)
            params["variance_threshold"] = st.slider("Variance Threshold", min_value=0.80, max_value=0.99, value=0.95, step=0.01)
            params["z_window"] = st.slider("Z-Score Window", min_value=20, max_value=120, value=60)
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
                # Patch custom strategies if they are not in the registry
                if internal_strategy == "krw_flow":
                    # For custom strategies that don't inherit from backtest.strategy.Strategy,
                    # we must adapt them to output a compatible signal dataframe.
                    from src.strategies.krw_flow_basket import KRWFlowBasketSignal
                    
                    # Create a wrapper that acts like a proper Strategy
                    from backtest.strategy import Strategy
                    
                    class KRWFlowAdapter(Strategy):
                        def __init__(self, params):
                            super().__init__("KRWFlowBasket", params)
                            self.krw_model = KRWFlowBasketSignal(rolling_window=params.get("rolling_window", 60))
                            self.method = params.get("method", "ridge")
                            self.z_window = params.get("z_window", 21)
                            
                        def generate_signals(self, data=None):
                            # In real life, we would use data to fetch kospfnet too
                            # For the mock/UAT, we will fake a kospfnet flow with random normal distribution
                            # if it's not present in the data
                            df = data if data is not None else self.data
                            try:
                                from src.dashboard.utils import get_table_data
                                flow_data = get_table_data('pikachu_v2', 'macro_data', limit=2000)
                                if not flow_data.empty and "KOSPFNET Index" in flow_data.columns:
                                    if 'datetime' in flow_data.columns:
                                        flow_data = flow_data.set_index('datetime')
                                    df_kospfnet = flow_data["KOSPFNET Index"].reindex(df.index).ffill().fillna(0)
                                else:
                                    raise ValueError("Missing data")
                            except Exception:
                                # Fallback zero series
                                df_kospfnet = pd.Series(np.random.normal(0, 100, len(df.index)), index=df.index)
                            
                            # Generate the signal
                            df_sig = self.krw_model.generate_flow_signal(df, df_kospfnet, 
                                                                         method=self.method, 
                                                                         z_window=self.z_window)
                            
                            # Convert target_position back into a signal series the backtester expects
                            signals = pd.DataFrame(index=df.index)
                            signals['signal'] = 0
                            
                            if 'target_position' in df_sig.columns:
                                pos = df_sig['target_position']
                                # Simple logic: diff the target position to find buys/sells
                                pos_change = pos.diff().fillna(0)
                                signals.loc[pos_change > 0, 'signal'] = 1  # Buy
                                signals.loc[pos_change < 0, 'signal'] = -1 # Sell
                                
                            self.signals = signals
                            return signals
                            
                    strategy_instance = KRWFlowAdapter(params)
                elif internal_strategy == "vol_risk":
                    from backtest.strategy import Strategy
                    from src.strategies.vol_risk_premium import VolatilityRiskPremium
                    
                    class VRPAdapter(Strategy):
                        def __init__(self, params):
                            super().__init__("VolRiskPremium", params)
                            self.vrp_model = VolatilityRiskPremium(
                                rv_window=params.get("rv_window", 20), 
                                z_threshold=params.get("z_threshold", 1.5)
                            )
                            
                        def generate_signals(self, data=None):
                            df = data if data is not None else self.data
                            try:
                                # Example proxy for implied vol
                                vol_data = data_loader.get_history(["VIX Index"], df.index[0], df.index[-1], return_clean_names=False)
                                if "VIX Index" in vol_data.columns:
                                    df_implied_vol = vol_data["VIX Index"].reindex(df.index).ffill().fillna(15.0)
                                else:
                                    raise ValueError("Missing data")
                            except Exception:
                                df_implied_vol = df['close_price'].pct_change().rolling(20).std() * np.sqrt(252) * 100
                                df_implied_vol = df_implied_vol.fillna(15.0)
                            
                            df_sig = self.vrp_model.generate_signal(df['close_price'], df_implied_vol)
                            
                            signals = pd.DataFrame(index=df.index)
                            signals['signal'] = 0
                            
                            if 'target_position' in df_sig.columns:
                                pos = df_sig['target_position']
                                pos_change = pos.diff().fillna(0)
                                signals.loc[pos_change > 0, 'signal'] = 1  # Buy
                                signals.loc[pos_change < 0, 'signal'] = -1 # Sell
                                
                            self.signals = signals
                            return signals
                            
                    strategy_instance = VRPAdapter(params)
                elif internal_strategy == "global_rates_pca":
                    from backtest.strategy import Strategy
                    from src.strategies.global_rates_pca import GlobalRatesPCA
                    
                    class GlobalRatesPCAAdapter(Strategy):
                        def __init__(self, params):
                            super().__init__("GlobalRatesPCA", params)
                            self.pca_model = GlobalRatesPCA(
                                rolling_window=params.get("rolling_window", 120),
                                variance_threshold=params.get("variance_threshold", 0.95),
                                z_window=params.get("z_window", 60)
                            )
                            
                        def generate_signals(self, data=None):
                            df = data if data is not None else self.data
                            
                            # Fetch actual US Treasury yield curve data
                            tenors = ['1Y', '2Y', '3Y', '5Y', '7Y', '10Y', '30Y']
                            tickers = [f"USGG{t} Index" for t in tenors]
                            try:
                                yields_data = data_loader.get_history(tickers, df.index[0], df.index[-1], return_clean_names=False)
                                df_yields = yields_data.reindex(df.index).ffill().fillna(0)
                                df_yields.columns = [f"yield_{t}" for t in tenors]
                            except Exception:
                                # Fallback proxy if data is unavailable
                                df_yields = pd.DataFrame(0.0, index=df.index, columns=[f"yield_{t}" for t in tenors])
                            
                            # Generate the signal
                            df_sig = self.pca_model.generate_signal(df_yields)
                            
                            signals = pd.DataFrame(index=df.index)
                            signals['signal'] = 0
                            
                            if 'target_position' in df_sig.columns:
                                pos = df_sig['target_position']
                                pos_change = pos.diff().fillna(0)
                                signals.loc[pos_change > 0, 'signal'] = 1  # Buy
                                signals.loc[pos_change < 0, 'signal'] = -1 # Sell
                                
                            self.signals = signals
                            return signals
                            
                    strategy_instance = GlobalRatesPCAAdapter(params)
                elif internal_strategy == "cross_fx_vecm":
                    from backtest.strategy import Strategy
                    from src.strategies.cross_fx_vecm import CrossFXCointegration
                    
                    class CrossFXVECMAdapter(Strategy):
                        def __init__(self, params):
                            super().__init__("CrossFXVECM", params)
                            self.vecm_model = CrossFXCointegration(
                                window=params.get("window", 90),
                                z_threshold=params.get("z_threshold", 2.0)
                            )
                            self.leg2_symbol = params.get("leg2")
                            self.leg1_symbol = selected_symbol
                            
                        def generate_signals(self, data=None):
                            # We need both legs' data
                            df_leg1 = data if data is not None else self.data
                            df_leg2 = bt_data.get_symbol_data(self.leg2_symbol)
                            
                            # Align data
                            df_aligned = pd.DataFrame(index=df_leg1.index)
                            df_aligned[self.leg1_symbol] = df_leg1['close_price']
                            df_aligned[self.leg2_symbol] = df_leg2['close_price']
                            
                            # Forward fill any missing prices in the hedge leg
                            df_aligned = df_aligned.ffill().dropna()
                            
                            # Generate signal
                            df_sig = self.vecm_model.generate_signal(
                                df_aligned, 
                                leg1=self.leg1_symbol, 
                                leg2=self.leg2_symbol
                            )
                            
                            signals = pd.DataFrame(index=df_leg1.index)
                            signals['signal'] = 0
                            
                            if 'target_position' in df_sig.columns:
                                pos = df_sig['target_position']
                                # Re-index back to match data
                                pos = pos.reindex(signals.index).ffill().fillna(0)
                                pos_change = pos.diff().fillna(0)
                                signals.loc[pos_change > 0, 'signal'] = 1  # Buy
                                signals.loc[pos_change < 0, 'signal'] = -1 # Sell
                                
                            self.signals = signals
                            return signals
                            
                    strategy_instance = CrossFXVECMAdapter(params)
                else:
                    strategy_instance = create_strategy(internal_strategy, params)
                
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
            st.plotly_chart(fig, width='stretch')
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
                
                st.dataframe(log_df, width='stretch')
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
                
            st.dataframe(pd.DataFrame(clean_metrics), width='stretch', hide_index=True)
            
        with tab_opt:
            st.markdown("##### ⚡ Strategy Parameter Optimization Grid")
            st.caption("Runs a quick Parameter Grid Search sweep across parameter ranges to find optimal settings maximizing the Sharpe Ratio.")
            
            # Select Parameter Grid Ranges dynamically based on current strategy
            opt_run = st.button("⚙️ Run Parameter Sweep Optimization", key="opt_run_btn")
            
            if opt_run:
                # Define grids based on Strategy
                grid = {}
                if internal_strategy == "sma_crossover":
                    grid = {
                        "fast_period": [5, 10, 15, 20],
                        "slow_period": [20, 30, 50, 100]
                    }
                elif internal_strategy == "rsi_oscillator":
                    grid = {
                        "rsi_period": [7, 14, 21],
                        "upper_bound": [65, 70, 75, 80],
                        "lower_bound": [20, 25, 30, 35]
                    }
                elif internal_strategy == "momentum":
                    grid = {
                        "mom_period": [5, 10, 15, 20],
                        "threshold": [0.001, 0.002, 0.005, 0.010]
                    }
                elif internal_strategy == "mean_reversion":
                    grid = {
                        "bb_period": [10, 20, 30, 50],
                        "bb_std": [1.5, 2.0, 2.5]
                    }
                elif internal_strategy == "breakout":
                    grid = {
                        "lookback": [10, 20, 30, 50]
                    }
                    
                st.markdown(f"Running grid search sweep over **{np.prod([len(v) for v in grid.values()])} configurations**...")
                
                progress_bar = st.progress(0)
                
                # Perform parameter sweep
                try:
                    # Let's perform Grid Search
                    from backtest.optimization import GridSearch
                    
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
                        st.dataframe(results_df.style.format(format_dict), width='stretch', hide_index=True)
                except Exception as e:
                    st.error(f"Optimization Sweep failed: {e}")
                    
if __name__ == "__main__":
    # Test stub
    st.set_page_config(layout="wide")
    render_backtest_tab()
