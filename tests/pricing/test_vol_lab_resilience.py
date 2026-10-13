"""
Unit tests for Task 4: QuantLib C++ & Vol Surface Numerical Boundary Hardening.
Tests boundary inputs: T <= 0, negative strike/spot, sparse/duplicate tenors,
and SABR/SVI singularity guards.
"""

import pytest
import datetime as dt
import numpy as np
import pandas as pd

try:
    import QuantLib as ql
    QUANTLIB_AVAILABLE = True
except ImportError:
    QUANTLIB_AVAILABLE = False


@pytest.mark.skipif(not QUANTLIB_AVAILABLE, reason="QuantLib not available")
class TestQuantLibRatesResilience:
    """Test ql_rates.create_ois_curve and ir_curves with boundary inputs."""

    def test_create_ois_curve_with_duplicate_pillars(self):
        """Should deduplicate overlapping tenors having the same pillar date."""
        from src.pricing import ql_rates
        val_date = dt.date(2026, 10, 15)
        # '1Y' and '12M' resolve to the exact same pillar date in QuantLib
        swaps_dict = {
            "1M": 0.050,
            "3M": 0.051,
            "6M": 0.052,
            "12M": 0.053,
            "1Y": 0.0535,  # Overlaps with 12M!
            "2Y": 0.048,
        }
        # Before fix, QuantLib throws RuntimeError: "more than one instrument with pillar..."
        curve = ql_rates.create_ois_curve(swaps_dict, val_date=val_date, benchmark="SOFR")
        assert curve is not None

    def test_create_ois_curve_empty_helpers_raises_value_error(self):
        """Empty swaps_dict should raise ValueError, not unhandled QuantLib RuntimeError."""
        from src.pricing import ql_rates
        val_date = dt.date(2026, 10, 15)
        with pytest.raises(ValueError, match="at least one"):
            ql_rates.create_ois_curve({}, val_date=val_date)

    def test_ir_curve_build_curve_empty_market_data(self):
        """IRCurve.build_curve should raise clean ValueError if no instruments provided."""
        from src.pricing.ir_curves import IRCurve, MarketData, Currency
        val_date = dt.date(2026, 10, 15)
        md = MarketData(currency=Currency.USD, valuation_date=val_date)
        curve = IRCurve(Currency.USD, md)
        with pytest.raises(ValueError, match="No valid market rate instruments"):
            curve.build_curve()

    def test_ir_curve_build_curve_duplicate_pillars(self):
        """IRCurve should deduplicate instruments with identical pillar dates."""
        from src.pricing.ir_curves import IRCurve, MarketData, Currency
        val_date = dt.date(2026, 10, 15)
        md = MarketData(currency=Currency.USD, valuation_date=val_date)
        md.add_deposit("12M", 0.05)
        md.add_swap("1Y", 0.051)  # Overlaps with 12M deposit pillar date
        md.add_swap("2Y", 0.048)
        curve = IRCurve(Currency.USD, md)
        handle = curve.build_curve()
        assert handle is not None


@pytest.mark.skipif(not QUANTLIB_AVAILABLE, reason="QuantLib not available")
class TestQuantLibOptResilience:
    """Test ql_opt defensive input guards (T <= 0, strike <= 0, spot <= 0)."""

    def test_van_opt_non_positive_spot_or_strike(self):
        """Non-positive spot or strike should return empty dict safely."""
        from src.pricing.ql_opt import ql_opt
        val_date = dt.date(2026, 10, 15)
        exp_date = dt.date(2026, 11, 15)
        res_zero_spot = ql_opt.van_opt(0.0, 100.0, exp_date, val_date, "call", 0.05, 0.20)
        assert res_zero_spot == {}
        res_neg_strike = ql_opt.van_opt(100.0, -10.0, exp_date, val_date, "call", 0.05, 0.20)
        assert res_neg_strike == {}

    def test_van_opt_expired_option(self):
        """Option with expiry <= val_date should return empty dict."""
        from src.pricing.ql_opt import ql_opt
        val_date = dt.date(2026, 10, 15)
        exp_date = dt.date(2026, 10, 15)  # Same day
        res = ql_opt.van_opt(100.0, 100.0, exp_date, val_date, "call", 0.05, 0.20)
        assert res == {}

    def test_digital_and_barrier_opt_guards(self):
        """Digital and Barrier options should guard against non-positive spot, strike, or expired."""
        from src.pricing.ql_opt import ql_opt
        val_date = dt.date(2026, 10, 15)
        exp_date = dt.date(2026, 9, 15)  # Past
        assert ql_opt.digital_opt(100.0, 100.0, exp_date, val_date, "call", 0.05, 0.20) == {}
        assert ql_opt.barrier_opt(100.0, 100.0, exp_date, val_date, "call", 0.05, 0.20, 110.0, "UpOut") == {}


class TestVolSurfaceFittingResilience:
    """Test vol_surface_fitting SABR/SVI singularity guards."""

    def test_sabr_fit_bounds_and_validity(self):
        """fit_sabr should always return valid alpha > 0, nu >= 0, |rho| < 1."""
        from src.risk.vol_surface_fitting import fit_sabr
        strikes = pd.Series([90.0, 95.0, 100.0, 105.0, 110.0])
        vols = pd.Series([0.25, 0.22, 0.20, 0.19, 0.21])
        params = fit_sabr(vols, strikes, forward=100.0, expiry=1.0)
        assert params["alpha"] > 0
        assert params["nu"] >= 0
        assert abs(params["rho"]) < 1.0

    def test_interpolate_vol_boundary_guards(self):
        """interpolate_vol should handle forward <= 0, strike <= 0, or tenor <= 0 safely."""
        from src.risk.vol_surface_fitting import interpolate_vol
        sabr_model = {"alpha": 0.2, "beta": 0.5, "rho": -0.1, "nu": 0.3}
        # Non-positive strike or forward or tenor
        assert interpolate_vol(sabr_model, strike=0.0, tenor=1.0, forward=100.0) == 0.0
        assert interpolate_vol(sabr_model, strike=100.0, tenor=0.0, forward=100.0) == 0.0
        assert interpolate_vol(sabr_model, strike=100.0, tenor=1.0, forward=0.0) == 0.0

        svi_model = {"a": 0.01, "b": 0.1, "rho": 0.0, "m": 0.0, "sigma": 0.1}
        assert interpolate_vol(svi_model, strike=0.0, tenor=1.0, forward=100.0) == 0.0
        assert interpolate_vol(svi_model, strike=100.0, tenor=0.0, forward=100.0) == 0.0
        assert interpolate_vol(svi_model, strike=100.0, tenor=1.0, forward=0.0) == 0.0
