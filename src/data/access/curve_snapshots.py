"""Governed refresh service for Bloomberg curve snapshots."""

from __future__ import annotations

from datetime import datetime, timezone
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

    def _prefetch_tenor_quotes(
        self, curve_keys: tuple[str, ...], registry: Mapping[str, Mapping[str, object]]
    ) -> dict[str, float]:
        fetch_tenors = getattr(self._provider, "fetch_tenors_snapshot", None)
        if not callable(fetch_tenors):
            return {}
        unique_tickers: dict[str, str] = {}
        tenor_curve_count = 0
        for key in curve_keys:
            entry = registry.get(key)
            tt = entry.get("tenor_tickers") if isinstance(entry, Mapping) else None
            if isinstance(tt, Mapping) and tt:
                tenor_curve_count += 1
                for tkr in tt.values():
                    clean = str(tkr).strip()
                    if clean:
                        unique_tickers[clean] = clean
        if tenor_curve_count <= 1 or not unique_tickers:
            return {}
        try:
            return dict(fetch_tenors(unique_tickers))
        except Exception:
            return {}

    def _prefetch_ycsw_curves(
        self, curve_keys: tuple[str, ...], registry: Mapping[str, Mapping[str, object]]
    ) -> dict[str, Mapping[str, float]]:
        batch_fn = getattr(self._provider, "fetch_curve_snapshots_batch", None)
        if not callable(batch_fn):
            return {}
        ycsw_tickers: list[str] = []
        for key in curve_keys:
            entry = registry.get(key)
            if not isinstance(entry, Mapping):
                continue
            tt = entry.get("tenor_tickers")
            tkr = entry.get("bbg_ticker")
            if not (isinstance(tt, Mapping) and tt) and isinstance(tkr, str) and tkr.strip():
                ycsw_tickers.append(tkr.strip())
        if len(ycsw_tickers) <= 1:
            return {}
        try:
            return dict(batch_fn(ycsw_tickers))
        except Exception:
            return {}

    def _resolve_curve_rates(
        self,
        entry: Mapping[str, object],
        prefetched_tenors: Mapping[str, float],
        prefetched_ycsw: Mapping[str, Mapping[str, float]],
    ) -> Mapping[str, float]:
        ticker = entry.get("bbg_ticker")
        tenor_tickers = entry.get("tenor_tickers")
        if isinstance(tenor_tickers, Mapping) and tenor_tickers:
            sliced = {
                str(tenor): float(prefetched_tenors[str(tkr).strip()])
                for tenor, tkr in tenor_tickers.items()
                if str(tkr).strip() in prefetched_tenors
            }
            if sliced:
                return sliced
            if hasattr(self._provider, "fetch_tenors_snapshot"):
                return self._provider.fetch_tenors_snapshot(tenor_tickers)
            raise NotImplementedError("provider does not support fetch_tenors_snapshot")
        clean_tkr = str(ticker).strip()
        if clean_tkr in prefetched_ycsw:
            return prefetched_ycsw[clean_tkr]
        return self._provider.fetch_curve_snapshot(clean_tkr)

    def refresh(self, request: RefreshRequest) -> RefreshJobResult:
        if not isinstance(request, RefreshRequest):
            raise TypeError("request must be a RefreshRequest")
        started_at = self._clock()
        try:
            curve_keys = tuple(request.symbols) if request.symbols else self._preloaded_keys()
            registry = self._load_registry() if curve_keys else {}
        except RuntimeError as exc:
            return self._result(request, started_at, status="FAILED", message=str(exc))
        if not curve_keys:
            return self._result(
                request, started_at, status="FAILED",
                message="No registered preloaded curves with Bloomberg identifiers were found.",
            )
        prefetched_tenors = self._prefetch_tenor_quotes(curve_keys, registry)
        prefetched_ycsw = self._prefetch_ycsw_curves(curve_keys, registry)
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
                raw_rates = self._resolve_curve_rates(entry, prefetched_tenors, prefetched_ycsw)
                from .smart_sync import is_ingest_firewall_enabled, validate_curve_tenor_rates
                if is_ingest_firewall_enabled():
                    tenor_rates, _dropped = validate_curve_tenor_rates(
                        raw_rates, curve_type=str(entry.get("type", ""))
                    )
                    if not tenor_rates:
                        raise ValueError(f"all tenor rates rejected by sanity firewall ({_dropped[:3]})")
                else:
                    tenor_rates = dict(raw_rates)
                publish_result = self._publisher(
                    CurveSnapshotPublishRequest(
                        curve_key=curve_key, currency=str(entry.get("currency", "")),
                        curve_type=str(entry.get("type", "")), as_of_date=started_at.date(),
                        source="bloomberg", bbg_ticker=ticker.strip() if has_ticker else None,
                        curve_id=int(entry.get("curve_id")), tenor_rates=tenor_rates,
                    )
                )
            except Exception as exc:
                failures.append(f"{curve_key}: {exc}")
                continue
            successes += 1
            records_updated += max(int(publish_result.records_updated), 0)
        status = "COMPLETED" if successes == len(curve_keys) else ("PARTIAL" if successes else "FAILED")
        message = ("Refresh failures: " + "; ".join(failures)) if failures else None
        return self._result(request, started_at, status=status, records_updated=records_updated, message=message)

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
