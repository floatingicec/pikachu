# -*- coding: utf-8 -*-
"""Verify CurvePCAEngine.fetch_curve_history forwards allow_ingest to load_live_history."""
import pandas as pd

from src.pricing.rates.curve_pca_engine import CurvePCAEngine
from src.pricing.rates.live_curve_loader import RATE_TICKER_MAP


def _fake_long_history(tenors=("2Y", "5Y", "10Y"), n_dates: int = 35) -> pd.DataFrame:
    dates = pd.bdate_range("2026-01-01", periods=n_dates)
    rows = []
    for i, d in enumerate(dates):
        for j, t in enumerate(tenors):
            rows.append({
                "trade_date": d,
                "symbol": RATE_TICKER_MAP["USD"][t][0],
                "close_price": 4.0 + 0.1 * j + 0.005 * i,
            })
    return pd.DataFrame(rows)


def test_fetch_curve_history_forwards_allow_ingest_flag(monkeypatch):
    import src.data.access.live_helpers as live_helpers

    calls = []
    tenors = ("2Y", "5Y", "10Y")
    fake_df = _fake_long_history(tenors=tenors, n_dates=35)

    def _fake_load_live_history(dao, **kwargs):
        calls.append(kwargs)
        return fake_df

    monkeypatch.setattr(live_helpers, "load_live_history", _fake_load_live_history)
    eng = CurvePCAEngine(data_access=object())

    df_false = eng.fetch_curve_history("USD", lookback_days=120, tenors=tenors, min_obs=30, allow_ingest=False)
    df_default = eng.fetch_curve_history("USD", lookback_days=120, tenors=tenors, min_obs=30)

    assert len(calls) == 2
    assert calls[0]["allow_ingest"] is False
    assert calls[1]["allow_ingest"] is True
    assert list(df_false.columns) == ["2Y", "5Y", "10Y"]
    assert list(df_default.columns) == ["2Y", "5Y", "10Y"]
    assert len(df_false) == 35
    assert len(df_default) == 35
