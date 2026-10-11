import time
from datetime import date
from unittest.mock import MagicMock
import pytest

from src.data.access.dispatcher import (
    IngestionDispatcher,
    IngestionResult,
    ingestion_dispatcher,
)


def test_dispatcher_success():
    disp = IngestionDispatcher(timeout_seconds=2.0)
    mock_handler = MagicMock(return_value={"status": "SUCCESS", "rows": 10})
    disp.register("mock.dataset", mock_handler)

    res = disp.dispatch("mock.dataset")

    assert isinstance(res, IngestionResult)
    assert res.dataset_id == "mock.dataset"
    assert res.success is True
    assert res.records_updated == 10
    assert res.latency_seconds > 0.0
    mock_handler.assert_called_once()


def test_dispatcher_timeout():
    disp = IngestionDispatcher(timeout_seconds=0.1)

    def slow_handler(force: bool = False):
        time.sleep(0.5)
        return {"status": "SUCCESS", "rows": 100}

    disp.register("slow.dataset", slow_handler)

    res = disp.dispatch("slow.dataset")

    assert isinstance(res, IngestionResult)
    assert res.dataset_id == "slow.dataset"
    assert res.success is False
    assert "timed out" in res.message.lower()


def test_dispatcher_unregistered():
    disp = IngestionDispatcher(timeout_seconds=1.0)
    res = disp.dispatch("unregistered.dataset")

    assert isinstance(res, IngestionResult)
    assert res.dataset_id == "unregistered.dataset"
    assert res.success is False
    assert "no" in res.message.lower() or "unregistered" in res.message.lower()


def test_dispatcher_exception():
    disp = IngestionDispatcher(timeout_seconds=1.0)

    def faulty_handler(force: bool = False):
        raise ConnectionError("Upstream provider unavailable")

    disp.register("faulty.dataset", faulty_handler)

    res = disp.dispatch("faulty.dataset")

    assert isinstance(res, IngestionResult)
    assert res.dataset_id == "faulty.dataset"
    assert res.success is False
    assert "upstream provider unavailable" in res.message.lower()


def test_dispatcher_force_flag():
    disp = IngestionDispatcher(timeout_seconds=1.0)
    mock_handler = MagicMock(return_value={"status": "SUCCESS", "rows": 5, "as_of": "2026-10-12"})
    disp.register("flag.dataset", mock_handler)

    res = disp.dispatch("flag.dataset", force=True)

    assert res.success is True
    assert res.records_updated == 5
    assert res.as_of == date(2026, 10, 12)
    mock_handler.assert_called_once_with(force=True)


def test_default_wiring():
    expected_datasets = [
        "equity.korea.flows",
        "equity.korea.retail",
        "equity.korea.seibro",
        "bop.korea.current_account",
        "bop.korea.nps_flows",
        "bop.korea.household_foreign_assets",
        "bop.korea.foreign_local_holdings",
        "trade.korea.customs_flash",
    ]
    for ds in expected_datasets:
        assert ingestion_dispatcher.is_registered(ds) is True
