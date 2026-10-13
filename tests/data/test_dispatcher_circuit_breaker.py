import time
from unittest.mock import patch, MagicMock
import pytest
import requests

from src.data.access.dispatcher import IngestionDispatcher, IngestionResult, dispatch_ingestion
from src.data.access.types import DataStatus


def test_dispatcher_timeout_returns_unavailable():
    """Verify that a hanging ingestion handler triggers the circuit breaker
    and returns DataStatus.UNAVAILABLE within bounded timeout (< 5s) without raising.
    """
    dispatcher = IngestionDispatcher(timeout_seconds=1.0)

    def slow_handler(*args, **kwargs):
        time.sleep(10.0)
        return {"status": "SUCCESS", "records_updated": 100}

    dispatcher.register("equity.korea.seibro", slow_handler)

    start = time.perf_counter()
    result = dispatcher.dispatch("equity.korea.seibro", timeout_seconds=1.0)
    elapsed = time.perf_counter() - start

    assert elapsed < 3.0, f"Dispatcher should abort within timeout, took {elapsed:.2f}s"
    assert isinstance(result, IngestionResult)
    assert result.success is False
    assert result.status == DataStatus.UNAVAILABLE
    assert "timed out" in result.message.lower()


def test_dispatch_ingestion_convenience_function():
    """Verify module-level dispatch_ingestion returns structured UNAVAILABLE on timeout."""
    with patch("src.data.access.dispatcher.get_dispatcher") as mock_get_dispatcher:
        mock_disp = MagicMock()
        mock_disp.dispatch.return_value = IngestionResult(
            dataset_id="equity.korea.seibro",
            success=False,
            records_updated=0,
            status=DataStatus.UNAVAILABLE,
            message="Ingestion timed out after 2.00s",
        )
        mock_get_dispatcher.return_value = mock_disp

        res = dispatch_ingestion("equity.korea.seibro", timeout=2.0)
        assert res.success is False
        assert res.status == DataStatus.UNAVAILABLE


def test_seibro_fetcher_handles_timeout_gracefully():
    """Verify that seibro_fetcher catches requests Timeout/ConnectionError
    and returns an empty DataFrame rather than raising unhandled exceptions.
    """
    from src.data.korea_flows.seibro_fetcher import fetch_outbound_flows

    with patch("requests.post", side_effect=requests.exceptions.Timeout("Connection timed out")), \
         patch("requests.Session.get", side_effect=requests.exceptions.Timeout("Connection timed out")):
        df = fetch_outbound_flows(start_date="2026-10-01", end_date="2026-10-05")
        assert df is not None
        assert df.empty
