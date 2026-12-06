"""
Unit and Integration Tests for FixingMarketDataAdapter (Zero-Mock Facade).
Verifies delegation to UnifiedFixingDAO, THB/HKD/SGD FX forward pip scaling,
and explicit DataStatus.UNAVAILABLE contracts when canonical/cached feeds are absent.
"""

from __future__ import annotations

import datetime
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from src.data.access.types import DataStatus
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.dao_market_data import (
    BBG_TICKERS,
    FixingMarketDataAdapter,
    SUPPORTED_BENCHMARKS,
)
from src.pricing.rates.fixing_predictor.types import BenchmarkId

REQUIRED_SNAPSHOT_KEYS = {
    "benchmark",
    "timestamp",
    "fixing",
    "policy_rate",
    "sofr",
    "fx_spot",
    "fx_fwd",
    "aggregate_balance",
    "data_status",
    "warnings",
}
REQUIRED_HISTORICAL_COLUMNS = [
    "fixing",
    "policy_rate",
    "sofr",
    "fx_spot",
    "fx_fwd",
    "aggregate_balance",
]

_LEGACY_MAP = {
    "HKD_HIBOR": BenchmarkId.HIBOR_ON,
    "SGD_SORA": BenchmarkId.SORA_ON,
    "THB_THOR": BenchmarkId.THOR_ON,
}


def _seed_cached_dao(tmp_path, benchmark_id: BenchmarkId, end_date: datetime.date) -> UnifiedFixingDAO:
    """Populate a temporary Parquet-backed UnifiedFixingDAO with deterministic test data."""
    idx = pd.bdate_range(end=end_date, periods=30, name="date")
    cfg = {
        BenchmarkId.HIBOR_ON: (4.45, 4.75, 4.82, 7.78, -12.5, 44.8),
        BenchmarkId.SORA_ON: (3.12, 3.30, 4.82, 1.33, -14.0, 20.0),
        BenchmarkId.THOR_ON: (2.25, 2.25, 4.82, 34.50, -20.0, 120.0),
    }[benchmark_id]
    fix0, pol0, sofr0, spot0, pts0, liq0 = cfg
    df = pd.DataFrame(
        {
            "fixing": [fix0 + 0.005 * i for i in range(len(idx))],
            "policy_rate": [pol0] * len(idx),
            "us_sofr": [sofr0] * len(idx),
            "spot_fx": [spot0] * len(idx),
            "fwd_points": [pts0] * len(idx),
            "liquidity_metric": [liq0] * len(idx),
        },
        index=idx,
    )
    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    dao_obj._write_parquet_cache(benchmark_id, df)
    return dao_obj


class TestFixingMarketDataAdapterInit:
    """Tests Zero-Mock adapter initialization and legacy ticker mapping."""

    def test_init_ignores_use_mock(self):
        adapter = FixingMarketDataAdapter(use_mock=True)
        assert adapter.use_mock is False

    def test_legacy_bbg_tickers_match_canonical_map(self):
        assert BBG_TICKERS["THB_THOR"]["fixing"] == "TTHORON Index"
        assert BBG_TICKERS["SGD_SORA"]["fixing"] == "SIBCSORA Index"
        assert set(SUPPORTED_BENCHMARKS) == {"HKD_HIBOR", "SGD_SORA", "THB_THOR"}


class TestLatestSnapshot:
    """Tests for get_latest_snapshot backed by cached/canonical DAO."""

    @pytest.mark.parametrize("benchmark", sorted(SUPPORTED_BENCHMARKS))
    def test_get_latest_snapshot_keys_and_pip_scale(self, tmp_path, benchmark):
        bm_id = _LEGACY_MAP[benchmark]
        dao_obj = _seed_cached_dao(tmp_path, bm_id, datetime.date.today())
        adapter = FixingMarketDataAdapter(dao=dao_obj)
        with patch.object(dao_obj, "_read_canonical_sql", return_value=None):
            snapshot = adapter.get_latest_snapshot(benchmark)

        assert REQUIRED_SNAPSHOT_KEYS.issubset(snapshot.keys())
        assert snapshot["benchmark"] == benchmark
        assert snapshot["data_status"] == DataStatus.VALID.value
        assert isinstance(snapshot["timestamp"], datetime.datetime)
        for key in ("fixing", "policy_rate", "sofr", "fx_spot", "fx_fwd", "aggregate_balance"):
            assert np.isfinite(snapshot[key])
        if benchmark == "THB_THOR":
            # -20.0 pips / 100.0 pip_scale = -0.20 THB outright offset
            assert abs((snapshot["fx_fwd"] - snapshot["fx_spot"]) - (-0.20)) < 1e-6

    def test_get_latest_snapshot_invalid_benchmark(self, tmp_path):
        adapter = FixingMarketDataAdapter(dao=UnifiedFixingDAO(cache_dir=tmp_path))
        with pytest.raises(ValueError, match="Unsupported benchmark"):
            adapter.get_latest_snapshot("EUR_ESTR")

    def test_get_latest_snapshot_case_insensitivity(self, tmp_path):
        dao_obj = _seed_cached_dao(tmp_path, BenchmarkId.HIBOR_ON, datetime.date.today())
        adapter = FixingMarketDataAdapter(dao=dao_obj)
        with patch.object(dao_obj, "_read_canonical_sql", return_value=None):
            snap = adapter.get_latest_snapshot("hkd_hibor")
        assert snap["benchmark"] == "HKD_HIBOR"
        assert snap["data_status"] == DataStatus.VALID.value


class TestHistoricalSeries:
    """Tests for get_historical_series across benchmarks."""

    @pytest.mark.parametrize("benchmark", sorted(SUPPORTED_BENCHMARKS))
    def test_get_historical_series_structure(self, tmp_path, benchmark):
        end_d = datetime.date(2026, 2, 13)
        start_d = datetime.date(2026, 1, 1)
        dao_obj = _seed_cached_dao(tmp_path, _LEGACY_MAP[benchmark], end_d)
        adapter = FixingMarketDataAdapter(dao=dao_obj)
        with patch.object(dao_obj, "_read_canonical_sql", return_value=None):
            df = adapter.get_historical_series(benchmark, start_d.isoformat(), end_d.isoformat())

        assert isinstance(df, pd.DataFrame)
        assert isinstance(df.index, pd.DatetimeIndex)
        assert df.index.is_monotonic_increasing
        assert len(df) >= 20
        assert df.attrs["data_status"] == DataStatus.VALID.value
        for col in REQUIRED_HISTORICAL_COLUMNS:
            assert col in df.columns
            assert not df[col].isnull().any()

    def test_get_historical_series_invalid_benchmark(self, tmp_path):
        adapter = FixingMarketDataAdapter(dao=UnifiedFixingDAO(cache_dir=tmp_path))
        with pytest.raises(ValueError, match="Unsupported benchmark"):
            adapter.get_historical_series("USD_SOFR", "2026-01-01", "2026-01-31")

    def test_get_historical_series_invalid_dates(self, tmp_path):
        adapter = FixingMarketDataAdapter(dao=UnifiedFixingDAO(cache_dir=tmp_path))
        with pytest.raises(ValueError):
            adapter.get_historical_series("HKD_HIBOR", "2026-02-01", "2026-01-01")


class TestZeroMockUnavailableContracts:
    """Ensure UNAVAILABLE metadata (never synthetic numbers) when feeds are empty/offline."""

    def test_snapshot_unavailable_when_empty(self, tmp_path):
        dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
        adapter = FixingMarketDataAdapter(dao=dao_obj)
        with patch.object(dao_obj, "_read_canonical_sql", return_value=None):
            snap = adapter.get_latest_snapshot("HKD_HIBOR")
        assert snap["benchmark"] == "HKD_HIBOR"
        assert snap["data_status"] == DataStatus.UNAVAILABLE.value
        assert "fixing" not in snap
        assert len(snap["warnings"]) >= 1

    def test_historical_unavailable_when_empty(self, tmp_path):
        dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
        adapter = FixingMarketDataAdapter(dao=dao_obj)
        with patch.object(dao_obj, "_read_canonical_sql", return_value=None):
            df = adapter.get_historical_series("SGD_SORA", "2026-01-01", "2026-02-15")
        assert df.empty
        assert list(df.columns) == REQUIRED_HISTORICAL_COLUMNS
        assert df.attrs["data_status"] == DataStatus.UNAVAILABLE.value
        assert len(df.attrs["warnings"]) >= 1
