import os, sys, json
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1000})
    page.goto("http://127.0.0.1:8050/quantlib", wait_until="domcontentloaded", timeout=15000)
    page.wait_for_timeout(2000)

    fe_errors = page.locator(".dash-fe-error").count()
    plots = page.locator(".js-plotly-plot").count()
    tables = page.locator("table, .dash-table-container, .tabulator, .mantine-Table-root").count()
    alerts = page.locator(".mantine-Alert-root, .alert-warning, .alert-danger, .mantine-Alert-message, .alert")
    texts = [alerts.nth(i).inner_text() for i in range(alerts.count())]

    print(f"=== /quantlib Live Browser UI Test ===")
    print(f"Dash FE Errors: {fe_errors}")
    print(f"Rendered Plots: {plots}")
    print(f"Rendered Tables: {tables}")
    for t in texts:
        print("  Alert:", " ".join(t.split()))
    browser.close()
