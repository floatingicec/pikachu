import datetime as dt
import json
import pandas as pd
import pytest

from src.backtest import ql_curve_cache
from src.data.access.types import DataResult, DataStatus


def test_quantlib_curve_cache(monkeypatch):
    ql_curve_cache.clear_curve_cache()
    sample = pd.DataFrame(
        {
            "as_of_date": [dt.date(2026, 6, 1)],
            "tenor_rates": [
                json.dumps({"1W": 3.5921, "1M": 3.615, "3M": 3.6523, "6M": 3.70995, "1Y": 3.82})
            ],
        }
    )

    def _fake_load(self, dataset_id, *, filters=None, max_age_hours=24.0, force_refresh=False):
        if dataset_id == "curves.history" and (filters or {}).get("curve_key") == "USD-OIS":
            return DataResult(status=DataStatus.VALID, data=sample)
        return DataResult(status=DataStatus.UNAVAILABLE, data=None)

    monkeypatch.setattr(type(ql_curve_cache.unified_dao.datasets), "load", _fake_load)

    ql_curve_cache.build_and_cache_curves("USD", dt.date(2026, 6, 1))
    df = ql_curve_cache.get_discount_factor("USD", dt.date(2026, 6, 1), 90)
    assert 0.98 < df < 1.0  # Real ~3.65% 3M USD-OIS -> ~0.9909

    with pytest.raises(LookupError, match="UNAVAILABLE"):
        ql_curve_cache.build_and_cache_curves("ZZZ", dt.date(2026, 6, 1))
