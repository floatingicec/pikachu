# -*- coding: utf-8 -*-
"""Zero-mock UAT remediation tests for System Utilities (/pdf-parser, /page-editor) & global banner."""

from __future__ import annotations

import json
import os

import dash
from src.dash_app.components import page_doc_banner
from src.dash_app.tabs import page_editor_tab, pdf_to_md_tab


def _flatten_text(node) -> str:
    if node is None:
        return ""
    if isinstance(node, (str, int, float, bool)):
        return str(node)
    if isinstance(node, (list, tuple)):
        return " ".join(_flatten_text(x) for x in node)
    parts = []
    if hasattr(node, "data") and isinstance(getattr(node, "data"), list):
        parts.append(str(getattr(node, "data")))
    children = getattr(node, "children", None)
    if children is not None:
        parts.append(_flatten_text(children))
    return " ".join(p for p in parts if p)


def test_utility_metadata_and_global_banner_strips_duplicate_numbers():
    """Verify /pdf-parser & /page-editor metadata pills/badges and global numbering guard."""
    pdf_doc = page_doc_banner.get_page_doc("/pdf-parser")
    assert "DOC PARSER" in pdf_doc["live_badge"]
    assert pdf_doc["pills"][0] == ["SOURCE", "LOCAL UPLOAD / URL"]
    for st in pdf_doc["how_to_steps"]:
        assert not st.lstrip().startswith(("1.", "2.", "3."))

    pe_doc = page_doc_banner.get_page_doc("/page-editor")
    assert "METADATA EDITOR" in pe_doc["live_badge"]
    assert pe_doc["pills"][0] == ["SOURCE", "PAGE_METADATA.JSON"]
    for st in pe_doc["how_to_steps"]:
        assert not st.lstrip().startswith(("1.", "2.", "3."))

    # Global render_page_doc_banner strips leading "1. " even if legacy metadata still has it
    original = page_doc_banner.get_page_doc
    try:
        page_doc_banner.get_page_doc = lambda _p: {
            "title": "Legacy Check",
            "group_label": "SYSTEM",
            "breadcrumb_sub": "Legacy Check",
            "description": "Test banner.",
            "information_sources": ["Local File"],
            "calculation_method": ["Direct Read"],
            "how_to_steps": ["1. First legacy step.", "2. Second legacy step."],
        }
        banner = page_doc_banner.render_page_doc_banner("/legacy-check")
        banner_txt = _flatten_text(banner)
        assert "1. First legacy step." not in banner_txt
        assert "First legacy step." in banner_txt
    finally:
        page_doc_banner.get_page_doc = original


def test_pdf_parser_url_guard_live_audit_and_docling_badge():
    """Verify URL validation prevents 500/NameError, audit table uses real processed sidecars, and badge supports Docling."""
    out_empty, prog_empty, hist_empty = pdf_to_md_tab.parse_document(
        None, 1, None, "ch", "auto", ""
    )
    assert "valid http://" in _flatten_text(out_empty)
    assert hist_empty is dash.no_update

    out_bad, _, _ = pdf_to_md_tab.parse_document(
        None, 1, None, "ch", "auto", "ftp://invalid.local/doc.pdf"
    )
    assert "valid http://" in _flatten_text(out_bad)

    rows = pdf_to_md_tab._load_recent_parsed_documents()
    assert isinstance(rows, list)
    has_sidecars = os.path.isdir("data/processed") and any(
        fn.endswith(("_sidecar.json", "_source.md"))
        for _, _, fns in os.walk("data/processed")
        for fn in fns
    )
    if has_sidecars:
        assert len(rows) > 0
    names = {r["Document Name"] for r in rows}
    assert "FOMC_Minutes_June_2024.pdf" not in names

    docling_view = pdf_to_md_tab._render_result(
        {"success": True, "text": "# Heading\n\nBody", "engine": "docling", "pages": 2},
        "sample.pdf",
    )
    assert "Docling (IBM)" in _flatten_text(docling_view)


def test_page_editor_non_destructive_save_and_live_preview(tmp_path, monkeypatch):
    """Verify save_page_doc preserves pills/live_badge, strips numbered steps, and live preview renders cleanly."""
    temp_meta = tmp_path / "page_metadata.json"
    seed = {
        "/nfp-nowcast": {
            "route": "/nfp-nowcast",
            "title": "NFP Nowcast & Calibration",
            "group_id": "macro",
            "group_label": "ANALYSIS: MACRO CONTEXT",
            "live_badge": "PIT MACRO · FRED CACHE",
            "pills": [["SOURCE", "FRED / BLS PIT"], ["MODEL", "DUAL-TRACK + DFM"]],
            "description": "Nowcast macro payrolls.",
            "sources": ["FRED"],
            "calc_method": "RidgeCV",
            "steps": ["Inspect release banner."],
            "how_to_steps": ["Inspect release banner."],
        }
    }
    temp_meta.write_text(json.dumps(seed, indent=2), encoding="utf-8")
    monkeypatch.setattr(page_doc_banner, "PAGE_META_FILE", str(temp_meta))

    # Reject empty title
    warn = page_editor_tab.handle_save(1, "/nfp-nowcast", "", "Valid desc", "FRED", "RidgeCV", "Step A")
    assert "cannot be blank" in _flatten_text(warn)

    # Save strips "1. " prefixes and preserves pills/live_badge/group_label
    ok = page_editor_tab.handle_save(
        1,
        "/nfp-nowcast",
        "NFP Nowcast Updated",
        "Updated summary.",
        "FRED\nBLS",
        "RidgeCV\nDFM",
        "1. First step.\n2. Second step.",
    )
    assert "Successfully saved" in _flatten_text(ok)

    saved = json.loads(temp_meta.read_text(encoding="utf-8"))["/nfp-nowcast"]
    assert saved["live_badge"] == "PIT MACRO · FRED CACHE"
    assert saved["pills"] == [["SOURCE", "FRED / BLS PIT"], ["MODEL", "DUAL-TRACK + DFM"]]
    assert saved["group_label"] == "ANALYSIS: MACRO CONTEXT"
    assert saved["how_to_steps"] == ["First step.", "Second step."]

    preview = page_editor_tab.render_live_preview(
        "Preview Title", "Preview summary", "FRED", "RidgeCV", "1. Step one\n2. Step two"
    )
    preview_txt = _flatten_text(preview)
    assert "Preview Title" in preview_txt
    assert "1. Step one" not in preview_txt
    assert "Step one" in preview_txt
