import dash
from dash import html, dcc, dash_table
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output
import dash_bootstrap_components as dbc
import pandas as pd
from typing import Any, Iterable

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

def _table_rows(projects: Iterable[dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for project in projects:
        rows.append({
            "Project": f"[{project['name']}]({project['url']})",
            "Category": project["category"],
            "Status": project["status"],
            "Fit": project["fit_for_project"],
            "Useful Patterns": ", ".join(project["borrowable_patterns"])
        })
    return pd.DataFrame(rows)

categories = ["All"] + sorted({str(project["category"]) for project in _REFERENCE_PROJECTS})

def layout():
    return html.Div([
    html.H3("📚 AI Reference Library"),
    html.P("Curated GitHub projects worth tracking as design references for this hedge-fund workflow dashboard.", className="text-muted"),
    dbc.Alert("This is a static curation layer: it records why each project matters without making the app depend on GitHub at runtime.", color="info"),
    
    dbc.Row([
        dbc.Col(dbc.Card([dbc.CardBody([html.H6("References", className="text-muted"), html.H4(str(len(_REFERENCE_PROJECTS)))])])),
        dbc.Col(dbc.Card([dbc.CardBody([html.H6("Categories", className="text-muted"), html.H4(str(len(categories)-1))])])),
        dbc.Col(dbc.Card([dbc.CardBody([html.H6("Primary", className="text-muted"), html.H4(str(sum(p["status"] == "Primary reference" for p in _REFERENCE_PROJECTS)))])]))
    ], className="mb-4"),
    
    dbc.Row([
        dbc.Col([
            html.Label("Filter by Category"),
            dcc.Dropdown(
                id="airl-category",
                options=[{"label": c, "value": c} for c in categories],
                value="All",
                clearable=False,
                className="text-dark"
            )
        ], width=4)
    ], className="mb-3"),
    
    html.Div(id="airl-table-container", children=update_airl_table("All"))
])

@app.callback(
    Output("airl-table-container", "children"),
    Input("airl-category", "value")
)
def update_airl_table(category):
    filtered = _REFERENCE_PROJECTS
    if category != "All":
        filtered = [p for p in _REFERENCE_PROJECTS if p["category"] == category]
        
    df = _table_rows(filtered)
    
    table = PerspectiveDataTable(
        data=df.to_dict('records'),
        columns=[{"name": i, "id": i, "presentation": "markdown"} if i == "Project" else {"name": i, "id": i} for i in df.columns],
        style_header={'backgroundColor': '#222222', 'color': 'white'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left', 'whiteSpace': 'normal', 'height': 'auto', 'minWidth': '150px'},
        page_size=15,
        markdown_options={"html": True}
    )
    
    details = []
    for p in filtered:
        details.append(dbc.AccordionItem([
            html.P([html.Strong("Why useful: "), p["why_useful"]]),
            html.P([html.Strong("Fit for this project: "), p["fit_for_project"]]),
            html.P(html.Strong("Borrowable patterns:")),
            html.Ul([html.Li(pat) for pat in p["borrowable_patterns"]]),
            html.A("Open GitHub Repository", href=p["url"], target="_blank", className="btn btn-outline-info btn-sm mt-2")
        ], title=f"{p['name']} - {p['repository']}"))
        
    accordion = dbc.Accordion(details, start_collapsed=True, className="mt-4")
    
    return html.Div([table, html.H5("Reference Notes", className="mt-5"), accordion])
