from __future__ import annotations

import datetime as dt
import pytest
import QuantLib as ql

from src.analytics.engines.swap_pricing_engine import SwapPricingEngine, normalize_rate
from src.pricing.swap_pricer import SwapPricer
from src.pricing.valuation_result import ValuationStatus


def test_normalize_rate_explicit_units_without_020_heuristic():
    # Negative EUR/JPY/CHF rate & 15 bps rate & 25% EM rate must never be mangled
    assert normalize_rate(0.0015, "decimal") == pytest.approx(0.0015)
    assert normalize_rate(-0.005, "decimal") == pytest.approx(-0.005)
    assert normalize_rate(0.25, "decimal") == pytest.approx(0.25)
    assert normalize_rate(0.15, "pct") == pytest.approx(0.0015)
    assert normalize_rate(25.0, "pct") == pytest.approx(0.25)
    with pytest.raises(ValueError, match="rate_unit"):
        normalize_rate(0.04, "bps")


def test_swap_engine_handles_high_em_rate_and_low_jpy_rate_accurately():
    val_date = dt.date(2026, 6, 15)
    # 25% EM rate in decimal must NOT be divided by 100 into 0.25%
    eng_em = SwapPricingEngine()
    eng_em.add_data_dict(
        {
            "notional": 10_000_000.0,
            "fixed_rate": 0.25,
            "discount_rate": 0.25,
            "maturity_years": 2,
            "currency": "USD",
            "valuation_date": val_date,
            "rate_unit": "decimal",
        }
    )
    res_em = eng_em.price()
    assert res_em["fixed_rate"] == pytest.approx(0.25)
    assert res_em["par_rate"] == pytest.approx(0.25, abs=0.01)

    # 15 bps JPY rate in pct ("pct") must convert to 0.0015
    eng_jpy = SwapPricingEngine()
    eng_jpy.add_data_dict(
        {
            "notional": 100_000_000.0,
            "fixed_rate": 0.15,
            "discount_rate": 0.15,
            "maturity_years": 5,
            "currency": "JPY",
            "valuation_date": val_date,
            "rate_unit": "pct",
        }
    )
    res_jpy = eng_jpy.price()
    assert res_jpy["fixed_rate"] == pytest.approx(0.0015)
    assert res_jpy["par_rate"] == pytest.approx(0.0015, abs=0.0002)


def test_swap_pricer_preserves_quantlib_npv_and_convexity():
    val_date = dt.date(2026, 6, 15)
    pricer = SwapPricer()
    # 10Y Payer swap struck at 4.0%, shocked ±200 bps around 4.0%
    res_up = pricer.price_vanilla_swap(
        notional=10_000_000.0,
        fixed_rate=0.04,
        maturity_years=10,
        currency="USD",
        as_of_date=val_date,
        par_rate=0.06,
        payer=True,
    )
    res_dn = pricer.price_vanilla_swap(
        notional=10_000_000.0,
        fixed_rate=0.04,
        maturity_years=10,
        currency="USD",
        as_of_date=val_date,
        par_rate=0.02,
        payer=True,
    )
    # Receiver has positive convexity, Payer has negative convexity vs parallel rate move:
    # Linear overwrite made |NPV(+200bp)| == |NPV(-200bp)| via symmetric DV01(par);
    # True QuantLib NPV must match exact SwapPricingEngine NPV (no linear overwrite!).
    eng = SwapPricingEngine()
    eng.add_data_dict(
        {
            "notional": 10_000_000.0,
            "fixed_rate": 0.04,
            "discount_rate": 0.06,
            "maturity_years": 10,
            "currency": "USD",
            "valuation_date": val_date,
            "payer": True,
        }
    )
    ql_direct = eng.price()
    assert res_up["npv"] == pytest.approx(ql_direct["npv"], rel=1e-9)
    # Payer NPV(+200bp) < |Payer NPV(-200bp)| because discount factors shrink at higher rates
    assert res_up["npv"] > 0.0
    assert res_dn["npv"] < 0.0
    assert abs(res_dn["npv"]) > abs(res_up["npv"]) * 1.05


def test_swap_engine_computes_true_pillar_krd_not_equal_weights():
    val_date = dt.date(2026, 6, 15)
    par_curve = {
        "1Y": 0.038,
        "2Y": 0.039,
        "3Y": 0.040,
        "5Y": 0.041,
        "7Y": 0.042,
        "10Y": 0.043,
        "20Y": 0.044,
        "30Y": 0.045,
    }
    eng = SwapPricingEngine()
    eng.add_data_dict(
        {
            "notional": 10_000_000.0,
            "fixed_rate": 0.041,
            "discount_rate": 0.041,
            "maturity_years": 5,
            "currency": "USD",
            "valuation_date": val_date,
            "par_curve": par_curve,
            "payer": True,
        }
    )
    res = eng.price()
    krd = res["bucket_dv01"]
    total_krd = sum(krd.values())
    # 5Y pillar must dominate a 5Y par swap (>85% of total DV01), NEVER equal 25% across 1Y/2Y/3Y/5Y!
    assert krd["5Y"] / res["dv01"] > 0.85
    assert abs(krd["1Y"]) < res["dv01"] * 0.08
    assert abs(krd["10Y"]) < res["dv01"] * 0.01
    assert total_krd == pytest.approx(res["dv01"], rel=0.05)


def test_swap_pricer_result_fails_closed_when_market_rate_missing():
    class _EmptyMarket:
        def history(self, *args, **kwargs):
            raise RuntimeError("No market feed")

    class _EmptyDAO:
        market = _EmptyMarket()

    pricer = SwapPricer(data_access=_EmptyDAO())
    # Must NEVER silently return hardcoded 4.0% or -10.0 bps fallback
    with pytest.raises(LookupError, match="UNAVAILABLE"):
        pricer.get_par_rate(5, currency="USD", as_of_date=dt.date(2026, 6, 15))
    with pytest.raises(LookupError, match="UNAVAILABLE"):
        pricer.price_basis_swap(10_000_000.0, 5, "EFFR", "SOFR", currency="USD")

    vr = pricer.price_vanilla_swap_result(
        notional=10_000_000.0,
        fixed_rate=0.04,
        maturity_years=5,
        currency="USD",
        as_of_date=dt.date(2026, 6, 15),
    )
    assert vr.status == ValuationStatus.UNAVAILABLE
    assert vr.is_valid() is False

    # Valid explicit par_rate produces OK ValuationResult with base-currency conversion
    vr_ok = pricer.price_vanilla_swap_result(
        notional=100_000_000.0,
        fixed_rate=0.035,
        maturity_years=5,
        currency="HKD",
        as_of_date=dt.date(2026, 6, 15),
        par_rate=0.040,
        payer=True,
        base_currency="USD",
        fx_rate_to_base=1.0 / 7.80,
    )
    assert vr_ok.is_valid()
    assert vr_ok.currency == "HKD"
    assert vr_ok.present_value_base == pytest.approx(
        vr_ok.present_value / 7.80, rel=1e-12
    )

    vr_eur_base = pricer.price_vanilla_swap_result(
        notional=100_000_000.0,
        fixed_rate=0.035,
        maturity_years=5,
        currency="HKD",
        as_of_date=dt.date(2026, 6, 15),
        par_rate=0.040,
        payer=True,
        base_currency="EUR",
        fx_rate_to_base=1.0 / 8.50,
    )
    assert vr_eur_base.inputs_hash != vr_ok.inputs_hash


def test_eur_ibor_swap_krd_and_index_manager_isolation():
    val_date = dt.date(2026, 6, 15)
    im = ql.IndexManager.instance()
    idx_name = ql.Euribor6M().name()
    im.clearHistory(idx_name)
    sentinel_date = ql.Date(1, 6, 2026)
    im.addFixing(sentinel_date, 0.025) if hasattr(im, "addFixing") else ql.Euribor6M().addFixing(sentinel_date, 0.025, True)

    par_curve = {
        "1Y": 0.025,
        "2Y": 0.027,
        "3Y": 0.029,
        "5Y": 0.031,
        "7Y": 0.033,
        "10Y": 0.035,
        "20Y": 0.037,
        "30Y": 0.038,
    }
    eng = SwapPricingEngine()
    eng.add_data_dict(
        {
            "notional": 10_000_000.0,
            "fixed_rate": 0.031,
            "discount_rate": 0.031,
            "maturity_years": 5,
            "currency": "EUR",
            "valuation_date": val_date,
            "par_curve": par_curve,
            "payer": True,
        }
    )
    res = eng.price()
    krd = res["bucket_dv01"]
    assert krd["5Y"] / res["dv01"] > 0.85
    assert abs(krd["30Y"]) < res["dv01"] * 0.01
    assert sum(krd.values()) == pytest.approx(res["dv01"], rel=0.05)

    hist_after = im.getHistory(idx_name)
    assert list(hist_after.dates()) == [sentinel_date]
    assert list(hist_after.values()) == pytest.approx([0.025])
    im.clearHistory(idx_name)


def test_dual_curve_usd_ibor_swap_krd():
    val_date = dt.date(2026, 6, 15)
    eng = SwapPricingEngine()
    eng.add_data_dict(
        {
            "notional": 10_000_000.0,
            "fixed_rate": 0.045,
            "discount_rate": 0.040,
            "forecast_rate": 0.045,
            "maturity_years": 5,
            "currency": "USD",
            "swap_type": "ibor",
            "valuation_date": val_date,
            "payer": True,
        }
    )
    res = eng.price()
    assert res["is_dual_curve"] is True
    assert res["swap_type"] == "ibor"
    krd = res["bucket_dv01"]
    assert sum(krd.values()) == pytest.approx(res["dv01"], rel=0.08)
    assert krd["5Y"] / res["dv01"] > 0.80
    assert abs(krd["30Y"]) < res["dv01"] * 0.01


def test_swap_pricer_accepts_sparse_par_curve_without_par_rate():
    class _EmptyMarket:
        def history(self, *args, **kwargs):
            raise RuntimeError("No market feed")

    class _EmptyDAO:
        market = _EmptyMarket()

    pricer = SwapPricer(data_access=_EmptyDAO())
    res = pricer.price_vanilla_swap(
        notional=10_000_000.0,
        fixed_rate=0.041,
        maturity_years=5,
        currency="USD",
        as_of_date=dt.date(2026, 6, 15),
        par_curve={"2Y": 0.039, "10Y": 0.043},
        payer=True,
    )
    assert 0.039 < res["par_rate"] < 0.043
    assert res["dv01"] > 0.0


import pandas as pd
from src.analytics.engines.swaption_pricing_engine import SwaptionPricingEngine
from src.pricing import swaption_pricer as swaption_mod
from src.pricing.swaption_pricer import SwaptionPricer


def test_swaption_engine_vega_is_strictly_per_1bp_normal_vol():
    val_date = dt.date(2026, 6, 15)
    base_inputs = {
        "notional": 10_000_000.0,
        "strike": 0.04,
        "fwd_rate": 0.04,
        "expiry_years": 1.0,
        "tenor_years": 5.0,
        "vol_bps": 80.0,
        "payer": True,
        "currency": "USD",
        "valuation_date": val_date,
    }
    eng0 = SwaptionPricingEngine()
    eng0.add_data_dict(base_inputs)
    r0 = eng0.price()

    eng_up = SwaptionPricingEngine()
    eng_up.add_data_dict({**base_inputs, "vol_bps": 81.0})
    r_up = eng_up.price()

    eng_dn = SwaptionPricingEngine()
    eng_dn.add_data_dict({**base_inputs, "vol_bps": 79.0})
    r_dn = eng_dn.price()

    fd_vega_per_1bp = (r_up["premium"] - r_dn["premium"]) / 2.0
    assert r0["vega_unit"] == "per_1bp_normal_vol"
    # Eliminates the 10,000x mismatch: analytical vega must match ±1 bp central FD within 0.5%
    assert r0["vega"] == pytest.approx(fd_vega_per_1bp, rel=0.005)


def test_swaption_engine_supports_multi_currency_and_explicit_rate_unit():
    val_date = dt.date(2026, 6, 15)
    for ccy, rate_dec in [("EUR", 0.025), ("GBP", 0.042), ("JPY", 0.0015)]:
        eng = SwaptionPricingEngine()
        eng.add_data_dict(
            {
                "notional": 10_000_000.0,
                "strike": rate_dec,
                "fwd_rate": rate_dec,
                "expiry_years": 1.0,
                "tenor_years": 5.0,
                "vol_bps": 50.0,
                "payer": False,
                "currency": ccy,
                "valuation_date": val_date,
                "rate_unit": "decimal",
            }
        )
        res = eng.price()
        assert res["premium"] > 0.0
        assert res["vega"] > 0.0
        assert res["currency"] == ccy


def test_swaption_pricer_delegates_to_quantlib_uses_smile_and_has_no_default_grid():
    assert not hasattr(swaption_mod, "DEFAULT_SWAPTION_VOL_GRID")
    cube = pd.DataFrame(
        [
            {"Expiry": "1Y", "Tenor": "5Y", "NormalVol_bps": 80.0, "RR_25_bps": -6.0, "BF_25_bps": 5.0},
            {"Expiry": "2Y", "Tenor": "5Y", "NormalVol_bps": 84.0, "RR_25_bps": -6.0, "BF_25_bps": 5.0},
            {"Expiry": "1Y", "Tenor": "10Y", "NormalVol_bps": 78.0, "RR_25_bps": -4.0, "BF_25_bps": 4.0},
            {"Expiry": "2Y", "Tenor": "10Y", "NormalVol_bps": 82.0, "RR_25_bps": -4.0, "BF_25_bps": 4.0},
        ]
    )
    pricer = SwaptionPricer(vol_data=cube)
    val_date = dt.date(2026, 6, 15)

    atm = pricer.price_swaption(
        notional=10_000_000.0,
        strike=0.04,
        fwd_rate=0.04,
        expiry_years=1.0,
        tenor_years=5.0,
        payer=True,
        valuation_date=val_date,
    )
    # Direct QuantLib engine parity
    eng = SwaptionPricingEngine()
    eng.add_data_dict(
        {
            "notional": 10_000_000.0,
            "strike": 0.04,
            "fwd_rate": 0.04,
            "expiry_years": 1.0,
            "tenor_years": 5.0,
            "vol_bps": 80.0,
            "payer": True,
            "currency": "USD",
            "valuation_date": val_date,
        }
    )
    ql_direct = eng.price()
    assert atm["premium"] == pytest.approx(ql_direct["premium"], rel=1e-9)
    assert atm["vega"] == pytest.approx(ql_direct["vega"], rel=1e-9)

    # Smile: negative RR_25_bps means low-strike receiver vol > high-strike payer vol,
    # and positive BF_25_bps raises both wings above ATM 80 bps
    v_low = pricer.get_vol(1.0, 5.0, strike=0.0346, fwd_rate=0.04, expiry_years=1.0)
    v_high = pricer.get_vol(1.0, 5.0, strike=0.0454, fwd_rate=0.04, expiry_years=1.0)
    assert v_low > 80.0
    assert v_low > v_high
    assert (v_high - v_low) == pytest.approx(-6.0, abs=0.5)

    # Missing vol fails closed as ValuationStatus.UNAVAILABLE
    empty_pricer = SwaptionPricer(vol_data=pd.DataFrame())
    vr = empty_pricer.price_swaption_result(
        notional=10_000_000.0, strike=0.04, fwd_rate=0.04, expiry_years=1.0, tenor_years=5.0
    )
    assert vr.status == ValuationStatus.UNAVAILABLE
    assert vr.is_valid() is False


def test_swaption_pricer_bilinear_handles_all_nan_and_boundary_nan_smile_cols():
    all_nan_cube = pd.DataFrame(
        [
            {"Expiry": "1Y", "Tenor": "5Y", "NormalVol_bps": 80.0, "RR_25_bps": float("nan"), "BF_25_bps": None},
            {"Expiry": "2Y", "Tenor": "5Y", "NormalVol_bps": 84.0, "RR_25_bps": float("nan"), "BF_25_bps": None},
            {"Expiry": "1Y", "Tenor": "10Y", "NormalVol_bps": 78.0, "RR_25_bps": float("nan"), "BF_25_bps": None},
            {"Expiry": "2Y", "Tenor": "10Y", "NormalVol_bps": 82.0, "RR_25_bps": float("nan"), "BF_25_bps": None},
        ]
    )
    pricer_all_nan = SwaptionPricer(vol_data=all_nan_cube)
    vol_all_nan = pricer_all_nan.get_vol(1.5, 7.5, strike=0.045, fwd_rate=0.04, expiry_years=1.5)
    assert vol_all_nan == pytest.approx(81.0, abs=1e-9)

    priced = pricer_all_nan.price_swaption(
        notional=10_000_000.0,
        strike=0.045,
        fwd_rate=0.04,
        expiry_years=1.5,
        tenor_years=7.5,
        payer=True,
        valuation_date=dt.date(2026, 6, 15),
    )
    assert priced["status"] == "OK"
    assert priced["vol_bps"] == pytest.approx(81.0, abs=1e-9)
    assert priced["premium"] > 0.0

    # Boundary-NaN smile columns (entire 2Y boundary row is NaN for smile cols)
    boundary_nan_cube = pd.DataFrame(
        [
            {"Expiry": "1Y", "Tenor": "5Y", "NormalVol_bps": 80.0, "RR_25_bps": -6.0, "BF_25_bps": 5.0},
            {"Expiry": "2Y", "Tenor": "5Y", "NormalVol_bps": 84.0, "RR_25_bps": float("nan"), "BF_25_bps": float("nan")},
            {"Expiry": "1Y", "Tenor": "10Y", "NormalVol_bps": 78.0, "RR_25_bps": -4.0, "BF_25_bps": 4.0},
            {"Expiry": "2Y", "Tenor": "10Y", "NormalVol_bps": 82.0, "RR_25_bps": float("nan"), "BF_25_bps": float("nan")},
        ]
    )
    pricer_bnd_nan = SwaptionPricer(vol_data=boundary_nan_cube)
    vol_bnd_nan = pricer_bnd_nan.get_vol(1.5, 7.5, strike=0.045, fwd_rate=0.04, expiry_years=1.5)
    assert vol_bnd_nan == pytest.approx(81.0, abs=1e-9)


def test_swaption_engine_calibrates_flat_curve_atm_parity_and_validates_handles():
    val_date = dt.date(2026, 6, 15)
    for ccy, fwd in [("USD", 0.04), ("EUR", 0.025), ("GBP", 0.042), ("JPY", 0.0015)]:
        base = {
            "notional": 10_000_000.0,
            "strike": fwd,
            "fwd_rate": fwd,
            "expiry_years": 1.0,
            "tenor_years": 5.0,
            "vol_bps": 85.0,
            "currency": ccy,
            "valuation_date": val_date,
        }
        ep = SwaptionPricingEngine()
        ep.add_data_dict({**base, "payer": True})
        rp = ep.price()

        er = SwaptionPricingEngine()
        er.add_data_dict({**base, "payer": False})
        rr = er.price()

        assert rp["premium"] == pytest.approx(rr["premium"], rel=1e-9)

    for bad_key in ("discount_curve_handle", "forecast_curve_handle"):
        bad_eng = SwaptionPricingEngine()
        bad_eng.add_data_dict(
            {
                "notional": 10_000_000.0,
                "strike": 0.04,
                "fwd_rate": 0.04,
                "expiry_years": 1.0,
                "tenor_years": 5.0,
                "vol_bps": 85.0,
                "currency": "USD",
                "valuation_date": val_date,
                bad_key: "not_a_ql_handle",
            }
        )
        with pytest.raises(TypeError, match="YieldTermStructureHandle"):
            bad_eng.price()


def test_swaption_pricing_valuation_result():
    pricer = SwaptionPricer(vol_data=pd.DataFrame())
    result = pricer.price_swaption(
        strike=0.03,
        expiry_years=1.0,
        tenor_years=5.0,
        payer=True,
        vol_bps=None,
    )
    assert "status" in result
    assert result["status"] == "UNAVAILABLE"

    vr = pricer.price_swaption_result(
        strike=0.03,
        expiry_years=1.0,
        tenor_years=5.0,
        payer=True,
        vol_bps=None,
    )
    assert vr.status == ValuationStatus.UNAVAILABLE
    assert vr.is_valid() is False
