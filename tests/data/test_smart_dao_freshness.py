from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
import pandas as pd
import pytest

from src.data import unified_dao
from src.data.access.dispatcher import IngestionResult, ingestion_dispatcher
from src.data.access.types import DataResult, DataStatus, DataWarning


def test_dao_datasets_load_returns_bi_temporal_metadata():
    res = unified_dao.datasets.load("equity.korea.flows", filters={"limit": 10})
    assert res.status in (DataStatus.VALID, DataStatus.DEGRADED)
    assert hasattr(res, "ingested_at")
    assert hasattr(res, "sla_status")
    assert res.as_of is not None


def test_dao_datasets_load_force_refresh_triggers_dispatcher():
    with patch.object(ingestion_dispatcher, "dispatch") as mock_dispatch:
        mock_dispatch.return_value = IngestionResult(
            dataset_id="equity.korea.flows",
            success=True,
            records_updated=10,
            message="Ingestion success",
        )
        res = unified_dao.datasets.load(
            "equity.korea.flows", filters={"limit": 10}, force_refresh=True
        )
        assert mock_dispatch.called
        called_dataset_id = (
            mock_dispatch.call_args[0][0]
            if mock_dispatch.call_args[0]
            else mock_dispatch.call_args.kwargs.get("dataset_id")
        )
        assert called_dataset_id == "equity.korea.flows"
        assert res.data is not None
        assert res.status in (DataStatus.VALID, DataStatus.DEGRADED)


def test_dao_datasets_load_fallback_on_dispatcher_failure():
    with patch.object(ingestion_dispatcher, "dispatch") as mock_dispatch:
        mock_dispatch.return_value = IngestionResult(
            dataset_id="equity.korea.flows",
            success=False,
            records_updated=0,
            latency_seconds=0.5,
            message="Simulated upstream network failure",
        )
        res = unified_dao.datasets.load(
            "equity.korea.flows", filters={"limit": 10}, force_refresh=True
        )
        assert mock_dispatch.called
        assert res.status == DataStatus.DEGRADED
        assert res.data is not None
        assert not res.data.empty
        warning_codes = [w.code for w in res.warnings]
        assert "LKG_DEGRADED_FALLBACK" in warning_codes
