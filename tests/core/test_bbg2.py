"""Bloomberg non-raising error-contract regressions for the legacy wrapper."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from src.core import api_bloomberg


@pytest.mark.real_bloomberg_wrapper
def test_bdh_returns_empty_frame_for_legacy_non_raising_query_failure(monkeypatch):
    """Catches a provider migration that leaks query failures through bdh."""

    class FailingConnection:
        def bdh(self, *args, **kwargs):
            raise ValueError("bad ticker")

    monkeypatch.setattr(api_bloomberg, "get_connection", lambda *args, **kwargs: FailingConnection())

    result = api_bloomberg.bdh(
        "SPX Index",
        "PX_LAST",
        date(2026, 7, 20),
        date(2026, 7, 21),
    )

    assert isinstance(result, pd.DataFrame)
    assert result.empty
