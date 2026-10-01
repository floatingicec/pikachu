import datetime as dt
import numpy as np
import pandas as pd
import pytest
from unittest.mock import MagicMock

from src.analytics.engines.fx_scanner_engine import (
    FXScannerEngine,
    FXScanResult,
    PBOC_FIXING_SYMBOL,
)


def test_fx_scanner_fetch_spot_and_forward_rates_strict_pboc_cfets():
    """Requirement 1: Use src.data.dao to fetch FX spot and forward rates,
    ensuring strict PBOC/CFETS official fixing alignment.
    For USDCNY / USDCNH pairs, must strictly respect PBOC central parity fixing (CNY F043 Curncy / USDCNY Curncy)
    and CFETS basket reference rates.
    """
    mock_dao = MagicMock()
    # Mock market history returning wide dataframe
    from src.data.access.reference import resolve_canonical_symbol
    mock_dao.reference.resolve_canonical.side_effect = resolve_canonical_symbol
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
    # Check fixing diff calculation: (spot - fixing) / fixing * 10000
    expected_cny_diff = (cny_row["spot"] - cny_row["pboc_fixing"]) / cny_row["pboc_fixing"] * 10000.0
    assert np.isclose(cny_row["fixing_diff_bps"], expected_cny_diff)


def test_fx_scanner_deduplicate_trades_using_dao_metadata():
    """Requirement 2: Filter duplicate trades using the DAO instrument metadata.
    E.g., duplicate aliases 'USD/JPY', 'USDJPY', 'USDJPY Curncy' or multiple ideas for the same canonical symbol
    must be deduplicated to unique canonical instruments governed by DAO metadata.
    """
    mock_dao = MagicMock()
    # Mock reference instruments metadata
    instruments_df = pd.DataFrame(
        {
            "symbol": ["USDJPY Curncy", "EURUSD Curncy", "USDCNH Curncy"],
        }
    )
    inst_mock = MagicMock()
    inst_mock.require_usable.return_value = instruments_df
    mock_dao.reference.instruments.return_value = inst_mock
    mock_dao.reference.resolve_canonical.side_effect = lambda s: {
        "USD/JPY": "USDJPY Curncy",
        "USDJPY": "USDJPY Curncy",
        "USDJPY Curncy": "USDJPY Curncy",
        "EURUSD": "EURUSD Curncy",
        "EUR/USD": "EURUSD Curncy",
        "USDCNH": "USDCNH Curncy",
        "USD/CNH": "USDCNH Curncy",
        "UNKNOWN": "UNKNOWN",
    }.get(s, f"{s} Curncy")

    engine = FXScannerEngine(data_access=mock_dao)

    raw_trades = [
        {"pair": "USDJPY", "direction": "LONG", "carry_bps": 485.0, "confidence": 85.0},
        {"pair": "USD/JPY", "direction": "LONG", "carry_bps": 485.0, "confidence": 85.0},
        {"pair": "USDJPY Curncy", "direction": "LONG", "carry_bps": 485.0, "confidence": 85.0},
        {"pair": "EURUSD", "direction": "SHORT", "carry_bps": -115.0, "confidence": 75.0},
        {"pair": "EUR/USD", "direction": "SHORT", "carry_bps": -115.0, "confidence": 75.0},
        {"pair": "USDCNH", "direction": "LONG", "carry_bps": 180.0, "confidence": 80.0},
        {"pair": "UNKNOWN", "direction": "LONG", "carry_bps": 100.0, "confidence": 50.0},  # Not in DAO instruments
    ]

    deduped = engine.filter_duplicate_trades(raw_trades)

    assert len(deduped) == 3
    symbols = [t["canonical_symbol"] for t in deduped]
    assert symbols == ["USDJPY Curncy", "EURUSD Curncy", "USDCNH Curncy"]
    # Ensure all returned trades are unique by canonical_symbol
    assert len(set(symbols)) == len(symbols)


def test_fx_scanner_validate_zscore_canonical_normal_distribution():
    """Requirement 3: Validate Z-scores against canonical Normal distribution parameters.
    1. Mean should be 0, Std should be 1 asymptotically.
    2. Outlier / extreme Z-score capping or validation against cumulative standard normal (scipy.stats.norm.cdf / erf).
    3. Invalid / non-finite / degenerate variance cases handled strictly.
    4. Probabilities / percentiles must align with standard Gaussian N(0, 1).
    """
    engine = FXScannerEngine()

    # Normal distribution test: 68-95-99.7 rule checks
    assert np.isclose(engine.calculate_normal_pvalue(0.0), 0.50, atol=1e-3)
    assert np.isclose(engine.calculate_normal_pvalue(1.95996), 0.975, atol=1e-3)
    assert np.isclose(engine.calculate_normal_pvalue(-1.95996), 0.025, atol=1e-3)

    # Series Z-score computation with validation
    series = pd.Series([10.0, 12.0, 11.0, 13.0, 14.0, 12.0, 10.0, 15.0, 11.0, 12.0])
    validated_z = engine.compute_validated_zscore(series)
    assert isinstance(validated_z, pd.Series)
    assert np.isclose(validated_z.mean(), 0.0, atol=1e-5)
    assert np.isclose(validated_z.std(ddof=0), 1.0, atol=1e-5) or np.isclose(validated_z.std(ddof=1), 1.0, atol=1e-5)

    # Degenerate variance (flat series)
    flat_series = pd.Series([5.0, 5.0, 5.0, 5.0])
    flat_z = engine.compute_validated_zscore(flat_series)
    assert flat_z.isna().all() or (flat_z == 0.0).all()

    # Rolling window with Series std check & min_periods
    rolling_series = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    rolling_z = engine.compute_validated_zscore(rolling_series, window=3, min_periods=2)
    assert isinstance(rolling_z, pd.Series)
    assert pd.isna(rolling_z.iloc[0])  # min_periods not met at idx 0
    assert not pd.isna(rolling_z.iloc[1])
    assert not pd.isna(rolling_z.iloc[2])

    # Rolling window with constant values (zero std in window)
    flat_rolling_series = pd.Series([2.0, 2.0, 2.0, 2.0, 2.0])
    flat_rolling_z = engine.compute_validated_zscore(flat_rolling_series, window=3, min_periods=2)
    assert flat_rolling_z.isna().all()

    # Outlier threshold validation
    # An extreme score like +15.0 or NaN must be flagged/handled
    valid, reason = engine.validate_zscore(2.1)
    assert valid is True
    assert reason == "NORMAL"

    valid_outlier, reason_outlier = engine.validate_zscore(6.5, max_threshold=5.0)
    assert valid_outlier is False
    assert "OUTLIER" in reason_outlier

    valid_nan, reason_nan = engine.validate_zscore(np.nan)
    assert valid_nan is False
    assert "NON_FINITE" in reason_nan


def test_fx_scanner_metric_freshness_and_real_time():
    """Requirement 4 & Global Constraint:
    All metrics must be fresh / real-time (no stale cache).
    Ensure scanner checks timestamp against max_staleness_hours and recalculates on demand.
    """
    mock_dao = MagicMock()
    # Mock fresh data
    today = dt.date.today()
    mock_hist = pd.DataFrame(
        {
            "USDJPY Curncy": [155.0, 156.0, 157.0],
            "EURUSD Curncy": [1.08, 1.085, 1.09],
        },
        index=pd.date_range(end=today, periods=3),
    )
    res_mock = MagicMock()
    res_mock.require_usable.return_value = mock_hist
    mock_dao.market.history.return_value = res_mock

    # Mock carry dataset
    carry_df = pd.DataFrame(
        {
            "pair": ["USDJPY", "EURUSD"],
            "analysis_date": [today, today],
            "carry_bps": [485.0, -115.0],
            "carry_zscore": [2.1, -1.2],
            "fwd_zscore": [1.5, -0.8],
            "basis_zscore": [0.3, 0.1],
        }
    )
    carry_res = MagicMock()
    carry_res.require_usable.return_value = carry_df
    mock_dao.datasets.load.return_value = carry_res

    # Mock instruments
    inst_mock = MagicMock()
    inst_mock.require_usable.return_value = pd.DataFrame({"symbol": ["USDJPY Curncy", "EURUSD Curncy"]})
    mock_dao.reference.instruments.return_value = inst_mock
    from src.data.access.reference import resolve_canonical_symbol
    mock_dao.reference.resolve_canonical.side_effect = resolve_canonical_symbol

    engine = FXScannerEngine(data_access=mock_dao)
    
    # 1. Fresh scan succeeds
    result = engine.run_fx_scan(as_of_date=today, max_staleness_hours=24)
    assert isinstance(result, FXScanResult)
    assert result.is_fresh is True
    assert len(result.candidates) == 2
    assert result.as_of_date == today

    # 2. Stale data raises or flags is_fresh=False
    stale_date = today - dt.timedelta(days=10)
    stale_carry = carry_df.copy()
    stale_carry["analysis_date"] = [stale_date, stale_date]
    carry_res_stale = MagicMock()
    carry_res_stale.require_usable.return_value = stale_carry
    mock_dao.datasets.load.return_value = carry_res_stale

    stale_result = engine.run_fx_scan(as_of_date=today, max_staleness_hours=24)
    assert stale_result.is_fresh is False
    assert "STALE" in stale_result.status_message

    # 3. Sub-daily staleness checks using precise timestamps
    now = pd.Timestamp.now()
    sub_daily_carry = carry_df.copy()
    sub_daily_carry["analysis_date"] = [now - pd.Timedelta(hours=5), now - pd.Timedelta(hours=5)]
    carry_res_sub = MagicMock()
    carry_res_sub.require_usable.return_value = sub_daily_carry
    mock_dao.datasets.load.return_value = carry_res_sub

    # Max staleness 6 hours -> Fresh
    fresh_sub_res = engine.run_fx_scan(as_of_date=now, max_staleness_hours=6.0)
    assert fresh_sub_res.is_fresh is True

    # Max staleness 2 hours -> Stale
    stale_sub_res = engine.run_fx_scan(as_of_date=now, max_staleness_hours=2.0)
    assert stale_sub_res.is_fresh is False
    assert "STALE_DATA_DETECTED" in stale_sub_res.status_message


def test_fx_scanner_no_raw_sql_and_canonical_symbology():
    """Global Constraints:
    - No raw SQL.
    - Must use canonical symbology from DAO.
    """
    mock_dao = MagicMock()
    mock_dao.market.history.return_value.require_usable.return_value = pd.DataFrame()
    mock_dao.datasets.load.return_value.require_usable.return_value = pd.DataFrame()
    mock_dao.reference.instruments.return_value.require_usable.return_value = pd.DataFrame(
        {"symbol": ["USDJPY Curncy", "USDCNH Curncy"]}
    )
    from src.data.access.reference import resolve_canonical_symbol
    mock_dao.reference.resolve_canonical.side_effect = resolve_canonical_symbol

    engine = FXScannerEngine(data_access=mock_dao)
    engine.fetch_fx_rates(["USD/JPY", "USDCNH"])

    # Verify market.history was called with canonical symbols tuple
    mock_dao.market.history.assert_called()
    called_symbols = mock_dao.market.history.call_args[1].get("symbols") or mock_dao.market.history.call_args[0][0]
    for sym in called_symbols:
        assert sym.endswith(" Curncy")
        assert "/" not in sym
