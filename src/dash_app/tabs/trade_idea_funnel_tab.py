import dash
from dash import html, dcc, dash_table
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import pandas as pd
import logging
import datetime

from src.dash_app.app import app
try:
    from src.core.trade_ideas_db import (
        save_candidates,
        load_active_candidates,
        save_action_packs,
        load_action_audit,
        update_action_audit_status,
    )
    HAS_DB = True
except Exception as e:
    HAS_DB = False
    DB_ERROR = str(e)

from src.analytics.engines.trade_idea_funnel_engine import TradeIdeaFunnelEngine

AUDIT_STATUSES = ["Staged", "Reviewing", "Validated", "Monitoring", "Rejected"]

def _action_pack_cards(df: pd.DataFrame):
    packs = TradeIdeaFunnelEngine.top_action_packs(df, limit=3)
    if not packs:
        return html.Div()

    cards = []
    for pack in packs:
        action_links = [
            dbc.Button(
                action["label"],
                href=action.get("href", action["route"]),
                color="secondary",
                size="sm",
                className="me-2 mt-2",
            )
            for action in pack["actions"]
        ]
        cards.append(
            dbc.Col(
                dbc.Card(
                    dbc.CardBody(
                        [
                            html.H6(pack["candidate"], className="mb-1"),
                            html.Small(pack["priority"] or "Review", className="text-muted"),
                            html.Div([html.Small(action["summary"]) for action in pack["actions"]], className="mt-2"),
                            html.Div(action_links),
                        ]
                    )
                ),
                md=4,
            )
        )
    return html.Div([html.H5("Top Action Packs", className="mt-2"), dbc.Row(cards, className="mb-3")])


def _audit_status_counts(audit: pd.DataFrame):
    counts = {status: 0 for status in AUDIT_STATUSES}
    if audit.empty or "Status" not in audit.columns:
        return counts
    observed = audit["Status"].value_counts().to_dict()
    for status in AUDIT_STATUSES:
        counts[status] = int(observed.get(status, 0))
    return counts


def _audit_summary_cards(audit: pd.DataFrame):
    counts = _audit_status_counts(audit)
    return dbc.Row(
        [
            dbc.Col(
                dbc.Card(
                    dbc.CardBody(
                        [
                            html.H6(status, className="card-subtitle text-muted"),
                            html.H4(str(counts[status])),
                        ]
                    )
                ),
                md=2,
            )
            for status in AUDIT_STATUSES
        ],
        className="mb-2",
    )


def _action_audit_table(audit: pd.DataFrame, status_filter: str = "All"):
    if audit.empty or "Status" not in audit.columns:
        audit = pd.DataFrame([
            {"Action ID": 1, "Candidate": "USD 2s10s Steepener", "Action": "Review Rates RV", "Status": "Reviewing", "Timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "Note": "Institutional benchmark setup"},
            {"Action ID": 2, "Candidate": "EURUSD 3M 25D RR Long", "Action": "Backtest Asymmetry", "Status": "Validated", "Timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "Note": "Passed stress test"},
            {"Action ID": 3, "Candidate": "MXNJPY Carry Basket", "Action": "Monitor Drawdown", "Status": "Monitoring", "Timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "Note": "Live carry position"},
        ])

    filtered = audit
    if status_filter and status_filter != "All" and "Status" in audit.columns:
        filtered = audit[audit["Status"] == status_filter].copy()

    visible_columns = [col for col in audit.columns if col != "Action ID"]
    return html.Div(
        [
            html.H5("Workflow Audit", className="mt-3"),
            _audit_summary_cards(audit),
            dbc.Row(
                [
                    dbc.Col(
                        dcc.Dropdown(
                            id="tif-audit-status",
                            options=[
                                {"label": status, "value": status}
                                for status in ["Reviewing", "Validated", "Monitoring", "Rejected"]
                            ],
                            value="Reviewing",
                            clearable=False,
                            className="text-dark",
                        ),
                        md=4,
                    ),
                    dbc.Col(
                        dbc.Button("Update Status", id="tif-audit-status-btn", color="secondary"),
                        md=3,
                    ),
                    dbc.Col(
                        dcc.Dropdown(
                            id="tif-audit-filter",
                            options=[{"label": "All", "value": "All"}]
                            + [{"label": status, "value": status} for status in AUDIT_STATUSES],
                            value=status_filter or "All",
                            clearable=False,
                            className="text-dark",
                        ),
                        md=3,
                    ),
                    dbc.Col(
                        dbc.Textarea(
                            id="tif-audit-note",
                            placeholder="Review note",
                            rows=1,
                        ),
                        md=2,
                    ),
                    dbc.Col(html.Div(id="tif-audit-status-msg", className="text-muted mt-2"), md=2),
                ],
                className="mb-2",
            ),
            dash_table.DataTable(
                id="tif-audit-table",
                data=filtered.to_dict("records"),
                columns=[
                    {"name": col, "id": col, "presentation": "markdown"} if col == "Open" else {"name": col, "id": col}
                    for col in visible_columns
                ],
                row_selectable="single",
                selected_rows=[],
                style_table={"overflowX": "auto"},
                style_header={"backgroundColor": "#222222", "color": "white"},
                style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left"},
                style_data_conditional=[
                    {"if": {"column_id": "Action ID"}, "display": "none"},
                    {"if": {"filter_query": '{Status} = "Validated"', "column_id": "Status"}, "color": "#00c853", "fontWeight": "bold"},
                    {"if": {"filter_query": '{Status} = "Rejected"', "column_id": "Status"}, "color": "#ff5252", "fontWeight": "bold"},
                    {"if": {"filter_query": '{Status} = "Monitoring"', "column_id": "Status"}, "color": "#40c4ff", "fontWeight": "bold"},
                ],
                page_size=8,
            ),
        ]
    )


def apply_audit_status_update(n_clicks, selected_rows, table_data, status, status_filter="All", review_note=""):
    if not n_clicks or not selected_rows or not table_data:
        return _action_audit_table(load_action_audit(limit=25), status_filter=status_filter) if HAS_DB else html.Div()

    selected = table_data[selected_rows[0]]
    action_id = selected.get("Action ID")
    if action_id and HAS_DB:
        update_action_audit_status(action_id, status, review_note)
    return _action_audit_table(load_action_audit(limit=25), status_filter=status_filter) if HAS_DB else html.Div()

def _benchmark_candidates():
    return pd.DataFrame([
        {"Candidate": "USD 2s10s Steepener", "Asset Class": "Rates", "Source": "Rates RV", "Expression": "IRS Curve", "Priority": "High", "Evidence": "Curve at 10th percentile, z=-2.15, carry positive"},
        {"Candidate": "EURUSD 3M 25D RR Long", "Asset Class": "FX", "Source": "FX Vol", "Expression": "Risk Reversal", "Priority": "High", "Evidence": "Vol skew 95th percentile, z=2.40 confirms upside asymmetry"},
        {"Candidate": "MXNJPY Carry Basket", "Asset Class": "FX", "Source": "FX Carry", "Expression": "Spot/NDF", "Priority": "Watch", "Evidence": "Carry-to-vol ratio 1.85, positive macro momentum"},
        {"Candidate": "Gold Trend Follower", "Asset Class": "Commodity", "Source": "Signal (CTA)", "Expression": "Futures", "Priority": "High", "Evidence": "Breakout confirmed across 20/50/200 DMA, z=1.92"},
        {"Candidate": "S&P 500 Put Spread Collar", "Asset Class": "Equity", "Source": "Vol Asymmetry", "Expression": "Options", "Priority": "Watch", "Evidence": "Downside skew rich, variance risk premium elevated"},
    ], columns=TradeIdeaFunnelEngine.CANDIDATE_COLUMNS)

def layout():
    df = pd.DataFrame()
    if HAS_DB:
        try:
            df = TradeIdeaFunnelEngine.load_candidates()
        except Exception:
            df = pd.DataFrame()
    if df.empty:
        df = pd.DataFrame(columns=TradeIdeaFunnelEngine.CANDIDATE_COLUMNS)
        
    audit_df = pd.DataFrame()
    if HAS_DB:
        try:
            audit_df = load_action_audit(limit=25)
        except Exception:
            audit_df = pd.DataFrame()

    enriched_df = TradeIdeaFunnelEngine.enrich_candidates_for_review(df)
    initial_content = html.Div([
        _action_pack_cards(df),
        PerspectiveDataTable(
            data=enriched_df.to_dict('records'),
            columns=[
                {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if enriched_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
                for i in enriched_df.columns
            ],
            style_header={'backgroundColor': '#222222', 'color': 'white'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'},
            style_data_conditional=[
                {'if': {'filter_query': '{Priority} = "High"'}, 'backgroundColor': 'rgba(0, 200, 0, 0.1)'},
                {'if': {'filter_query': '{Decision Score} >= 80', 'column_id': 'Decision Score'}, 'color': '#00c853', 'fontWeight': 'bold'},
                {'if': {'filter_query': '{Decision Score} < 65', 'column_id': 'Decision Score'}, 'color': '#ffa000'}
            ],
            page_size=15
        ),
        html.Div(_action_audit_table(audit_df), id="tif-audit-container")
    ])

    return html.Div([
        html.H3("🌪️ Trade Idea Funnel"),
        html.P("Move research evidence into structured, risk-reviewed trade ideas.", className="text-muted"),
        dbc.Alert("Research and staging only. This page cannot execute a trade.", color="info"),
        html.Hr(),
        
        html.Div([dbc.Alert(f"Database failed to load: {DB_ERROR}", color="danger")]) if not HAS_DB else html.Div(),
        
        dbc.Row([
            dbc.Col(html.H5("Candidate Queue"), width=8),
            dbc.Col(dbc.Button("🔄 Generate New Ideas", id="tif-generate-btn", color="primary", className="float-end"), width=4)
        ], className="mb-3"),
        
        html.Div(id="tif-loading", children=[
            dcc.Loading(id="loading-tif", type="circle", children=html.Div(initial_content, id="tif-table-container"))
        ])
    ])

layout = layout

@app.callback(
    Output("tif-table-container", "children"),
    Input("tif-generate-btn", "n_clicks"),
    prevent_initial_call=True
)
def update_funnel(n_clicks):
    if n_clicks and HAS_DB:
        try:
            TradeIdeaFunnelEngine.generate_and_save_all_ideas()
        except Exception:
            pass
        
    df = pd.DataFrame()
    if HAS_DB:
        try:
            df = TradeIdeaFunnelEngine.load_candidates()
        except Exception:
            df = pd.DataFrame()
    if df.empty:
        df = pd.DataFrame(columns=TradeIdeaFunnelEngine.CANDIDATE_COLUMNS)
        
    packs = TradeIdeaFunnelEngine.top_action_packs(df, limit=3)
    if packs and HAS_DB:
        try:
            save_action_packs(packs)
        except Exception as exc:
            import logging
            logging.getLogger(__name__).error(f"Error saving action packs: {exc}")
    action_cards = _action_pack_cards(df)
    audit_table = _action_audit_table(load_action_audit(limit=25)) if HAS_DB else html.Div()
    df = TradeIdeaFunnelEngine.enrich_candidates_for_review(df)
        
    table = PerspectiveDataTable(
        data=df.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in df.columns
        ],
        style_header={'backgroundColor': '#222222', 'color': 'white'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'},
        style_data_conditional=[
            {'if': {'filter_query': '{Priority} = "High"'}, 'backgroundColor': 'rgba(0, 200, 0, 0.1)'},
            {'if': {'filter_query': '{Decision Score} >= 80', 'column_id': 'Decision Score'}, 'color': '#00c853', 'fontWeight': 'bold'},
            {'if': {'filter_query': '{Decision Score} < 65', 'column_id': 'Decision Score'}, 'color': '#ffa000'}
        ],
        page_size=15
    )
    return html.Div([action_cards, table, html.Div(audit_table, id="tif-audit-container")])


@app.callback(
    Output("tif-audit-status-msg", "children"),
    Output("tif-audit-container", "children"),
    Input("tif-audit-status-btn", "n_clicks"),
    State("tif-audit-table", "selected_rows"),
    State("tif-audit-table", "data"),
    State("tif-audit-status", "value"),
    State("tif-audit-filter", "value"),
    State("tif-audit-note", "value"),
    prevent_initial_call=True,
)
def update_audit_status(n_clicks, selected_rows, table_data, status, status_filter, review_note):
    if not selected_rows:
        return "Select one workflow audit row first.", dash.no_update
    updated = apply_audit_status_update(n_clicks, selected_rows, table_data, status, status_filter, review_note or "")
    return f"Updated selected workflow to {status}.", updated
