import pytest
from playwright.sync_api import sync_playwright

AUDITED_ROUTES = [
    {"route": "/rates", "min_tables": 1, "min_charts": 1},
    {"route": "/fxvol", "min_charts": 1, "check_traces": True},
    {"route": "/cfets", "min_tables": 1, "min_charts": 2},
    {"route": "/cb-policy", "min_tables": 1, "min_charts": 1},
    {"route": "/commodity", "min_tables": 1, "min_charts": 1},
    {"route": "/portfolio", "min_tables": 1},
    {"route": "/database", "check_2026": True},
    {"route": "/event-study", "check_2026": True},
    {"route": "/vol-lab", "min_charts": 1},
    {"route": "/pretrade", "min_tables": 1},
    {"route": "/equity", "min_charts": 1},
    {"route": "/demark", "min_charts": 1},
    {"route": "/vision-quant", "min_tables": 1},
    {"route": "/macro-monitor", "min_charts": 1}
]

@pytest.mark.e2e
def test_all_14_routes_pass_institutional_gates():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        
        # Warm up asset bundles once on startup
        try:
            page.goto("http://127.0.0.1:8050/", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)
        except Exception:
            pass
        
        for item in AUDITED_ROUTES:
            route = item["route"]
            url = f"http://127.0.0.1:8050{route}"
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            try:
                if item.get("min_charts", 0) > 0:
                    page.wait_for_selector(".js-plotly-plot", timeout=30000)
                elif item.get("min_tables", 0) > 0:
                    page.wait_for_selector("table, .dash-table-container", timeout=30000)
                else:
                    page.wait_for_selector(".js-plotly-plot, table, .dash-table-container, .card", timeout=30000)
            except Exception:
                pass
            page.wait_for_timeout(1500)
            
            # Check for Dash frontend errors
            errors = page.query_selector_all(".dash-fe-error, ._dash-error")
            assert len(errors) == 0, f"Error on {route}"
            
            # Check charts
            plots = page.query_selector_all(".js-plotly-plot")
            if "min_charts" in item:
                assert len(plots) >= item["min_charts"], f"Missing charts on {route}"
                
            # Check traces on fxvol
            if item.get("check_traces"):
                traces = page.evaluate("() => { let c = 0; document.querySelectorAll('.js-plotly-plot').forEach(p => { if (p.data) c += p.data.length; }); return c; }")
                assert traces >= 2, f"Failed Gate G1 on {route}: {traces} traces"
                
            # Check tables
            tables = page.query_selector_all("table, .dash-table-container")
            if "min_tables" in item:
                assert len(tables) >= item["min_tables"], f"Missing tables on {route}"
                
            # Check 2026 date
            if item.get("check_2026"):
                body = page.inner_text("body")
                assert "2026" in body, f"Failed Gate G2 (stale data) on {route}"
                
        browser.close()
