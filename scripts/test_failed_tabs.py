# -*- coding: utf-8 -*-
"""
Targeted Playwright DOM Verification for the 6 heavy tabs:
/bfix, /macro-surprise, /macro-scoring, /backtest, /ai-command, /quantamental
"""

import sys
import os
import time
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from playwright.sync_api import sync_playwright

OUTPUT_DIR = Path("U:/PythonN/outputs/ui_tests")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

TARGET_TABS = [
    {"route": "/bfix", "name": "BFIX Prediction"},
    {"route": "/macro-surprise", "name": "Macro Surprise Index"},
    {"route": "/macro-scoring", "name": "9-Angle Macro Scoring"},
    {"route": "/backtest", "name": "Strategy Backtester"},
    {"route": "/ai-command", "name": "AI Command Center"},
    {"route": "/quantamental", "name": "Quantamental Engine"},
]

def main():
    print("=" * 80)
    print("🔍 TARGETED DOM TEST FOR 6 HEAVY TABS")
    print("=" * 80)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-gpu"])
        context = browser.new_context(viewport={"width": 1600, "height": 1000})
        page = context.new_page()

        # Abort external blocking network requests
        page.route("**/*fonts.googleapis.com*", lambda route: route.abort())
        page.route("**/*fonts.gstatic.com*", lambda route: route.abort())
        page.route("**/*google-analytics.com*", lambda route: route.abort())

        # Initial load to establish home shell
        print("Navigating to home page...", flush=True)
        page.goto("http://localhost:8050/", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_selector("#page-content", timeout=30000)
        time.sleep(3)

        for tab in TARGET_TABS:
            route = tab["route"]
            name = tab["name"]
            sanitized = route.replace("/", "_").strip("_")
            shot_file = OUTPUT_DIR / f"retry_{sanitized}.png"

            print(f"\nTesting '{name}' ({route})...", flush=True)
            t0 = time.time()
            try:
                # Client side navigation via URL change or goto
                page.goto(f"http://localhost:8050{route}", wait_until="domcontentloaded", timeout=45000)
                page.wait_for_selector("#page-content", timeout=30000)
                time.sleep(4)  # Wait for Dash initial callback dispatch

                # Check error modals
                errs = page.locator(".dash-fe-error, ._dash-error, .dash-error-menu").count()

                # Check Plotly graphs
                plotly_data = page.eval_on_selector_all(
                    ".js-plotly-plot",
                    "els => els.map(e => (e.data ? e.data.length : 0))"
                )

                # Check tables
                tables = page.locator(".dash-table-container, table").count()

                page.screenshot(path=str(shot_file), full_page=True)
                dt = time.time() - t0
                print(f"  📸 Saved {shot_file.name} in {dt:.2f}s | Errors: {errs} | Graphs: {len(plotly_data)} (Traces: {sum(plotly_data)}) | Tables: {tables}", flush=True)

                if errs > 0:
                    print(f"  ❌ [FAIL] Found {errs} Dash error modals on '{name}'", flush=True)
                else:
                    print(f"  ✅ [PASS] Tab '{name}' passed cleanly via Playwright DOM.", flush=True)

            except Exception as e:
                print(f"  ❌ [FAIL] Exception on '{name}': {e}", flush=True)

        browser.close()

if __name__ == "__main__":
    main()
