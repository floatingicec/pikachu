# -*- coding: utf-8 -*-
"""Unified Live MTM Trade Tracker view component mounted inside /funnel & /trade-tracker.

Backed by MariaDB ``tracked_trade_ideas`` via ``unified_dao.trading`` with
live Unified DAO mark-to-market pricing, lifecycle management, source-scanner
attribution, and 1-click re-run in Backtester.
"""
from __future__ import annotations

import json
import logging
import math
from typing import Any, Optional
from urllib.parse import urlsplit

import dash
from dash import Input, Output, State, dcc, html
import dash_bootstrap_components as dbc
import pandas as pd

from src.core.trade_ticket import TradeTicket, merge_ticket_into_global_state
from src.dash_app.components.ag_grid import create_ag_grid
from src.data import unified_dao
from src.data.access.trade_tracker_repo import (
    TRACKER_STATUSES,
    summarize_tracker_performance,
)

logger = logging.getLogger(__name__)

_REGISTERED_TRACKER_APPS: set[int] = set()


def _finite(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _row_to_ticket(row: dict[str, Any]) -> TradeTicket:
    def _j(raw: Any) -> dict[str, Any]:
        if isinstance(raw, dict):
            return raw
        if isinstance(raw, str) and raw.strip():
            try:
                v = json.loads(raw)
                return v if isinstance(v, dict) else {}
            except Exception:
                return {}
        return {}

    return TradeTicket(
        symbol=str(row.get("symbol") or row.get("canonical_ticker") or ""),
        asset_class=str(row.get("asset_class") or "fx"),
        instrument_type=str(row.get("instrument_type") or "spot"),
        secondary_symbol=row.get("secondary_symbol"),
        direction=str(row.get("direction") or "LONG"),
        notional=float(row.get("notional") or 10_000_000.0),
        entry_level=_finite(row.get("entry_level")),
        stop_loss=_finite(row.get("stop_loss")),
        take_profit=_finite(row.get("take_profit")),
        horizon_days=int(row.get("horizon_days") or 90),
        strategy=str(row.get("strategy") or "discretionary"),
        conviction=_finite(row.get("conviction")),
        source_tab=str(row.get("source_tab") or "trade_tracker"),
        ticket_id=str(row.get("ticket_id") or ""),
        created_at=str(row.get("created_at") or ""),
        rationale=str(row.get("rationale") or ""),
        option_spec=_j(row.get("option_spec_json")),
        backtest_target=str(row.get("backtest_target") or ""),
        backtest_params=_j(row.get("backtest_params_json")),
        signal_snapshot=_j(row.get("signal_snapshot_json")),
        backtest_summary=_j(row.get("backtest_summary_json")),
        tracker_status=str(row.get("status") or "Idea"),
    )


def render_trade_tracker_body(
    status_filter: str = "All",
    source_filter: str = "All",
    *,
    data_access: Any = None,
) -> tuple[Any, list[dict[str, str]], Optional[str], dict[str, dict[str, Any]]]:
    """Load tracked ideas from MariaDB DAO and render KPIs, AG Grid, and scanner attribution."""
    da = data_access or unified_dao
    try:
        df = da.trading.tracked_ideas(
            status=None if status_filter in (None, "", "All") else status_filter,
            source_tab=None if source_filter in (None, "", "All") else source_filter,
            limit=250,
            enrich_mtm=True,
        )
    except Exception as exc:
        logger.warning("Failed to load tracked_trade_ideas: %s", exc)
        err = dbc.Alert(
            f"DataStatus.UNAVAILABLE: Could not load Trade Tracker from canonical MariaDB ({exc}).",
            color="warning",
            className="my-2",
        )
        return err, [], None, {}

    perf = summarize_tracker_performance(df)
    counts = perf["counts"]

    kpi_items = [
        ("Watching", counts.get("Watching", 0), "text-info"),
        ("Backtested", counts.get("Backtested", 0), "text-warning"),
        ("Live", counts.get("Live", 0), "text-success"),
        ("Closed", counts.get("Closed", 0), "text-light"),
        ("Win Rate", f"{perf['win_rate_pct']:.1f}%" if perf["win_rate_pct"] is not None else "—", "text-success"),
        ("Avg MTM", f"{perf['avg_pnl_pct']:+.2f}%" if perf["avg_pnl_pct"] is not None else "—", "text-info"),
    ]
    kpi_row = dbc.Row(
        [
            dbc.Col(
                dbc.Card(
                    dbc.CardBody([
                        html.Small(lbl, className="text-muted text-uppercase d-block"),
                        html.H4(str(val), className=f"mb-0 {cls}"),
                    ], className="py-2 px-3"),
                    className="bg-dark border-secondary h-100",
                ),
                md=2,
                sm=4,
                xs=6,
            )
            for lbl, val, cls in kpi_items
        ],
        className="g-2 mb-3",
    )

    if df is None or df.empty:
        empty = html.Div([
            kpi_row,
            dbc.Alert(
                "No tracked trade ideas yet. Jump from FX Trade Scanner, FX Option Scanners, or Backtester using '📌 Track Idea' or '📌 Promote to Trade Tracker'.",
                color="info",
                className="my-2",
            ),
        ])
        return empty, [], None, {}

    ticket_map: dict[str, dict[str, Any]] = {}
    select_opts: list[dict[str, str]] = []
    display_rows: list[dict[str, Any]] = []

    for _, r in df.iterrows():
        rd = r.to_dict()
        tid = str(rd.get("ticket_id") or "")
        sym = str(rd.get("symbol") or "")
        st = str(rd.get("status") or "Idea")
        direction = str(rd.get("direction") or "LONG")
        struct = str(rd.get("structure_summary") or "SPOT")
        ticket_map[tid] = _row_to_ticket(rd).to_dict()
        select_opts.append({
            "label": f"[{tid}] {st} · {direction} {sym} ({struct})",
            "value": tid,
        })
        display_rows.append({
            "Ticket ID": tid,
            "Status": st,
            "Source": str(rd.get("source_tab") or ""),
            "Symbol": sym,
            "Structure": struct,
            "Direction": direction,
            "Entry": _finite(rd.get("entry_level")),
            "Live Mark": _finite(rd.get("live_mark")),
            "MTM (%)": _finite(rd.get("mtm_pnl_pct")),
            "MTM (bps)": _finite(rd.get("mtm_pnl_bps")),
            "Stop": _finite(rd.get("stop_loss")),
            "Target": _finite(rd.get("take_profit")),
            "Backtest": str(rd.get("backtest_badge") or "—"),
            "Conviction": _finite(rd.get("conviction")),
            "Notes": str(rd.get("review_note") or rd.get("rationale") or "")[:140],
            "Updated": str(rd.get("updated_at") or "")[:16].replace("T", " "),
        })

    disp_df = pd.DataFrame(display_rows)
    grid = create_ag_grid(
        disp_df,
        id="tt-ideas-ag-grid",
        title=f"Live MTM Trade Idea Tracker ({len(disp_df)} tracked · MariaDB Unified DAO)",
        height=380,
        page_size=20,
        row_selection="single",
        pin_left=("Ticket ID", "Status", "Symbol"),
        status_cols=("Status", "Direction"),
        pnl_cols=("MTM (%)", "MTM (bps)"),
        csv_filename="pikachu_trade_tracker.csv",
    )

    blocks: list[Any] = [kpi_row, grid]
    if perf["by_source"]:
        src_df = pd.DataFrame(perf["by_source"])
        blocks.append(html.Div(className="mt-3"))
        blocks.append(
            create_ag_grid(
                src_df,
                id="tt-source-attr-grid",
                title="Idea Hit-Rate & MTM Attribution by Source Scanner",
                auto_height=True,
                pagination=False,
                floating_filter=False,
                pnl_cols=("Avg MTM (%)",),
            )
        )

    default_tid = select_opts[0]["value"] if select_opts else None
    return html.Div(blocks), select_opts, default_tid, ticket_map


def build_trade_tracker_layout(*, data_access: Any = None) -> html.Div:
    """Build the unified Live MTM Trade Tracker panel."""
    init_body, init_opts, init_val, init_map = render_trade_tracker_body(data_access=data_access)

    return html.Div([
        dcc.Store(id="tt-ticket-map-store", data=init_map),
        dbc.Card(
            dbc.CardBody([
                dbc.Row([
                    dbc.Col([
                        html.Label("Filter Status", className="small text-muted mb-1"),
                        dcc.Dropdown(
                            id="tt-filter-status",
                            options=[{"label": "All Statuses", "value": "All"}] + [{"label": s, "value": s} for s in TRACKER_STATUSES],
                            value="All",
                            clearable=False,
                            className="text-dark",
                        ),
                    ], md=3, sm=6),
                    dbc.Col([
                        html.Label("Filter Source Scanner", className="small text-muted mb-1"),
                        dcc.Dropdown(
                            id="tt-filter-source",
                            options=[
                                {"label": "All Sources", "value": "All"},
                                {"label": "FX Trade Scanner", "value": "trade_scanner_tab"},
                                {"label": "FX Option Scanners", "value": "fxvol_options_scanner"},
                                {"label": "Rates RV Pre-Trade", "value": "rates_rv_scanner_tab"},
                                {"label": "Seasonality Scanner", "value": "seasonality_tab"},
                                {"label": "Strategy Backtester", "value": "backtest_tab"},
                                {"label": "FX Vol Backtester", "value": "fxvol_vol_backtest"},
                                {"label": "Trade Idea Funnel", "value": "trade_idea_funnel_tab"},
                            ],
                            value="All",
                            clearable=False,
                            className="text-dark",
                        ),
                    ], md=3, sm=6),
                    dbc.Col([
                        html.Label("\u00a0", className="d-block small mb-1"),
                        dbc.Button("🔄 Refresh Live MTM", id="tt-refresh-btn", color="primary", size="sm", className="w-100"),
                    ], md=2, sm=6),
                    dbc.Col([
                        html.Label("\u00a0", className="d-block small mb-1"),
                        html.Div([
                            dcc.Link("FX Scanner", href="/trade-scanner", className="btn btn-outline-info btn-sm me-1"),
                            dcc.Link("FX Options", href="/fxvol", className="btn btn-outline-warning btn-sm me-1"),
                            dcc.Link("Backtest", href="/backtest", className="btn btn-outline-light btn-sm"),
                        ], className="d-flex justify-content-md-end flex-wrap gap-1"),
                    ], md=4, sm=6),
                ], className="g-2 align-items-end"),
            ], className="py-2 px-3"),
            className="bg-dark border-secondary mb-3",
        ),
        dbc.Card(
            dbc.CardBody([
                dbc.Row([
                    dbc.Col([
                        html.Label("Selected Tracked Idea", className="small text-muted mb-1"),
                        dcc.Dropdown(
                            id="tt-select-ticket",
                            options=init_opts,
                            value=init_val,
                            placeholder="Select a tracked idea...",
                            className="text-dark",
                        ),
                    ], md=4, sm=12),
                    dbc.Col([
                        html.Label("Stop", className="small text-muted mb-1"),
                        dbc.Input(id="tt-stop-input", type="number", step="any", placeholder="Stop", size="sm"),
                    ], md=1, sm=4),
                    dbc.Col([
                        html.Label("Target", className="small text-muted mb-1"),
                        dbc.Input(id="tt-tp-input", type="number", step="any", placeholder="Target", size="sm"),
                    ], md=1, sm=4),
                    dbc.Col([
                        html.Label("Exit", className="small text-muted mb-1"),
                        dbc.Input(id="tt-exit-input", type="number", step="any", placeholder="Exit", size="sm"),
                    ], md=1, sm=4),
                    dbc.Col([
                        html.Label("Review Note", className="small text-muted mb-1"),
                        dbc.Input(id="tt-note-input", type="text", placeholder="Thesis / risk note...", size="sm"),
                    ], md=2, sm=12),
                    dbc.Col([
                        html.Label("Lifecycle & Jump Actions", className="small text-muted mb-1 d-block"),
                        html.Div([
                            dbc.Button("⚡ Backtest", id="tt-jump-bt-btn", color="warning", size="sm", className="me-1"),
                            dbc.Button("▶ Live", id="tt-mark-live-btn", color="success", size="sm", className="me-1"),
                            dbc.Button("✓ Close", id="tt-mark-closed-btn", color="info", size="sm", outline=True, className="me-1"),
                            dbc.Button("✕ Reject", id="tt-mark-reject-btn", color="danger", size="sm", outline=True, className="me-1"),
                            dbc.Button("💾 Save", id="tt-save-meta-btn", color="secondary", size="sm"),
                        ], className="d-flex flex-wrap gap-1"),
                    ], md=3, sm=12),
                ], className="g-2 align-items-end"),
                html.Div(id="tt-action-feedback", className="mt-2"),
            ], className="py-2 px-3"),
            className="bg-dark border-info mb-3",
        ),
        dcc.Loading(html.Div(id="tt-body-container", children=init_body)),
    ])


def register_trade_tracker_callbacks(dash_app: Any) -> None:
    """Register Live MTM Trade Tracker callbacks (idempotent per Dash app)."""
    app_key = id(dash_app)
    if app_key in _REGISTERED_TRACKER_APPS:
        return
    _REGISTERED_TRACKER_APPS.add(app_key)

    @dash_app.callback(
        [
            Output("tt-body-container", "children"),
            Output("tt-select-ticket", "options"),
            Output("tt-select-ticket", "value"),
            Output("tt-ticket-map-store", "data"),
            Output("tt-action-feedback", "children"),
        ],
        [
            Input("tt-refresh-btn", "n_clicks"),
            Input("tt-filter-status", "value"),
            Input("tt-filter-source", "value"),
            Input("tt-mark-live-btn", "n_clicks"),
            Input("tt-mark-closed-btn", "n_clicks"),
            Input("tt-mark-reject-btn", "n_clicks"),
            Input("tt-save-meta-btn", "n_clicks"),
        ],
        [
            State("tt-select-ticket", "value"),
            State("tt-stop-input", "value"),
            State("tt-tp-input", "value"),
            State("tt-exit-input", "value"),
            State("tt-note-input", "value"),
        ],
        prevent_initial_call=True,
    )
    def _update_tracker(
        refresh_c, status_f, source_f, live_c, close_c, reject_c, save_c,
        selected_tid, stop_val, tp_val, exit_val, note_val,
    ):
        ctx = dash.callback_context
        trig = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else ""
        feedback: Any = html.Div()

        if trig in ("tt-mark-live-btn", "tt-mark-closed-btn", "tt-mark-reject-btn", "tt-save-meta-btn"):
            if not selected_tid:
                feedback = dbc.Alert("Select a tracked idea first.", color="warning", dismissable=True, className="py-1 small mb-0")
            else:
                new_st = (
                    "Live" if trig == "tt-mark-live-btn"
                    else "Closed" if trig == "tt-mark-closed-btn"
                    else "Rejected" if trig == "tt-mark-reject-btn"
                    else None
                )
                try:
                    unified_dao.trading.update_tracked_idea(
                        selected_tid,
                        status=new_st,
                        stop_loss=_finite(stop_val),
                        take_profit=_finite(tp_val),
                        exit_level=_finite(exit_val),
                        review_note=note_val if note_val not in (None, "") else None,
                    )
                    lbl = f"Updated [{selected_tid}]" + (f" → {new_st}" if new_st else " risk levels / note saved")
                    feedback = dbc.Alert(lbl, color="success", dismissable=True, className="py-1 small mb-0")
                except Exception as exc:
                    feedback = dbc.Alert(f"Update failed: {exc}", color="danger", dismissable=True, className="py-1 small mb-0")

        body, opts, def_val, tmap = render_trade_tracker_body(status_filter=status_f or "All", source_filter=source_f or "All")
        keep_val = selected_tid if any(o["value"] == selected_tid for o in opts) else def_val
        return body, opts, keep_val, tmap, feedback

    @dash_app.callback(
        [
            Output("global-state", "data", allow_duplicate=True),
            Output("url", "pathname", allow_duplicate=True),
            Output("url", "search", allow_duplicate=True),
            Output("tt-action-feedback", "children", allow_duplicate=True),
        ],
        Input("tt-jump-bt-btn", "n_clicks"),
        [
            State("tt-select-ticket", "value"),
            State("tt-ticket-map-store", "data"),
            State("global-state", "data"),
        ],
        prevent_initial_call=True,
    )
    def _jump_from_tracker_to_backtest(n_clicks, selected_tid, ticket_map, global_state):
        if not n_clicks or not selected_tid or not isinstance(ticket_map, dict):
            return dash.no_update, dash.no_update, dash.no_update, dash.no_update
        raw = ticket_map.get(selected_tid)
        if not isinstance(raw, dict):
            return dash.no_update, dash.no_update, dash.no_update, dbc.Alert("Ticket payload not found.", color="warning", className="py-1 small mb-0")
        tk = TradeTicket.from_dict(raw)
        route = tk.backtest_route()
        parts = urlsplit(route)
        search = f"?{parts.query}" if parts.query else ""
        return (
            merge_ticket_into_global_state(global_state, tk),
            parts.path,
            search,
            dbc.Alert(f"Opening {route} with [{tk.ticket_id}] {tk.symbol}...", color="warning", className="py-1 small mb-0"),
        )


__all__ = [
    "build_trade_tracker_layout",
    "register_trade_tracker_callbacks",
    "render_trade_tracker_body",
]
