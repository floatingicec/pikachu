import sys
from unittest.mock import MagicMock, patch
import pandas as pd
import numpy as np
import pytest

sys.modules["blpapi"] = MagicMock()
sys.modules["pdblp"] = MagicMock()
sys.modules["bql"] = MagicMock()
sys.modules["blp"] = MagicMock()

from src.risk.rates_rv_engine import RatesRVEngine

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
    with caplog.at_level(logging.WARNING, logger="src.risk.rates_rv_engine"):
        engine.compute_carry_and_roll("GBP", SAMPLE_TENORS, forward_months=3)
    assert any("GBP" in r.message for r in caplog.records)
