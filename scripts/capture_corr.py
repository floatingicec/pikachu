# -*- coding: utf-8 -*-
import sys
import time
from playwright.sync_api import sync_playwright

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1680, "height": 1400})
    page.route("**/*fonts.*", lambda route: route.abort())
    page.route("**/*google*", lambda route: route.abort())

    print("Navigating to http://127.0.0.1:8503 ...", flush=True)
    page.goto("http://127.0.0.1:8503")
    page.wait_for_timeout(3000)

    # Click on the radio item for Correlation Breakdown
    print("Clicking ⚡ Correlation Breakdown Radar radio...", flush=True)
    page.get_by_text("⚡ Correlation Breakdown Radar").click()
    page.wait_for_timeout(4000)

    # Click on FX Correlation tab
    print("Clicking FX Correlation tab...", flush=True)
    page.locator("button[role='tab']:has-text('FX Correlation')").click()
    page.wait_for_timeout(5000)

    # Scroll down slightly to show cards and matrix
    page.mouse.wheel(0, 300)
    page.wait_for_timeout(2000)

    page.screenshot(path="U:/PythonN/outputs/ui_tests/final_04_correlation_breakdown.png", full_page=True, animations="disabled")
    print("Successfully captured final_04_correlation_breakdown.png!", flush=True)
    browser.close()
