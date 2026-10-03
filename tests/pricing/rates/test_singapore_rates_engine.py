import datetime
import pytest
from src.pricing.rates.singapore_rates_engine import SingaporeRatesEngine

def test_quantlib_forward_slicing_precision():
    as_of = datetime.date(2026, 9, 27)
    tenors = {
        "1M": 1.475, "2M": 1.525, "3M": 1.575, "6M": 1.685,
        "1Y": 1.812, "2Y": 2.052, "3Y": 2.215, "5Y": 2.450
    }
    curve_handle = SingaporeRatesEngine.build_quantlib_curve(tenors, as_of)
    fwd_1y1y = SingaporeRatesEngine.compute_forward_slice(curve_handle.currentLink(), "1Y", "2Y", as_of)
    assert isinstance(fwd_1y1y, float)
    assert 0.015 < fwd_1y1y < 0.035

def test_forward_slice_invalid_tenors_raises():
    as_of = datetime.date(2026, 9, 27)
    tenors = {"1M": 1.5, "1Y": 2.0}
    curve_handle = SingaporeRatesEngine.build_quantlib_curve(tenors, as_of)
    with pytest.raises(ValueError, match="Start tenor must precede end tenor"):
        SingaporeRatesEngine.compute_forward_slice(curve_handle.currentLink(), "1Y", "1M", as_of)

def test_get_latest_sora_curve():
    as_of, tenors = SingaporeRatesEngine.get_latest_sora_curve()
    assert isinstance(as_of, datetime.date)
    assert isinstance(tenors, dict)
    assert len(tenors) > 0
    assert "1Y" in tenors or "12M" in tenors
