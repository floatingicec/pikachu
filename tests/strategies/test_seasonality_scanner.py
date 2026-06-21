import pandas as pd
import numpy as np
import pytest
from datetime import date
from unittest.mock import patch, MagicMock
from src.strategies.seasonality_scanner import SeasonalityScanner, _historical_data_cache


def _make_engine_mock(rows: list[tuple]) -> MagicMock:
    """Return a mock engine whose connect().__enter__.execute() yields rows."""
    conn = MagicMock()
    result = MagicMock()
    result.fetchall.return_value = rows
    result.keys.return_value = ['datetime', 'close_price']
    conn.__enter__ = lambda s: conn
    conn.__exit__ = MagicMock(return_value=False)
    conn.execute.return_value = result
    engine = MagicMock()
    engine.connect.return_value = conn
    return engine


def _make_price_rows(n_years: int = 5) -> list[tuple]:
    """Generate n_years * 252 daily price rows starting 2021-01-04."""
    dates = pd.date_range("2021-01-04", periods=n_years * 252, freq="B")
    prices = 100.0 + np.cumsum(np.random.randn(len(dates)) * 0.5)
    return [(d.date(), float(p)) for d, p in zip(dates, prices)]


class TestGetHistoricalData:
    def setup_method(self):
        _historical_data_cache.clear()

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_returns_dataframe_with_correct_shape(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        df = scanner.get_historical_data("EURUSD Curncy")
        assert not df.empty
        assert "close_price" in df.columns
        assert df.index.name == "datetime"

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_caches_result(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        scanner.get_historical_data("EURUSD Curncy")
        scanner.get_historical_data("EURUSD Curncy")
        # DB should only be called once
        assert mock_engine.return_value.connect.call_count == 1

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_returns_empty_on_db_error(self, mock_engine):
        mock_engine.return_value.connect.side_effect = Exception("DB down")
        scanner = SeasonalityScanner()
        df = scanner.get_historical_data("EURUSD Curncy")
        assert df.empty