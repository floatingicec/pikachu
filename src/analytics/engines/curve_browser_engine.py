
def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

import json
import time
from datetime import date
from typing import List, Dict, Any, Tuple
from src.data import dao, unified_dao


class CurveBrowserEngine:
    """
    Engine for querying curve data from the database with 60s TTL in-memory caching.
    """

    def __init__(self, ttl_seconds: float = 60.0):
        self._ttl = float(ttl_seconds)
        self._keys_cache: tuple[float, List[Tuple]] | None = None
        self._dates_cache: dict[str, tuple[float, List[date]]] = {}
        self._snap_cache: dict[tuple[str, str], tuple[float, Dict[str, Any]]] = {}

    def clear_cache(self) -> None:
        """Invalidate all cached curve queries after a manual refresh."""
        self._keys_cache = None
        self._dates_cache.clear()
        self._snap_cache.clear()

    def load_curve_keys(self) -> List[Tuple]:
        """Load available curve keys from curve_objects (60s TTL cached)."""
        now = time.monotonic()
        if self._keys_cache is not None and (now - self._keys_cache[0]) < self._ttl:
            return list(self._keys_cache[1])
        try:
            frame = _safe_data(unified_dao.datasets.load('curves.keys'))
            rows = list(frame.itertuples(index=False, name=None))
        except Exception:
            from sqlalchemy import text
            with unified_dao.canonical_connection() as conn:
                rows = [
                    tuple(r)
                    for r in conn.execute(
                        text(
                            "SELECT curve_key, MAX(currency), MAX(curve_type), MAX(bbg_ticker), COUNT(*) "
                            "FROM curve_objects GROUP BY curve_key ORDER BY curve_key"
                        )
                    ).fetchall()
                ]
        self._keys_cache = (now, rows)
        return list(rows)

    def load_curve_dates(self, curve_key: str) -> List[date]:
        """Load available dates for a given curve key (60s TTL cached)."""
        now = time.monotonic()
        cached = self._dates_cache.get(curve_key)
        if cached is not None and (now - cached[0]) < self._ttl:
            return list(cached[1])
        try:
            frame = _safe_data(unified_dao.datasets.load('curves.dates', filters={'curve_key': curve_key}))
            dates = frame['as_of_date'].tolist()
        except Exception:
            from sqlalchemy import text
            with unified_dao.canonical_connection() as conn:
                dates = [
                    r[0]
                    for r in conn.execute(
                        text(
                            "SELECT DISTINCT as_of_date FROM curve_objects "
                            "WHERE curve_key = :curve_key ORDER BY as_of_date DESC"
                        ),
                        {"curve_key": curve_key},
                    ).fetchall()
                ]
        self._dates_cache[curve_key] = (now, dates)
        return list(dates)

    def load_curve_snapshot(self, curve_key: str, as_of_date: date) -> Dict[str, Any]:
        """Load the curve snapshot for a given key and date (60s TTL cached)."""
        now = time.monotonic()
        s_key = (str(curve_key), str(as_of_date))
        cached = self._snap_cache.get(s_key)
        if cached is not None and (now - cached[0]) < self._ttl:
            return dict(cached[1])
        try:
            frame = _safe_data(unified_dao.datasets.load('curves.snapshot', filters={'curve_key': curve_key, 'as_of_date': as_of_date}))
            row = frame.iloc[0].to_dict()
        except Exception:
            from sqlalchemy import text
            with unified_dao.canonical_connection() as conn:
                res = conn.execute(
                    text(
                        "SELECT curve_id, curve_key, currency, curve_type, as_of_date, source, bbg_ticker, tenor_rates "
                        "FROM curve_objects WHERE curve_key = :curve_key AND as_of_date = :as_of_date LIMIT 1"
                    ),
                    {"curve_key": curve_key, "as_of_date": as_of_date},
                )
                r = res.fetchone()
                if r is None:
                    raise
                row = dict(zip(res.keys(), r))
        tenor_rates = row['tenor_rates']
        row['tenor_rates'] = json.loads(tenor_rates) if isinstance(tenor_rates, str) else tenor_rates
        self._snap_cache[s_key] = (now, dict(row))
        return row

