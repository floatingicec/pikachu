# -*- coding: utf-8 -*-
"""
test_pdf_docling_engine.py — Unit Tests for IBM Docling Integration in PDF-to-Markdown Engine
"""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pytest

from src.dashboard.engines.pdf_to_markdown_engine import (
    DoclingEngine,
    DocumentConverter,
    _docling_available,
)


def test_docling_available_probe():
    """Verify _docling_available returns a boolean without throwing."""
    res = _docling_available()
    assert isinstance(res, bool)


def test_docling_engine_mock_convert(tmp_path):
    """Test DoclingEngine PDF parsing with mocked Docling DocumentConverter."""
    dummy_pdf = tmp_path / "gs_macro_weekly.pdf"
    dummy_pdf.write_text("%PDF-1.4 dummy content", encoding="utf-8")

    mock_doc = SimpleNamespace(
        export_to_markdown=MagicMock(
            return_value="# Goldman Sachs Global FX\n\n| Ticker | Target |\n| :--- | :--- |\n| USDJPY | 155.00 |\n"
        ),
        num_pages=3,
    )
    mock_conv_result = SimpleNamespace(document=mock_doc)

    mock_docling_cls = MagicMock()
    mock_docling_instance = MagicMock()
    mock_docling_instance.convert.return_value = mock_conv_result
    mock_docling_cls.return_value = mock_docling_instance

    mock_module = SimpleNamespace(DocumentConverter=mock_docling_cls)

    with patch.dict("sys.modules", {"docling.document_converter": mock_module}):
        engine = DoclingEngine()
        res = engine.convert_path(dummy_pdf)

        assert res["success"] is True
        assert res["engine"] == "docling"
        assert res["pages"] == 3
        assert "Goldman Sachs" in res["text"]
        assert "USDJPY" in res["text"]


def test_document_converter_picks_docling_when_available(tmp_path):
    """Test high-level DocumentConverter selects Docling for PDF files."""
    dummy_pdf = tmp_path / "jpmm_fx_memo.pdf"
    dummy_pdf.write_text("%PDF-1.4 dummy jpmm memo", encoding="utf-8")

    mock_docling_engine = MagicMock()
    mock_docling_engine.convert_path.return_value = {
        "success": True,
        "text": "# J.P. Morgan Markets\n\nRecommends receiving 2Y EUR OIS.",
        "pages": 2,
        "engine": "docling",
        "filename": "jpmm_fx_memo.pdf",
        "ext": ".pdf",
    }

    conv = DocumentConverter(preferred_pdf_backend="docling")

    with patch.object(conv, "_get_docling", return_value=mock_docling_engine):
        res = conv.convert_path(str(dummy_pdf))
        assert res["success"] is True
        assert res["engine"] == "docling"
        assert "J.P. Morgan" in res["text"]


def test_document_converter_non_existent_file():
    """Verify graceful handling for non-existent file path."""
    conv = DocumentConverter()
    res = conv.convert_path("non_existent_report_12345.pdf")
    assert res["success"] is False
    assert "not found" in res["error"].lower()
