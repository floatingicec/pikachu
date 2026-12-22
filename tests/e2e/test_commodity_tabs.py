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
        
        # Verify initial default state is Market Overview
        initial_text = page.locator("#commodity-tab-content").inner_text()
        assert "Major Commodities" in initial_text or "Move-Flagging Radar" in initial_text, (
            f"Expected initial view to be Market Overview, got: {initial_text[:100]}"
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
        assert "Major Commodities" not in content_text, (
            "Dislocations tab fell back to default Market Overview view!"
        )

        # Also verify Futures Curves tab still works cleanly
        curves_tab = page.locator("a.nav-link:has-text('Futures Curves'), [id*='tab-curves']")
        assert curves_tab.count() > 0, "Could not find Futures Curves tab button"
        curves_tab.first.click()
        page.wait_for_timeout(2000)
        curves_text = page.locator("#commodity-tab-content").inner_text().strip()
        assert "Futures Curve Structure" in curves_text, (
            f"Expected 'Futures Curve Structure' in curves tab, got: {curves_text[:100]}"
        )
        
        browser.close()
