import pytest
import QuantLib as ql
import datetime as dt
from unittest.mock import patch, MagicMock

from src.pricing.ql_rates import ql_rates

def test_create_ois_curve_low_rate_scaling():
    # Test that a small rate (e.g., 0.25%, typical for OIS rates in a low-rate environment)
    # is correctly converted from a percentage to a decimal (i.e. divided by 100.0)
    # The current heuristic is `r = rate / 100.0 if rate > 0.5 else rate`, which 
    # would incorrectly leave 0.25 as 0.25 instead of 0.0025.
    
    val_date = dt.date(2023, 1, 1)
    swaps_dict = {"1M": 0.25, "3M": 1.5}
    
    with patch('src.pricing.ql_rates.ql.SimpleQuote') as mock_simple_quote:
        # Mock simple quote to just return a dummy mock
        mock_instance = MagicMock()
        mock_simple_quote.return_value = mock_instance
        
        # We don't care about the return value for this test, just the calls to ql.SimpleQuote
        # This will fail on ql.PiecewiseFlatForward because the quotes are mocks,
        # but we only care about the SimpleQuote calls which happen before that.
        try:
            ql_rates.create_ois_curve(swaps_dict, val_date=val_date)
        except Exception:
            pass # Expected to fail later in the function due to mocking
            
        # Verify that SimpleQuote was called with 0.0025 (0.25 / 100) and 0.015 (1.5 / 100)
        # instead of 0.25 and 0.015.
        
        # Check the arguments to the mocked SimpleQuote calls
        calls = mock_simple_quote.call_args_list
        assert len(calls) == 2
        
        # Get the first positional argument for each call
        args_1m = calls[0][0][0]
        args_3m = calls[1][0][0]
        
        # With the heuristic `r = rate / 100.0 if rate > 0.5 else rate`:
        # 0.25 (<= 0.5) remains 0.25 (WRONG)
        # 1.5 (> 0.5) becomes 0.015 (RIGHT)
        
        # We WANT it to divide both by 100:
        assert args_1m == 0.0025
        assert args_3m == 0.015
