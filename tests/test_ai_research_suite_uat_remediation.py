# -*- coding: utf-8 -*-
"""Zero-mock UAT remediation tests for AI & Research tabs (/llm, /research-rag, /ai-reference, /obsidian)."""

from __future__ import annotations

import dash
from dash import html
import dash_bootstrap_components as dbc

from src.dash_app.components.page_doc_banner import get_page_doc
from src.dash_app.tabs import (
    ai_reference_library_tab,
    llm_tab,
    obsidian_tab,
    research_rag_tab,
)


def _flatten_text(node) -> str:
    if node is None:
        return ""
    if isinstance(node, (str, int, float, bool)):
        return str(node)
    if isinstance(node, (list, tuple)):
        return " ".join(_flatten_text(item) for item in node)
    parts = []
    if hasattr(node, "data") and isinstance(getattr(node, "data"), list):
        parts.append(str(getattr(node, "data")))
    children = getattr(node, "children", None)
    if children is not None:
        parts.append(_flatten_text(children))
    return " ".join(p for p in parts if p)


def test_page_metadata_ai_research_clean_and_accurate():
    """Verify domain pills, single-numbered steps, and accurate metadata across all 4 routes."""
    expected_badges = {
        "/llm": "AI ASSISTANT",
        "/research-rag": "RAG PIPELINE",
        "/ai-reference": "STATIC REFERENCE",
        "/obsidian": "VAULT SYNC",
    }
    for route, prefix in expected_badges.items():
        doc = get_page_doc(route)
        assert prefix in doc["live_badge"]
        assert doc["pills"][0][0] == "SOURCE"
        for step in doc["how_to_steps"]:
            assert not step.lstrip().startswith(("1.", "2.", "3."))

    rag_doc = get_page_doc("/research-rag")
    assert "<5ms" not in " ".join(rag_doc["how_to_steps"])
    airl_doc = get_page_doc("/ai-reference")
    assert "repositories" in airl_doc["description"].lower()
    assert "LaTeX" not in " ".join(airl_doc["how_to_steps"])
    obs_doc = get_page_doc("/obsidian")
    assert "Markdown" in obs_doc["description"]
    assert "presentation decks" not in " ".join(obs_doc["how_to_steps"])


def test_llm_tab_zero_mock_blotter_empty_submit_and_profile_tuple():
    """Verify 6-tuple no_update return, empty-query validation, and zero-mock profile blotter."""
    res_none = llm_tab.switch_profile_in_chat(None)
    assert isinstance(res_none, tuple) and len(res_none) == 6
    assert all(item is dash.no_update for item in res_none)

    empty_blotter = llm_tab._render_profiles_blotter([])
    assert isinstance(empty_blotter, dbc.Alert)
    assert "OpenAI-Primary" not in _flatten_text(empty_blotter)

    # Invoke handle_llm_chat directly without dash trigger -> clean welcome state + status
    display, input_out, status_out, hist = llm_tab.handle_llm_chat(
        None, None, None, "openai", "gpt-4o", 0.3, "", 2048, "", "", None, []
    )
    assert isinstance(display, list) and len(display) == 1
    assert "Ready for macro" in str(status_out)
    assert hist == []


def test_research_rag_tab_live_coverage_filters_and_citations():
    """Verify live SidecarStore coverage table (no 2024 mock rows), filters, and citation anchors."""
    docs = research_rag_tab.get_sidecar_store().list_documents()
    cov_widget = research_rag_tab._render_live_coverage_table()
    if docs:
        cov_text = _flatten_text(cov_widget)
        assert docs[0]["doc_name"] in cov_text
        assert "Jan Hatzius" not in cov_text

    planner = research_rag_tab.get_query_planner()
    rag_resp = planner.execute_rag(
        "US inflation CPI shelter",
        top_sources=3,
        strategist_id="all",
        region="US",
        topic="Inflation",
    )
    assert rag_resp.execution_plan["region"] == "US"
    assert rag_resp.execution_plan["topic"] == "Inflation"
    if rag_resp.citations:
        assert "#rag-citation-1" in rag_resp.answer_text

    out_panel = research_rag_tab.execute_rag_query(
        1, "US inflation CPI", "US", "Inflation", "90", "all"
    )
    out_str = str(out_panel)
    if rag_resp.citations:
        assert "rag-citation-1" in out_str


def test_ai_reference_filters_search_and_clickable_links():
    """Verify keyword search + status/category filtering and real HTML anchor links."""
    projects = ai_reference_library_tab.github_reference_projects()
    matched = ai_reference_library_tab.filter_reference_projects(
        projects, category="Quant Data Infrastructure", query="DataFrame", status="Architecture reference"
    )
    assert len(matched) == 1 and matched[0]["name"] == "ArcticDB"

    panel = ai_reference_library_tab.update_airl_table(
        "Quant Research Platform", "QuantGPT", "Primary reference"
    )
    rendered = str(panel)
    assert "Showing 1 of" in _flatten_text(panel)
    assert "[QuantGPT](https://" not in rendered
    assert "https://github.com/Miasyster/QuantGPT" in rendered


def test_obsidian_tab_preview_missing_path_and_regex_safe_filter():
    """Verify regex-safe filtering, missing vault alert, note Markdown preview, and path guard."""
    records_safe, sel_safe, status_safe = obsidian_tab.refresh_vault_manifest(
        1, "[unclosed-regex", 0, "data/obsidian_vault"
    )
    assert isinstance(records_safe, list)

    records_miss, sel_miss, status_miss = obsidian_tab.refresh_vault_manifest(
        1, None, 0, "data/nonexistent_vault_uat_check"
    )
    assert records_miss == []
    assert sel_miss == []
    assert "not found" in _flatten_text(status_miss).lower()

    full_df = obsidian_tab._get_vault_manifest("data/obsidian_vault")
    if not full_df.empty:
        rows = full_df.to_dict("records")
        preview = obsidian_tab.preview_selected_obsidian_note([0], rows, "data/obsidian_vault")
        preview_txt = _flatten_text(preview)
        assert rows[0]["Artifact Name"] in preview_txt

    # Containment guard rejects path traversal attempts
    bad_preview = obsidian_tab.preview_selected_obsidian_note(
        [0],
        [{"Artifact Name": "../../config/page_metadata.json", "Category": "Test"}],
        "data/obsidian_vault",
    )
    assert "unavailable" in _flatten_text(bad_preview).lower()
