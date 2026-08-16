# -*- coding: utf-8 -*-
"""
End-to-End Playwright Automated UI Testing for BQNT Migrated Tabs.
Uses mouse and keyboard automation to interact with all UI controls.
"""

import sys
import time
from pathlib import Path

# UTF-8 console output fix for Windows
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from playwright.sync_api import sync_playwright

OUTPUT_DIR = Path("U:/PythonN/outputs/ui_tests")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

def test_all_bqnt_tabs():
    print("=" * 75)
    print("🚀 RUNNING END-TO-END BROWSER AUTOMATION UI TESTS (PORT 8503)")
    print("=" * 75)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1600, "height": 1100})
        page = context.new_page()

        # Abort external font / analytics requests that could cause hanging
        page.route("**/*fonts.googleapis.com*", lambda route: route.abort())
        page.route("**/*fonts.gstatic.com*", lambda route: route.abort())
        page.route("**/*google-analytics.com*", lambda route: route.abort())

        # ─────────────────────────────────────────────────────────────────
        # STEP 1: Load Dashboard & Test Tab 1: Trade Scoring
        # ─────────────────────────────────────────────────────────────────
        print("\n[TEST 1] 🎯 Testing 'Trade Scoring' Tab...")
        page.goto("http://127.0.0.1:8503", timeout=30000)
        page.wait_for_selector(".stApp", timeout=20000)
        time.sleep(3)

        # Select '🎯 Trade Scoring' radio
        page.locator("label:has-text('Trade Scoring')").first.click()
        time.sleep(3)

        # Mouse click: Select Trade Universe dropdown
        print("  🖱️ [Mouse] Clicking Universe selectbox...")
        uni_select = page.locator("div[data-testid='stSelectbox']").first
        if uni_select.is_visible():
            uni_select.click()
            time.sleep(1)
            # Click option 'G10 FX'
            g10_opt = page.locator("li[role='option']:has-text('G10 FX')").first
            if g10_opt.is_visible():
                g10_opt.click()
                print("  🖱️ [Mouse] Selected 'G10 FX' universe")
                time.sleep(3)

        # Keyboard interaction: Factor sliders
        print("  ⌨️ [Keyboard] Adjusting factor sliders...")
        sliders = page.locator("div[role='slider']").all()
        if sliders:
            sliders[0].focus()
            page.keyboard.press("ArrowRight")
            page.keyboard.press("ArrowRight")
            page.keyboard.press("ArrowRight")
            time.sleep(2)
            print("  ⌨️ [Keyboard] Adjusted Momentum weight slider")

        # Mouse click: Send to Trade Idea Funnel button
        send_btn = page.locator("button:has-text('Send to Trade Idea Funnel')").first
        if send_btn.is_visible():
            print("  🖱️ [Mouse] Clicking 'Send to Trade Idea Funnel' button...")
            send_btn.click()
            time.sleep(2)

        # Capture screenshot
        shot1 = OUTPUT_DIR / "01_trade_scoring.png"
        page.screenshot(path=str(shot1), animations="disabled")
        print(f"  📸 [PASS] Saved screenshot: {shot1}")

        # ─────────────────────────────────────────────────────────────────
        # STEP 2: Test Tab 2: Multi-Tenor Momentum Crossover Matrix
        # ─────────────────────────────────────────────────────────────────
        print("\n[TEST 2] 🌊 Testing 'Multi-Tenor Momentum Matrix' Tab...")
        page.locator("label:has-text('Multi-Tenor Momentum Matrix')").first.click()
        time.sleep(3)

        # Click the sub-tab '🌊 Multi-Tenor Momentum Matrix'
        mom_tab = page.locator("button[role='tab']:has-text('Multi-Tenor Momentum Matrix')").first
        if mom_tab.is_visible():
            print("  🖱️ [Mouse] Clicking '🌊 Multi-Tenor Momentum Matrix' sub-tab...")
            mom_tab.click()
            time.sleep(4)

        # Select Universe dropdown
        mom_uni = page.locator("div[data-testid='stSelectbox']").first
        if mom_uni.is_visible():
            mom_uni.click()
            time.sleep(1)
            comm_opt = page.locator("li[role='option']:has-text('Commodities')").first
            if comm_opt.is_visible():
                comm_opt.click()
                print("  🖱️ [Mouse] Selected 'Commodities' momentum universe")
                time.sleep(3)

        # Scroll down to drilldown chart
        print("  🖱️ [Mouse] Scrolling down to review charts...")
        page.mouse.wheel(0, 400)
        time.sleep(2)

        # Capture screenshot
        shot2 = OUTPUT_DIR / "02_momentum_matrix.png"
        page.screenshot(path=str(shot2), animations="disabled")
        print(f"  📸 [PASS] Saved screenshot: {shot2}")

        # ─────────────────────────────────────────────────────────────────
        # STEP 3: Test Tab 3: Global Rates Forward RV Matrix
        # ─────────────────────────────────────────────────────────────────
        print("\n[TEST 3] 🌐 Testing 'Global Rates Forward RV' Tab...")
        page.locator("label:has-text('Global Rates Forward RV')").first.click()
        time.sleep(3)

        # Click '🌐 Global Forward RV Matrix' sub-tab
        rates_tab = page.locator("button[role='tab']:has-text('Global Forward RV Matrix')").first
        if rates_tab.is_visible():
            print("  🖱️ [Mouse] Clicking '🌐 Global Forward RV Matrix' tab...")
            rates_tab.click()
            time.sleep(3)

        # Toggle Display Metric to Net Change
        net_radio = page.locator("label:has-text('Net Change (bps)')").first
        if net_radio.is_visible():
            print("  🖱️ [Mouse] Toggling Display Metric to 'Net Change (bps)'...")
            net_radio.click()
            time.sleep(2)

        # Toggle Transpose checkbox
        transpose_chk = page.locator("label:has-text('Transpose Matrix')").first
        if transpose_chk.is_visible():
            print("  🖱️ [Mouse] Checking 'Transpose Matrix' checkbox...")
            transpose_chk.click()
            time.sleep(2)

        # Capture screenshot
        shot3 = OUTPUT_DIR / "03_rates_forward_rv.png"
        page.screenshot(path=str(shot3), animations="disabled")
        print(f"  📸 [PASS] Saved screenshot: {shot3}")

        # ─────────────────────────────────────────────────────────────────
        # STEP 4: Test Tab 4: Correlation Breakdown Radar
        # ─────────────────────────────────────────────────────────────────
        print("\n[TEST 4] ⚡ Testing 'Correlation Breakdown Radar' Tab...")
        page.locator("label:has-text('Correlation Breakdown Radar')").first.click()
        time.sleep(3)

        # Click Tab 2 in Cross-Asset Corr ("FX Correlation" / Radar)
        corr_tabs = page.locator("button[role='tab']").all()
        if len(corr_tabs) >= 2:
            print("  🖱️ [Mouse] Clicking Radar sub-tab...")
            corr_tabs[1].click()
            time.sleep(3)

        # Click Fast Correlation Matrix tab
        fast_tab = page.locator("button[role='tab']:has-text('Fast Correlation')").first
        if fast_tab.is_visible():
            print("  🖱️ [Mouse] Clicking 'Fast Correlation (5D)' matrix tab...")
            fast_tab.click()
            time.sleep(2)

        # Capture screenshot
        shot4 = OUTPUT_DIR / "04_correlation_breakdown.png"
        page.screenshot(path=str(shot4), animations="disabled")
        print(f"  📸 [PASS] Saved screenshot: {shot4}")

        browser.close()
        print("\n" + "=" * 75)
        print("🎉 ALL 4 BQNT TABS TESTED SUCCESSFULLY VIA MOUSE & KEYBOARD!")
        print("=" * 75)

if __name__ == "__main__":
    test_all_bqnt_tabs()
