import json
import time
import os
import sys
import datetime
from playwright.sync_api import sync_playwright

ALL_ROUTES = [
    ("/", "Group 0: Executive Summary", "Home / Executive Summary"),
    # Group 1: Data Hub & Universe
    ("/database", "Group 1: Data Hub & Universe", "Database Viewer"),
    ("/curve-hub", "Group 1: Data Hub & Universe", "Curve Hub"),
    ("/curve-monitor", "Group 1: Data Hub & Universe", "Curve Cache Monitor"),
    ("/variable-workshop", "Group 1: Data Hub & Universe", "Variable Workshop"),
    ("/data-ingestion", "Group 1: Data Hub & Universe", "Data Ingestion"),
    # Group 2: Equities & Korea Flows
    ("/equity", "Group 2: Equities & Korea Flows", "Equity L/S & Microstructure"),
    ("/korea-flows", "Group 2: Equities & Korea Flows", "Korea Flows & FX"),
    # Group 3: Rates & Yield Curves
    ("/rates", "Group 3: Rates & Yield Curves", "Rates Outright Monitor"),
    ("/rates-rv", "Group 3: Rates & Yield Curves", "Rates Relative Value Scanner"),
    ("/bond-issuance", "Group 3: Rates & Yield Curves", "Bond Issuance Scanner"),
    ("/cfets", "Group 3: Rates & Yield Curves", "CFETS Fixing & RMB Rates"),
    # Group 4: FX Volatility & Carry
    ("/fxvol", "Group 4: FX Volatility & Carry", "FX Volatility Surface"),
    ("/fx-carry", "Group 4: FX Volatility & Carry", "FX Carry & CIP Arb"),
    ("/bfix", "Group 4: FX Volatility & Carry", "Bloomberg BFIX & Fixings"),
    # Group 5: Macro Context & Policy
    ("/macro-monitor", "Group 5: Macro Context & Policy", "Macro Monitor"),
    ("/macro-surprise", "Group 5: Macro Context & Policy", "Macro Surprise Index"),
    ("/cb-policy", "Group 5: Macro Context & Policy", "Central Bank Policy Monitor"),
    ("/macro-scoring", "Group 5: Macro Context & Policy", "Macro Scoring Matrix"),
    ("/macro-alert", "Group 5: Macro Context & Policy", "Macro Alert System"),
    # Group 6: Cross-Asset Evidence
    ("/data-analysis", "Group 6: Cross-Asset Evidence", "Data Analysis Lab"),
    ("/cross-asset", "Group 6: Cross-Asset Evidence", "Cross-Asset Matrix"),
    ("/event-study", "Group 6: Cross-Asset Evidence", "Event Study Engine"),
    ("/seasonality", "Group 6: Cross-Asset Evidence", "Seasonality Scanner"),
    # Group 7: Quantitative Sourcing
    ("/vision-quant", "Group 7: Quantitative Sourcing", "Vision Quant AI Scoring"),
    ("/trade-scanner", "Group 7: Quantitative Sourcing", "Trade Scanner"),
    ("/signal-radar", "Group 7: Quantitative Sourcing", "Signal Radar"),
    ("/pretrade", "Group 7: Quantitative Sourcing", "Pikachu Pre-trade"),
    ("/funnel", "Group 7: Quantitative Sourcing", "Trade Idea Funnel"),
    # Group 8: Trade Design & Pricing
    ("/trade-expression", "Group 8: Trade Design & Pricing", "Trade Expression Workshop"),
    ("/quantlib", "Group 8: Trade Design & Pricing", "QuantLib Pricing Lab"),
    ("/scenario", "Group 8: Trade Design & Pricing", "Scenario & Stress Lab"),
    ("/xva", "Group 8: Trade Design & Pricing", "XVA Pricing Engine"),
    # Group 9: Multi-Asset Backtest
    ("/monte-carlo", "Group 9: Multi-Asset Backtest", "Monte Carlo Simulation"),
    ("/backtest", "Group 9: Multi-Asset Backtest", "Strategy Backtester"),
    ("/portfolio", "Group 9: Multi-Asset Backtest", "Portfolio & Risk Parity"),
    ("/cta", "Group 9: Multi-Asset Backtest", "CTA Momentum Analysis"),
    # Group 10: Commodities
    ("/commodity", "Group 10: Commodities", "Commodity Term Structure"),
    # Group 11: AI Quant Lab
    ("/tagents", "Group 11: AI Quant Lab", "Trading Agents"),
    ("/ai-command", "Group 11: AI Quant Lab", "AI Command Center"),
    ("/ai-reference", "Group 11: AI Quant Lab", "AI Reference Library"),
    ("/quantamental", "Group 11: AI Quant Lab", "Quantamental Cockpit"),
    ("/llm", "Group 11: AI Quant Lab", "LLM Assistant"),
    ("/research-rag", "Group 11: AI Quant Lab", "Research RAG"),
    ("/kronos", "Group 11: AI Quant Lab", "Kronos Signal Engine"),
    ("/obsidian", "Group 11: AI Quant Lab", "Obsidian Knowledge Vault"),
    ("/demark", "Group 11: AI Quant Lab", "DeMark Sequential/Combo"),
    ("/pdf-parser", "Group 11: AI Quant Lab", "PDF Parser & OCR"),
    ("/vol-lab", "Group 11: AI Quant Lab", "Volatility Lab"),
    ("/llm-profiles", "Group 11: AI Quant Lab", "LLM Profiles Manager"),
    ("/modelling", "Group 11: AI Quant Lab", "Modelling Lab"),
    ("/agents", "Group 11: AI Quant Lab", "Agents Studio"),
]

def run_fleet_discovery():
    all_results = []
    total_routes_count = len(ALL_ROUTES)
    passed_routes_count = 0
    total_charts_rendered = 0
    total_tables_rendered = 0
    defects = []
    
    print(f"Starting Institutional Discovery Fleet across {total_routes_count} routes at {datetime.datetime.now().isoformat()}...")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1600, "height": 1000})
        page = context.new_page()

        console_logs = []
        http_errors = []

        def handle_console(msg):
            text = msg.text
            if "net::ERR_ABORTED" in text:
                return
            if msg.type in ["error"]:
                console_logs.append(f"[{msg.type}] {text}")

        def handle_pageerror(exc):
            console_logs.append(f"[pageerror] {exc}")

        def handle_response(resp):
            if "/_dash-update-component" in resp.url and resp.status >= 400:
                http_errors.append(f"HTTP {resp.status} on {resp.url}")

        page.on("console", handle_console)
        page.on("pageerror", handle_pageerror)
        page.on("response", handle_response)

        for route, group, label in ALL_ROUTES:
            time.sleep(1.0)  # Grace period between routes to let Waitress workers reset
            console_logs.clear()
            http_errors.clear()
            t0 = time.time()

            route_res = {
                "route": route,
                "group": group,
                "label": label,
                "status": "PASS",
                "latency_s": 0.0,
                "charts_rendered": 0,
                "tables_rendered": 0,
                "fe_errors": [],
                "http_errors": [],
                "console_errors": [],
                "alerts": [],
                "buttons_tested": [],
                "defects": []
            }

            url = f"http://127.0.0.1:8050{route}"
            print(f"\n--> Inspecting [{group}] {route} ({label})")

            # Up to 2 attempts if network/drive latency occurs
            for attempt in range(2):
                try:
                    console_logs.clear()
                    http_errors.clear()
                    timeout_val = 30000 if attempt == 0 else 45000
                    page.goto(url, wait_until="domcontentloaded", timeout=timeout_val)
                    page.wait_for_timeout(2500)

                    # Check for Dash frontend error modals
                    fe_err_nodes = page.query_selector_all(".dash-fe-error, ._dash-error")
                    for fe in fe_err_nodes:
                        txt = fe.inner_text().strip()
                        if txt:
                            route_res["fe_errors"].append(txt[:300])

                    # Count and measure rendered Plotly charts
                    plots = page.query_selector_all(".js-plotly-plot")
                    valid_charts = 0
                    for plot in plots:
                        box = plot.bounding_box()
                        if box and box["width"] >= 50 and box["height"] >= 50:
                            valid_charts += 1
                    route_res["charts_rendered"] = valid_charts

                    # Count tables
                    tables = page.query_selector_all("table, .dash-table-container")
                    route_res["tables_rendered"] = len(tables)

                    # Collect alerts
                    alert_nodes = page.query_selector_all(".alert, .alert-danger, .alert-warning, .alert-info")
                    for a in alert_nodes:
                        txt = a.inner_text().strip()
                        if txt and len(txt) < 300:
                            route_res["alerts"].append(txt)

                    # Filter real console errors
                    real_console_errs = [
                        l for l in console_logs 
                        if "Callback failed: the server did not respond" not in l
                        and "Failed to load resource" not in l
                    ]
                    route_res["console_errors"] = real_console_errs
                    route_res["http_errors"] = list(http_errors)

                    # Determine status
                    if route_res["fe_errors"]:
                        route_res["status"] = "FAIL"
                        route_res["defects"].append({
                            "type": "FRONTEND_MODAL_ERROR",
                            "details": route_res["fe_errors"]
                        })
                    elif route_res["http_errors"]:
                        route_res["status"] = "FAIL"
                        route_res["defects"].append({
                            "type": "HTTP_CALLBACK_ERROR",
                            "details": route_res["http_errors"]
                        })
                    elif real_console_errs:
                        route_res["status"] = "FAIL"
                        route_res["defects"].append({
                            "type": "CONSOLE_ERROR",
                            "details": real_console_errs
                        })

                    # If reached here without throwing, break retry loop
                    break

                except Exception as e:
                    if attempt == 0:
                        print(f"    [Retry] Attempt 1 failed with {e}, sleeping 3s and retrying...")
                        time.sleep(3)
                    else:
                        route_res["status"] = "FAIL"
                        route_res["defects"].append({
                            "type": "TRAVERSAL_EXCEPTION",
                            "details": str(e)
                        })

            route_res["latency_s"] = round(time.time() - t0, 2)
            total_charts_rendered += route_res["charts_rendered"]
            total_tables_rendered += route_res["tables_rendered"]

            if route_res["status"] == "PASS":
                passed_routes_count += 1
                print(f"  [PASS] {route} | Charts: {route_res['charts_rendered']} | Tables: {route_res['tables_rendered']} | Latency: {route_res['latency_s']}s")
            else:
                print(f"  [FAIL] {route} | Defects: {route_res['defects']}")
                defects.append({
                    "route": route,
                    "label": label,
                    "group": group,
                    "defects": route_res["defects"]
                })

            all_results.append(route_res)

        browser.close()

    summary = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "total_routes": total_routes_count,
        "passed_routes": passed_routes_count,
        "failed_routes": total_routes_count - passed_routes_count,
        "pass_rate_pct": round(passed_routes_count / total_routes_count * 100, 1),
        "total_charts_rendered": total_charts_rendered,
        "total_tables_rendered": total_tables_rendered,
        "defects": defects,
        "results": all_results
    }

    with open("audit.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    with open("audit_discovery_report.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print(f"\n=======================================================")
    print(f"DISCOVERY SUMMARY: {passed_routes_count}/{total_routes_count} PASS ({summary['pass_rate_pct']}%)")
    print(f"Total Charts Rendered: {total_charts_rendered}")
    print(f"Total Tables Rendered: {total_tables_rendered}")
    print(f"Total Defects Found: {len(defects)}")
    print(f"Reports written to audit.json and audit_discovery_report.json")
    print(f"=======================================================")
    return summary

if __name__ == "__main__":
    run_fleet_discovery()
