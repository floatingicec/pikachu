# -*- coding: utf-8 -*-
"""Callback error logging for the Dash application (audit Phase 0.1).

The live browser audit recorded 32 callbacks returning HTTP 500 with no attributable
traceback — production Dash returns a generic 500 body, and the failing callbacks only
surfaced as ``RuntimeError: Bloomberg returned no history …`` in the process stderr.

:func:`install_callback_error_logging` wraps every non-background callback so the failure
is logged with its callback id and full stack through the centralized loguru pipeline
(``src.core.logging_setup`` → ``outputs/system_audit.log``).  The wrapper re-raises, so
Dash's own behaviour is unchanged.

Kept dependency-light (no Dash import) so it is unit testable without booting the app.
"""
from __future__ import annotations

import functools
import logging
from typing import Any, Callable

logger = logging.getLogger(__name__)


def with_error_logging(callback_id: str, fn: Callable[..., Any]) -> Callable[..., Any]:
    """Return ``fn`` wrapped so failures are logged with ``callback_id`` then re-raised."""

    @functools.wraps(fn)
    def _wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:
            logger.exception("callback FAILED: %s", callback_id)
            raise

    _wrapper._pikachu_error_logged = True  # type: ignore[attr-defined]
    return _wrapper


def install_callback_error_logging(dash_app: Any) -> int:
    """Attach traceback logging to every non-background callback; return the count wrapped.

    Background callbacks are skipped because their manager inspects the handler signature.
    Idempotent: already-wrapped callbacks are left alone.
    """
    wrapped = 0
    for callback_id, entry in list(getattr(dash_app, "callback_map", {}).items()):
        if not isinstance(entry, dict):
            continue
        fn = entry.get("callback")
        if not callable(fn) or entry.get("background") or getattr(fn, "_pikachu_error_logged", False):
            continue
        entry["callback"] = with_error_logging(callback_id, fn)
        wrapped += 1
    logger.info("callback error logging installed on %d callbacks", wrapped)
    return wrapped
