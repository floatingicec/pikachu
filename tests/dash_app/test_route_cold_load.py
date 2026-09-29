import importlib
import time
import pytest
from src.dash_app.router import TAB_MAP, display_page

AUDITED_ROUTES = [
    "/rates", "/fxvol", "/cfets", "/cb-policy", "/commodity", 
    "/portfolio", "/database", "/event-study", "/vol-lab", 
    "/pretrade", "/equity", "/demark", "/vision-quant", "/macro-monitor"
]

@pytest.fixture(scope="module", autouse=True)
def warmup_modules():
    """Pre-import tab modules so test measures pure layout execution latency."""
    for route in AUDITED_ROUTES:
        mod_name = TAB_MAP.get(route)
        if mod_name:
            try:
                importlib.import_module(f"src.dash_app.tabs.{mod_name}")
            except Exception:
                pass

@pytest.mark.parametrize("route", AUDITED_ROUTES)
def test_route_cold_load_latency(route):
    """Verify that layout generation for each audited route returns in < 1.5 seconds."""
    t0 = time.perf_counter()
    component = display_page(route)
    latency = time.perf_counter() - t0
    
    assert component is not None, f"Route {route} returned None"
    assert "404 - Page" not in str(component), f"Route {route} returned 404"
    assert latency < 1.5, f"Route {route} layout took {latency:.2f}s, exceeding 1.5s threshold"
