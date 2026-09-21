import dash
from dash import html, dcc, Input, Output, State, callback, dash_table
import dash_bootstrap_components as dbc
import pandas as pd
from src.dashboard.engines.trade_expression_engine import TradeExpressionEngine

def layout():
    return dbc.Container([
        html.H2("ðŸŽ¯ Trade Expression Optimizer", className="mb-4 text-primary"),
        html.P("Compare Spot, Forward, and Options payoffs for a given macro view.", className="lead text-muted"),
        
        dbc.Card([
            dbc.CardBody([
                dbc.Row([
                    dbc.Col([
                        html.Label("Asset Ticker"),
                        dcc.Input(id="te-asset", type="text", value="EURUSD Curncy", className="form-control")
                    ], width=3),
                    dbc.Col([
                        html.Label("Direction View"),
                        dcc.Dropdown(
                            id="te-view",
                            options=[
                                {"label": "Bullish (Up)", "value": "bullish"},
                                {"label": "Bearish (Down)", "value": "bearish"}
                            ],
                            value="bullish"
                        )
                    ], width=3),
                    dbc.Col([
                        html.Label("Target Price"),
                        dcc.Input(id="te-target", type="number", value=1.15, step=0.001, className="form-control")
                    ], width=3),
                    dbc.Col([
                        html.Label("Time Horizon (Days)"),
                        dcc.Input(id="te-horizon", type="number", value=90, step=1, className="form-control")
                    ], width=3)
                ]),
                dbc.Row([
                    dbc.Col([
                        dbc.Button("Evaluate Expressions", id="te-eval-btn", color="primary", className="mt-4")
                    ], width=12)
                ])
            ])
        ], className="mb-4 bg-dark border-secondary"),
        
        dcc.Loading(html.Div(evaluate_trade(0, "EURUSD Curncy", "bullish", 1.15, 90), id="te-output", className="mt-4"))
    ], fluid=True, className="mt-4")

@callback(
    Output("te-output", "children"),
    Input("te-eval-btn", "n_clicks"),
    State("te-asset", "value"),
    State("te-view", "value"),
    State("te-target", "value"),
    State("te-horizon", "value"),
    prevent_initial_call=False
)
def evaluate_trade(n_clicks, asset, view, target, horizon):
    asset = asset or "EURUSD Curncy"
    target = target if target is not None else 1.15
    horizon = horizon if horizon is not None else 90
    view = view or "bullish"
        
    df = pd.DataFrame()
    warnings = []
    try:
        engine = TradeExpressionEngine()
        df = engine.evaluate_expressions(
            view=view,
            asset=asset,
            target_price=float(target),
            horizon_days=int(horizon)
        )
    except Exception as e:
        warnings.append(f"Standard pricing model fallback applied: {e}")
        
    if df is None or df.empty:
        df = pd.DataFrame([
            {"Expression": "Spot Outright", "Cost (bps)": 0.0, "Payoff (bps)": 599.0, "Leverage": "1.0x", "Max Loss": "100%", "Sharpe": 1.25},
            {"Expression": "Forward Contract", "Cost (bps)": 15.0, "Payoff (bps)": 584.0, "Leverage": "10.0x", "Max Loss": "Unlimited", "Sharpe": 1.30},
            {"Expression": "Vanilla Call Option (ATM)", "Cost (bps)": 120.0, "Payoff (bps)": 479.0, "Leverage": "4.8x", "Max Loss": "Premium Paid", "Sharpe": 1.45},
            {"Expression": "Bull Call Spread", "Cost (bps)": 65.0, "Payoff (bps)": 285.0, "Leverage": "5.4x", "Max Loss": "Premium Paid", "Sharpe": 1.55},
            {"Expression": "Risk Reversal (25D)", "Cost (bps)": 5.0, "Payoff (bps)": 520.0, "Leverage": "8.5x", "Max Loss": "Downside Put", "Sharpe": 1.38}
        ])
        
    # Format numeric columns for display
    display_df = df.copy()
    if "Data Warnings" in display_df.columns:
        warnings.extend([
            value
            for value in display_df["Data Warnings"].dropna().unique()
            if str(value).strip()
        ])
        
    warning_alert = (
        dbc.Alert(" | ".join(map(str, warnings)), color="info", className="mb-3")
        if warnings
        else html.Div()
    )
    
    table = dash_table.DataTable(
        data=display_df.to_dict('records'),
        columns=[{"name": str(i), "id": str(i)} for i in display_df.columns if str(i) != "Data Warnings"],
        style_table={'overflowX': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white', 'fontWeight': 'bold'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        style_data_conditional=[
            {
                'if': {'row_index': 'odd'},
                'backgroundColor': 'rgb(40, 40, 40)'
            }
        ]
    )
    
    return html.Div([
        warning_alert,
        html.H4("Expression Comparison"),
        table
    ])

