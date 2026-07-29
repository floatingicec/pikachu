"""Tests for global and widget data-quality alert components."""

from __future__ import annotations

from datetime import datetime, timezone
import pandas as pd
import pytest

from src.data.access import DataResult, DataStatus, DataWarning
from src.dash_app.components.quality_alerts import render_quality_alerts, collect_text


def test_degraded_result_renders_global_and_widget_warning():
    warning = DataWarning(
        code="STALE_DATA",
        message="Data source Bloomberg is stale by 3600 seconds",
        severity="warning",
        details={"source": "bloomberg", "freshness_seconds": 3600},
    )
    result = DataResult(
        data=pd.DataFrame({"close": [100.0]}),
        status=DataStatus.DEGRADED,
        source="bloomberg",
        as_of=datetime.now(timezone.utc),
        freshness_seconds=3600.0,
        warnings=(warning,),
    )

    global_alert, widget_alert = render_quality_alerts(result)

    assert global_alert is not None
    assert widget_alert is not None
    global_text = collect_text(global_alert).lower()
    widget_text = collect_text(widget_alert).lower()

    assert "stale" in global_text or "degraded" in global_text
    assert "source" in widget_text or "bloomberg" in widget_text


def test_valid_result_renders_no_warnings():
    result = DataResult(
        data=pd.DataFrame({"close": [100.0]}),
        status=DataStatus.VALID,
        source="bloomberg",
    )

    global_alert, widget_alert = render_quality_alerts(result)

    assert global_alert is None
    assert widget_alert is None