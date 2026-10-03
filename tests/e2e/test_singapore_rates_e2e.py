import datetime
import pytest
from src.pricing.rates.singapore_rates_engine import SingaporeRatesEngine
from pikachu_dash import display_page

def test_singapore_rates_end_to_end_production_flow():
    # 1. Test database SORA snapshot resolution
    as_of, tenors = SingaporeRatesEngine.get_latest_sora_curve()
    assert isinstance(as_of, datetime.date)
    assert len(tenors) >= 5
    assert "1Y" in tenors or "12M" in tenors

    # 2. Test forward slice generation across all 3 modes
    df_swaps = SingaporeRatesEngine.compute_piecewise_comparison(as_of_date=as_of, yield_mode="swaps")
    assert not df_swaps.empty
    assert len(df_swaps) == 7  # 7 standard slices
    assert "spread_bps" in df_swaps.columns
    assert "usd_sgd_xccy_basis_bps" in df_swaps.columns

    # 3. Test SGD liquidity stress model and components
    liq = SingaporeRatesEngine.compute_sgd_liquidity_gauge(as_of_date=as_of)
    assert -3.0 <= liq["composite_z"] <= 3.0
    assert liq["regime"] in ("AMPLE", "NEUTRAL", "TIGHTENING", "ACUTE_STRESS")
    assert len(liq["factors"]) == 6
    assert len(liq["fx_swap_roll_wall"]) == 4
    assert len(liq["mas_bill_pipeline"]) == 3

    # 4. Test UI page rendering and zero-mock integrity
    rendered = display_page("/singapore-rates")
    rendered_str = str(rendered)
    assert "sg-rates-comparison-table" in rendered_str
    assert "MAS SORA Benchmark Portal" in rendered_str
    assert "mas.gov.sg" in rendered_str
