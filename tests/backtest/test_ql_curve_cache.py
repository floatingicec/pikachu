import datetime as dt
from src.backtest.ql_curve_cache import build_and_cache_curves, get_discount_factor

def test_quantlib_curve_cache():
    # Test building and fetching a discount factor for USD curve on a known date
    build_and_cache_curves("USD", dt.date(2026, 6, 1))
    
    # Check 90 days out
    df = get_discount_factor("USD", dt.date(2026, 6, 1), 90)
    
    assert df is not None
    assert df > 0.0
    assert df < 1.0  # Discount factor should be between 0 and 1 for positive rates
