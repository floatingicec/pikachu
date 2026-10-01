import sys
import datetime
from unittest.mock import MagicMock, patch
import pandas as pd
import numpy as np
import pytest

sys.modules["blpapi"] = MagicMock()
sys.modules["pdblp"] = MagicMock()
sys.modules["bql"] = MagicMock()
sys.modules["blp"] = MagicMock()

from src.analytics.engines.rates_rv_engine import RatesRVEngine, DEFAULT_CURVE_SPREADS

SAMPLE_TENORS = {"3M": 4.0, "1Y": 4.5, "2Y": 4.3, "5Y": 4.1, "10Y": 4.2}


def test_supported_currency_produces_carry_roll() -> None:
    engine = RatesRVEngine()
    result = engine.compute_carry_and_roll("USD", SAMPLE_TENORS, forward_months=3)
    assert isinstance(result, pd.DataFrame)
    assert "Tenor" in result.columns
    assert {"1Y", "2Y", "5Y", "10Y"}.issubset(set(result["Tenor"].tolist()))


def test_unsupported_currency_returns_nan_carry_gracefully() -> None:
    engine = RatesRVEngine()
    for ccy in ("GBP", "JPY", "AUD"):
        result = engine.compute_carry_and_roll(ccy, SAMPLE_TENORS, forward_months=3)
        assert isinstance(result, pd.DataFrame), f"{ccy} should return DataFrame"
        assert not result.empty, f"{ccy} should return rows (NaN carry)"
        carry_col = [c for c in result.columns if "Carry" in c]
        assert carry_col, f"{ccy} missing Carry column"
        assert result[carry_col[0]].isna().all(), f"{ccy} carry values should be NaN"


def test_unsupported_currency_is_logged(caplog) -> None:
    import logging
    engine = RatesRVEngine()
    with caplog.at_level(logging.WARNING, logger="src.analytics.engines.rates_rv_engine"):
        engine.compute_carry_and_roll("GBP", SAMPLE_TENORS, forward_months=3)
    assert any("GBP" in r.message for r in caplog.records)


def _make_history_df(tenors: list) -> pd.DataFrame:
    dates = pd.date_range("2025-01-01", periods=70, freq="B")
    rows = []
    base_rates = {t: 4.0 + i * 0.1 for i, t in enumerate(tenors)}
    rng = np.random.default_rng(42)
    for d in dates:
        rates = {t: base_rates[t] + rng.normal(0, 0.05) for t in tenors}
        rows.append({"date": d.date(), "meta": {"tenor_rates": rates}})
    return pd.DataFrame(rows)


def test_default_spreads_include_2s5s_and_5s10s() -> None:
    names = {s["name"] for s in DEFAULT_CURVE_SPREADS}
    assert "2Y5Y" in names
    assert "5Y10Y" in names
    assert "10Y30Y" in names


def test_historical_zscores_computes_default_spreads() -> None:
    engine = RatesRVEngine()
    history_df = _make_history_df(["2Y", "5Y", "10Y", "30Y"])
    as_of = datetime.date(2025, 4, 1)
    with patch("src.analytics.engines.rates_rv_engine.get_curve_history", return_value=history_df):
        result = engine.compute_historical_zscores("USD-IRS", as_of, lookback_days=65)
    assert isinstance(result, pd.DataFrame)
    tenors = result["Tenor"].tolist()
    assert "2Y5Y" in tenors, f"2Y5Y missing; got: {tenors}"
    assert "5Y10Y" in tenors, f"5Y10Y missing; got: {tenors}"
    assert "2Y5Y10Y_fly" in tenors, f"2Y5Y10Y_fly missing; got: {tenors}"

    live_10Y = result.loc[result["Tenor"] == "10Y", "Live"].values[0]
    live_5Y = result.loc[result["Tenor"] == "5Y", "Live"].values[0]
    live_2Y = result.loc[result["Tenor"] == "2Y", "Live"].values[0]
    live_fly = result.loc[result["Tenor"] == "2Y5Y10Y_fly", "Live"].values[0]
    assert np.isclose(live_fly, 0.625 * live_2Y + 0.375 * live_10Y - live_5Y)


def test_historical_zscores_accepts_extra_spreads() -> None:
    engine = RatesRVEngine()
    history_df = _make_history_df(["1Y", "3Y", "5Y"])
    as_of = datetime.date(2025, 4, 1)
    extra = [{"name": "1Y3Y", "long": "3Y", "short": "1Y"}]
    with patch("src.analytics.engines.rates_rv_engine.get_curve_history", return_value=history_df):
        result = engine.compute_historical_zscores(
            "USD-IRS", as_of, lookback_days=65, extra_spreads=extra
        )
    assert "1Y3Y" in result["Tenor"].tolist()


@pytest.fixture
def deterministic_history_df() -> pd.DataFrame:
    df = _make_history_df(["2Y", "5Y", "10Y", "30Y"])
    latest_date = df["date"].max()
    
    new_rows = []
    for _, row in df.iterrows():
        r_dict = row.to_dict()
        if r_dict["date"] == latest_date:
            meta = r_dict["meta"].copy()
            meta["tenor_rates"] = meta["tenor_rates"].copy()
            meta["tenor_rates"]["10Y"] += 0.5 
            meta["tenor_rates"]["5Y"] -= 0.3
            meta["tenor_rates"]["2Y"] -= 0.2
            r_dict["meta"] = meta
        new_rows.append(r_dict)
    return pd.DataFrame(new_rows)


@pytest.fixture
def mock_engine_deps(deterministic_history_df):
    carry_df = pd.DataFrame({
        "Tenor": ["2Y", "5Y", "10Y", "30Y"],
        "3M Carry": [2.0, -5.0, -3.0, -8.0],
        "3M Roll":  [1.0, -2.0, 1.5, -3.0],
    })
    with patch("src.analytics.engines.rates_rv_engine.get_curve_history", return_value=deterministic_history_df), \
         patch.object(RatesRVEngine, "compute_carry_and_roll", return_value=carry_df):
        yield


def test_generate_trade_ideas_returns_dataframe(mock_engine_deps) -> None:
    engine = RatesRVEngine()
    as_of = datetime.date(2025, 4, 1)
    result = engine.generate_trade_ideas("USD", "USD-IRS", as_of, lookback_days=65)
    required = {"Currency", "Tenor", "Strategy", "Direction", "Conviction", "Rationale"}
    assert required.issubset(result.columns)
    assert not result.empty


def test_generate_trade_ideas_conviction_range(mock_engine_deps) -> None:
    engine = RatesRVEngine()
    as_of = datetime.date(2025, 4, 1)
    result = engine.generate_trade_ideas("USD", "USD-IRS", as_of, lookback_days=65)
    assert not result.empty
    assert result["Conviction"].between(3, 5).all()


def test_generate_trade_ideas_empty_on_no_history() -> None:
    engine = RatesRVEngine()
    with patch("src.analytics.engines.rates_rv_engine.get_curve_history", return_value=pd.DataFrame()):
        result = engine.generate_trade_ideas("USD", "USD-IRS", datetime.date.today())
    assert isinstance(result, pd.DataFrame) and result.empty


def test_generate_trade_ideas_sorted_by_conviction(mock_engine_deps) -> None:
    engine = RatesRVEngine()
    as_of = datetime.date(2025, 4, 1)
    result = engine.generate_trade_ideas("USD", "USD-IRS", as_of, lookback_days=65)
    assert len(result) > 1
    convictions = result["Conviction"].tolist()
    assert convictions == sorted(convictions, reverse=True)


def test_generate_trade_ideas_curve_spread(mock_engine_deps) -> None:
    engine = RatesRVEngine()
    as_of = datetime.date(2025, 4, 1)
    result = engine.generate_trade_ideas("USD", "USD-IRS", as_of, lookback_days=65)
    spread_idea = result[result["Tenor"] == "2Y10Y"]
    assert not spread_idea.empty
    assert spread_idea.iloc[0]["Strategy"] == "Curve Trade"
    assert spread_idea.iloc[0]["Direction"] == "FLATTENER"


def test_generate_trade_ideas_unaligned_carry_reduces_conviction(mock_engine_deps) -> None:
    engine = RatesRVEngine()
    as_of = datetime.date(2025, 4, 1)
    result = engine.generate_trade_ideas("USD", "USD-IRS", as_of, lookback_days=65)
    
    idea_10y = result[result["Tenor"] == "10Y"]
    assert not idea_10y.empty
    assert idea_10y.iloc[0]["Conviction"] == 4
    assert "contradicts" in idea_10y.iloc[0]["Rationale"]
    
    idea_5y = result[result["Tenor"] == "5Y"]
    assert not idea_5y.empty
    assert idea_5y.iloc[0]["Conviction"] == 5
    assert "confirms" in idea_5y.iloc[0]["Rationale"]
