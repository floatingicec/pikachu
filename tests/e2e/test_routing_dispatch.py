import pytest
from playwright.sync_api import sync_playwright

ROUTES_TO_TEST = [
    "/correlations",
    "/nowcast",
    "/macro-regime",
    "/central-bank",
    "/basis",
    "/yield-curve",
    "/skfolio",
    "/risk",
    "/market-pulse",
]

@pytest.mark.parametrize("route", ROUTES_TO_TEST)
def test_routing_dispatch(route):
    """
    Step 1 TDD: Assert that navigating to each of the 9 remediation routes
    does NOT return a '404 - Page' message and that #page-content has child elements.
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(f"http://127.0.0.1:8050{route}", timeout=15000)
        
        # Wait for Dash to load #page-content
        page.wait_for_selector("#page-content", timeout=15000)
        
        content_text = page.locator("#page-content").inner_text()
        assert "404 - Page" not in content_text, f"Route {route} returned 404: {content_text}"
        
        # Check children count of #page-content
        child_count = page.locator("#page-content > *").count()
        assert child_count > 0, f"Route {route} rendered empty #page-content container"
        
        browser.close()
