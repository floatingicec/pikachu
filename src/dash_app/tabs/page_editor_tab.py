# -*- coding: utf-8 -*-
"""
Page Editor Tab
Allows users to view and edit per-page documentation:
- What the page does
- How-to steps & information sources
- Calculation method & formulas
Can filter by Sidebar Group or select individual function pages.
Edits persist to config/page_metadata.json.
"""

from __future__ import annotations
import json
import os
import dash
from dash import html, dcc, callback, Input, Output, State, no_update
import dash_bootstrap_components as dbc
import dash_mantine_components as dmc
from dash_iconify import DashIconify

from src.dash_app.components.page_doc_banner import (
    load_all_metadata,
    get_page_doc,
    save_page_doc,
    PAGE_META_FILE,
)
from src.dash_app.layout import SIDEBAR_GROUPS

def _get_group_options():
    opts = [{"label": "All Groups (Show All Pages)", "value": "ALL"}]
    for g in SIDEBAR_GROUPS:
        opts.append({"label": g["label"], "value": g["value"]})
    return opts

def _get_page_options(group_filter="ALL"):
    opts = []
    meta = load_all_metadata()
    for g in SIDEBAR_GROUPS:
        if group_filter != "ALL" and g["value"] != group_filter:
            continue
        for title, path, _ in g["links"]:
            entry = meta.get(path, {})
            label = f"{title} ({path})"
            opts.append({"label": label, "value": path})
    # Remove duplicate routes if linked under multiple labels
    seen = set()
    unique_opts = []
    for o in opts:
        if o["value"] not in seen:
            seen.add(o["value"])
            unique_opts.append(o)
    return unique_opts

def layout():
    return html.Div(
        className="p-4",
        style={"maxWidth": "1200px", "margin": "0 auto"},
        children=[
            dmc.Paper(
                shadow="sm",
                p="md",
                withBorder=True,
                radius="md",
                className="mb-4",
                style={"backgroundColor": "#1a1b1e", "borderColor": "#2c2e33"},
                children=[
                    dmc.Group(
                        justify="space-between",
                        children=[
                            dmc.Group(
                                children=[
                                    DashIconify(icon="akar-icons:edit", width=28, color="#38bdf8"),
                                    html.Div([
                                        dmc.Title("Page Documentation & Workflow Editor", order=3, c="#f8fafc"),
                                        dmc.Text(
                                            "Edit and maintain institutional documentation, information sources, "
                                            "calculation methodologies, and operational how-to steps across all function pages.",
                                            size="sm",
                                            c="#94a3b8",
                                        ),
                                    ]),
                                ]
                            ),
                            dmc.Badge("Live Sync Enabled", color="teal", variant="light", size="md"),
                        ]
                    ),
                ]
            ),

            # Selection Row: Group filter + Page Selector
            dbc.Card(
                className="mb-4 border-secondary",
                style={"backgroundColor": "#141517", "overflow": "visible", "position": "relative", "zIndex": 1050},
                children=[
                    dbc.CardBody([
                        dbc.Row([
                            dbc.Col([
                                html.Label("1. Filter by Group:", className="fw-bold text-light mb-1"),
                                dcc.Dropdown(
                                    id="pe-group-filter",
                                    options=_get_group_options(),
                                    value="ALL",
                                    clearable=False,
                                    className="dash-dropdown-dark",
                                    style={"color": "#1a1b1e"},
                                ),
                            ], md=5),
                            dbc.Col([
                                html.Label("2. Select Function / Tab Page:", className="fw-bold text-light mb-1"),
                                dcc.Dropdown(
                                    id="pe-page-selector",
                                    options=_get_page_options("ALL"),
                                    placeholder="Choose a page to inspect or edit...",
                                    className="dash-dropdown-dark",
                                    style={"color": "#1a1b1e"},
                                ),
                            ], md=7),
                        ]),
                    ])
                ]
            ),

            # Editor Area Card
            dbc.Card(
                className="border-secondary mb-4",
                style={"backgroundColor": "#141517"},
                children=[
                    dbc.CardHeader(
                        dmc.Group(
                            justify="space-between",
                            children=[
                                html.Span(id="pe-selected-title", children="Page Details", className="fw-bold text-light"),
                                dmc.Group(
                                    gap="xs",
                                    children=[
                                        dbc.Button(
                                            [DashIconify(icon="akar-icons:arrow-cycle", className="me-1"), "Reset / Reload"],
                                            id="pe-btn-reset",
                                            color="secondary",
                                            size="sm",
                                            className="me-2",
                                        ),
                                        dbc.Button(
                                            [DashIconify(icon="akar-icons:check", className="me-1"), "Save Changes"],
                                            id="pe-btn-save",
                                            color="success",
                                            size="sm",
                                        ),
                                    ]
                                )
                            ]
                        )
                    ),
                    dbc.CardBody([
                        dbc.Row([
                            dbc.Col([
                                html.Label("Route Path:", className="text-muted small"),
                                dbc.Input(id="pe-input-path", disabled=True, className="mb-3 bg-dark text-light border-secondary"),
                            ], md=4),
                            dbc.Col([
                                html.Label("Menu / Function Title:", className="text-muted small"),
                                dbc.Input(id="pe-input-title", className="mb-3 bg-dark text-light border-secondary"),
                            ], md=4),
                            dbc.Col([
                                html.Label("Sidebar Group:", className="text-muted small"),
                                dbc.Input(id="pe-input-group", disabled=True, className="mb-3 bg-dark text-light border-secondary"),
                            ], md=4),
                        ]),

                        html.Label("What the Page Does (Short Summary Paragraph):", className="fw-bold text-info mb-1"),
                        dbc.Textarea(
                            id="pe-input-description",
                            placeholder="Concise institutional summary of what this analytics/trading tab does...",
                            rows=3,
                            className="mb-3 bg-dark text-light border-secondary",
                        ),

                        dbc.Row([
                            dbc.Col([
                                html.Label("Information Sources (One source per line):", className="fw-bold text-warning mb-1"),
                                dbc.Textarea(
                                    id="pe-input-sources",
                                    placeholder="e.g.\nBloomberg (BDP/BQL)\nFRED / Central Bank API\nDAO Canonical Market Database",
                                    rows=5,
                                    className="mb-3 bg-dark text-light border-secondary",
                                ),
                            ], md=6),
                            dbc.Col([
                                html.Label("Calculation Method & Analytics (One bullet per line):", className="fw-bold text-warning mb-1"),
                                dbc.Textarea(
                                    id="pe-input-calc",
                                    placeholder="e.g.\nCubic Spline discount curve bootstrapping\nRolling 60-day Pearson correlation\nFull revaluation stress shocks",
                                    rows=5,
                                    className="mb-3 bg-dark text-light border-secondary",
                                ),
                            ], md=6),
                        ]),

                        html.Label("Operational How-To Steps (One step per line):", className="fw-bold text-success mb-1"),
                        dbc.Textarea(
                            id="pe-input-steps",
                            placeholder="e.g.\n1. Select currency pair and evaluation tenor.\n2. Verify canonical data freshness tag.\n3. Adjust shock parameters and execute.",
                            rows=5,
                            className="mb-3 bg-dark text-light border-secondary",
                        ),

                        html.Div(id="pe-status-alert", className="mt-2"),
                    ])
                ]
            ),
        ]
    )

@callback(
    Output("pe-page-selector", "options"),
    Output("pe-page-selector", "value"),
    Input("pe-group-filter", "value"),
    State("pe-page-selector", "value"),
)
def update_page_selector(group_val, current_page):
    opts = _get_page_options(group_val or "ALL")
    # If current selection is still in options, keep it, else default to first
    valid_vals = [o["value"] for o in opts]
    new_val = current_page if current_page in valid_vals else (opts[0]["value"] if opts else None)
    return opts, new_val

def _format_multiline_field(val) -> str:
    """Safely format a metadata field (str or list[str]) as newline-delimited text without character-splitting strings."""
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, (list, tuple)):
        return "\n".join(str(item).strip() for item in val if str(item).strip())
    return str(val).strip()


def _resolve_sidebar_group(pathname: str, fallback: str = "") -> str:
    """Resolve the canonical Sidebar Group label for a route from SIDEBAR_GROUPS."""
    if fallback and str(fallback).strip():
        return str(fallback).strip()
    for g in SIDEBAR_GROUPS:
        for _, path, _ in g.get("links", []):
            if path == pathname:
                return str(g.get("label", g.get("value", "General")))
    return "General"


@callback(
    Output("pe-selected-title", "children"),
    Output("pe-input-path", "value"),
    Output("pe-input-title", "value"),
    Output("pe-input-group", "value"),
    Output("pe-input-description", "value"),
    Output("pe-input-sources", "value"),
    Output("pe-input-calc", "value"),
    Output("pe-input-steps", "value"),
    Input("pe-page-selector", "value"),
    Input("pe-btn-reset", "n_clicks"),
)
def load_page_form(pathname, _reset_click):
    if not pathname:
        return "No Page Selected", "", "", "", "", "", "", ""
    doc = get_page_doc(pathname)
    title = doc.get("title", pathname)
    header_text = f"Editing: {title} ({pathname})"
    group_text = _resolve_sidebar_group(pathname, doc.get("group", ""))
    sources_text = _format_multiline_field(doc.get("sources", []))
    calc_text = _format_multiline_field(doc.get("calculation_method", []))
    steps_text = _format_multiline_field(doc.get("how_to_steps", []))
    return (
        header_text,
        pathname,
        doc.get("title", ""),
        group_text,
        doc.get("description", ""),
        sources_text,
        calc_text,
        steps_text,
    )

@callback(
    Output("pe-status-alert", "children"),
    Input("pe-btn-save", "n_clicks"),
    State("pe-input-path", "value"),
    State("pe-input-title", "value"),
    State("pe-input-description", "value"),
    State("pe-input-sources", "value"),
    State("pe-input-calc", "value"),
    State("pe-input-steps", "value"),
    prevent_initial_call=True,
)
def handle_save(n_clicks, path, title, desc, sources_raw, calc_raw, steps_raw):
    if not n_clicks or not path:
        return no_update
    sources = [s.strip() for s in (sources_raw or "").split("\n") if s.strip()]
    calc = [c.strip() for c in (calc_raw or "").split("\n") if c.strip()]
    steps = [st.strip() for st in (steps_raw or "").split("\n") if st.strip()]
    
    update_dict = {
        "title": title or path,
        "description": desc or "",
        "sources": sources,
        "calculation_method": calc,
        "how_to_steps": steps,
    }
    success = save_page_doc(path, update_dict)
    if success:
        return dbc.Alert(
            [
                DashIconify(icon="akar-icons:circle-check", className="me-2"),
                f"Successfully saved documentation for '{title}' ({path})! Updates will reflect across all pages immediately.",
            ],
            color="success",
            duration=4000,
        )
    return dbc.Alert("Error saving documentation to disk. Please check logs.", color="danger")
