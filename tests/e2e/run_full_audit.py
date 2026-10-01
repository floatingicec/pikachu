import asyncio
import json
import time
import sys
from playwright.async_api import async_playwright

TABS = [
    {"name": "Home / Command Center", "path": "/"},
    {"name": "Database Viewer", "path": "/database"},
    {"name": "Curve Hub", "path": "/curve-hub"},
    {"name": "Curve Cache Monitor", "path": "/curve-monitor"},
    {"name": "Variable Workshop", "path": "/variable-workshop"},
    {"name": "Data Ingestion Pipeline", "path": "/data-ingestion"},
    {"name": "Equities Monitor", "path": "/equity"},
    {"name": "Korea Market Flows", "path": "/korea-flows"},
    {"name": "Rates Analytics", "path": "/rates"},
    {"name": "FX Volatility", "path": "/fxvol"},
    {"name": "CFETS Model", "path": "/cfets"},
    {"name": "BFIX Prediction", "path": "/bfix"},
    {"name": "Macro Monitor Board", "path": "/macro-monitor"},
    {"name": "Macro Surprise", "path": "/macro-surprise"},
    {"name": "CB Policy Tracker", "path": "/cb-policy"},
    {"name": "Macro Scoring (9-Angle)", "path": "/macro-scoring"},
    {"name": "Data Analysis", "path": "/data-analysis"},
    {"name": "Cross-Asset Correlation", "path": "/cross-asset"},
    {"name": "Event Study Analyzer", "path": "/event-study"},
    {"name": "Bond Issuance Monitor", "path": "/bond-issuance"},
    {"name": "Seasonality Scanner", "path": "/seasonality"},
    {"name": "Vision Quant Scorer", "path": "/vision-quant"},
    {"name": "Trade Scanner", "path": "/trade-scanner"},
    {"name": "Signal Radar", "path": "/signal-radar"},
    {"name": "Pretrade Playbook", "path": "/pretrade"},
    {"name": "Trade Idea Funnel", "path": "/funnel"},
    {"name": "Trade Expression Optimizer", "path": "/trade-expression"},
    {"name": "QuantLib Pricer", "path": "/quantlib"},
    {"name": "Scenario Planner", "path": "/scenario"},
    {"name": "Rates RV Scanner", "path": "/rates-rv"},
    {"name": "Monte Carlo", "path": "/monte-carlo"},
    {"name": "Backtest Engine", "path": "/backtest"},
    {"name": "Commodity Monitor", "path": "/commodity"},
    {"name": "Trading Agents", "path": "/tagents"},
    {"name": "AI Command Center", "path": "/ai-command"},
    {"name": "AI Reference Library", "path": "/ai-reference"},
    {"name": "Quantamental Workshop", "path": "/quantamental"},
    {"name": "LLM Workshop", "path": "/llm"},
    {"name": "Research RAG", "path": "/research-rag"},
    {"name": "Kronos Quantitative Lab", "path": "/kronos"},
    {"name": "Obsidian Research Notes", "path": "/obsidian"},
    {"name": "FX Carry Strategy", "path": "/fx-carry"},
    {"name": "DeMark Sequential", "path": "/demark"},
    {"name": "PDF to Markdown Parser", "path": "/pdf-parser"},
    {"name": "Portfolio Management", "path": "/portfolio"},
    {"name": "CTA Trend Strategy", "path": "/cta"},
    {"name": "Vol Lab", "path": "/vol-lab"},
    {"name": "LLM Profiles", "path": "/llm-profiles"},
    {"name": "Profitability Modelling", "path": "/modelling"},
    {"name": "Macro Alert Engine", "path": "/macro-alert"},
    {"name": "XVA & Counterparty Risk", "path": "/xva"},
    {"name": "System Audit Logs", "path": "/logs"}
]

async def run_audit():
    results = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={"width": 1440, "height": 900})
        
        await page.goto("http://127.0.0.1:8050/", wait_until="domcontentloaded", timeout=20000)
        await page.wait_for_selector("#page-content", timeout=15000)

        for tab in TABS:
            t_name = tab["name"]
            t_path = tab["path"]
            t0 = time.time()
            try:
                # Direct navigation ensures full dash url callback fires
                await page.goto(f"http://127.0.0.1:8050{t_path}", wait_until="domcontentloaded", timeout=15000)
                await page.wait_for_selector("#page-content", timeout=12000)
                await asyncio.sleep(1.0)
                
                content_text = await page.inner_text("#page-content")
                content_len = len(content_text.strip())
                has_render_error = "Error loading" in content_text or "404 - Page" in content_text or "layout missing" in content_text
                
                charts = await page.locator("#page-content .js-plotly-plot").count()
                tables = await page.locator("#page-content table, #page-content .dash-table-container").count()
                buttons = await page.locator("#page-content button").count()

                status = "FAIL" if has_render_error else "PASS"
                sample = content_text[:100].replace("\n", " ").encode("ascii", "replace").decode("ascii")
                results.append({
                    "tab": t_name, "path": t_path, "status": status,
                    "elapsed": round(time.time() - t0, 2), "charts": charts,
                    "tables": tables, "buttons": buttons, "sample": sample
                })
                print(f"[{status}] {t_name:32} ({t_path:20}) | {round(time.time() - t0, 2)}s | charts:{charts} tbls:{tables} btns:{buttons} | {sample[:40]}")
            except Exception as e:
                err_msg = str(e).encode("ascii", "replace").decode("ascii")
                results.append({"tab": t_name, "path": t_path, "status": "FAIL", "error": err_msg})
                print(f"[FAIL] {t_name:32} ({t_path:20}) | EXCEPTION: {err_msg[:60]}")

        await browser.close()
    
    with open("outputs/full_tab_inventory.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

asyncio.run(run_audit())