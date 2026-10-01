import asyncio
import json
import time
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
        context = await browser.new_context(viewport={"width": 1600, "height": 1000})
        page = await context.new_page()

        console_errors = []
        page.on("console", lambda msg: console_errors.append(f"[{msg.type}] {msg.text}") if msg.type == "error" else None)
        page.on("pageerror", lambda exc: console_errors.append(f"[pageerror] {exc}"))

        for tab in TABS:
            t_name = tab["name"]
            t_path = tab["path"]
            url = f"http://127.0.0.1:8050{t_path}"
            console_errors.clear()
            t0 = time.time()
            try:
                resp = await page.goto(url, wait_until="domcontentloaded", timeout=12000)
                await page.wait_for_selector("#page-content", timeout=8000)
                # Allow 1.5s for Dash callbacks to settle
                await asyncio.sleep(1.5)
                
                content_text = await page.inner_text("#page-content")
                content_len = len(content_text.strip())
                
                # Check for explicit error strings in page
                has_render_error = "Error loading" in content_text or "404 - Page" in content_text or "Error:" in content_text[:80]
                
                # Check buttons, inputs, tables
                buttons = await page.locator("#page-content button").count()
                inputs = await page.locator("#page-content input").count()
                tables = await page.locator("#page-content table, #page-content .dash-table-container").count()
                charts = await page.locator("#page-content .js-plotly-plot").count()
                
                status = "FAIL" if has_render_error else "PASS"
                notes = []
                if has_render_error:
                    notes.append(content_text[:160].replace("\n", " "))
                if console_errors:
                    notes.append(f"Console errors: {len(console_errors)}")

                results.append({
                    "tab": t_name,
                    "path": t_path,
                    "status": status,
                    "elapsed_sec": round(time.time() - t0, 2),
                    "content_length": content_len,
                    "buttons": buttons,
                    "inputs": inputs,
                    "tables": tables,
                    "charts": charts,
                    "notes": " | ".join(notes) if notes else "Rendered cleanly"
                })
                print(f"[{status}] {t_name} ({t_path}) - {round(time.time() - t0, 2)}s, chars: {content_len}, charts: {charts}, tables: {tables}")
            except Exception as e:
                results.append({
                    "tab": t_name,
                    "path": t_path,
                    "status": "FAIL",
                    "elapsed_sec": round(time.time() - t0, 2),
                    "notes": f"Exception: {str(e)[:150]}"
                })
                print(f"[FAIL] {t_name} ({t_path}) - Exception: {e}")

        await browser.close()
        
    with open("outputs/uat_crawl_results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

asyncio.run(run_audit())