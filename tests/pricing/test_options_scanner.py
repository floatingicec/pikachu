import datetime as dt
from types import SimpleNamespace
import numpy as np
import pandas as pd

from src.pricing.options_scanner import get_implied_rates


class _Result:
    def __init__(self, data=None):
        self._data = data

    def require_usable(self):
        return self._data


def test_get_implied_rates_falls_back_per_missing_usd_ois_tenor():
    val_date = dt.datetime(2026, 7, 19)
    usd_rates = pd.DataFrame(
        {
            "USSO1Z Curncy": [5.1],
            "USSO2Z Curncy": [5.0],
            "USSO3Z Curncy": [np.nan],
            "USSO6Z Curncy": [4.8],
            "USSO1 Curncy": [4.5],
        },
        index=[val_date],
    )
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kwargs: _Result(usd_rates)
        ),
        datasets=SimpleNamespace(
            load=lambda *args, **kwargs: _Result(pd.DataFrame())
        )
    )

    rates = get_implied_rates(["USDCNH"], val_date, [1, 3, 6, 12], data_access=fake)

    assert rates["USDCNH"][1]["rf"] == 0.051
    assert rates["USDCNH"][3]["rf"] == 0.051
    assert rates["USDCNH"][6]["rf"] == 0.048
    assert rates["USDCNH"][12]["rf"] == 0.045
