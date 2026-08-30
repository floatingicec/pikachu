import time
import pytest
from playwright.sync_api import Page, expect


def test_equity_index_tracker_live_dom(page: Page):
    """
    End-to-End Playwright test simulating a human trader interacting with
    the Equity Index Tracker & Attribution Suite on the Pikachu Dashboard.
    """
    base_url = "http://127.0.0.1:8050"
    
    # 1. Navigate to Equities Monitor route
    page.goto(f"{base_url}/equity", timeout=60000)
    page.wait_for_load_state("domcontentloaded")
    
    # Check if page rendered; if not, navigate via sidebar link
    calc_btn = page.locator("#eq-index-calc-btn")
    try:
        calc_btn.wait_for(state="visible", timeout=30000)
    except Exception:
        # Fallback navigation from root
        page.goto(f"{base_url}/", timeout=60000)
        page.wait_for_load_state("domcontentloaded")
        eq_link = page.locator("a[href='/equity'], a:has-text('Equities Monitor')").first
        if eq_link.is_visible():
            eq_link.click()
        else:
            page.goto(f"{base_url}/equity", timeout=60000)
        calc_btn.wait_for(state="visible", timeout=45000)

    # 2. Assert 0 Dash frontend error modals on load
    dash_errors = page.locator(".dash-fe-error, .dash-error-menu")
    assert dash_errors.count() == 0 or not dash_errors.first.is_visible(), (
        f"Found Dash frontend errors: {dash_errors.all_text_contents() if dash_errors.count() > 0 else 'None'}"
    )

    # 3. Verify Calculate Attribution button is visible and clickable
    expect(calc_btn).to_be_visible(timeout=30000)
    expect(calc_btn).to_be_enabled()
    calc_btn.click()

    # 4. Verify all 3 Plotly chart containers (.js-plotly-plot) are visible with non-zero dimensions
    # Waiting with state="visible" allows dcc.Loading to complete computation
    page.wait_for_selector("#eq-waterfall-chart .js-plotly-plot", state="visible", timeout=45000)
    page.wait_for_selector("#eq-sector-treemap .js-plotly-plot", state="visible", timeout=45000)
    page.wait_for_selector("#eq-breadth-chart .js-plotly-plot", state="visible", timeout=45000)

    waterfall_chart = page.locator("#eq-waterfall-chart .js-plotly-plot").first
    treemap_chart = page.locator("#eq-sector-treemap .js-plotly-plot").first
    breadth_chart = page.locator("#eq-breadth-chart .js-plotly-plot").first

    expect(waterfall_chart).to_be_visible(timeout=15000)
    expect(treemap_chart).to_be_visible(timeout=15000)
    expect(breadth_chart).to_be_visible(timeout=15000)

    w_box = waterfall_chart.bounding_box()
    t_box = treemap_chart.bounding_box()
    b_box = breadth_chart.bounding_box()

    assert w_box is not None and w_box["width"] > 50 and w_box["height"] > 50, f"Waterfall chart invalid box: {w_box}"
    assert t_box is not None and t_box["width"] > 50 and t_box["height"] > 50, f"Treemap chart invalid box: {t_box}"
    assert b_box is not None and b_box["width"] > 50 and b_box["height"] > 50, f"Breadth chart invalid box: {b_box}"

    # 5. Verify Constituent DataTable is populated with rows (td elements present)
    page.wait_for_selector("#eq-constituent-table td", state="visible", timeout=45000)
    table_cell = page.locator("#eq-constituent-table td").first
    expect(table_cell).to_be_visible(timeout=15000)
    cell_count = page.locator("#eq-constituent-table td").count()
    assert cell_count > 0, f"Expected DataTable cells, found {cell_count}"

    # 6. Verify What-If simulator container is rendered with output
    what_if_container = page.locator("#eq-what-if-container")
    expect(what_if_container).to_be_visible(timeout=20000)
    what_if_output = page.locator("#eq-what-if-output")
    expect(what_if_output).to_be_visible(timeout=20000)
    assert len(what_if_output.inner_text().strip()) > 0, "Expected non-empty What-If simulation output"

    # 7. Final check for 0 error modals
    dash_errors = page.locator(".dash-fe-error, .dash-error-menu")
    assert dash_errors.count() == 0 or not dash_errors.first.is_visible(), "Dash frontend errors appeared after interaction"
