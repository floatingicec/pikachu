# -*- coding: utf-8 -*-
"""Zero-mock UAT remediation tests for Global App Shell & Shared Controls."""

from __future__ import annotations

from pathlib import Path

from dash import no_update
import dash_mantine_components as dmc

from src.dash_app import layout as app_layout
from src.dash_app.components import copilot_widget, page_doc_banner


def _find_by_id(node, target_id):
    if getattr(node, "id", None) == target_id:
        return node
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for c in children:
            found = _find_by_id(c, target_id)
            if found is not None:
                return found
    elif children is not None:
        return _find_by_id(children, target_id)
    return None


def test_copilot_widget_no_mojibake_and_pinned_input_flex():
    """Verify copilot_widget has clean UTF-8 characters and bounded viewport flex drawer styling."""
    src_text = Path("src/dash_app/components/copilot_widget.py").read_text(encoding="utf-8")
    for bad in ("ðŸ", "â€”", "â­", "ï¸\u00a0"):
        assert bad not in src_text, f"Mojibake marker {bad!r} found"

    drawer = copilot_widget.render_copilot_drawer(initial_sessions=[], initial_messages=[])
    assert isinstance(drawer, dmc.Drawer)
    assert drawer.styles["content"]["maxHeight"] == "100vh"
    assert drawer.styles["body"]["minHeight"] == "0"
    history_box = _find_by_id(drawer, "copilot-chat-history")
    assert history_box is not None and history_box.style.get("minHeight") == "0"


def test_layout_command_palette_and_sidebar_controls():
    """Verify Ctrl+K searchable command palette, sidebar toggle icon, and non-truncated labels."""
    opts = app_layout._build_command_palette_options()
    assert len(opts) >= 50
    assert any(o["value"] == "/rates" for o in opts)

    dest, cleared = app_layout.navigate_from_command_search("/rates")
    assert dest == "/rates" and cleared is None
    unchanged = app_layout.navigate_from_command_search(None)
    assert unchanged == (no_update, no_update)

    tree = app_layout.get_layout()
    cmd_sel = _find_by_id(tree, "global-cmd-search-select")
    assert cmd_sel is not None and cmd_sel.searchable is True

    layout_src = Path("src/dash_app/layout.py").read_text(encoding="utf-8")
    assert "akar-icons:three-line-horizontal" in layout_src
    assert "Classic Accordion (260px)" in layout_src


def test_banner_action_buttons_and_js_assets_wired():
    """Verify EXPORT, SYNC BOOK, F9 carry explicit IDs/attributes and JS bindings exist."""
    banner = page_doc_banner.render_page_doc_banner("/nfp-nowcast")
    export_btn = _find_by_id(banner, {"type": "stitch-export-btn", "index": "nfp_nowcast"})
    sync_btn = _find_by_id(banner, {"type": "stitch-sync-btn", "index": "nfp_nowcast"})
    f9_btn = _find_by_id(banner, {"type": "stitch-f9-btn", "index": "nfp_nowcast"})

    assert export_btn is not None and getattr(export_btn, "data-banner-action", None) == "export"
    assert sync_btn is not None and getattr(sync_btn, "data-banner-action", None) == "sync"
    assert f9_btn is not None and getattr(f9_btn, "data-banner-action", None) == "f9"

    nav_js = Path("assets/copilot_nav.js").read_text(encoding="utf-8")
    assert "=== 'j'" in nav_js and "=== 'k'" in nav_js
    assert "#copilot-send-btn" in nav_js

    banner_js = Path("assets/doc_banner_toggle.js").read_text(encoding="utf-8")
    for token in ("stitch-action-toast", "runBannerExport", "runBannerSync", "runBannerF9", "F9"):
        assert token in banner_js
