import pytest
import pandas as pd
from src.pricing.futures_curve import FuturesCurvePricer

def test_commodity_roll_yield_act365_normalization():
    """Verify that calculate_roll_yield uses ACT/365 normalization instead of flat 30-day assumptions."""
    pricer = FuturesCurvePricer()
    
    # M1 = $75.0, M2 = $74.0 (Backwardation -> positive roll yield)
    curve_df = pd.DataFrame({
        'Contract': ['CL1 Comdty', 'CL2 Comdty'],
        'Price': [75.0, 74.0]
    })
    
    # Test with exact 35 days between settlements
    # (75 - 74) / 75 * (365 / 35) = (1/75) * 10.42857 = 0.139047 = +13.90%
    ry_35d = pricer.calculate_roll_yield(curve_df, months_out=1, days_between=35)
    expected_35d = ((75.0 - 74.0) / 75.0) * (365.0 / 35.0)
    assert pytest.approx(ry_35d, 1e-4) == expected_35d
    
    # Test with exact 28 days between settlements (e.g. February roll cycle)
    ry_28d = pricer.calculate_roll_yield(curve_df, months_out=1, days_between=28)
    expected_28d = ((75.0 - 74.0) / 75.0) * (365.0 / 28.0)
    assert pytest.approx(ry_28d, 1e-4) == expected_28d
    
    # Verify that shorter roll window produces higher annualized carry
    assert ry_28d > ry_35d
