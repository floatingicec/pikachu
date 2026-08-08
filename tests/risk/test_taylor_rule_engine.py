import pytest
import pandas as pd
from src.risk.taylor_rule_engine import TaylorRuleEngine, TAYLOR_COUNTRY_CONFIG


def test_taylor_rule_engine_init():
    engine = TaylorRuleEngine()
    assert engine is not None


def test_compute_taylor_rate_us_classic():
    engine = TaylorRuleEngine()
    res = engine.compute_taylor_rate('US', variant='classic')

    assert res['country'] == 'US'
    assert res['cb_name'] == 'Federal Reserve'
    assert res['variant'] == 'classic'

    # Check math for US classic:
    # r* = 0.5, pi = 3.0, pi_star = 2.0, alpha = 0.5, y = -0.3, beta = 0.5
    # i = 0.5 + 3.0 + 0.5*(3.0 - 2.0) + 0.5*(-0.3) = 0.5 + 3.0 + 0.5 - 0.15 = 3.85
    assert res['taylor_rate'] == 3.85
    assert res['actual_rate'] == 3.63
    assert res['gap'] == round(3.85 - 3.63, 2)


def test_compute_taylor_rate_variants():
    engine = TaylorRuleEngine()

    classic = engine.compute_taylor_rate('US', variant='classic')
    modified = engine.compute_taylor_rate('US', variant='modified')
    balanced = engine.compute_taylor_rate('US', variant='balanced')

    # Modified (beta=1.0 vs 0.5): output gap is -0.3, so modified should be lower by 0.15
    assert modified['taylor_rate'] == round(3.85 - 0.15, 2)

    # Balanced (alpha=1.0 vs 0.5): inflation gap is 1.0, so balanced should be higher by 0.5 - 0.15 = +0.35 over modified
    assert balanced['taylor_rate'] == round(3.85 + 0.5 - 0.15, 2)


def test_compute_all_countries():
    engine = TaylorRuleEngine()

    df_all = engine.compute_all_countries()
    assert len(df_all) == 19
    assert 'country' in df_all.columns
    assert 'taylor_rate' in df_all.columns
    assert 'gap' in df_all.columns

    df_asia = engine.compute_all_countries(region='Asia')
    assert len(df_asia) == 12

    df_g7 = engine.compute_all_countries(region='G7')
    assert len(df_g7) == 7


def test_sensitivity_analysis():
    engine = TaylorRuleEngine()
    sens = engine.sensitivity_analysis('US')

    assert isinstance(sens, pd.DataFrame)
    assert len(sens) == 4
    assert 'parameter' in sens.columns
    assert 'change' in sens.columns
    assert 'taylor_rate' in sens.columns


def test_invalid_country_or_variant():
    engine = TaylorRuleEngine()

    with pytest.raises(ValueError, match="Unknown variant"):
        engine.compute_taylor_rate('US', variant='invalid_variant')

    with pytest.raises(ValueError, match="Unknown country code"):
        engine.compute_taylor_rate('INVALID', variant='classic')
