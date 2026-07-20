import json
from datetime import date
from typing import List, Dict, Any, Tuple

class CurveBrowserEngine:
    """
    Engine for querying curve data from the database.
    """

    def load_curve_keys(self) -> List[Tuple]:
        """Load available curve keys from curve_objects."""
        from src.core.dao import get_dashboard_dao
        from sqlalchemy import text
        with get_dashboard_dao()._engine().connect() as conn:
            rows = conn.execute(text("""
                SELECT DISTINCT curve_key, currency, curve_type, bbg_ticker,
                       COUNT(DISTINCT as_of_date) as snapshots
                FROM curve_objects
                GROUP BY curve_key, currency, curve_type, bbg_ticker
                ORDER BY currency, curve_type
            """)).fetchall()
        return rows

    def load_curve_dates(self, curve_key: str) -> List[date]:
        """Load available dates for a given curve key."""
        from src.core.dao import get_dashboard_dao
        from sqlalchemy import text
        with get_dashboard_dao()._engine().connect() as conn:
            rows = conn.execute(text("""
                SELECT DISTINCT as_of_date
                FROM curve_objects
                WHERE curve_key = :ck
                ORDER BY as_of_date DESC
            """), {'ck': curve_key}).fetchall()
        return [r[0] for r in rows]

    def load_curve_snapshot(self, curve_key: str, as_of_date: date) -> Dict[str, Any]:
        """Load the curve snapshot for a given key and date."""
        from src.core.dao import get_dashboard_dao
        from sqlalchemy import text
        with get_dashboard_dao()._engine().connect() as conn:
            row = conn.execute(text("""
                SELECT curve_id, curve_key, currency, curve_type, as_of_date,
                       source, bbg_ticker, tenor_rates
                FROM curve_objects
                WHERE curve_key = :ck AND as_of_date = :ad
                LIMIT 1
            """), {'ck': curve_key, 'ad': as_of_date}).fetchone()
        if row:
            return {
                'curve_id': row[0],
                'curve_key': row[1],
                'currency': row[2],
                'curve_type': row[3],
                'as_of_date': row[4],
                'source': row[5],
                'bbg_ticker': row[6],
                'tenor_rates': json.loads(row[7]) if isinstance(row[7], str) else row[7],
            }
        return {}
