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

def test_compute_piecewise_comparison_swaps():
    df = SingaporeRatesEngine.compute_piecewise_comparison(as_of_date=datetime.date(2026, 9, 27), yield_mode="swaps")
    assert not df.empty
    assert "slice_label" in df.columns
    assert "sora_yield_pct" in df.columns
    assert "basket_yield_pct" in df.columns
    assert "spread_bps" in df.columns
    assert "usd_sgd_xccy_basis_bps" in df.columns
    assert "1y1y" in df["slice_label"].values
    assert "3m3m" in df["slice_label"].values

def test_weights_auto_normalization_on_missing_partners():
    w = {"USD": 0.5, "EUR": 0.25}
    df = SingaporeRatesEngine.compute_piecewise_comparison(as_of_date=datetime.date(2026, 9, 27), yield_mode="swaps", custom_weights=w)
    assert not df.empty

def test_compute_sgd_liquidity_gauge():
    res = SingaporeRatesEngine.compute_sgd_liquidity_gauge(as_of_date=datetime.date(2026, 9, 27))
    assert "composite_z" in res
    assert "regime" in res
    assert "badge_color" in res
    assert "factors" in res
    assert "delta_1d" in res
    assert "fx_swap_roll_wall" in res
    assert "mas_bill_pipeline" in res
    assert len(res["factors"]) >= 4

def test_compute_sora_compounded_rates():
    as_of = datetime.date(2026, 9, 27)
    df_comp = SingaporeRatesEngine.compute_sora_compounded_rates(as_of_date=as_of)
    assert not df_comp.empty
    assert "duration_days" in df_comp.columns
    assert "duration_label" in df_comp.columns
    assert "compounded_rate_pct" in df_comp.columns
    # Check durations e.g. 7D, 14D, 30D (1M), 90D (3M), 180D (6M), 365D (1Y)
    durations = df_comp["duration_days"].tolist()
    assert 30 in durations or 90 in durations
    assert all(df_comp["compounded_rate_pct"] > 0)



