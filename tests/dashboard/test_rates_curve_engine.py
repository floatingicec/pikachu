"""Tests for RatesCurveEngine fallback behavior."""
import pytest
from unittest.mock import patch


def test_build_auto_curve_sample_data():
    from src.dashboard.engines.rates_curve_engine import RatesCurveEngine
    engine = RatesCurveEngine()
    if not engine.ql_available:
        pytest.skip("QuantLib not available")
    res = engine.build_auto_curve("USD", "Log-Linear (recommended)", "Sample Data")
    assert res['success'] is True
    assert res['fallback_msg'] is None
    assert 'df_curve' in res


@patch("src.pricing.ql_rates.ql_rates.fetch_curve")
def test_build_auto_curve_bloomberg_live_no_fallback_msg(mock_fetch):
    """When fetch_curve returns data, no fallback_msg is set even if curve build has issues."""
    from src.dashboard.engines.rates_curve_engine import RatesCurveEngine
    mock_fetch.return_value = {
        "1M": 5.0, "3M": 5.1, "6M": 5.2, "1Y": 5.0,
        "2Y": 4.8, "3Y": 4.6, "5Y": 4.5, "7Y": 4.6, "10Y": 4.7,
    }
    engine = RatesCurveEngine()
    if not engine.ql_available:
        pytest.skip("QuantLib not available")
    res = engine.build_auto_curve("USD", "Log-Linear (recommended)", "Bloomberg Live")
    assert res['fallback_msg'] is None


@patch("src.pricing.ql_rates.ql_rates.fetch_curve")
def test_build_auto_curve_bloomberg_live_fallback(mock_fetch):
    from src.dashboard.engines.rates_curve_engine import RatesCurveEngine
    mock_fetch.return_value = None
    engine = RatesCurveEngine()
    if not engine.ql_available:
        pytest.skip("QuantLib not available")
    res = engine.build_auto_curve("USD", "Log-Linear (recommended)", "Bloomberg Live")
    assert res['success'] is True
    assert res['fallback_msg'] is not None
    assert "Bloomberg curve" in res['fallback_msg']
    assert "sample data" in res['fallback_msg']


def test_build_auto_curve_exception_includes_fallback_msg():
    """When an exception occurs, fallback_msg is still present in the error dict."""
    from src.dashboard.engines.rates_curve_engine import RatesCurveEngine
    engine = RatesCurveEngine()
    if not engine.ql_available:
        pytest.skip("QuantLib not available")
    # Invalid currency triggers KeyError inside the try block
    res = engine.build_auto_curve("XXX", "Log-Linear (recommended)", "Bloomberg Live")
    assert res['success'] is False
    assert 'fallback_msg' in res
    assert res['fallback_msg'] is None
