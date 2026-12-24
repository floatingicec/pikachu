"""Tests for universal UI freshness badge and lineage component."""

from __future__ import annotations

from datetime import datetime, timezone
import pytest
import dash_bootstrap_components as dbc

from src.dash_app.components.freshness_badge import render_freshness_badge
from src.dash_app.components.quality_alerts import collect_text
from src.data.access.types import DataResult, DataStatus


def test_render_freshness_badge_valid() -> None:
    res = DataResult(
        data=None,
        status=DataStatus.VALID,
        as_of=datetime(2026, 10, 12, tzinfo=timezone.utc),
        ingested_at=datetime(2026, 10, 12, 1, 0, 0, tzinfo=timezone.utc),
        sla_status="ON_TIME",
        source="KRX Ingest",
    )
    badge = render_freshness_badge("equity.korea.flows", res, "kr-refresh-btn")
    assert isinstance(badge, dbc.Card)

    rendered_text = collect_text(badge)
    assert "LIVE / FRESH" in rendered_text
    assert "2026-10-12" in rendered_text
    assert "KRX Ingest" in rendered_text
    assert "ON_TIME" in rendered_text


def test_render_freshness_badge_degraded() -> None:
    res = DataResult(
        data=None,
        status=DataStatus.DEGRADED,
        as_of=datetime(2026, 10, 10, tzinfo=timezone.utc),
        ingested_at=datetime(2026, 10, 10, 8, 30, 0, tzinfo=timezone.utc),
        sla_status="SLA_BREACH",
        source="Fallback Cache",
    )
    badge = render_freshness_badge("equity.korea.flows", res, "kr-refresh-btn")
    assert isinstance(badge, dbc.Card)

    rendered_text = collect_text(badge)
    assert "LKG CACHED" in rendered_text
    assert "2026-10-10" in rendered_text
    assert "Fallback Cache" in rendered_text
    assert "SLA_BREACH" in rendered_text


def test_render_freshness_badge_none() -> None:
    badge = render_freshness_badge("equity.korea.flows", None, "kr-refresh-btn")
    assert isinstance(badge, dbc.Card)

    rendered_text = collect_text(badge)
    assert "STALE / DELAYED" in rendered_text
    assert "Unknown" in rendered_text
    assert "Governed Store" in rendered_text
