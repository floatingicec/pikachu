# -*- coding: utf-8 -*-
"""Unit tests for Institutional Audit Logs Dashboard (/logs)."""
import pytest
from dash import dash_table, dcc, html
import dash_bootstrap_components as dbc
from pathlib import Path

from src.dash_app.tabs.system_logs_tab import (
    parse_log_line,
    fetch_structured_logs,
    layout,
    update_logs_view,
    LOG_SOURCES,
)


def _find_component(component, target_id):
    """Recursively search Dash component tree for a component with given id."""
    if getattr(component, "id", None) == target_id:
        return component
    children = getattr(component, "children", None)
    if isinstance(children, list):
        for child in children:
            found = _find_component(child, target_id)
            if found is not None:
                return found
    elif children is not None:
        return _find_component(children, target_id)
    return None


def test_parse_log_line_loguru_format():
    """Verify parsing of Loguru pipe-separated format."""
    line = "2026-09-27 01:53:34.675 | INFO     | src.core.api_bloomberg:<module>:51 - bql natively imported successfully and Service initialized."
    parsed = parse_log_line(line)
    assert parsed is not None
    assert parsed["timestamp"] == "2026-09-27 01:53:34.675"
    assert parsed["level"] == "INFO"
    assert parsed["source"] == "src.core.api_bloomberg:<module>:51"
    assert parsed["message"] == "bql natively imported successfully and Service initialized."


def test_parse_log_line_standard_logging_formats():
    """Verify parsing of standard python logging formats."""
    line1 = "2026-10-01 12:00:00,123 - src.engine - ERROR - Database connection timeout"
    parsed1 = parse_log_line(line1)
    assert parsed1 is not None
    assert parsed1["timestamp"] == "2026-10-01 12:00:00,123"
    assert parsed1["level"] == "ERROR"
    assert parsed1["source"] == "src.engine"
    assert parsed1["message"] == "Database connection timeout"

    line2 = "2026-10-01 14:30:15 [WARNING] auth.service: Token expired"
    parsed2 = parse_log_line(line2)
    assert parsed2 is not None
    assert parsed2["level"] == "WARNING"
    assert parsed2["source"] == "auth.service"
    assert parsed2["message"] == "Token expired"


def test_parse_log_line_unstructured_or_traceback():
    """Verify that unstructured lines and tracebacks return a structured record."""
    line_err = "Traceback (most recent call last):"
    parsed_err = parse_log_line(line_err)
    assert parsed_err is not None
    assert parsed_err["level"] == "ERROR"
    assert "Traceback" in parsed_err["message"]

    line_info = "Serving Dash app on http://0.0.0.0:8050..."
    parsed_info = parse_log_line(line_info)
    assert parsed_info is not None
    assert parsed_info["level"] == "INFO"
    assert "Serving Dash app" in parsed_info["message"]


def test_fetch_structured_logs_structure():
    """Verify fetch_structured_logs returns (records, summary) with expected schema."""
    records, summary = fetch_structured_logs()
    assert isinstance(records, list)
    assert len(records) > 0, "Records must not be empty (Gate G1 Completeness requirement)"
    assert isinstance(summary, dict)

    for key in ("total", "errors", "warnings", "info_debug"):
        assert key in summary, f"Summary missing required metric: {key}"
        assert isinstance(summary[key], int)

    sample = records[0]
    for field in ("timestamp", "level", "source", "message"):
        assert field in sample, f"Log record missing field: {field}"


def test_fetch_structured_logs_fallback(monkeypatch, tmp_path):
    """Verify fallback synthetic logs when log files are absent or empty."""
    fake_sources = [
        tmp_path / "nonexistent_audit.log",
        tmp_path / "nonexistent_out.log",
    ]
    monkeypatch.setattr("src.dash_app.tabs.system_logs_tab.LOG_SOURCES", fake_sources)

    records, summary = fetch_structured_logs()
    assert isinstance(records, list)
    assert len(records) >= 3, "Expected at least 3 fallback bootstrap events"
    assert summary["total"] == len(records)
    messages = [r["message"] for r in records]
    assert any("Server Started" in m or "Initialized" in m for m in messages)


def test_layout_components():
    """Verify tab layout contains required interactive components and DataTable."""
    tab_layout = layout()
    assert tab_layout is not None

    # Check DataTable
    table = _find_component(tab_layout, "system-log-table")
    assert table is not None, "DataTable id='system-log-table' not found in layout"
    assert isinstance(table, dash_table.DataTable)
    col_ids = [c["id"] for c in table.columns]
    assert ["timestamp", "level", "source", "message"] == col_ids
    assert table.sort_action == "native"
    assert table.filter_action == "native"
    assert table.page_size == 20

    # Check Filter bar components
    dropdown = _find_component(tab_layout, "log-level-filter")
    assert dropdown is not None, "Dropdown id='log-level-filter' not found in layout"
    filter_options = [opt if isinstance(opt, str) else opt["value"] for opt in dropdown.options]
    assert set(["ALL", "ERROR", "WARNING", "INFO", "DEBUG"]).issubset(set(filter_options))

    btn = _find_component(tab_layout, "log-refresh-btn")
    assert btn is not None, "Button id='log-refresh-btn' not found in layout"

    interval = _find_component(tab_layout, "log-refresh-interval")
    assert interval is not None, "Interval id='log-refresh-interval' not found in layout"
    assert interval.interval == 5000

    # Check KPI cards container
    summary_container = _find_component(tab_layout, "system-log-summary")
    assert summary_container is not None, "Container id='system-log-summary' not found in layout"


def test_update_logs_view_filtering():
    """Verify update_logs_view callback filters records by level."""
    # Test level filter ERROR
    data_err, _ = update_logs_view(0, 0, "ERROR")
    for r in data_err:
        assert r["level"] in ("ERROR", "CRITICAL")

    # Test level filter WARNING
    data_warn, _ = update_logs_view(0, 0, "WARNING")
    for r in data_warn:
        assert r["level"] == "WARNING"

    # Test level filter ALL
    data_all, summary_cards = update_logs_view(0, 0, "ALL")
    assert isinstance(data_all, list)
    assert len(data_all) >= len(data_err)
    assert summary_cards is not None
