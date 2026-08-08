import dash
from dash import html, dcc, dash_table, callback_context
from dash.dependencies import Input, Output, State, ALL
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd
import numpy as np
from datetime import datetime, timedelta, date
import time

from src.dash_app.app import app, background_callback_manager
from src.data import dao
from src.dashboard.engines.trade_idea_funnel_engine import TradeIdeaFunnelEngine


try:
    from backtest.data import BacktestData
    from backtest.engine import run_backtest
    from backtest.strategy import create_strategy
    from backtest.optimization import GridSearch
    from backtest.visualization import BacktestVisualizer
    HAS_BACKTEST = True
    BACKTEST_ERROR = None
except ImportError as e:
    HAS_BACKTEST = False
    BACKTEST_ERROR = str(e)


def get_available_symbols():
    try:
        frame = dao.reference.instruments().require_usable()
        syms = frame["symbol"].dropna().astype(str).tolist()
        if not syms:
            return ["EURUSD Curncy"]
        return syms
    except:
        return ["EURUSD Curncy"]

available_symbols = get_available_symbols()
default_symbol = 'EURUSD Curncy' if 'EURUSD Curncy' in available_symbols else available_symbols[0]

strategy_options = [
    {"label": "SMA Crossover", "value": "sma_crossover"},
    {"label": "RSI Oscillator", "value": "rsi_oscillator"},
    {"label": "Momentum", "value": "momentum"},
    {"label": "Mean Reversion", "value": "mean_reversion"},
    {"label": "Price Breakout", "value": "breakout"},
    {"label": "KRW Idiosyncratic Flow Basket", "value": "krw_flow"},
    {"label": "Volatility Risk Premium", "value": "vol_risk"},
    {"label": "Global Rates PCA (Yield Curve)", "value": "global_rates_pca"},
    {"label": "Cross-FX Cointegration (VECM)", "value": "cross_fx_vecm"}
]


def parse_backtest_prefill(search):
    """Decode a Trade Idea Funnel backtest handoff into Backtester control values."""
    payload = TradeIdeaFunnelEngine.decode_prefill_payload(search)
    if not payload:
        return {}

    params = payload.get("bt_params", {})
    return {
        "symbol": str(payload.get("bt_symbol", "")),
        "strategy": str(payload.get("bt_strategy", "")),
        "mode": str(payload.get("bt_mode", "vectorized")),
        "params": params if isinstance(params, dict) else {},
        "note": str(payload.get("bt_validation_note", "")),
    }


def render_backtest_prefill_context(search):
    values = parse_backtest_prefill(search)
    if not values:
        return html.Div()

    summary = f"{values.get('strategy', 'Backtest')} on {values.get('symbol', 'selected instrument')}"
    note = values.get("note", "")
    return dbc.Alert(
        [
            html.Strong("Trade Idea Funnel handoff: "),
            html.Span(summary),
            html.Div(note, className="small mt-1") if note else html.Div(),
        ],
        color="info",
        className="mb-3",
    )

layout = html.Div([
    dcc.Store(id="bt-store-state", storage_type="session"),
    html.H3("🔄 Strategy Backtester & Optimizer"),
    html.Hr(),
    
    html.Div([
        dbc.Alert(f"Strategy Backtesting module failed to load: {BACKTEST_ERROR}", color="danger")
    ]) if not HAS_BACKTEST else html.Div(),
    
    dbc.Row([
        dbc.Col([
            html.H5("⚙️ Configuration"),
            html.Label("Ticker Symbol"),
            html.Div(id="bt-prefill-context"),
            dcc.Dropdown(id="bt-symbol", options=[{"label": s, "value": s} for s in available_symbols], value=default_symbol, className="text-light mb-2"),
            
            dbc.Row([
                dbc.Col([html.Label("Start Date"), dbc.Input(id="bt-start", type="date", value=(date.today() - timedelta(days=365 * 3)).isoformat())]),
                dbc.Col([html.Label("End Date"), dbc.Input(id="bt-end", type="date", value=date.today().isoformat())])
            ], className="mb-2"),
            
            html.Label("Strategy Type"),
            dcc.Dropdown(id="bt-strategy", options=strategy_options, value="sma_crossover", className="text-light mb-3"),
            
            html.Div(id="bt-dynamic-params"),
            
            html.H5("Execution & Costs", className="mt-4"),
            html.Label("Engine Mode"),
            dcc.RadioItems(id="bt-mode", options=[{"label": " Vectorized (Fast)", "value": "vectorized"}, {"label": " Event-Driven (Detailed)", "value": "event"}], value="vectorized", className="mb-2", inputStyle={"margin-right": "5px"}),
            
            html.Label("Initial Capital ($)"),
            dbc.Input(id="bt-capital", type="number", min=1000, value=100000, step=5000, className="mb-2"),
            html.Label("Commission (bps)"),
            dbc.Input(id="bt-comm", type="number", min=0, value=2, step=0.5, className="mb-2"),
            
            dbc.Button("🚀 Run Backtest", id="bt-run-btn", color="primary", className="w-100 mt-3")
        ], md=3),
        
        dbc.Col([
            dcc.Loading(html.Div(id="bt-main-content", children=dbc.Alert("Select parameters and click Run Backtest.", color="info")))
        ], md=9)
    ])
])

@app.callback(
    Output("bt-prefill-context", "children"),
    Input("url", "search"),
)
def update_backtest_prefill_context(search):
    return render_backtest_prefill_context(search)


@app.callback(
    Output("bt-symbol", "value"),
    Output("bt-strategy", "value"),
    Output("bt-mode", "value"),
    Input("url", "search"),
)
def apply_backtest_prefill(search):
    values = parse_backtest_prefill(search)
    if not values:
        return dash.no_update, dash.no_update, dash.no_update
    return (
        values.get("symbol") or dash.no_update,
        values.get("strategy") or dash.no_update,
        values.get("mode") or dash.no_update,
    )


@app.callback(
    Output("bt-dynamic-params", "children"),
    Input("bt-strategy", "value"),
    Input("url", "search"),
)
def render_params(strategy, search=None):
    prefill = parse_backtest_prefill(search)
    prefill_params = prefill.get("params", {}) if prefill.get("strategy") in {strategy, ""} else {}

    def param_value(name, default, display_scale=1.0):
        value = prefill_params.get(name, default)
        try:
            return float(value) * display_scale
        except (TypeError, ValueError):
            return default

    def param_text(name, default):
        value = prefill_params.get(name, default)
        return value if value not in (None, "") else default

    if strategy == "sma_crossover":
        return html.Div([
            html.Label("Fast SMA Period"), dbc.Input(id={"type": "bt-param", "name": "fast_period"}, type="number", value=param_value("fast_period", 10)),
            html.Label("Slow SMA Period", className="mt-2"), dbc.Input(id={"type": "bt-param", "name": "slow_period"}, type="number", value=param_value("slow_period", 20))
        ])
    elif strategy == "rsi_oscillator":
        return html.Div([
            html.Label("RSI Lookback Period"), dbc.Input(id={"type": "bt-param", "name": "rsi_period"}, type="number", value=param_value("rsi_period", 14)),
            html.Label("Overbought Threshold", className="mt-2"), dbc.Input(id={"type": "bt-param", "name": "upper_bound"}, type="number", value=param_value("upper_bound", 70)),
            html.Label("Oversold Threshold", className="mt-2"), dbc.Input(id={"type": "bt-param", "name": "lower_bound"}, type="number", value=param_value("lower_bound", 30))
        ])
    elif strategy == "momentum":
        return html.Div([
            html.Label("Momentum Lookback Period"), dbc.Input(id={"type": "bt-param", "name": "mom_period"}, type="number", value=param_value("mom_period", 10)),
            html.Label("Momentum Threshold (%)", className="mt-2"), dbc.Input(id={"type": "bt-param", "name": "threshold"}, type="number", value=param_value("threshold", 0.2, display_scale=100.0), step=0.1)
        ])
    elif strategy == "mean_reversion":
        return html.Div([
            html.Label("Bollinger Band Period"), dbc.Input(id={"type": "bt-param", "name": "bb_period"}, type="number", value=param_value("bb_period", 20)),
            html.Label("Band Width (Std Dev)", className="mt-2"), dbc.Input(id={"type": "bt-param", "name": "bb_std"}, type="number", value=param_value("bb_std", 2.0), step=0.1)
        ])
    elif strategy == "breakout":
        return html.Div([
            html.Label("Channel Lookback Period"), dbc.Input(id={"type": "bt-param", "name": "lookback"}, type="number", value=param_value("lookback", 20))
        ])
    elif strategy == "krw_flow":
        return html.Div([
            html.Label("Residual Engine"), dcc.Dropdown(id={"type": "bt-param-str", "name": "method"}, options=[{"label": x, "value": x} for x in ["ridge", "pca", "kalman"]], value=param_text("method", "ridge"), className="text-light mb-2"),
            html.Label("Beta Rolling Window"), dbc.Input(id={"type": "bt-param", "name": "rolling_window"}, type="number", value=param_value("rolling_window", 60)),
            html.Label("Z-Score Window", className="mt-2"), dbc.Input(id={"type": "bt-param", "name": "z_window"}, type="number", value=param_value("z_window", 21))
        ])
    elif strategy == "vol_risk":
        return html.Div([
            html.Label("Realized Vol Window"), dbc.Input(id={"type": "bt-param", "name": "rv_window"}, type="number", value=param_value("rv_window", 20)),
            html.Label("Z-Score Entry Threshold", className="mt-2"), dbc.Input(id={"type": "bt-param", "name": "z_threshold"}, type="number", value=param_value("z_threshold", 1.5), step=0.1)
        ])
    elif strategy == "global_rates_pca":
        return html.Div([
            html.Label("Rolling Window"), dbc.Input(id={"type": "bt-param", "name": "rolling_window"}, type="number", value=param_value("rolling_window", 120)),
            html.Label("Variance Threshold", className="mt-2"), dbc.Input(id={"type": "bt-param", "name": "variance_threshold"}, type="number", value=param_value("variance_threshold", 0.95), step=0.01),
            html.Label("Z-Score Window", className="mt-2"), dbc.Input(id={"type": "bt-param", "name": "z_window"}, type="number", value=param_value("z_window", 60))
        ])
    elif strategy == "cross_fx_vecm":
        return html.Div([
            html.Label("Cointegration Lookback Window"), dbc.Input(id={"type": "bt-param", "name": "window"}, type="number", value=param_value("window", 90)),
            html.Label("Z-Score Threshold", className="mt-2"), dbc.Input(id={"type": "bt-param", "name": "z_threshold"}, type="number", value=param_value("z_threshold", 2.0), step=0.1),
            html.Label("Hedge Leg (Leg 2)", className="mt-2"), dcc.Dropdown(id={"type": "bt-param-str", "name": "leg2"}, options=[{"label": s, "value": s} for s in available_symbols], value=param_text("leg2", 'USDTWD Curncy' if 'USDTWD Curncy' in available_symbols else available_symbols[0]), className="text-light mb-2")
        ])
    return html.Div()

@app.callback(
    Output("bt-main-content", "children"),
    Input("bt-run-btn", "n_clicks"),
    [State("bt-symbol", "value"), State("bt-start", "value"), State("bt-end", "value"), State("bt-strategy", "value"),
     State("bt-mode", "value"), State("bt-capital", "value"), State("bt-comm", "value"),
     State({"type": "bt-param", "name": ALL}, "value"), State({"type": "bt-param", "name": ALL}, "id"),
     State({"type": "bt-param-str", "name": ALL}, "value"), State({"type": "bt-param-str", "name": ALL}, "id")],
    background=True,
    manager=background_callback_manager,
    running=[
        (Output("bt-run-btn", "disabled"), True, False),
    ],
    prevent_initial_call=False,
)

def run_backtest_callback(n_clicks, symbol, start_date, end_date, strategy_name, mode, capital, comm_bps, param_values, param_ids, param_str_values, param_str_ids):
    ctx = dash.callback_context
    trigger_id = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else ""
    
    if not n_clicks and trigger_id != "url":
        return dash.no_update
        
    if not HAS_BACKTEST: return dbc.Alert("Backtest engine unavailable.", color="danger")
    
    if trigger_id == "url" and not n_clicks:
        # Pre-load a default backtest if we navigate here first time
        n_clicks = 1
        
    params = {}
    if param_values and param_ids:
        for val, id_dict in zip(param_values, param_ids):
            v = float(val) if val is not None else 0.0
            if id_dict["name"] == "threshold": v = v / 100.0
            params[id_dict["name"]] = int(v) if v.is_integer() and id_dict["name"] not in ["bb_std", "variance_threshold", "z_threshold"] else v
            
    if param_str_values and param_str_ids:
        for val, id_dict in zip(param_str_values, param_str_ids):
            params[id_dict["name"]] = val

    try:
        symbols_to_load = [symbol]
        if strategy_name == "cross_fx_vecm" and "leg2" in params and params["leg2"] not in symbols_to_load:
            symbols_to_load.append(params["leg2"])
            
        bt_data = BacktestData()
        bt_data.load_from_sql(symbols_to_load, start_date, end_date)
        symbol_df = bt_data.get_symbol_data(symbol)
        if symbol_df.empty: return dbc.Alert(f"No pricing records found for {symbol}.", color="warning")
        
        from src.strategies.backtest_adapters import create_strategy_with_adapters
        strategy_instance = create_strategy_with_adapters(strategy_name, params, bt_data=bt_data, symbol=symbol)
        
        commission_rate = comm_bps / 10000.0
        
        t_start = time.time()
        res = run_backtest(
            data=bt_data, strategy=strategy_instance, initial_capital=capital,
            commission_rate=commission_rate, slippage=1.0/10000.0, mode=mode, symbol=symbol, verbose=False
        )
        t_ms = int((time.time() - t_start) * 1000)
        
        if res is None or res.performance_metrics is None:
            return dbc.Alert("Engine completed but no performance metrics were generated.", color="danger")
            
        pm = res.performance_metrics
        
        metrics_row1 = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Total Return", className="card-subtitle text-muted"), html.H4(f"{pm.total_return:.2%}")]))),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Ann. Return", className="card-subtitle text-muted"), html.H4(f"{pm.annualized_return:.2%}")]))),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Sharpe Ratio", className="card-subtitle text-muted"), html.H4(f"{pm.sharpe_ratio:.2f}")]))),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Sortino Ratio", className="card-subtitle text-muted"), html.H4(f"{pm.sortino_ratio:.2f}")]))),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Max Drawdown", className="card-subtitle text-muted"), html.H4(f"{pm.max_drawdown:.2%}")]))),
        ], className="mb-4")
        
        metrics_row2 = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Win Rate", className="card-subtitle text-muted"), html.H4(f"{pm.win_rate:.1%}")]))),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Profit Factor", className="card-subtitle text-muted"), html.H4(f"{pm.profit_factor:.2f}" if hasattr(pm, 'profit_factor') and pm.profit_factor else "N/A")]))),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Total Trades", className="card-subtitle text-muted"), html.H4(f"{pm.total_trades}")]))),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Avg Trade Return", className="card-subtitle text-muted"), html.H4(f"{pm.avg_trade_return:.2%}" if hasattr(pm, 'avg_trade_return') and pm.avg_trade_return else f"{res.returns.mean():.4%}")]))),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Compute Time", className="card-subtitle text-muted"), html.H4(f"{t_ms} ms")]))),
        ], className="mb-4")
        
        # Chart
        visualizer = BacktestVisualizer(res)
        fig = visualizer.create_interactive_chart(title=f"{symbol} - Performance")
        if fig:
            fig.update_layout(template="plotly_dark", plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)", height=500, legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))
            chart_div = dcc.Graph(figure=fig)
        else:
            chart_div = dbc.Alert("Chart generation failed.", color="warning")
            
        # Log content
        log_content = html.Div()
        if mode == "event" and res.trades is not None and not res.trades.empty:
            log_df = res.trades.copy()
            if 'timestamp' in log_df.columns: log_df['timestamp'] = pd.to_datetime(log_df['timestamp']).dt.strftime('%Y-%m-%d %H:%M:%S')
            for col in ['price', 'pnl', 'realized_pnl', 'quantity', 'commission', 'equity']:
                if col in log_df.columns: log_df[col] = log_df[col].apply(lambda x: f"{x:,.2f}" if pd.notna(x) else "")
            log_content = dash_table.DataTable(data=log_df.to_dict('records'), columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if log_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in log_df.columns
        ], style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'}, page_size=20)
        else:
            log_content = dbc.Alert("Trade logs are only tracked in Event-Driven mode. Vectorized mode executes instantaneous mathematical calculations for speed.", color="info")
            
        # Stats content
        metrics_dict = pm.to_dict()
        clean_metrics = []
        for k, v in metrics_dict.items():
            name_clean = k.replace('_', ' ').title()
            if isinstance(v, float):
                if 'Return' in name_clean or 'Drawdown' in name_clean or 'Rate' in name_clean: v_str = f"{v:.2%}"
                else: v_str = f"{v:.4f}"
            else: v_str = str(v)
            clean_metrics.append({"Metric": name_clean, "Value": v_str})
        stats_content = dash_table.DataTable(data=clean_metrics, columns=[{"name": i, "id": i} for i in ["Metric", "Value"]], style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'})
        
        # Optimization content
        opt_content = html.Div([
            html.P("Runs a quick Parameter Grid Search sweep across parameter ranges to find optimal settings maximizing the Sharpe Ratio.", className="text-muted"),
            dbc.Button("⚙️ Run Parameter Sweep Optimization", id="bt-opt-run-btn", color="secondary", className="mb-3"),
            dcc.Loading(html.Div(id="bt-opt-results"))
        ])
        

        return html.Div([
            dbc.Alert(f"Backtest completed in {t_ms}ms on {len(symbol_df)} days of data.", color="success"),
            metrics_row1, metrics_row2,
            chart_div,
            html.Hr(),
            dbc.Tabs([
                dbc.Tab(log_content, label="📋 Trade Log", tab_id="tab-log"),
                dbc.Tab(html.Div([html.H5("Performance Breakdown Metrics"), stats_content], className="mt-3"), label="📊 Detailed Statistics", tab_id="tab-stats"),
                dbc.Tab(html.Div([html.H5("⚡ Strategy Parameter Optimization Grid"), opt_content], className="mt-3"), label="⚡ Parameter Sweep Optimizer", tab_id="tab-opt")
            ])
        ])
    except Exception as e:
        return dbc.Alert(
            "Backtest execution is blocked by unavailable or incomplete "
            f"unified DAO inputs: {e}",
            color="warning",
        )

@app.callback(
    Output("bt-store-state", "data"),
    Input("bt-run-btn", "n_clicks"),
    State("bt-symbol", "value"), State("bt-start", "value"), State("bt-end", "value"), 
    State("bt-strategy", "value"), State("bt-capital", "value"), State("bt-comm", "value"),
    prevent_initial_call=False
)
def save_bt_state(n_clicks, symbol, start, end, strategy, capital, comm):
    if not n_clicks: return dash.no_update
    return {
        "symbol": symbol, "start": start, "end": end, "strategy": strategy,
        "capital": capital, "comm": comm
    }

@app.callback(
    Output("bt-opt-results", "children"),
    Input("bt-opt-run-btn", "n_clicks"),
    State("bt-store-state", "data"),
    prevent_initial_call=False
)
def run_optimization(n_clicks, bt_state_results):
    if not n_clicks: return dash.no_update
    if not bt_state_results: return dbc.Alert("Run a backtest first.", color="warning")
    
    symbol = bt_state_results["symbol"]
    strategy = bt_state_results["strategy"]
    
    from src.strategies.backtest_adapters import get_strategy_grid
    grid = get_strategy_grid(strategy)
    if not grid:
        return dbc.Alert("Optimization is only supported for standard technical strategies at this time.", color="warning")
    
    try:
        bt_data = BacktestData()
        bt_data.load_from_sql([symbol], bt_state_results["start"], bt_state_results["end"])
        
        optimizer = GridSearch(
            data=bt_data, strategy_type=strategy, metric="sharpe_ratio", maximize=True,
            initial_capital=bt_state_results["capital"], commission_rate=bt_state_results["comm"]
        )
        opt_res = optimizer.optimize(grid, verbose=False, symbol=symbol)
        
        best_cols = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.H6(f"Best {k}", className="card-subtitle text-muted"), html.H4(str(v))]))) for k, v in opt_res.best_params.items()
        ])
        
        results_df = opt_res.to_dataframe()
        if not results_df.empty:
            params_expanded = pd.json_normalize(results_df['params'])
            results_df = pd.concat([params_expanded, results_df.drop(columns=['params'])], axis=1)
            results_df = results_df.sort_values('score', ascending=False)
            
            for col in ['score', 'sharpe']:
                if col in results_df: results_df[col] = results_df[col].apply(lambda x: f"{x:.3f}")
            for col in ['return', 'max_drawdown']:
                if col in results_df: results_df[col] = results_df[col].apply(lambda x: f"{x:.2%}")
            
            res_table = dash_table.DataTable(data=results_df.to_dict('records'), columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if results_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in results_df.columns
        ], style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'}, page_size=10)
            
        return html.Div([
            dbc.Alert(f"Optimization complete! Best Sharpe Ratio: {opt_res.best_score:.3f}", color="success"),
            best_cols,
            html.H6("Full Parameters Scanned Summary", className="mt-4"),
            res_table
        ])
    except Exception as e:
        return dbc.Alert(f"Optimization Sweep failed: {e}", color="danger")
