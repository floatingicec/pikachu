"""Tests for RatesCurveEngine fallback behavior."""
import pytest
from unittest.mock import patch


def test_build_auto_curve_sample_data():
    from src.analytics.engines.rates_curve_engine import RatesCurveEngine
    engine = RatesCurveEngine()
    if not engine.ql_available:
        pytest.skip("QuantLib not available")
    res = engine.build_auto_curve("USD", "Log-Linear (recommended)", "Sample Data")
    assert res['success'] is True
    assert res['fallback_msg'] is None
    assert 'df_curve' in res


def test_build_auto_curve_bloomberg_live_no_fallback_msg():
    """When fetch_curve returns data, no fallback_msg is set even if curve build has issues."""
    from src.analytics.engines.rates_curve_engine import RatesCurveEngine
    engine = RatesCurveEngine()
    if not engine.ql_available:
        pytest.skip("QuantLib not available")
    with patch("src.pricing.ql_rates.ql_rates.fetch_curve") as mock_fetch:
        mock_fetch.return_value = {
            "1M": 5.0, "3M": 5.1, "6M": 5.2, "1Y": 5.0,
            "2Y": 4.8, "3Y": 4.6, "5Y": 4.5, "7Y": 4.6, "10Y": 4.7,
        }
        res = engine.build_auto_curve("USD", "Log-Linear (recommended)", "Bloomberg Live")
        assert res['fallback_msg'] is None


def test_build_auto_curve_bloomberg_live_fallback():
    from src.analytics.engines.rates_curve_engine import RatesCurveEngine
    engine = RatesCurveEngine()
    if not engine.ql_available:
        pytest.skip("QuantLib not available")
    with patch("src.pricing.ql_rates.ql_rates.fetch_curve") as mock_fetch:
        mock_fetch.return_value = None
        res = engine.build_auto_curve("USD", "Log-Linear (recommended)", "Bloomberg Live")
        assert res['success'] is True
        assert res['fallback_msg'] is not None
        assert "Bloomberg curve" in res['fallback_msg']
        assert "sample data" in res['fallback_msg']


def test_build_auto_curve_exception_includes_fallback_msg():
    """When an exception occurs, fallback_msg is still present in the error dict."""
    from src.analytics.engines.rates_curve_engine import RatesCurveEngine
    engine = RatesCurveEngine()
    if not engine.ql_available:
        pytest.skip("QuantLib not available")
    # Invalid currency triggers KeyError inside the try block
    res = engine.build_auto_curve("XXX", "Log-Linear (recommended)", "Bloomberg Live")
    assert res['success'] is False
    assert 'fallback_msg' in res
    assert res['fallback_msg'] is None


def test_build_auto_curve_quantlib_not_installed():
    """When QuantLib is not installed, fallback_msg should still be returned as None."""
    from src.analytics.engines.rates_curve_engine import RatesCurveEngine
    engine = RatesCurveEngine()
    # Force self.ql_available to False to simulate QuantLib not being installed
    engine.ql_available = False
    res = engine.build_auto_curve("USD", "Log-Linear (recommended)", "Sample Data")
    assert res['success'] is False
    assert res['msg'] == 'QuantLib not installed.'
    assert 'fallback_msg' in res
    assert res['fallback_msg'] is None
