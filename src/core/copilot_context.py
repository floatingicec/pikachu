# -*- coding: utf-8 -*-
"""
copilot_context.py — Viewport Context Resolver and System Prompt Grounding.

Maintains route domain knowledge for the Pikachu Quantitative Trading & Macro Dashboard,
resolves active user viewport parameters (route pathname, master ticker), and formats
contextual system instructions so the embedded AI Copilot grounds its reasoning
in what the user is seeing and enables seamless in-app markdown link navigation.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

# ---------------------------------------------------------------------------
# Comprehensive Route Domain Knowledge
# ---------------------------------------------------------------------------

ROUTE_KNOWLEDGE: Dict[str, Dict[str, str]] = {
    "/": {
        "title": "Executive Summary / Market Pulse",
        "group": "executive",
        "summary": "High-level cross-asset market pulse, executive overview, key macro drivers, and active risk alerts.",
    },
    "/macro-monitor": {
        "title": "Economics & Macro Monitor Board",
        "group": "macro-context",
        "summary": "Global macroeconomic monitor, central bank policy (Fed, ECB, BOJ, PBOC), inflation prints, economic releases, and growth indicators.",
    },
    "/rates-rv": {
        "title": "Rates Relative Value Scanner",
        "group": "trade-design",
        "summary": "Rates relative value engine, yield curve RV scanner, 2s5s10s butterflies, box trades, and swap spread mispricings.",
    },
    "/rates": {
        "title": "Rates Analytics",
        "group": "rates",
        "summary": "Sovereign yield curves, G10/EM rate analysis, term premium decomposition, and policy expectations.",
    },
    "/singapore-rates": {
        "title": "Singapore Rates & SORA",
        "group": "rates",
        "summary": "MAS monetary policy framework, Singapore Government Securities (SGS), and SORA benchmarks.",
    },
    "/curve-hub": {
        "title": "Curve Hub",
        "group": "data-hub",
        "summary": "Yield curve modeling, Nelson-Siegel / Svensson fitting, discount factor extraction, and zero curve builds.",
    },
    "/curve-monitor": {
        "title": "Curve Cache Monitor",
        "group": "data-hub",
        "summary": "Cache monitoring and health status for curve snapshots and market feeds.",
    },
    "/fx-carry": {
        "title": "FX Carry Model",
        "group": "other-engines",
        "summary": "FX carry trade metrics, implied vs realized yields, Sharpe ratios, and drawdowns.",
    },
    "/fxvol": {
        "title": "FX Volatility",
        "group": "fx",
        "summary": "FX implied volatility surfaces, smile/skew dynamics, and option Greeks.",
    },
    "/bfix": {
        "title": "BFIX Prediction",
        "group": "fx",
        "summary": "Bloomberg Fix (BFIX) fixing flow predictions and pre-fixing momentum tracking.",
    },
    "/cfets": {
        "title": "CFETS Model",
        "group": "fx",
        "summary": "CFETS RMB index basket replication, fixing forecasts, and USD/CNY parity analysis.",
    },
    "/macro-surprise": {
        "title": "Macro Surprise",
        "group": "macro-context",
        "summary": "Economic surprise indices, consensus beats/misses, and data release surprises.",
    },
    "/macro-scoring": {
        "title": "9-Angle Macro Scoring",
        "group": "macro-context",
        "summary": "Multi-factor 9-angle macro scoring matrix across growth, inflation, monetary, liquidity, sentiment, and valuation.",
    },
    "/cb-policy": {
        "title": "CB Policy Tracker",
        "group": "macro-context",
        "summary": "Global central bank rate probability matrices, dot plots, and Taylor rule estimates.",
    },
    "/macro-alert": {
        "title": "Macro Alert",
        "group": "macro-context",
        "summary": "Real-time macro alerts, economic indicator shocks, and threshold breaches.",
    },
    "/commodity": {
        "title": "Commodity Monitor",
        "group": "commodities",
        "summary": "Energy, metals, and agricultural commodities tracking, term structure, and inventories.",
    },
    "/cross-asset": {
        "title": "Cross-Asset Correlation",
        "group": "market-evidence",
        "summary": "Cross-asset correlation matrices, rolling covariance, and PCA eigenvectors.",
    },
    "/event-study": {
        "title": "Event Study Analyzer",
        "group": "market-evidence",
        "summary": "Event study analysis surrounding macroeconomic releases, central bank decisions, and geopolitical events.",
    },
    "/bond-issuance": {
        "title": "Bond Issuance Monitor",
        "group": "market-evidence",
        "summary": "Government and corporate bond auction calendars, bid-to-cover ratios, and primary supply pressure.",
    },
    "/seasonality": {
        "title": "Seasonality Scanner",
        "group": "market-evidence",
        "summary": "Calendar seasonality patterns, monthly/weekly performance distributions, and cycle analysis.",
    },
    "/vision-quant": {
        "title": "Vision Quant Scorer",
        "group": "market-evidence",
        "summary": "Visual chart pattern recognition and chart-based machine learning scoring.",
    },
    "/data-analysis": {
        "title": "Data Analysis",
        "group": "market-evidence",
        "summary": "Interactive exploratory data analysis, statistical tests, and time-series profiling.",
    },
    "/trade-scanner": {
        "title": "FX Trade Scanner",
        "group": "idea-sourcing",
        "summary": "Algorithmic trade opportunity scanner finding mispriced forward points, cross-currency bases, and FX pairs.",
    },
    "/signal-radar": {
        "title": "Signal Radar",
        "group": "idea-sourcing",
        "summary": "Multi-asset quantitative signal radar aggregating trend, momentum, mean-reversion, and carry.",
    },
    "/pretrade": {
        "title": "Event Playbook",
        "group": "idea-sourcing",
        "summary": "Pre-trade risk checklist, liquidity constraints, and event execution game plans.",
    },
    "/funnel": {
        "title": "Trade Idea Funnel",
        "group": "trade-design",
        "summary": "Idea filtration funnel moving trade concepts from thesis to expression and backtest.",
    },
    "/trade-expression": {
        "title": "Trade Expression Optimizer",
        "group": "trade-design",
        "summary": "Optimal trade structuring selecting cash vs futures vs options for trade conviction.",
    },
    "/quantlib": {
        "title": "QuantLib Pricer",
        "group": "trade-design",
        "summary": "Exotic and vanilla derivative pricing, swaptions, bond valuation, and risk sensitivities using QuantLib.",
    },
    "/scenario": {
        "title": "Scenario Planner",
        "group": "trade-design",
        "summary": "Macro stress-testing scenarios, stagflation/recession simulations, and historical replay.",
    },
    "/monte-carlo": {
        "title": "Monte Carlo Simulator",
        "group": "trade-design",
        "summary": "Monte Carlo path simulations for portfolio drawdown distributions and terminal wealth.",
    },
    "/vol-lab": {
        "title": "Volatility Laboratory",
        "group": "pricing",
        "summary": "Volatility surface calibration, term structure of vol, and smile dynamics across assets.",
    },
    "/xva": {
        "title": "XVA Valuation & Risk",
        "group": "pricing",
        "summary": "CVA, DVA, FVA, and capital valuation adjustments on derivative portfolios.",
    },
    "/backtest": {
        "title": "Strategy Backtester",
        "group": "validation",
        "summary": "Historical strategy backtesting engine, walk-forward analysis, execution costs, and tear sheet analytics.",
    },
    "/portfolio": {
        "title": "Portfolio Manager",
        "group": "execution",
        "summary": "Live portfolio positions, PnL attribution, factor exposures, and risk utilization.",
    },
    "/ai-command": {
        "title": "AI Command Center",
        "group": "ai",
        "summary": "Central AI command hub orchestrating multi-agent workflows, quantitative tools, and Dash mutations.",
    },
    "/llm-profiles": {
        "title": "LLM Profile Manager",
        "group": "ai",
        "summary": "Configure LLM provider endpoints, model selections, API keys, and model parameters.",
    },
    "/llm": {
        "title": "LLM Macro Assistant",
        "group": "ai",
        "summary": "Interactive macro LLM research assistant and document analysis interface.",
    },
    "/research-rag": {
        "title": "Research Portal RAG",
        "group": "ai",
        "summary": "Retrieval-augmented generation across sell-side research notes and internal memos.",
    },
    "/tagents": {
        "title": "T-Agents (Quant Mind)",
        "group": "ai",
        "summary": "T-Agents quantitative intelligence network synthesizing cross-asset signals.",
    },
    "/agents": {
        "title": "AI Agents Hub",
        "group": "ai",
        "summary": "Autonomous quantitative reasoning agents running market scans and generating trade recommendations.",
    },
    "/ai-reference": {
        "title": "Reference Library",
        "group": "ai",
        "summary": "Financial domain reference documentation, formula cheat sheets, and trading playbooks.",
    },
    "/quantamental": {
        "title": "Quantamental Engine",
        "group": "ai",
        "summary": "Quantamental synthesis uniting fundamental financial analysis with quantitative signals.",
    },
    "/kronos": {
        "title": "Kronos AI Forecast",
        "group": "ai",
        "summary": "Kronos deep learning predictive models for time series forecasting and turning point detection.",
    },
    "/obsidian": {
        "title": "Obsidian News Vault",
        "group": "ai",
        "summary": "Curated market intelligence and synthesized news headlines stored in Markdown notes.",
    },
    "/database": {
        "title": "Database Viewer",
        "group": "data-hub",
        "summary": "Underlying relational database explorer for market data tables and signal logs.",
    },
    "/data-ingestion": {
        "title": "Data Ingestion Pipeline",
        "group": "data-hub",
        "summary": "Real-time and batch data ingestion monitors for market data sources.",
    },
    "/variable-workshop": {
        "title": "Variable & Universe Workshop",
        "group": "data-hub",
        "summary": "Custom feature engineering and asset universe definition workshop.",
    },
    "/pdf-parser": {
        "title": "PDF Parser & Document Extractor",
        "group": "data-hub",
        "summary": "Document ingestion, table extraction, and PDF research report parsing.",
    },
    "/demark": {
        "title": "DeMark Sequential & Combo",
        "group": "other-engines",
        "summary": "DeMark Sequential (TD Setup, TD Countdown) and TD Combo trend exhaustion indicators.",
    },
    "/equity": {
        "title": "Equities Monitor",
        "group": "equities",
        "summary": "Global equity index breadth, valuation multiples, sector dispersion, and factor performance.",
    },
    "/korea-flows": {
        "title": "Korea Market Flows",
        "group": "equities",
        "summary": "Foreign and domestic institutional investor flow breakdown in Korean equity and bond markets.",
    },
    "/cta": {
        "title": "CTA Trend Following",
        "group": "strategies",
        "summary": "CTA trend-following models, time-series momentum, and dynamic position sizing.",
    },
}


# ---------------------------------------------------------------------------
# Context Resolver & Formatter
# ---------------------------------------------------------------------------

class CopilotContextResolver:
    """Resolves active user route context and formats system prompt instructions."""

    @classmethod
    def resolve_context(
        cls,
        pathname: Optional[str] = None,
        master_ticker: Optional[str] = None,
        page_state: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Map current viewport pathname, ticker, and optional active page snapshot to domain context.
        """
        raw_path = (pathname or "").strip()
        if not raw_path:
            norm_path = "/"
        elif raw_path == "/":
            norm_path = "/"
        else:
            norm_path = raw_path.rstrip("/")
            if not norm_path.startswith("/"):
                norm_path = f"/{norm_path}"

        matched_state: Optional[Dict[str, Any]] = None
        if isinstance(page_state, dict):
            state_route = str(page_state.get("route") or "").strip().rstrip("/") or "/"
            if state_route != "/" and not state_route.startswith("/"):
                state_route = f"/{state_route}"
            if state_route == norm_path:
                matched_state = page_state

        if norm_path in ROUTE_KNOWLEDGE:
            info = ROUTE_KNOWLEDGE[norm_path]
            return {
                "pathname": norm_path,
                "title": info["title"],
                "group": info.get("group", "general"),
                "summary": info["summary"],
                "master_ticker": master_ticker,
                "page_state": matched_state,
                "is_known_route": True,
            }

        clean_name = re.sub(r"[-_/]+", " ", norm_path.strip("/")).strip().title() or "Dashboard"
        return {
            "pathname": norm_path,
            "title": f"{clean_name} View",
            "group": "custom",
            "summary": f"Active view for {clean_name}. Master ticker: {master_ticker or 'None'}.",
            "master_ticker": master_ticker,
            "page_state": matched_state,
            "is_known_route": False,
        }

    @classmethod
    def format_system_context_prompt(cls, context: Dict[str, Any]) -> str:
        """Format resolved viewport context and active page state into system prompt instructions."""
        pathname = context.get("pathname", "/")
        title = context.get("title", "Active View")
        group = context.get("group", "general")
        master_ticker = context.get("master_ticker") or "None"
        summary = context.get("summary", "General view.")
        page_state = context.get("page_state")

        state_block = ""
        if isinstance(page_state, dict) and page_state:
            subtab = page_state.get("subtab")
            state_summary = page_state.get("summary")
            params = page_state.get("params")
            parts = []
            if subtab:
                parts.append(f"- Active Sub-tab: {subtab}")
            if state_summary:
                parts.append(f"- Latest Page Summary: {state_summary}")
            if isinstance(params, dict) and params:
                kv = ", ".join(f"{k}={v}" for k, v in list(params.items())[:12])
                parts.append(f"- Active Parameters: {kv}")
            if parts:
                state_block = "\n" + "\n".join(parts)

        return (
            "### CURRENT USER VIEWPORT CONTEXT\n"
            f"- Active Route: {pathname} ({title})\n"
            f"- Section/Group: {group}\n"
            f"- Selected Master Ticker: {master_ticker}\n"
            f"- View Scope: {summary}"
            f"{state_block}\n\n"
            "Grounding & Navigation Instructions:\n"
            f"1. The user is actively viewing '{title}' (route: {pathname}, ticker: {master_ticker}). "
            "When the user asks contextual questions about 'this view', 'the current chart', 'here', "
            "or the active market, ground your analysis directly in this screen context.\n"
            "2. When referencing or recommending other views across the Pikachu dashboard, use in-app "
            "markdown navigation links formatted as [Tab Name](/route) (e.g. [Rates RV](/rates-rv) or "
            "[Macro Monitor](/macro-monitor)), or invoke the navigate_to_tab tool."
        )


def resolve_context(
    pathname: Optional[str] = None,
    master_ticker: Optional[str] = None,
    page_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Module-level convenience wrapper for CopilotContextResolver.resolve_context."""
    return CopilotContextResolver.resolve_context(
        pathname=pathname, master_ticker=master_ticker, page_state=page_state
    )


def format_system_context_prompt(context: Dict[str, Any]) -> str:
    """Module-level convenience wrapper for CopilotContextResolver.format_system_context_prompt."""
    return CopilotContextResolver.format_system_context_prompt(context=context)
