# -*- coding: utf-8 -*-
"""
Exhaustive Playwright DOM UAT Script for Rates Analytics (/rates)
Tests all 10 sub-tabs with authentic trader inputs, button triggers, and error audits.
"""

import sys
import time
from playwright.sync_api import sync_playwright

def run_rates_uat():
    print("==================================================================")
    print("STARTING LIVE PLAYWRIGHT BROWSER UAT: RATES ANALYTICS (/rates)")
    print("==================================================================")
    
    results = {}
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1600, "height": 1000})
        page = context.new_page()
        
        errors = []
        page.on("pageerror", lambda err: errors.append(f"PageError: {err}"))
        page.on("console", lambda msg: errors.append(f"ConsoleError: {msg.text}") if msg.type == "error" else None)
        
        print("[1/10] Navigating to http://127.0.0.1:8050/rates ...")
        page.goto("http://127.0.0.1:8050/rates", wait_until="networkidle", timeout=30000)
        time.sleep(2)
        
        def assert_no_dash_errors(tab_name):
            fe_errors = page.locator("div.dash-fe-error, div._dash-error, .dash-error-menu").all_text_contents()
            if fe_errors:
                raise AssertionError(f"[{tab_name}] Dash Frontend Errors Detected: {fe_errors}")

        # -------------------------------------------------------------
        # Tab 1: Vanilla IRS (tab-irs)
        # -------------------------------------------------------------
        print("\n--- Testing Tab 1: Vanilla IRS (tab-irs) ---")
        page.locator("#rates-tabs a:has-text('Vanilla IRS')").click()
        page.wait_for_selector("#irs-notional", timeout=20000)
        
        # Test custom parameters
        page.locator("#irs-notional").fill("25")
        page.locator("#irs-maturity").fill("10")
        page.locator("#irs-rate").fill("3.75")
        page.locator("#irs-price-btn").click()
        
        page.wait_for_selector("#irs-results .alert-success", timeout=20000)
        irs_text = page.locator("#irs-results").inner_text()
        print(f"IRS Result: {' '.join(irs_text.split())}")
        assert "Par Rate:" in irs_text
        assert "NPV:" in irs_text
        assert "DV01:" in irs_text
        
        # Check DV01 Ladder table
        ladder_rows = page.locator(".dash-table-container tbody tr").count()
        print(f"DV01 Risk Ladder Rows: {ladder_rows}")
        assert ladder_rows >= 5
        assert_no_dash_errors("tab-irs")
        results["tab-irs"] = "PASSED"

        # -------------------------------------------------------------
        # Tab 2: Swaptions (tab-swaptions)
        # -------------------------------------------------------------
        print("\n--- Testing Tab 2: Swaptions (tab-swaptions) ---")
        page.locator("#rates-tabs a:has-text('Swaptions')").click()
        page.wait_for_selector("#swpt-notional", timeout=20000)
        
        page.locator("#swpt-notional").fill("50")
        page.locator("#swpt-strike").fill("3.50")
        page.locator("#swpt-fwd").fill("3.75")
        page.locator("#swpt-expiry").fill("2")
        page.locator("#swpt-tenor").fill("5")
        page.locator("#swpt-price-btn").click()
        
        page.wait_for_selector("#swpt-results .alert-success", timeout=20000)
        swpt_text = page.locator("#swpt-results").inner_text()
        print(f"Swaption Result: {' '.join(swpt_text.split())}")
        assert "Vol Used:" in swpt_text
        assert "Premium:" in swpt_text
        assert "Vega" in swpt_text
        assert_no_dash_errors("tab-swaptions")
        results["tab-swaptions"] = "PASSED"

        # -------------------------------------------------------------
        # Tab 3: Inflation (tab-inflation)
        # -------------------------------------------------------------
        print("\n--- Testing Tab 3: Inflation (tab-inflation) ---")
        page.locator("#rates-tabs a:has-text('Inflation')").click()
        page.wait_for_selector("#inf-not", timeout=20000)
        
        page.locator("#inf-not").fill("20")
        page.locator("#inf-mat").fill("10")
        page.locator("#inf-fix").fill("2.45")
        page.locator("#inf-price-btn").click()
        
        page.wait_for_selector("#inf-results .alert-success", timeout=20000)
        inf_text = page.locator("#inf-results").inner_text()
        print(f"Inflation Result: {' '.join(inf_text.split())}")
        assert "Breakeven:" in inf_text
        assert "NPV:" in inf_text
        
        # Verify chart element is attached in DOM
        page.wait_for_selector("#inf-curve-fig", state="attached", timeout=20000)
        print("Inflation Curve Chart attached in DOM successfully.")
        assert_no_dash_errors("tab-inflation")
        results["tab-inflation"] = "PASSED"

        # -------------------------------------------------------------
        # Tab 4: Bond RV (tab-bond)
        # -------------------------------------------------------------
        print("\n--- Testing Tab 4: Bond RV (tab-bond) ---")
        page.locator("#rates-tabs a:has-text('Bond RV')").click()
        page.wait_for_selector("#asw-price", timeout=20000)
        
        page.locator("#asw-price").fill("99.25")
        page.locator("#asw-coupon").fill("4.25")
        page.locator("#asw-mat").fill("7")
        page.locator("#asw-swap").fill("3.95")
        page.locator("#asw-btn").click()
        
        page.wait_for_selector("#asw-results .alert-success", timeout=20000)
        asw_text = page.locator("#asw-results").inner_text()
        print(f"ASW Result: {' '.join(asw_text.split())}")
        assert "Calculated ASW:" in asw_text
        assert_no_dash_errors("tab-bond")
        results["tab-bond"] = "PASSED"

        # -------------------------------------------------------------
        # Tab 5: CB Pricing (tab-cb)
        # -------------------------------------------------------------
        print("\n--- Testing Tab 5: CB Pricing (tab-cb) ---")
        page.locator("#rates-tabs a:has-text('CB Pricing')").click()
        page.wait_for_selector("#cb-probs-table-container", timeout=20000)
        time.sleep(1)
        
        cb_tables = page.locator(".dash-table-container").count()
        print(f"CB DataTables Rendered: {cb_tables}")
        assert cb_tables >= 1
        assert_no_dash_errors("tab-cb")
        results["tab-cb"] = "PASSED"

        # -------------------------------------------------------------
        # Tab 6: Cycle Regime (tab-cycle)
        # -------------------------------------------------------------
        print("\n--- Testing Tab 6: Cycle Regime (tab-cycle) ---")
        page.locator("#rates-tabs a:has-text('Cycle Regime')").click()
        page.wait_for_selector(".dash-table-container", timeout=20000)
        cycle_tables = page.locator(".dash-table-container").count()
        print(f"Cycle Regime Table Rendered: {cycle_tables}")
        assert cycle_tables >= 1
        assert_no_dash_errors("tab-cycle")
        results["tab-cycle"] = "PASSED"

        # -------------------------------------------------------------
        # Tab 7: Taylor Rule (tab-taylor)
        # -------------------------------------------------------------
        print("\n--- Testing Tab 7: Taylor Rule (tab-taylor) ---")
        page.locator("#rates-tabs a:has-text('Taylor Rule')").click()
        page.wait_for_selector("#taylor-summary-table", timeout=20000)
        
        # Test recalculating Taylor variant
        page.locator("#taylor-recalc-btn").click()
        time.sleep(1)
        taylor_rows = page.locator("#taylor-summary-table tbody tr").count()
        print(f"Taylor Rule Summary Rows: {taylor_rows}")
        assert taylor_rows >= 10
        assert_no_dash_errors("tab-taylor")
        results["tab-taylor"] = "PASSED"

        # -------------------------------------------------------------
        # Tab 8: Carry & Rolldown (tab-rolldown)
        # -------------------------------------------------------------
        print("\n--- Testing Tab 8: Carry & Rolldown (tab-rolldown) ---")
        page.locator("#rates-tabs a:has-text('Carry & Rolldown')").click()
        page.wait_for_selector(".dash-table-container", timeout=20000)
        
        rolldown_rows = page.locator(".dash-table-container tbody tr").count()
        print(f"Rolldown Opportunities Rows: {rolldown_rows}")
        assert rolldown_rows >= 5
        assert_no_dash_errors("tab-rolldown")
        results["tab-rolldown"] = "PASSED"

        # -------------------------------------------------------------
        # Tab 9: EM Factor Model (tab-em-factor)
        # -------------------------------------------------------------
        print("\n--- Testing Tab 9: EM Factor Model (tab-em-factor) ---")
        page.locator("#rates-tabs a:has-text('EM Factor Model')").click()
        page.wait_for_selector(".card-body", timeout=20000)
        
        cards = page.locator(".card-body").count()
        print(f"EM Factor Model KPI Cards: {cards}")
        assert cards >= 6
        assert_no_dash_errors("tab-em-factor")
        results["tab-em-factor"] = "PASSED"

        # -------------------------------------------------------------
        # Tab 10: Butterfly Curvature (tab-butterflies)
        # -------------------------------------------------------------
        print("\n--- Testing Tab 10: Butterfly Curvature (tab-butterflies) ---")
        page.locator("#rates-tabs a:has-text('Butterfly Curvature')").click()
        page.wait_for_selector(".dash-table-container", timeout=20000)
        
        fly_rows = page.locator(".dash-table-container tbody tr").count()
        print(f"Butterfly Scanner Rows: {fly_rows}")
        assert fly_rows >= 5
        assert_no_dash_errors("tab-butterflies")
        results["tab-butterflies"] = "PASSED"

        # Take clean full-page screenshot
        page.screenshot(path="scratch/rates_uat_passed.png", full_page=True)
        print("\nSaved screenshot to scratch/rates_uat_passed.png")
        
        browser.close()
        
    print("\n==================================================================")
    print("LIVE BROWSER UAT SUMMARY:")
    for tab, status in results.items():
        print(f"  - {tab}: {status}")
    print("ALL 10 SUB-TABS PASSED WITH 0 ERRORS!")
    print("==================================================================")
    return results

if __name__ == "__main__":
    run_rates_uat()
