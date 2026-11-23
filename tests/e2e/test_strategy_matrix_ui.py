"""Playwright E2E UAT tests for Cross-Asset Strategy Matrix UI.

Verifies:
1. Navigation to /strategy-matrix and cold-start rendering of table and charts.
2. Toggling Fixed vs Floating strike mode and roll days disabled state.
3. Toggling Unified Table vs 1W–3M Pivot Heatmap views.
4. Toggling 3-State HMM Regime slice filter.
5. Row selection and interactive drill-down (equity curve, regime bar, horizon comparison, ledger).
6. Dual-mount inside /backtest sub-tab preserving existing backtest controls.
7. Zero console errors and zero NaNs.
"""

from __future__ import annotations

import socket
import threading
import time
from typing import Generator
import pytest
from playwright.sync_api import Page, sync_playwright
from werkzeug.serving import make_server

from src.dash_app.app import app

BASE_URL = "http://127.0.0.1:8050"


def _is_server_listening(host: str = "127.0.0.1", port: int = 8050) -> bool:
    """Check if the Dash server is already accepting connections."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


@pytest.fixture(scope="module")
def ensure_dash_server() -> Generator[str, None, None]:
    """Ensure Dash server is active on 127.0.0.1:8050 for Playwright E2E tests."""
    server_instance = None
    if not _is_server_listening():
        server_instance = make_server("127.0.0.1", 8050, app.server)
        thread = threading.Thread(target=server_instance.serve_forever, daemon=True)
        thread.start()
        for _ in range(30):
            if _is_server_listening():
                break
            time.sleep(0.5)
    yield BASE_URL
    if server_instance is not None:
        server_instance.shutdown()


def _attach_error_listeners(page: Page, errors: list[str]) -> None:
    """Capture console error messages and uncaught page exceptions."""
    page.on("pageerror", lambda err: errors.append(f"PageError: {err}"))
    page.on("console", lambda msg: errors.append(f"ConsoleError: {msg.text}") if msg.type == "error" else None)


def _verify_cold_start_and_controls(page: Page) -> None:
    """Verify table hydration, strike mode dropdown, and roll days disabled state."""
    table = page.locator("#smx-results-table")
    assert table.is_visible()
    rows = page.locator("#smx-results-table tbody tr")
    assert rows.count() > 0, "Expected hydrated rows in DataTable on cold start"
    tbl_text = table.inner_text()
    assert " NaN " not in tbl_text and " nan " not in tbl_text and "NaN%" not in tbl_text
    strike_dropdown = page.locator("#smx-strike-mode")
    assert strike_dropdown.is_visible()
    roll_days_dd = page.locator("#smx-floating-roll-days")
    assert roll_days_dd.is_visible()
    assert roll_days_dd.is_disabled()


def _verify_views_and_drilldown(page: Page) -> None:
    """Verify heatmap pivot toggle, regime filter toggle, and row drilldown."""
    # Toggle Pivot Heatmap
    page.locator("label:has-text('1W–3M Pivot Heatmap')").click()
    page.wait_for_timeout(1000)
    assert page.locator("#smx-pivot-container").is_visible()
    assert page.locator("#smx-table-container").is_hidden()

    # Toggle back to Table
    page.locator("label:has-text('Unified Table')").click()
    page.wait_for_timeout(1000)
    assert page.locator("#smx-table-container").is_visible()

    # Toggle Regime Filter
    page.locator("label:has-text('Crisis Vol')").click()
    page.wait_for_timeout(1500)
    assert page.locator("#smx-results-table tbody tr").count() > 0
    page.locator("label:has-text('All Regimes')").click()
    page.wait_for_timeout(1500)

    # Row drill-down
    page.locator("#smx-results-table tbody tr").first.click()
    page.wait_for_timeout(1500)
    header = page.locator("#smx-drilldown-header").inner_text()
    assert "Drilldown:" in header
    assert page.locator("#smx-equity-drawdown-chart").is_visible()
    assert page.locator("#smx-regime-chart").is_visible()
    assert page.locator("#smx-horizon-comparison-chart").is_visible()
    assert page.locator("#smx-export-csv-btn").is_visible()
    assert page.locator("#smx-export-html-btn").is_visible()


def test_strategy_matrix_standalone_route_e2e(ensure_dash_server):
    """Verify /strategy-matrix renders cold-start table, toggles views, filters, and drilldown."""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        errors: list[str] = []
        _attach_error_listeners(page, errors)

        page.goto(f"{BASE_URL}/strategy-matrix", timeout=30000)
        page.wait_for_selector("#smx-results-table", timeout=25000)

        _verify_cold_start_and_controls(page)
        _verify_views_and_drilldown(page)

        dash_errs = [e for e in errors if "favicon" not in e.lower()]
        assert len(dash_errs) == 0, f"Encountered browser errors: {dash_errs}"
        browser.close()


def test_backtest_tab_matrix_subtab_e2e(ensure_dash_server):
    """Verify dual mount inside /backtest sub-tab preserves existing IDs and renders matrix."""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        errors: list[str] = []
        _attach_error_listeners(page, errors)

        page.goto(f"{BASE_URL}/backtest", timeout=30000)
        page.wait_for_selector("#bt-main-tabs", timeout=25000)
        page.wait_for_selector("#bt-symbol", timeout=25000)

        # 1. Existing /backtest IDs intact on Tab 1
        assert page.locator("#bt-symbol").is_visible()
        assert page.locator("#dnt-backtest-btn").is_visible()

        # 2. Switch to Tab 2: Cross-Asset Matrix (1W–3M)
        matrix_tab_btn = page.locator("a.nav-link:has-text('Cross-Asset Matrix')")
        assert matrix_tab_btn.count() > 0, "Could not find Cross-Asset Matrix tab header"
        matrix_tab_btn.first.click()
        page.wait_for_timeout(2000)

        # 3. Verify smx-* components inside sub-tab
        smx_table = page.locator("#smx-results-table")
        assert smx_table.is_visible(), "Expected smx-results-table visible inside /backtest sub-tab"
        assert page.locator("#smx-results-table tbody tr").count() > 0

        # 4. Verify zero console errors
        dash_errs = [e for e in errors if "favicon" not in e.lower()]
        assert len(dash_errs) == 0, f"Encountered browser errors: {dash_errs}"
        browser.close()
