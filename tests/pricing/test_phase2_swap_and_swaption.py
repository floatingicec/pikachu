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
