# -*- coding: utf-8 -*-
"""
recreate_tab.py — Full Master Blueprint & Agent Recreation Guide Viewer
Renders docs/RECREATION_GUIDE.md inside the Dash application with MathJax KaTeX
rendering, interactive copy-to-clipboard, and raw markdown download/endpoint support.
"""

from pathlib import Path
from flask import Response, request
import dash
from dash import dcc, html, Input, Output, State, callback
import dash_bootstrap_components as dbc
import dash_mantine_components as dmc
from dash_iconify import DashIconify

from src.dash_app.app import app

PROJECT_ROOT = Path(__file__).resolve().parents[3]
GUIDE_PATH = PROJECT_ROOT / "docs" / "RECREATION_GUIDE.md"


def _read_guide_content() -> str:
    """Read RECREATION_GUIDE.md from disk."""
    if not GUIDE_PATH.exists():
        return "# Error\n\n`docs/RECREATION_GUIDE.md` not found."
    try:
        with open(GUIDE_PATH, "r", encoding="utf-8") as f:
            return f.read()
    except Exception as e:
        return f"# Error reading guide\n\n{e}"


# Register direct HTTP raw endpoint on Flask server for AI agents & curl
try:
    @app.server.route("/recreate.md")
    @app.server.route("/recreate/raw")
    def serve_raw_recreate():
        """Serve raw Markdown for AI agents, curl, or automated harvesters."""
        content = _read_guide_content()
        return Response(content, mimetype="text/markdown; charset=utf-8")
except Exception:
    # Route may already be registered on reload
    pass


def layout():
    content = _read_guide_content()
    line_count = len(content.splitlines())
    char_count = len(content)

    return html.Div(
        className="container-fluid p-4",
        style={"maxWidth": "1400px", "margin": "0 auto"},
        children=[
            # Header Action Bar
            dbc.Card(
                className="mb-4 shadow-sm border-0",
                style={"backgroundColor": "#1a1b1e", "borderRadius": "10px"},
                children=dbc.CardBody([
                    dbc.Row([
                        dbc.Col([
                            html.Div([
                                DashIconify(icon="carbon:document-preliminary", width=28, className="me-2 text-info"),
                                html.Span("Autonomous Agent Replication Blueprint", className="h4 fw-bold text-light align-middle"),
                            ]),
                            html.P(
                                "Single-file master specification, mathematical formulations, DAO architecture, and TDD runbook to recreate the Pikachu Quant Workstation.",
                                className="text-muted small mb-0 mt-1"
                            ),
                        ], md=8),
                        dbc.Col([
                            html.Div(
                                className="d-flex justify-content-md-end gap-2 align-items-center mt-3 mt-md-0",
                                children=[
                                    dmc.Badge(f"{line_count} lines", color="blue", variant="filled", size="lg"),
                                    dmc.Badge(f"{char_count // 1024} KB", color="gray", variant="light", size="lg"),
                                    dbc.Button(
                                        [DashIconify(icon="akar-icons:download", className="me-1"), "Download .md"],
                                        id="recreate-download-btn",
                                        color="secondary",
                                        size="sm",
                                        outline=True,
                                        href="/recreate.md",
                                        external_link=True,
                                        target="_blank",
                                    ),
                                    dcc.Clipboard(
                                        target_id="recreate-hidden-raw",
                                        title="Copy raw markdown to clipboard",
                                        style={
                                            "display": "inline-block",
                                            "fontSize": "18px",
                                            "cursor": "pointer",
                                            "padding": "6px 12px",
                                            "backgroundColor": "#2c2e33",
                                            "borderRadius": "6px",
                                            "color": "#339af0",
                                        },
                                    ),
                                ],
                            ),
                        ], md=4),
                    ], className="align-items-center"),
                ]),
            ),

            # Hidden element storing raw content for clipboard
            dcc.Textarea(
                id="recreate-hidden-raw",
                value=content,
                style={"display": "none"},
            ),

            # Rendered Markdown Reader
            dbc.Card(
                className="shadow-sm border-0",
                style={"backgroundColor": "#141517", "borderRadius": "10px"},
                children=dbc.CardBody(
                    className="p-4 p-md-5",
                    children=[
                        dcc.Markdown(
                            content,
                            mathjax=True,
                            dangerously_allow_html=True,
                            className="text-light",
                            style={
                                "lineHeight": "1.7",
                                "fontSize": "15px",
                            },
                        ),
                    ],
                ),
            ),
        ],
    )
