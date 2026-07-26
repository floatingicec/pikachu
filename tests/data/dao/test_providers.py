"""Behaviour tests for the injection-first provider boundary."""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

import pandas as pd
import pytest

from src.data.access import HistoryRequest
from src.data.access.providers import (
    ApprovedWebClient,
    BloombergProvider,
    ProviderBatch,
    ProviderConfigurationError,
    ProviderHealth,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    WindProvider,
)
from src.data.access.providers.bloomberg import LegacyBloombergHistoryClient


START = date(2026, 7, 20)
END = date(2026, 7, 21)


@pytest.fixture
def history_request() -> HistoryRequest:
    return HistoryRequest(
        symbols=("SPX Index",),
        fields=("PX_LAST",),
        start=START,
        end=END,
    )


class FakeBloombergClient:
    def __init__(self, frame: object) -> None:
        self.frame = frame
        self.calls: list[tuple[object, ...]] = []

    def bdh(
        self,
        tickers: list[str],
        fields: list[str],
        start: str,
        end: str,
        *,
        ovrds: list[object],
        elms: list[object],
        longdata: bool,
    ) -> object:
        self.calls.append((tickers, fields, start, end, ovrds, elms, longdata))
        if isinstance(self.frame, Exception):
            raise self.frame
        return self.frame


class FakeWindClient:
    def __init__(self, frame: object) -> None:
        self.frame = frame
        self.calls: list[tuple[object, ...]] = []

    def fetch_history(
        self,
        symbols: tuple[str, ...],
        fields: tuple[str, ...],
        start: date,
        end: date,
    ) -> object:
        self.calls.append((symbols, fields, start, end))
        if isinstance(self.frame, Exception):
            raise self.frame
        return self.frame


def _frame() -> pd.DataFrame:
    return pd.DataFrame(
        {"SPX Index": [6335.0]}, index=pd.to_datetime(["2026-07-21"])
    )


def test_bloomberg_adapter_returns_an_immutable_provider_shaped_copy(
    history_request: HistoryRequest,
):
    """Catches a provider that exposes a mutable vendor response as its batch."""
    source = _frame()
    client = FakeBloombergClient(source)

    batch = BloombergProvider(client=client).fetch_history(history_request)
    source.iloc[0, 0] = 1.0

    assert batch.provider == "bloomberg"
    assert batch.request is history_request
    assert batch.frame.iloc[0, 0] == 6335.0
    assert batch.received_at.tzinfo is not None
    assert batch.received_at.utcoffset() is not None
    assert batch.symbol_map == {"SPX Index": "SPX Index"}
    assert client.calls == [
        (["SPX Index"], ["PX_LAST"], "20260720", "20260721", [], [], False)
    ]


def test_provider_batch_freezes_metadata_and_symbol_map_deeply(
    history_request: HistoryRequest,
):
    """Catches later client-side mapping mutation changing a captured batch."""
    source = _frame()
    symbol_map = {"SPX Index": "SPX.GI"}
    metadata = {"response": {"status": "ok"}, "labels": ["licensed"]}
    captured_at = datetime(2026, 7, 21, 12, tzinfo=timezone.utc)

    batch = ProviderBatch(
        request_id="captured",
        provider="wind",
        request=history_request,
        frame=source,
        received_at=captured_at,
        provider_timestamp=captured_at,
        symbol_map=symbol_map,
        raw_metadata=metadata,
    )
    source.iloc[0, 0] = 1.0
    symbol_map["SPX Index"] = "MUTATED"
    metadata["response"]["status"] = "mutated"  # type: ignore[index]
    metadata["labels"].append("mutated")  # type: ignore[union-attr]

    assert batch.frame.iloc[0, 0] == 6335.0
    assert batch.symbol_map == {"SPX Index": "SPX.GI"}
    assert batch.raw_metadata == {
        "response": {"status": "ok"},
        "labels": ("licensed",),
    }
    with pytest.raises(TypeError):
        batch.symbol_map["SPX Index"] = "other"  # type: ignore[index]
    with pytest.raises(TypeError):
        batch.raw_metadata["source"] = "other"  # type: ignore[index]


def test_provider_batch_rejects_naive_timestamps(history_request: HistoryRequest):
    """Catches batches that cannot establish a timezone-aware acquisition time."""
    with pytest.raises(ValueError, match="timezone-aware"):
        ProviderBatch(
            request_id="naive",
            provider="bloomberg",
            request=history_request,
            frame=_frame(),
            received_at=datetime(2026, 7, 21, 12),
            provider_timestamp=None,
            symbol_map={},
            raw_metadata={},
        )


@pytest.mark.parametrize("response", [pd.DataFrame(), {"not": "a frame"}])
def test_bloomberg_adapter_rejects_empty_or_malformed_responses(
    history_request: HistoryRequest, response: object
):
    """Catches a provider treating an unusable vendor response as success."""
    provider = BloombergProvider(client=FakeBloombergClient(response))

    with pytest.raises(ProviderResponseError):
        provider.fetch_history(history_request)


def test_bloomberg_adapter_maps_vendor_timeout_to_typed_error(
    history_request: HistoryRequest,
):
    """Catches loss of retry-relevant timeout information at the vendor boundary."""
    provider = BloombergProvider(client=FakeBloombergClient(TimeoutError("too slow")))

    with pytest.raises(ProviderTimeoutError, match="bloomberg"):
        provider.fetch_history(history_request)


def test_bloomberg_legacy_client_owns_request_execution_and_response_shaping():
    """Catches Bloomberg request/shaping logic leaking back into the legacy facade."""

    class FakeConnection:
        def bdh(self, *args, **kwargs):
            assert args == (
                ["SPX Index"],
                ["PX_LAST"],
                "20260720",
                "20260721",
            )
            assert kwargs == {"ovrds": [], "elms": [], "longdata": False}
            return pd.DataFrame(
                {"PX_LAST": [6335.0]}, index=pd.to_datetime(["2026-07-21"])
            )

    client = LegacyBloombergHistoryClient(connection_factory=lambda: FakeConnection())

    result = client.bdh(
        ["SPX Index"],
        ["PX_LAST"],
        "20260720",
        "20260721",
        ovrds=[],
        elms=[],
        longdata=False,
    )

    assert result.columns.tolist() == ["SPX Index"]
    assert result.index.name == "datetime"
    assert result.iloc[0, 0] == 6335.0


def test_bloomberg_adapter_maps_connection_failure_to_unavailable(
    history_request: HistoryRequest,
):
    """Catches a disconnected Bloomberg session being mislabeled as bad data."""
    provider = BloombergProvider(client=FakeBloombergClient(ConnectionError("terminal down")))

    with pytest.raises(ProviderUnavailableError, match="bloomberg"):
        provider.fetch_history(history_request)


@pytest.mark.real_bloomberg_wrapper
def test_default_bloomberg_adapter_maps_legacy_session_unavailable(
    history_request: HistoryRequest, monkeypatch
):
    """Catches the compatibility facade's unavailable error becoming response error."""
    from src.core import api_bloomberg

    monkeypatch.setattr(api_bloomberg, "get_connection", lambda *args, **kwargs: None)

    with pytest.raises(ProviderUnavailableError, match="bloomberg"):
        BloombergProvider().fetch_history(history_request)


def test_wind_adapter_uses_frozen_instrument_mapping(history_request: HistoryRequest):
    """Catches a Wind adapter that fetches request symbols rather than vendor symbols."""
    instrument_map = {"SPX Index": "SPX.GI"}
    client = FakeWindClient(_frame())
    provider = WindProvider(client=client, instrument_map=instrument_map)
    instrument_map["SPX Index"] = "MUTATED"

    batch = provider.fetch_history(history_request)

    assert client.calls == [(("SPX.GI",), ("PX_LAST",), START, END)]
    assert batch.symbol_map == {"SPX Index": "SPX.GI"}
    with pytest.raises(TypeError):
        batch.symbol_map["SPX Index"] = "other"  # type: ignore[index]


def test_wind_adapter_fails_with_typed_timeout_when_its_lock_is_busy(
    history_request: HistoryRequest,
):
    """Catches an indefinitely blocked Wind worker request."""
    lock = threading.Lock()
    assert lock.acquire()
    provider = WindProvider(
        client=FakeWindClient(_frame()),
        lock=lock,
        lock_timeout=0.01,
    )

    started = time.monotonic()
    try:
        with pytest.raises(ProviderTimeoutError, match="lock"):
            provider.fetch_history(history_request)
    finally:
        lock.release()

    assert time.monotonic() - started < 0.5


def test_wind_legacy_wrapper_and_adapter_share_one_serialization_coordinator(
    history_request: HistoryRequest, monkeypatch
):
    """Catches legacy and typed Wind calls entering the native worker concurrently."""
    from src.data import windpy_wrapper
    from src.data.access.providers import wind_worker

    provider_entered = threading.Event()
    release_provider = threading.Event()
    legacy_entered = threading.Event()
    results: list[object] = []

    class BlockingProviderClient:
        def fetch_history(self, symbols, fields, start, end):
            provider_entered.set()
            assert release_provider.wait(timeout=1.0)
            return _frame()

    class TrackingLegacyClient:
        def call(self, action, ticker, start, end, fields="close"):
            legacy_entered.set()
            return {"ErrorCode": 0, "Data": [[6335.0]], "Times": ["2026-07-21"]}

    monkeypatch.setattr(wind_worker, "WindWorkerClient", TrackingLegacyClient)
    provider = WindProvider(client=BlockingProviderClient(), lock_timeout=0.5)
    provider_thread = threading.Thread(
        target=lambda: results.append(provider.fetch_history(history_request))
    )
    legacy_thread = threading.Thread(
        target=lambda: results.append(
            windpy_wrapper.fetch_wsd(
                "SPX.GI",
                datetime(2026, 7, 20),
                datetime(2026, 7, 21),
            )
        )
    )

    provider_thread.start()
    assert provider_entered.wait(timeout=1.0)
    legacy_thread.start()
    assert not legacy_entered.wait(timeout=0.05)
    release_provider.set()
    provider_thread.join(timeout=1.0)
    legacy_thread.join(timeout=1.0)

    assert legacy_entered.is_set()
    assert not provider_thread.is_alive()
    assert not legacy_thread.is_alive()
    assert len(results) == 2


def test_wind_health_preserves_provider_health_result():
    """Catches a rich unavailable health result being collapsed to truthy availability."""
    observation = ProviderHealth(
        provider="wind",
        available=False,
        checked_at=datetime(2026, 7, 21, 12, tzinfo=timezone.utc),
        message="terminal unavailable",
        details={"reason": "not_started"},
    )

    class HealthClient:
        def health(self):
            return observation

    assert WindProvider(client=HealthClient()).health() is observation


def test_wind_health_reports_unestablished_client_as_unavailable():
    """Catches an unprobed client being advertised as healthy by default."""
    health = WindProvider(client=FakeWindClient(_frame())).health()

    assert health.available is False
    assert health.message is not None


def test_wind_health_honours_explicit_unavailable_mapping():
    """Catches a non-empty unavailable health mapping being treated as truthy."""

    class HealthClient:
        def health(self):
            return {"available": False, "reason": "worker_missing"}

    health = WindProvider(client=HealthClient()).health()

    assert health.available is False
    assert health.message == "worker_missing"


def test_wind_adapter_maps_worker_startup_failure_to_unavailable(
    history_request: HistoryRequest,
):
    """Catches Wind runtime/startup failure being mislabeled as bad response data."""
    provider = WindProvider(client=FakeWindClient(OSError("WindPy missing")))

    with pytest.raises(ProviderUnavailableError, match="wind"):
        provider.fetch_history(history_request)


def test_wind_worker_maps_process_startup_failure_to_unavailable(monkeypatch):
    """Catches a missing worker executable being reported as malformed data."""
    from src.data.access.providers import wind_worker

    def fail_to_start(*args, **kwargs):
        raise OSError("python executable missing")

    monkeypatch.setattr(wind_worker.subprocess, "Popen", fail_to_start)

    with pytest.raises(ProviderUnavailableError, match="could not start"):
        wind_worker.WindWorkerClient().call(
            "wsd",
            "SPX.GI",
            START,
            END,
        )


class FakeSocket:
    def __init__(self) -> None:
        self.timeout: float | None = None

    def settimeout(self, timeout: float) -> None:
        self.timeout = timeout


class FakeWebResponse:
    status = 200
    headers = {"Content-Type": "application/json"}

    def read(self) -> bytes:
        return b'{"value": 1}'


class FakeWebConnection:
    def __init__(self) -> None:
        self.sock = FakeSocket()
        self.request_args: tuple[object, ...] | None = None
        self.closed = False

    def connect(self) -> None:
        return None

    def request(self, method: str, target: str, body: bytes | None, headers: dict[str, str]) -> None:
        self.request_args = (method, target, body, headers)

    def getresponse(self) -> FakeWebResponse:
        return FakeWebResponse()

    def close(self) -> None:
        self.closed = True


def test_approved_web_client_enforces_allowlist_and_separate_timeouts():
    """Catches unapproved URLs or a single unbounded HTTP timeout."""
    calls: list[tuple[str, str, int | None, float]] = []
    connection = FakeWebConnection()

    def factory(scheme: str, host: str, port: int | None, timeout: float) -> FakeWebConnection:
        calls.append((scheme, host, port, timeout))
        return connection

    client = ApprovedWebClient(
        allowed_hosts=("official.example",),
        allowed_schemes=("https",),
        connect_timeout=1.5,
        read_timeout=2.5,
        connection_factory=factory,
    )

    with pytest.raises(ProviderConfigurationError):
        client.get("http://official.example/history")
    with pytest.raises(ProviderConfigurationError):
        client.get("https://unapproved.example/history")

    response = client.get("https://official.example/history?series=spx")

    assert calls == [("https", "official.example", None, 1.5)]
    assert connection.sock.timeout == 2.5
    assert connection.request_args == ("GET", "/history?series=spx", None, {})
    assert connection.closed is True
    assert response.status == 200
    assert response.body == b'{"value": 1}'


def test_approved_web_client_maps_connection_timeout_to_typed_provider_error():
    """Catches a network timeout escaping the approved-web error contract."""

    class TimeoutConnection(FakeWebConnection):
        def connect(self) -> None:
            raise TimeoutError("connect timed out")

    client = ApprovedWebClient(
        allowed_hosts=("official.example",),
        connection_factory=lambda *_: TimeoutConnection(),
    )

    with pytest.raises(ProviderTimeoutError, match="approved_web"):
        client.get("https://official.example/history")


def test_importing_provider_package_does_not_load_vendor_runtimes():
    """Catches a provider package import that eagerly loads vendor libraries."""
    code = """
import json
import sys
import src.data.access.providers
vendors = {\"blpapi\", \"pdblp\", \"bql\", \"WindPy\"}
print(json.dumps(sorted(vendors.intersection(sys.modules))))
"""
    project_root = Path(__file__).resolve().parents[3]

    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=project_root,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == []
