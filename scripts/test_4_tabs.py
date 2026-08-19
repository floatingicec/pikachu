# -*- coding: utf-8 -*-
import sys
import time
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from playwright.sync_api import sync_playwright

OUTPUT_DIR = Path("U:/PythonN/outputs/ui_tests")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

TABS = [
    {"route": "/macro-surprise", "name": "Macro Surprise Index"},
    {"route": "/data-analysis", "name": "Data Analysis Workspace"},
    {"route": "/seasonality", "name": "Seasonality Scanner"},
    {"route": "/backtest", "name": "Strategy Backtester"},
]

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
    page = browser.new_page(viewport={"width": 1600, "height": 1000})

    # Abort external font / analytics requests
    page.route("**/*fonts.googleapis.com*", lambda route: route.abort())
    page.route("**/*fonts.gstatic.com*", lambda route: route.abort())

    print("Navigating to home shell...", flush=True)
    page.goto("http://localhost:8050/", wait_until="domcontentloaded", timeout=45000)
    page.wait_for_selector("#page-content", state="attached", timeout=30000)
    time.sleep(3)

    for tab in TABS:
        r = tab["route"]
        n = tab["name"]
        print(f"\nTesting '{n}' ({r})...", flush=True)
        t0 = time.time()
        
        # Navigate via URL or sidebar
        page.goto(f"http://localhost:8050{r}", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_selector("#page-content", state="attached", timeout=30000)
        time.sleep(4)
        
        errs = page.locator(".dash-fe-error, ._dash-error, .dash-error-menu").count()
        plotly_data = page.eval_on_selector_all(
            ".js-plotly-plot",
            "els => els.map(e => (e.data ? e.data.length : 0))"
        )
        tables = page.locator(".dash-table-container, table").count()
        
        shot = OUTPUT_DIR / f"test4_{r.strip('/')}.png"
        page.screenshot(path=str(shot), full_page=True)
        dt = time.time() - t0
        print(f"  📸 Saved {shot.name} in {dt:.2f}s | Errors: {errs} | Graphs: {len(plotly_data)} (Traces: {sum(plotly_data)}) | Tables: {tables}", flush=True)
        if errs == 0:
            print(f"  ✅ [PASS] '{n}' rendered cleanly with ZERO errors!", flush=True)
        else:
            print(f"  ❌ [FAIL] Errors found: {errs}", flush=True)

    browser.close()
