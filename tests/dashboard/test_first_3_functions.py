# -*- coding: utf-8 -*-
"""
Test suite for the first 3 pure functions in src/core/cfg_base.py:
  1. get_fx_corr_ticker()
  2. get_fwd_rate_ticker()
  3. get_fx_vol_ticker()

Run: python -m pytest test_first_3_functions.py -v
"""

import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

import pytest


# ============================================================================
# Import the functions under test
# ============================================================================
from src.core.cfg_base import (
    get_fx_corr_ticker,
    get_fwd_rate_ticker,
    get_fx_vol_ticker,
)


# ============================================================================
# Test 1: get_fx_corr_ticker()
# ============================================================================

class TestGetFxCorrTicker:
    """Tests for Bloomberg FX Correlation Ticker generator."""

    def test_docstring_example(self):
        """Verify the exact example from the docstring."""
        result = get_fx_corr_ticker('CNH', 'EUR', '3M', 'IMPL')
        assert result == 'CNHUSD EURUSD 3M IMPL CORR BCRR Curncy'

    def test_default_tenor_and_type(self):
        """Default tenor=3M, corr_type=IMPL."""
        result = get_fx_corr_ticker('JPY', 'GBP')
        assert result == 'JPYUSD GBPUSD 3M IMPL CORR BCRR Curncy'

    def test_hist_correlation(self):
        """HIST corr_type should produce HIST in ticker."""
        result = get_fx_corr_ticker('AUD', 'NZD', '6M', 'HIST')
        assert result == 'AUDUSD NZDUSD 6M HIST CORR BCRR Curncy'

    def test_case_insensitive_corr_type(self):
        """corr_type should be case-insensitive for IMPL."""
        result = get_fx_corr_ticker('EUR', 'JPY', '1M', 'impl')
        assert result == 'EURUSD JPYUSD 1M IMPL CORR BCRR Curncy'

    def test_non_impl_defaults_to_hist(self):
        """Any corr_type that isn't IMPL should default to HIST."""
        result = get_fx_corr_ticker('CNH', 'KRW', '1Y', 'HIST')
        assert result == 'CNHUSD KRWUSD 1Y HIST CORR BCRR Curncy'

    def test_custom_vs_currency(self):
        """Custom vs_ccy (non-USD)."""
        result = get_fx_corr_ticker('AUD', 'NZD', '3M', 'IMPL', vs_ccy='EUR')
        assert result == 'AUDEUR NZDEUR 3M IMPL CORR BCRR Curncy'

    def test_tenor_uppercased(self):
        """Tenor input should be uppercased."""
        result = get_fx_corr_ticker('CNH', 'EUR', '3m', 'IMPL')
        assert result == 'CNHUSD EURUSD 3M IMPL CORR BCRR Curncy'


# ============================================================================
# Test 2: get_fwd_rate_ticker()
# ============================================================================

class TestGetFwdRateTicker:
    """Tests for Bloomberg Forward Rate Ticker generator."""

    def test_docstring_example(self):
        """Verify the exact example from the docstring."""
        result = get_fwd_rate_ticker('S490', '1Y', '2Y')
        assert result == 'S0490FS 1Y2Y BLC Curncy'

    def test_already_normalized_id(self):
        """Curve ID already in S0490FS format should stay the same."""
        result = get_fwd_rate_ticker('S0490FS', '1Y', '2Y')
        assert result == 'S0490FS 1Y2Y BLC Curncy'

    def test_short_curve_id(self):
        """Short numeric ID like S23 -> S0023FS."""
        result = get_fwd_rate_ticker('S23', '6M', '1Y')
        assert result == 'S0023FS 6M1Y BLC Curncy'

    def test_tenors_uppercased(self):
        """Tenors should be uppercased."""
        result = get_fwd_rate_ticker('S490', '1y', '2y')
        assert result == 'S0490FS 1Y2Y BLC Curncy'

    def test_lowercase_curve_id(self):
        """Lowercase curve ID should be uppercased."""
        result = get_fwd_rate_ticker('s490', '1Y', '2Y')
        assert result == 'S0490FS 1Y2Y BLC Curncy'

    def test_single_digit_curve(self):
        """Single digit curve number pads to 4 digits."""
        result = get_fwd_rate_ticker('S5', '3M', '6M')
        assert result == 'S0005FS 3M6M BLC Curncy'

    def test_non_s_prefix_passthrough(self):
        """Non S-prefix curve IDs should pass through (uppercased)."""
        result = get_fwd_rate_ticker('EURAB6E', '1Y', '5Y')
        assert result == 'EURAB6E 1Y5Y BLC Curncy'


# ============================================================================
# Test 3: get_fx_vol_ticker()
# ============================================================================

class TestGetFxVolTicker:
    """Tests for Bloomberg FX Volatility Ticker generator."""

    def test_docstring_example(self):
        """Verify the exact example from the docstring."""
        result = get_fx_vol_ticker('USDJPY', '1M', 'RR', '25')
        assert result == 'USDJPY25R1M Curncy'

    def test_atm_vol(self):
        """ATM vol uses V suffix, no delta."""
        result = get_fx_vol_ticker('EURUSD', '3M', 'ATM')
        assert result == 'EURUSDV3M Curncy'

    def test_atm_default(self):
        """Default quote_type is ATM."""
        result = get_fx_vol_ticker('EURUSD', '1M')
        assert result == 'EURUSDV1M Curncy'

    def test_butterfly(self):
        """Butterfly vol uses B suffix."""
        result = get_fx_vol_ticker('USDJPY', '1M', 'BF', '25')
        assert result == 'USDJPY25B1M Curncy'

    def test_call_option(self):
        """Call option vol uses C suffix."""
        result = get_fx_vol_ticker('EURUSD', '3M', 'C', '25')
        assert result == 'EURUSD25C3M Curncy'

    def test_put_option(self):
        """Put option vol uses P suffix."""
        result = get_fx_vol_ticker('EURUSD', '3M', 'P', '25')
        assert result == 'EURUSD25P3M Curncy'

    def test_10_delta_risk_reversal(self):
        """10-delta risk reversal."""
        result = get_fx_vol_ticker('USDJPY', '6M', 'RR', '10')
        assert result == 'USDJPY10R6M Curncy'

    def test_case_insensitive_pair_and_tenor(self):
        """Pair and tenor should be uppercased."""
        result = get_fx_vol_ticker('usdjpy', '1m', 'ATM')
        assert result == 'USDJPYV1M Curncy'

    def test_case_insensitive_quote_type(self):
        """quote_type should be case-insensitive."""
        result = get_fx_vol_ticker('USDJPY', '1M', 'rr', '25')
        assert result == 'USDJPY25R1M Curncy'

    def test_unknown_quote_type_passthrough(self):
        """Unknown quote_type passes through as-is."""
        result = get_fx_vol_ticker('USDJPY', '1M', 'CUSTOM', '25')
        assert result == 'USDJPY25CUSTOM1M Curncy'


# ============================================================================
# Run
# ============================================================================

if __name__ == '__main__':
    pytest.main([__file__, '-v', '--tb=short'])
