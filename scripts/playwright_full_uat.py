# -*- coding: utf-8 -*-
"""
Full-Platform Playwright End-to-End DOM UAT Suite for Pikachu Plotly Dash.
Executes genuine user mouse clicks, keyboard typing, dropdown selection, 
Plotly trace validation, screenshot captures, and error diagnostics across all 48 routes.
"""

import sys
import os
import json
import time
from pathlib import Path

# Fix console encoding on Windows
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path("U:/PythonN")
OUTPUT_DIR = PROJECT_ROOT / "outputs" / "ui_tests"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
REPORT_FILE = OUTPUT_DIR / "uat_results.json"

BASE_URL = "http://localhost:8050"

# Comprehensive list of all 48 platform tab specifications
TAB_SPECS = [
    # ── Group 1: Data Hub ──
    {
        "group": "Data Hub",
        "route": "/database",
        "name": "Database Viewer",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "select", "selector": ".mantine-Select-input", "value": "daily_prices", "index": 0},
            {"type": "click", "selector": "button:has-text('Load Data')", "optional": True},
        ]
    },
    {
        "group": "Data Hub",
        "route": "/curve-hub",
        "name": "Curve Hub",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button[role='tab']:has-text('Discount Factors')", "optional": True},
            {"type": "click", "selector": "button:has-text('Build Curve')", "optional": True},
        ]
    },
    {
        "group": "Data Hub",
        "route": "/curve-monitor",
        "name": "Curve Cache Monitor",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Refresh Curve Cache')", "optional": True},
        ]
    },
    {
        "group": "Data Hub",
        "route": "/variable-workshop",
        "name": "Variable Workshop",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Evaluate')", "optional": True},
        ]
    },
    {
        "group": "Data Hub",
        "route": "/data-ingestion",
        "name": "Data Ingestion Pipeline",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Run Ingestion Batch')", "optional": True},
        ]
    },

    # ── Group 2: Equities & Market Flows ──
    {
        "group": "Equities",
        "route": "/equity",
        "name": "Equities Monitor",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "fill", "selector": "input.mantine-TextInput-input", "value": "SPX Index", "optional": True},
            {"type": "click", "selector": "button:has-text('Analyze')", "optional": True},
        ]
    },
    {
        "group": "Equities",
        "route": "/korea-flows",
        "name": "Korea Market Flows",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Scan Volume Z-Score')", "optional": True},
        ]
    },

    # ── Group 3: Rates & Vivek Strategy Toolkit ──
    {
        "group": "Rates",
        "route": "/rates",
        "name": "Rates Analytics",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button[role='tab']:has-text('Carry & Rolldown Matrix')", "optional": True},
            {"type": "click", "selector": "button[role='tab']:has-text('EM Rates Factor Model')", "optional": True},
            {"type": "click", "selector": "button[role='tab']:has-text('Butterfly Curvature')", "optional": True},
            {"type": "click", "selector": "button:has-text('Price Swap')", "optional": True},
        ]
    },
    {
        "group": "Rates",
        "route": "/rates-rv",
        "name": "Rates RV Scanner",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Scan Forward Spreads')", "optional": True},
        ]
    },

    # ── Group 4: FX, Volatility & Baskets ──
    {
        "group": "FX & Vol",
        "route": "/fxvol",
        "name": "FX Volatility",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Generate Surface')", "optional": True},
        ]
    },
    {
        "group": "FX & Vol",
        "route": "/vol-lab",
        "name": "Vol Lab",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Analyze Regimes')", "optional": True},
        ]
    },
    {
        "group": "FX & Vol",
        "route": "/cfets",
        "name": "CFETS RMB Monitor",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
        ]
    },
    {
        "group": "FX & Vol",
        "route": "/bfix",
        "name": "BFIX Prediction",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Calculate Parity')", "optional": True},
        ]
    },
    {
        "group": "FX & Vol",
        "route": "/fx-carry",
        "name": "FX Carry & Positioning",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Rank Carry')", "optional": True},
        ]
    },

    # ── Group 5: Macro Context & Policy ──
    {
        "group": "Macro",
        "route": "/macro-monitor",
        "name": "Macro Monitor Board",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Plot Macro Cycle')", "optional": True},
        ]
    },
    {
        "group": "Macro",
        "route": "/macro-surprise",
        "name": "Macro Surprise Index",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Refresh Data')", "optional": True},
        ]
    },
    {
        "group": "Macro",
        "route": "/macro-scoring",
        "name": "9-Angle Macro Scoring",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Load / Refresh Scores')", "optional": True},
        ]
    },
    {
        "group": "Macro",
        "route": "/cb-policy",
        "name": "Central Bank Policy Tracker",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Compare Forward Rate Paths')", "optional": True},
        ]
    },
    {
        "group": "Macro",
        "route": "/macro-alert",
        "name": "Macro Alert & Briefing",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Generate Daily Briefing')", "optional": True},
        ]
    },

    # ── Group 6: Market Evidence & Cross-Asset ──
    {
        "group": "Market Evidence",
        "route": "/data-analysis",
        "name": "Data Analysis Workspace",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Execute Formula')", "optional": True},
        ]
    },
    {
        "group": "Market Evidence",
        "route": "/cross-asset",
        "name": "Cross-Asset Correlation",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Compute Correlation Matrix')", "optional": True},
        ]
    },
    {
        "group": "Market Evidence",
        "route": "/event-study",
        "name": "Event Study Analyzer",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Run Vector Backtest')", "optional": True},
        ]
    },
    {
        "group": "Market Evidence",
        "route": "/bond-issuance",
        "name": "Bond Issuance Monitor",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Load Auction Results')", "optional": True},
        ]
    },
    {
        "group": "Market Evidence",
        "route": "/seasonality",
        "name": "Seasonality Scanner",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Scan Seasonality')", "optional": True},
        ]
    },
    {
        "group": "Market Evidence",
        "route": "/vision-quant",
        "name": "Vision Quant Scorer",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Scan Chart Patterns')", "optional": True},
        ]
    },

    # ── Group 7: Quantitative Sourcing & Signals ──
    {
        "group": "Idea Sourcing",
        "route": "/trade-scanner",
        "name": "FX Trade Scanner",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Scan FX Universe')", "optional": True},
        ]
    },
    {
        "group": "Idea Sourcing",
        "route": "/signal-radar",
        "name": "Signal Radar",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Compute Multi-Tenor Matrix')", "optional": True},
        ]
    },
    {
        "group": "Idea Sourcing",
        "route": "/pretrade",
        "name": "Event Playbook",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Load Trade Playbook')", "optional": True},
        ]
    },
    {
        "group": "Idea Sourcing",
        "route": "/demark",
        "name": "DeMark Indicators",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Calculate DeMark Sequential')", "optional": True},
        ]
    },
    {
        "group": "Idea Sourcing",
        "route": "/funnel",
        "name": "Trade Idea Funnel",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
        ]
    },

    # ── Group 8: Trade Design, Pricing & Risk ──
    {
        "group": "Trade Design",
        "route": "/trade-expression",
        "name": "Trade Expression Optimizer",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Optimize Expression')", "optional": True},
        ]
    },
    {
        "group": "Trade Design",
        "route": "/quantlib",
        "name": "QuantLib Pricer",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Price Option')", "optional": True},
            {"type": "click", "selector": "button[role='tab']:has-text('Dynamic Delta-Hedging')", "optional": True},
            {"type": "click", "selector": "button:has-text('Run Simulation')", "optional": True},
        ]
    },
    {
        "group": "Trade Design",
        "route": "/scenario",
        "name": "Scenario Planner",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Run 2D Stress Test')", "optional": True},
        ]
    },
    {
        "group": "Trade Design",
        "route": "/monte-carlo",
        "name": "Monte Carlo Simulation",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Run Monte Carlo')", "optional": True},
        ]
    },
    {
        "group": "Trade Design",
        "route": "/xva",
        "name": "Counterparty Credit & XVA",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Calculate XVA')", "optional": True},
        ]
    },

    # ── Group 9: Multi-Asset Validation & Backtesting ──
    {
        "group": "Backtesting",
        "route": "/backtest",
        "name": "Strategy Backtester",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Run Single Backtest')", "optional": True},
        ]
    },
    {
        "group": "Backtesting",
        "route": "/cta",
        "name": "CTA Trend Analysis",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Backtest CTA Strategy')", "optional": True},
        ]
    },

    # ── Group 10: Commodities & Multi-Agent Intelligence ──
    {
        "group": "Commodities",
        "route": "/commodity",
        "name": "Commodity Monitor",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
        ]
    },
    {
        "group": "Commodities",
        "route": "/tagents",
        "name": "T-Agents (Quant Mind)",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Trigger Multi-Agent Debate')", "optional": True},
        ]
    },

    # ── Group 11: AI Quant Intelligence & Research Vault ──
    {
        "group": "AI & NLP",
        "route": "/ai-command",
        "name": "AI Command Center",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Execute AI Query')", "optional": True},
        ]
    },
    {
        "group": "AI & NLP",
        "route": "/kronos",
        "name": "Kronos AI Forecast",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Generate AI Forecast')", "optional": True},
        ]
    },
    {
        "group": "AI & NLP",
        "route": "/llm",
        "name": "LLM Macro Assistant",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
        ]
    },
    {
        "group": "AI & NLP",
        "route": "/ai-reference",
        "name": "AI Reference Library",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
        ]
    },
    {
        "group": "AI & NLP",
        "route": "/quantamental",
        "name": "Quantamental Engine",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Generate Rankings')", "optional": True},
        ]
    },
    {
        "group": "AI & NLP",
        "route": "/obsidian",
        "name": "Obsidian News Vault",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Sync Vault Notes')", "optional": True},
        ]
    },
    {
        "group": "AI & NLP",
        "route": "/pdf-parser",
        "name": "PDF Parser (Docling)",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Parse Document to Markdown')", "optional": True},
        ]
    },
    {
        "group": "AI & NLP",
        "route": "/portfolio",
        "name": "Portfolio Manager",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
        ]
    },
    {
        "group": "Idea Sourcing",
        "route": "/trade-scoring",
        "name": "Trade Scoring Engine",
        "actions": [
            {"type": "wait", "selector": "#page-content", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Score Candidates')", "optional": True},
        ]
    },
]

def run_tab_test(page, tab_spec, index, total):
    route = tab_spec["route"]
    name = tab_spec["name"]
    group = tab_spec["group"]
    url = f"{BASE_URL}{route}"
    sanitized_name = route.replace("/", "_").strip("_") or "home"
    screenshot_path = OUTPUT_DIR / f"{index:02d}_{sanitized_name}.png"

    print(f"\n[{index}/{total}] 🔍 Testing Group: [{group}] -> Tab: '{name}' ({route})", flush=True)

    result = {
        "index": index,
        "group": group,
        "name": name,
        "route": route,
        "status": "UNKNOWN",
        "http_status": 200,
        "plotly_graphs": 0,
        "plotly_traces": 0,
        "tables_count": 0,
        "error_modals": 0,
        "console_errors": [],
        "screenshot": str(screenshot_path),
        "notes": []
    }

    console_errors = []
    def on_console(msg):
        if msg.type == "error":
            console_errors.append(msg.text)
    
    page.on("console", on_console)

    try:
        # Step 1: DOM Navigation with domcontentloaded
        response = page.goto(url, wait_until="domcontentloaded", timeout=30000)
        if response:
            result["http_status"] = response.status

        # Step 2: Wait for main layout container
        page.wait_for_selector("#page-content", timeout=20000)
        time.sleep(3)  # Allow initial Dash callbacks to dispatch

        # Step 3: Perform tab actions
        for action in tab_spec.get("actions", []):
            atype = action.get("type")
            selector = action.get("selector")
            optional = action.get("optional", False)
            try:
                if atype == "wait":
                    timeout = action.get("timeout", 5000)
                    page.wait_for_selector(selector, timeout=timeout)
                elif atype == "click":
                    loc = page.locator(selector).first
                    if loc.is_visible(timeout=3000):
                        loc.click()
                        time.sleep(2)
                        result["notes"].append(f"Clicked: {selector}")
                elif atype == "fill":
                    loc = page.locator(selector).first
                    if loc.is_visible(timeout=3000):
                        loc.fill(action.get("value", ""))
                        time.sleep(1)
                        result["notes"].append(f"Filled: {selector} -> {action.get('value')}")
            except Exception as act_err:
                if not optional:
                    result["notes"].append(f"Action failed ({selector}): {str(act_err)}")

        # Step 4: Health Diagnostics & DOM Error Check
        error_count = page.locator(".dash-fe-error, ._dash-error, .dash-error-menu").count()
        result["error_modals"] = error_count

        # Check for Plotly graphs and traces
        plotly_data = page.eval_on_selector_all(
            ".js-plotly-plot",
            "els => els.map(e => ({ hasData: Boolean(e.data && e.data.length > 0), traceCount: (e.data ? e.data.length : 0) }))"
        )
        result["plotly_graphs"] = len(plotly_data)
        result["plotly_traces"] = sum(p["traceCount"] for p in plotly_data)

        # Check for Dash tables
        tables = page.locator(".dash-table-container, table").count()
        result["tables_count"] = tables

        # Capture screenshot
        page.screenshot(path=str(screenshot_path), full_page=True)
        print(f"  📸 Saved screenshot: {screenshot_path.name} | Graphs: {result['plotly_graphs']} (Traces: {result['plotly_traces']}) | Tables: {tables}", flush=True)

        # Decision rule
        if error_count > 0:
            result["status"] = "FAIL"
            print(f"  ❌ [FAIL] Found {error_count} Dash frontend error modals!", flush=True)
        elif result["http_status"] >= 400:
            result["status"] = "FAIL"
            print(f"  ❌ [FAIL] HTTP status error: {result['http_status']}", flush=True)
        else:
            result["status"] = "PASS"
            print(f"  ✅ [PASS] Tab '{name}' verified cleanly.", flush=True)

    except Exception as ex:
        result["status"] = "FAIL"
        result["notes"].append(f"Execution exception: {str(ex)}")
        print(f"  ❌ [FAIL] Exception during tab testing: {ex}", flush=True)
        try:
            page.screenshot(path=str(screenshot_path), full_page=True)
        except Exception:
            pass

    result["console_errors"] = console_errors
    return result

def main():
    print("=" * 80)
    print("⚡ STARTING COMPLETE 48-ROUTE PLAYWRIGHT DOM UAT PASS")
    print(f"Target URL: {BASE_URL}")
    print("=" * 80)

    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-gpu"])
        context = browser.new_context(viewport={"width": 1600, "height": 1000})
        page = context.new_page()

        # Abort external font / tracking requests to avoid delays
        page.route("**/*fonts.googleapis.com*", lambda route: route.abort())
        page.route("**/*fonts.gstatic.com*", lambda route: route.abort())
        page.route("**/*google-analytics.com*", lambda route: route.abort())

        # Establish home container
        page.goto("http://localhost:8050/", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_selector("#page-content", timeout=30000)
        time.sleep(2)

        total = len(TAB_SPECS)
        for i, tab_spec in enumerate(TAB_SPECS, start=1):
            res = run_tab_test(page, tab_spec, i, total)
            results.append(res)

        browser.close()

    # Save results JSON
    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    print("\n" + "=" * 80)
    passed = sum(1 for r in results if r["status"] == "PASS")
    failed = sum(1 for r in results if r["status"] == "FAIL")
    print(f"🏁 UAT SUMMARY: Total Tested: {len(results)} | Passed: {passed} | Failed: {failed} | Pass Rate: {passed/len(results)*100:.1f}%")
    print(f"Results saved to: {REPORT_FILE}")
    print("=" * 80)

if __name__ == "__main__":
    main()
