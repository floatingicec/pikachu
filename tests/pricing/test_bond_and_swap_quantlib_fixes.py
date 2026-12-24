"""TDD tests for Item 1.1: BondPricingEngine negative-time guard, SwapPricingEngine EUR fixing on weekends,
QuantLib evaluationDate camelCase enforcement, and /bond-issuance DV01 FX-normalized overhang."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import QuantLib as ql
import pytest

from src.analytics.engines.bond_pricing_engine import BondPricingEngine
from src.analytics.engines.swap_pricing_engine import SwapPricingEngine
from src.pricing.swap_pricer import SwapPricer


def test_bond_pricing_engine_succeeds_after_historical_evaluation_date_pollution() -> None:
    """
    Reproduces dash_err.log:
    '[BondPricingEngine] Pricing failed: negative time (-0.00273973) given'
    when another engine previously set ql.Settings.instance().evaluationDate to an earlier date.
    """
    ql.Settings.instance().evaluationDate = ql.Date(24, 7, 2026)

    eng = BondPricingEngine()
    eng.add_data("face_value", 100.0)
    eng.add_data("coupon_rate", 0.035)
    eng.add_data("yield_to_maturity", 0.04)
    eng.add_data("coupon_frequency", "semiannual")
    eng.add_data("issue_date", "2021-11-22")
    eng.add_data("maturity_date", "2031-11-20")
    eng.add_data("settlement_date", "2026-11-21")

    res = eng.price()
    assert res["success"] is True, f"BondPricingEngine failed: {res.get('msg')}"
    assert 95.0 < res["clean_price"] < 99.0
    assert res["dirty_price"] >= res["clean_price"]
    assert 0.0 <= res["accrued_interest"] < 1.75
    assert 4.0 < res["risk_metrics"]["macaulay_duration"] < 5.0


def test_swap_pricer_eur_succeeds_via_quantlib_on_weekday_and_weekend() -> None:
    """
    Reproduces dash_err.log:
    'QuantLib swap pricing failed, using analytical fallback: 2nd leg: Missing Euribor6M Actual/360 fixing for November 20th, 2026'
    """
    pricer = SwapPricer()
    for val_d in (dt.date(2026, 11, 20), dt.date(2026, 11, 21), dt.date(2026, 11, 22)):
        res = pricer.price_vanilla_swap(
            notional=10_000_000.0,
            fixed_rate=0.03,
            maturity_years=5,
            currency="EUR",
            as_of_date=val_d,
            par_rate=0.028,
            payer=True,
        )
        assert res.get("engine") == "QuantLib.DiscountingSwapEngine", (
            f"SwapPricer EUR fell back to analytical on {val_d}: {res}"
        )
        assert res["dv01"] > 4000.0


def test_no_snake_case_ql_settings_evaluation_date_in_src() -> None:
    """Ensure no production file uses bogus snake_case ql.Settings.instance().evaluation_date."""
    offenders = []
    for path in Path("src").rglob("*.py"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "Settings.instance().evaluation_date" in text:
            offenders.append(str(path))
    assert offenders == [], f"Found bogus snake_case Settings.instance().evaluation_date in: {offenders}"


def test_bond_issuance_tab_calculator_and_fx_converted_dv01_overhang() -> None:
    from src.dash_app.tabs.bond_issuance_tab import calculate_bond_price, fetch_calendar

    out = calculate_bond_price(
        n_clicks=1,
        face=100.0,
        coupon=3.5,
        ytm=4.0,
        freq="semiannual",
        issue="2021-11-22",
        maturity="2031-11-20",
        settle="2026-11-21",
    )
    out_str = str(out)
    assert "0.0000" not in out_str, f"Calculator collapsed to 0.0000: {out_str}"
    assert "97.7" in out_str

    cal_div = fetch_calendar(1)
    cal_str = str(cal_div)
    # 27,000M JPY 10Y JGB DV01 in USD is ~$0.14M, never $26.3M!
    assert "$26.3M" not in cal_str
    # 2,500M KRW 10Y KTB DV01 in USD is ~$0.0015M, never $2.4M!
    assert "$2.4M" not in cal_str
