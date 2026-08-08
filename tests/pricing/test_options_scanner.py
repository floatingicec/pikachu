import datetime as dt

import numpy as np
import pandas as pd

from src.pricing.options_scanner import get_implied_rates


def test_get_implied_rates_falls_back_per_missing_usd_ois_tenor(monkeypatch):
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

    def fake_history(tickers, start_date, end_date):
        if "USSO3Z Curncy" in tickers:
            return usd_rates
        return pd.DataFrame()

    monkeypatch.setattr("src.pricing.options_scanner.data_loader.get_history", fake_history)

    rates = get_implied_rates(["USDCNH"], val_date, [1, 3, 6, 12])

    assert rates["USDCNH"][1]["rf"] == 0.051
    assert rates["USDCNH"][3]["rf"] == 0.05
    assert rates["USDCNH"][6]["rf"] == 0.048
    assert rates["USDCNH"][12]["rf"] == 0.045
