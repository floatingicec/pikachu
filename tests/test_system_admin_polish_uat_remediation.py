# -*- coding: utf-8 -*-
"""Zero-mock UAT remediation tests for System Admin routes (/llm-profiles, /logs, /recreate) & global polish."""

from __future__ import annotations

import json
from pathlib import Path

from dash import dash_table, dcc

from src.dash_app.components.page_doc_banner import get_page_doc
from src.dash_app.tabs import llm_profiles_tab, recreate_tab, system_logs_tab


def _find_by_id(node, target_id: str):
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


def _flatten_text(node) -> str:
    if node is None:
        return ""
    if isinstance(node, (str, int, float, bool)):
        return str(node)
    if isinstance(node, (list, tuple)):
        return " ".join(_flatten_text(x) for x in node)
    children = getattr(node, "children", None)
    return _flatten_text(children) if children is not None else ""


def test_page_metadata_zero_generic_boilerplate_and_llm_profiles():
    """Verify zero generic boilerplate entries remain in config/page_metadata.json."""
    meta_path = Path("config/page_metadata.json")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    for route, entry in meta.items():
        desc = str(entry.get("description", ""))
        srcs = " ".join(str(x) for x in (entry.get("sources", []) or []))
        assert "analytics, monitoring and institutional workflows." not in desc, route
        assert "Canonical Market Store / DAO Registry" not in srcs, route

    lp_doc = get_page_doc("/llm-profiles")
    assert "LLM PROFILES" in lp_doc["live_badge"]
    assert "config/llm_profiles.json" in " ".join(lp_doc["information_sources"])


def test_global_css_and_responsive_navbar():
    """Verify global .text-light / DataTable filter dark rules and responsive navbar search input."""
    css_txt = Path("assets/obsidian_voltage_theme.css").read_text(encoding="utf-8")
    assert ".dash-table-container .dash-filter input" in css_txt
    assert ".text-light" in css_txt

    layout_txt = Path("src/dash_app/layout.py").read_text(encoding="utf-8")
    assert '"width": "460px"' not in layout_txt
    assert ('"maxWidth": "400px"' in layout_txt) or ('"maxWidth": "380px"' in layout_txt)


def test_llm_profiles_uses_dark_datatable_without_wasm():
    """Verify /llm-profiles Diagnostics tab renders Dash DataTable without PerspectiveDataTable,
    and catalog re-renders with value=None do not hijack active_tab into tab-editor."""
    from unittest.mock import MagicMock, patch
    import dash

    tree = llm_profiles_tab.layout()
    env_tbl = _find_by_id(tree, "llm-env-keys-table")
    assert isinstance(env_tbl, dash_table.DataTable)
    tab_src = Path("src/dash_app/tabs/llm_profiles_tab.py").read_text(encoding="utf-8")
    assert "PerspectiveDataTable" not in tab_src

    mock_ctx = MagicMock()
    mock_ctx.triggered = [
        {"prop_id": '{"index":"OpenAI GPT-4o (Production)","type":"btn-edit-profile"}.n_clicks', "value": None},
        {"prop_id": '{"index":"Gemini","type":"btn-edit-profile"}.n_clicks', "value": None},
    ]
    mock_ctx.triggered_id = None
    with patch("src.dash_app.tabs.llm_profiles_tab.callback_context", mock_ctx):
        res = llm_profiles_tab.populate_form(None, None, None, [None, None])
        assert len(res) == 13 and all(item is dash.no_update for item in res)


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

    # Both 3-arg and 5-arg signatures work cleanly
    rows_3, _ = system_logs_tab.update_logs_view(0, 0, "INFO")
    assert len(rows_3) == 1
    rows_5, _ = system_logs_tab.update_logs_view(0, 0, "ALL", "system_audit.log", "100")
    assert len(rows_5) == 1 and "Audit OK" in rows_5[0]["message"]


def test_recreate_tab_badges_copy_id_and_guide_typos():
    """Verify /recreate uses explicit copy ID, non-empty line/KB badges, and clean guide headings."""
    tree = recreate_tab.layout()
    copy_btn = _find_by_id(tree, "recreate-copy-btn")
    assert isinstance(copy_btn, dcc.Clipboard)
    txt = _flatten_text(tree)
    assert "lines" in txt and "KB" in txt

    guide_txt = Path("docs/RECREATION_GUIDE.md").read_text(encoding="utf-8")
    assert "\nefresh_readiness_badges" not in guide_txt
    assert "`refresh_readiness_badges`" in guide_txt
    assert guide_txt.index("### 8.3") < guide_txt.index("### 8.4")
