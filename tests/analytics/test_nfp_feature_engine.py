"""Unit tests for Point-in-Time NFP Feature Engine, Sectoral Slicing, and Factor Decomposition.

Tests cover:
- NFPFeatureTransformer fit, transform, fit_transform output shapes
- Expanding-window z-score normalization strictly preserving point-in-time integrity (no lookahead)
- Stationarity transforms and defensive zero-division on constant/zero variance series
- 3-factor PCA decomposition (Labor Momentum, Cyclical Activity, Inflation Pressure)
- Idiosyncratic shock adjustments (weather, strikes, birth-death)
- NFPParsedFeatures data contract and sectoral target slicing
- Fix Round 1: Stationarity differencing/centering, OOS single-row inference, and transform_macro_factors
"""

import pytest
import pandas as pd
import numpy as np

from src.analytics.engines.nfp_feature_engine import (
    NFPParsedFeatures,
    NFPFeatureTransformer,
)


def test_nfp_feature_transformer_shapes():
    """Verify transformer produces matching output shapes without any NaNs."""
    dates = pd.date_range("2020-01-01", periods=36, freq="MS")
    df = pd.DataFrame(
        {
            "claims_ref_week": np.linspace(220, 260, 36),
            "claims_4w_avg": np.linspace(225, 255, 36),
            "adp_change": np.linspace(150, 210, 36),
            "ism_mfg_emp": np.linspace(48, 54, 36),
            "cpi_core_mom": np.linspace(0.1, 0.4, 36),
            "breakeven_10y": np.linspace(2.1, 2.4, 36),
        },
        index=dates,
    )
    transformer = NFPFeatureTransformer()
    res = transformer.fit_transform(df)
    assert res.shape == (36, 6)
    assert not res.isna().any().any()


def test_expanding_window_zscore_no_lookahead():
    """Verify expanding window z-score at time T is unchanged when future data (T+k) changes."""
    dates = pd.date_range("2020-01-01", periods=30, freq="MS")
    base_vals = np.linspace(200.0, 300.0, 30)
    df1 = pd.DataFrame({"feat": base_vals}, index=dates)

    # df2 is identical for the first 20 months, but drastically different in months 21-30
    df2 = df1.copy()
    df2.iloc[20:, 0] = [999.0 + i * 50.0 for i in range(10)]

    transformer = NFPFeatureTransformer()
    t1 = transformer.transform(df1)
    t2 = transformer.transform(df2)

    # Row 19 (month 20) must be identical between t1 and t2 because future shock cannot leak backward
    assert t1.iloc[19, 0] == pytest.approx(t2.iloc[19, 0], abs=1e-6)
    # Rows 0-19 must match exactly
    np.testing.assert_allclose(t1.iloc[:20, 0].values, t2.iloc[:20, 0].values, atol=1e-6)


def test_defensive_zero_division_constant_columns():
    """Verify transformer handles constant columns without ZeroDivisionError, returning 0.0."""
    dates = pd.date_range("2020-01-01", periods=12, freq="MS")
    df = pd.DataFrame(
        {
            "constant_col": [50.0] * 12,
            "varying_col": np.linspace(10.0, 20.0, 12),
        },
        index=dates,
    )
    transformer = NFPFeatureTransformer()
    res = transformer.fit_transform(df)
    assert res.shape == (12, 2)
    assert not res.isna().any().any()
    # Constant column expanding z-score should safely evaluate to 0.0
    assert (res["constant_col"] == 0.0).all()


def test_extract_macro_factors_orthogonal():
    """Verify PCA factor extraction produces orthogonal factors with expected loadings."""
    dates = pd.date_range("2020-01-01", periods=48, freq="MS")
    f1 = np.linspace(1.0, 5.0, 48)
    f2 = np.cos(np.linspace(0, 4 * np.pi, 48))
    f3 = np.sin(np.linspace(0, 2 * np.pi, 48))
    df = pd.DataFrame(
        {
            "claims": f1 + 0.1 * f2,
            "adp": f1 - 0.2 * f3,
            "ism": f2 + 0.1 * f1,
            "cpi": f3 + 0.05 * f1,
            "be": f3 - 0.1 * f2,
        },
        index=dates,
    )
    transformer = NFPFeatureTransformer()
    factors, loadings = transformer.extract_macro_factors(df, n_components=3)

    assert factors.shape == (48, 3)
    assert loadings.shape == (3, 5)
    # Check that extracted factors are mutually orthogonal (cross-correlation ~ 0)
    corr = factors.corr().values
    assert corr[0, 1] == pytest.approx(0.0, abs=1e-5)
    assert corr[0, 2] == pytest.approx(0.0, abs=1e-5)
    assert corr[1, 2] == pytest.approx(0.0, abs=1e-5)


def test_compute_idiosyncratic_adjustments():
    """Verify idiosyncratic adjustments compute weather, strike, and net birth-death shocks."""
    dates = pd.date_range("2020-01-01", periods=6, freq="MS")
    df = pd.DataFrame(
        {
            "weather_disruption_index": [0.0, 50.0, 0.0, 120.0, 0.0, 10.0],
            "strike_impact_headcount": [0.0, -35.0, 35.0, 0.0, -15.0, 15.0],
            "census_business_apps": [400000.0, 410000.0, 415000.0, 420000.0, 430000.0, 425000.0],
        },
        index=dates,
    )
    transformer = NFPFeatureTransformer()
    adj_df = transformer.compute_idiosyncratic_adjustments(df)

    assert isinstance(adj_df, pd.DataFrame)
    assert "weather_adjustment" in adj_df.columns
    assert "strike_adjustment" in adj_df.columns
    assert "birth_death_adjustment" in adj_df.columns
    assert "total_idiosyncratic_adj" in adj_df.columns
    assert len(adj_df) == 6

    # Bad weather should produce negative employment adjustment
    assert adj_df.iloc[1]["weather_adjustment"] < 0.0
    # Strike impact of -35 should reflect in strike_adjustment
    assert adj_df.iloc[1]["strike_adjustment"] == -35.0
    # Total adjustment should equal sum of components
    row1 = adj_df.iloc[1]
    expected_tot = (
        row1["weather_adjustment"] + row1["strike_adjustment"] + row1["birth_death_adjustment"]
    )
    assert row1["total_idiosyncratic_adj"] == pytest.approx(expected_tot, abs=1e-5)


def test_parse_dataset_and_sectoral_slicing():
    """Verify parse_dataset extracts sectoral target series and clean feature matrix."""
    dates = pd.date_range("2020-01-01", periods=12, freq="MS")
    df = pd.DataFrame(
        {
            "target_date": [d.date() for d in dates],
            "release_date": [d.date() for d in dates],
            "claims_ref_week": np.linspace(220, 250, 12),
            "claims_4w_avg": np.linspace(222, 248, 12),
            "adp_change": np.linspace(160, 200, 12),
            "actual_nfp_first_print": np.linspace(170, 220, 12),
            "actual_goods_first_print": np.linspace(25, 35, 12),
            "actual_services_first_print": np.linspace(125, 160, 12),
            "actual_gov_first_print": np.linspace(20, 25, 12),
        },
        index=dates,
    )
    transformer = NFPFeatureTransformer()
    parsed = transformer.parse_dataset(df)

    assert isinstance(parsed, NFPParsedFeatures)
    assert len(parsed.target_total) == 12
    assert len(parsed.target_goods) == 12
    assert len(parsed.target_services) == 12
    assert len(parsed.target_gov) == 12
    # Targets must not be present in feature_matrix
    assert "actual_nfp_first_print" not in parsed.feature_matrix.columns
    assert "actual_goods_first_print" not in parsed.feature_matrix.columns
    assert "target_date" not in parsed.feature_matrix.columns
    # Check that candidate features are present
    assert "claims_ref_week" in parsed.feature_names
    assert "adp_change" in parsed.feature_names


def test_stationarity_transformations():
    """Verify level differencing and diffusion 50-centering stationarity transforms."""
    df = pd.DataFrame(
        {
            "claims_ref_week": [200.0, 205.0, 220.0],
            "ism_mfg_emp": [48.0, 52.0, 55.0],
            "cpi_core_mom": [0.2, 0.3, 0.4],
        }
    )
    transformer = NFPFeatureTransformer()
    stat_df = transformer._apply_stationarity(df)

    # Level column claims_ref_week must be first-differenced: [0.0, 5.0, 15.0]
    np.testing.assert_allclose(stat_df["claims_ref_week"].values, [0.0, 5.0, 15.0])
    # Diffusion column ism_mfg_emp must be centered around 50: [-2.0, 2.0, 5.0]
    np.testing.assert_allclose(stat_df["ism_mfg_emp"].values, [-2.0, 2.0, 5.0])
    # Already stationary rates should remain unchanged: [0.2, 0.3, 0.4]
    np.testing.assert_allclose(stat_df["cpi_core_mom"].values, [0.2, 0.3, 0.4])


def test_oos_single_row_transform_does_not_collapse():
    """Verify out-of-sample single row transform uses fitted training distribution stats."""
    train_dates = pd.date_range("2020-01-01", periods=24, freq="MS")
    train_df = pd.DataFrame(
        {"feat": np.linspace(100.0, 200.0, 24)},
        index=train_dates,
    )
    transformer = NFPFeatureTransformer()
    transformer.fit(train_df)

    # Single OOS row with value far from mean
    test_dates = pd.date_range("2022-01-01", periods=1, freq="MS")
    test_df = pd.DataFrame({"feat": [300.0]}, index=test_dates)

    oos_res = transformer.transform(test_df)
    assert oos_res.shape == (1, 1)
    # The z-score must NOT collapse to 0.0
    val = oos_res.iloc[0, 0]
    assert val > 1.0  # 300 is well above training mean of 150


def test_transform_macro_factors_oos_projection():
    """Verify transform_macro_factors projects out-of-sample observations onto fitted PCA space."""
    train_dates = pd.date_range("2020-01-01", periods=36, freq="MS")
    train_df = pd.DataFrame(
        {
            "c1": np.linspace(1.0, 10.0, 36),
            "c2": np.linspace(5.0, 1.0, 36),
            "c3": np.linspace(2.0, 8.0, 36),
        },
        index=train_dates,
    )
    transformer = NFPFeatureTransformer(n_factors=2)
    transformer.fit(train_df)

    test_dates = pd.date_range("2023-01-01", periods=2, freq="MS")
    test_df = pd.DataFrame(
        {
            "c1": [11.0, 12.0],
            "c2": [0.5, 0.2],
            "c3": [8.5, 9.0],
        },
        index=test_dates,
    )
    factors_oos = transformer.transform_macro_factors(test_df)
    assert factors_oos.shape == (2, 2)
    assert not factors_oos.isna().any().any()
