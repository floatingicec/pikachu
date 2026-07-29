"""Regression coverage for the legacy Bloomberg history wrapper."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from src.core import api_bloomberg


@pytest.mark.real_bloomberg_wrapper
def test_bdh_preserves_legacy_single_ticker_shape_after_provider_extraction(monkeypatch):
    """Catches a migration that changes legacy bdh's single-ticker result shape."""

    class FakeConnection:
        def bdh(self, *args, **kwargs):
            return pd.DataFrame(
                {"PX_LAST": [6335.0]}, index=pd.to_datetime(["2026-07-21"])
            )

    monkeypatch.setattr(api_bloomberg, "get_connection", lambda *args, **kwargs: FakeConnection())

    result = api_bloomberg.bdh(
        ["SPX Index"],
        ["PX_LAST"],
        date(2026, 7, 20),
        date(2026, 7, 21),
        raise_errors=True,
    )

    assert result.columns.tolist() == ["SPX Index"]
    assert result.index.name == "datetime"
    assert result.iloc[0, 0] == 6335.0
