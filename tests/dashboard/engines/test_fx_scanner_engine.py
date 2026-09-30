"""
Tests for FXScannerEngine.
Covers:
1. Integration with xbbg / bloomberg facade via DAO and direct fallback bdp/bds.
2. Strict PBOC / CFETS fixing alignment (CNY F043 Curncy, USDCNY Curncy, USDCNH Curncy).
3. Robustness against empty, NaN, or non-finite values from Bloomberg source.
4. Z-score validation and outlier handling under Gaussian N(0, 1).
5. Real-time sub-daily metric freshness and staleness checks.
6. Trade deduplication using canonical DAO instrument metadata.
"""

from __future__ import annotations

import datetime as dt
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from src.dashboard.engines.fx_scanner_engine import (
    DEFAULT_FX_PAIRS,
    FXScannerEngine,
    FXScanResult,
    PBOC_FIXING_SYMBOL,
)
from src.data.access.reference import resolve_canonical_symbol


@pytest.fixture
def mock_dao():
    dao = MagicMock()
    dao.reference.resolve_canonical.side_effect = resolve_canonical_symbol
    return dao


def test_fx_scanner_fetch_spot_and_forward_rates_strict_pboc_cfets(mock_dao):
    """Requirement 1 & 2: Use DAO / xbbg facade to fetch FX spot and forward rates,
    ensuring strict PBOC/CFETS official fixing alignment.
    For USDCNY / USDCNH pairs, must strictly respect PBOC central parity fixing (CNY F043 Curncy).
    """
    dates = pd.date_range("2026-08-01", periods=10, freq="B")
    mock_data = pd.DataFrame(
        {
            "USDJPY Curncy": np.linspace(155.0, 158.0, 10),
            "EURUSD Curncy": np.linspace(1.08, 1.09, 10),
            "USDCNY Curncy": np.linspace(7.15, 7.20, 10),
            "USDCNH Curncy": np.linspace(7.16, 7.21, 10),
            "CNY F043 Curncy": np.linspace(7.14, 7.19, 10),  # PBOC official fixing
            "USDCNHH1M Curncy": np.linspace(1.2, 1.5, 10),   # Forward points
            "CCN+1M Curncy": np.linspace(7.17, 7.22, 10),    # CNY NDF/forward
        },
        index=dates,
    )
    res_mock = MagicMock()
    res_mock.require_usable.return_value = mock_data
    mock_dao.market.history.return_value = res_mock

    engine = FXScannerEngine(data_access=mock_dao)
    rates_df = engine.fetch_fx_rates(
        pairs=["USDJPY", "EURUSD", "USDCNH", "USDCNY"],
        lookback_days=30,
    )

    assert not rates_df.empty
    assert "pair" in rates_df.columns
    assert "spot" in rates_df.columns
    assert "forward_1m" in rates_df.columns
    assert "pboc_fixing" in rates_df.columns
    assert "fixing_diff_bps" in rates_df.columns

    # Verify PBOC fixing alignment for USDCNY / USDCNH
    cny_row = rates_df[rates_df["pair"] == "USDCNY"].iloc[0]
    cnh_row = rates_df[rates_df["pair"] == "USDCNH"].iloc[0]
    assert np.isclose(cny_row["pboc_fixing"], 7.19)
    assert np.isclose(cnh_row["pboc_fixing"], 7.19)
    expected_cny_diff = (cny_row["spot"] - cny_row["pboc_fixing"]) / cny_row["pboc_fixing"] * 10000.0
    assert np.isclose(cny_row["fixing_diff_bps"], expected_cny_diff)


def test_fx_scanner_xbbg_facade_bdp_fixing_fallback(mock_dao):
    """Requirement 1 & 2: Test fallback to xbbg/bdp when market history returns missing or NaN fixing."""
    dates = pd.date_range("2026-08-01", periods=5, freq="B")
    mock_data = pd.DataFrame(
        {
            "USDCNH Curncy": [7.21, 7.22, 7.23, 7.24, 7.25],
            "USDCNY Curncy": [7.20, 7.21, 7.22, 7.23, 7.24],
            "CNY F043 Curncy": [np.nan, np.nan, np.nan, np.nan, np.nan],  # Missing in daily_prices
        },
        index=dates,
    )
    res_mock = MagicMock()
    res_mock.require_usable.return_value = mock_data
    mock_dao.market.history.return_value = res_mock

    # Mock xbbg / api_bloomberg.bdp returning official PBOC fixing
    with patch("src.dashboard.engines.fx_scanner_engine.fetch_live_fixing_via_bdp") as mock_bdp:
        mock_bdp.return_value = 7.1850

        engine = FXScannerEngine(data_access=mock_dao)
        rates_df = engine.fetch_fx_rates(pairs=["USDCNH", "USDCNY"])

        assert not rates_df.empty
        cnh_row = rates_df[rates_df["pair"] == "USDCNH"].iloc[0]
        assert cnh_row["pboc_fixing"] == 7.1850
        assert np.isclose(cnh_row["fixing_diff_bps"], (7.25 - 7.1850) / 7.1850 * 10000.0)
        mock_bdp.assert_called_once_with(PBOC_FIXING_SYMBOL)


def test_fx_scanner_nan_and_empty_bloomberg_data_resilience(mock_dao):
    """Requirement 3: Validate that empty or NaN data from Bloomberg/DAO source does not crash engine."""
    # 1. Empty market history
    empty_mock = MagicMock()
    empty_mock.require_usable.return_value = pd.DataFrame()
    mock_dao.market.history.return_value = empty_mock

    engine = FXScannerEngine(data_access=mock_dao)
    rates_empty = engine.fetch_fx_rates(pairs=["USDJPY", "EURUSD"])
    assert isinstance(rates_empty, pd.DataFrame)
    assert rates_empty.empty

    # 2. DataFrame full of NaNs
    dates = pd.date_range("2026-08-01", periods=3, freq="B")
    nan_data = pd.DataFrame(
        {
            "USDJPY Curncy": [np.nan, np.nan, np.nan],
            "EURUSD Curncy": [np.nan, np.nan, np.nan],
        },
        index=dates,
    )
    nan_mock = MagicMock()
    nan_mock.require_usable.return_value = nan_data
    mock_dao.market.history.return_value = nan_mock

    rates_nan = engine.fetch_fx_rates(pairs=["USDJPY", "EURUSD"])
    assert isinstance(rates_nan, pd.DataFrame)
    assert rates_nan.empty

    # 3. Z-scores with all NaNs and infinite values
    bad_series = pd.Series([np.nan, np.inf, -np.inf, np.nan])
    z_scores = engine.compute_validated_zscore(bad_series)
    assert z_scores.isna().all()

    # 4. validate_zscore rejects NaN and inf safely
    assert engine.validate_zscore(np.nan)[0] is False
    assert engine.validate_zscore(np.inf)[0] is False
    assert engine.validate_zscore(-np.inf)[0] is False


def test_fx_scanner_deduplicate_trades_using_dao_metadata(mock_dao):
    """Requirement: Filter duplicate trades using the DAO instrument metadata."""
    instruments_df = pd.DataFrame({"symbol": ["USDJPY Curncy", "EURUSD Curncy", "USDCNH Curncy"]})
    mock_dao.reference.instruments.return_value.require_usable.return_value = instruments_df

    engine = FXScannerEngine(data_access=mock_dao)

    raw_trades = [
        {"pair": "USDJPY", "direction": "LONG", "carry_bps": 485.0, "confidence": 85.0},
        {"pair": "USD/JPY", "direction": "LONG", "carry_bps": 485.0, "confidence": 85.0},
        {"pair": "USDJPY Curncy", "direction": "LONG", "carry_bps": 485.0, "confidence": 85.0},
        {"pair": "EURUSD", "direction": "SHORT", "carry_bps": -115.0, "confidence": 75.0},
        {"pair": "EUR/USD", "direction": "SHORT", "carry_bps": -115.0, "confidence": 75.0},
        {"pair": "USDCNH", "direction": "LONG", "carry_bps": 180.0, "confidence": 80.0},
        {"pair": "UNKNOWN", "direction": "LONG", "carry_bps": 100.0, "confidence": 50.0},
    ]

    deduped = engine.filter_duplicate_trades(raw_trades)

    assert len(deduped) == 3
    symbols = [t["canonical_symbol"] for t in deduped]
    assert symbols == ["USDJPY Curncy", "EURUSD Curncy", "USDCNH Curncy"]
    assert len(set(symbols)) == len(symbols)


def test_fx_scanner_validate_zscore_canonical_normal_distribution():
    """Requirement: Validate Z-scores against canonical Normal distribution parameters."""
    engine = FXScannerEngine()

    assert np.isclose(engine.calculate_normal_pvalue(0.0), 0.50, atol=1e-3)
    assert np.isclose(engine.calculate_normal_pvalue(1.95996), 0.975, atol=1e-3)
    assert np.isclose(engine.calculate_normal_pvalue(-1.95996), 0.025, atol=1e-3)

    series = pd.Series([10.0, 12.0, 11.0, 13.0, 14.0, 12.0, 10.0, 15.0, 11.0, 12.0])
    validated_z = engine.compute_validated_zscore(series)
    assert isinstance(validated_z, pd.Series)
    assert np.isclose(validated_z.mean(), 0.0, atol=1e-5)
    assert np.isclose(validated_z.std(), 1.0, atol=1e-5)

    flat_series = pd.Series([5.0, 5.0, 5.0, 5.0])
    flat_z = engine.compute_validated_zscore(flat_series)
    assert flat_z.isna().all()

    valid, reason = engine.validate_zscore(2.1)
    assert valid is True
    assert reason == "NORMAL"

    valid_outlier, reason_outlier = engine.validate_zscore(6.5, max_threshold=5.0)
    assert valid_outlier is False
    assert "OUTLIER" in reason_outlier


def test_fx_scanner_sub_daily_freshness_and_staleness(mock_dao):
    """Requirement: Metric freshness and sub-daily real-time staleness verification."""
    now = dt.datetime.now()
    carry_df = pd.DataFrame(
        {
            "pair": ["USDJPY", "EURUSD"],
            "analysis_date": [now - dt.timedelta(hours=2), now - dt.timedelta(hours=2)],
            "carry_bps": [485.0, -115.0],
            "carry_zscore": [2.1, -1.2],
            "fwd_zscore": [1.5, -0.8],
            "basis_zscore": [0.3, 0.1],
        }
    )
    mock_dao.datasets.load.return_value.require_usable.return_value = carry_df
    mock_dao.reference.instruments.return_value.require_usable.return_value = pd.DataFrame(
        {"symbol": ["USDJPY Curncy", "EURUSD Curncy"]}
    )

    mock_dao.market.history.return_value.require_usable.return_value = pd.DataFrame(
        {
            "USDJPY Curncy": [155.0, 156.0],
            "EURUSD Curncy": [1.08, 1.09],
        },
        index=pd.date_range(end=now.date(), periods=2),
    )

    engine = FXScannerEngine(data_access=mock_dao)

    # 1. 2 hours old is fresh when max_staleness is 4 hours
    res_fresh = engine.run_fx_scan(as_of_date=now, max_staleness_hours=4.0)
    assert res_fresh.is_fresh is True
    assert len(res_fresh.candidates) == 2

    # 2. 2 hours old is stale when max_staleness is 1 hour
    res_stale = engine.run_fx_scan(as_of_date=now, max_staleness_hours=1.0)
    assert res_stale.is_fresh is False
    assert "STALE" in res_stale.status_message


def test_fx_scanner_run_scan_with_empty_or_nan_carry_data(mock_dao):
    """Requirement 3: Scan handles completely empty or missing carry dataset gracefully."""
    mock_dao.datasets.load.return_value.require_usable.return_value = pd.DataFrame()

    engine = FXScannerEngine(data_access=mock_dao)
    res = engine.run_fx_scan(as_of_date=dt.date.today())

    assert isinstance(res, FXScanResult)
    assert res.is_fresh is False
    assert res.candidates == []
    assert "NO_CARRY_DATA_AVAILABLE" in res.status_message
