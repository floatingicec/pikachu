from __future__ import annotations

import inspect

import pandas as pd
import pytest

from src.data.access.types import DataResult, DataStatus, DataUnavailableError
from src.pricing import swaption_pricer


def test_swaption_pricer_has_no_sql_or_random_data_fallback():
    source = inspect.getsource(swaption_pricer)

    assert "get_pooled_engine" not in source
    assert "np.random" not in source


def test_swaption_cube_unavailable_is_explicit(monkeypatch):
    class _Datasets:
        def load(self, dataset_id):
            assert dataset_id == "pricing.swaption_vol_cube"
            return DataResult(data=None, status=DataStatus.UNAVAILABLE)

    class _DAO:
        datasets = _Datasets()

    monkeypatch.setattr(swaption_pricer, "dao", _DAO(), raising=False)

    with pytest.raises(DataUnavailableError):
        swaption_pricer.SwaptionPricer()


def test_missing_requested_swaption_point_is_not_defaulted():
    pricer = swaption_pricer.SwaptionPricer(
        pd.DataFrame(
            [{"Expiry": "1Y", "Tenor": "5Y", "NormalVol_bps": 81.0}]
        )
    )

    with pytest.raises(LookupError):
        pricer.get_vol("2Y", "10Y")
