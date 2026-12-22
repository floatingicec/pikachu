# -*- coding: utf-8 -*-
"""Health/readiness payload for the Dash daemon.

Audit context (Phase 0.3): the live audit could only infer daemon health from
connection refusals, and the UI itself reported ``BLOCKED`` / ``AS OF`` dates that were
inconsistent with the data returned by the DAO.  ``/healthz`` gives operators and the
audit harness a single cheap endpoint, with an optional ``?probe=1`` DAO round-trip.

The payload builder lives here (rather than inside ``app.py``) so it can be unit tested
without importing the whole Dash application.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import os
import time
from typing import Any

PROBE_SYMBOL = "EURUSD Curncy"
PROBE_LOOKBACK_DAYS = 30
SERVER_BOOT_ID = f"{os.getpid()}-{time.time_ns()}"


def build_health_payload(probe: bool = False, now: datetime | None = None) -> dict[str, Any]:
    """Return the ``/healthz`` body.  Never raises."""
    moment = now or datetime.now()
    payload: dict[str, Any] = {
        "status": "ok",
        "service": "pikachu-dash",
        "time": moment.isoformat(timespec="seconds"),
        "pid": os.getpid(),
        "boot_id": SERVER_BOOT_ID,
    }
    if not probe:
        return payload

    payload["dao"] = _probe_dao(moment)
    return payload


def _probe_dao(moment: datetime) -> dict[str, Any]:
    try:
        from src.data import dao as unified_dao
    except Exception as exc:  # pragma: no cover - import failure is environmental
        return {"status": "UNAVAILABLE", "error": f"{type(exc).__name__}: {exc}"[:200]}

    try:
        today = moment.date() if isinstance(moment, datetime) else date.today()
        result = unified_dao.market.history(
            symbols=(PROBE_SYMBOL,),
            start=today - timedelta(days=PROBE_LOOKBACK_DAYS),
            end=today,
            fields=("close_price",),
        )
    except Exception as exc:
        return {"status": "ERROR", "error": f"{type(exc).__name__}: {exc}"[:200]}

    frame = getattr(result, "data", None)
    warnings = [getattr(w, "message", str(w)) for w in (getattr(result, "warnings", ()) or ())]
    status = getattr(result, "status", "UNKNOWN")
    return {
        "status": getattr(status, "value", str(status)),
        "rows": 0 if frame is None else int(len(frame)),
        "probe_symbol": PROBE_SYMBOL,
        "warnings": warnings[:5],
    }
