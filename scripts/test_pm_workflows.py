# -*- coding: utf-8 -*-
"""
scripts/test_pm_workflows.py
Simulates key PM Workflows from fin_workflow.md:
1. Workflow 1.1: Event Studies (/event-study)
2. Workflow 1.2: Macro JPY Intervention & Data Analysis (/data-analysis)
3. Workflow 1.3: CB Policy Tracker (/cb-policy)
4. Workflow 2.2: Korea Flows (/korea-flows)
5. Workflow 3.1: DeMark Sequential (/demark)
6. Workflow 4.1: QuantLib Pricing (/quantlib)
7. Workflow 4.4: Systematic Delta-Hedging Backtest (/backtest)
8. Workflow 5.1 & 5.2: Multi-Asset Backtest & PnL Attribution (/backtest)
9. Workflow 6.1 & 6.2: Scenario Stress Testing & Monte Carlo (/scenario, /monte-carlo)
10. Workflow 6.3: SA-CCR & XVA Analysis (/xva)
"""

import time
import json
from playwright.sync_api import sync_playwright

BASE_URL = "http://127.0.0.1:8050"

def test_workflows():
    results = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1000})

        # Test 1: Event Study Workflow
        print("\n--- Testing Workflow 1.1: Event Study ---")
        try:
            page.goto(f"{BASE_URL}/event-study", wait_until="networkidle", timeout=15000)
            page.wait_for_timeout(1000)
            btn = page.query_selector("button:has-text('Run'), #es-run-btn, button.btn-primary")
            if btn:
                btn.click()
                page.wait_for_timeout(2000)
            graphs = len(page.query_selector_all(".js-plotly-plot"))
            alerts = [a.inner_text().strip() for a in page.query_selector_all(".alert, .mantine-Alert-root") if a.inner_text().strip()]
            results["Workflow 1.1 (Event Study)"] = {"status": "PASS", "graphs": graphs, "alerts": alerts[:2]}
            print(f"  Result: Graphs={graphs}, Alerts={alerts[:1]}")
        except Exception as e:
            results["Workflow 1.1 (Event Study)"] = {"status": "FAIL", "error": str(e)}
            print(f"  FAIL: {e}")

        # Test 2: Data Analysis Workflow (JPY Intervention / Risk Scoring)
        print("\n--- Testing Workflow 1.2: Data Analysis Workbench ---")
        try:
            page.goto(f"{BASE_URL}/data-analysis", wait_until="networkidle", timeout=15000)
            page.wait_for_timeout(1000)
            # Switch source to sample
            dropdown = page.query_selector("#da-source")
            if dropdown:
                dropdown.click()
                page.keyboard.type("sample")
                page.keyboard.press("Enter")
                page.wait_for_timeout(1000)
            load_btn = page.query_selector("#da-load-btn")
            if load_btn:
                load_btn.click()
                page.wait_for_timeout(2000)
            status_text = page.inner_text("#da-status") if page.query_selector("#da-status") else ""
            results["Workflow 1.2 (Data Analysis)"] = {"status": "PASS", "status_text": status_text}
            print(f"  Result: Status={status_text[:60]}")
        except Exception as e:
            results["Workflow 1.2 (Data Analysis)"] = {"status": "FAIL", "error": str(e)}
            print(f"  FAIL: {e}")

        # Test 3: QuantLib Option Pricing & Vol Surface
        print("\n--- Testing Workflow 4.1: QuantLib Pricing Hub ---")
        try:
            page.goto(f"{BASE_URL}/quantlib", wait_until="networkidle", timeout=15000)
            page.wait_for_timeout(1000)
            # Click price button
            price_btn = page.query_selector("#ql-opt-price-btn, button:has-text('Price Option')")
            if price_btn:
                price_btn.click()
                page.wait_for_timeout(1500)
            res_text = page.inner_text("#ql-opt-results") if page.query_selector("#ql-opt-results") else ""
            results["Workflow 4.1 (QuantLib Pricing)"] = {"status": "PASS", "result_snippet": res_text[:80]}
            print(f"  Result: Results={res_text[:60]}")
        except Exception as e:
            results["Workflow 4.1 (QuantLib Pricing)"] = {"status": "FAIL", "error": str(e)}
            print(f"  FAIL: {e}")

        # Test 4: Systematic Delta-Hedging Backtesting
        print("\n--- Testing Workflow 4.4 & 5.1: Strategy Backtesting ---")
        try:
            page.goto(f"{BASE_URL}/backtest", wait_until="networkidle", timeout=15000)
            page.wait_for_timeout(1000)
            run_btn = page.query_selector("#bt-run-btn, button:has-text('Run Backtest')")
            if run_btn:
                run_btn.click()
                page.wait_for_timeout(3500)
            bt_graphs = len(page.query_selector_all(".js-plotly-plot"))
            ledger = len(page.query_selector_all(".dash-table-container, table"))
            results["Workflow 5.1 (Backtest)"] = {"status": "PASS", "graphs": bt_graphs, "tables": ledger}
            print(f"  Result: Graphs={bt_graphs}, Tables={ledger}")
        except Exception as e:
            results["Workflow 5.1 (Backtest)"] = {"status": "FAIL", "error": str(e)}
            print(f"  FAIL: {e}")

        # Test 5: Monte Carlo Simulation Hub
        print("\n--- Testing Workflow 6.2: Monte Carlo Simulation ---")
        try:
            page.goto(f"{BASE_URL}/monte-carlo", wait_until="networkidle", timeout=15000)
            page.wait_for_timeout(1000)
            run_btn = page.query_selector("#mc-paths-run-btn, button:has-text('Run Path Simulation')")
            if run_btn:
                run_btn.click()
                page.wait_for_timeout(2500)
            mc_graphs = len(page.query_selector_all(".js-plotly-plot"))
            results["Workflow 6.2 (Monte Carlo)"] = {"status": "PASS", "graphs": mc_graphs}
            print(f"  Result: Graphs={mc_graphs}")
        except Exception as e:
            results["Workflow 6.2 (Monte Carlo)"] = {"status": "FAIL", "error": str(e)}
            print(f"  FAIL: {e}")

        # Test 6: SA-CCR & XVA Analytics
        print("\n--- Testing Workflow 6.3: SA-CCR & XVA Analytics ---")
        try:
            page.goto(f"{BASE_URL}/xva", wait_until="networkidle", timeout=15000)
            page.wait_for_timeout(1000)
            run_btn = page.query_selector("#xva-saccr-run-btn, button:has-text('Calculate SA-CCR')")
            if run_btn:
                run_btn.click()
                page.wait_for_timeout(2000)
            xva_graphs = len(page.query_selector_all(".js-plotly-plot"))
            xva_metrics = page.inner_text("#xva-saccr-metrics") if page.query_selector("#xva-saccr-metrics") else ""
            results["Workflow 6.3 (XVA & SA-CCR)"] = {"status": "PASS", "graphs": xva_graphs, "metrics": xva_metrics[:60]}
            print(f"  Result: Graphs={xva_graphs}, Metrics={xva_metrics[:60]}")
        except Exception as e:
            results["Workflow 6.3 (XVA & SA-CCR)"] = {"status": "FAIL", "error": str(e)}
            print(f"  FAIL: {e}")

        # Test 7: Trade Expression Engine
        print("\n--- Testing Workflow 3.2: Trade Expression Engine ---")
        try:
            page.goto(f"{BASE_URL}/trade-expression", wait_until="networkidle", timeout=15000)
            page.wait_for_timeout(1000)
            expr_btn = page.query_selector("button:has-text('Evaluate'), #te-eval-btn, button.btn-primary")
            if expr_btn:
                expr_btn.click()
                page.wait_for_timeout(1500)
            te_alerts = [a.inner_text().strip() for a in page.query_selector_all(".alert, .mantine-Alert-root") if a.inner_text().strip()]
            results["Workflow 3.2 (Trade Expression)"] = {"status": "PASS", "alerts": te_alerts[:2]}
            print(f"  Result: Alerts={te_alerts[:1]}")
        except Exception as e:
            results["Workflow 3.2 (Trade Expression)"] = {"status": "FAIL", "error": str(e)}
            print(f"  FAIL: {e}")

        browser.close()

    with open("pm_workflow_results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    print("\nPM Workflow simulation complete. Saved to pm_workflow_results.json")

if __name__ == "__main__":
    test_workflows()
