import sys
import time
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

routes = [
    ("/database", "Database Viewer", "Group_1_Data_Hub"),
    ("/curve-hub", "Curve Hub", "Group_1_Data_Hub"),
    ("/curve-monitor", "Curve Cache Monitor", "Group_1_Data_Hub"),
    ("/variable-workshop", "Variable & Universe Workshop", "Group_1_Data_Hub"),
    ("/data-ingestion", "Data Ingestion Pipeline", "Group_1_Data_Hub"),
    ("/equity", "Equities Monitor", "Group_2_Equities_Market_Flows"),
    ("/korea-flows", "Korea Market Flows", "Group_2_Equities_Market_Flows"),
    ("/rates", "Rates Analytics", "Group_3_Rates_Yield_Curves"),
    ("/rates-rv", "RiskV Pre-Trade Analytics", "Group_3_Rates_Yield_Curves"),
    ("/fxvol", "FX Volatility", "Group_4_FX_Volatility_Carry"),
    ("/cfets", "CFETS Model", "Group_4_FX_Volatility_Carry"),
    ("/bfix", "BFIX Prediction", "Group_4_FX_Volatility_Carry"),
    ("/fx-carry", "FX Carry Model", "Group_4_FX_Volatility_Carry"),
    ("/vol-lab", "Vol Lab", "Group_4_FX_Volatility_Carry"),
    ("/macro-monitor", "Macro Monitor Board", "Group_5_Macro_Context_Policy"),
    ("/macro-surprise", "Macro Surprise", "Group_5_Macro_Context_Policy"),
    ("/cb-policy", "CB Policy Tracker", "Group_5_Macro_Context_Policy"),
    ("/macro-scoring", "9-Angle Macro Scoring", "Group_5_Macro_Context_Policy"),
    ("/macro-alert", "Macro Alert & Briefing", "Group_5_Macro_Context_Policy"),
    ("/data-analysis", "Data Analysis Workspace", "Group_6_Market_Evidence_CrossAsset"),
    ("/cross-asset", "Cross-Asset Correlation", "Group_6_Market_Evidence_CrossAsset"),
    ("/event-study", "Event Study Analyzer", "Group_6_Market_Evidence_CrossAsset"),
    ("/bond-issuance", "Bond Issuance Monitor", "Group_6_Market_Evidence_CrossAsset"),
    ("/seasonality", "Seasonality Scanner", "Group_6_Market_Evidence_CrossAsset"),
    ("/vision-quant", "Vision Quant Scorer", "Group_6_Market_Evidence_CrossAsset"),
    ("/trade-scanner", "FX Trade Scanner", "Group_7_Idea_Sourcing_Signal_Funnel"),
    ("/signal-radar", "Signal Radar", "Group_7_Idea_Sourcing_Signal_Funnel"),
    ("/pretrade", "Event Playbook", "Group_7_Idea_Sourcing_Signal_Funnel"),
    ("/demark", "DeMark Indicators", "Group_7_Idea_Sourcing_Signal_Funnel"),
    ("/funnel", "Trade Idea Funnel", "Group_8_Trade_Design_Pricing_Risk"),
    ("/trade-expression", "Trade Expression Optimizer", "Group_8_Trade_Design_Pricing_Risk"),
    ("/quantlib", "QuantLib Pricer", "Group_8_Trade_Design_Pricing_Risk"),
    ("/scenario", "Scenario Planner", "Group_8_Trade_Design_Pricing_Risk"),
    ("/monte-carlo", "Monte Carlo Simulation", "Group_8_Trade_Design_Pricing_Risk"),
    ("/xva", "Counterparty Credit & XVA", "Group_8_Trade_Design_Pricing_Risk"),
    ("/backtest", "Strategy Backtester", "Group_9_Validation_Backtesting"),
    ("/portfolio", "Portfolio Manager", "Group_9_Validation_Backtesting"),
    ("/cta", "CTA Trend Analysis", "Group_9_Validation_Backtesting"),
    ("/commodity", "Commodity Monitor", "Group_10_Commodities_MultiAgent"),
    ("/tagents", "T-Agents (Quant Mind)", "Group_10_Commodities_MultiAgent"),
    ("/ai-command", "AI Command Center", "Group_11_AI_Quant_Research"),
    ("/llm-profiles", "LLM Profile Manager", "Group_11_AI_Quant_Research"),
    ("/llm", "LLM Macro Assistant", "Group_11_AI_Quant_Research"),
    ("/ai-reference", "Reference Library", "Group_11_AI_Quant_Research"),
    ("/quantamental", "Quantamental Engine", "Group_11_AI_Quant_Research"),
    ("/kronos", "Kronos AI Forecast", "Group_11_AI_Quant_Research"),
    ("/obsidian", "Obsidian News Vault", "Group_11_AI_Quant_Research"),
    ("/pdf-parser", "PDF Parser (Docling)", "Group_11_AI_Quant_Research"),
]

Path("outputs/ui_tests").mkdir(parents=True, exist_ok=True)
results = []

with sync_playwright() as p:
    browser = p.chromium.launch(
        executable_path=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        headless=True,
        args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-gpu"]
    )
    context = browser.new_context(viewport={"width": 1600, "height": 1000})
    page = context.new_page()
    page.set_default_navigation_timeout(20000)
    page.set_default_timeout(20000)

    console_errors = []
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    
    print("Navigating to Dash root...")
    page.goto("http://127.0.0.1:8050/", wait_until="domcontentloaded")
    try:
        page.wait_for_selector("#page-content", timeout=10000)
    except Exception:
        pass
        
    for route, name, group in routes:
        t0 = time.time()
        console_errors.clear()
        
        try:
            page.goto(f"http://127.0.0.1:8050{route}", wait_until="domcontentloaded", timeout=20000)
            time.sleep(1.2)
            
            # Interactive click attempt for action buttons
            buttons = page.locator("button:visible")
            b_count = buttons.count()
            if b_count > 0:
                for bi in range(min(b_count, 2)):
                    try:
                        btn = buttons.nth(bi)
                        txt = btn.inner_text().strip()
                        if any(k in txt.lower() for k in ["run", "price", "calc", "refresh", "scan", "load", "build"]):
                            btn.click(timeout=1000)
                            time.sleep(1.0)
                            break
                    except Exception:
                        pass
                        
            errors = page.locator("._dash-error, .dash-fe-error, .dash-error-menu").count()
            alerts = page.locator(".alert-danger").count()
            graphs = page.locator(".js-plotly-plot").count()
            tables = page.locator(".dash-table-container, table").count()
            cards = page.locator(".card, .mantine-Card-root").count()
            
            # Check 404
            is_404 = "404 - Page not found" in page.content()
            total_errs = errors + (1 if is_404 else 0)
            status = "PASS" if total_errs == 0 else "FAIL"
            
        except Exception as e:
            status = "FAIL"
            total_errs = 1
            graphs = 0
            tables = 0
            cards = 0
            
        elapsed = time.time() - t0
        print(f"[{status}] {route:22s} | {group:32s} | Graphs: {graphs:2d} | Tables: {tables:2d} | Cards: {cards:2d} | Errors: {total_errs} | {elapsed:.2f}s")
        
        results.append({
            "route": route,
            "name": name,
            "group": group,
            "status": status,
            "errors": total_errs,
            "graphs": graphs,
            "tables": tables,
            "cards": cards,
            "elapsed_seconds": round(elapsed, 2),
            "console_errors": list(console_errors)
        })

    browser.close()

with open("outputs/ui_tests/deep_uat_results.json", "w", encoding="utf-8") as f:
    json.dump(results, f, indent=2)

passed = sum(1 for r in results if r["status"] == "PASS")
print(f"\n==================================================")
print(f"PHASE 1 SUMMARY: {passed}/{len(results)} Routes Passed ({(passed/len(results))*100:.1f}%)")
print(f"==================================================")
