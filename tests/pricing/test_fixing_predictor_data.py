"""
Unit and Integration Tests for FixingMarketDataAdapter.
Tests data acquisition for HKD HIBOR, SGD SORA, and THB THOR,
verifying both real Bloomberg connectivity handling and clean synthetic mock fallbacks.
"""

import datetime
from unittest.mock import patch, MagicMock
import numpy as np
import pandas as pd
import pytest

from src.pricing.rates.fixing_predictor.dao_market_data import FixingMarketDataAdapter


SUPPORTED_BENCHMARKS = ["HKD_HIBOR", "SGD_SORA", "THB_THOR"]
REQUIRED_SNAPSHOT_KEYS = {
    "benchmark",
    "timestamp",
    "fixing",
    "policy_rate",
    "sofr",
    "fx_spot",
    "fx_fwd",
    "aggregate_balance",
    "intraday_vwap",
    "intraday_volume_ratio",
}
REQUIRED_HISTORICAL_COLUMNS = [
    "fixing",
    "policy_rate",
    "sofr",
    "fx_spot",
    "fx_fwd",
    "aggregate_balance",
]


class TestFixingMarketDataAdapterInit:
    """Tests adapter initialization with mock and live modes."""

    def test_init_default(self):
        adapter = FixingMarketDataAdapter()
        assert adapter.use_mock is False

    def test_init_with_mock_flag(self):
        adapter = FixingMarketDataAdapter(use_mock=True)
        assert adapter.use_mock is True


class TestLatestSnapshot:
    """Tests for get_latest_snapshot across benchmarks."""

    @pytest.mark.parametrize("benchmark", SUPPORTED_BENCHMARKS)
    def test_get_latest_snapshot_mock_keys_and_types(self, benchmark):
        adapter = FixingMarketDataAdapter(use_mock=True)
        snapshot = adapter.get_latest_snapshot(benchmark)

        assert isinstance(snapshot, dict)
        assert REQUIRED_SNAPSHOT_KEYS.issubset(snapshot.keys())
        assert snapshot["benchmark"] == benchmark
        assert isinstance(snapshot["timestamp"], datetime.datetime)

        # Check numeric types
        for key in [
            "fixing",
            "policy_rate",
            "sofr",
            "fx_spot",
            "fx_fwd",
            "aggregate_balance",
            "intraday_vwap",
            "intraday_volume_ratio",
        ]:
            val = snapshot[key]
            assert isinstance(val, (int, float)), f"{key} should be numeric, got {type(val)}"
            assert not np.isnan(val), f"{key} should not be NaN"

        # Check domain ranges
        assert 0.0 <= snapshot["intraday_volume_ratio"] <= 1.0
        assert snapshot["fx_spot"] > 0.0
        assert snapshot["aggregate_balance"] > 0.0

    @pytest.mark.parametrize("benchmark", SUPPORTED_BENCHMARKS)
    def test_get_latest_snapshot_realistic_levels(self, benchmark):
        adapter = FixingMarketDataAdapter(use_mock=True)
        snapshot = adapter.get_latest_snapshot(benchmark)

        if benchmark == "HKD_HIBOR":
            assert 7.70 <= snapshot["fx_spot"] <= 7.90
            assert 1.0 <= snapshot["fixing"] <= 8.0
        elif benchmark == "SGD_SORA":
            assert 1.20 <= snapshot["fx_spot"] <= 1.45
            assert 1.0 <= snapshot["fixing"] <= 6.0
        elif benchmark == "THB_THOR":
            assert 30.0 <= snapshot["fx_spot"] <= 40.0
            assert 0.5 <= snapshot["fixing"] <= 5.0

    def test_get_latest_snapshot_invalid_benchmark(self):
        adapter = FixingMarketDataAdapter(use_mock=True)
        with pytest.raises(ValueError, match="Unsupported benchmark"):
            adapter.get_latest_snapshot("EUR_ESTR")

    def test_get_latest_snapshot_case_insensitivity(self):
        adapter = FixingMarketDataAdapter(use_mock=True)
        snap1 = adapter.get_latest_snapshot("hkd_hibor")
        assert snap1["benchmark"] == "HKD_HIBOR"


class TestHistoricalSeries:
    """Tests for get_historical_series across benchmarks."""

    @pytest.mark.parametrize("benchmark", SUPPORTED_BENCHMARKS)
    def test_get_historical_series_structure(self, benchmark):
        adapter = FixingMarketDataAdapter(use_mock=True)
        start_date = "2026-01-01"
        end_date = "2026-01-31"

        df = adapter.get_historical_series(benchmark, start_date, end_date)

        assert isinstance(df, pd.DataFrame)
        assert isinstance(df.index, pd.DatetimeIndex)
        assert len(df) > 0

        for col in REQUIRED_HISTORICAL_COLUMNS:
            assert col in df.columns, f"Missing required column {col}"
            assert not df[col].isnull().any(), f"Column {col} has NaN values"
            assert (df[col].dtype.kind in "fc"), f"Column {col} should be numeric"

    def test_get_historical_series_date_ordering(self):
        adapter = FixingMarketDataAdapter(use_mock=True)
        df = adapter.get_historical_series("HKD_HIBOR", "2026-01-05", "2026-01-20")
        assert df.index.is_monotonic_increasing

    def test_get_historical_series_invalid_benchmark(self):
        adapter = FixingMarketDataAdapter(use_mock=True)
        with pytest.raises(ValueError, match="Unsupported benchmark"):
            adapter.get_historical_series("USD_SOFR", "2026-01-01", "2026-01-31")

    def test_get_historical_series_invalid_dates(self):
        adapter = FixingMarketDataAdapter(use_mock=True)
        with pytest.raises(ValueError):
            adapter.get_historical_series("HKD_HIBOR", "2026-02-01", "2026-01-01")


class TestOfflineFallback:
    """Ensure clean fallback to synthetic data when Bloomberg/xbbg is offline."""

    def test_fallback_when_xbbg_not_available(self):
        # Even with use_mock=False, when xbbg is missing/fails, should cleanly fallback
        adapter = FixingMarketDataAdapter(use_mock=False)
        snapshot = adapter.get_latest_snapshot("HKD_HIBOR")

        assert isinstance(snapshot, dict)
        assert REQUIRED_SNAPSHOT_KEYS.issubset(snapshot.keys())
        assert snapshot["benchmark"] == "HKD_HIBOR"

    def test_historical_fallback_when_xbbg_not_available(self):
        adapter = FixingMarketDataAdapter(use_mock=False)
        df = adapter.get_historical_series("SGD_SORA", "2026-01-01", "2026-01-15")

        assert isinstance(df, pd.DataFrame)
        assert len(df) > 0
        for col in REQUIRED_HISTORICAL_COLUMNS:
            assert col in df.columns

    def test_fallback_handles_xbbg_runtime_exception(self):
        adapter = FixingMarketDataAdapter(use_mock=False)
        with patch.object(adapter, "_fetch_bbg_snapshot", side_effect=RuntimeError("Bloomberg BLP offline")):
            snapshot = adapter.get_latest_snapshot("THB_THOR")
            assert snapshot["benchmark"] == "THB_THOR"
            assert "fixing" in snapshot
