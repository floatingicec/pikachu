import pytest
from src.risk.taylor_rule_engine import TaylorRuleEngine

def test_taylor_rule_engine_contract():
    engine = TaylorRuleEngine()
    
    # Verify compute_taylor_rate
    res = engine.compute_taylor_rate("US", "classic")
    assert isinstance(res, dict)
    assert "taylor_rate" in res
    assert "actual_rate" in res
    assert "gap" in res
    assert "stance" in res
    assert "inflation" in res
    
    # Verify compare_variants
    df_var = engine.compare_variants("US")
    assert not df_var.empty
    assert "taylor_rate" in df_var.columns
    assert "gap" in df_var.columns
    assert "stance" in df_var.columns
    
    # Verify historical
    df_hist = engine.get_historical_taylor("US")
    # Historical data may be unavailable, so we check schema if not empty
    assert "taylor_rate" in df_hist.columns or df_hist.empty
    assert "actual_rate" in df_hist.columns or df_hist.empty
    
    # Verify sensitivity
    df_sens = engine.sensitivity_analysis("US", "classic")
    assert not df_sens.empty
    assert "parameter" in df_sens.columns
    assert "taylor_rate" in df_sens.columns
