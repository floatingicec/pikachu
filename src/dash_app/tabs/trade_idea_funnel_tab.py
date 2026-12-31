import dash
from dash import html, dcc, callback
from src.dash_app.components.ag_grid import create_ag_grid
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
from src.core.trade_ticket import TradeTicket, merge_ticket_into_global_state
from src.dash_app.components.trade_tracker_view import (
    build_trade_tracker_layout,
    register_trade_tracker_callbacks,
)

register_trade_tracker_callbacks(app)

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
                            html.Small(pack["priority"] or "Review", className="text-muted d-block mb-1"),
                            html.Div([
                                html.Div([
                                    html.Strong(f"{action['label']}: ", className="text-info"),
                                    html.Span(action["summary"], className="text-light"),
                                ], className="small")
                                for action in pack["actions"]
                            ], className="mt-2"),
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
    if audit is None or audit.empty or "Status" not in audit.columns:
        return html.Div(
            [
                html.H5("Workflow Audit", className="mt-3"),
                _audit_summary_cards(pd.DataFrame()),
                dbc.Alert(
                    "DataStatus.UNAVAILABLE: No staged workflow audit actions recorded in the database yet. "
                    "Click 'Generate New Ideas' to create auditable action packs from live DAO signals.",
                    color="info",
                    className="my-2",
                ),
            ]
        )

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
            create_ag_grid(
                filtered,
                id="tif-audit-table",
                title="Workflow Audit Log",
                height=340,
                page_size=8,
                floating_filter=True,
                quick_filter=True,
                row_selection="single",
                selected_rows=[],
                action_link_cols=("Open",) if "Open" in visible_columns else (),
                status_cols=("Status",) if "Status" in visible_columns else (),
                col_overrides={"Action ID": {"hide": True}} if "Action ID" in filtered.columns else None,
                csv_filename="trade_idea_funnel_audit.csv",
            ),
        ]
    )


def apply_audit_status_update(n_clicks, selected_rows, table_data, status, status_filter="All", review_note=""):
    if not n_clicks or not selected_rows:
        return _action_audit_table(load_action_audit(limit=25), status_filter=status_filter) if HAS_DB else html.Div()

    first = selected_rows[0]
    if isinstance(first, dict):
        selected = first
    elif table_data and isinstance(first, int) and 0 <= first < len(table_data):
        selected = table_data[first]
    else:
        return _action_audit_table(load_action_audit(limit=25), status_filter=status_filter) if HAS_DB else html.Div()

    action_id = selected.get("Action ID")
    if action_id and HAS_DB:
        update_action_audit_status(action_id, status, review_note)
    return _action_audit_table(load_action_audit(limit=25), status_filter=status_filter) if HAS_DB else html.Div()

def _benchmark_candidates():
    """Return an empty candidate frame (Zero-Mock Policy: never fabricate benchmark trades)."""
    return pd.DataFrame(columns=TradeIdeaFunnelEngine.CANDIDATE_COLUMNS)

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

    funnel_queue_panel = html.Div([
        html.Div([dbc.Alert(f"Database failed to load: {DB_ERROR}", color="danger")]) if not HAS_DB else html.Div(),
        
        dbc.Row([
            dbc.Col(html.H5("Candidate Queue"), width=4),
            dbc.Col([
                dcc.Dropdown(
                    id="tif-filter-asset",
                    options=[{"label": x, "value": x} for x in ("All", "FX", "Rates", "Equity", "Commodity", "Cross-Asset")],
                    value="All",
                    clearable=False,
                    className="text-dark",
                )
            ], width=2),
            dbc.Col([
                dcc.Dropdown(
                    id="tif-filter-priority",
                    options=[{"label": f"Priority: {x}", "value": x} for x in ("All", "High", "Watch")],
                    value="All",
                    clearable=False,
                    className="text-dark",
                )
            ], width=2),
            dbc.Col([
                dcc.Dropdown(
                    id="tif-filter-min-z",
                    options=[
                        {"label": "Min |Z|: Any", "value": 0.0},
                        {"label": "|Z| >= 1.0", "value": 1.0},
                        {"label": "|Z| >= 1.5", "value": 1.5},
                        {"label": "|Z| >= 2.0", "value": 2.0},
                    ],
                    value=0.0,
                    clearable=False,
                    className="text-dark",
                )
            ], width=2),
            dbc.Col(dbc.Button("🔄 Generate New Ideas", id="tif-generate-btn", color="primary", className="w-100"), width=2),
        ], className="mb-3 align-items-center"),
        dbc.Row([
            dbc.Col(dbc.Button("⚡ Stage Top Candidate → Global TradeTicket", id="tif-stage-ticket-btn", color="success", size="sm"), width="auto"),
            dbc.Col(dcc.Link("Open Expression", href="/trade-expression", className="btn btn-outline-info btn-sm me-1"), width="auto"),
            dbc.Col(dcc.Link("Open Backtest", href="/backtest", className="btn btn-outline-warning btn-sm me-1"), width="auto"),
            dbc.Col(dcc.Link("Open XVA", href="/xva", className="btn btn-outline-secondary btn-sm"), width="auto"),
            dbc.Col(html.Div(id="tif-stage-ticket-msg", className="small text-info mt-1")),
        ], className="mb-2 g-2 align-items-center"),
        
        html.Div(id="tif-loading", children=[
            dcc.Loading(id="loading-tif", type="circle", children=html.Div(initial_content, id="tif-table-container"))
        ])
    ], className="pt-3")

    tracker_panel = html.Div(build_trade_tracker_layout(), className="pt-3")

    return html.Div([
        html.H3("🌪️ Trade Idea Funnel & Live Trade Tracker"),
        html.P("Track scanned & backtested ideas with live Unified DAO mark-to-market, or generate candidate action packs.", className="text-muted"),
        dbc.Alert("Research, tracking & staging workflow (MariaDB Unified DAO). This page cannot execute a live broker order.", color="info", className="py-2 small"),
        dbc.Tabs(
            [
                dbc.Tab(tracker_panel, label="📌 Live Trade Tracker", tab_id="tab-tracker"),
                dbc.Tab(funnel_queue_panel, label="🌪️ Idea Funnel & Action Packs", tab_id="tab-funnel"),
            ],
            id="tif-main-tabs",
            active_tab="tab-tracker",
            className="mt-2",
        ),
    ])

layout = layout

def _filter_enriched_candidates(
    enriched: pd.DataFrame, asset_filter="All", priority_filter="All", min_z=0.0
) -> pd.DataFrame:
    """Apply active Asset Class, Priority, and |Z-Score| filters to enriched funnel rows."""
    out = enriched
    if asset_filter and asset_filter != "All" and not out.empty:
        out = out[out["Asset Class"].astype(str).str.lower() == str(asset_filter).lower()]
    if priority_filter and priority_filter != "All" and not out.empty:
        out = out[out["Priority"].astype(str).str.lower() == str(priority_filter).lower()]
    if min_z and float(min_z) > 0 and "|Z-Score|" in out.columns and not out.empty:
        out = out[pd.to_numeric(out["|Z-Score|"], errors="coerce").fillna(0.0) >= float(min_z)]
    return out


@callback(
    Output("tif-table-container", "children"),
    [
        Input("tif-generate-btn", "n_clicks"),
        Input("tif-filter-asset", "value"),
        Input("tif-filter-priority", "value"),
        Input("tif-filter-min-z", "value"),
    ],
    prevent_initial_call=True
)
def update_funnel(n_clicks, asset_filter="All", priority_filter="All", min_z=0.0):
    ctx = dash.callback_context
    trig = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else ""
    if trig == "tif-generate-btn" and n_clicks and HAS_DB:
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
        
    enriched = _filter_enriched_candidates(
        TradeIdeaFunnelEngine.enrich_candidates_for_review(df),
        asset_filter=asset_filter,
        priority_filter=priority_filter,
        min_z=min_z,
    )

    packs = TradeIdeaFunnelEngine.top_action_packs(enriched[TradeIdeaFunnelEngine.CANDIDATE_COLUMNS] if not enriched.empty else df, limit=3)
    if trig == "tif-generate-btn" and packs and HAS_DB:
        try:
            save_action_packs(packs)
        except Exception as exc:
            logging.getLogger(__name__).error(f"Error saving action packs: {exc}")
    action_cards = _action_pack_cards(enriched[TradeIdeaFunnelEngine.CANDIDATE_COLUMNS] if not enriched.empty else df)
    audit_table = _action_audit_table(load_action_audit(limit=25)) if HAS_DB else html.Div()

    table = PerspectiveDataTable(
        data=enriched.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".2f"}} if enriched[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in enriched.columns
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
    State("tif-audit-table", "selectedRows"),
    State("tif-audit-table", "rowData"),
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


@app.callback(
    Output("global-state", "data", allow_duplicate=True),
    Output("tif-stage-ticket-msg", "children"),
    Input("tif-stage-ticket-btn", "n_clicks"),
    [
        State("global-state", "data"),
        State("tif-filter-asset", "value"),
        State("tif-filter-priority", "value"),
        State("tif-filter-min-z", "value"),
    ],
    prevent_initial_call=True,
)
def stage_funnel_top_candidate(n_clicks, current_global_state, asset_filter="All", priority_filter="All", min_z=0.0):
    """Stage the highest Decision Score (filtered) funnel candidate into canonical dcc.Store('global-state')."""
    if not n_clicks:
        return dash.no_update, dash.no_update
    df = TradeIdeaFunnelEngine.load_candidates() if HAS_DB else pd.DataFrame()
    if df is None or df.empty:
        return dash.no_update, "DataStatus.UNAVAILABLE: No active funnel candidates available to stage."
    enriched = _filter_enriched_candidates(
        TradeIdeaFunnelEngine.enrich_candidates_for_review(df),
        asset_filter=asset_filter,
        priority_filter=priority_filter,
        min_z=min_z,
    )
    if enriched.empty:
        return dash.no_update, "DataStatus.UNAVAILABLE: No active funnel candidates match current filters."
    row = enriched.iloc[0].to_dict()
    cand_name = str(row.get("Candidate") or row.get("symbol") or "").strip()
    score_val = float(row.get("Decision Score") or 0.0)
    direction = "SHORT" if any(k in cand_name.upper() for k in ("SHORT", "SELL", "PAY")) else "LONG"
    ticket = TradeTicket(
        symbol=cand_name,
        asset_class=str(row.get("Asset Class") or ""),
        direction=direction,
        notional=10_000_000.0,
        horizon_days=90,
        strategy=str(row.get("Source") or "funnel"),
        source_tab="trade_idea_funnel_tab",
        rationale=str(row.get("Evidence") or ""),
    )
    return (
        merge_ticket_into_global_state(current_global_state, ticket),
        f"Staged [{ticket.ticket_id}]: {ticket.direction} {ticket.symbol} (Score {score_val:.1f}) → Global State.",
    )
