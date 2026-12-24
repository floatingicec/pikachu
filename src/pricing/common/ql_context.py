# -*- coding: utf-8 -*-
"""Thread-safe QuantLib global evaluationDate context manager (Layer 1 Kernel).

QuantLib stores ``Settings.instance().evaluationDate`` in a process-global
singleton. Concurrent Dash callbacks, ThreadPoolExecutor workers, or nested
scenario bumps that mutate ``evaluationDate`` without mutual exclusion corrupt
sibling pricing calls. All QuantLib curve construction and option/bond/swap
pricing MUST execute inside ``with ql_eval_context(as_of_date):``.
"""
from __future__ import annotations

from contextlib import contextmanager
import datetime as dt
import threading
from typing import Any, Iterator

import pandas as pd
import QuantLib as ql

_QL_EVAL_LOCK = threading.RLock()


def get_ql_eval_lock() -> threading.RLock:
    """Return the canonical process-wide reentrant lock guarding QuantLib globals."""
    return _QL_EVAL_LOCK


def to_ql_date(as_of_date: Any) -> ql.Date:
    """Convert date/datetime/Timestamp/ISO string/ql.Date into ``ql.Date``."""
    if as_of_date is None:
        return ql.Date.todaysDate()
    if isinstance(as_of_date, ql.Date):
        return as_of_date
    if isinstance(as_of_date, str):
        as_of_date = pd.to_datetime(as_of_date)
    if hasattr(as_of_date, "to_pydatetime"):
        as_of_date = as_of_date.to_pydatetime()
    if isinstance(as_of_date, (dt.datetime, dt.date)):
        return ql.Date(as_of_date.day, as_of_date.month, as_of_date.year)
    raise TypeError(f"Cannot convert {type(as_of_date)!r} to QuantLib.Date")


@contextmanager
def ql_eval_context(as_of_date: Any) -> Iterator[ql.Date]:
    """Acquire process-wide RLock, set QuantLib evaluationDate, and restore on exit."""
    calc_date = to_ql_date(as_of_date)
    with _QL_EVAL_LOCK:
        prev_date = ql.Settings.instance().evaluationDate
        ql.Settings.instance().evaluationDate = calc_date
        try:
            yield calc_date
        finally:
            ql.Settings.instance().evaluationDate = prev_date


__all__ = ["get_ql_eval_lock", "ql_eval_context", "to_ql_date"]
