"""Background Callback Manager for Pikachu Dash Application.

Isolates DiskcacheManager instantiation so components and tabs can consume
background_callback_manager without triggering circular imports against src.dash_app.app.
"""

from __future__ import annotations

import logging
from pathlib import Path
import sqlite3
import tempfile

from dash import DiskcacheManager
import diskcache

logger = logging.getLogger(__name__)

root_dir = str(Path(__file__).resolve().parents[2])

try:
    background_cache = diskcache.Cache(str(Path(root_dir) / ".dash_background_cache"))
except (sqlite3.OperationalError, OSError) as _cache_err:
    logger.warning(
        f"Primary .dash_background_cache unavailable ({_cache_err}); falling back to local temp dir."
    )
    background_cache = diskcache.Cache(
        str(Path(tempfile.gettempdir()) / "pikachu_dash_background_cache")
    )

background_callback_manager = DiskcacheManager(background_cache)
