import pytest
from playwright.sync_api import sync_playwright

def test_commodity_dislocations_tab():
    """
    Test navigation to /commodity, clicking the Dislocations tab ('tab-dislocations'),
    and asserting that #commodity-tab-content renders the Dislocations view
    rather than the default Futures Curves.
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        
        # Navigate to /commodity
        page.goto("http://127.0.0.1:8050/commodity", timeout=25000)
        
        # Wait for #commodity-tab-content container
        page.wait_for_selector("#commodity-tab-content", timeout=25000)
        
        # Verify initial default state is Futures Curves
        initial_text = page.locator("#commodity-tab-content").inner_text()
        assert "Futures Curve" in initial_text or "Select Commodity" in initial_text, (
            f"Expected initial view to be Futures Curves, got: {initial_text[:100]}"
        )
        
        # Click the Dislocations tab
        # Tab ID in Dash Bootstrap Components is tab-dislocations (or link child)
        dislocations_tab = page.locator("a.nav-link:has-text('Dislocations'), [id*='tab-dislocations']")
        assert dislocations_tab.count() > 0, "Could not find Dislocations tab button"
        dislocations_tab.first.click()
        
        # Wait for Dash callback to process and update #commodity-tab-content
        page.wait_for_timeout(2000)
        
        # Get updated content text
        content_text = page.locator("#commodity-tab-content").inner_text().strip()
        
        # Verify Dislocations content is rendered
        assert "Commodity Dislocation Monitor" in content_text, (
            f"Expected 'Commodity Dislocation Monitor' in content, but got: {content_text}"
        )
        assert "Futures Curve Structure" not in content_text, (
            "Dislocations tab fell back to default 'Futures Curve Structure' view!"
        )
        
        browser.close()
