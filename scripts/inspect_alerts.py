import os, sys, json
from playwright.sync_api import sync_playwright

warning_routes = [
    "/variable-workshop",
    "/equity",
    "/korea-flows",
    "/bfix",
    "/data-analysis",
    "/trade-expression",
    "/quantlib",
    "/ai-command",
    "/obsidian",
    "/xva"
]

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1000})

    for route in warning_routes:
        url = f"http://127.0.0.1:8050{route}"
        page.goto(url, wait_until="domcontentloaded", timeout=15000)
        page.wait_for_timeout(1500)
        alerts = page.locator(".mantine-Alert-root, .alert-warning, .alert-danger, .mantine-Alert-message, .alert")
        texts = [alerts.nth(i).inner_text() for i in range(alerts.count())]
        print(f"=== Route: {route} ===")
        for t in texts:
            cleaned = " ".join(t.split())
            if cleaned:
                print(f"  [ALERT/NOTICE]: {cleaned[:140]}")
    browser.close()
