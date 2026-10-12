"""Governed refresh service for Bloomberg curve snapshots."""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
from pathlib import Path
from typing import Callable, Mapping, Protocol
import uuid

from .requests import CurveSnapshotPublishRequest, RefreshRequest
from .types import DatasetPublishResult, RefreshJobResult


class CurveSnapshotProvider(Protocol):
    def fetch_curve_snapshot(self, ticker: str) -> Mapping[str, float]: ...
    def fetch_tenors_snapshot(self, tenor_map: Mapping[str, str]) -> Mapping[str, float]: ...


class CurveSnapshotRefreshService:
    """Resolve registry metadata, fetch provider data, and publish snapshots."""

    def __init__(
        self,
        *,
        provider: CurveSnapshotProvider,
        publisher: Callable[[CurveSnapshotPublishRequest], DatasetPublishResult],
        registry_path: str | Path,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not callable(getattr(provider, "fetch_curve_snapshot", None)):
            raise TypeError("provider must support fetch_curve_snapshot(ticker)")
        if not callable(publisher):
            raise TypeError("publisher must be callable")
        self._provider = provider
        self._publisher = publisher
        self._registry_path = Path(registry_path)
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def refresh(self, request: RefreshRequest) -> RefreshJobResult:
        if not isinstance(request, RefreshRequest):
            raise TypeError("request must be a RefreshRequest")
        started_at = self._clock()
        try:
            curve_keys = request.symbols or self._preloaded_keys()
        except RuntimeError as exc:
            return self._result(
                request,
                started_at,
                status="FAILED",
                message=str(exc),
            )
        if not curve_keys:
            return self._result(
                request,
                started_at,
                status="FAILED",
                message="No registered preloaded curves with Bloomberg identifiers were found.",
            )

        try:
            registry = self._load_registry()
        except RuntimeError as exc:
            return self._result(
                request,
                started_at,
                status="FAILED",
                message=str(exc),
            )
        successes = 0
        records_updated = 0
        failures: list[str] = []
        for curve_key in curve_keys:
            entry = registry.get(curve_key)
            if not isinstance(entry, Mapping):
                failures.append(f"{curve_key}: curve is not registered")
                continue
            ticker = entry.get("bbg_ticker")
            tenor_tickers = entry.get("tenor_tickers")
            has_ticker = isinstance(ticker, str) and bool(ticker.strip())
            has_tenor_tickers = isinstance(tenor_tickers, Mapping) and bool(tenor_tickers)

            if not has_ticker and not has_tenor_tickers:
                failures.append(f"{curve_key}: no Bloomberg ticker or tenor_tickers registered")
                continue
            try:
                if has_tenor_tickers:
                    if hasattr(self._provider, "fetch_tenors_snapshot"):
                        tenor_rates = self._provider.fetch_tenors_snapshot(tenor_tickers)
                    else:
                        raise NotImplementedError("provider does not support fetch_tenors_snapshot")
                else:
                    tenor_rates = self._provider.fetch_curve_snapshot(ticker)

                publish_result = self._publisher(
                    CurveSnapshotPublishRequest(
                        curve_key=curve_key,
                        currency=str(entry.get("currency", "")),
                        curve_type=str(entry.get("type", "")),
                        as_of_date=started_at.date(),
                        source="bloomberg",
                        bbg_ticker=ticker.strip() if has_ticker else None,
                        curve_id=int(entry.get("curve_id")),
                        tenor_rates=tenor_rates,
                    )
                )
            except Exception as exc:
                failures.append(f"{curve_key}: {exc}")
                continue
            successes += 1
            records_updated += max(int(publish_result.records_updated), 0)

        if successes == len(curve_keys):
            status = "COMPLETED"
        elif successes:
            status = "PARTIAL"
        else:
            status = "FAILED"
        message = None
        if failures:
            message = "Refresh failures: " + "; ".join(failures)
        return self._result(
            request,
            started_at,
            status=status,
            records_updated=records_updated,
            message=message,
        )

    def _load_registry(self) -> dict[str, Mapping[str, object]]:
        try:
            payload = json.loads(self._registry_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"curve registry is unavailable: {exc}") from exc
        curves = payload.get("curves") if isinstance(payload, Mapping) else None
        if not isinstance(curves, Mapping):
            raise RuntimeError("curve registry has no curves mapping")
        return dict(curves)

    def _preloaded_keys(self) -> tuple[str, ...]:
        registry = self._load_registry()
        return tuple(
            key
            for key, entry in registry.items()
            if isinstance(entry, Mapping)
            and bool(entry.get("preload"))
            and (
                (isinstance(entry.get("bbg_ticker"), str) and bool(str(entry.get("bbg_ticker")).strip()))
                or (isinstance(entry.get("tenor_tickers"), Mapping) and bool(entry.get("tenor_tickers")))
            )
        )

    @staticmethod
    def _result(
        request: RefreshRequest,
        started_at: datetime,
        *,
        status: str,
        records_updated: int = 0,
        message: str | None = None,
    ) -> RefreshJobResult:
        return RefreshJobResult(
            job_id=uuid.uuid4().hex,
            dataset_id=request.dataset_id,
            status=status,
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            records_updated=records_updated,
            message=message,
        )
