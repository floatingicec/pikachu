import sys
import time
import json
from playwright.sync_api import sync_playwright

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

routes = [
    ("/database", "Database Viewer"),
    ("/curve-hub", "Curve Hub"),
    ("/curve-monitor", "Curve Cache Monitor"),
    ("/variable-workshop", "Variable Workshop"),
    ("/data-ingestion", "Data Ingestion Pipeline"),
    ("/equity", "Equities Monitor"),
    ("/korea-flows", "Korea Market Flows"),
    ("/rates", "Rates Analytics"),
    ("/rates-rv", "Rates RV Scanner"),
    ("/fxvol", "FX Volatility"),
    ("/vol-lab", "Vol Lab"),
    ("/cfets", "CFETS RMB Monitor"),
    ("/bfix", "BFIX Prediction"),
    ("/fx-carry", "FX Carry & Positioning"),
    ("/macro-monitor", "Macro Monitor Board"),
    ("/macro-surprise", "Macro Surprise Index"),
    ("/macro-scoring", "9-Angle Macro Scoring"),
    ("/cb-policy", "Central Bank Policy Tracker"),
    ("/macro-alert", "Macro Alert & Briefing"),
    ("/data-analysis", "Data Analysis Workspace"),
    ("/cross-asset", "Cross-Asset Correlation"),
    ("/event-study", "Event Study Analyzer"),
    ("/bond-issuance", "Bond Issuance Monitor"),
    ("/seasonality", "Seasonality Scanner"),
    ("/vision-quant", "Vision Quant Scorer"),
    ("/trade-scanner", "FX Trade Scanner"),
    ("/signal-radar", "Signal Radar"),
    ("/pretrade", "Event Playbook"),
    ("/demark", "DeMark Indicators"),
    ("/funnel", "Trade Idea Funnel"),
    ("/trade-expression", "Trade Expression Optimizer"),
    ("/quantlib", "QuantLib Pricer"),
    ("/scenario", "Scenario Planner"),
    ("/monte-carlo", "Monte Carlo Simulation"),
    ("/xva", "Counterparty Credit & XVA"),
    ("/backtest", "Strategy Backtester"),
    ("/cta", "CTA Trend Analysis"),
    ("/commodity", "Commodity Monitor"),
    ("/tagents", "T-Agents (Quant Mind)"),
    ("/ai-command", "AI Command Center"),
    ("/kronos", "Kronos AI Forecast"),
    ("/llm", "LLM Macro Assistant"),
    ("/ai-reference", "AI Reference Library"),
    ("/quantamental", "Quantamental Engine"),
    ("/obsidian", "Obsidian News Vault"),
    ("/pdf-parser", "PDF Parser (Docling)"),
    ("/portfolio", "Portfolio Manager"),
    ("/trade-scoring", "Trade Scoring Engine"),
]

results = []
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    page.goto("http://localhost:8050/", wait_until="domcontentloaded", timeout=30000)
    page.wait_for_selector("#page-content", timeout=15000)
    
    for route, name in routes:
        t0 = time.time()
        page.goto(f"http://localhost:8050{route}", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_selector("#page-content", timeout=15000)
        time.sleep(2)
        
        # Click interactive elements if available
        buttons = page.locator("button:visible")
        b_count = buttons.count()
        if b_count > 0:
            for bi in range(min(b_count, 2)):
                try:
                    btn = buttons.nth(bi)
                    txt = btn.inner_text().strip()
                    if any(k in txt.lower() for k in ["run", "price", "calculate", "refresh", "scan", "load", "build"]):
                        btn.click()
                        time.sleep(1.5)
                        break
                except Exception:
                    pass

        errors = page.locator(".dash-fe-error, ._dash-error, .dash-error-menu").count()
        graphs = page.locator(".js-plotly-plot").count()
        tables = page.locator(".dash-table-container").count()
        cards = page.locator(".card, .mantine-Card-root").count()
        
        elapsed = time.time() - t0
        status = "PASS" if errors == 0 else "FAIL"
        print(f"[{status}] {route} ({name}) - {elapsed:.2f}s | Errors: {errors} | Graphs: {graphs} | Tables: {tables} | Cards: {cards}")
        
        results.append({
            "route": route,
            "name": name,
            "status": status,
            "errors": errors,
            "graphs": graphs,
            "tables": tables,
            "cards": cards,
            "elapsed": elapsed
        })
        
    browser.close()

passed = sum(1 for r in results if r["status"] == "PASS")
print(f"\n==================================================")
print(f"SUMMARY: {passed}/{len(results)} Tabs Passed ({(passed/len(results))*100:.1f}%)")
print(f"==================================================")
