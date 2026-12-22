# -*- coding: utf-8 -*-
"""
test_research_rag_tab.py — Test suite for Institutional Research Portal RAG UI Tab
"""

import pytest
from src.dash_app.tabs.research_rag_tab import (
    layout,
    render_tab_content,
    _dao_list_documents,
)
from src.core.llm_profiles import get_active_profile, get_backup_profile


def test_research_rag_layout_renders():
    """Verify that the Research RAG tab layout compiles and renders without errors."""
    rendered_layout = layout()
    assert rendered_layout is not None
    assert hasattr(rendered_layout, "children")


def test_rag_header_active_backup_badges():
    """Verify that the header displays Active and Backup model badges."""
    rendered_layout = layout()
    # Check string representation contains Active and Backup badges
    rendered_str = str(rendered_layout)
    assert "Active:" in rendered_str
    assert "Backup:" in rendered_str
    assert "Unified DAO Active" in rendered_str


def test_rag_tab_views_render():
    """Verify that all 5 sub-views render without exceptions."""
    # 1. Interactive RAG Search
    v1 = render_tab_content("tab-rag-search")
    assert v1 is not None

    # 2. Sidecar Documents Explorer
    v2 = render_tab_content("tab-sidecar-docs")
    assert v2 is not None

    # 3. Chart Gallery
    v3 = render_tab_content("tab-chart-gallery")
    assert v3 is not None

    # 4. Trade Blotter
    v4 = render_tab_content("tab-trade-blotter")
    assert v4 is not None

    # 5. Macro Themes & Digests
    v5 = render_tab_content("tab-macro-themes")
    assert v5 is not None


def test_dao_research_documents_accessible():
    """Verify that research documents are accessible strictly through Unified DAO."""
    docs, source = _dao_list_documents(limit=50)
    assert isinstance(docs, list)
    assert isinstance(source, str) and source
