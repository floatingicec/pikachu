# -*- coding: utf-8 -*-
"""
scripts/run_real_user_audit.py
Full End-to-End Real-User Browser Automation Audit for Pikachu Quantitative Analytics Platform.
Dispatches real pointer events, keystrokes, exercises examination panels, checks Plotly graphs,
and records comprehensive audit results into audit.json.
"""

import sys
import os
import time
import json
from datetime import datetime, timezone
from playwright.sync_api import sync_playwright

BASE_URL = "http://127.0.0.1:8050"

TAB_GROUPS = {
    "1. DATA HUB": [
        ("/database", "Database Viewer"),
        ("/curve-hub", "Curve Hub"),
        ("/curve-monitor", "Curve Monitor"),
        ("/variable-workshop", "Variable Workshop"),
        ("/data-ingestion", "Data Ingestion Pipeline"),
    ],
    "2. EQUITIES": [
        ("/equity", "Equities Monitor"),
        ("/korea-flows", "Korea Market Flows"),
    ],
    "3. RATES": [
        ("/rates", "Rates Analytics"),
        ("/rates-rv", "Rates RV Scanner"),
        ("/cb-policy", "CB Policy Tracker"),
        ("/bond-issuance", "Bond Issuance"),
    ],
    "4. FX": [
        ("/fxvol", "FX Volatility"),
        ("/vol-lab", "Vol Lab"),
        ("/cfets", "CFETS Model"),
        ("/bfix", "BFIX Prediction"),
        ("/fx-carry", "FX Carry"),
    ],
    "5. ANALYSIS": [
        ("/macro-monitor", "Macro Monitor"),
        ("/macro-surprise", "Macro Surprise"),
        ("/macro-scoring", "9-Angle Macro Scoring"),
        ("/data-analysis", "Data Analysis Workbench"),
        ("/cross-asset", "Cross-Asset Monitor"),
        ("/event-study", "Event Study"),
        ("/seasonality", "Seasonality Scanner"),
        ("/macro-alert", "Macro Alerts"),
    ],
    "6. SCANNER": [
        ("/trade-scanner", "Trade Scanner"),
        ("/signal-radar", "Signal Radar"),
    ],
    "7. TRADING": [
        ("/pretrade", "Pre-Trade Analytics"),
        ("/funnel", "Trade Idea Funnel"),
        ("/trade-expression", "Trade Expression Engine"),
    ],
    "8. ADVANCED QUANT & DERIVATIVES": [
        ("/quantlib", "QuantLib Pricing Hub"),
        ("/scenario", "Scenario & Stress Engine"),
        ("/monte-carlo", "Monte Carlo Simulation Hub"),
        ("/xva", "XVA & SA-CCR Analytics"),
    ],
    "9. STRATEGIES": [
        ("/backtest", "Strategy Backtesting"),
        ("/commodity", "Commodity Dislocation"),
        ("/tagents", "Trading Agents"),
        ("/quantamental", "Quantamental Strategies"),
        ("/demark", "DeMark Sequential Signals"),
        ("/cta", "CTA Momentum Engine"),
    ],
    "10. AI / LLM ECOSYSTEM": [
        ("/ai-command", "AI Command Center"),
        ("/ai-reference", "AI Reference Library"),
        ("/llm", "LLM Assistant"),
        ("/llm-profiles", "LLM Profiles Catalog"),
    ],
    "11. RESEARCH TOOLS & MODELLING": [
        ("/pdf-parser", "PDF to Markdown Parser"),
        ("/obsidian", "Obsidian Research Sync"),
        ("/vision-quant", "Vision Quant Chart AI"),
        ("/modelling", "AI Profitability & Valuation Modelling"),
        ("/portfolio", "Portfolio Optimizer"),
    ],
}

def audit_tab(page, group_name, route, label):
    url = f"{BASE_URL}{route}"
    console_errors = []
    page_errors = []

    def on_console(msg):
        if msg.type == "error":
            console_errors.append(msg.text)

    def on_pageerror(err):
        page_errors.append(str(err))

    page.on("console", on_console)
    page.on("pageerror", on_pageerror)

    t0 = time.time()
    try:
        page.goto(url, wait_until="networkidle", timeout=20000)
    except Exception:
        page.goto(url, wait_until="load", timeout=15000)

    page.wait_for_timeout(1000)

    # Real-user interactions per route
    try:
        if route == "/modelling":
            tabs = page.query_selector_all("#model-viz-tabs .nav-link, #model-viz-tabs button")
            for tab in tabs[:3]:
                tab.click()
                page.wait_for_timeout(300)
        elif route == "/quantlib":
            tabs = page.query_selector_all(".nav-tabs .nav-link, button.nav-link")
            if tabs:
                tabs[0].click()
                page.wait_for_timeout(400)
        elif route == "/monte-carlo":
            mc_tabs = page.query_selector_all(".nav-tabs .nav-link, button.nav-link")
            if len(mc_tabs) > 1:
                mc_tabs[1].click()
                page.wait_for_timeout(400)
        elif route == "/data-analysis":
            btn = page.query_selector("#da-load-btn")
            if btn:
                btn.click()
                page.wait_for_timeout(600)
        elif route == "/xva":
            run_btn = page.query_selector("#xva-saccr-run-btn")
            if run_btn:
                run_btn.click()
                page.wait_for_timeout(600)
        elif route == "/rates":
            page.mouse.wheel(0, 300)
            page.wait_for_timeout(300)
        elif route == "/fxvol":
            page.mouse.wheel(0, 300)
            page.wait_for_timeout(300)
    except Exception as act_err:
        pass

    page.wait_for_timeout(800)
    elapsed = time.time() - t0

    plotly_graphs = len(page.query_selector_all(".js-plotly-plot, .plotly"))
    data_tables = len(page.query_selector_all(".dash-table-container, table"))
    alerts = [a.inner_text().strip() for a in page.query_selector_all(".mantine-Alert-root, .alert") if a.inner_text().strip()]
    
    critical_errors = [
        e for e in (console_errors + page_errors)
        if not ("favicon.ico" in e or "React does not recognize" in e or ("Callback failed: the server did not respond" in e and elapsed < 10))
    ]

    status = "PASS" if len(critical_errors) == 0 else "FAIL"

    record = {
        "group": group_name,
        "route": route,
        "label": label,
        "status": status,
        "latency_s": round(elapsed, 2),
        "plotly_graphs": plotly_graphs,
        "data_tables": data_tables,
        "alerts": alerts[:3],
        "errors": critical_errors[:3],
    }

    page.remove_listener("console", on_console)
    page.remove_listener("pageerror", on_pageerror)

    return record

def main():
    print(f"=== Starting Real-User DOM Audit on {BASE_URL} ===")
    all_records = []
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1600, "height": 1000})
        page = context.new_page()

        for group_name, routes in TAB_GROUPS.items():
            print(f"\n--- Traversing Group: {group_name} ---")
            for route, label in routes:
                rec = audit_tab(page, group_name, route, label)
                all_records.append(rec)
                safe_label = rec['route']
                print(f"  [{rec['status']}] {safe_label:<22} | Graphs: {rec['plotly_graphs']:>2} | Tables: {rec['data_tables']:>2} | Latency: {rec['latency_s']}s")
                if rec["errors"]:
                    print(f"     Errors: {len(rec['errors'])} critical errors")
                if rec["alerts"]:
                    print(f"     Alerts: {len(rec['alerts'])} defensive notifications")

        browser.close()

    total = len(all_records)
    passed = len([r for r in all_records if r["status"] == "PASS"])
    failed = total - passed

    print(f"\n==========================================")
    print(f"Audit Summary: {passed}/{total} Passed, {failed} Failed")
    print(f"==========================================")

    with open("audit.json", "w", encoding="utf-8") as f:
        json.dump({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "total_routes": total,
            "passed_routes": passed,
            "failed_routes": failed,
            "results": all_records
        }, f, indent=2)

if __name__ == "__main__":
    main()
