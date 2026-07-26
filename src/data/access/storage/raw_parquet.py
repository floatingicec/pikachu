"""Immutable, deterministic Parquet storage for unmodified provider batches."""

from __future__ import annotations

import hashlib
from pathlib import Path
import re
import threading
from typing import ClassVar
import uuid

import pandas as pd

from ..providers.base import ProviderBatch
from .base import (
    DataStoreConfigurationError,
    DataStoreWriteError,
    RawDataConflictError,
    RawWriteReceipt,
)


_PATH_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def frame_content_hash(frame: pd.DataFrame) -> str:
    """Return the deterministic content hash used for raw and snapshot immutability."""
    values = pd.util.hash_pandas_object(frame, index=True).values.tobytes()
    return hashlib.sha256(values).hexdigest()


class RawParquetStore:
    """Publish each provider response once at its deterministic audit location."""

    _locks: ClassVar[dict[Path, threading.Lock]] = {}
    _locks_guard: ClassVar[threading.Lock] = threading.Lock()

    def __init__(self, root: str | Path, *, dataset_id: str = "market.daily_prices") -> None:
        if not isinstance(dataset_id, str) or not dataset_id or not all(
            _PATH_COMPONENT.fullmatch(part) for part in dataset_id.split(".")
        ):
            raise DataStoreConfigurationError("dataset_id must contain safe path components")
        self.root = Path(root).resolve()
        self.dataset_id = dataset_id

    def write_batch(self, batch: ProviderBatch) -> RawWriteReceipt:
        """Atomically persist a provider batch or verify an identical prior publication."""
        target = self._target_path(batch)
        content_hash = frame_content_hash(batch.frame)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock_for(target):
            if target.exists():
                return self._existing_receipt(target, batch, content_hash)
            temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
            try:
                batch.frame.to_parquet(temporary, engine="pyarrow", index=True)
                if target.exists():
                    return self._existing_receipt(target, batch, content_hash)
                temporary.replace(target)
            except RawDataConflictError:
                raise
            except Exception as exc:
                raise DataStoreWriteError(f"could not write raw batch to {target}") from exc
            finally:
                temporary.unlink(missing_ok=True)
        return self._receipt(target, batch, content_hash)

    def _target_path(self, batch: ProviderBatch) -> Path:
        provider = self._safe_component(batch.provider, "provider")
        request_id = self._safe_component(batch.request_id, "request_id")
        dataset_path = Path(*self.dataset_id.split("."))
        return self.root / provider / dataset_path / batch.received_at.date().isoformat() / f"{request_id}.parquet"

    def _safe_component(self, value: str, label: str) -> str:
        if not _PATH_COMPONENT.fullmatch(value):
            raise DataStoreConfigurationError(f"{label} must be safe for a deterministic path")
        return value

    @classmethod
    def _lock_for(cls, target: Path) -> threading.Lock:
        with cls._locks_guard:
            return cls._locks.setdefault(target, threading.Lock())

    def _existing_receipt(
        self, target: Path, batch: ProviderBatch, content_hash: str
    ) -> RawWriteReceipt:
        try:
            existing_hash = frame_content_hash(pd.read_parquet(target))
        except Exception as exc:
            raise RawDataConflictError(f"existing raw batch cannot be verified: {target}") from exc
        if existing_hash != content_hash:
            raise RawDataConflictError(f"raw batch conflict at deterministic target: {target}")
        return self._receipt(target, batch, content_hash)

    def _receipt(self, target: Path, batch: ProviderBatch, content_hash: str) -> RawWriteReceipt:
        return RawWriteReceipt(
            path=target,
            content_hash=content_hash,
            provider=batch.provider,
            dataset_id=self.dataset_id,
            request_id=batch.request_id,
            received_at=batch.received_at,
            row_count=len(batch.frame.index),
        )
