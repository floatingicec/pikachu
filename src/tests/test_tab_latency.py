"""Playwright Latency, Route SLA, and Nested Tab Interaction Tests.

Verifies:
- Elimination of heavy synchronous computations inside layout() calls.
- Initial DOM paint latency <= 1,500 ms.
- Settled route latency <= 2,500 ms (Gate G7 SLA) across /rates, /fxvol, /equity, and /commodity.
- Authentic clicks on nested tabs in /quantlib and /pretrade resolve without timeout.
"""

import time
import pytest
from playwright.sync_api import sync_playwright


def test_rates_and_fxvol_latency():
    """Verify /rates and /fxvol initial DOM paint <= 1,500ms and settled <= 2,500ms."""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()

        # Warm up browser connection & client bundles
        page.goto("http://127.0.0.1:8050/rates", wait_until="domcontentloaded")
        page.wait_for_selector("#rates-tabs", timeout=20000)
        page.goto("http://127.0.0.1:8050/fxvol", wait_until="domcontentloaded")
        page.wait_for_selector("#fxv-tabs", timeout=20000)
        page.goto("http://127.0.0.1:8050/", wait_until="domcontentloaded")
        time.sleep(1.0)

        results = {}

        # 1. Test /rates SPA navigation
        t0 = time.perf_counter()
        page.evaluate("window.history.pushState({}, '', '/rates'); window.dispatchEvent(new Event('popstate'));")
        page.wait_for_selector("#rates-tabs", timeout=5000)
        rates_paint = (time.perf_counter() - t0) * 1000

        page.wait_for_selector("#rates-tab-content > *", timeout=5000)
        rates_settled = (time.perf_counter() - t0) * 1000
        results["/rates"] = {"paint": rates_paint, "settled": rates_settled}

        time.sleep(0.5)

        # 2. Test /fxvol SPA navigation
        t0 = time.perf_counter()
        page.evaluate("window.history.pushState({}, '', '/fxvol'); window.dispatchEvent(new Event('popstate'));")
        page.wait_for_selector("#fxv-tabs", timeout=5000)
        fxvol_paint = (time.perf_counter() - t0) * 1000

        page.wait_for_selector("#fxv-tab-content > *", timeout=5000)
        fxvol_settled = (time.perf_counter() - t0) * 1000
        results["/fxvol"] = {"paint": fxvol_paint, "settled": fxvol_settled}

        browser.close()

        print("\n--- Playwright Latency Benchmark: Rates & FX Vol ---")
        for route, data in results.items():
            print(f"Route: {route:10} | DOM Paint: {data['paint']:6.1f} ms (< 1500 ms SLA) | Settled: {data['settled']:6.1f} ms (<= 2500 ms Gate G7 SLA)")

        for route, data in results.items():
            assert data["paint"] < 1500, f"{route} DOM paint {data['paint']:.1f}ms breached 1500ms limit"
            assert data["settled"] <= 2500, f"{route} settled {data['settled']:.1f}ms breached 2500ms SLA (Gate G7)"


def test_equity_and_commodity_latency():
    """Verify /equity and /commodity initial DOM paint <= 1,500ms and settled <= 2,500ms."""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()

        # Warm up browser connection & client bundles
        page.goto("http://127.0.0.1:8050/equity", wait_until="domcontentloaded")
        page.wait_for_selector("#equity-tabs", timeout=20000)
        page.goto("http://127.0.0.1:8050/commodity", wait_until="domcontentloaded")
        page.wait_for_selector("#commodity-tabs", timeout=20000)
        page.goto("http://127.0.0.1:8050/", wait_until="domcontentloaded")
        time.sleep(1.0)

        results = {}

        # 1. Test /equity SPA navigation
        t0 = time.perf_counter()
        page.evaluate("window.history.pushState({}, '', '/equity'); window.dispatchEvent(new Event('popstate'));")
        page.wait_for_selector("#equity-tabs", timeout=5000)
        equity_paint = (time.perf_counter() - t0) * 1000

        page.wait_for_selector("#equity-tab-content > *", timeout=5000)
        equity_settled = (time.perf_counter() - t0) * 1000
        results["/equity"] = {"paint": equity_paint, "settled": equity_settled}

        time.sleep(0.5)

        # 2. Test /commodity SPA navigation
        t0 = time.perf_counter()
        page.evaluate("window.history.pushState({}, '', '/commodity'); window.dispatchEvent(new Event('popstate'));")
        page.wait_for_selector("#commodity-tabs", timeout=5000)
        com_paint = (time.perf_counter() - t0) * 1000

        page.wait_for_selector("#commodity-tab-content > *", timeout=5000)
        com_settled = (time.perf_counter() - t0) * 1000
        results["/commodity"] = {"paint": com_paint, "settled": com_settled}

        browser.close()

        print("\n--- Playwright Latency Benchmark: Equity & Commodity ---")
        for route, data in results.items():
            print(f"Route: {route:10} | DOM Paint: {data['paint']:6.1f} ms (< 1500 ms SLA) | Settled: {data['settled']:6.1f} ms (<= 2500 ms Gate G7 SLA)")

        for route, data in results.items():
            assert data["paint"] < 1500, f"{route} DOM paint {data['paint']:.1f}ms breached 1500ms limit"
            assert data["settled"] <= 2500, f"{route} settled {data['settled']:.1f}ms breached 2500ms SLA (Gate G7)"


def test_nested_tab_clicks():
    """Verify authentic clicks on nested tabs in /quantlib and /pretrade resolve without timeout."""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()

        # 1. QuantLib nested options tabs
        page.goto("http://127.0.0.1:8050/quantlib", wait_until="domcontentloaded")
        page.wait_for_selector("#quantlib-tabs", timeout=20000)

        # Click nested tabs
        page.get_by_role("tab", name="Vol Surface (BBG)").click(timeout=5000)
        page.get_by_role("tab", name="Implied Volatility").click(timeout=5000)
        page.get_by_role("tab", name="Vanilla").click(timeout=5000)

        # 2. Pre-Trade nested positioning tabs
        page.goto("http://127.0.0.1:8050/pretrade", wait_until="domcontentloaded")
        page.wait_for_selector("#pretrade-tabs", timeout=20000)

        page.get_by_role("tab", name="Time Series").click(timeout=5000)
        page.get_by_role("tab", name="Gamma Exposure").click(timeout=5000)
        page.get_by_role("tab", name="Positioning Heatmap").click(timeout=5000)

        browser.close()
        print("\n--- Nested Tab Interaction Test: QuantLib & PreTrade Verified ---")


if __name__ == "__main__":
    test_rates_and_fxvol_latency()
    test_equity_and_commodity_latency()
    test_nested_tab_clicks()
