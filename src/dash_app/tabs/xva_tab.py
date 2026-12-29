import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.dash_app.components.ag_grid import create_ag_grid
from src.dash_app.components.rates_desk_chrome import (
    render_rates_provenance_bar,
    stage_rates_trade_idea,
)
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from src.dash_app.utils import apply_plotly_theme
from src.data.access.types import DataStatus
from src.pricing.rates.irs_xva_engine import compute_irs_xva_profile

from src.risk.xva_engine import (
    trades_from_dicts,
    calc_saccr_portfolio, saccr_results_to_dicts,
    calc_fva_portfolio, fva_results_to_dicts,
    calc_bilateral_xva_trade, compute_xva_profile,
    DEFAULT_SACCR_TRADES, DEFAULT_FVA_TRADES,
    RATING_RW,
)
from src.analytics.engines.portfolio_engine import PortfolioEngine
from src.core.trade_ticket import extract_active_ticket


def _empty_dark_fig(title: str) -> go.Figure:
    fig = go.Figure()
    apply_plotly_theme(fig)
    fig.update_layout(title=title, height=340)
    return fig

def _opt_float(val):
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _create_irs_xva_controls():
    curve_opts = [
        {"label": k, "value": k}
        for k in ("USD-OIS", "USD-IRS", "EUR-OIS", "SGD-OIS", "GBP-OIS", "JPY-OIS")
    ]
    return html.Div([
        dbc.Row([
            dbc.Col([html.Label("Discount Curve"), dbc.Select(id="xva-irs-curve", options=curve_opts, value="USD-OIS")], md=2),
            dbc.Col([html.Label("Direction"), dbc.Select(id="xva-irs-direction", options=[{"label": "Payer", "value": "Payer"}, {"label": "Receiver", "value": "Receiver"}], value="Payer")], md=2),
            dbc.Col([html.Label("Notional (USD)"), dbc.Input(id="xva-irs-notional", type="number", value=10_000_000, min=100_000, step=1_000_000)], md=2),
            dbc.Col([html.Label("Tenor (Yrs)"), dbc.Input(id="xva-irs-tenor", type="number", value=5, min=1, max=30, step=1)], md=2),
            dbc.Col([html.Label("Fixed Rate (%)"), dbc.Input(id="xva-irs-fixed-rate", type="number", value=None, placeholder="Par (live)", step=0.05)], md=2),
            dbc.Col([html.Label("Normal Vol (bps/yr)"), dbc.Input(id="xva-irs-vol-bps", type="number", value=None, placeholder="60D realized", step=1.0)], md=2),
        ], className="g-2 mb-2"),
        dbc.Row([
            dbc.Col([html.Label("Cpty CDS (bps)"), dbc.Input(id="xva-irs-cpty-cds", type="number", value=120, min=1, step=5)], md=2),
            dbc.Col([html.Label("Own CDS (bps)"), dbc.Input(id="xva-irs-own-cds", type="number", value=60, min=1, step=5)], md=2),
            dbc.Col([html.Label("Funding Spread (bps)"), dbc.Input(id="xva-irs-funding-spread", type="number", value=80, step=5)], md=2),
            dbc.Col([html.Label("Recovery (%)"), dbc.Input(id="xva-irs-recovery", type="number", value=40, min=0, max=95, step=5)], md=2),
            dbc.Col([html.Label("CSA Threshold (USD)"), dbc.Input(id="xva-irs-csa-threshold", type="number", value=None, placeholder="Uncollateralized", step=100_000)], md=2),
            dbc.Col([
                dbc.Button("Compute IRS XVA & Humped PFE", id="xva-irs-run-btn", color="primary", size="sm", className="mt-4 w-100"),
            ], md=2),
        ], className="g-2 mb-3"),
    ])


def _create_irs_xva_tab():
    return dbc.Tab(label="IRS XVA (CVA/DVA/FVA & Humped PFE)", tab_id="xva-irs", children=[
        html.Div([
            _create_irs_xva_controls(),
            html.Div([
                dbc.Button("Stage IRS XVA Hedge Idea", id="xva-irs-stage-btn", color="outline-success", size="sm"),
                html.Div(id="xva-irs-stage-feedback", className="mt-2"),
            ], className="mb-3"),
            dcc.Store(id="xva-irs-summary-store", storage_type="session"),
            dcc.Loading(html.Div(id="xva-irs-output")),
        ], className="pt-3"),
    ])


def _build_irs_xva_provenance(res: dict):
    status = res.get("status", DataStatus.UNAVAILABLE.value)
    curve_key = res.get("curve_key", "USD-OIS")
    prov = res.get("provenance") or "irs_xva_engine"
    missing = [curve_key] if status == DataStatus.UNAVAILABLE.value else None
    return render_rates_provenance_bar(status, res.get("as_of_date"), f"{curve_key} | {prov}", missing_feeds=missing)


def _build_irs_xva_kpi_row(res: dict):
    def _card(title, main_val, sub_val, cls_name):
        return dbc.Col(dbc.Card(dbc.CardBody([
            html.H6(title, className="small text-muted mb-1"),
            html.H5(main_val, className=f"{cls_name} mb-0"),
            html.Small(sub_val, className="text-muted"),
        ]), className="h-100"), md=True)

    return dbc.Row([
        _card("Unilateral CVA", f"${res['cva_usd']:,.0f}", f"{res['cva_bps']:+.2f} bps", "text-danger"),
        _card("Own DVA", f"${res['dva_usd']:,.0f}", f"{res['dva_bps']:+.2f} bps", "text-info"),
        _card("FVA", f"${res['fva_usd']:,.0f}", f"{res['fva_bps']:+.2f} bps", "text-warning"),
        _card("Total XVA", f"${res['total_xva_usd']:,.0f}", f"{res['total_xva_bps']:+.2f} bps", "text-success" if res["total_xva_usd"] <= 0 else "text-primary"),
        _card("Peak Humped PFE 95%/99%", f"${res['peak_pfe_95']:,.0f}", f"99%: ${res['peak_pfe_99']:,.0f} @ {res['peak_pfe_tenor_years']:.2f}Y", "text-info"),
    ], className="g-2 mb-3")


def _build_irs_humped_pfe_fig(res: dict) -> go.Figure:
    fig = go.Figure()
    t = res.get("tenors") or []
    fig.add_trace(go.Scatter(x=t, y=res.get("ee") or [], mode="lines+markers", name="EE", line=dict(color="#00d2ff", width=2.2)))
    fig.add_trace(go.Scatter(x=t, y=res.get("ene") or [], mode="lines+markers", name="ENE", line=dict(color="#9c6ade", width=2.0, dash="dash")))
    fig.add_trace(go.Scatter(x=t, y=res.get("pfe_95") or [], mode="lines+markers", name="PFE 95%", line=dict(color="#ffa000", width=2.2)))
    fig.add_trace(go.Scatter(x=t, y=res.get("pfe_99") or [], mode="lines+markers", name="PFE 99%", line=dict(color="#ff5252", width=2.2, dash="dot")))
    apply_plotly_theme(fig)
    fig.update_layout(
        title=f"Humped IRS Exposure Profile — {res['curve_key']} {res['tenor_years']:g}Y",
        xaxis_title="Time (Years)",
        yaxis_title="Exposure (USD)",
        height=360,
    )
    return fig


def _build_irs_xva_breakdown_fig(res: dict) -> go.Figure:
    labels = ["CVA", "-DVA", "FVA", "Total XVA"]
    vals = [res["cva_usd"], -res["dva_usd"], res["fva_usd"], res["total_xva_usd"]]
    colors = ["#ff5252", "#00d2ff", "#ffa000", "#00c853"]
    fig = go.Figure(go.Bar(x=labels, y=vals, marker_color=colors, text=[f"${v:,.0f}" for v in vals], textposition="outside"))
    apply_plotly_theme(fig)
    fig.update_layout(title="XVA Charge Breakdown (USD)", yaxis_title="USD", height=360)
    return fig


def _build_irs_schedule_grid(res: dict):
    rows = res.get("profile") or []
    df = pd.DataFrame(rows).rename(columns={
        "tenor_years": "Time (Y)",
        "annuity": "Rem. Annuity",
        "ee_usd": "EE (USD)",
        "ene_usd": "ENE (USD)",
        "pfe_95_usd": "PFE 95% (USD)",
        "pfe_99_usd": "PFE 99% (USD)",
    })
    return create_ag_grid(df, id="xva-irs-schedule-grid", title="IRS Exposure Schedule", height=340)


def _summarize_irs_xva(res: dict) -> dict:
    return {
        "curve_key": res.get("curve_key"),
        "direction": "Payer" if res.get("is_payer") else "Receiver",
        "tenor_years": res.get("tenor_years"),
        "notional": res.get("notional"),
        "par_rate_pct": res.get("par_rate_pct"),
        "fixed_rate_pct": res.get("fixed_rate_pct"),
        "total_xva_usd": res.get("total_xva_usd"),
        "total_xva_bps": res.get("total_xva_bps"),
        "cva_bps": res.get("cva_bps"),
        "dva_bps": res.get("dva_bps"),
        "fva_bps": res.get("fva_bps"),
        "peak_pfe_95": res.get("peak_pfe_95"),
        "peak_pfe_tenor_years": res.get("peak_pfe_tenor_years"),
        "annuity_0": res.get("annuity_0"),
    }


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
                        dbc.Button("Load Portfolio Trades", id="xva-load-port-btn", color="secondary", size="sm", className="me-2"),
                        dbc.Button("Import Staged Ticket", id="xva-load-ticket-btn", color="outline-success", size="sm"),
                    ], width=5)
                ], className="mb-3"),
                html.Div(id="xva-global-ticket-banner", className="mb-2"),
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
                        dbc.Col(dcc.Graph(id="xva-saccr-fig-ead", figure=_empty_dark_fig("EAD by Counterparty (USDmm)")), width=6),
                        dbc.Col(dcc.Graph(id="xva-saccr-fig-cap", figure=_empty_dark_fig("Capital Charge by Counterparty (USDmm)")), width=6),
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
                    dcc.Graph(id="xva-fva-fig", figure=_empty_dark_fig("Carry vs FVA vs All-in P&L (USDmm)"))
                ])
            ]),
            dbc.Tab(label="Bilateral CVA / DVA & 0–10Y PFE", tab_id="xva-cva-profile", children=[
                dbc.Alert(
                    "Bilateral CVA, DVA, and 0–10Y Exposure Term Profile (EE / PFE 95% / PFE 99%). "
                    "Uses CDS hazard calibration with strict 1.0 bp hazard floor.",
                    color="info",
                    className="mt-2",
                ),
                dbc.Row([
                    dbc.Col([
                        html.Label("Counterparty CDS Spread (bps)"),
                        dbc.Input(id="xva-cds-spread", type="number", value=120, min=1, step=5),
                    ], md=3),
                    dbc.Col([
                        html.Label("Recovery Rate (%)"),
                        dbc.Input(id="xva-recovery-rate", type="number", value=40, min=0, max=95, step=5),
                    ], md=2),
                    dbc.Col([
                        html.Label("Notional (USD)"),
                        dbc.Input(id="xva-profile-notional", type="number", value=10000000, min=100000, step=1000000),
                    ], md=3),
                    dbc.Col([
                        html.Label("Horizon (Years)"),
                        dbc.Input(id="xva-profile-horizon", type="number", value=10, min=1, max=30, step=1),
                    ], md=2),
                    dbc.Col([
                        html.Label("Own CDS (bps)"),
                        dbc.Input(id="xva-own-cds-spread", type="number", value=60, min=1, step=5),
                    ], md=2),
                ], className="mb-3 g-2"),
                dbc.Button("Compute Bilateral XVA & PFE Profile", id="xva-compute-profile-btn", color="primary", className="mb-4"),
                dcc.Loading([
                    html.Div(id="xva-profile-metrics", className="mb-3"),
                    dcc.Graph(id="xva-cva-profile-fig", figure=_empty_dark_fig("Expected Exposure (EE) & 0–10Y PFE Term Profile"), className="mb-3"),
                    html.Div(id="xva-profile-table"),
                ]),
            ]),
            _create_irs_xva_tab(),
        ], id="xva-tabs", active_tab="xva-saccr")
    ])

layout = dbc.Container([
    html.H2("⚖️ XVA & Funding", className="mb-2 text-primary"),
    render_rates_provenance_bar(
        DataStatus.DEGRADED,
        None,
        "SA-CCR/FVA (Illustrative) | IRS XVA (Live DB Curve)",
    ),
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
                        "counterparty_rating": "A",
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
    prevent_initial_call=False
)
def run_saccr(n_clicks, rows):
    rows = rows or list(DEFAULT_SACCR_TRADES)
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
    prevent_initial_call=False
)
def run_fva(n_clicks, rows, funding_spread_bps):
    rows = rows or list(DEFAULT_FVA_TRADES)
    spread = float(funding_spread_bps) if funding_spread_bps is not None else 80.0
    trades = trades_from_dicts(rows)
    portfolio_fva = calc_fva_portfolio(trades, spread)
    
    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Total Carry (USDmm)"), html.H4(f"${portfolio_fva.total_carry:,.4f}M", className="text-info"), html.Small("MTM Carry Accrual", className="text-muted")]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Total FVA Cost (USDmm)"), html.H4(f"${portfolio_fva.total_fva:,.4f}M", className="text-warning"), html.Small(f"At {spread:.0f} bps funding spread", className="text-muted")]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("All-in P&L (USDmm)"), html.H4(f"${portfolio_fva.total_allin:,.4f}M", className="text-success" if portfolio_fva.total_allin >= 0 else "text-danger"), html.Small("Carry Net of FVA", className="text-muted")]))),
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
        name="Carry P&L ($M)", x=labels, y=[r.carry_usd for r in portfolio_fva.trades],
    ))
    fig_fva.add_trace(go.Bar(
        name="FVA Cost ($M)", x=labels, y=[r.fva_usd for r in portfolio_fva.trades],
    ))
    fig_fva.add_trace(go.Bar(
        name="All-in P&L ($M)", x=labels, y=[r.allin_pnl for r in portfolio_fva.trades],
    ))
    apply_plotly_theme(fig_fva)
    fig_fva.update_layout(
        barmode="group", title="Carry vs FVA vs All-in P&L (USDmm)", yaxis_title="USD Million ($M)",
    )
    
    return metrics, table, fig_fva


@callback(
    Output("xva-profile-metrics", "children"),
    Output("xva-cva-profile-fig", "figure"),
    Output("xva-profile-table", "children"),
    Input("xva-compute-profile-btn", "n_clicks"),
    State("xva-cds-spread", "value"),
    State("xva-recovery-rate", "value"),
    State("xva-profile-notional", "value"),
    State("xva-profile-horizon", "value"),
    State("xva-own-cds-spread", "value"),
    prevent_initial_call=False,
)
def run_xva_profile(
    n_clicks,
    cds_spread_bps=120.0,
    recovery_pct=40.0,
    notional=10_000_000.0,
    horizon_years=10.0,
    own_cds_spread_bps=60.0,
):
    cds = float(cds_spread_bps if cds_spread_bps is not None else 120.0)
    rec = float(recovery_pct if recovery_pct is not None else 40.0)
    n_val = float(notional if notional is not None else 10_000_000.0)
    horizon = float(horizon_years if horizon_years is not None else 10.0)
    own_cds = float(own_cds_spread_bps if own_cds_spread_bps is not None else 60.0)

    rec_dec = rec / 100.0 if rec > 1.0 else rec
    prof = compute_xva_profile(
        cpty_cds_spread_bps=cds,
        cpty_recovery=rec_dec,
        own_cds_spread_bps=own_cds,
        own_recovery=rec_dec,
        funding_spread_bps=80.0,
        notional=n_val,
        maturity_years=horizon,
        vol=0.10,
    )

    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Unilateral CVA"), html.H4(f"${prof['cva_usd']:,.0f}", className="text-danger"), html.Small(f"Cpty λ={prof['hazard_rate_cpty']*100:.2f}%", className="text-muted")]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Own DVA Benefit"), html.H4(f"${prof['dva_usd']:,.0f}", className="text-info"), html.Small(f"Own λ={prof['hazard_rate_own']*100:.2f}%", className="text-muted")]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Bilateral Net CVA"), html.H4(f"${prof['net_cva_usd']:,.0f}", className="text-warning"), html.Small("CVA − DVA (USD)", className="text-muted")]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Peak PFE 95% / 99%"), html.H4(f"${prof['peak_pfe_95']:,.0f}", className="text-primary"), html.Small(f"99%: ${prof['peak_pfe_99']:,.0f} | EPE ${prof['epe_usd']:,.0f}", className="text-muted")]))),
    ], className="mb-3")

    tenors = prof["tenors"]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=tenors, y=prof["ee"], mode="lines+markers", name="Expected Exposure (EE)", line=dict(color="#00d2ff", width=2.5)))
    fig.add_trace(go.Scatter(x=tenors, y=prof["pfe_95"], mode="lines+markers", name="PFE 95%", line=dict(color="#ffa000", width=2.5)))
    fig.add_trace(go.Scatter(x=tenors, y=prof["pfe_99"], mode="lines+markers", name="PFE 99%", line=dict(color="#ff5252", width=2.5, dash="dot")))
    apply_plotly_theme(fig)
    fig.update_layout(
        title=f"0–{horizon:g}Y Bilateral Exposure Term Profile (Notional ${n_val/1e6:,.1f}M)",
        xaxis_title="Tenor (Years)",
        yaxis_title="Exposure (USD)",
        height=380,
    )

    df_prof = pd.DataFrame(prof["profile"]).rename(columns={
        "tenor_years": "Tenor (Y)",
        "ee_usd": "EE (USD)",
        "pfe_95_usd": "PFE 95% (USD)",
        "pfe_99_usd": "PFE 99% (USD)",
    })
    table = PerspectiveDataTable(
        data=df_prof.to_dict("records"),
        columns=[
            {"name": c, "id": c, "type": "numeric", "format": {"specifier": ",.2f"}} if "USD" in c else {"name": c, "id": c}
            for c in df_prof.columns
        ],
        style_table={"overflowX": "auto"},
        style_header={"backgroundColor": "rgb(30, 30, 30)", "color": "white"},
        style_data={"backgroundColor": "rgb(50, 50, 50)", "color": "white"},
    )
    return metrics, fig, table


@callback(
    Output("xva-global-ticket-banner", "children"),
    Input("global-state", "data"),
    prevent_initial_call=False,
)
def render_xva_ticket_banner(global_state):
    """Show active staged TradeTicket from dcc.Store('global-state')."""
    ticket = extract_active_ticket(global_state)
    if ticket is None:
        return html.Div()
    return dbc.Alert(
        f"Staged TradeTicket [{ticket.ticket_id}] ({ticket.source_tab}): {ticket.direction} {ticket.symbol} "
        f"(${ticket.notional / 1e6:.2f}M, {ticket.horizon_days}D). Click 'Import Staged Ticket' to add to SA-CCR.",
        color="info",
        className="py-1 small mb-2",
    )


@callback(
    Output("xva-saccr-table", "data", allow_duplicate=True),
    Output("xva-load-status", "children", allow_duplicate=True),
    Input("xva-load-ticket-btn", "n_clicks"),
    State("xva-saccr-table", "data"),
    State("global-state", "data"),
    prevent_initial_call=True,
)
def import_staged_ticket_to_xva(n_clicks, current_rows, global_state):
    """Append active global-state TradeTicket row into SA-CCR editable blotter."""
    if not n_clicks:
        return dash.no_update, dash.no_update
    ticket = extract_active_ticket(global_state)
    if ticket is None:
        return dash.no_update, dbc.Alert("No staged TradeTicket in Global State yet.", color="warning", className="py-1 small")
    rows = list(current_rows or [])
    rows.append(ticket.to_xva_trade_dict())
    return rows, dbc.Alert(f"Imported TradeTicket [{ticket.ticket_id}] ({ticket.symbol}) into SA-CCR table.", color="success", className="py-1 small")


@callback(
    Output("xva-irs-output", "children"),
    Output("xva-irs-summary-store", "data"),
    Input("xva-irs-run-btn", "n_clicks"),
    State("xva-irs-curve", "value"),
    State("xva-irs-direction", "value"),
    State("xva-irs-notional", "value"),
    State("xva-irs-tenor", "value"),
    State("xva-irs-fixed-rate", "value"),
    State("xva-irs-vol-bps", "value"),
    State("xva-irs-cpty-cds", "value"),
    State("xva-irs-own-cds", "value"),
    State("xva-irs-funding-spread", "value"),
    State("xva-irs-recovery", "value"),
    State("xva-irs-csa-threshold", "value"),
    prevent_initial_call=False,
)
def run_irs_xva(
    n_clicks, curve_key="USD-OIS", direction="Payer", notional=10_000_000,
    tenor_years=5, fixed_rate_pct=None, vol_bps=None, cpty_cds_bps=120,
    own_cds_bps=60, funding_spread_bps=80, recovery_pct=40, csa_threshold=None,
):
    """Compute bilateral IRS CVA/DVA/FVA and humped exposure profile from live DB curve."""
    try:
        rec_val = float(recovery_pct if recovery_pct is not None else 40.0)
        res = compute_irs_xva_profile(
            notional=float(notional or 10_000_000.0),
            tenor_years=float(tenor_years or 5.0),
            fixed_rate_pct=_opt_float(fixed_rate_pct),
            is_payer=(str(direction or "Payer").strip().lower() != "receiver"),
            normal_vol_bps=_opt_float(vol_bps),
            cpty_cds_bps=float(cpty_cds_bps if cpty_cds_bps is not None else 120.0),
            own_cds_bps=float(own_cds_bps if own_cds_bps is not None else 60.0),
            funding_spread_bps=float(funding_spread_bps if funding_spread_bps is not None else 80.0),
            recovery=(rec_val / 100.0 if rec_val > 1.0 else rec_val),
            csa_threshold=_opt_float(csa_threshold),
            curve_key=str(curve_key or "USD-OIS"),
        )
    except Exception as exc:
        prov = render_rates_provenance_bar(DataStatus.UNAVAILABLE, None, str(curve_key or "USD-OIS"))
        return html.Div([prov, dbc.Alert(f"IRS XVA computation error: {exc}", color="danger")]), None
    prov_bar = _build_irs_xva_provenance(res)
    if res.get("status") == DataStatus.UNAVAILABLE.value:
        err_msg = res.get("error", "Curve or volatility history unavailable in DAO.")
        return html.Div([prov_bar, dbc.Alert(f"{DataStatus.UNAVAILABLE.value}: {err_msg}", color="warning")]), None
    body = html.Div([
        prov_bar,
        _build_irs_xva_kpi_row(res),
        dbc.Row([
            dbc.Col(dcc.Graph(id="xva-irs-pfe-fig", figure=_build_irs_humped_pfe_fig(res)), lg=7),
            dbc.Col(dcc.Graph(id="xva-irs-breakdown-fig", figure=_build_irs_xva_breakdown_fig(res)), lg=5),
        ], className="g-2 mb-3"),
        _build_irs_schedule_grid(res),
    ])
    return body, _summarize_irs_xva(res)


@callback(
    Output("xva-irs-stage-feedback", "children"),
    Input("xva-irs-stage-btn", "n_clicks"),
    State("xva-irs-summary-store", "data"),
    prevent_initial_call=True,
)
def stage_irs_xva_idea(n_clicks, summary):
    """Stage the computed IRS XVA hedge idea into the Trade Idea Funnel."""
    if not n_clicks:
        return no_update
    if not isinstance(summary, dict) or not summary.get("curve_key"):
        return dbc.Alert("Compute an IRS XVA profile before staging.", color="warning", className="py-1 small mb-0")
    curve = str(summary["curve_key"])
    tenor = summary.get("tenor_years", 5)
    direction = summary.get("direction", "Payer")
    notl = float(summary.get("notional") or 10_000_000.0)
    ann_0 = float(summary.get("annuity_0") or 0.0)
    dv01 = abs(notl * ann_0 * 0.0001)
    xva_bps = summary.get("total_xva_bps")
    rationale = (
        f"Total XVA={xva_bps} bps | Peak PFE95=${float(summary.get('peak_pfe_95') or 0):,.0f} "
        f"@ {summary.get('peak_pfe_tenor_years')}Y"
    )
    return stage_rates_trade_idea(
        structure=f"{tenor:g}Y {direction} IRS XVA Hedge",
        legs=[f"{curve} {tenor:g}Y {direction} (${notl/1e6:.1f}M)"],
        dv01=round(dv01, 2),
        carry_roll_bps=xva_bps,
        z_score=(float(xva_bps) / 5.0) if xva_bps is not None else None,
        source_page="/xva",
        currency=curve.split("-")[0],
        rationale=rationale,
    )
