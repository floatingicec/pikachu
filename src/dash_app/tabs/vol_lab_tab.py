import dash
from dash import html, dcc, dash_table
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd
import numpy as np
from src.pricing.option_strategy_builder import AVAILABLE_STRATEGIES

from src.dash_app.app import app

try:
    from src.risk.vol_surface_fitting import fit_sabr, fit_svi, interpolate_vol, compute_local_vol, render_fitted_vs_market
    from src.pricing.option_strategy_builder import build_strategy, compute_net_premium, compute_strategy_greeks, compute_breakevens, render_payoff_diagram, preset_strategy
    from src.pricing.variance_swap import compute_fair_var_strike, compute_var_swap_mtm, compute_vol_swap_convexity
    from src.risk.cross_asset_vol import normalize_vol_across_assets, compute_vol_of_vol, compute_vol_correlation_matrix, detect_vol_regime
    HAS_VOLLAB = True
except Exception as e:
    HAS_VOLLAB = False
    VOLLAB_ERROR = str(e)

layout = html.Div([
    html.H3("🔬 Vol Lab"),
    html.P("Cross-asset volatility analytics, surface fitting, and exotic option pricing.", className="text-muted"),
    html.Hr(),
    
    html.Div([dbc.Alert(f"Vol Lab failed to load: {VOLLAB_ERROR}", color="danger")]) if not HAS_VOLLAB else html.Div(),
    
    dbc.Tabs([
        dbc.Tab(label="Surface Fitting", tab_id="tab-surf"),
        dbc.Tab(label="Strategy Builder", tab_id="tab-strat"),
        dbc.Tab(label="Cross-Asset Vol", tab_id="tab-cross")
    ], id="vl-tabs", active_tab="tab-surf"),
    
    html.Div(id="vl-tab-content", className="mt-4")
])

@app.callback(
    Output("vl-tab-content", "children"),
    Input("vl-tabs", "active_tab")
)
def render_tab(active_tab):
    if not HAS_VOLLAB: return dbc.Alert("Vol Lab unavailable.", color="danger")
    
    if active_tab == "tab-surf":
        return html.Div([
            html.H5("SABR / SVI Surface Calibration"),
            dbc.Row([
                dbc.Col([
                    html.Label("Asset"), dcc.Dropdown(id="vl-asset", options=[{"label": a, "value": a} for a in ["SPX", "EURUSD", "US10Y", "Brent"]], value="SPX", className="mb-2 text-dark"),
                    html.Label("Model"), dcc.RadioItems(id="vl-model", options=[{"label": " SABR", "value": "SABR"}, {"label": " SVI", "value": "SVI"}], value="SABR", className="mb-3", inputStyle={"margin-right": "5px"}),
                    dbc.Button("Calibrate", id="vl-calib-btn", color="primary")
                ], md=3),
                dbc.Col([
                    html.Div(id="vl-surf-results")
                ], md=9)
            ])
        ])
    elif active_tab == "tab-strat":
        return html.Div([
            html.H5("Multi-Leg Option Strategy Builder"),
            dbc.Row([
                dbc.Col([
                    html.Label("Preset Strategy"), dcc.Dropdown(id="vl-preset", options=[{"label": s, "value": s} for s in AVAILABLE_STRATEGIES], value="Straddle", className="mb-2 text-dark"),
                    html.Label("Spot Price"), dbc.Input(id="vl-spot", type="number", value=100.0, step=1.0, className="mb-3"),
                    dbc.Button("Build & Price", id="vl-build-btn", color="primary")
                ], md=3),
                dbc.Col([
                    html.Div(id="vl-strat-results")
                ], md=9)
            ])
        ])
    elif active_tab == "tab-cross":
        return html.Div([
            html.H5("Cross-Asset Volatility Regime"),
            dbc.Button("Analyze Cross-Asset Vol", id="vl-cross-btn", color="primary", className="mb-3"),
            html.Div(id="vl-cross-results")
        ])
    return html.Div()

@app.callback(
    Output("vl-surf-results", "children"),
    Input("vl-calib-btn", "n_clicks"),
    [State("vl-asset", "value"), State("vl-model", "value")]
)
def calibrate_surface(n_clicks, asset, model):
    if not n_clicks or not HAS_VOLLAB: return dash.no_update
    try:
        from src.data.data_loader import data_loader
        end_date = pd.Timestamp.today()
        start_date = end_date - pd.Timedelta(days=30)
        df = data_loader.get_history([asset], start_date, end_date)
        current_price = df[asset].iloc[-1] if not df.empty and asset in df.columns else 100.0
        
        forward = current_price
        strikes = pd.Series([forward * m for m in [0.85, 0.90, 0.95, 1.0, 1.05, 1.10, 1.15]])
        atm_vol = 0.15
        market_vols = pd.Series([atm_vol + 0.5 * (s/forward - 1)**2 for s in strikes])
        expiry = 1.0
        
        if model == "SABR":
            params = fit_sabr(market_vols, strikes, forward, expiry)
            fig = render_fitted_vs_market(params, pd.DataFrame())
        else:
            params = fit_svi(market_vols, strikes, forward)
            fig = render_fitted_vs_market(params, pd.DataFrame())
            fig.update_layout(title="Fitted SVI vs Market Volatility")
            
        fig.update_layout(template="plotly_dark", plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
        
        return html.Div([
            html.H6(f"Calibrated {model} Parameters"),
            html.Pre(str(params), style={"backgroundColor": "#222", "padding": "10px", "color": "white"}),
            dcc.Graph(figure=fig)
        ])
    except Exception as e:
        return dbc.Alert(f"Calibration Error: {e}", color="danger")

@app.callback(
    Output("vl-strat-results", "children"),
    Input("vl-build-btn", "n_clicks"),
    [State("vl-preset", "value"), State("vl-spot", "value")]
)
def build_strat(n_clicks, preset, spot):
    if not n_clicks or not HAS_VOLLAB: return dash.no_update
    try:
        legs = preset_strategy(preset, spot)
        strategy = build_strategy(legs)
        prem = compute_net_premium(strategy)
        be = compute_breakevens(strategy)
        greeks = compute_strategy_greeks(strategy)
        
        fig = render_payoff_diagram(strategy, [spot*0.7, spot*1.3])
        fig.update_layout(template="plotly_dark", plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
        
        return html.Div([
            dbc.Row([
                dbc.Col([html.H6("Net Premium"), html.H4(f"{prem:.2f}")]),
                dbc.Col([html.H6("Breakevens"), html.H4(str(be))])
            ]),
            html.H6("Greeks", className="mt-3"),
            html.Pre(str(greeks), style={"backgroundColor": "#222", "padding": "10px", "color": "white"}),
            dcc.Graph(figure=fig)
        ])
    except Exception as e:
        return dbc.Alert(f"Builder Error: {e}", color="danger")
