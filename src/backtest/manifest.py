# -*- coding: utf-8 -*-
"""Immutable BacktestRunManifest provenance & deterministic versioned cache keys.

Every Tier 1 and Tier 2 backtest result attaches a frozen Pydantic v2
``BacktestRunManifest`` capturing the deterministic configuration hash,
canonical DAO snapshot IDs, PIT knowledge cutoff, git commit SHA, RNG seed,
PIT fallback warnings, data grading, and schema version.
"""
from __future__ import annotations

from dataclasses import asdict, is_dataclass
import datetime as dt
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import subprocess
from typing import Any, Mapping, Optional, Sequence

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

MANIFEST_SCHEMA_VERSION: str = "1.0.0"
CACHE_SCHEMA_VERSION: str = "2.0.0"


def _canonicalize_value(val: Any) -> Any:
    """Convert nested configs/arrays/dates into deterministic strict-JSON primitives."""
    if val is None or isinstance(val, (bool, int, str)):
        return val
    if isinstance(val, (float, np.floating)):
        fval = float(val)
        if not math.isfinite(fval):
            return None
        return 0.0 if fval == 0.0 else fval
    if isinstance(val, np.integer):
        return int(val)
    if isinstance(val, (dt.datetime, dt.date)):
        return val.isoformat()
    if isinstance(val, Path):
        return str(val)
    if hasattr(val, "model_dump"):
        return _canonicalize_value(val.model_dump(mode="json"))
    if is_dataclass(val) and not isinstance(val, type):
        return _canonicalize_value(asdict(val))
    if isinstance(val, Mapping):
        return {str(k): _canonicalize_value(v) for k, v in sorted(val.items(), key=lambda kv: str(kv[0]))}
    if isinstance(val, (list, tuple)):
        return [_canonicalize_value(v) for v in val]
    if isinstance(val, (set, frozenset)):
        return sorted(_canonicalize_value(v) for v in val)
    return str(val)


def sanitize_strict_json(obj: Any) -> Any:
    """Recursively sanitize an object so ``json.dumps(..., allow_nan=False)`` always succeeds."""
    return _canonicalize_value(obj)


def compute_config_hash(config_obj: Any) -> str:
    """Compute a deterministic SHA-256 hex digest over any backtest configuration."""
    normalized = _canonicalize_value(config_obj)
    payload = json.dumps(normalized, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@lru_cache(maxsize=1)
def resolve_git_sha() -> str:
    """Return the current repository short Git SHA (cached per process)."""
    try:
        repo_root = Path(__file__).resolve().parents[2]
        out = subprocess.check_output(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=str(repo_root),
            stderr=subprocess.DEVNULL,
            timeout=2.0,
        )
        sha = out.decode("utf-8", errors="ignore").strip()
        return sha or "unknown"
    except Exception:
        return "unknown"


def format_knowledge_cutoff(cutoff: Any) -> Optional[str]:
    """Normalize a date/datetime/ISO string cutoff into an ISO-8601 string or None."""
    if cutoff is None:
        return None
    if isinstance(cutoff, dt.datetime):
        if cutoff.tzinfo is None:
            return cutoff.replace(tzinfo=dt.timezone.utc).isoformat()
        return cutoff.astimezone(dt.timezone.utc).isoformat()
    if isinstance(cutoff, dt.date):
        return cutoff.isoformat()
    token = str(cutoff).strip()
    return token or None


def build_versioned_cache_key(
    config_hash: str,
    dao_max_publish_ts: Optional[str] = None,
    schema_version: str = CACHE_SCHEMA_VERSION,
) -> str:
    """Build deterministic versioned cache key from (config_hash, dao_max_publish_ts, schema_version)."""
    raw = f"{schema_version}|{config_hash}|{dao_max_publish_ts or 'none'}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


class BacktestRunManifest(BaseModel):
    """Frozen audit manifest attached to every Tier 1 & Tier 2 backtest output."""

    model_config = ConfigDict(frozen=True)

    schema_version: str = MANIFEST_SCHEMA_VERSION
    engine_tier: str
    config_hash: str
    snapshot_ids: tuple[str, ...] = ()
    knowledge_cutoff: Optional[str] = None
    git_sha: str = Field(default_factory=resolve_git_sha)
    seed: Optional[int] = None
    pit_warnings: tuple[str, ...] = ()
    data_grading: int = 1
    data_status: str = "VALID"
    created_at_utc: str = Field(
        default_factory=lambda: dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    )
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_strict_json(self) -> str:
        """Serialize manifest to strict RFC-8259 JSON (``allow_nan=False``)."""
        return json.dumps(sanitize_strict_json(self.model_dump(mode="json")), sort_keys=True, allow_nan=False)

    def to_dict(self) -> dict[str, Any]:
        """Return a strict-JSON-clean plain dictionary representation."""
        return sanitize_strict_json(self.model_dump(mode="json"))


def build_run_manifest(
    *,
    engine_tier: str,
    config: Any,
    snapshot_ids: Sequence[str] = (),
    knowledge_cutoff: Any = None,
    seed: Optional[int] = None,
    pit_warnings: Sequence[str] = (),
    data_grading: int = 1,
    data_status: str = "VALID",
    metadata: Optional[Mapping[str, Any]] = None,
) -> BacktestRunManifest:
    """Construct an immutable ``BacktestRunManifest`` from run provenance fields."""
    snaps = tuple(dict.fromkeys(str(s) for s in (snapshot_ids or ()) if str(s).strip()))
    warns = tuple(dict.fromkeys(str(w) for w in (pit_warnings or ()) if str(w).strip()))
    clean_meta = sanitize_strict_json(dict(metadata or {}))
    return BacktestRunManifest(
        engine_tier=str(engine_tier),
        config_hash=compute_config_hash(config),
        snapshot_ids=snaps,
        knowledge_cutoff=format_knowledge_cutoff(knowledge_cutoff),
        git_sha=resolve_git_sha(),
        seed=int(seed) if seed is not None else None,
        pit_warnings=warns,
        data_grading=int(data_grading),
        data_status=str(getattr(data_status, "value", data_status)),
        metadata=clean_meta,
    )


__all__ = [
    "BacktestRunManifest",
    "CACHE_SCHEMA_VERSION",
    "MANIFEST_SCHEMA_VERSION",
    "build_run_manifest",
    "build_versioned_cache_key",
    "compute_config_hash",
    "format_knowledge_cutoff",
    "resolve_git_sha",
    "sanitize_strict_json",
]
