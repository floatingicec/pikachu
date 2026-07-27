from __future__ import annotations

import pandas as pd
import pytest

from src.data.access.datasets import DatasetService
from src.data.access.requests import DatasetRequest
from src.data.access.types import DataStatus, DataUnavailableError


class _DatasetRepository:
    def __init__(self, frame: pd.DataFrame | None = None, error: Exception | None = None):
        self.frame = frame
        self.error = error
        self.requests: list[DatasetRequest] = []

    def load(self, request: DatasetRequest) -> pd.DataFrame:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        assert self.frame is not None
        return self.frame


def test_latest_carry_is_loaded_through_dataset_service():
    expected = pd.DataFrame(
        [
            {
                "pair": "EURUSD",
                "analysis_date": "2026-07-27",
                "carry_bps": 12.5,
                "carry_zscore": 0.8,
            }
        ]
    )
    repository = _DatasetRepository(expected)
    service = DatasetService(repository)

    result = service.load(DatasetRequest("analytics.fx_carry.latest"))

    assert result.status is DataStatus.VALID
    assert result.require_usable().equals(expected)
    assert repository.requests[0].dataset_id == "analytics.fx_carry.latest"


@pytest.mark.parametrize(
    ("frame", "error", "reason"),
    [
        (pd.DataFrame(), None, "empty_result"),
        (None, RuntimeError("database offline"), "RuntimeError"),
    ],
)
def test_missing_dataset_is_explicitly_unavailable(frame, error, reason):
    result = DatasetService(_DatasetRepository(frame, error)).load(
        "analytics.fx_carry.latest"
    )

    assert result.status is DataStatus.UNAVAILABLE
    assert result.data is None
    assert result.missing == ("analytics.fx_carry.latest",)
    assert result.warnings[0].severity == "critical"
    assert result.warnings[0].details["reason"] == reason
    with pytest.raises(DataUnavailableError):
        result.require_usable()
