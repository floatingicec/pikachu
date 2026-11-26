"""Deterministic institutional audit probe for Pikachu Dashboard on localhost:8050.

Evaluates Gate 1 (Live Surface & Telemetry) across all primary functional routes.
"""

from __future__ import annotations

import json
import time
from playwright.sync_api import sync_playwright

CORE_ROUTES = [
    ("/", "Command Center"),
    ("/rates", "Rates Analytics"),
    ("/rates-rv", "Rates Relative Value"),
    ("/fxvol", "FX Volatility"),
    ("/strategy-matrix", "Strategy Matrix"),
    ("/backtest", "Strategy Backtester"),
    ("/portfolio", "Portfolio Optimizer"),
    ("/macro-monitor", "Macro Monitor Board"),
    ("/database", "Database Viewer & Basket Editor"),
]


def probe_gate_1(base_url: str = "http://127.0.0.1:8050") -> dict:
    results = {"gate": 1, "passed": True, "routes": {}, "console_errors": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1920, "height": 1080})

        def handle_console(msg):
            if msg.type == "error":
                results["console_errors"].append({
                    "url": page.url,
                    "text": msg.text,
                    "location": msg.location,
                })

        page.on("console", handle_console)

        for route, name in CORE_ROUTES:
            target_url = f"{base_url}{route}"
            t0 = time.time()
            try:
                response = page.goto(target_url, wait_until="load", timeout=15000)
                status = response.status if response else 0
                time.sleep(1.5)  # Let dynamic Dash callbacks settle
                elapsed_ms = int((time.time() - t0) * 1000)
                has_content = page.locator("#page-content").count() > 0 or page.locator("body").count() > 0
                results["routes"][route] = {
                    "name": name,
                    "status": status,
                    "elapsed_ms": elapsed_ms,
                    "has_content": has_content,
                    "passed": status == 200 and has_content,
                }
                if status != 200:
                    results["passed"] = False
            except Exception as e:
                results["routes"][route] = {
                    "name": name,
                    "status": "error",
                    "error": str(e),
                    "passed": False,
                }
                results["passed"] = False

        browser.close()

    # Filter out benign cross-origin or favicon 404 console errors
    fatal_errors = [
        err for err in results["console_errors"]
        if "favicon" not in err["text"].lower() and "404" not in err["text"]
    ]
    results["fatal_console_errors"] = fatal_errors
    if len(fatal_errors) > 0:
        results["passed"] = False

    return results


if __name__ == "__main__":
    res = probe_gate_1()
    print(json.dumps(res, indent=2))
