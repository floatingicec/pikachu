import numpy as np
import pandas as pd
import pytest

from src.data.access import DataResult, DataStatus
from src.strategies.rate_decision import (
    RateDecisionEngine,
    sanitize_central_bank_futures_feed,
)


def test_rejection_of_100_placeholder_when_policy_rate_positive():
    df = pd.DataFrame(
        {
            "contract": ["FF1", "FF2", "FF3", "FF4"],
            "close": [94.75, 100.00, 99.95, 94.60],
            "volume": [12000, 0, 50, 8500],
            "open_interest": [45000, 0, 100, 32000],
        }
    )
    cleaned = sanitize_central_bank_futures_feed(
        df,
        current_target_rate=5.25,
        allow_negative_rates=False,
        price_col="close",
        volume_col="volume",
        open_int_col="open_interest",
    )

    assert "FF2" not in cleaned["contract"].values
    assert "FF3" not in cleaned["contract"].values
    assert set(cleaned["contract"].values) == {"FF1", "FF4"}
    assert all(cleaned["close"] < 99.90)


def test_retention_of_valid_contracts_with_zero_volume_but_positive_open_interest():
    df = pd.DataFrame(
        {
            "contract": ["SFR1", "SFR2", "SFR3"],
            "close": [95.50, 95.40, 95.30],
            "volume": [0, 500, 0],
            "open_interest": [12000, 0, 0],
        }
    )
    cleaned = sanitize_central_bank_futures_feed(
        df,
        current_target_rate=4.50,
        allow_negative_rates=False,
        price_col="close",
        volume_col="volume",
        open_int_col="open_interest",
    )

    # SFR1 has volume=0 but open_interest=12000 -> Retained
    # SFR2 has volume=500 -> Retained
    # SFR3 has volume=0 and open_interest=0 -> Filtered
    assert "SFR1" in cleaned["contract"].values
    assert "SFR2" in cleaned["contract"].values
    assert "SFR3" not in cleaned["contract"].values
    assert len(cleaned) == 2


def test_negative_rate_regime_preserves_negative_rates():
    # In negative rate regime (e.g. SNB / BOJ / ECB historically), price > 100.0 (e.g. 100.25 => -0.25% yield)
    df = pd.DataFrame(
        {
            "contract": ["EUR1", "EUR2", "EUR3", "EUR4"],
            "close": [100.25, 100.00, 100.40, 90.00],
            "volume": [5000, 0, 1000, 2000],
            "open_interest": [20000, 0, 15000, 5000],
        }
    )
    cleaned = sanitize_central_bank_futures_feed(
        df,
        current_target_rate=-0.25,
        allow_negative_rates=True,
        price_col="close",
        volume_col="volume",
        open_int_col="open_interest",
    )

    # 100.25 (yield -0.25%) and 100.40 (yield -0.40%) are valid in negative rate regimes
    # 100.00 with 0 volume & 0 open interest is a placeholder -> filtered
    # 90.00 (yield 10.00%) has abs(10.0 - (-0.25)) = 10.25 > 3.50% outlier -> filtered
    assert "EUR1" in cleaned["contract"].values
    assert "EUR3" in cleaned["contract"].values
    assert "EUR2" not in cleaned["contract"].values
    assert "EUR4" not in cleaned["contract"].values


def test_strip_out_null_nan_and_negative_prices():
    df = pd.DataFrame(
        {
            "contract": ["C1", "C2", "C3", "C4", "C5"],
            "close": [95.0, np.nan, None, -5.0, 0.0],
            "volume": [100, 100, 100, 100, 100],
        }
    )
    cleaned = sanitize_central_bank_futures_feed(
        df,
        current_target_rate=5.0,
        allow_negative_rates=False,
        price_col="close",
        volume_col="volume",
    )

    assert len(cleaned) == 1
    assert cleaned.iloc[0]["contract"] == "C1"


def test_outlier_yield_filtering():
    df = pd.DataFrame(
        {
            "contract": ["FF1", "FF2", "FF3"],
            "close": [95.0, 91.0, 80.0],  # yields: 5.0%, 9.0%, 20.0%
            "volume": [1000, 1000, 1000],
        }
    )
    # Current target rate = 5.0%. Threshold is 3.50%.
    # 95.0 -> yield 5.0%, diff = 0.0% -> Keep
    # 91.0 -> yield 9.0%, diff = 4.0% > 3.5% -> Filter
    # 80.0 -> yield 20.0%, diff = 15.0% > 3.5% -> Filter
    cleaned = sanitize_central_bank_futures_feed(
        df,
        current_target_rate=5.0,
        allow_negative_rates=False,
        price_col="close",
        volume_col="volume",
    )

    assert list(cleaned["contract"].values) == ["FF1"]
    assert cleaned.iloc[0]["implied_yield"] == 5.0


def test_handles_empty_or_none_feed_gracefully():
    assert sanitize_central_bank_futures_feed(None, current_target_rate=5.0).empty
    assert sanitize_central_bank_futures_feed(pd.DataFrame(), current_target_rate=5.0).empty


class _MockMarket:
    def __init__(self, df):
        self.df = df

    def history(self, **kwargs):
        return DataResult(data=self.df, status=DataStatus.VALID)


class _MockDatasets:
    def __init__(self, df):
        self.df = df

    def load(self, dataset_id, **kwargs):
        return DataResult(data=self.df, status=DataStatus.VALID)


class _MockDAO:
    def __init__(self, market_df, meeting_df=None):
        self.market = _MockMarket(market_df)
        self.datasets = _MockDatasets(meeting_df if meeting_df is not None else pd.DataFrame())


def test_rate_decision_engine_filters_glitched_futures_in_probabilities():
    # Simulate FF1 with valid price (94.75), FF2 with 100.00 glitch, FF3 with valid price (94.50)
    symbols = [f"FF{i} Comdty" for i in range(1, 13)]
    prices = [94.75, 100.00, 94.50] + [94.40] * 9
    market_df = pd.DataFrame(
        {
            "trade_date": [pd.Timestamp.today().date()] * len(symbols),
            "symbol": symbols,
            "close_price": prices,
        }
    )
    meetings_df = pd.DataFrame(
        {
            "cb_code": ["US", "US", "US"],
            "event_date": [
                pd.Timestamp.today().date() + pd.DateOffset(days=5),
                pd.Timestamp.today().date() + pd.DateOffset(months=1, days=5),
                pd.Timestamp.today().date() + pd.DateOffset(months=2, days=5),
            ],
        }
    )

    dao = _MockDAO(market_df, meetings_df)
    engine = RateDecisionEngine(data_access=dao)

    probs = engine.calculate_meeting_probabilities(rate_source="FF")
    # FF2 had price 100.00, so Month 1 meeting must not have glitched 0.00% rate
    assert not probs.empty
    assert not (probs["Implied Rate (%)"] == 0.0).any()
    assert all(probs["Implied Rate (%)"] > 4.0)


def test_rate_decision_engine_handles_all_filtered_data_gracefully():
    # All prices glitched at 100.00
    symbols = [f"FF{i} Comdty" for i in range(1, 13)]
    market_df = pd.DataFrame(
        {
            "trade_date": [pd.Timestamp.today().date()] * len(symbols),
            "symbol": symbols,
            "close_price": [100.00] * len(symbols),
        }
    )
    dao = _MockDAO(market_df)
    engine = RateDecisionEngine(data_access=dao)

    probs = engine.calculate_meeting_probabilities(rate_source="FF", current_target_rate=5.0)
    assert isinstance(probs, pd.DataFrame)
    assert probs.empty
