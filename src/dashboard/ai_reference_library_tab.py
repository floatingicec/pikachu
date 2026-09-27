from __future__ import annotations

from typing import Iterable, Any

import pandas as pd
import streamlit as st


_REFERENCE_PROJECTS: tuple[dict[str, Any], ...] = (
    {
        "name": "Vibe-Trading",
        "repository": "HKUDS/Vibe-Trading",
        "url": "https://github.com/HKUDS/Vibe-Trading",
        "category": "Agentic Trading Workflow",
        "why_useful": "Shows how a personal trading agent can turn research prompts into scheduled, auditable research workflows.",
        "borrowable_patterns": [
            "agent/tool registry",
            "scheduled research runs",
            "research safety gates",
            "frontend plus agent separation",
        ],
        "fit_for_project": "AI Command Center, research run ledger, hypothesis registry, and trade planning handoffs.",
        "status": "Primary reference",
    },
    {
        "name": "Qlib",
        "repository": "microsoft/qlib",
        "url": "https://github.com/microsoft/qlib",
        "category": "Quant Research Platform",
        "why_useful": "A mature AI-oriented quant platform covering idea exploration, modeling, datasets, and production workflow.",
        "borrowable_patterns": [
            "dataset abstraction",
            "model/backtest pipeline",
            "experiment workflow",
            "alpha research conventions",
        ],
        "fit_for_project": "Quantamental, signal research, and future model evaluation workflows.",
        "status": "Architecture reference",
    },
    {
        "name": "LangGraph",
        "repository": "langchain-ai/langgraph",
        "url": "https://github.com/langchain-ai/langgraph",
        "category": "Agent Orchestration",
        "why_useful": "Provides graph-style patterns for resilient agent workflows with explicit state transitions.",
        "borrowable_patterns": [
            "state machine agents",
            "tool loop control",
            "checkpointable workflows",
            "human-in-the-loop gates",
        ],
        "fit_for_project": "AI Command Center, committee presets, and repeatable research run orchestration.",
        "status": "Workflow reference",
    },
    {
        "name": "CrewAI",
        "repository": "crewAIInc/crewAI",
        "url": "https://github.com/crewAIInc/crewAI",
        "category": "Agent Orchestration",
        "why_useful": "Demonstrates role-based autonomous agents collaborating on complex tasks.",
        "borrowable_patterns": [
            "agent roles",
            "task delegation",
            "committee-style processes",
            "crew outputs",
        ],
        "fit_for_project": "Investment committee presets and risk-review challenger agents.",
        "status": "Workflow reference",
    },
    {
        "name": "OpenBB",
        "repository": "OpenBB-finance/OpenBB",
        "url": "https://github.com/OpenBB-finance/OpenBB",
        "category": "Market Data and Terminal",
        "why_useful": "A financial data platform designed for analysts, quants, and AI agents.",
        "borrowable_patterns": [
            "provider abstraction",
            "command surface",
            "financial data integrations",
            "data discovery UX",
        ],
        "fit_for_project": "DataHub, data-provider registry, and market evidence tools.",
        "status": "Data architecture reference",
    },
    {
        "name": "Lean",
        "repository": "QuantConnect/Lean",
        "url": "https://github.com/QuantConnect/Lean",
        "category": "Backtesting and Trading Engines",
        "why_useful": "A multi-asset algorithmic trading engine with research, backtest, and execution-oriented boundaries.",
        "borrowable_patterns": [
            "strategy engine boundaries",
            "brokerage abstraction",
            "research/backtest separation",
            "multi-asset tests",
        ],
        "fit_for_project": "Strategy Backtester, validation harness, and longer-term execution simulation boundaries.",
        "status": "Engine architecture reference",
    },
    {
        "name": "Backtrader",
        "repository": "mementum/backtrader",
        "url": "https://github.com/mementum/backtrader",
        "category": "Backtesting and Trading Engines",
        "why_useful": "A compact Python backtesting library with clear strategy, broker, feed, and analyzer concepts.",
        "borrowable_patterns": [
            "strategy/analyzer split",
            "data feed adapters",
            "broker simulation",
            "simple backtest API",
        ],
        "fit_for_project": "Lightweight backtest UX and analyzer-style result summaries.",
        "status": "Implementation pattern reference",
    },
    {
        "name": "Freqtrade",
        "repository": "freqtrade/freqtrade",
        "url": "https://github.com/freqtrade/freqtrade",
        "category": "Backtesting and Trading Engines",
        "why_useful": "A config-driven trading bot with strategy lifecycle, risk protections, and optimization workflows.",
        "borrowable_patterns": [
            "strategy configuration",
            "risk protections",
            "hyperparameter search",
            "operations dashboard ideas",
        ],
        "fit_for_project": "Strategy operations, risk guardrails, and workflow staging ideas.",
        "status": "Operations reference",
    },
    {
        "name": "NautilusTrader",
        "repository": "nautechsystems/nautilus_trader",
        "url": "https://github.com/nautechsystems/nautilus_trader",
        "category": "Backtesting and Trading Engines",
        "why_useful": "A production-grade event-driven trading engine with deterministic backtest/live architecture.",
        "borrowable_patterns": [
            "event-driven core",
            "backtest/live parity",
            "risk and portfolio services",
            "adapter boundaries",
        ],
        "fit_for_project": "Longer-term architecture for event-driven research, risk, and execution simulation.",
        "status": "Long-horizon architecture reference",
    },
    {
        "name": "vectorbt",
        "repository": "polakowo/vectorbt",
        "url": "https://github.com/polakowo/vectorbt",
        "category": "Vectorized Research",
        "why_useful": "A vectorized backtesting engine built for quickly testing many signal ideas.",
        "borrowable_patterns": [
            "vectorized signal sweeps",
            "parameter grids",
            "rapid portfolio simulation",
            "compact performance tables",
        ],
        "fit_for_project": "Signal Radar, seasonality scans, RV screens, and fast strategy validation.",
        "status": "Research acceleration reference",
    },
    {
        "name": "ArcticDB",
        "repository": "man-group/ArcticDB",
        "url": "https://github.com/man-group/ArcticDB",
        "category": "Quant Data Infrastructure",
        "why_useful": "Man Group's high-performance, serverless DataFrame database built for storing and querying billions of rows of tick data, time series, and quant panels with point-in-time versioning.",
        "borrowable_patterns": [
            "tick and panel DataFrame storage",
            "point-in-time time-series versioning",
            "C++ fast-path decompression",
            "S3/NVMe serverless quant database",
        ],
        "fit_for_project": "DataHub, canonical market store, high-frequency tick caching, and historical curve/bar data storage.",
        "status": "Architecture reference",
    },
    {
        "name": "Awesome Systematic Trading",
        "repository": "gerrymanoim/awesome-systematic-trading",
        "url": "https://github.com/gerrymanoim/awesome-systematic-trading",
        "category": "Curated Lists",
        "why_useful": "A comprehensive, community-maintained catalogue of open-source systematic trading libraries, datasets, blogs, and learning resources.",
        "borrowable_patterns": [
            "library discovery",
            "dataset catalogue",
            "strategy taxonomy",
            "community resource index",
        ],
        "fit_for_project": "Discovering new data sources, libraries, and strategy ideas across all asset classes.",
        "status": "Discovery reference",
    },
)


def github_reference_projects() -> list[dict[str, Any]]:
    """Return curated GitHub projects useful to this dashboard."""
    return [
        {
            **project,
            "borrowable_patterns": list(project["borrowable_patterns"]),
        }
        for project in _REFERENCE_PROJECTS
    ]


def reference_categories(projects: Iterable[dict[str, Any]]) -> list[str]:
    """Return sorted unique categories for a reference project collection."""
    return sorted({str(project["category"]) for project in projects})


def filter_reference_projects(
    projects: Iterable[dict[str, Any]],
    category: str = "All",
) -> list[dict[str, Any]]:
    """Filter references by category while preserving their existing order."""
    project_list = list(projects)
    if category == "All":
        return project_list
    return [project for project in project_list if project["category"] == category]


def _table_rows(projects: Iterable[dict[str, Any]]) -> list[dict[str, str]]:
    rows = []
    for project in projects:
        rows.append(
            {
                "Project": project["name"],
                "Repository": project["repository"],
                "Category": project["category"],
                "Status": project["status"],
                "Fit": project["fit_for_project"],
                "Useful Patterns": ", ".join(project["borrowable_patterns"]),
                "URL": project["url"],
            }
        )
    return rows


def render_ai_reference_library_tab() -> None:
    projects = github_reference_projects()
    categories = reference_categories(projects)

    st.markdown("### AI Reference Library")
    st.caption("Curated GitHub projects worth tracking as design references for this hedge-fund workflow dashboard.")
    st.info(
        "This is a static curation layer: it records why each project matters without making the app depend on GitHub at runtime.",
        icon=":material/bookmarks:",
    )

    metric_cols = st.columns(4)
    metric_cols[0].metric("References", len(projects))
    metric_cols[1].metric("Categories", len(categories))
    metric_cols[2].metric("Primary", sum(project["status"] == "Primary reference" for project in projects))
    metric_cols[3].metric("GitHub Links", len({project["url"] for project in projects}))

    selected_category = st.selectbox("Category", ["All", *categories], key="ai_reference_category")
    filtered = filter_reference_projects(projects, category=selected_category)

    st.dataframe(pd.DataFrame(_table_rows(filtered)), use_container_width=True, hide_index=True)

    st.markdown("#### Reference Notes")
    for project in filtered:
        with st.expander(f"{project['name']} - {project['repository']}", expanded=project["repository"] == "HKUDS/Vibe-Trading"):
            st.markdown(f"**Why useful:** {project['why_useful']}")
            st.markdown(f"**Fit for this project:** {project['fit_for_project']}")
            st.markdown("**Borrowable patterns:**")
            for pattern in project["borrowable_patterns"]:
                st.markdown(f"- {pattern}")
            st.link_button("Open GitHub repository", project["url"])

