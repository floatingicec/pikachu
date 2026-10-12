import pytest
from datetime import datetime, timezone, timedelta
import pandas as pd
from unittest.mock import MagicMock, patch

from src.data import unified_dao
from src.data.access.types import DataStatus, DataResult
from src.data.access.requests import DatasetRequest
from src.data.access.facade import _DatasetNamespace
from src.data.access.dispatcher import ingestion_dispatcher, IngestionResult


def test_dao_dataset_detects_stale_trade_date():
    """Verify that unified_dao.datasets.load accurately computes freshness based on trade_date."""
    # When trade_date in the data is from 10 days ago, freshness_seconds must reflect the real age
    res = unified_dao.datasets.load("equity.korea.flows")
    assert res is not None
    assert hasattr(res, "freshness_seconds")
    if res.data is not None and not res.data.empty and "trade_date" in res.data.columns:
        latest_trade_date = pd.to_datetime(res.data["trade_date"]).max()
        now = datetime.now()
        expected_age_sec = (now - latest_trade_date.to_pydatetime()).total_seconds()
        # Freshness seconds should be close to age since latest trade_date, NOT 0
        assert res.freshness_seconds is not None
        assert res.freshness_seconds > 86400  # At least 1 day old


def test_dao_force_refresh_returns_data_result_with_as_of():
    """Verify unified_dao.datasets.load('equity.korea.flows', force_refresh=True)
    returns a DataResult with data not None, as_of populated, and valid/degraded status.
    """
    mock_service = MagicMock()
    sample_df = pd.DataFrame({
        "trade_date": ["2026-10-08", "2026-10-09"],
        "foreign_net_flow": [100.0, 200.0],
        "foreign_futures": [50.0, 60.0],
    })
    as_of = datetime(2026, 10, 9, 0, 0, tzinfo=timezone.utc)
    mock_result = DataResult(
        data=sample_df,
        status=DataStatus.VALID,
        as_of=as_of,
        ingested_at=as_of,
        sla_status="ON_TIME",
        dataset_id="equity.korea.flows",
    )
    mock_service.load.return_value = mock_result

    with patch.object(_DatasetNamespace, "_get_service", return_value=mock_service), \
         patch.object(ingestion_dispatcher, "dispatch") as mock_dispatch:
        mock_dispatch.return_value = IngestionResult(
            dataset_id="equity.korea.flows",
            success=True,
            records_updated=2,
            message="OK",
        )
        res = unified_dao.datasets.load("equity.korea.flows", force_refresh=True)

    assert res is not None
    assert isinstance(res, DataResult)
    assert res.data is not None
    assert not res.data.empty
    assert res.as_of is not None
    assert res.status in (DataStatus.VALID, DataStatus.DEGRADED)


def test_dao_force_refresh_invokes_dispatcher():
    """Verify that calling unified_dao.datasets.load with force_refresh=True invokes ingestion_dispatcher."""
    mock_service = MagicMock()
    sample_df = pd.DataFrame({
        "trade_date": ["2026-10-09"],
        "foreign_net_flow": [150.0],
    })
    as_of = datetime(2026, 10, 9, 0, 0, tzinfo=timezone.utc)
    mock_result = DataResult(
        data=sample_df,
        status=DataStatus.VALID,
        as_of=as_of,
        sla_status="ON_TIME",
        dataset_id="equity.korea.flows",
    )
    mock_service.load.return_value = mock_result

    with patch.object(_DatasetNamespace, "_get_service", return_value=mock_service), \
         patch.object(ingestion_dispatcher, "dispatch") as mock_dispatch:
        mock_dispatch.return_value = IngestionResult(
            dataset_id="equity.korea.flows",
            success=True,
            records_updated=1,
            message="OK",
        )
        res = unified_dao.datasets.load("equity.korea.flows", force_refresh=True)
        assert mock_dispatch.called
        assert mock_dispatch.call_args.kwargs.get("force") is True
        assert res.data is not None
        assert res.status in (DataStatus.VALID, DataStatus.DEGRADED)
