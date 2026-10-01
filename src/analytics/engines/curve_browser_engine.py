
def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

import json
from datetime import date
from typing import List, Dict, Any, Tuple
from src.data import dao, unified_dao

class CurveBrowserEngine:
    """
    Engine for querying curve data from the database.
    """

    def load_curve_keys(self) -> List[Tuple]:
        """Load available curve keys from curve_objects."""
        frame = _safe_data(unified_dao.datasets.load('curves.keys'))
        return list(frame.itertuples(index=False, name=None))

    def load_curve_dates(self, curve_key: str) -> List[date]:
        """Load available dates for a given curve key."""
        frame = _safe_data(unified_dao.datasets.load('curves.dates', filters={'curve_key': curve_key}))
        return frame['as_of_date'].tolist()

    def load_curve_snapshot(self, curve_key: str, as_of_date: date) -> Dict[str, Any]:
        """Load the curve snapshot for a given key and date."""
        frame = _safe_data(unified_dao.datasets.load('curves.snapshot', filters={'curve_key': curve_key, 'as_of_date': as_of_date}))
        row = frame.iloc[0].to_dict()
        tenor_rates = row['tenor_rates']
        row['tenor_rates'] = json.loads(tenor_rates) if isinstance(tenor_rates, str) else tenor_rates
        return row

