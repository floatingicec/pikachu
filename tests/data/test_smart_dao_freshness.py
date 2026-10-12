from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
import pandas as pd
import pytest

from src.data import unified_dao
from src.data.access.datasets import _read_result
from src.data.access.dispatcher import IngestionResult, ingestion_dispatcher
from src.data.access.facade import _DatasetNamespace
from src.data.access.types import DataResult, DataStatus, DataWarning


def _make_sample_df(trade_date: str = "2026-10-10") -> pd.DataFrame:
    return pd.DataFrame({
        "trade_date": [trade_date],
        "investor": ["foreign"],
        "net_amount": [125.0],
    })


def test_dao_datasets_load_returns_bi_temporal_metadata():
    mock_service = MagicMock()
    mock_df = _make_sample_df("2026-10-10")
    as_of = datetime(2026, 10, 10, 18, 0, tzinfo=timezone.utc)
    ingested_at = datetime(2026, 10, 10, 18, 30, tzinfo=timezone.utc)
    mock_service.load.return_value = DataResult(
        data=mock_df,
        status=DataStatus.VALID,
        as_of=as_of,
        ingested_at=ingested_at,
        sla_status="ON_TIME",
        dataset_id="equity.korea.flows",
    )

    with patch.object(_DatasetNamespace, "_get_service", return_value=mock_service):
        res = unified_dao.datasets.load("equity.korea.flows", filters={"limit": 10})

    assert res.status in (DataStatus.VALID, DataStatus.DEGRADED)
    assert hasattr(res, "ingested_at") and res.ingested_at is not None
    assert hasattr(res, "sla_status") and res.sla_status == "ON_TIME"
    assert res.as_of == as_of
    assert res.data is not None
    assert not res.data.empty


def test_dao_datasets_load_auto_dispatches_on_sla_breach():
    mock_service = MagicMock()
    stale_df = _make_sample_df("2026-10-06")
    fresh_df = _make_sample_df("2026-10-10")

    stale_res = DataResult(
        data=stale_df,
        status=DataStatus.VALID,
        as_of=datetime(2026, 10, 6, 18, 0, tzinfo=timezone.utc),
        ingested_at=datetime(2026, 10, 6, 18, 30, tzinfo=timezone.utc),
        sla_status="SLA_BREACH",
        dataset_id="equity.korea.flows",
    )
    fresh_res = DataResult(
        data=fresh_df,
        status=DataStatus.VALID,
        as_of=datetime(2026, 10, 10, 18, 0, tzinfo=timezone.utc),
        ingested_at=datetime(2026, 10, 10, 18, 30, tzinfo=timezone.utc),
        sla_status="ON_TIME",
        dataset_id="equity.korea.flows",
    )
    mock_service.load.side_effect = [stale_res, fresh_res]

    with patch.object(_DatasetNamespace, "_get_service", return_value=mock_service), \
         patch.object(ingestion_dispatcher, "dispatch") as mock_dispatch:
        mock_dispatch.return_value = IngestionResult(
            dataset_id="equity.korea.flows",
            success=True,
            records_updated=10,
            message="Auto-refresh success",
        )
        res = unified_dao.datasets.load("equity.korea.flows", filters={"limit": 10})

    assert mock_dispatch.called
    called_dataset_id = (
        mock_dispatch.call_args[0][0]
        if mock_dispatch.call_args[0]
        else mock_dispatch.call_args.kwargs.get("dataset_id")
    )
    assert called_dataset_id == "equity.korea.flows"
    assert mock_dispatch.call_args.kwargs.get("force") is False
    assert res.status == DataStatus.VALID
    assert res.sla_status == "ON_TIME"
    assert res.data is not None
    assert len(res.data) == 1


def test_dao_datasets_load_force_refresh_triggers_dispatcher():
    mock_service = MagicMock()
    old_df = _make_sample_df("2026-10-09")
    fresh_df = _make_sample_df("2026-10-10")

    old_res = DataResult(
        data=old_df,
        status=DataStatus.VALID,
        as_of=datetime(2026, 10, 9, 18, 0, tzinfo=timezone.utc),
        sla_status="ON_TIME",
        dataset_id="equity.korea.flows",
    )
    fresh_res = DataResult(
        data=fresh_df,
        status=DataStatus.VALID,
        as_of=datetime(2026, 10, 10, 18, 0, tzinfo=timezone.utc),
        sla_status="ON_TIME",
        dataset_id="equity.korea.flows",
    )
    mock_service.load.side_effect = [old_res, fresh_res]

    with patch.object(_DatasetNamespace, "_get_service", return_value=mock_service), \
         patch.object(ingestion_dispatcher, "dispatch") as mock_dispatch:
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
    assert mock_dispatch.call_args.kwargs.get("force") is True
    assert res.data is not None
    assert res.status in (DataStatus.VALID, DataStatus.DEGRADED)


def test_dao_datasets_load_fallback_on_dispatcher_failure():
    mock_service = MagicMock()
    lkg_df = _make_sample_df("2026-10-06")
    lkg_res = DataResult(
        data=lkg_df,
        status=DataStatus.VALID,
        as_of=datetime(2026, 10, 6, 18, 0, tzinfo=timezone.utc),
        sla_status="SLA_BREACH",
        dataset_id="equity.korea.flows",
    )
    mock_service.load.return_value = lkg_res

    with patch.object(_DatasetNamespace, "_get_service", return_value=mock_service), \
         patch.object(ingestion_dispatcher, "dispatch") as mock_dispatch:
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


def test_dao_datasets_load_fallback_on_empty_reload_after_dispatch():
    mock_service = MagicMock()
    lkg_df = _make_sample_df("2026-10-06")
    lkg_res = DataResult(
        data=lkg_df,
        status=DataStatus.VALID,
        as_of=datetime(2026, 10, 6, 18, 0, tzinfo=timezone.utc),
        sla_status="SLA_BREACH",
        dataset_id="equity.korea.flows",
    )
    empty_res = DataResult(
        data=pd.DataFrame(),
        status=DataStatus.UNAVAILABLE,
        sla_status="UNKNOWN",
        dataset_id="equity.korea.flows",
    )
    mock_service.load.side_effect = [lkg_res, empty_res]

    with patch.object(_DatasetNamespace, "_get_service", return_value=mock_service), \
         patch.object(ingestion_dispatcher, "dispatch") as mock_dispatch:
        mock_dispatch.return_value = IngestionResult(
            dataset_id="equity.korea.flows",
            success=True,
            records_updated=5,
            message="Partial upstream success",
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


def test_read_result_computes_bi_temporal_metadata_hermetic():
    sample_df = pd.DataFrame({
        "trade_date": ["2026-10-10", "2026-10-11"],
        "investor": ["foreign", "foreign"],
        "net_amount": [10.0, 20.0],
    })
    res = _read_result(dataset_id="equity.korea.flows", read=lambda: sample_df)
    assert res.status == DataStatus.VALID
    assert res.as_of == datetime(2026, 10, 11, 0, 0, tzinfo=timezone.utc)
    assert res.ingested_at is not None
    assert res.sla_status in ("ON_TIME", "SLA_BREACH")
    assert res.freshness_seconds is not None
