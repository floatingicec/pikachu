import dash
from dash import html, dcc, Input, Output, State, callback, dash_table
from src.dash_app.components.perspective_grid import PerspectiveDataTable
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd
from src.analytics.engines.trade_expression_engine import TradeExpressionEngine

def layout():
    return dbc.Container([
        html.H2("🎯 Trade Expression Optimizer & Payoff Architecture", className="mb-4 text-primary"),
        html.P("Compare Spot, Forward Outrights, Vertical Spreads, and Collars/Risk Reversals across terminal payoffs.", className="lead text-muted"),
        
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
    asset = asset or "EURUSD Curncy"
    target = target if target is not None else 1.15
    horizon = horizon if horizon is not None else 90
    view = view or "bullish"
        
    df = pd.DataFrame()
    payoff_data = {}
    warnings = []
    try:
        engine = TradeExpressionEngine()
        df = engine.evaluate_expressions(
            view=view,
            asset=asset,
            target_price=float(target),
            horizon_days=int(horizon)
        )
        payoff_data = engine.compute_payoff_curves(
            view=view,
            asset=asset,
            target_price=float(target),
            horizon_days=int(horizon)
        )
    except Exception as e:
        warnings.append(f"Standard pricing model fallback applied: {e}")
        
    if df is None or df.empty:
        return html.Div(
            dbc.Alert(
                f"DataStatus.UNAVAILABLE: Trade expression pricing engine could not evaluate expressions for {asset}. "
                "Underlying market pricing curves or volatility quotes are unavailable in Unified DAO.",
                color="warning",
                className="my-3"
            )
        )
        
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
    
    table = PerspectiveDataTable(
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

    # Build Interactive Payoff Architecture Plotly Chart
    payoff_fig = go.Figure()
    if payoff_data and "spot_range" in payoff_data:
        x_spots = payoff_data["spot_range"]
        payoffs = payoff_data["payoffs"]
        spot_ref = payoff_data.get("spot", 1.0)
        target_ref = payoff_data.get("target", 1.0)

        # Traces
        colors = {
            "Spot": "rgba(156, 163, 175, 0.8)",
            "Forward": "#ff9100",
            "ATM Option": "#00e5ff",
            "Spread": "#00e676",
            "Risk Reversal": "#d500f9",
        }
        widths = {"Spot": 1.5, "Forward": 2.5, "ATM Option": 2.0, "Spread": 2.5, "Risk Reversal": 2.5}
        dashes = {"Spot": "dash", "Forward": "solid", "ATM Option": "solid", "Spread": "solid", "Risk Reversal": "dot"}

        for name, y_vals in payoffs.items():
            payoff_fig.add_trace(go.Scatter(
                x=x_spots,
                y=y_vals,
                mode="lines",
                name=name,
                line=dict(color=colors.get(name, "#ffffff"), width=widths.get(name, 2.0), dash=dashes.get(name, "solid"))
            ))

        # Vertical line at current spot
        payoff_fig.add_vline(x=spot_ref, line_width=1.5, line_dash="dash", line_color="#ffffff", annotation_text=f"Current Spot ({spot_ref:.4f})")
        # Vertical line at target
        payoff_fig.add_vline(x=target_ref, line_width=1.5, line_dash="dot", line_color="#00e676", annotation_text=f"Target ({target_ref:.4f})")
        # Horizontal zero-PnL line
        payoff_fig.add_hline(y=0.0, line_width=1.0, line_color="#777777")

        payoff_fig.update_layout(
            title=f"Terminal Payoff Architecture Matrix at Expiry ({horizon}D Horizon) for {asset}",
            xaxis_title="Underlying Asset Terminal Price at Expiry",
            yaxis_title="Net Payoff / Return (% of Spot)",
            template="plotly_dark",
            height=460,
            hovermode="x unified",
            margin=dict(l=40, r=40, t=50, b=40),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
        )

    # Build Breakeven & Carry Drag Metrics Table
    metrics_cards = []
    if payoff_data and "metrics" in payoff_data:
        m = payoff_data["metrics"]
        card_items = []
        for inst, vals in m.items():
            card_items.append(
                dbc.Col([
                    dbc.Card(dbc.CardBody([
                        html.H6(inst, className="text-info fw-bold mb-1"),
                        html.Small("Breakeven: ", className="text-muted"),
                        html.Span(f"{vals['breakeven']}", className="text-light fw-bold ms-1"),
                        html.Br(),
                        html.Small("Max Loss: ", className="text-muted"),
                        html.Span(f"{vals['max_loss']}", className="text-danger fw-semibold ms-1"),
                        html.Br(),
                        html.Small("Max Gain: ", className="text-muted"),
                        html.Span(f"{vals['max_gain']}", className="text-success fw-semibold ms-1"),
                        html.Br(),
                        html.Small("Carry / Drag: ", className="text-muted"),
                        html.Span(f"{vals['carry_drag_pa']}", className="text-warning fw-semibold ms-1"),
                    ]), className="bg-dark border-secondary h-100")
                ], md=True)
            )
        metrics_cards = dbc.Row(card_items, className="g-2 mb-4")

    return html.Div([
        warning_alert,
        html.H4("📊 Execution Instrument Comparison", className="mb-3 text-light"),
        table,
        html.Hr(className="my-4 border-secondary"),
        html.H4("📈 Payoff Architecture Matrix at Expiry", className="mb-3 text-light"),
        dcc.Graph(figure=payoff_fig, className="mb-4"),
        html.H5("🎯 Asymmetric Payoff & Carry Profiling", className="mb-3 text-light"),
        metrics_cards,
    ])

