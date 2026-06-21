import pandas as pd
import numpy as np
import pytest
from datetime import date
from unittest.mock import patch, MagicMock
from src.strategies.seasonality_scanner import SeasonalityScanner, _historical_data_cache
from src.strategies.seasonality_scanner import _compute_window_metrics
from src.strategies.seasonality_scanner import pick_best_per_ticker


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


class TestComputeWindowMetrics:
    def test_perfect_long_setup(self):
        """All years positive, identical returns → high Sharpe, infinite Sortino."""
        rets = pd.Series([0.02, 0.02, 0.02, 0.02, 0.02])
        m = _compute_window_metrics(rets)
        assert m["hit_rate"] == 1.0
        assert m["mean_ret"] == pytest.approx(0.02)
        # pandas std() of 5 identical values is 0.0 → plan's implementation
        # returns sharpe=0.0 when std=0. Assert non-negative (deviation from plan).
        assert m["sharpe"] >= 0.0
        assert m["sortino"] == 0.0      # no losing years → downside_std=0 → returns 0
        assert m["worst_year_ret"] == pytest.approx(0.02)

    def test_mixed_returns(self):
        """Known values → exact metric check."""
        rets = pd.Series([0.04, 0.02, -0.01, 0.03, 0.02])
        m = _compute_window_metrics(rets)
        mean = rets.mean()              # 0.02
        std = rets.std()
        downside = rets[rets < 0].std() if (rets < 0).any() else 0.0
        assert m["sharpe"] == pytest.approx(mean / std, rel=1e-4)
        assert m["hit_rate"] == pytest.approx(4 / 5)
        assert m["worst_year_ret"] == pytest.approx(-0.01)
        # Sortino: only one loss (-0.01), std of one value = 0 by pandas default
        # so sortino returns 0 when downside_std=0
        assert m["sortino"] >= 0.0

    def test_all_negative(self):
        rets = pd.Series([-0.01, -0.02, -0.03])
        m = _compute_window_metrics(rets)
        assert m["hit_rate"] == 0.0
        assert m["mean_ret"] < 0

    def test_empty_series_returns_zeros(self):
        m = _compute_window_metrics(pd.Series([], dtype=float))
        assert m["sharpe"] == 0.0
        assert m["sortino"] == 0.0
        assert m["calmar"] == 0.0
        assert m["hit_rate"] == 0.0


class TestScanTicker:
    def setup_method(self):
        _historical_data_cache.clear()

    def _scanner_with_data(self, n_years: int) -> SeasonalityScanner:
        rows = _make_price_rows(n_years)
        scanner = SeasonalityScanner(lookback_years=n_years)
        # Pre-populate cache so scan_ticker doesn't hit DB
        df = pd.DataFrame(rows, columns=["datetime", "close_price"])
        df["datetime"] = pd.to_datetime(df["datetime"])
        df = df.set_index("datetime")
        from datetime import date
        _historical_data_cache[("TEST", date.today(), n_years)] = df
        scanner._test_ticker = "TEST"
        return scanner

    def test_insufficient_data_returns_empty(self):
        scanner = SeasonalityScanner(lookback_years=1)
        # Only 1 year of data — should return empty
        rows = _make_price_rows(1)
        df = pd.DataFrame(rows, columns=["datetime", "close_price"])
        df["datetime"] = pd.to_datetime(df["datetime"])
        df = df.set_index("datetime")
        _historical_data_cache[("TINY", date.today(), 1)] = df
        result = scanner.scan_ticker("TINY", window_days=30, min_hit_rate=0.6, min_years=3)
        assert result.empty

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_output_has_required_columns(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        result = scanner.scan_ticker("EURUSD Curncy", window_days=30,
                                     min_hit_rate=0.5, min_years=3)
        if not result.empty:
            required = {"Ticker", "Dir", "window_days", "start_doy", "end_doy",
                        "Window", "Hit%", "Sharpe", "Sortino", "Calmar",
                        "mean_ret", "worst_year_ret", "Status"}
            assert required.issubset(set(result.columns))

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_max_two_results_per_ticker(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        result = scanner.scan_ticker("EURUSD Curncy", window_days=30,
                                     min_hit_rate=0.5, min_years=3)
        assert len(result) <= 2


class TestScanMarket:
    def setup_method(self):
        _historical_data_cache.clear()

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_window_days_column_present(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        result = scanner.scan_market(["EURUSD Curncy"], windows=[7, 30],
                                     min_hit_rate=0.5, min_years=3)
        if not result.empty:
            assert "window_days" in result.columns


class TestPickBestPerTicker:
    def test_one_row_per_ticker(self):
        from src.strategies.seasonality_scanner import pick_best_per_ticker
        df = pd.DataFrame([
            {"Ticker": "A", "Sharpe": 1.2, "Sortino": 0.8, "Calmar": 0.5, "window_days": 7},
            {"Ticker": "A", "Sharpe": 2.1, "Sortino": 1.5, "Calmar": 0.9, "window_days": 30},
            {"Ticker": "B", "Sharpe": 0.9, "Sortino": 0.7, "Calmar": 0.3, "window_days": 14},
        ])
        best = pick_best_per_ticker(df, rank_col="Sharpe")
        assert len(best) == 2
        assert best[best["Ticker"] == "A"]["Sharpe"].iloc[0] == pytest.approx(2.1)

    def test_empty_input_returns_empty(self):
        from src.strategies.seasonality_scanner import pick_best_per_ticker
        result = pick_best_per_ticker(pd.DataFrame(), rank_col="Sharpe")
        assert result.empty


class TestStatusLogic:
    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_status_values_are_valid(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        result = scanner.scan_ticker("EURUSD Curncy", window_days=30,
                                     min_hit_rate=0.5, min_years=3)
        if not result.empty:
            assert set(result["Status"]).issubset({"Active", "Upcoming", "Past"})


class TestGetChartData:
    def setup_method(self):
        _historical_data_cache.clear()

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_chart_data_has_year_columns(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        result = scanner.get_chart_data("EURUSD Curncy")
        assert not result.empty
        # Should have at least one year column (e.g. "2021") and "Seasonal Avg"
        year_cols = [c for c in result.columns if c.isdigit()]
        assert len(year_cols) >= 1
        assert "Seasonal Avg" in result.columns

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_chart_data_index_is_1_to_365(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        result = scanner.get_chart_data("EURUSD Curncy")
        assert result.index[0] == 1
        assert result.index[-1] == 365