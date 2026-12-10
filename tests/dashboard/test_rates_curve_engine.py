"""Tests for RatesCurveEngine unified loading and fallback behavior."""
from unittest.mock import patch

import pytest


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
    """When fetch_currency_rate_pillars returns data, no fallback_msg is set."""
    from src.analytics.engines.rates_curve_engine import RatesCurveEngine
    engine = RatesCurveEngine()
    if not engine.ql_available:
        pytest.skip("QuantLib not available")
    with patch("src.pricing.rates.live_curve_loader.fetch_currency_rate_pillars") as mock_fetch:
        mock_fetch.return_value = (
            {
                "1M": 4.18, "3M": 4.27, "6M": 4.43, "1Y": 4.65,
                "2Y": 4.65, "3Y": 4.58, "5Y": 4.56, "7Y": 4.59, "10Y": 4.62,
            },
            "bloomberg",
        )
        res = engine.build_auto_curve("USD", "Log-Linear (recommended)", "Bloomberg Live")
        assert res['success'] is True
        assert res['fallback_msg'] is None
        assert res['data_source'] == "bloomberg"


def test_build_auto_curve_bloomberg_live_fallback():
    from src.analytics.engines.rates_curve_engine import RatesCurveEngine
    engine = RatesCurveEngine()
    if not engine.ql_available:
        pytest.skip("QuantLib not available")
    with patch("src.pricing.rates.live_curve_loader.fetch_currency_rate_pillars") as mock_fetch:
        mock_fetch.return_value = ({}, "none")
        res = engine.build_auto_curve("USD", "Log-Linear (recommended)", "Bloomberg Live")
        assert res['success'] is True
        assert res['fallback_msg'] is not None
        assert "Bloomberg curve" in res['fallback_msg']
        assert "sample data" in res['fallback_msg']


@pytest.mark.parametrize("ccy,expected_tenors,lo,hi", [
    ("USD", ("ON", "1Y"), 3.0, 5.1),
    ("HKD", ("1W", "1M", "3M", "1Y"), 2.0, 5.5),
    ("CNH", ("1W", "1Y", "5Y"), 0.5, 3.0),
])
def test_fetch_rates_and_build_auto_curve_for_core_currencies(ccy, expected_tenors, lo, hi):
    """Verify RatesCurveEngine.fetch_rates and build_auto_curve work for USD, HKD, and CNH."""
    from src.analytics.engines.rates_curve_engine import RatesCurveEngine
    engine = RatesCurveEngine()
    if not engine.ql_available:
        pytest.skip("QuantLib not available")
    pillars, source = engine.fetch_rates(ccy)
    assert isinstance(pillars, dict) and len(pillars) >= 2
    assert source in ("bloomberg", "canonical_db", "static_fallback")
    for tenor in expected_tenors:
        assert tenor in pillars
        assert lo <= float(pillars[tenor]) <= hi

    res = engine.build_auto_curve(ccy, "Log-Linear (recommended)", "Bloomberg Live")
    assert res["success"] is True
    assert not res["df_curve"].empty
    assert res["fallback_msg"] is None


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
