import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
import dash_bootstrap_components as dbc
import pandas as pd
import numpy as np
import datetime as _dt
import plotly.graph_objects as go

from src.dashboard.utils import apply_plotly_theme
from src.pricing import mc_price_paths
from src.risk import mc_portfolio_risk
from src.data import dao
from src.pricing import mc_options_pricer
from src.pricing import mc_fx_forward


def _warning_figure(message):
    figure = go.Figure()
    figure.add_annotation(
        text=message,
        x=0.5,
        y=0.5,
        xref="paper",
        yref="paper",
        showarrow=False,
        font={"color": "#ffb74d", "size": 14},
    )
    figure.update_layout(template="plotly_dark", height=350)
    return figure


def _load_portfolio_history(tickers, start, end, data_access=None):
    data_access = data_access or dao
    result = data_access.market.history(
        symbols=tuple(tickers),
        start=start.date() if hasattr(start, "date") else start,
        end=end.date() if hasattr(end, "date") else end,
        fields=("close_price",),
    )
    frame = result.require_usable()
    if {"trade_date", "symbol", "close_price"}.issubset(frame.columns):
        prices = (
            frame.assign(trade_date=pd.to_datetime(frame["trade_date"]))
            .pivot(index="trade_date", columns="symbol", values="close_price")
            .sort_index()
        )
    else:
        prices = frame.copy()
    missing = [ticker for ticker in tickers if ticker not in prices.columns]
    if missing:
        raise RuntimeError(
            "Unified DAO history is missing required tickers: "
            + ", ".join(missing)
        )
    prices = prices.loc[:, tickers].apply(pd.to_numeric, errors="coerce")
    if len(prices.dropna(how="all")) < 30:
        raise RuntimeError(
            "At least 30 canonical history observations are required "
            "for portfolio Monte Carlo."
        )
    return prices


def _unavailable_figure(message):
    figure = go.Figure()
    figure.add_annotation(
        text=message,
        x=0.5,
        y=0.5,
        xref="paper",
        yref="paper",
        showarrow=False,
    )
    apply_plotly_theme(figure)
    return figure


def _create_price_paths_layout():
    return html.Div([
        html.P("Geometric Brownian Motion Paths", className="text-muted"),
        dbc.Row([
            dbc.Col([
                html.Label("Ticker Symbol"),
                dbc.Input(id="mc-paths-ticker", value="SPX")
            ], width=2),
            dbc.Col([
                html.Label("Initial Price (S0)"),
                dbc.Input(id="mc-paths-s0", type="number", value=100.0, step=0.1)
            ], width=2),
            dbc.Col([
                html.Label("Drift (mu)"),
                dbc.Input(id="mc-paths-mu", type="number", value=0.08, step=0.01)
            ], width=2),
            dbc.Col([
                html.Label("Volatility (sigma)"),
                dbc.Input(id="mc-paths-sigma", type="number", value=0.20, step=0.01)
            ], width=2),
        ], className="mb-3"),
        dbc.Row([
            dbc.Col([
                html.Label("Time horizon (years)"),
                dbc.Input(id="mc-paths-t", type="number", value=1.0, step=0.1)
            ], width=2),
            dbc.Col([
                html.Label("Paths"),
                dbc.Input(id="mc-paths-n", type="number", value=1000, step=100)
            ], width=2),
            dbc.Col([
                html.Label("Include Jumps"),
                dbc.Checklist(
                    id="mc-paths-jumps",
                    options=[{"label": "Yes", "value": "yes"}],
                    value=[]
                )
            ], width=2),
            dbc.Col([
                html.Label("Jump Intensity"),
                dbc.Input(id="mc-paths-lam", type="number", value=1.0, step=0.1)
            ], width=2),
        ], className="mb-3"),
        dbc.Button("Run Path Simulation", id="mc-paths-run-btn", color="primary", className="mb-4"),
        
        dcc.Loading([
            dbc.Row([
                dbc.Col(dcc.Graph(id="mc-paths-fan-chart"), width=6),
                dbc.Col(dcc.Graph(id="mc-paths-sample-chart"), width=6),
            ]),
            html.Div(id="mc-paths-stats-table", className="mt-3")
        ])
    ])

def _create_portfolio_risk_layout():
    return html.Div([
        html.P("Portfolio Risk (VaR & CVaR)", className="text-muted"),
        dbc.Row([
            dbc.Col([
                html.Label("Tickers (comma-separated)"),
                dbc.Input(id="mc-pr-tickers", value="CNH Curncy,XAU Curncy,ES1 Index")
            ], width=4),
            dbc.Col([
                html.Label("Simulation Method"),
                dbc.Select(id="mc-pr-method", options=[
                    {"label": "Bootstrap", "value": "bootstrap"},
                    {"label": "Parametric", "value": "parametric"}
                ], value="bootstrap")
            ], width=2),
            dbc.Col([
                html.Label("Risk-Free Rate (annual)"),
                dbc.Input(id="mc-pr-rfr", type="number", value=0.05, step=0.005)
            ], width=2),
        ], className="mb-3"),
        dbc.Row([
            dbc.Col([
                html.Label("Simulations"),
                dcc.Slider(id="mc-pr-n", min=1000, max=50000, step=1000, value=10000, marks={1000:"1k", 50000:"50k"})
            ], width=4),
            dbc.Col([
                html.Label("Time Horizon (days)"),
                dcc.Slider(id="mc-pr-horizon", min=21, max=504, step=21, value=252, marks={21:"1m", 252:"1y"})
            ], width=4),
            dbc.Col([
                html.Label("Historical Lookback (days)"),
                dcc.Slider(id="mc-pr-lookback", min=252, max=1260, step=252, value=504, marks={252:"1y", 1260:"5y"})
            ], width=4),
        ], className="mb-4"),
        dbc.Button("Run Portfolio Simulation", id="mc-pr-run-btn", color="primary", className="mb-4"),
        
        dcc.Loading([
            html.Div(id="mc-pr-metrics-table", className="mb-4"),
            dbc.Row([
                dbc.Col(dcc.Graph(id="mc-pr-return-dist"), width=4),
                dbc.Col(dcc.Graph(id="mc-pr-drawdown-dist"), width=4),
                dbc.Col(dcc.Graph(id="mc-pr-sharpe-dist"), width=4),
            ])
        ])
    ])

def _create_options_pricer_layout():
    return html.Div([
        html.P("Options Pricer (Monte Carlo)", className="text-muted"),
        dbc.Row([
            dbc.Col([
                html.Label("Spot Price (S0)"),
                dbc.Input(id="mc-op-s0", type="number", value=100.0)
            ], width=2),
            dbc.Col([
                html.Label("Strike (K)"),
                dbc.Input(id="mc-op-k", type="number", value=100.0)
            ], width=2),
            dbc.Col([
                html.Label("Maturity (years)"),
                dbc.Input(id="mc-op-t", type="number", value=0.25, step=0.01)
            ], width=2),
            dbc.Col([
                html.Label("Risk-Free Rate"),
                dbc.Input(id="mc-op-r", type="number", value=0.05, step=0.01)
            ], width=2),
            dbc.Col([
                html.Label("Volatility (σ)"),
                dbc.Input(id="mc-op-sigma", type="number", value=0.20, step=0.01)
            ], width=2),
        ], className="mb-3"),
        dbc.Row([
            dbc.Col([
                html.Label("Option Type"),
                dbc.Select(id="mc-op-type", options=[{"label": "Call", "value": "call"}, {"label": "Put", "value": "put"}], value="call")
            ], width=2),
            dbc.Col([
                html.Label("Paths"),
                dbc.Input(id="mc-op-n", type="number", value=50000, step=1000)
            ], width=2),
            dbc.Col([
                html.Label("Steps"),
                dbc.Input(id="mc-op-steps", type="number", value=100, step=10)
            ], width=2),
            dbc.Col([
                html.Label("Style"),
                dbc.Select(id="mc-op-style", options=[{"label": "European", "value": "European"}, {"label": "Exotic", "value": "Exotic"}], value="European")
            ], width=2),
        ], className="mb-3"),
        dbc.Row([
            dbc.Col([
                html.Label("Barrier Type"),
                dbc.Select(id="mc-op-btype", options=[
                    {"label": "Up and Out", "value": "up-and-out"},
                    {"label": "Down and Out", "value": "down-and-out"},
                    {"label": "Up and In", "value": "up-and-in"},
                    {"label": "Down and In", "value": "down-and-in"}
                ], value="up-and-out")
            ], width=2),
            dbc.Col([
                html.Label("Barrier Level"),
                dbc.Input(id="mc-op-barrier", type="number", value=110.0)
            ], width=2),
            dbc.Col([
                html.Label("Rebate"),
                dbc.Input(id="mc-op-rebate", type="number", value=0.0)
            ], width=2),
        ], className="mb-4", id="mc-op-exotic-row", style={"display": "none"}),
        
        dbc.Button("Run Options Simulation", id="mc-op-run-btn", color="primary", className="mb-4"),
        
        dcc.Loading([
            html.Div(id="mc-op-metrics", className="mb-3"),
            dbc.Row([
                dbc.Col(html.Div(id="mc-op-summary-table"), width=6),
                dbc.Col(html.Div(id="mc-op-greeks-table"), width=6),
            ]),
            dbc.Row([
                dbc.Col(dcc.Graph(id="mc-op-payoff-fig"), width=4),
                dbc.Col(dcc.Graph(id="mc-op-paths-fig"), width=4),
                dbc.Col(dcc.Graph(id="mc-op-greeks-fig"), width=4),
            ], className="mt-3")
        ])
    ])

def _create_fx_forward_layout():
    return html.Div([
        html.P("FX Forward Monte Carlo", className="text-muted"),
        dbc.Row([
            dbc.Col([
                html.Label("FX Pair"),
                dbc.Select(id="mc-fx-pair", options=[
                    {"label": "USDCNH", "value": "USDCNH"},
                    {"label": "USDJPY", "value": "USDJPY"},
                    {"label": "USDSGD", "value": "USDSGD"},
                    {"label": "USDKRW", "value": "USDKRW"},
                    {"label": "EURUSD", "value": "EURUSD"}
                ], value="USDCNH")
            ], width=2),
            dbc.Col([
                html.Label("Spot Rate"),
                dbc.Input(id="mc-fx-spot", type="number", value=7.25, step=0.0001)
            ], width=2),
            dbc.Col([
                html.Label("Base Rate (annual)"),
                dbc.Input(id="mc-fx-rbase", type="number", value=0.05, step=0.001)
            ], width=2),
            dbc.Col([
                html.Label("Quote Rate (annual)"),
                dbc.Input(id="mc-fx-rquote", type="number", value=0.03, step=0.001)
            ], width=2),
            dbc.Col([
                html.Label("FX Volatility (σ)"),
                dbc.Input(id="mc-fx-sigma", type="number", value=0.06, step=0.001)
            ], width=2),
        ], className="mb-3"),
        dbc.Row([
            dbc.Col([
                html.Label("Tenors"),
                dcc.Dropdown(
                    id="mc-fx-tenors",
                    options=[{"label": t, "value": t} for t in ["1M", "3M", "6M", "9M", "1Y"]],
                    value=["1M", "3M", "6M", "1Y"],
                    multi=True
                )
            ], width=4),
            dbc.Col([
                html.Label("Paths"),
                dcc.Slider(id="mc-fx-n", min=1000, max=20000, step=1000, value=10000)
            ], width=4),
        ], className="mb-4"),
        
        dbc.Button("Run FX Forward Simulation", id="mc-fx-run-btn", color="primary", className="mb-4"),
        
        dcc.Loading([
            html.Div(id="mc-fx-summary-table", className="mb-4"),
            dbc.Row([
                dbc.Col(dcc.Graph(id="mc-fx-fwd-dist"), width=3),
                dbc.Col(dcc.Graph(id="mc-fx-carry"), width=3),
                dbc.Col(dcc.Graph(id="mc-fx-paths"), width=3),
                dbc.Col(dcc.Graph(id="mc-fx-vol-sens"), width=3),
            ])
        ])
    ])

def layout():
    return dbc.Container([
        html.H2("🎲 Monte Carlo Simulation Hub", className="mb-4 text-primary"),
        dbc.Tabs(
            [
                dbc.Tab(
                    label="Price Paths",
                    tab_id="mc-price-paths-tab",
                    children=[
                        html.Div(
                            _create_price_paths_layout(),
                            className="p-3 border border-top-0 rounded-bottom",
                        )
                    ],
                ),
                dbc.Tab(
                    label="Portfolio Risk",
                    tab_id="mc-portfolio-risk-tab",
                    children=[
                        html.Div(
                            _create_portfolio_risk_layout(),
                            className="p-3 border border-top-0 rounded-bottom",
                        )
                    ],
                ),
                dbc.Tab(
                    label="Options Pricer",
                    tab_id="mc-options-pricer-tab",
                    children=[
                        html.Div(
                            _create_options_pricer_layout(),
                            className="p-3 border border-top-0 rounded-bottom",
                        )
                    ],
                ),
                dbc.Tab(
                    label="FX Forward MC",
                    tab_id="mc-fx-forward-tab",
                    children=[
                        html.Div(
                            _create_fx_forward_layout(),
                            className="p-3 border border-top-0 rounded-bottom",
                        )
                    ],
                ),
            ],
            active_tab="mc-price-paths-tab",
        )
    ], fluid=True, className="mt-4")

# --- Callbacks ---

@callback(
    Output("mc-paths-fan-chart", "figure"),
    Output("mc-paths-sample-chart", "figure"),
    Output("mc-paths-stats-table", "children"),
    Input("mc-paths-run-btn", "n_clicks"),
    State("mc-paths-ticker", "value"),
    State("mc-paths-s0", "value"),
    State("mc-paths-mu", "value"),
    State("mc-paths-sigma", "value"),
    State("mc-paths-t", "value"),
    State("mc-paths-n", "value"),
    State("mc-paths-jumps", "value"),
    State("mc-paths-lam", "value"),
    prevent_initial_call=False
)
def run_price_paths(n_clicks, ticker, s0, mu, sigma, t, n, jumps, lam):
    include_jumps = "yes" in jumps
    res = mc_price_paths.run_simulation(
        ticker=ticker, S0=s0, mu=mu, sigma=sigma, T=t,
        n_paths=int(n), include_jumps=include_jumps, lam=lam if include_jumps else 1.0
    )
    
    apply_plotly_theme(res['fan_chart'])
    apply_plotly_theme(res['sample_chart'])
    
    stats_df = res['stats']
    # If stats is a Series (usually from pd.describe()), convert to DataFrame
    if isinstance(stats_df, pd.Series):
        stats_df = stats_df.to_frame().reset_index()
        stats_df.columns = ['Statistic', 'Value']
        
    table = dash_table.DataTable(
        data=stats_df.to_dict('records'),
        columns=[{"name": str(i), "id": str(i)} for i in stats_df.columns],
        style_table={'overflowX': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
    )
    
    return res['fan_chart'], res['sample_chart'], table


@callback(
    Output("mc-pr-metrics-table", "children"),
    Output("mc-pr-return-dist", "figure"),
    Output("mc-pr-drawdown-dist", "figure"),
    Output("mc-pr-sharpe-dist", "figure"),
    Input("mc-pr-run-btn", "n_clicks"),
    State("mc-pr-tickers", "value"),
    State("mc-pr-method", "value"),
    State("mc-pr-rfr", "value"),
    State("mc-pr-n", "value"),
    State("mc-pr-horizon", "value"),
    State("mc-pr-lookback", "value"),
    prevent_initial_call=False
)
def run_portfolio_risk(n_clicks, tickers_raw, method, rfr, n, horizon, lookback):
    tickers = [t.strip() for t in tickers_raw.split(",") if t.strip()]
    _end = _dt.datetime.now()
    _start = _end - _dt.timedelta(days=lookback)
    
    try:
        prices = _load_portfolio_history(tickers, _start, _end)
        price_data = {
            ticker: prices[ticker].dropna()
            for ticker in tickers
        }
    except Exception as exc:
        message = (
            f"Portfolio Monte Carlo is blocked: {exc}. "
            "No synthetic price paths were substituted."
        )
        figure = _unavailable_figure(message)
        return (
            dbc.Alert(message, color="danger"),
            figure,
            _unavailable_figure(message),
            _unavailable_figure(message),
        )
            
    res = mc_portfolio_risk.run_portfolio_simulation(
        tickers=tickers,
        n_simulations=n,
        time_horizon=horizon,
        method=method,
        risk_free_rate=rfr,
        price_data=price_data,
        seed=42
    )
    
    metrics_df = res['metrics_df']
    if isinstance(metrics_df, pd.Series):
        metrics_df = metrics_df.to_frame().reset_index()
        metrics_df.columns = ['Metric', 'Value']
        
    table = dash_table.DataTable(
        data=metrics_df.to_dict('records'),
        columns=[{"name": str(i), "id": str(i)} for i in metrics_df.columns],
        style_table={'overflowX': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
    )
    
    fig_ret = res.get('return_dist_fig', go.Figure())
    fig_dd = res.get('drawdown_dist_fig', go.Figure())
    fig_shp = res.get('sharpe_dist_fig', go.Figure())
    
    apply_plotly_theme(fig_ret)
    apply_plotly_theme(fig_dd)
    apply_plotly_theme(fig_shp)
    
    return table, fig_ret, fig_dd, fig_shp


@callback(
    Output("mc-op-exotic-row", "style"),
    Input("mc-op-style", "value")
)
def toggle_exotic_row(style):
    if style == "Exotic":
        return {"display": "flex"}
    return {"display": "none"}

@callback(
    Output("mc-op-metrics", "children"),
    Output("mc-op-summary-table", "children"),
    Output("mc-op-greeks-table", "children"),
    Output("mc-op-payoff-fig", "figure"),
    Output("mc-op-paths-fig", "figure"),
    Output("mc-op-greeks-fig", "figure"),
    Input("mc-op-run-btn", "n_clicks"),
    State("mc-op-s0", "value"),
    State("mc-op-k", "value"),
    State("mc-op-t", "value"),
    State("mc-op-r", "value"),
    State("mc-op-sigma", "value"),
    State("mc-op-type", "value"),
    State("mc-op-n", "value"),
    State("mc-op-steps", "value"),
    State("mc-op-style", "value"),
    State("mc-op-btype", "value"),
    State("mc-op-barrier", "value"),
    State("mc-op-rebate", "value"),
    prevent_initial_call=False
)
def run_options_pricer_mc(n_clicks, s0, k, t, r, sigma, opt_type, n, steps, style, btype, barrier, rebate):
    if style == "European":
        res = mc_options_pricer.run_options_simulation(
            S0=s0, K=k, T=t, r=r, sigma=sigma,
            option_type=opt_type, n_paths=n, n_steps=steps, seed=42
        )
    else:
        e_type = "european_barrier_" + str(btype).replace('-and-', '_').replace('out', 'knockout').replace('in', 'knockin')
        res = mc_options_pricer.run_exotic_options_simulation(
            S0=s0, K=k, T=t, r=r, sigma=sigma,
            option_type=opt_type, exotic_type=e_type,
            barrier=barrier,
            n_paths=n, n_steps=steps, seed=42
        )
        
    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("MC Option Price"), html.H4(f"{res['price']:.4f}")])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Std Error"), html.H4(f"{res['std_error']:.6f}")])), width=3),
    ])
    
    def _df_to_table(df):
        if isinstance(df, pd.Series):
            df = df.to_frame().reset_index()
            df.columns = ['Metric', 'Value']
        elif isinstance(df, pd.DataFrame) and 'index' not in df.columns and df.index.name != None:
            df = df.reset_index()
        return dash_table.DataTable(
            data=df.to_dict('records'),
            columns=[{"name": str(i), "id": str(i)} for i in df.columns],
            style_table={'overflowX': 'auto'},
            style_cell={'textAlign': 'left'},
            style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
            style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        )
    
    summary_table = _df_to_table(res['summary'])
    greeks_table = _df_to_table(res['greeks_df'])
    
    fig_payoff = res.get('payoff_fig', go.Figure())
    fig_paths = res.get('paths_fig', go.Figure())
    fig_greeks = res.get('greeks_fig', go.Figure())
    
    apply_plotly_theme(fig_payoff)
    apply_plotly_theme(fig_paths)
    apply_plotly_theme(fig_greeks)
    
    return metrics, summary_table, greeks_table, fig_payoff, fig_paths, fig_greeks


@callback(
    Output("mc-fx-spot", "value"),
    Input("mc-fx-pair", "value")
)
def update_fx_spot_default(pair):
    FX_PAIRS = {
        "USDCNH": 7.25,
        "USDJPY": 155.0,
        "USDSGD": 1.35,
        "USDKRW": 1350.0,
        "EURUSD": 1.08,
    }
    return FX_PAIRS.get(pair, 1.0)


@callback(
    Output("mc-fx-summary-table", "children"),
    Output("mc-fx-fwd-dist", "figure"),
    Output("mc-fx-carry", "figure"),
    Output("mc-fx-paths", "figure"),
    Output("mc-fx-vol-sens", "figure"),
    Input("mc-fx-run-btn", "n_clicks"),
    State("mc-fx-pair", "value"),
    State("mc-fx-spot", "value"),
    State("mc-fx-rbase", "value"),
    State("mc-fx-rquote", "value"),
    State("mc-fx-sigma", "value"),
    State("mc-fx-tenors", "value"),
    State("mc-fx-n", "value"),
    prevent_initial_call=False
)
def run_fx_forward_mc(n_clicks, pair, spot, rbase, rquote, sigma, tenors, n):
    base_ccy = pair[:3]
    quote_ccy = pair[3:]
    
    res = mc_fx_forward.run_fx_forward_simulation(
        base_ccy=base_ccy, quote_ccy=quote_ccy,
        spot=spot, r_base=rbase, r_quote=rquote,
        sigma=sigma, tenors=tenors or ["1M", "3M", "6M", "1Y"],
        n_paths=n, seed=42
    )
    
    df = res['summary_df']
    if isinstance(df, pd.DataFrame) and 'index' not in df.columns:
        df = df.reset_index()
        
    table = dash_table.DataTable(
        data=df.to_dict('records'),
        columns=[{"name": str(i), "id": str(i)} for i in df.columns],
        style_table={'overflowX': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
    )
    
    fig_fwd = res.get('forward_dist_fig', go.Figure())
    fig_carry = res.get('carry_fig', go.Figure())
    fig_paths = res.get('paths_fig', go.Figure())
    fig_vol = res.get('vol_sensitivity_fig', go.Figure())
    
    apply_plotly_theme(fig_fwd)
    apply_plotly_theme(fig_carry)
    apply_plotly_theme(fig_paths)
    apply_plotly_theme(fig_vol)
    
    return table, fig_fwd, fig_carry, fig_paths, fig_vol
