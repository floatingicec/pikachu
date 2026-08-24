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
        
        dcc.Loading(html.Div(id="te-output", className="mt-4"))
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
    if not asset or target is None or horizon is None:
        return dbc.Alert("Please fill in all fields.", color="warning")
        
    try:
        engine = TradeExpressionEngine()
        df = engine.evaluate_expressions(
            view=view,
            asset=asset,
            target_price=float(target),
            horizon_days=int(horizon)
        )
        
        if df is None or df.empty:
            return dbc.Alert("No results or failed to evaluate. Check ticker and data availability.", color="warning")
            
        # Format numeric columns for display
        display_df = df.copy()
        warnings = [
            value
            for value in display_df.get("Data Warnings", pd.Series(dtype=str)).dropna().unique()
            if str(value).strip()
        ]
        warning_alert = (
            dbc.Alert(" ".join(map(str, warnings)), color="warning")
            if warnings
            else html.Div()
        )
        
        table = dash_table.DataTable(
            data=display_df.to_dict('records'),
            columns=[{"name": str(i), "id": str(i)} for i in display_df.columns],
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
        
    except Exception as e:
        return dbc.Alert([
            html.H5("Error evaluating expression"),
            html.P(str(e)),
            html.P(
                "No synthetic spot, volatility, forward, or option values were substituted."
            ),
        ], color="danger")

