"""Shared helpers for delta-first live DAO market history queries.

Routes live interactive dashboard and engine requests through
``dao.market.ensure_history`` (canonical-first MariaDB read + quota-governed
delta refresh) while preserving strict ``AccessPolicy.BACKTEST`` point-in-time
isolation when an explicit historical ``as_of`` date is requested or when
invoked inside a ``dao.snapshot_context(policy=AccessPolicy.BACKTEST)``.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Sequence

from src.data.access.types import AccessPolicy


def _coerce_date(value: date | datetime | str | None, fallback: date) -> date:
    """Convert date/datetime/ISO string to a ``date`` instance."""
    if value is None:
        return fallback
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip()[:10])


def _is_historical_as_of(as_of: date | datetime | str | None) -> bool:
    """Return True when caller requested a strictly historical PIT cutoff."""
    if as_of is None:
        return False
    return _coerce_date(as_of, date.today()) < date.today()


def _to_cutoff_datetime(as_of: date | datetime | str) -> datetime:
    """Normalize an explicit historical ``as_of`` to a timezone-aware UTC cutoff."""
    if isinstance(as_of, datetime):
        return as_of if as_of.tzinfo is not None else as_of.replace(tzinfo=timezone.utc)
    d = _coerce_date(as_of, date.today())
    return datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=timezone.utc)


def load_live_history(
    data_access: Any,
    symbols: Sequence[str],
    start: date | datetime | str,
    end: date | datetime | str | None = None,
    *,
    fields: Sequence[str] = ("close_price",),
    as_of: date | datetime | str | None = None,
    allow_ingest: bool = True,
    force_refresh: bool = False,
    provider_priority: Sequence[str] | None = None,
) -> Any:
    """Load market history via ``ensure_history`` for live views or PIT BACKTEST for past ``as_of``."""
    today = date.today()
    sym_tuple, fld_tuple = tuple(symbols), tuple(fields)
    start_dt, end_dt = _coerce_date(start, today), _coerce_date(end, today)
    market = getattr(data_access, "market", data_access)

    if _is_historical_as_of(as_of):
        pit_date = _coerce_date(as_of, end_dt)
        cutoff = _to_cutoff_datetime(as_of)  # type: ignore[arg-type]
        return market.history(
            symbols=sym_tuple, start=start_dt, end=min(end_dt, pit_date),
            fields=fld_tuple, policy=AccessPolicy.BACKTEST, knowledge_cutoff=cutoff,
        )

    ensure_fn = getattr(market, "ensure_history", None)
    if callable(ensure_fn):
        kwargs: dict[str, Any] = {
            "symbols": sym_tuple,
            "start": start_dt,
            "end": end_dt,
            "fields": fld_tuple,
            "allow_ingest": allow_ingest,
            "force_refresh": force_refresh,
        }
        if provider_priority is not None:
            kwargs["provider_priority"] = tuple(provider_priority)
        return ensure_fn(**kwargs)
    return market.history(symbols=sym_tuple, start=start_dt, end=end_dt, fields=fld_tuple)


__all__ = ["load_live_history"]
