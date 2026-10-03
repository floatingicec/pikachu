import pytest
from playwright.sync_api import sync_playwright

BLANK_ROUTES = [
    "/rates",
    "/rates-fx-signals",
    "/cross-asset-signals",
]

@pytest.mark.parametrize("route", BLANK_ROUTES)
def test_blank_containers_direct_nav(route):
    """
    Assert that direct navigation to /rates, /rates-fx-signals, and /cross-asset-signals
    renders visible inner text and child elements in #page-content (not blank).
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(f"http://127.0.0.1:8050{route}", timeout=20000)
        
        # Wait for #page-content container
        page.wait_for_selector("#page-content", timeout=20000)
        
        # Wait until loading finishes or DOM settles
        page.wait_for_timeout(4000)
        
        # Check child count
        child_count = page.locator("#page-content > *").count()
        assert child_count > 0, f"Route {route} rendered 0 children in #page-content"
        
        # Check text content
        content_text = page.locator("#page-content").inner_text().strip()
        assert len(content_text) > 0, f"Route {route} rendered empty inner_text in #page-content"
        
        # Ensure it's not a generic error/404
        assert "404 - Page" not in content_text, f"Route {route} returned 404: {content_text}"
        assert not content_text.startswith("Error:"), f"Route {route} returned unhandled error: {content_text}"

        browser.close()
