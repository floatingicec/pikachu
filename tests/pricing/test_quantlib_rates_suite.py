import pytest
import datetime as dt
import numpy as np

def test_swap_pricing_engine_direct():
    from src.analytics.engines.swap_pricing_engine import SwapPricingEngine
    engine = SwapPricingEngine()
    engine.add_data("notional", 10_000_000.0)
    engine.add_data("fixed_rate", 0.035)
    engine.add_data("discount_rate", 0.035)
    engine.add_data("maturity_years", 5)
    engine.add_data("currency", "USD")
    res = engine.price()
    assert res["status"] == "Live"
    assert res["engine"] == "QuantLib.DiscountingSwapEngine"
    assert "dv01" in res and res["dv01"] > 0
    assert "bucket_dv01" in res
    assert "5Y" in res["bucket_dv01"]
    assert np.isclose(res["par_rate"], 0.035, atol=0.005)

def test_swap_pricer_integration():
    from src.pricing.swap_pricer import SwapPricer
    pricer = SwapPricer()
    res = pricer.price_vanilla_swap(
        notional=10_000_000.0,
        fixed_rate=0.035,
        maturity_years=5,
        currency="USD",
        par_rate=0.035,
    )
    assert res["status"] == "Live"
    assert res["engine"] == "QuantLib.DiscountingSwapEngine"
    assert res["dv01"] > 0
    assert "bucket_dv01" in res

def test_swaption_pricing_engine_direct():
    from src.analytics.engines.swaption_pricing_engine import SwaptionPricingEngine
    engine = SwaptionPricingEngine()
    engine.add_data("notional", 10_000_000.0)
    engine.add_data("strike", 0.035)
    engine.add_data("fwd_rate", 0.035)
    engine.add_data("expiry_years", 1.0)
    engine.add_data("tenor_years", 5.0)
    engine.add_data("vol_bps", 75.0)
    engine.add_data("payer", True)
    res = engine.price()
    assert res["status"] == "Live"
    assert res["engine"] == "QuantLib.BachelierSwaptionEngine"
    assert res["premium"] > 0
    assert res["vega"] > 0
    assert res["annuity"] > 0

def test_swaption_pricer_integration():
    import pandas as pd
    from src.pricing.swaption_pricer import SwaptionPricer
    pricer = SwaptionPricer(vol_data=pd.DataFrame())
    res = pricer.price_swaption(
        notional=10_000_000.0,
        strike=0.035,
        fwd_rate=0.035,
        expiry_years=1.0,
        tenor_years=5.0,
        payer=True,
        vol_bps=75.0,
    )
    assert res["engine"] == "QuantLib.BachelierSwaptionEngine"
    assert res["premium"] > 0
    assert res["vega"] > 0

def test_bond_rv_z_spread_quantlib():
    from src.pricing.bond_rv import BondRVEngine
    engine = BondRVEngine()
    cashflows = [2.5, 2.5, 2.5, 2.5, 102.5]
    times = [0.5, 1.0, 1.5, 2.0, 2.5]
    zero_rates = [0.03, 0.031, 0.032, 0.033, 0.034]
    price = 100.0
    z_spread = engine.compute_z_spread(price, cashflows, times, zero_rates)
    assert isinstance(z_spread, float)
    assert not np.isnan(z_spread)
