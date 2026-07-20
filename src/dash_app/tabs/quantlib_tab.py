import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
import dash_bootstrap_components as dbc
import pandas as pd
import datetime as _dt

from src.dashboard.utils import apply_plotly_theme
from src.dashboard.engines.fx_points_engine import FXPointsEngine
from src.pricing.ql_opt import ql_opt
from src.dashboard.utils import _load_universes
import plotly.graph_objects as go

def get_available_fx_universes():
    try:
        univs = _load_universes()
        fx = univs.get("G10 FX", []) + univs.get("EM FX", [])
        return fx if fx else ["USDCNH", "EURUSD", "GBPUSD", "USDJPY", "USDSGD", "USDKRW", "USDHKD", "AUDUSD", "NZDUSD", "USDEUR"]
    except Exception:
        return ["USDCNH", "EURUSD", "GBPUSD", "USDJPY", "USDSGD", "USDKRW", "USDHKD", "AUDUSD", "NZDUSD", "USDEUR"]

def _create_fx_scanner_layout():
    return html.Div([
        html.P("Fetch FX forward points, compute implied yields vs SOFR benchmark and local rate benchmarks, and identify asymmetric opportunities.", className="text-muted"),
        dbc.Row([
            dbc.Col([
                html.Label("FX Pair"),
                dbc.Select(
                    id="ql-fwd-pair",
                    options=[{"label": p, "value": p} for p in get_available_fx_universes()],
                    value="USDCNH"
                )
            ], width=2),
            dbc.Col([
                html.Label("Imply"),
                dbc.RadioItems(
                    id="ql-fwd-imply",
                    options=[
                        {"label": "Quote", "value": "quote"},
                        {"label": "Base", "value": "base"}
                    ],
                    value="quote",
                    inline=True
                )
            ], width=2),
            dbc.Col([
                html.Label("Show turn types"),
                dcc.Dropdown(
                    id="ql-fwd-turns",
                    options=[{"label": t, "value": t} for t in ["Month-End", "Quarter-End", "Year-End", "IMM", "Holiday"]],
                    value=["Month-End", "Quarter-End", "Year-End", "IMM", "Holiday"],
                    multi=True
                )
            ], width=3),
            dbc.Col([
                html.Label("Spot Shock (%)"),
                dcc.Slider(
                    id="ql-fwd-spot-shock",
                    min=-10.0, max=10.0, step=0.5, value=0.0,
                    marks={-10: "-10", 0: "0", 10: "10"}
                )
            ], width=2),
            dbc.Col([
                html.Label("Base Rate Shock (bps)"),
                dcc.Slider(
                    id="ql-fwd-rate-shock",
                    min=-200, max=200, step=10, value=0,
                    marks={-200: "-200", 0: "0", 200: "200"}
                )
            ], width=3),
        ], className="mb-3"),
        
        dbc.Button("Run Forward Scan", id="ql-fwd-scan-btn", color="primary", className="mb-4"),
        
        dcc.Loading([
            html.Div(id="ql-fwd-metrics", className="mb-3"),
            html.Div(id="ql-fwd-table-container", className="mb-3"),
            dbc.Row([
                dbc.Col(dcc.Graph(id="ql-fwd-fig-comp"), width=6),
                dbc.Col(dcc.Graph(id="ql-fwd-fig-yld"), width=6),
            ])
        ])
    ])

def _create_options_pricer_layout():
    return html.Div([
        html.P("Price Vanilla FX options with QuantLib.", className="text-muted"),
        dbc.Row([
            dbc.Col([
                html.Label("Spot"),
                dbc.Input(id="ql-opt-spot", type="number", value=7.25, step=0.0001)
            ], width=2),
            dbc.Col([
                html.Label("Strike"),
                dbc.Input(id="ql-opt-strike", type="number", value=7.30, step=0.0001)
            ], width=2),
            dbc.Col([
                html.Label("Type"),
                dbc.Select(id="ql-opt-type", options=[{"label": "Call", "value": "call"}, {"label": "Put", "value": "put"}], value="call")
            ], width=2),
            dbc.Col([
                html.Label("Exercise"),
                dbc.Select(id="ql-opt-exercise", options=[{"label": "European", "value": "european"}, {"label": "American", "value": "american"}], value="european")
            ], width=2),
        ], className="mb-3"),
        dbc.Row([
            dbc.Col([
                html.Label("Expiry Date"),
                dcc.DatePickerSingle(
                    id="ql-opt-expiry",
                    date=_dt.date.today() + _dt.timedelta(days=90),
                    display_format='YYYY-MM-DD'
                )
            ], width=2),
            dbc.Col([
                html.Label("Volatility (%)"),
                dbc.Input(id="ql-opt-vol", type="number", value=8.5, step=0.1)
            ], width=2),
            dbc.Col([
                html.Label("Risk-Free Rate (%)"),
                dbc.Input(id="ql-opt-rf", type="number", value=5.25, step=0.1)
            ], width=2),
            dbc.Col([
                html.Label("Div/Foreign Rate (%)"),
                dbc.Input(id="ql-opt-div", type="number", value=2.5, step=0.1)
            ], width=2),
        ], className="mb-3"),
        dbc.Button("Price Option", id="ql-opt-price-btn", color="primary", className="mb-4"),
        
        html.Div(id="ql-opt-results", className="mb-3")
    ])



def layout():
    return dbc.Container([
        html.H2("📈 QuantLib Pricer", className="mb-4 text-primary"),
        dbc.Tabs([
            dbc.Tab(label="FX Forward Scanner", children=[html.Div(_create_fx_scanner_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="Options Pricer", children=[html.Div(_create_options_pricer_layout(), className="p-3 border border-top-0 rounded-bottom")]),
        ])
    ], fluid=True, className="mt-4")


# --- Callbacks ---

@callback(
    Output("ql-opt-spot", "value"),
    Input("ql-fwd-pair", "value"),
)
def update_options_pricer_spot(pair):
    try:
        from src.data.data_loader import data_loader
        import datetime as _dt
        end = _dt.date.today()
        start = end - _dt.timedelta(days=5)
        target = pair if pair else "USDCNH"
        df = data_loader.get_history([target], start, end)
        if df is not None and not df.empty and target in df.columns:
            return float(df[target].dropna().iloc[-1])
    except Exception:
        pass
    return dash.no_update

@callback(
    Output("ql-fwd-metrics", "children"),
    Output("ql-fwd-table-container", "children"),
    Output("ql-fwd-fig-comp", "figure"),
    Output("ql-fwd-fig-yld", "figure"),
    Input("ql-fwd-scan-btn", "n_clicks"),
    State("ql-fwd-pair", "value"),
    State("ql-fwd-imply", "value"),
    State("ql-fwd-turns", "value"),
    State("ql-fwd-spot-shock", "value"),
    State("ql-fwd-rate-shock", "value"),
    prevent_initial_call=True
)
def run_fwd_scan(n_clicks, pair, imply, turns, spot_shock, rate_shock):
    engine = FXPointsEngine()
    res = engine.get_forward_scanner_analysis(
        pair, spot_shock, rate_shock,
        imply_leg=imply,
        turn_types=turns if turns else None,
    )
    
    if not res['success']:
        return html.Div(res['msg'], className="text-danger"), no_update, no_update, no_update
        
    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Spot"), html.H4(f"{res['spot']:.4f}")])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Base"), html.H4(res['base_info'])])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Quote"), html.H4(res['quote_info'])])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Best Carry"), html.H4(f"{res['best_carry'][0]} ({res['best_carry'][1]:.2f}%)")])), width=3),
    ], className="mb-3")
    
    df = res['df_styled'].data if hasattr(res['df_styled'], 'data') else res['df_styled'] # it returns styled df in streamlit, but raw df is accessible or we just use raw df if engine provides it
    # Engine returns df_styled. We need raw df for Dash DataTable.
    # Let's extract raw df from engine result or just assume it is a pandas DataFrame if it's not styled yet.
    if hasattr(df, 'data'):
        df = df.data
    
    table = dash_table.DataTable(
        data=df.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in df.columns
        ],
        style_table={'overflowX': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
    )
    
    fig_comp = res['fig_comp']
    fig_yld = res['fig_yld']
    if fig_comp: apply_plotly_theme(fig_comp)
    if fig_yld: apply_plotly_theme(fig_yld)
    
    return metrics, table, fig_comp or go.Figure(), fig_yld or go.Figure()


@callback(
    Output("ql-opt-results", "children"),
    Input("ql-opt-price-btn", "n_clicks"),
    State("ql-opt-spot", "value"),
    State("ql-opt-strike", "value"),
    State("ql-opt-type", "value"),
    State("ql-opt-exercise", "value"),
    State("ql-opt-expiry", "date"),
    State("ql-opt-vol", "value"),
    State("ql-opt-rf", "value"),
    State("ql-opt-div", "value"),
    prevent_initial_call=True
)
def run_options_pricer(n_clicks, spot, strike, opt_type, exercise, expiry, vol, rf, div):
    val_date = _dt.date.today()
    expiry_date = _dt.datetime.strptime(expiry.split('T')[0], '%Y-%m-%d').date()
    
    try:
        result = ql_opt.van_opt(
            spot=spot, strike=strike, expiry=expiry_date, val_date=val_date,
            option_type=opt_type, rf_rate=rf/100, vol_structure=vol/100, div_yield=div/100,
            exercise=exercise
        )
        return dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Price"), html.H4(f"{result.get('price', 0):.4f}")])), width=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Delta"), html.H4(f"{result.get('delta', 0):.4f}")])), width=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Gamma"), html.H4(f"{result.get('gamma', 0):.6f}")])), width=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Theta (d)"), html.H4(f"{result.get('theta', 0):.4f}")])), width=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Vega"), html.H4(f"{result.get('vega', 0):.4f}")])), width=2),
        ])
    except Exception as e:
        return html.Div(f"Error: {e}", className="text-danger")
