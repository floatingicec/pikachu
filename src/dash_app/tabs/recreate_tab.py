# -*- coding: utf-8 -*-
"""
recreate_tab.py — Full Master Blueprint & Agent Recreation Guide Viewer
Renders docs/RECREATION_GUIDE.md inside the Dash application with MathJax KaTeX
rendering, interactive copy-to-clipboard, and raw markdown download/endpoint support.
"""

import re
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

_MERMAID_BLOCK_RE = re.compile(r"```mermaid\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)


def _render_mermaid_visual(diagram_src: str) -> str:
    """Convert raw Mermaid diagram text into a dark-mode styled HTML architecture block."""
    src_stripped = diagram_src.strip()
    if "FlowsAPI" in src_stripped or "BasketEngine" in src_stripped:
        return """
<div style="background:#0f172a;border:1px solid #334155;border-radius:10px;padding:18px;margin:16px 0;color:#e2e8f0;">
  <div style="font-weight:700;color:#38bdf8;margin-bottom:12px;font-size:14px;letter-spacing:0.04em;">SYSTEM ARCHITECTURE TOPOLOGY (RENDERED)</div>
  <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;">
    <div style="background:#1e293b;border:1px solid #475569;border-radius:8px;padding:12px;">
      <div style="font-weight:700;color:#fbbf24;font-size:12px;margin-bottom:6px;">1. EXTERNAL PROVIDERS &amp; FEEDS</div>
      <div style="font-size:12px;line-height:1.6;color:#e2e8f0;">Bloomberg / pdblp • WindPy • Yahoo Finance • AkShare • Crawl4AI • MSF 25-Source Catalog • Flows API (TGA, STRIPS, Auctions, COT)</div>
    </div>
    <div style="background:#1e293b;border:1px solid #38bdf8;border-radius:8px;padding:12px;">
      <div style="font-weight:700;color:#38bdf8;font-size:12px;margin-bottom:6px;">2. CORE &amp; UNIFIED DAO STORAGE</div>
      <div style="font-size:12px;line-height:1.6;color:#e2e8f0;">AppSettings &rarr; Unified DAO Abstraction &rarr; Dual Storage (MariaDB / SQLite) + Parquet Cache Store • LiteLLM Active / Backup Gateway</div>
    </div>
    <div style="background:#1e293b;border:1px solid #22c55e;border-radius:8px;padding:12px;">
      <div style="font-weight:700;color:#4ade80;font-size:12px;margin-bottom:6px;">3. QUANTITATIVE ENGINES</div>
      <div style="font-size:12px;line-height:1.6;color:#e2e8f0;">Currency Basket Engine • QuantLib Rates Swaps • APAC Fixing Predictor • Cross-Asset Correlation &amp; DeMark</div>
    </div>
    <div style="background:#1e293b;border:1px solid #a855f7;border-radius:8px;padding:12px;">
      <div style="font-weight:700;color:#c084fc;font-size:12px;margin-bottom:6px;">4. RAG, AI COPILOT &amp; 51-ROUTE DASH UI</div>
      <div style="font-size:12px;line-height:1.6;color:#e2e8f0;">Research Sidecar RAG &amp; Hawk/Dove Classifier &rarr; LangGraph ReAct Copilot &amp; Action Bus &rarr; Dash / DMC Dynamic Router (51 Routes)</div>
    </div>
  </div>
</div>
""".strip()

    # Generic clean step flow renderer for flowchart / sequence Mermaid blocks
    steps: list[str] = []
    for raw_line in src_stripped.splitlines():
        line = raw_line.strip()
        if not line or line.lower().startswith(("graph ", "flowchart ", "subgraph ", "end")):
            continue
        cleaned = re.sub(r'[A-Za-z0-9_]+\["([^"]+)"\]', r'\1', line)
        cleaned = cleaned.replace("\\n", " — ")
        steps.append(cleaned)
    items_html = "".join(
        f'<div style="background:#1e293b;border-left:3px solid #38bdf8;padding:8px 12px;margin-bottom:6px;border-radius:4px;font-size:13px;color:#e2e8f0;">{s}</div>'
        for s in steps[:12]
    )
    return f"""
<div style="background:#0f172a;border:1px solid #334155;border-radius:10px;padding:16px;margin:16px 0;color:#e2e8f0;">
  <div style="font-weight:700;color:#38bdf8;margin-bottom:10px;font-size:13px;letter-spacing:0.04em;">EXECUTION WORKFLOW DIAGRAM (RENDERED)</div>
  {items_html}
</div>
""".strip()


def _prepare_rendered_markdown(raw_content: str) -> str:
    """Replace raw mermaid fences with styled HTML diagrams for crisp dark-mode display."""
    return _MERMAID_BLOCK_RE.sub(lambda m: _render_mermaid_visual(m.group(1)), raw_content)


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
    rendered_content = _prepare_rendered_markdown(content)
    line_count = len(content.splitlines())
    char_count = len(content)

    return html.Div(
        className="container-fluid p-4 pb-5",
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
                                html.Span("Autonomous Agent Replication Blueprint", className="h4 fw-bold align-middle", style={"color": "#f8fafc"}),
                            ]),
                            html.P(
                                "Single-file master specification, mathematical formulations, DAO architecture, and TDD runbook to recreate the Pikachu Quant Workstation.",
                                className="small mb-0 mt-1",
                                style={"color": "#cbd5e1"},
                            ),
                        ], md=8),
                        dbc.Col([
                            html.Div(
                                className="d-flex justify-content-md-end flex-wrap gap-2 align-items-center mt-3 mt-md-0",
                                children=[
                                    dbc.Badge(f"{line_count:,} lines", color="primary", className="px-2 py-1 text-nowrap"),
                                    dbc.Badge(f"{char_count // 1024} KB", color="secondary", className="px-2 py-1 text-nowrap"),
                                    dbc.Button(
                                        [DashIconify(icon="akar-icons:download", className="me-1"), "Download .md"],
                                        id="recreate-download-btn",
                                        color="secondary",
                                        size="sm",
                                        outline=True,
                                        href="/recreate.md",
                                        external_link=True,
                                        target="_blank",
                                        className="text-nowrap",
                                    ),
                                    dcc.Clipboard(
                                        id="recreate-copy-btn",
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
                style={"backgroundColor": "#141517", "borderRadius": "10px", "color": "#e2e8f0"},
                children=dbc.CardBody(
                    className="p-4 p-md-5",
                    style={"color": "#e2e8f0"},
                    children=[
                        dcc.Markdown(
                            rendered_content,
                            id="recreate-markdown-body",
                            mathjax=True,
                            dangerously_allow_html=True,
                            className="text-light recreate-md-viewer",
                            style={
                                "lineHeight": "1.75",
                                "fontSize": "15px",
                                "color": "#e2e8f0",
                            },
                        ),
                    ],
                ),
            ),
        ],
    )
