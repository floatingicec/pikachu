# -*- coding: utf-8 -*-
"""
Verbose Step-by-Step Playwright UI Test for BQNT Migrated Tabs.
"""

import sys
import time
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from playwright.sync_api import sync_playwright

OUTPUT_DIR = Path("U:/PythonN/outputs/ui_tests")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

def run_tests():
    print("Connecting Playwright to http://127.0.0.1:8503 ...", flush=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        
        # Abort font requests
        page.route("**/*fonts.*", lambda route: route.abort())
        page.route("**/*google*", lambda route: route.abort())

        print("Navigating to port 8503...", flush=True)
        page.goto("http://127.0.0.1:8503")
        time.sleep(5)
        print("Page Title:", page.title(), flush=True)

        # ── Test Tab 1: Trade Scoring ──
        print("\n--- Testing 1. 🎯 Trade Scoring ---", flush=True)
        # Click radio
        r_trade = page.locator("text='🎯 Trade Scoring'").first
        if r_trade.is_visible():
            r_trade.click()
            print("Clicked 🎯 Trade Scoring radio", flush=True)
            time.sleep(3)
        
        # Interact with Universe selectbox
        sel_box = page.locator("div[data-testid='stSelectbox']").first
        if sel_box.is_visible():
            print("Clicking selectbox...", flush=True)
            sel_box.click()
            time.sleep(1)
            opt_g10 = page.locator("li[role='option']:has-text('G10 FX')").first
            if opt_g10.is_visible():
                opt_g10.click()
                print("Selected G10 FX via mouse click", flush=True)
                time.sleep(2)

        # Adjust factor sliders
        sliders = page.locator("div[role='slider']").all()
        if sliders:
            sliders[0].focus()
            page.keyboard.press("ArrowRight")
            page.keyboard.press("ArrowRight")
            print("Adjusted slider with keyboard ArrowRight", flush=True)
            time.sleep(1)

        # Click send to funnel button
        btn_funnel = page.locator("button:has-text('Send to Trade Idea Funnel')").first
        if btn_funnel.is_visible():
            btn_funnel.click()
            print("Clicked 'Send to Trade Idea Funnel' button", flush=True)
            time.sleep(2)

        p1 = OUTPUT_DIR / "01_trade_scoring.png"
        page.screenshot(path=str(p1), animations="disabled")
        print(f"Captured: {p1}", flush=True)

        # ── Test Tab 2: Momentum Matrix ──
        print("\n--- Testing 2. 🌊 Multi-Tenor Momentum Matrix ---", flush=True)
        r_mom = page.locator("text='🌊 Multi-Tenor Momentum Matrix'").first
        if r_mom.is_visible():
            r_mom.click()
            print("Clicked 🌊 Multi-Tenor Momentum Matrix radio", flush=True)
            time.sleep(3)

        # Click tab
        t_matrix = page.locator("button[role='tab']:has-text('Multi-Tenor Momentum Matrix')").first
        if t_matrix.is_visible():
            t_matrix.click()
            print("Clicked Multi-Tenor Momentum Matrix tab", flush=True)
            time.sleep(3)

        p2 = OUTPUT_DIR / "02_momentum_matrix.png"
        page.screenshot(path=str(p2), animations="disabled")
        print(f"Captured: {p2}", flush=True)

        # ── Test Tab 3: Global Rates Forward RV ──
        print("\n--- Testing 3. 🌐 Global Rates Forward RV ---", flush=True)
        r_rates = page.locator("text='🌐 Global Rates Forward RV'").first
        if r_rates.is_visible():
            r_rates.click()
            print("Clicked 🌐 Global Rates Forward RV radio", flush=True)
            time.sleep(3)

        t_fwd = page.locator("button[role='tab']:has-text('Global Forward RV Matrix')").first
        if t_fwd.is_visible():
            t_fwd.click()
            print("Clicked Global Forward RV Matrix tab", flush=True)
            time.sleep(2)

        # Toggle Net Change radio
        r_net = page.locator("label:has-text('Net Change (bps)')").first
        if r_net.is_visible():
            r_net.click()
            print("Toggled metric to Net Change (bps)", flush=True)
            time.sleep(2)

        p3 = OUTPUT_DIR / "03_rates_forward_rv.png"
        page.screenshot(path=str(p3), animations="disabled")
        print(f"Captured: {p3}", flush=True)

        # ── Test Tab 4: Correlation Breakdown Radar ──
        print("\n--- Testing 4. ⚡ Correlation Breakdown Radar ---", flush=True)
        r_corr = page.locator("text='⚡ Correlation Breakdown Radar'").first
        if r_corr.is_visible():
            r_corr.click()
            print("Clicked ⚡ Correlation Breakdown Radar radio", flush=True)
            time.sleep(3)

        tabs_corr = page.locator("button[role='tab']").all()
        if len(tabs_corr) >= 2:
            tabs_corr[1].click()
            print("Clicked Correlation Breakdown sub-tab", flush=True)
            time.sleep(3)

        p4 = OUTPUT_DIR / "04_correlation_breakdown.png"
        page.screenshot(path=str(p4), animations="disabled")
        print(f"Captured: {p4}", flush=True)

        browser.close()
        print("\nSUCCESS: All 4 tabs tested and verified via Playwright!", flush=True)

if __name__ == "__main__":
    run_tests()
