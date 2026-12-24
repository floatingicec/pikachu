# -*- coding: utf-8 -*-
"""Reusable 1-click Idea Handoff Bar for Scanners -> Backtest / Trade Tracker.

Any scanner tab can mount ``build_idea_handoff_bar(prefix)`` and write a
serialized ``TradeTicket`` dict into ``dcc.Store(id=f"{prefix}-handoff-ticket")``
whenever a user clicks a table row, heatmap cell, or dropdown item.

Clicking:
  - **Jump to Backtest** stages the ticket into ``global-state`` and navigates
    directly to ``/backtest`` (linear/macro/rates/seasonality) or
    ``/fxvol?tab=tab-vol-backtest`` (FX options/vol).
  - **Track Idea** persists the ticket into MariaDB ``tracked_trade_ideas`` via
    ``unified_dao.trading.upsert_tracked_idea`` and shows a non-navigating toast
    with a link to ``/funnel`` so PMs can bookmark multiple ideas in a row.
  - **Track & Open** persists the ticket AND jumps directly to ``/funnel``.
  - **Express** stages the ticket and jumps to ``/trade-expression``.
"""
from __future__ import annotations

import logging
from typing import Any, Mapping, Optional
from urllib.parse import urlsplit

import dash
from dash import Input, Output, State, dcc, html
import dash_bootstrap_components as dbc

from src.core.trade_ticket import TradeTicket, merge_ticket_into_global_state
from src.data import unified_dao

logger = logging.getLogger(__name__)

_REGISTERED_HANDOFF_PREFIXES: set[tuple[int, str]] = set()


def format_ticket_preview(ticket_data: Optional[Mapping[str, Any]]) -> Any:
    """Render a compact one-line summary of the selected TradeTicket."""
    if not isinstance(ticket_data, Mapping) or not ticket_data.get("symbol"):
        return html.Span(
            "Select a scanner row or heatmap cell to enable 1-click Backtest or Trade Tracker handoff.",
            className="text-muted small",
        )
    direction = str(ticket_data.get("direction") or "LONG").upper()
    sym = str(ticket_data.get("symbol") or "")
    itype = str(ticket_data.get("instrument_type") or "spot").upper()
    strat = str(ticket_data.get("strategy") or "")
    opt = ticket_data.get("option_spec") if isinstance(ticket_data.get("option_spec"), Mapping) else {}
    snap = ticket_data.get("signal_snapshot") if isinstance(ticket_data.get("signal_snapshot"), Mapping) else {}

    dir_color = "success" if direction == "LONG" else "danger"
    chips: list[Any] = [
        dbc.Badge(direction, color=dir_color, className="me-1"),
        html.Strong(sym, className="text-light me-2"),
        dbc.Badge(itype, color="secondary", className="me-2"),
    ]
    if opt:
        parts = []
        if opt.get("tenor"):
            parts.append(str(opt["tenor"]))
        if opt.get("strike_label"):
            parts.append(f"K {opt['strike_label']}")
        elif opt.get("strike") is not None:
            parts.append(f"K {opt['strike']}")
        if opt.get("barrier_label"):
            parts.append(f"B {opt['barrier_label']}")
        elif opt.get("barrier") is not None:
            parts.append(f"B {opt['barrier']}")
        if opt.get("max_payout_x") is not None:
            parts.append(f"{float(opt['max_payout_x']):.1f}x")
        if opt.get("hist_survival_pct") is not None:
            parts.append(f"Surv {float(opt['hist_survival_pct']):.0f}%")
        if parts:
            chips.append(html.Span(" · ".join(parts), className="small text-info me-2"))
    else:
        meta = []
        if strat:
            meta.append(strat)
        if snap.get("z_score") is not None:
            try:
                meta.append(f"Z={float(snap['z_score']):+.2f}")
            except (TypeError, ValueError):
                pass
        if ticket_data.get("entry_level") is not None:
            try:
                meta.append(f"Lvl {float(ticket_data['entry_level']):.4g}")
            except (TypeError, ValueError):
                pass
        if meta:
            chips.append(html.Span(" · ".join(meta), className="small text-info me-2"))
    return html.Div(chips, className="d-flex align-items-center flex-wrap")


def build_idea_handoff_bar(
    prefix: str,
    *,
    initial_ticket: Optional[Mapping[str, Any]] = None,
    show_express: bool = True,
    backtest_btn_label: str = "⚡ Jump to Backtest",
    track_btn_label: str = "📌 Track Idea",
) -> html.Div:
    """Build the compact 1-click Idea Handoff action bar."""
    buttons: list[Any] = [
        dbc.Button(
            backtest_btn_label,
            id=f"{prefix}-handoff-bt-btn",
            color="warning",
            size="sm",
            className="me-1 fw-semibold",
        ),
        dbc.Button(
            track_btn_label,
            id=f"{prefix}-handoff-track-btn",
            color="success",
            size="sm",
            outline=True,
            className="me-1 fw-semibold",
        ),
        dbc.Button(
            "📌 Track & Open",
            id=f"{prefix}-handoff-track-open-btn",
            color="success",
            size="sm",
            className="me-1 fw-semibold",
        ),
    ]
    if show_express:
        buttons.append(
            dbc.Button(
                "🧩 Express",
                id=f"{prefix}-handoff-express-btn",
                color="info",
                size="sm",
                outline=True,
                className="fw-semibold",
            )
        )

    return html.Div([
        dcc.Store(id=f"{prefix}-handoff-ticket", data=dict(initial_ticket) if isinstance(initial_ticket, Mapping) else None),
        dbc.Card(
            dbc.CardBody(
                [
                    dbc.Row(
                        [
                            dbc.Col(
                                html.Div(
                                    id=f"{prefix}-handoff-preview",
                                    children=format_ticket_preview(initial_ticket),
                                ),
                                lg=7,
                                md=12,
                                className="mb-2 mb-lg-0",
                            ),
                            dbc.Col(
                                html.Div(buttons, className="d-flex flex-wrap justify-content-lg-end gap-1"),
                                lg=5,
                                md=12,
                            ),
                        ],
                        className="align-items-center g-2",
                    ),
                    html.Div(id=f"{prefix}-handoff-status", className="mt-2"),
                ],
                className="py-2 px-3",
            ),
            className="bg-dark border-info mb-3",
        ),
    ])


def execute_handoff_action(
    action: str,
    ticket_data: Optional[Mapping[str, Any]],
    current_global_state: Optional[dict[str, Any]],
    *,
    data_access: Any = None,
) -> tuple[Any, Any, Any, Any]:
    """Pure testable dispatcher returning (global_state, url_pathname, url_search, status_node)."""
    if not isinstance(ticket_data, Mapping) or not ticket_data.get("symbol"):
        return (
            dash.no_update,
            dash.no_update,
            dash.no_update,
            dbc.Alert(
                "Select a candidate row or cell first before jumping to Backtest or Trade Tracker.",
                color="warning",
                dismissable=True,
                className="py-1 px-2 small mb-0",
            ),
        )
    try:
        ticket = TradeTicket.from_dict(dict(ticket_data))
    except Exception as exc:
        return (
            dash.no_update,
            dash.no_update,
            dash.no_update,
            dbc.Alert(f"Invalid TradeTicket payload: {exc}", color="danger", dismissable=True, className="py-1 px-2 small mb-0"),
        )

    new_global = merge_ticket_into_global_state(current_global_state, ticket)
    da = data_access or unified_dao

    if action == "backtest":
        route = ticket.backtest_route()
        parts = urlsplit(route)
        search = f"?{parts.query}" if parts.query else ""
        return (
            new_global,
            parts.path,
            search,
            dbc.Alert(
                f"Jumping to {route} with [{ticket.ticket_id}] {ticket.direction} {ticket.symbol}...",
                color="warning",
                className="py-1 px-2 small mb-0",
            ),
        )

    if action in ("track", "track_open"):
        try:
            saved = da.trading.upsert_tracked_idea(ticket, status="Watching")
            tid = saved.get("ticket_id", ticket.ticket_id)
        except Exception as exc:
            logger.warning("Trade Tracker save failed for %s: %s", ticket.symbol, exc)
            return (
                new_global,
                dash.no_update,
                dash.no_update,
                dbc.Alert(
                    f"Trade Tracker persistence failed: {exc}",
                    color="danger",
                    dismissable=True,
                    className="py-1 px-2 small mb-0",
                ),
            )
        if action == "track_open":
            return (
                new_global,
                "/funnel",
                "?tab=tab-tracker",
                dbc.Alert(
                    f"Tracked [{tid}] {ticket.direction} {ticket.symbol} — opening Trade Tracker...",
                    color="success",
                    className="py-1 px-2 small mb-0",
                ),
            )
        return (
            new_global,
            dash.no_update,
            dash.no_update,
            dbc.Alert(
                [
                    html.Span(
                        f"Tracked [{tid}]: {ticket.direction} {ticket.symbol} ({ticket.instrument_type.upper()}) saved to Trade Tracker. ",
                        className="me-2",
                    ),
                    dcc.Link("Open Trade Tracker →", href="/funnel", className="alert-link fw-bold"),
                ],
                color="success",
                dismissable=True,
                className="py-1 px-2 small mb-0",
            ),
        )

    if action == "express":
        return (
            new_global,
            "/trade-expression",
            "",
            dbc.Alert(
                f"Opening Trade Expression with [{ticket.ticket_id}] {ticket.direction} {ticket.symbol}...",
                color="info",
                className="py-1 px-2 small mb-0",
            ),
        )

    return dash.no_update, dash.no_update, dash.no_update, dash.no_update


def register_idea_handoff_callbacks(dash_app: Any, prefix: str, *, show_express: bool = True) -> None:
    """Register preview-sync and 1-click Backtest / Track / Express callbacks for a scanner prefix."""
    key = (id(dash_app), prefix)
    if key in _REGISTERED_HANDOFF_PREFIXES:
        return
    _REGISTERED_HANDOFF_PREFIXES.add(key)

    @dash_app.callback(
        Output(f"{prefix}-handoff-preview", "children"),
        Input(f"{prefix}-handoff-ticket", "data"),
        prevent_initial_call=True,
    )
    def _sync_preview(ticket_data):
        return format_ticket_preview(ticket_data)

    inputs = [
        Input(f"{prefix}-handoff-bt-btn", "n_clicks"),
        Input(f"{prefix}-handoff-track-btn", "n_clicks"),
        Input(f"{prefix}-handoff-track-open-btn", "n_clicks"),
    ]
    if show_express:
        inputs.append(Input(f"{prefix}-handoff-express-btn", "n_clicks"))

    @dash_app.callback(
        [
            Output("global-state", "data", allow_duplicate=True),
            Output("url", "pathname", allow_duplicate=True),
            Output("url", "search", allow_duplicate=True),
            Output(f"{prefix}-handoff-status", "children"),
        ],
        inputs,
        [
            State(f"{prefix}-handoff-ticket", "data"),
            State("global-state", "data"),
        ],
        prevent_initial_call=True,
    )
    def _on_handoff_click(*args):
        ctx = dash.callback_context
        if not ctx.triggered:
            return dash.no_update, dash.no_update, dash.no_update, dash.no_update
        trig_id = ctx.triggered[0]["prop_id"].split(".")[0]
        trig_val = ctx.triggered[0].get("value")
        if not trig_val:
            return dash.no_update, dash.no_update, dash.no_update, dash.no_update
        ticket_data = args[-2]
        global_state = args[-1]
        if trig_id == f"{prefix}-handoff-bt-btn":
            action = "backtest"
        elif trig_id == f"{prefix}-handoff-track-btn":
            action = "track"
        elif trig_id == f"{prefix}-handoff-track-open-btn":
            action = "track_open"
        elif trig_id == f"{prefix}-handoff-express-btn":
            action = "express"
        else:
            return dash.no_update, dash.no_update, dash.no_update, dash.no_update
        return execute_handoff_action(action, ticket_data, global_state)


__all__ = [
    "build_idea_handoff_bar",
    "execute_handoff_action",
    "format_ticket_preview",
    "register_idea_handoff_callbacks",
]
