# -*- coding: utf-8 -*-
"""Behavioral contract tests for global app shell, route metadata, logs, and admin utilities.

Consolidates real behavioral invariants from legacy sprint UAT files while dropping
brittle CSS/JS/source-text grep assertions.
"""
from __future__ import annotations

import json

import dash
from dash import no_update
import dash_mantine_components as dmc

from src.dash_app import layout as app_layout
from src.dash_app.components import copilot_widget, page_doc_banner
from src.dash_app.router import TAB_MAP
from src.dash_app.tabs import page_editor_tab, pdf_to_md_tab, system_logs_tab

GENERIC_PREFIX = "Institutional quant analytics, monitoring, and execution workbench for"


def _find_by_id(node, target_id):
    if getattr(node, "id", None) == target_id:
        return node
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for child in children:
            found = _find_by_id(child, target_id)
            if found is not None:
                return found
    elif children is not None:
        return _find_by_id(children, target_id)
    return None


def _flatten_text(node) -> str:
    if node is None:
        return ""
    if isinstance(node, (str, int, float, bool)):
        return str(node)
    if isinstance(node, (list, tuple)):
        return " ".join(_flatten_text(x) for x in node)
    children = getattr(node, "children", None)
    return _flatten_text(children) if children is not None else ""


def test_all_tab_map_routes_resolve_non_generic_metadata():
    """Every route registered in router.TAB_MAP must resolve to rich canonical metadata."""
    generic_routes = []
    for route in TAB_MAP:
        doc = page_doc_banner.get_page_doc(route)
        desc = doc.get("description", "")
        if GENERIC_PREFIX in desc or not desc:
            generic_routes.append((route, desc))
    assert not generic_routes, f"Routes missing rich metadata: {generic_routes}"


def test_command_palette_and_copilot_drawer_layout():
    """Verify command palette navigation and bounded viewport copilot drawer layout."""
    opts = app_layout._build_command_palette_options()
    assert len(opts) >= 50
    assert any(o["value"] == "/rates" for o in opts)
    assert app_layout.navigate_from_command_search("/rates") == ("/rates", None)
    assert app_layout.navigate_from_command_search(None) == (no_update, no_update)

    tree = app_layout.get_layout()
    cmd_sel = _find_by_id(tree, "global-cmd-search-select")
    assert cmd_sel is not None and cmd_sel.searchable is True

    drawer = copilot_widget.render_copilot_drawer(initial_sessions=[], initial_messages=[])
    assert isinstance(drawer, dmc.Drawer)
    assert drawer.styles["content"]["maxHeight"] == "100vh"
    history_box = _find_by_id(drawer, "copilot-chat-history")
    assert history_box is not None and history_box.style.get("minHeight") == "0"


def test_system_logs_ansi_strip_traceback_cap_and_filters(tmp_path, monkeypatch):
    """Verify ANSI stripping, traceback line capping, and 3-arg + 5-arg update_logs_view."""
    ansi_raw = "\x1b[32m2026-12-03 01:15:17.620\x1b[0m | \x1b[1mINFO    \x1b[0m | waitress:serve:1 - Server OK"
    parsed = system_logs_tab.parse_log_line(ansi_raw)
    assert parsed is not None
    assert "\x1b" not in parsed["timestamp"] and "\x1b" not in parsed["message"]
    assert parsed["level"] == "INFO"

    audit_log = tmp_path / "system_audit.log"
    err_log = tmp_path / "dash_err.log"
    audit_log.write_text("2026-12-03 01:00:00.000 | INFO     | app.main:1 - Audit OK\n", encoding="utf-8")
    tb_lines = ["2026-12-03 01:00:05.000 | ERROR    | app.worker:2 - Job crashed"]
    tb_lines.extend([f"    line_{i}" for i in range(12)])
    err_log.write_text("\n".join(tb_lines) + "\n", encoding="utf-8")

    monkeypatch.setattr(system_logs_tab, "LOG_SOURCES", [audit_log, err_log])
    recs, _ = system_logs_tab.fetch_structured_logs(max_lines_per_file=200, source_filter="dash_err.log")
    assert len(recs) == 1
    assert "additional traceback lines truncated" in recs[0]["message"]

    rows_3, _ = system_logs_tab.update_logs_view(0, 0, "INFO")
    assert len(rows_3) == 1
    rows_5, _ = system_logs_tab.update_logs_view(0, 0, "ALL", "system_audit.log", "100")
    assert len(rows_5) == 1 and "Audit OK" in rows_5[0]["message"]


def test_pdf_parser_url_guard_and_page_editor_non_destructive_save(tmp_path, monkeypatch):
    """Verify PDF URL guard rejects non-http schemes and page editor preserves metadata keys."""
    out_bad, _, hist_bad = pdf_to_md_tab.parse_document(
        None, 1, None, "ch", "auto", "ftp://invalid.local/doc.pdf"
    )
    assert "valid http://" in _flatten_text(out_bad)
    assert hist_bad is dash.no_update

    temp_meta = tmp_path / "page_metadata.json"
    seed = {
        "/nfp-nowcast": {
            "route": "/nfp-nowcast",
            "title": "NFP Nowcast & Calibration",
            "group_id": "macro",
            "group_label": "ANALYSIS: MACRO CONTEXT",
            "live_badge": "PIT MACRO · FRED CACHE",
            "pills": [["SOURCE", "FRED / BLS PIT"]],
            "description": "Nowcast macro payrolls.",
            "sources": ["FRED"],
            "calc_method": "RidgeCV",
            "steps": ["Inspect release banner."],
            "how_to_steps": ["Inspect release banner."],
        }
    }
    temp_meta.write_text(json.dumps(seed, indent=2), encoding="utf-8")
    monkeypatch.setattr(page_doc_banner, "PAGE_META_FILE", str(temp_meta))

    assert "cannot be blank" in _flatten_text(
        page_editor_tab.handle_save(1, "/nfp-nowcast", "", "Valid desc", "FRED", "RidgeCV", "Step A")
    )
    ok = page_editor_tab.handle_save(
        1, "/nfp-nowcast", "NFP Nowcast Updated", "Updated summary.", "FRED\nBLS", "RidgeCV", "1. Step one.\n2. Step two."
    )
    assert "Successfully saved" in _flatten_text(ok)
    saved = json.loads(temp_meta.read_text(encoding="utf-8"))["/nfp-nowcast"]
    assert saved["live_badge"] == "PIT MACRO · FRED CACHE"
    assert saved["how_to_steps"] == ["Step one.", "Step two."]
