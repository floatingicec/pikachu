import pytest
import os
import json
from pathlib import Path

from src.data.basket_manager import (
    load_custom_baskets,
    save_custom_baskets,
    create_custom_basket,
    delete_custom_basket,
    lookup_constituent_forward_prices,
    compute_generic_basket_carry,
)


def test_custom_basket_crud(tmp_path):
    test_file = tmp_path / "custom_baskets.json"

    # 1. Load empty / defaults
    baskets = load_custom_baskets(filepath=test_file)
    assert "CFETS" in baskets
    assert "THB" in baskets

    # 2. Create custom basket
    res = create_custom_basket(
        basket_id="ASIA_CARRY_6M",
        name="Asian 6M Carry Basket",
        anchor_ccy="USD",
        weights={"THB": 0.4, "SGD": 0.3, "TWD": 0.3},
        base_value=100.0,
        filepath=test_file,
    )
    assert res is True

    loaded = load_custom_baskets(filepath=test_file)
    assert "ASIA_CARRY_6M" in loaded
    assert loaded["ASIA_CARRY_6M"]["weights"]["THB"] == 0.4

    # 3. Delete basket
    del_res = delete_custom_basket("ASIA_CARRY_6M", filepath=test_file)
    assert del_res is True
    reloaded = load_custom_baskets(filepath=test_file)
    assert "ASIA_CARRY_6M" not in reloaded


def test_constituent_forward_pricing_lookup():
    # Test looking up spot and 1M, 3M, 6M, 12M forward prices
    pairs = ["THB", "SGD", "EUR"]
    pricing = lookup_constituent_forward_prices(pairs, anchor="USD")
    assert isinstance(pricing, dict)
    for ccy in pairs:
        if ccy in pricing:
            info = pricing[ccy]
            assert "spot" in info
            assert "1M" in info
            assert "3M" in info
            assert "6M" in info
            assert "12M" in info


def test_generic_basket_carry_summary():
    weights = {"THB": 0.5, "SGD": 0.5}
    carry_info = compute_generic_basket_carry(weights=weights, anchor="USD")
    assert isinstance(carry_info, dict)
    assert "1M" in carry_info
    assert "3M" in carry_info
    assert "6M" in carry_info
    assert "12M" in carry_info


def test_forward_outright_pip_scaling_and_reanchoring(monkeypatch):
    """
    Regression test for Generic Basket & Forward Editor:
    1. Daily-prices market swap points must be scaled by currency-specific pip_scale
       (EUR/SGD: 10000, JPY/INR: 100, KRW/PHP: 1).
    2. Fallback fx_forwards rows with stale reference spots (e.g. USDTRY 8.6182 vs live 50.5407)
       must re-anchor proportionally to live spot and express 6M points in true market pips.
    3. Forward outright and 6M points in pips must satisfy:
       Outright(6M) == Spot + fwd_pts_6m / pip_scale(pair).
    """
    import math
    import pandas as pd
    from src.data import basket_manager
    from src.pricing.fx_forward_pricer import FXForwardPricer

    # Mock live spots (USD per CCY, matching CurrencyBasketEngine.fetch_spot_rates convention)
    mock_spot_df = pd.DataFrame(
        {
            "EUR": [1.0968],          # BASE_CCY -> EURUSD = 1.0968
            "JPY": [1.0 / 158.57],    # USDJPY = 158.57
            "KRW": [1.0 / 1341.85],   # USDKRW = 1341.85
            "THB": [1.0 / 33.92],     # USDTHB = 33.92
            "TRY": [1.0 / 50.5407],   # USDTRY = 50.5407
            "USD": [1.0],
        },
        index=pd.to_datetime(["2026-11-20"]),
    )

    # Mock live swap points from daily_prices (in Bloomberg market pips)
    mock_dp_pts = {
        "EUR": {"1M": 13.28, "3M": 43.24, "6M": 83.96, "12M": 168.38},
        "JPY": {"1M": -40.87, "3M": -118.63, "6M": -250.33, "12M": -485.84},
        "KRW": {"1M": -0.77, "3M": -2.63},  # Only 1M & 3M available in daily_prices
    }

    # Mock stale fx_forwards table (decimal fwd_points & stale anchor spots)
    mock_fx_fwds = {
        "EURUSD": {"6M": {"outright": 1.134544, "points": -0.002456}},
        "USDJPY": {"6M": {"outright": 162.4144, "points": -1.4156}},
        "USDKRW": {"6M": {"outright": 1562.7672, "points": 19.9962}},
        "USDTHB": {
            "1M": {"outright": 33.339637, "points": 0.040037},
            "3M": {"outright": 33.415221, "points": 0.115621},
            "6M": {"outright": 33.515402, "points": 0.215802},
            "12M": {"outright": 33.681155, "points": 0.381555},
        },
        "USDTRY": {
            "1M": {"outright": 8.756359, "points": 0.138159},
            "3M": {"outright": 9.017183, "points": 0.398983},
            "6M": {"outright": 9.362883, "points": 0.744683},
            "12M": {"outright": 9.934860, "points": 1.316660},
        },
    }

    monkeypatch.setattr(
        "src.analytics.engines.currency_basket_engine.CurrencyBasketEngine.fetch_spot_rates",
        classmethod(lambda cls, lookback_days=10, extra_currencies=None: mock_spot_df),
    )
    monkeypatch.setattr(basket_manager, "_fetch_daily_prices_fwd_points", lambda ccys: mock_dp_pts)
    monkeypatch.setattr(basket_manager, "_fetch_fx_forwards_table", lambda: mock_fx_fwds)

    res = lookup_constituent_forward_prices(["USD", "EUR", "JPY", "KRW", "THB", "TRY"])

    # EURUSD: pip_scale=10000 -> 1.0968 + 83.96/10000 = 1.1052, 6M pts = 83.96 pips (NOT 0!)
    assert res["EUR"]["spot"] == 1.0968
    assert math.isclose(res["EUR"]["6M"], 1.1052, abs_tol=1e-4)
    assert math.isclose(res["EUR"]["fwd_pts_6m"], 83.96, abs_tol=0.5)
    assert math.isclose(res["EUR"]["pip_value"], 0.0001)

    # USDJPY: pip_scale=100 -> 158.57 - 250.33/100 = 156.0667, 6M pts = -250.33 pips (NOT -1.42!)
    assert res["JPY"]["spot"] == 158.57
    assert math.isclose(res["JPY"]["6M"], 156.0667, abs_tol=1e-3)
    assert math.isclose(res["JPY"]["fwd_pts_6m"], -250.33, abs_tol=0.5)
    assert math.isclose(res["JPY"]["pip_value"], 0.01)

    # USDKRW: pip_scale=1.0 -> 1341.85 - 2.63 = 1339.22; must NOT mix stale +20 KRW 6M from fx_forwards
    assert res["KRW"]["spot"] == 1341.85
    assert math.isclose(res["KRW"]["3M"], 1339.22, abs_tol=1e-2)
    assert res["KRW"]["6M"] is None
    assert math.isclose(res["KRW"]["pip_value"], 1.0)

    # USDTHB: re-anchored from fx_forwards to live spot 33.92, pip_scale=100 (satang = 0.01)
    expected_thb_6m = 33.92 * (33.515402 / (33.515402 - 0.215802))
    assert math.isclose(res["THB"]["6M"], expected_thb_6m, abs_tol=1e-3)
    assert math.isclose(res["THB"]["fwd_pts_6m"], (expected_thb_6m - 33.92) * 100.0, abs_tol=0.5)
    assert math.isclose(res["THB"]["pip_value"], 0.01)

    # USDTRY: re-anchored from stale 8.6182 to live spot 50.5407 (must be ~54.91, NOT 9.36!)
    expected_try_6m = 50.5407 * (9.362883 / (9.362883 - 0.744683))
    assert res["TRY"]["6M"] > 50.0
    assert math.isclose(res["TRY"]["6M"], expected_try_6m, abs_tol=1e-2)
    assert math.isclose(
        FXForwardPricer.points_to_outright(res["TRY"]["spot"], res["TRY"]["fwd_pts_6m"], "USDTRY"),
        res["TRY"]["6M"],
        abs_tol=1e-3,
    )

    # USD: 1.0 across tenors, 0 pips
    assert res["USD"]["spot"] == 1.0
    assert res["USD"]["6M"] == 1.0
    assert res["USD"]["fwd_pts_6m"] == 0.0
