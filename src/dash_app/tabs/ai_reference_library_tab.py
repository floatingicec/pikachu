import dash
from dash import dcc, html
from dash.dependencies import Input, Output
import dash_bootstrap_components as dbc
from typing import Any, Iterable, List

from src.dash_app.app import app

_REFERENCE_PROJECTS = (
        {
        "name": "Daily Stock Analysis",
        "repository": "ZhuLinsen/daily_stock_analysis",
        "url": "https://github.com/ZhuLinsen/daily_stock_analysis",
        "category": "Market Data and Terminal",
        "why_useful": "LLM-powered multi-market stock analysis system with multi-source data, real-time news, and automated decision dashboard.",
        "borrowable_patterns": ["multi-source data aggregator", "automated daily PM summary", "LLM decision dashboard", "scheduled background runs"],
        "fit_for_project": "Equities tab, daily equity intelligence report, and multi-market PM summaries.",
        "status": "Primary reference",
    },
    {
        "name": "AgriQuant AI",
        "repository": "AgriQuantAI/AgriQuant-AI",
        "url": "https://github.com/AgriQuantAI/AgriQuant-AI",
        "category": "Quant Research Platform",
        "why_useful": "AI-powered weather intelligence predicting price moves 48-72h early across agricultural commodity futures (OJ, Coffee, Cocoa, Sugar, Corn, Wheat).",
        "borrowable_patterns": ["weather/satellite data signals", "drought stress indices", "48h forward lead indicators", "soft commodity pricing"],
        "fit_for_project": "Commodities tab, agricultural futures intelligence, and physical weather shocks.",
        "status": "Primary reference",
    },
    {
        "name": "QuantGPT",
        "repository": "Miasyster/QuantGPT",
        "url": "https://github.com/Miasyster/QuantGPT",
        "category": "Quant Research Platform",
        "why_useful": "Agent-driven alpha factory where LLM autonomously designs, backtests, and submits symbolic mathematical factors (WorldQuant BRAIN format).",
        "borrowable_patterns": ["symbolic factor mining", "automatic backtest & IC scoring", "turnover penalty optimization", "BRAIN formula format"],
        "fit_for_project": "Quantamental tab, AI factor factory, and symbolic alpha formula generation.",
        "status": "Primary reference",
    },
{
        "name": "Vibe-Trading",
        "repository": "HKUDS/Vibe-Trading",
        "url": "https://github.com/HKUDS/Vibe-Trading",
        "category": "Agentic Trading Workflow",
        "why_useful": "Shows how a personal trading agent can turn research prompts into scheduled, auditable research workflows.",
        "borrowable_patterns": ["agent/tool registry", "scheduled research runs", "research safety gates", "frontend plus agent separation"],
        "fit_for_project": "AI Command Center, research run ledger, hypothesis registry, and trade planning handoffs.",
        "status": "Primary reference",
    },
    {
        "name": "Qlib",
        "repository": "microsoft/qlib",
        "url": "https://github.com/microsoft/qlib",
        "category": "Quant Research Platform",
        "why_useful": "A mature AI-oriented quant platform covering idea exploration, modeling, datasets, and production workflow.",
        "borrowable_patterns": ["dataset abstraction", "model/backtest pipeline", "experiment workflow", "alpha research conventions"],
        "fit_for_project": "Quantamental, signal research, and future model evaluation workflows.",
        "status": "Architecture reference",
    },
    {
        "name": "LangGraph",
        "repository": "langchain-ai/langgraph",
        "url": "https://github.com/langchain-ai/langgraph",
        "category": "Agent Orchestration",
        "why_useful": "Provides graph-style patterns for resilient agent workflows with explicit state transitions.",
        "borrowable_patterns": ["state machine agents", "tool loop control", "checkpointable workflows", "human-in-the-loop gates"],
        "fit_for_project": "AI Command Center, committee presets, and repeatable research run orchestration.",
        "status": "Workflow reference",
    },
    {
        "name": "CrewAI",
        "repository": "crewAIInc/crewAI",
        "url": "https://github.com/crewAIInc/crewAI",
        "category": "Agent Orchestration",
        "why_useful": "Demonstrates role-based autonomous agents collaborating on complex tasks.",
        "borrowable_patterns": ["agent roles", "task delegation", "committee-style processes", "crew outputs"],
        "fit_for_project": "Investment committee presets and risk-review challenger agents.",
        "status": "Workflow reference",
    },
    {
        "name": "OpenBB",
        "repository": "OpenBB-finance/OpenBB",
        "url": "https://github.com/OpenBB-finance/OpenBB",
        "category": "Market Data and Terminal",
        "why_useful": "A financial data platform designed for analysts, quants, and AI agents.",
        "borrowable_patterns": ["provider abstraction", "command surface", "financial data integrations", "data discovery UX"],
        "fit_for_project": "DataHub, data-provider registry, and market evidence tools.",
        "status": "Data architecture reference",
    },
    {
        "name": "Lean",
        "repository": "QuantConnect/Lean",
        "url": "https://github.com/QuantConnect/Lean",
        "category": "Backtesting and Trading Engines",
        "why_useful": "A multi-asset algorithmic trading engine with research, backtest, and execution-oriented boundaries.",
        "borrowable_patterns": ["strategy engine boundaries", "brokerage abstraction", "research/backtest separation", "multi-asset tests"],
        "fit_for_project": "Strategy Backtester, validation harness, and longer-term execution simulation boundaries.",
        "status": "Engine architecture reference",
    },
    {
        "name": "Backtrader",
        "repository": "mementum/backtrader",
        "url": "https://github.com/mementum/backtrader",
        "category": "Backtesting and Trading Engines",
        "why_useful": "A compact Python backtesting library with clear strategy, broker, feed, and analyzer concepts.",
        "borrowable_patterns": ["strategy/analyzer split", "data feed adapters", "broker simulation", "simple backtest API"],
        "fit_for_project": "Lightweight backtest UX and analyzer-style result summaries.",
        "status": "Implementation pattern reference",
    },
    {
        "name": "Freqtrade",
        "repository": "freqtrade/freqtrade",
        "url": "https://github.com/freqtrade/freqtrade",
        "category": "Backtesting and Trading Engines",
        "why_useful": "A config-driven trading bot with strategy lifecycle, risk protections, and optimization workflows.",
        "borrowable_patterns": ["strategy configuration", "risk protections", "hyperparameter search", "operations dashboard ideas"],
        "fit_for_project": "Strategy operations, risk guardrails, and workflow staging ideas.",
        "status": "Operations reference",
    },
    {
        "name": "NautilusTrader",
        "repository": "nautechsystems/nautilus_trader",
        "url": "https://github.com/nautechsystems/nautilus_trader",
        "category": "Backtesting and Trading Engines",
        "why_useful": "A production-grade event-driven trading engine with deterministic backtest/live architecture.",
        "borrowable_patterns": ["event-driven core", "backtest/live parity", "risk and portfolio services", "adapter boundaries"],
        "fit_for_project": "Longer-term architecture for event-driven research, risk, and execution simulation.",
        "status": "Long-horizon architecture reference",
    },
    {
        "name": "vectorbt",
        "repository": "polakowo/vectorbt",
        "url": "https://github.com/polakowo/vectorbt",
        "category": "Vectorized Research",
        "why_useful": "A vectorized backtesting engine built for quickly testing many signal ideas.",
        "borrowable_patterns": ["vectorized signal sweeps", "parameter grids", "rapid portfolio simulation", "compact performance tables"],
        "fit_for_project": "Signal Radar, seasonality scans, RV screens, and fast strategy validation.",
        "status": "Research acceleration reference",
    },
    {
        "name": "ArcticDB",
        "repository": "man-group/ArcticDB",
        "url": "https://github.com/man-group/ArcticDB",
        "category": "Quant Data Infrastructure",
        "why_useful": "Man Group's high-performance, serverless DataFrame database built for storing and querying billions of rows of tick data, time series, and quant panels with point-in-time versioning.",
        "borrowable_patterns": ["tick and panel DataFrame storage", "point-in-time time-series versioning", "C++ fast-path decompression", "S3/NVMe serverless quant database"],
        "fit_for_project": "DataHub, canonical market store, high-frequency tick caching, and historical curve/bar data storage.",
        "status": "Architecture reference",
    },
    {
        "name": "Awesome Systematic Trading",
        "repository": "gerrymanoim/awesome-systematic-trading",
        "url": "https://github.com/gerrymanoim/awesome-systematic-trading",
        "category": "Curated Lists",
        "why_useful": "A comprehensive, community-maintained catalogue of open-source systematic trading libraries, datasets, blogs, and learning resources.",
        "borrowable_patterns": ["library discovery", "dataset catalogue", "strategy taxonomy", "community resource index"],
        "fit_for_project": "Discovering new data sources, libraries, and strategy ideas across all asset classes.",
        "status": "Discovery reference",
    },
)

def github_reference_projects() -> List[dict[str, Any]]:
    """Return structured curated GitHub reference project records."""
    return [dict(project, borrowable_patterns=list(project["borrowable_patterns"])) for project in _REFERENCE_PROJECTS]


def reference_categories(projects: Iterable[dict[str, Any]] | None = None) -> List[str]:
    """Return sorted unique category names across reference projects."""
    items = _REFERENCE_PROJECTS if projects is None else projects
    return sorted({str(project["category"]) for project in items})


def filter_reference_projects(
    projects: Iterable[dict[str, Any]],
    category: str = "All",
    query: str = "",
    status: str = "All",
) -> List[dict[str, Any]]:
    """Filter reference projects by category, status, and keyword substring."""
    cat_val = category or "All"
    stat_val = status or "All"
    kw = (query or "").strip().lower()
    results: List[dict[str, Any]] = []
    for project in projects:
        if cat_val != "All" and project.get("category") != cat_val:
            continue
        if stat_val != "All" and project.get("status") != stat_val:
            continue
        if kw:
            haystack = " ".join([
                str(project.get("name", "")),
                str(project.get("repository", "")),
                str(project.get("category", "")),
                str(project.get("why_useful", "")),
                str(project.get("fit_for_project", "")),
                str(project.get("status", "")),
                " ".join(str(x) for x in project.get("borrowable_patterns", [])),
            ]).lower()
            if kw not in haystack:
                continue
        results.append(project)
    return results


categories = ["All"] + reference_categories(_REFERENCE_PROJECTS)
statuses = ["All"] + sorted({str(project["status"]) for project in _REFERENCE_PROJECTS})


def layout():
    card_style = {"backgroundColor": "#0f172a", "border": "1px solid #334155"}
    return html.Div([
        html.H3("📚 AI Reference Library", className="fw-bold mb-1", style={"color": "#f8fafc"}),
        html.P(
            "Curated GitHub projects worth tracking as architectural references for this quantitative dashboard.",
            className="mb-3",
            style={"color": "#cbd5e1"},
        ),
        dbc.Alert(
            "Static Curation Layer (Zero-Runtime GitHub Dependency): records open-source design patterns without external runtime API calls.",
            color="info",
            className="mb-4",
        ),

        dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([
                html.H6("Curated References", className="small text-uppercase mb-1", style={"color": "#94a3b8"}),
                html.H4(str(len(_REFERENCE_PROJECTS)), className="fw-bold mb-0", style={"color": "#f8fafc"}),
            ]), style=card_style), md=4, className="mb-2"),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.H6("Engineering Domains", className="small text-uppercase mb-1", style={"color": "#94a3b8"}),
                html.H4(str(len(categories) - 1), className="fw-bold mb-0", style={"color": "#38bdf8"}),
            ]), style=card_style), md=4, className="mb-2"),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.H6("Primary References", className="small text-uppercase mb-1", style={"color": "#94a3b8"}),
                html.H4(str(sum(p["status"] == "Primary reference" for p in _REFERENCE_PROJECTS)), className="fw-bold mb-0", style={"color": "#4ade80"}),
            ]), style=card_style), md=4, className="mb-2"),
        ], className="mb-4"),

        dbc.Row([
            dbc.Col([
                html.Label("Search Keyword / Pattern", className="small fw-semibold mb-1", style={"color": "#cbd5e1"}),
                dbc.Input(
                    id="airl-search",
                    type="text",
                    placeholder="Search repo, pattern, or fit (e.g. factor, DataFrame, backtest, agent)...",
                    value="",
                ),
            ], md=5, className="mb-2"),
            dbc.Col([
                html.Label("Filter by Category", className="small fw-semibold mb-1", style={"color": "#cbd5e1"}),
                dbc.Select(
                    id="airl-category",
                    options=[{"label": c, "value": c} for c in categories],
                    value="All",
                ),
            ], md=4, className="mb-2"),
            dbc.Col([
                html.Label("Reference Status", className="small fw-semibold mb-1", style={"color": "#cbd5e1"}),
                dbc.Select(
                    id="airl-status",
                    options=[{"label": s, "value": s} for s in statuses],
                    value="All",
                ),
            ], md=3, className="mb-2"),
        ], className="mb-3"),

        html.Div(id="airl-table-container", children=update_airl_table("All")),
    ], className="pb-5")


@app.callback(
    Output("airl-table-container", "children"),
    Input("airl-category", "value"),
    Input("airl-search", "value"),
    Input("airl-status", "value"),
)
def update_airl_table(category="All", search_query="", status="All"):
    filtered = filter_reference_projects(
        _REFERENCE_PROJECTS,
        category=category or "All",
        query=search_query or "",
        status=status or "All",
    )

    count_badge = dbc.Badge(
        f"Showing {len(filtered)} of {len(_REFERENCE_PROJECTS)} curated repositories",
        color="secondary",
        className="mb-3 px-2 py-1",
    )

    if not filtered:
        return html.Div([
            count_badge,
            dbc.Alert(
                "No reference repositories match the active category, status, or keyword filter. Clear search or reset filters to All.",
                color="warning",
                className="mb-3",
            ),
        ])

    table_header = html.Thead(
        html.Tr([
            html.Th("Repository", style={"color": "#f8fafc", "backgroundColor": "#1e293b"}),
            html.Th("Category", style={"color": "#f8fafc", "backgroundColor": "#1e293b"}),
            html.Th("Status", style={"color": "#f8fafc", "backgroundColor": "#1e293b"}),
            html.Th("Dashboard Fit", style={"color": "#f8fafc", "backgroundColor": "#1e293b"}),
            html.Th("Borrowable Patterns", style={"color": "#f8fafc", "backgroundColor": "#1e293b"}),
        ])
    )
    table_rows = []
    for p in filtered:
        status_color = "success" if p["status"] == "Primary reference" else "info"
        table_rows.append(
            html.Tr([
                html.Td([
                    html.A(
                        p["name"],
                        href=p["url"],
                        target="_blank",
                        style={"color": "#38bdf8", "fontWeight": "600", "textDecoration": "none"},
                    ),
                    html.Div(p["repository"], className="small font-monospace", style={"color": "#94a3b8"}),
                ], style={"backgroundColor": "#0f172a"}),
                html.Td(
                    dbc.Badge(p["category"], color="primary", className="text-wrap text-start"),
                    style={"backgroundColor": "#0f172a"},
                ),
                html.Td(
                    dbc.Badge(p["status"], color=status_color, className="text-wrap text-start"),
                    style={"backgroundColor": "#0f172a"},
                ),
                html.Td(p["fit_for_project"], className="small", style={"backgroundColor": "#0f172a", "color": "#e2e8f0"}),
                html.Td(", ".join(p["borrowable_patterns"]), className="small", style={"backgroundColor": "#0f172a", "color": "#cbd5e1"}),
            ])
        )

    table = dbc.Table(
        [table_header, html.Tbody(table_rows)],
        id="airl-projects-table",
        bordered=True,
        hover=True,
        responsive=True,
        className="align-middle mb-4",
        style={"borderColor": "#334155"},
    )

    details = [
        html.Details([
            html.Summary(
                f"{p['name']} — {p['repository']} ({p['category']})",
                style={
                    "cursor": "pointer",
                    "padding": "10px 14px",
                    "color": "#f8fafc",
                    "fontWeight": "600",
                    "backgroundColor": "#1e293b",
                    "borderRadius": "6px",
                    "listStylePosition": "inside",
                },
            ),
            html.Div([
                html.P([html.Strong("Why useful: ", style={"color": "#38bdf8"}), html.Span(p["why_useful"], style={"color": "#e2e8f0"})], className="mb-2"),
                html.P([html.Strong("Fit for this project: ", style={"color": "#38bdf8"}), html.Span(p["fit_for_project"], style={"color": "#e2e8f0"})], className="mb-2"),
                html.P(html.Strong("Borrowable patterns:", style={"color": "#38bdf8"}), className="mb-1"),
                html.Ul([html.Li(pat, style={"color": "#cbd5e1"}) for pat in p["borrowable_patterns"]], className="mb-3"),
                html.A(
                    "Open GitHub Repository ↗",
                    href=p["url"],
                    target="_blank",
                    className="btn btn-info btn-sm fw-semibold",
                ),
            ], style={"padding": "14px", "backgroundColor": "#0f172a", "borderTop": "1px solid #334155"}),
        ], style={"backgroundColor": "#0f172a", "border": "1px solid #334155", "borderRadius": "8px", "marginBottom": "10px"})
        for p in filtered
    ]

    return html.Div([
        count_badge,
        table,
        html.H5("Reference Notes", className="mt-4 mb-3 fw-bold", style={"color": "#f8fafc"}),
        html.Div(details, id="airl-notes-list"),
    ])
