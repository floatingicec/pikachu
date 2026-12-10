"""Zero-mock regression tests for the Cross-Tab Technical Debt & Resilience Wave."""
import importlib
from pathlib import Path

from src.dash_app.components.page_doc_banner import get_page_doc
from src.dash_app.router import TAB_MAP


REPO_ROOT = Path(__file__).resolve().parents[1]

SAMPLED_ALIASES = (
    "/sofr-monitor",
    "/skfolio",
    "/energy",
    "/cftc",
    "/pit-audit",
    "/india-rates",
    "/yield-curve",
    "/risk-parity",
    "/policy-gap",
)

GENERIC_PREFIX = "Institutional quant analytics, monitoring, and execution workbench for"


def test_sampled_alias_routes_resolve_rich_canonical_metadata():
    """Secondary alias routes must inherit rich metadata from their canonical sibling route."""
    for route in SAMPLED_ALIASES:
        doc = get_page_doc(route)
        assert isinstance(doc, dict), f"Expected dict metadata for {route}"
        assert doc.get("route") == route, f"Expected preserved route={route}, got {doc.get('route')}"
        assert doc.get("title"), f"Expected non-empty title for {route}"
        desc = doc.get("description", "")
        assert desc, f"Expected non-empty description for {route}"
        assert GENERIC_PREFIX not in desc, (
            f"Route {route} still resolved to generic boilerplate metadata: {desc!r}"
        )
        sources = doc.get("information_sources") or doc.get("sources") or []
        assert len(sources) > 0, f"Expected non-empty information_sources/sources for {route}"


def test_all_tab_map_routes_resolve_non_generic_metadata():
    """Every route registered in router.TAB_MAP should resolve to rich canonical metadata."""
    generic_routes = []
    for route in TAB_MAP:
        doc = get_page_doc(route)
        desc = doc.get("description", "")
        if GENERIC_PREFIX in desc or not desc:
            generic_routes.append((route, desc))
    assert not generic_routes, f"Routes still falling back to generic metadata: {generic_routes}"


def test_perspective_bridge_has_offline_and_timeout_guards():
    """Perspective loader must short-circuit offline and cap CDN hangs at 4000ms."""
    src = (REPO_ROOT / "assets" / "perspective_bridge.js").read_text(encoding="utf-8")
    assert "navigator.onLine === false" in src
    assert "Promise.race" in src
    assert "4000" in src
    assert "clearTimeout" in src


def test_no_static_2024_06_28_date_defaults_remain():
    """cb_policy_tab and curve_hub_tab must not ship stale 2024-06-28 fallback defaults."""
    cb_src = (REPO_ROOT / "src" / "dash_app" / "tabs" / "cb_policy_tab.py").read_text(encoding="utf-8")
    ch_src = (REPO_ROOT / "src" / "dash_app" / "tabs" / "curve_hub_tab.py").read_text(encoding="utf-8")
    assert "2024-06-28" not in cb_src
    assert "2024-06-28" not in ch_src

    curve_hub_tab = importlib.import_module("src.dash_app.tabs.curve_hub_tab")
    snap = curve_hub_tab._benchmark_snapshot()
    assert isinstance(snap, dict)
    assert snap.get("tenor_rates")


def test_banner_toast_and_narrow_navbar_css_rules():
    """Banner toast must anchor at bottom: 68px and narrow navbar CSS must hide Ctrl+K kbd."""
    toast_js = (REPO_ROOT / "assets" / "doc_banner_toggle.js").read_text(encoding="utf-8")
    assert "existing.style.bottom = '68px'" in toast_js
    assert "existing.style.top = '66px'" not in toast_js

    layout_py = (REPO_ROOT / "src" / "dash_app" / "layout.py").read_text(encoding="utf-8")
    assert "stitch-cmd-search-wrapper" in layout_py

    theme_css = (REPO_ROOT / "assets" / "obsidian_voltage_theme.css").read_text(encoding="utf-8")
    assert "@media (max-width: 1120px)" in theme_css
    assert ".stitch-cmd-search-wrapper" in theme_css
