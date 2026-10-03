import pytest
from playwright.sync_api import sync_playwright

def test_backtest_layout_preserved_after_run():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto("http://127.0.0.1:8050/backtest", timeout=20000)
        page.wait_for_selector("#bt-run-btn", timeout=20000)
        
        # Verify controls exist before execution
        assert page.locator("#bt-run-btn").count() == 1
        assert page.locator("#bt-start").count() == 1
        assert page.locator("#bt-end").count() == 1
        assert page.locator("#bt-capital").count() == 1
        
        # Click run button
        page.locator("#bt-run-btn").click()
        page.wait_for_timeout(8000)
        
        # Verify controls STILL exist after execution (not overwritten)
        assert page.locator("#bt-run-btn").count() == 1, "Run button was destroyed"
        assert page.locator("#bt-start").count() == 1, "Start date was destroyed"
        assert page.locator("#bt-end").count() == 1, "End date was destroyed"
        assert page.locator("#bt-capital").count() == 1, "Capital input was destroyed"
        
        # Verify main content is populated
        assert page.locator("#bt-main-content").count() == 1
        
        browser.close()

def test_monte_carlo_layout_preserved_after_run():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto("http://127.0.0.1:8050/monte-carlo", timeout=20000)
        page.wait_for_selector("#mc-paths-run-btn", timeout=20000)
        
        # Verify controls exist before execution
        assert page.locator("#mc-paths-run-btn").count() == 1
        assert page.locator("#mc-paths-ticker").count() == 1
        
        # Click run button
        page.locator("#mc-paths-run-btn").click()
        page.wait_for_timeout(6000)
        
        # Verify controls STILL exist after execution
        assert page.locator("#mc-paths-run-btn").count() == 1, "MC run button was destroyed"
        assert page.locator("#mc-paths-ticker").count() == 1, "MC ticker input was destroyed"
        
        # Verify graph is populated
        assert page.locator("#mc-paths-fan-chart").count() == 1
        
        browser.close()
