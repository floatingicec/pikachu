"""Unit tests for Point-in-Time NFP Feature Engine, Sectoral Slicing, and Factor Decomposition.

Tests cover:
- NFPFeatureTransformer fit, transform, fit_transform output shapes
- Expanding-window z-score normalization strictly preserving point-in-time integrity (no lookahead)
- Stationarity transforms and defensive zero-division on constant/zero variance series
- 3-factor PCA decomposition (Labor Momentum, Cyclical Activity, Inflation Pressure)
- Idiosyncratic shock adjustments (weather, strikes, birth-death)
- NFPParsedFeatures data contract and sectoral target slicing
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
