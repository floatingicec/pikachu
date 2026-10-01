import datetime as dt
import numpy as np
import pandas as pd
import pytest
from unittest.mock import MagicMock

from src.analytics.engines.rates_rv_engine import RatesRVEngine, FLY_STRUCTURES, DEFAULT_CURVE_SPREADS


def test_rates_rv_engine_duration_weighted_butterfly():
    """Requirement 1: Implement the duration-weighted butterfly spread logic."""
    engine = RatesRVEngine()
    
    # 2Y, 5Y, 10Y yields in percent
    spot_rates = {"2Y": 4.00, "5Y": 4.25, "10Y": 4.50}
    
    res = engine.compute_duration_weighted_butterfly(
        spot_rates=spot_rates,
        structure="2s5s10s",
        currency="USD",
    )
    assert isinstance(res, dict)
    assert "fly_bps" in res
    assert "w1_weight" in res
    assert "w2_weight" in res
    # Weights should sum to 1.0 and be positive
    assert res["w1_weight"] > 0
    assert res["w2_weight"] > 0
    assert np.isclose(res["w1_weight"] + res["w2_weight"], 1.0)
    # Check that fly_bps = (Body - (w1*Wing1 + w2*Wing2)) * 100
    expected_fly = (4.25 - (res["w1_weight"] * 4.00 + res["w2_weight"] * 4.50)) * 100.0
    assert np.isclose(res["fly_bps"], expected_fly)


def test_rates_rv_engine_duration_weighted_butterfly_repo_netting():
    """Test repo financing netting in butterfly spread calculation."""
    engine = RatesRVEngine()
    spot_rates = {"2Y": 4.00, "5Y": 4.25, "10Y": 4.50}
    res_no_repo = engine.compute_duration_weighted_butterfly(
        spot_rates=spot_rates, structure="2s5s10s", repo_financing_bps=0.0
    )
    res_with_repo = engine.compute_duration_weighted_butterfly(
        spot_rates=spot_rates, structure="2s5s10s", repo_financing_bps=5.0
    )
    assert np.isclose(res_no_repo["fly_bps"] - res_with_repo["fly_bps"], 5.0)


def test_rates_rv_engine_isolate_roll_down_carry_via_dao():
    """Requirement 2: Isolate roll-down carry using historical price data from the DAO."""
    mock_dao = MagicMock()
    mock_history = pd.DataFrame(
        {
            "USOSFR2 Curncy": [4.00, 4.05, 4.10],
            "USOSFR5 Curncy": [4.20, 4.22, 4.25],
            "USOSFR10 Curncy": [4.40, 4.45, 4.50],
        },
        index=pd.date_range("2026-01-01", periods=3),
    )
    mock_result = MagicMock()
    mock_result.require_usable.return_value = mock_history
    mock_dao.market.history.return_value = mock_result
    
    engine = RatesRVEngine(data_access=mock_dao)
    roll_carry = engine.isolate_rolldown_carry(
        currency="USD",
        tenors=["2Y", "5Y", "10Y"],
        horizon_months=3,
    )
    assert isinstance(roll_carry, pd.DataFrame)
    assert "Tenor" in roll_carry.columns
    assert "Carry_bps" in roll_carry.columns
    assert "Roll_bps" in roll_carry.columns
    assert "Total_Roll_Carry_bps" in roll_carry.columns
    assert len(roll_carry) == 3
    assert mock_dao.market.history.called


def test_rates_rv_engine_quantlib_isda_discount_factors_monotonicity():
    """Requirement 3 & Global Constraint: Align with QuantLib/ISDA methodology for discount factors.
    Maintain monotonicity of discount factors (DF strictly decreasing with maturity for positive rates).
    """
    engine = RatesRVEngine()
    spot_rates = {"1Y": 4.0, "2Y": 4.2, "3Y": 4.3, "5Y": 4.5, "7Y": 4.6, "10Y": 4.8, "30Y": 5.0}
    
    df_curve = engine.build_isda_discount_factors(
        currency="USD",
        spot_rates=spot_rates,
        valuation_date=dt.date(2026, 9, 22),
    )
    assert isinstance(df_curve, pd.DataFrame)
    assert "Tenor" in df_curve.columns
    assert "DiscountFactor" in df_curve.columns
    assert "ZeroRate" in df_curve.columns
    
    dfs = df_curve["DiscountFactor"].values
    assert len(dfs) > 1
    # Monotonicity check: discount factor must strictly decrease as maturity increases (positive rates)
    assert all(dfs[i] > dfs[i+1] for i in range(len(dfs) - 1)), f"Discount factors not strictly decreasing: {dfs}"
    # At t=0 DF=1, so DF <= 1 for all t >= 0
    assert all(0 < df <= 1.0 for df in dfs)


def test_rates_rv_engine_no_hardcoded_rates():
    """Global Constraint: No hardcoded rates. Must raise error or require rates when missing."""
    engine = RatesRVEngine()
    with pytest.raises(ValueError):
        engine.compute_duration_weighted_butterfly(spot_rates={}, structure="2s5s10s", currency="USD")
    with pytest.raises(ValueError):
        engine.build_isda_discount_factors(currency="USD", spot_rates={})


def test_rates_rv_engine_spread_precision_within_half_bp():
    """Requirement 4: Validating the spread precision is within 0.5bp."""
    engine = RatesRVEngine()
    spot_rates = {"2Y": 4.00, "5Y": 4.25, "10Y": 4.50}

    # 1. Butterfly Spread Precision Test
    res_fly = engine.compute_duration_weighted_butterfly(
        spot_rates=spot_rates,
        structure="2s5s10s",
        currency="USD",
    )
    w1, w2 = res_fly["w1_weight"], res_fly["w2_weight"]
    y_w1, y_body, y_w2 = spot_rates["2Y"], spot_rates["5Y"], spot_rates["10Y"]
    expected_fly_bps = (y_body - (w1 * y_w1 + w2 * y_w2)) * 100.0
    fly_diff_bps = abs(res_fly["fly_bps"] - expected_fly_bps)
    assert fly_diff_bps <= 0.5, f"Butterfly spread precision error {fly_diff_bps} bps exceeds 0.5 bp"

    # 2. Curve Forward / Roll-Down Carry Precision Test via QuantLib IRCurve
    curve = engine._build_curve("USD", spot_rates)
    fwd_2y = curve.get_forward_swap_rate("3M", "2Y")
    expected_carry_bps = (fwd_2y - spot_rates["2Y"] / 100.0) * 10_000.0

    df_carry = engine.compute_carry_and_roll("USD", spot_rates, forward_months=3)
    computed_carry = df_carry.loc[df_carry["Tenor"] == "2Y", "3M Carry"].values[0]
    carry_diff_bps = abs(computed_carry - expected_carry_bps)
    assert carry_diff_bps <= 0.5, f"Carry spread precision error {carry_diff_bps} bps exceeds 0.5 bp"

    # 3. Calendar advancing & discount factor bootstrapping precision
    df_curve = engine.build_isda_discount_factors(
        currency="USD",
        spot_rates=spot_rates,
        valuation_date=dt.date(2026, 9, 22),
    )
    assert not df_curve.empty
    dfs = df_curve["DiscountFactor"].values
    assert all(dfs[i] > dfs[i + 1] for i in range(len(dfs) - 1))


