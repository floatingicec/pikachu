"""Bloomberg error-contract regressions for the legacy wrapper."""

from __future__ import annotations

from datetime import date

import pytest

from src.core import api_bloomberg


@pytest.mark.real_bloomberg_wrapper
def test_bdh_raises_legacy_unavailable_error_when_requested(monkeypatch):
    """Catches a provider migration that loses bdh(..., raise_errors=True)."""
    monkeypatch.setattr(api_bloomberg, "get_connection", lambda *args, **kwargs: None)

    with pytest.raises(api_bloomberg.BloombergUnavailable):
        api_bloomberg.bdh(
            "SPX Index",
            "PX_LAST",
            date(2026, 7, 20),
            date(2026, 7, 21),
            raise_errors=True,
        )
