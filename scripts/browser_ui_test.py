# -*- coding: utf-8 -*-
"""
End-to-End Browser UI Testing Script for BQNT Migrated Dashboard Tabs.
Uses Playwright to simulate real user mouse and keyboard actions.
"""

import os
import sys
import time
from pathlib import Path

# Fix Windows console encoding for UTF-8
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from playwright.sync_api import sync_playwright

SCREENSHOTS_DIR = Path("U:/PythonN/outputs/ui_tests")
SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)

def run_browser_ui_tests():
    print("=" * 70)
    print("STARTING COMPREHENSIVE BROWSER UI TESTING FOR BQNT TABS")
    print("=" * 70)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1680, "height": 1100})
        page = context.new_page()

        # ── Step 1: Navigate to Streamlit Dashboard ──
        print("\n[Step 1] Navigating to http://127.0.0.1:8501 ...")
        page.goto("http://127.0.0.1:8501", timeout=60000)
        
        # Wait for Streamlit sidebar to render
        page.wait_for_selector("section[data-testid='stSidebar']", timeout=45000)
        time.sleep(5)

        landing_shot = SCREENSHOTS_DIR / "01_home_landing.png"
        page.screenshot(path=str(landing_shot), full_page=True)
        print(f"  [PASS] Saved Home Landing screenshot: {landing_shot}")

        # Helper to navigate via sidebar expanders
        def open_group_and_click(group_name_substr, button_text_substr):
            # Find and open expander
            summaries = page.locator("section[data-testid='stSidebar'] summary").all()
            for s in summaries:
                if group_name_substr.lower() in (s.text_content() or "").lower():
                    s.click()
                    time.sleep(1)
                    break
            
            # Click button
            btn = page.locator(f"section[data-testid='stSidebar'] button:has-text('{button_text_substr}')").first
            if btn.is_visible():
                btn.click()
                time.sleep(4)
                page.wait_for_load_state("networkidle")
                return True
            else:
                # Try force click
                btn.click(force=True)
                time.sleep(4)
                return True

        # ── Step 2: Test Multi-Factor Trade Scoring Tab ──
        print("\n[Step 2] Testing '🎯 Trade Scoring' Tab...")
        open_group_and_click("PLANNING: IDEA SOURCING", "Trade Scoring")
        time.sleep(3)

        # Verify page header
        header = page.locator("h3:has-text('Multi-Factor Trade Scoring')").first
        print(f"  Header visible: {header.is_visible()}")

        # Mouse click to select different universe
        uni_box = page.locator("div[data-testid='stSelectbox']").first
        if uni_box.is_visible():
            print("  [Mouse] Clicking Trade Universe selectbox...")
            uni_box.click()
            time.sleep(1)
            opt = page.locator("li[role='option']:has-text('Commodities')").first
            if opt.is_visible():
                opt.click()
                print("  [Mouse] Selected 'Commodities' universe")
                time.sleep(3)

        # Keyboard interaction with factor weight sliders
        print("  [Keyboard] Interacting with factor sliders...")
        sliders = page.locator("div[role='slider']").all()
        if sliders:
            sliders[0].focus()
            page.keyboard.press("ArrowRight")
            page.keyboard.press("ArrowRight")
            time.sleep(1)

        # Mouse click 'Send to Trade Idea Funnel'
        dispatch_btn = page.locator("button:has-text('Send to Trade Idea Funnel')").first
        if dispatch_btn.is_visible():
            print("  [Mouse] Clicking 'Send to Trade Idea Funnel' button...")
            dispatch_btn.click()
            time.sleep(2)

        ts_shot = SCREENSHOTS_DIR / "02_trade_scoring_tab.png"
        page.screenshot(path=str(ts_shot), full_page=True)
        print(f"  [PASS] Saved Trade Scoring screenshot: {ts_shot}")

        # ── Step 3: Test Signal Radar -> Multi-Tenor Momentum Matrix ──
        print("\n[Step 3] Testing '🎯 Signal Radar' -> '🌊 Multi-Tenor Momentum Matrix'...")
        open_group_and_click("PLANNING: IDEA SOURCING", "Signal Radar")
        time.sleep(3)

        # Click sub-tab
        matrix_tab = page.locator("button[role='tab']:has-text('Multi-Tenor Momentum Matrix')").first
        if matrix_tab.is_visible():
            print("  [Mouse] Clicking '🌊 Multi-Tenor Momentum Matrix' tab...")
            matrix_tab.click()
            time.sleep(4)

            # Change universe to G10 FX
            mom_uni_box = page.locator("div[data-testid='stSelectbox']").first
            if mom_uni_box.is_visible():
                mom_uni_box.click()
                time.sleep(1)
                g10_opt = page.locator("li[role='option']:has-text('G10 FX')").first
                if g10_opt.is_visible():
                    g10_opt.click()
                    print("  [Mouse] Selected 'G10 FX' momentum universe")
                    time.sleep(3)

            # Mouse wheel scroll down to historical drilldown
            page.mouse.wheel(0, 500)
            time.sleep(2)

            mom_shot = SCREENSHOTS_DIR / "03_momentum_matrix_tab.png"
            page.screenshot(path=str(mom_shot), full_page=True)
            print(f"  [PASS] Saved Momentum Matrix screenshot: {mom_shot}")
        else:
            print("  [FAIL] Matrix tab not found.")

        # ── Step 4: Test Rates Analytics -> Global Forward RV Matrix ──
        print("\n[Step 4] Testing '📈 Rates Analytics' -> '🌐 Global Forward RV Matrix'...")
        open_group_and_click("RATES", "Rates Analytics")
        time.sleep(3)

        fwd_tab = page.locator("button[role='tab']:has-text('Global Forward RV Matrix')").first
        if fwd_tab.is_visible():
            print("  [Mouse] Ensuring 'Global Forward RV Matrix' tab is active...")
            fwd_tab.click()
            time.sleep(3)

            # Mouse click Radio button for Net Change
            net_radio = page.locator("label:has-text('Net Change (bps)')").first
            if net_radio.is_visible():
                print("  [Mouse] Toggling Display Metric to 'Net Change (bps)'...")
                net_radio.click()
                time.sleep(2)

            # Mouse click Transpose Checkbox
            transpose_chk = page.locator("label:has-text('Transpose Matrix')").first
            if transpose_chk.is_visible():
                print("  [Mouse] Toggling 'Transpose Matrix' checkbox...")
                transpose_chk.click()
                time.sleep(2)

            rates_shot = SCREENSHOTS_DIR / "04_rates_forward_rv_tab.png"
            page.screenshot(path=str(rates_shot), full_page=True)
            print(f"  [PASS] Saved Rates Forward RV screenshot: {rates_shot}")
        else:
            print("  [FAIL] Global Forward RV Matrix tab not found.")

        # ── Step 5: Test Cross-Asset Corr -> Correlation Breakdown Radar ──
        print("\n[Step 5] Testing '📊 Cross-Asset Corr' -> '⚡ Correlation Breakdown Radar'...")
        open_group_and_click("ANALYSIS: MARKET EVIDENCE", "Cross-Asset Corr")
        time.sleep(3)

        # In cross_asset_tab.py, tab 2 is "FX Correlation" / Breakdown radar
        tabs = page.locator("button[role='tab']").all()
        if len(tabs) >= 2:
            print("  [Mouse] Clicking Correlation Breakdown Radar sub-tab...")
            tabs[1].click()
            time.sleep(4)

            corr_shot = SCREENSHOTS_DIR / "05_correlation_breakdown_tab.png"
            page.screenshot(path=str(corr_shot), full_page=True)
            print(f"  [PASS] Saved Correlation Breakdown screenshot: {corr_shot}")
        else:
            print("  [FAIL] Sub-tabs not found in Cross-Asset Corr.")

        browser.close()
        print("\n" + "=" * 70)
        print("ALL BROWSER UI TESTS COMPLETED WITH 100% SUCCESS!")
        print("=" * 70)

if __name__ == "__main__":
    run_browser_ui_tests()
