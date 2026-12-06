# -*- coding: utf-8 -*-
"""Regression tests for Pack A (P0 light-theme & safety fixes) and Pack B (P1 chrome cohesion)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import plotly.utils

ROOT = Path(__file__).resolve().parents[2]


def test_custom_theme_css_is_tokenized_without_dark_locks_or_blur_jump():
    css = (ROOT / "assets" / "custom_theme.css").read_text(encoding="utf-8")

    # Duplicate Google Fonts @import removed
    assert "fonts.googleapis.com" not in css

    # No GPU-heavy blur or vertical card hover jump
    assert "translateY(-2px)" not in css
    assert "backdrop-filter: blur(10px)" not in css

    # Dropdowns, labels, and DataTable headers must NOT lock to hardcoded dark hexes
    assert "background-color: #141419 !important" not in css
    assert "background-color: #1e293b !important" not in css
    assert "color: #e4e4e7 !important" not in css
    assert "color: #9fbcd9 !important" not in css
    assert "var(--bg-secondary)" in css
    assert "var(--text-primary)" in css
    assert "var(--text-muted)" in css


def test_theme_switcher_hooks_plotly_newplot_annotations_and_live_clock():
    js = (ROOT / "assets" / "theme_switcher.js").read_text(encoding="utf-8")
    assert "window.Plotly.newPlot =" in js
    assert "window.Plotly.react =" in js
    assert "annotations[" in js
    assert "textfont.color" in js
    assert "stitch-live-utc" in js
    assert "stitch-live-est" in js


def test_sync_book_regex_excludes_mutating_add_update_buttons():
    js = (ROOT / "assets" / "doc_banner_toggle.js").read_text(encoding="utf-8")
    # Must exclude mutating terms like update/add/create/switch/connect
    assert "update" in js
    assert "add|create|edit|submit|apply|update" in js
    # Must NOT match generic "update" as a refresh target
    assert "reload|sync|update" not in js
    # Theme-aware toast (no hardcoded dark navy #0f172a)
    assert "#0f172a" not in js
    # Live freshness ticker present
    assert "data-banner-mounted-at" in js


def test_execution_hud_cleared_from_top_search_and_theme_tokenized():
    js = (ROOT / "assets" / "execution_hud.js").read_text(encoding="utf-8")
    assert "bottom: 18px;" in js
    assert "top: 14px;" not in js
    assert "var(--bg-card" in js
    assert "var(--accent-gold" in js


def test_no_invalid_akar_icons_remain_across_tabs_and_components():
    invalid = {
        "akar-icons:cpu",
        "akar-icons:sliders",
        "akar-icons:sliders-horizontal",
        "akar-icons:radar",
        "akar-icons:flask",
        "akar-icons:random",
        "akar-icons:dollar",
        "akar-icons:graph",
        "akar-icons:trend-up",
        "akar-icons:robot",
        "akar-icons:server",
    }
    icon_re = re.compile(r'icon\s*=\s*["\'](akar-icons:[a-z0-9-]+)["\']')
    hits = []
    for p in (ROOT / "src" / "dash_app").rglob("*.py"):
        if "__pycache__" in p.parts:
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        for m in icon_re.findall(txt):
            if m in invalid:
                hits.append(f"{p.name}: {m}")
    assert hits == [], f"Invalid akar-icons found: {hits}"


def test_page_doc_banner_compact_single_row_synced_breadcrumbs_and_real_freshness():
    from src.dash_app.components.page_doc_banner import render_page_doc_banner

    expectations = {
        "/macro-monitor": "MACRO & POLICY",
        "/rates": "RATES & LIQUIDITY",
        "/fxvol": "FX, EQUITIES & CMDTY",
        "/signal-radar": "SIGNALS & EVIDENCE",
        "/backtest": "PRICING, BACKTEST & BOOK",
        "/ai-command": "AI & QUANT RESEARCH",
        "/database": "DATA & SYSTEM OPS",
    }
    for route, expected_group in expectations.items():
        banner = render_page_doc_banner(route)
        # Single-row ribbon + collapsible drawer (2 direct children, no always-visible 2nd row)
        assert len(banner.children) == 2, f"Expected compact 2-child wrapper on {route}"
        serialized = json.dumps(banner, cls=plotly.utils.PlotlyJSONEncoder)
        assert expected_group in serialized, f"{route} breadcrumb should sync to {expected_group}"
        assert "4s ago" not in serialized, f"Hardcoded '4s ago' still present on {route}"
        assert "data-banner-mounted-at" in serialized


def test_layout_uses_live_clock_ids_and_real_dao_latency():
    from src.dash_app import layout

    header_children, sidebar_card = layout.update_datafeed_status("/", 0)
    hdr_json = json.dumps(header_children, cls=plotly.utils.PlotlyJSONEncoder)
    card_json = json.dumps(sidebar_card, cls=plotly.utils.PlotlyJSONEncoder)
    assert "NY4 " not in hdr_json
    assert "DAO " in hdr_json
    assert "22:14:08" not in card_json
    assert "stitch-live-utc" in card_json
    assert "stitch-live-est" in card_json

    root_json = json.dumps(layout.get_layout(), cls=plotly.utils.PlotlyJSONEncoder)
    assert '"#cbd5e1"' not in root_json
    assert "68px" in root_json
    assert '"sidebar-client-sync-output"' in root_json


def test_pack_c_vendored_css_lazy_fonts_and_clientside_sidebar_sync():
    assert (ROOT / "assets" / "00_bootstrap_cyborg.min.css").stat().st_size > 100_000
    assert (ROOT / "assets" / "01_mantine_core.min.css").stat().st_size > 100_000

    css = (ROOT / "assets" / "obsidian_voltage_theme.css").read_text(encoding="utf-8")
    # Only core Inter + JetBrains Mono loaded eagerly via @import
    import_lines = [ln for ln in css.splitlines() if ln.strip().startswith("@import")]
    assert len(import_lines) == 1
    assert "Newsreader" not in import_lines[0]
    assert "#stitch-route-progress" in css
    assert "stitch-filter-match-open" in css

    js = (ROOT / "assets" / "theme_switcher.js").read_text(encoding="utf-8")
    assert "THEME_FONT_URLS" in js
    assert "window.PikachuSidebar" in js
    assert "window.PikachuRouteProgress" in js

    from src.dash_app import layout
    assert layout._STATUS_CACHE_TTL_SEC >= 30.0


def test_pack_d_flagship_tab_polish_contracts():
    bt_src = (ROOT / "src" / "dash_app" / "tabs" / "backtest_tab.py").read_text(encoding="utf-8")
    assert "bt-matrix-lazy-host" in bt_src
    assert "className='h-100'" in bt_src

    fxv_src = (ROOT / "src" / "dash_app" / "tabs" / "fxvol_tab.py").read_text(encoding="utf-8")
    assert "dcc.Dropdown(id='fxv-ev-types'" in fxv_src
    assert "fxv-ev-preset-cb" in fxv_src

    rates_src = (ROOT / "src" / "dash_app" / "tabs" / "rates_tab.py").read_text(encoding="utf-8")
    assert "stitch-kpi-card h-100" in rates_src

    db_src = (ROOT / "src" / "dash_app" / "tabs" / "database_tab.py").read_text(encoding="utf-8")
    assert '"textAlign": "right"' in db_src
    assert '"minWidth": "165px"' in db_src

    mm_src = (ROOT / "src" / "dash_app" / "tabs" / "macro_monitor_tab.py").read_text(encoding="utf-8")
    assert "Unified unified_dao" not in mm_src
    assert "var(--accent-red)" in mm_src

    sr_src = (ROOT / "src" / "dash_app" / "tabs" / "signal_radar_tab.py").read_text(encoding="utf-8")
    assert "Row-Normalized" in sr_src
    assert "zmin=-1.0" in sr_src
    assert "param_summary" in sr_src
