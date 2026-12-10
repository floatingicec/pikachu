"""Background Callback Manager for Pikachu Dash Application.

Isolates DiskcacheManager instantiation so components and tabs can consume
background_callback_manager without triggering circular imports against src.dash_app.app.
Stores the SQLite WAL cache on local disk rather than over an SMB share to avoid
network file-locking latency and WAL corruption.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import sqlite3
import tempfile

from dash import DiskcacheManager
import diskcache

logger = logging.getLogger(__name__)


def _resolve_background_cache_dir() -> Path:
    override = os.environ.get("PIKACHU_DASH_BG_CACHE_DIR", "").strip()
    if override:
        return Path(override)
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        return Path(local_app_data) / "pikachu" / "dash_background_cache"
    return Path(tempfile.gettempdir()) / "pikachu_dash_background_cache"


_primary_cache_dir = _resolve_background_cache_dir()
try:
    _primary_cache_dir.mkdir(parents=True, exist_ok=True)
    background_cache = diskcache.Cache(str(_primary_cache_dir))
except (sqlite3.OperationalError, OSError) as _cache_err:
    logger.warning(
        "Primary background cache dir %s unavailable (%s); falling back to local temp dir.",
        _primary_cache_dir,
        _cache_err,
    )
    background_cache = diskcache.Cache(
        str(Path(tempfile.gettempdir()) / "pikachu_dash_background_cache")
    )

background_callback_manager = DiskcacheManager(background_cache)
