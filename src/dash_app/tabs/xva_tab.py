import dash
from dash import html, dcc, dash_table, Input, Output, State, callback
from src.dash_app.components.perspective_grid import PerspectiveDataTable
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from src.dash_app.utils import apply_plotly_theme

from src.risk.xva_engine import (
    trades_from_dicts,
    calc_saccr_portfolio, saccr_results_to_dicts,
    calc_fva_portfolio, fva_results_to_dicts,
    DEFAULT_SACCR_TRADES, DEFAULT_FVA_TRADES,
    RATING_RW,
)
from src.analytics.engines.portfolio_engine import PortfolioEngine

def _create_xva_layout():
    port_options = []
    saccr_data = [t for t in DEFAULT_SACCR_TRADES]
    fva_data = [t for t in DEFAULT_FVA_TRADES]
    
    return html.Div([
        html.P("SA-CCR (Basel III) capital charges and FVA for uncollateralised FX forwards.", className="text-muted"),
        dbc.Tabs([
            dbc.Tab(label="SA-CCR Calculator", tab_id="xva-saccr", children=[
                dbc.Alert(
                    "Illustrative editable inputs are shown below; they are not "
                    "live positions. Select and load a DAO portfolio before using "
                    "the results for risk decisions.",
                    color="warning",
                ),
                html.H5("SA-CCR — Standardised Approach for Counterparty Credit Risk", className="mt-3"),
                html.P("EAD = α × (RC + PFE) | α = 1.4 | SF_FX = 4% | Capital = EAD × RW × 8%", className="text-muted text-sm"),
                
                dbc.Row([
                    dbc.Col([
                        dcc.Dropdown(id="xva-portfolio-select", options=port_options, placeholder="Select Portfolio to Load...")
                    ], width=4),
                    dbc.Col([
                        dbc.Button("Load Portfolio Trades", id="xva-load-port-btn", color="secondary", size="sm")
                    ], width=3)
                ], className="mb-3"),
                html.Div(id="xva-load-status"),
                
                dash_table.DataTable(
                    id='xva-saccr-table',
                    columns=[
                        {'name': 'FX Pair', 'id': 'pair', 'editable': True},
                        {'name': 'Notional (USDmm)', 'id': 'notional_usd', 'type': 'numeric', 'editable': True},
                        {'name': 'Maturity (days)', 'id': 'maturity_days', 'type': 'numeric', 'editable': True},
                        {'name': 'MTM (USDmm)', 'id': 'mtm', 'type': 'numeric', 'editable': True},
                        {'name': 'Collateral (USDmm)', 'id': 'collateral', 'type': 'numeric', 'editable': True},
                        {'name': 'Counterparty', 'id': 'counterparty_name', 'editable': True},
                        {'name': 'Rating', 'id': 'counterparty_rating', 'presentation': 'dropdown', 'editable': True},
                        {'name': 'Carry (bps)', 'id': 'carry_spread_bps', 'type': 'numeric', 'editable': True},
                    ],
                    data=saccr_data,
                    editable=True,
                    row_deletable=True,
                    dropdown={
                        'counterparty_rating': {
                            'options': [{'label': i, 'value': i} for i in list(RATING_RW.keys())]
                        }
                    },
                    style_table={'overflowX': 'auto'},
                    style_cell={'textAlign': 'left'},
                    style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
                    style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
                ),
                html.Button('Add Row', id='xva-saccr-add-row', n_clicks=0, className="btn btn-secondary mt-2 mb-3 btn-sm"),
                html.Br(),
                dbc.Button("Run SA-CCR", id="xva-saccr-run-btn", color="primary", className="mb-4"),
                
                dcc.Loading([
                    html.Div(id="xva-saccr-metrics", className="mb-3"),
                    html.Div(id="xva-saccr-results-table", className="mb-3"),
                    dbc.Row([
                        dbc.Col(dcc.Graph(id="xva-saccr-fig-ead"), width=6),
                        dbc.Col(dcc.Graph(id="xva-saccr-fig-cap"), width=6),
                    ])
                ])
            ]),
            dbc.Tab(label="FVA Calculator", tab_id="xva-fva", children=[
                dbc.Alert(
                    "Illustrative editable inputs are shown below; they are not "
                    "live positions. Replace them with verified DAO data before "
                    "using the results for risk decisions.",
                    color="warning",
                ),
                html.H5("FVA — Funding Valuation Adjustment", className="mt-3"),
                dbc.Row([
                    dbc.Col([
                        html.Label("Funding Spread (bps)"),
                        dbc.Input(id="xva-fva-funding-spread", type="number", value=80.0, step=5.0)
                    ], width=3)
                ], className="mb-3"),
                
                dash_table.DataTable(
                    id='xva-fva-table',
                    columns=[
                        {'name': 'FX Pair', 'id': 'pair', 'editable': True},
                        {'name': 'Notional (USDmm)', 'id': 'notional_usd', 'type': 'numeric', 'editable': True},
                        {'name': 'Tenor (days)', 'id': 'maturity_days', 'type': 'numeric', 'editable': True},
                        {'name': 'MTM (USDmm)', 'id': 'mtm', 'type': 'numeric', 'editable': True},
                        {'name': 'Collateral (USDmm)', 'id': 'collateral', 'type': 'numeric', 'editable': True},
                        {'name': 'Counterparty', 'id': 'counterparty_name', 'editable': True},
                        {'name': 'Rating', 'id': 'counterparty_rating', 'presentation': 'dropdown', 'editable': True},
                        {'name': 'Carry (bps)', 'id': 'carry_spread_bps', 'type': 'numeric', 'editable': True},
                    ],
                    data=fva_data,
                    editable=True,
                    row_deletable=True,
                    dropdown={
                        'counterparty_rating': {
                            'options': [{'label': i, 'value': i} for i in list(RATING_RW.keys())]
                        }
                    },
                    style_table={'overflowX': 'auto'},
                    style_cell={'textAlign': 'left'},
                    style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
                    style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
                ),
                html.Button('Add Row', id='xva-fva-add-row', n_clicks=0, className="btn btn-secondary mt-2 mb-3 btn-sm"),
                html.Br(),
                dbc.Button("Run FVA", id="xva-fva-run-btn", color="primary", className="mb-4"),
                
                dcc.Loading([
                    html.Div(id="xva-fva-metrics", className="mb-3"),
                    html.Div(id="xva-fva-results-table", className="mb-3"),
                    dcc.Graph(id="xva-fva-fig")
                ])
            ]),
        ], id="xva-tabs", active_tab="xva-saccr")
    ])

layout = dbc.Container([
    html.H2("⚖️ XVA & Funding", className="mb-4 text-primary"),
    _create_xva_layout()
], fluid=True, className="mt-4")


# --- Callbacks ---


@callback(
    Output("xva-portfolio-select", "options"),
    Input("xva-load-port-btn", "id"),
)
def populate_xva_portfolios(_component_id):
    portfolios = PortfolioEngine().get_portfolios()
    if portfolios is None or portfolios.empty:
        return []
    return [
        {"label": row["name"], "value": row["portfolio_id"]}
        for _, row in portfolios.iterrows()
    ]


@callback(
    Output('xva-saccr-table', 'data', allow_duplicate=True),
    Input('xva-saccr-add-row', 'n_clicks'),
    State('xva-saccr-table', 'data'),
    State('xva-saccr-table', 'columns'),
    prevent_initial_call=True
)
def add_saccr_row(n_clicks, rows, columns):
    if n_clicks > 0:
        rows.append({c['id']: '' for c in columns})
    return rows

@callback(
    Output('xva-saccr-table', 'data', allow_duplicate=True),
    Output('xva-load-status', 'children'),
    Input('xva-load-port-btn', 'n_clicks'),
    State('xva-portfolio-select', 'value'),
    prevent_initial_call=True
)
def load_saccr_portfolio(n_clicks, portfolio_id):
    if n_clicks > 0 and portfolio_id:
        try:
            engine = PortfolioEngine()
            port_df = engine.get_positions(portfolio_id)
            if port_df.empty:
                return [], dbc.Alert(
                    "No portfolio positions are available from the unified DAO.",
                    color="warning",
                )
            saccr_data = []
            for _, row in port_df.iterrows():
                if row.get('instrument_type') == 'FX_FORWARD':
                    saccr_data.append({
                        "pair": row['symbol'],
                        "notional_usd": row['notional'] / 1e6,
                        "maturity_days": 90,
                        "mtm": row['mtm'] / 1e6,
                        "collateral": 0.0,
                        "counterparty_name": "PB",
                        "counterparty_rating": "AA- to A-",
                        "carry_spread_bps": 10.0
                    })
            if not saccr_data:
                return [], dbc.Alert(
                    "The selected portfolio has no FX forwards for SA-CCR analysis.",
                    color="warning",
                )
            return saccr_data, dbc.Alert(
                "Portfolio positions loaded through the unified DAO.",
                color="success",
            )
        except Exception as exc:
            return [], dbc.Alert(
                f"Portfolio positions are unavailable: {exc}",
                color="danger",
            )
    return dash.no_update, dash.no_update

@callback(
    Output("xva-saccr-metrics", "children"),
    Output("xva-saccr-results-table", "children"),
    Output("xva-saccr-fig-ead", "figure"),
    Output("xva-saccr-fig-cap", "figure"),
    Input("xva-saccr-run-btn", "n_clicks"),
    State("xva-saccr-table", "data"),
    prevent_initial_call=True
)
def run_saccr(n_clicks, rows):
    if not n_clicks:
        return no_update, no_update, no_update, no_update
    trades = trades_from_dicts(rows)
    portfolio = calc_saccr_portfolio(trades)
    
    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Replacement Cost (RC)"), html.H4(f"${portfolio.total_rc:,.2f}M", className="text-primary"), html.Small("Net MTM - Collateral", className="text-muted")]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Potential Future Exp (PFE)"), html.H4(f"${portfolio.total_pfe:,.2f}M", className="text-info"), html.Small("Multiplier × AddOn (SF=4%)", className="text-muted")]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Exposure at Default (EAD)"), html.H4(f"${portfolio.total_ead:,.2f}M", className="text-warning"), html.Small("α × (RC + PFE) | α=1.4", className="text-muted")]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Basel III Capital Charge"), html.H4(f"${portfolio.total_capital:,.2f}M", className="text-success"), html.Small("EAD × RW × 8% Minimum", className="text-muted")]))),
    ], className="mb-4")
    
    df_saccr = pd.DataFrame(saccr_results_to_dicts(portfolio.trades))
    table = PerspectiveDataTable(
        data=df_saccr.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df_saccr[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in df_saccr.columns
        ],
        style_table={'overflowX': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
    )
    
    fig_ead = go.Figure(go.Bar(
        x=df_saccr["Counterparty"], y=df_saccr["EAD (USDmm)"],
        text=df_saccr["EAD (USDmm)"].apply(lambda x: f"{x:.3f}"), textposition="outside"
    ))
    apply_plotly_theme(fig_ead)
    fig_ead.update_layout(title="EAD by Counterparty (USDmm)")
    
    fig_cap = go.Figure(go.Bar(
        x=df_saccr["Counterparty"], y=df_saccr["Capital Charge (USDmm)"],
        text=df_saccr["Capital Charge (USDmm)"].apply(lambda x: f"{x:.4f}"), textposition="outside"
    ))
    apply_plotly_theme(fig_cap)
    fig_cap.update_layout(title="Capital Charge by Counterparty (USDmm)")
    
    return metrics, table, fig_ead, fig_cap

@callback(
    Output('xva-fva-table', 'data', allow_duplicate=True),
    Input('xva-fva-add-row', 'n_clicks'),
    State('xva-fva-table', 'data'),
    State('xva-fva-table', 'columns'),
    prevent_initial_call=True
)
def add_fva_row(n_clicks, rows, columns):
    if n_clicks > 0:
        rows.append({c['id']: '' for c in columns})
    return rows

@callback(
    Output("xva-fva-metrics", "children"),
    Output("xva-fva-results-table", "children"),
    Output("xva-fva-fig", "figure"),
    Input("xva-fva-run-btn", "n_clicks"),
    State("xva-fva-table", "data"),
    State("xva-fva-funding-spread", "value"),
    prevent_initial_call=True
)
def run_fva(n_clicks, rows, funding_spread_bps):
    if not n_clicks:
        return no_update, no_update, no_update
    trades = trades_from_dicts(rows)
    portfolio_fva = calc_fva_portfolio(trades, funding_spread_bps)
    
    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Total Carry"), html.H4(f"{portfolio_fva.total_carry:.4f}")]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Total FVA"), html.H4(f"{portfolio_fva.total_fva:.4f}")]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("All-in P&L"), html.H4(f"{portfolio_fva.total_allin:.4f}")]))),
    ])
    
    df_fva = pd.DataFrame(fva_results_to_dicts(portfolio_fva.trades))
    table = PerspectiveDataTable(
        data=df_fva.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df_fva[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in df_fva.columns
        ],
        style_table={'overflowX': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
    )
    
    labels = [r.pair for r in portfolio_fva.trades]
    fig_fva = go.Figure()
    fig_fva.add_trace(go.Bar(
        name="Carry P&L", x=labels, y=[r.carry_usd for r in portfolio_fva.trades],
    ))
    fig_fva.add_trace(go.Bar(
        name="FVA Cost", x=labels, y=[r.fva_usd for r in portfolio_fva.trades],
    ))
    fig_fva.add_trace(go.Bar(
        name="All-in P&L", x=labels, y=[r.allin_pnl for r in portfolio_fva.trades],
    ))
    apply_plotly_theme(fig_fva)
    fig_fva.update_layout(
        barmode="group", title=f"Carry vs FVA vs All-in P&L",
    )
    
    return metrics, table, fig_fva
