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


def test_circuit_breaker_trips_to_open_after_threshold():
    """Verify that multiple consecutive failures trip the breaker to OPEN,
    causing fast failure without executing the underlying handler.
    """
    call_count = 0
    dispatcher = IngestionDispatcher(
        failure_threshold=3,
        recovery_timeout=60.0,
        timeout_seconds=0.5,
    )

    def failing_handler(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        raise ConnectionError("Upstream connection refused")

    dispatcher.register("equity.korea.seibro", failing_handler)

    for _ in range(3):
        res = dispatcher.dispatch("equity.korea.seibro")
        assert res.success is False
        assert res.status == DataStatus.UNAVAILABLE

    assert call_count == 3
    cb = dispatcher.circuit_breakers["equity.korea.seibro"]
    assert cb.state == "OPEN"

    # 4th call should fast-fail without invoking failing_handler
    fast_res = dispatcher.dispatch("equity.korea.seibro")
    assert fast_res.success is False
    assert fast_res.status == DataStatus.UNAVAILABLE
    assert "circuit breaker open" in fast_res.message.lower()
    assert call_count == 3  # Handler was not called


def test_circuit_breaker_half_open_recovery():
    """Verify breaker transitions to HALF_OPEN after recovery_timeout
    and resets to CLOSED upon successful probe call.
    """
    dispatcher = IngestionDispatcher(
        failure_threshold=2,
        recovery_timeout=0.1,
        timeout_seconds=1.0,
    )

    should_succeed = False

    def toggle_handler(*args, **kwargs):
        if not should_succeed:
            raise ConnectionError("Service down")
        return {"status": "SUCCESS", "records_updated": 42}

    dispatcher.register("equity.korea.seibro", toggle_handler)

    # Trip breaker
    dispatcher.dispatch("equity.korea.seibro")
    dispatcher.dispatch("equity.korea.seibro")
    cb = dispatcher.circuit_breakers["equity.korea.seibro"]
    assert cb.state == "OPEN"

    # Wait for recovery timeout to pass
    time.sleep(0.15)
    assert cb.can_attempt() is True
    assert cb.state == "HALF_OPEN"

    # Successful probe
    should_succeed = True
    probe_res = dispatcher.dispatch("equity.korea.seibro")
    assert probe_res.success is True
    assert probe_res.status == DataStatus.VALID
    assert cb.state == "CLOSED"
    assert cb.failure_count == 0


def test_ingest_seibro_flows_timeout_returns_unavailable():
    """Verify ingest_seibro_flows returns structured IngestionResult
    with DataStatus.UNAVAILABLE when upstream network times out.
    """
    from src.data.korea_flows.seibro_fetcher import ingest_seibro_flows

    with patch("requests.post", side_effect=requests.exceptions.Timeout("Timed out")):
        res = ingest_seibro_flows(start_date="2026-10-01", end_date="2026-10-05")
        assert isinstance(res, IngestionResult)
        assert res.success is False
        assert res.status == DataStatus.UNAVAILABLE
        assert res.records_updated == 0
