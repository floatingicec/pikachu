# -*- coding: utf-8 -*-
"""TDD Test Suite for Option 1 Left-Panel Rearrangement:
Trader's Workflow Order (7 groups, 100% of 55 sub-links + Home retained) + 3-Zone Sticky Panel.
"""

from __future__ import annotations

import json
import plotly.utils
import pytest

from src.dash_app import layout


EXPECTED_ALL_55_SUB_PATHS = {
    # Macro & Policy (6)
    "/macro-monitor",
    "/macro-surprise",
    "/nfp-nowcast",
    "/cb-policy",
    "/macro-scoring",
    "/cross-asset",
    # Rates & Liquidity (6)
    "/rates",
    "/curve-hub",
    "/singapore-rates",
    "/interbank-liquidity",
    "/bond-issuance",
    "/rates-rv",
    # FX, Equities & Commodities (9)
    "/fxvol",
    "/fx-carry",
    "/cfets",
    "/bfix",
    "/equity",
    "/korea-flows",
    "/commodity",
    "/cta",
    "/demark",
    # Signals & Evidence (8)
    "/trade-scanner",
    "/signal-radar",
    "/funnel",
    "/seasonality",
    "/event-study",
    "/pretrade",
    "/data-analysis",
    "/vision-quant",
    # Pricing, Backtest & Book (8)
    "/portfolio",
    "/xva",
    "/quantlib",
    "/vol-lab",
    "/trade-expression",
    "/scenario",
    "/monte-carlo",
    "/backtest",
    # AI & Quant Research (9)
    "/ai-command",
    "/llm",
    "/tagents",
    "/research-rag",
    "/quantamental",
    "/kronos",
    "/modelling",
    "/obsidian",
    "/ai-reference",
    # Data & System Ops (9)
    "/database",
    "/data-ingestion",
    "/curve-monitor",
    "/variable-workshop",
    "/llm-profiles",
    "/pdf-parser",
    "/page-editor",
    "/logs",
    "/recreate",
}


def test_seven_workflow_groups_ordered_and_retain_all_55_function_links():
    group_values = [g["value"] for g in layout.SIDEBAR_GROUPS]
    assert group_values == [
        "macro-policy",
        "rates-liquidity",
        "fx-markets",
        "signals-evidence",
        "pricing-book",
        "ai-research",
        "data-ops",
    ]

    all_paths = [href for g in layout.SIDEBAR_GROUPS for _lbl, href, _ico in g["links"]]
    assert len(all_paths) == 55, f"Expected 55 sub-links with zero duplicates, got {len(all_paths)}"
    assert set(all_paths) == EXPECTED_ALL_55_SUB_PATHS

    # Every group has a registered icon in GROUP_ICONS
    for val in group_values:
        assert val in layout.GROUP_ICONS


def test_rescued_trading_models_placed_in_domain_workflow_groups():
    by_group = {
        g["value"]: {href for _lbl, href, _ico in g["links"]}
        for g in layout.SIDEBAR_GROUPS
    }
    assert {"/fx-carry", "/cta", "/demark"}.issubset(by_group["fx-markets"])
    assert {"/curve-hub", "/rates-rv", "/bond-issuance"}.issubset(by_group["rates-liquidity"])
    assert {"/portfolio", "/xva", "/vol-lab", "/quantlib", "/backtest"}.issubset(by_group["pricing-book"])
    assert "/cross-asset" in by_group["macro-policy"]
    assert "/modelling" in by_group["ai-research"]
    assert "/llm-profiles" in by_group["data-ops"]


def test_three_zone_sticky_sidebar_structure_in_layout():
    root = layout.get_layout()
    serialized = json.dumps(root, cls=plotly.utils.PlotlyJSONEncoder)

    # Zone 1 (Pinned top header + Quick Filter) & Store for ★ Pinned routes
    assert '"id": "sidebar-top-zone"' in serialized
    assert '"id": "sidebar-quick-filter"' in serialized
    assert '"id": "sidebar-pins-store"' in serialized

    # Zone 3 (Sticky docked footer outside ScrollArea)
    assert "stitch-sidebar-sticky-footer" in serialized

    # Ensure ScrollArea wraps #sidebar-nav ONLY, not #theme-selector / #sidebar-mode-selector
    def _find_by_id(node, target_id):
        if isinstance(node, dict):
            props = node.get("props", {})
            if props.get("id") == target_id:
                return node
            children = props.get("children")
            if isinstance(children, list):
                for ch in children:
                    found = _find_by_id(ch, target_id)
                    if found is not None:
                        return found
            elif isinstance(children, dict):
                return _find_by_id(children, target_id)
        return None

    tree = json.loads(serialized)
    sidebar_node = _find_by_id(tree, "app-sidebar")
    assert sidebar_node is not None
    scroll_area = _find_by_id(sidebar_node, "sidebar-scroll-area")
    assert scroll_area is not None, "Expected dedicated #sidebar-scroll-area for middle navigation zone"
    scroll_str = json.dumps(scroll_area)
    assert '"id": "sidebar-nav"' in scroll_str
    assert '"id": "theme-selector"' not in scroll_str, "Sticky footer controls must sit outside #sidebar-scroll-area"
    assert '"id": "sidebar-mode-selector"' not in scroll_str


def test_quick_filter_and_pinned_favorites_across_modes():
    for mode in ("foldable", "accordion", "expanded"):
        filtered = layout.update_active_nav("/rates", mode, "Carry", ["/macro-monitor", "/fxvol"])
        filtered_str = json.dumps(filtered, cls=plotly.utils.PlotlyJSONEncoder)
        assert "/fx-carry" in filtered_str
        # Unrelated items like PDF Parser should be filtered out when searching "Carry"
        assert "/pdf-parser" not in filtered_str

    # Default empty filter renders PINNED section and all 55 links in stable pin order
    unfiltered = layout.update_active_nav("/", "expanded", "", ["/portfolio", "/macro-monitor"])
    unfiltered_str = json.dumps(unfiltered, cls=plotly.utils.PlotlyJSONEncoder)
    assert "PINNED" in unfiltered_str
    assert unfiltered_str.index("/portfolio") < unfiltered_str.index("/macro-monitor")
    for p in ("/macro-monitor", "/portfolio", "/recreate", "/xva"):
        assert p in unfiltered_str


def test_sidebar_icons_valid_and_no_duplicate_pinned_star():
    invalid_akar = {
        "akar-icons:radar",
        "akar-icons:flask",
        "akar-icons:random",
        "akar-icons:sliders",
        "akar-icons:dollar",
        "akar-icons:graph",
        "akar-icons:trend-up",
        "akar-icons:robot",
        "akar-icons:cpu",
        "akar-icons:server",
    }
    used_icons = {ico for g in layout.SIDEBAR_GROUPS for _lbl, _href, ico in g["links"]}
    used_icons.update(layout.GROUP_ICONS.values())
    assert used_icons.isdisjoint(invalid_akar), f"Invalid Iconify icons found: {used_icons & invalid_akar}"

    hover_str = json.dumps(layout._build_hover_nav("/", "", ["/macro-monitor"]), cls=plotly.utils.PlotlyJSONEncoder)
    assert '"PINNED"' in hover_str
    assert '"★ PINNED"' not in hover_str
    assert '"\\u2605 PINNED"' not in hover_str
