"""Comprehensive unit and live-DAO tests for the 3-Layer Quant Pricing Architecture."""

from __future__ import annotations

import datetime as dt
import json
import math

import numpy as np
import pytest

from src.data.access.types import DataStatus
from src.pricing import (
    FXForwardPricer,
    MarketEnvironment,
    PricerProtocol,
    ValuationResult,
    compute_book_scenario_pnl,
    compute_greek_pnl_attribution,
    default_pricer_registry,
    fx_value_dates,
    price_book,
    price_instrument,
    validate_vol_surface_arbitrage,
)
from src.pricing.commodities import CommoditiesPricerAdapter
from src.pricing.common.contracts import (
    CommodityFutureInstrument,
    CommodityOptionInstrument,
    FxBarrierInstrument,
    FxDigitalInstrument,
    FxDualDigitalInstrument,
    FxTouchInstrument,
    FxVanillaInstrument,
    InterestRateSwapInstrument,
)
from src.pricing.fx import FxPricerAdapter
from src.pricing.fx_sabr_slv_pricer import calibrate_fx_sabr_smile
from src.pricing.rates import RatesPricerAdapter


def _sample_env() -> MarketEnvironment:
    """Deterministic cross-asset MarketEnvironment for exact mathematical unit tests."""
    return MarketEnvironment(
        as_of_date=dt.date(2026, 12, 18),
        curves={
            "USD_SOFR_OIS": {"1M": 4.25, "3M": 4.20, "6M": 4.10, "1Y": 4.00, "5Y": 3.95, "10Y": 4.05},
            "EUR-OIS": {"1M": 2.80, "3M": 2.75, "6M": 2.65, "1Y": 2.55, "5Y": 2.60},
            "JPY-OIS": {"1M": 0.45, "3M": 0.50, "6M": 0.55, "1Y": 0.65, "5Y": 0.90},
            "SGD-OIS": {"1M": 1.75, "3M": 1.78, "6M": 1.82, "1Y": 1.90, "5Y": 2.25},
        },
        fx_spots={
            "EURUSD": 1.0850,
            "USDJPY": 153.50,
            "USDSGD": 1.3030,
        },
        fx_smiles={
            ("EURUSD", 3): {"atm": 0.075, "rr25": -0.004, "bf25": 0.0025, "rr10": -0.008, "bf10": 0.0075},
            ("USDJPY", 3): {"atm": 0.105, "rr25": -0.012, "bf25": 0.0040, "rr10": -0.022, "bf10": 0.0120},
        },
        fx_correlations={
            ("EURUSD", "USDJPY"): -0.45,
        },
        commodity_curves={
            "GC": [(0, 2650.0), (1, 2675.0)],
            "CL": [(0, 71.50), (1, 71.10)],
        },
        commodity_vols={
            "GC": 0.16,
            "CL": 0.32,
        },
    )


def test_joint_calendar_fx_value_dates_conventions() -> None:
    d_eur = fx_value_dates("EURUSD", 3, dt.date(2026, 12, 18))
    d_cad = fx_value_dates("USDCAD", 3, dt.date(2026, 12, 18))
    assert d_eur["spot_lag"] == 2
    assert d_cad["spot_lag"] == 1
    assert d_cad["spot_date"] < d_eur["spot_date"]
    assert d_eur["expiry_date"] < d_eur["delivery_date"]
    assert 0.20 < float(d_eur["tau_exp"]) < 0.30
    assert "Joint(EUR,USD)" in str(d_eur["calendar_name"])


def test_vol_surface_no_arbitrage_detects_clean_and_broken_surfaces() -> None:
    sm_3m = calibrate_fx_sabr_smile("EURUSD", 1.085, 0.25, 0.042, 0.027, 0.075, -0.004, 0.0025, -0.008, 0.0075)
    sm_6m = calibrate_fx_sabr_smile("EURUSD", 1.085, 0.50, 0.041, 0.026, 0.080, -0.005, 0.0028, -0.009, 0.0082)

    clean_report = validate_vol_surface_arbitrage([
        (sm_3m.tau, sm_3m.forward, lambda ks: np.array([sm_3m.vol(float(k)) for k in ks])),
        (sm_6m.tau, sm_6m.forward, lambda ks: np.array([sm_6m.vol(float(k)) for k in ks])),
    ])
    assert clean_report.is_arbitrage_free is True
    assert clean_report.butterfly_ok is True
    assert clean_report.calendar_ok is True
    assert clean_report.status == DataStatus.VALID

    # Deliberate calendar arbitrage: longer maturity has LOWER total variance
    cal_arb_report = validate_vol_surface_arbitrage([
        (0.25, 1.085, lambda ks: np.full_like(ks, 0.15, dtype=float)),
        (0.50, 1.085, lambda ks: np.full_like(ks, 0.08, dtype=float)),
    ])
    assert cal_arb_report.calendar_ok is False
    assert cal_arb_report.is_arbitrage_free is False
    assert cal_arb_report.status == DataStatus.DEGRADED
    assert len(cal_arb_report.calendar_violations) > 0


def test_market_environment_bump_is_immutable() -> None:
    env = _sample_env()
    shocked = env.bump(
        rates_bp={"USD": +50.0},
        fx_pct={"USDJPY": +0.02},
        vol_pts={"EURUSD": +1.5},
        corr_shift=+0.10,
        commodity_pct={"GC": +0.05},
        dt_days=5,
    )
    # Original untouched
    assert env.as_of_date == dt.date(2026, 12, 18)
    assert env.get_fx_spot("USDJPY") == pytest.approx(153.50)
    assert env.get_rate("USD", 5.0) == pytest.approx(0.0395)
    assert env.get_commodity_price("GC", 0) == pytest.approx(2650.0)

    # Shocked reflects exact shifts
    assert shocked.as_of_date == dt.date(2026, 12, 23)
    assert shocked.get_fx_spot("USDJPY") == pytest.approx(153.50 * 1.02)
    assert shocked.get_rate("USD", 5.0) == pytest.approx(0.0445)
    assert shocked.get_fx_smile("EURUSD", 3)["atm"] == pytest.approx(0.090)
    assert shocked.get_fx_correlation("EURUSD", "USDJPY") == pytest.approx(-0.35)
    assert shocked.get_commodity_price("GC", 0) == pytest.approx(2650.0 * 1.05)


def test_layer2_adapters_implement_protocol_and_price_full_cross_asset_book() -> None:
    assert isinstance(RatesPricerAdapter(), PricerProtocol)
    assert isinstance(FxPricerAdapter(), PricerProtocol)
    assert isinstance(CommoditiesPricerAdapter(), PricerProtocol)

    env = _sample_env()
    book = [
        InterestRateSwapInstrument("SORA_5Y_PAY", currency="SGD", maturity_years=5, fixed_rate=0.0225, notional=10_000_000.0, payer=True),
        FxVanillaInstrument("EURUSD_3M_C", pair="EURUSD", strike=1.0950, tenor_months=3, is_call=True, notional=1_000_000.0),
        FxDigitalInstrument("EURUSD_3M_DIG", pair="EURUSD", strike=1.1050, tenor_months=3, is_call=True, notional=500_000.0, payout_ccy="quote"),
        FxBarrierInstrument("EURUSD_3M_ERKO", pair="EURUSD", strike=1.0900, barrier=1.1350, tenor_months=3, is_call=True, monitoring="european", notional=1_000_000.0),
        FxBarrierInstrument("USDJPY_3M_RKO", pair="USDJPY", strike=155.0, barrier=163.0, tenor_months=3, is_call=True, monitoring="continuous", notional=1_000_000.0),
        FxTouchInstrument("EURUSD_3M_OT", pair="EURUSD", barrier=1.1300, tenor_months=3, touch_type="one_touch", payout_ccy="base", notional=500_000.0),
        FxDualDigitalInstrument("EUR_JPY_DD", pair1="EURUSD", pair2="USDJPY", strike1=1.1000, strike2=150.0, is_call1=True, is_call2=False, tenor_months=3, notional=1_000_000.0),
        CommodityFutureInstrument("GC_FUT", symbol="GC", contract_index=0, quantity=5.0, contract_multiplier=100.0, entry_price=2600.0),
        CommodityOptionInstrument("GC_CALL", symbol="GC", strike=2700.0, tenor_years=0.25, is_call=True, quantity=10.0, contract_multiplier=100.0),
    ]

    results = price_book(book, env)
    assert len(results) == len(book)
    for r in results:
        assert isinstance(r, ValuationResult)
        assert r.is_valid, f"{r.instrument_id} failed: {r.diagnostics}"
        # Strict JSON serialization
        json.dumps(r.to_json_dict(), allow_nan=False)

    # Verify sign/magnitude sanity
    by_id = {r.instrument_id: r for r in results}
    assert by_id["SORA_5Y_PAY"].greeks["dv01"] > 0.0  # Payer swap gains when rates rise
    assert by_id["GC_FUT"].pv_usd == pytest.approx((2650.0 - 2600.0) * 5.0 * 100.0)
    assert by_id["EURUSD_3M_ERKO"].pv_usd < by_id["EURUSD_3M_C"].pv_usd * 2.0
    assert by_id["EUR_JPY_DD"].greeks["cega"] < 0.0  # EUR call + JPY put benefits from negative rho

    # Fail-closed check when market data is missing
    missing_trade = FxVanillaInstrument("NO_DATA", pair="AUDNZD", strike=1.10, tenor_months=3)
    res_miss = price_instrument(missing_trade, env)
    assert res_miss.status == DataStatus.UNAVAILABLE
    json.dumps(res_miss.to_json_dict(), allow_nan=False)


def test_second_order_greek_pnl_attribution_accuracy() -> None:
    env0 = _sample_env()
    # 1) Black-76 Commodity Option under simultaneous spot (+1.5%) + vol (+1.0v) shock
    opt = CommodityOptionInstrument("GC_CALL", symbol="GC", strike=2680.0, tenor_years=0.25, is_call=True, quantity=10.0, contract_multiplier=100.0)
    d_f = 2650.0 * 0.015
    d_v = 0.01
    env1 = env0.bump(commodity_pct={"GC": +0.015}, commodity_vol_pts={"GC": +1.0})
    v0 = price_instrument(opt, env0)
    v1 = price_instrument(opt, env1)
    attr = compute_greek_pnl_attribution(v0, v1, d_spot=d_f, d_vol=d_v)
    assert attr.explain_ratio is not None
    assert 0.96 <= attr.explain_ratio <= 1.04

    # 2) FX Vanilla under simultaneous spot (+0.8%) + vol (+0.8v) + 1-day roll
    fx_opt = FxVanillaInstrument("EURUSD_C", pair="EURUSD", strike=1.0900, tenor_months=3, is_call=True, notional=1_000_000.0)
    d_s = 1.0850 * 0.008
    env1_fx = env0.bump(fx_pct={"EURUSD": +0.008}, vol_pts={"EURUSD": +0.8}, dt_days=1)
    fv0 = price_instrument(fx_opt, env0)
    fv1 = price_instrument(fx_opt, env1_fx)
    f_attr = compute_greek_pnl_attribution(fv0, fv1, d_spot=d_s, d_vol=0.008, dt_years=1.0 / 365.0)
    assert f_attr.explain_ratio is not None
    assert 0.90 <= f_attr.explain_ratio <= 1.10


def test_live_dao_cross_asset_book_scenario_matrix() -> None:
    env_live = MarketEnvironment.from_dao(
        pairs=("EURUSD", "USDJPY", "USDSGD"),
        tenor_months=(3,),
        curve_keys=("USD_SOFR_OIS", "SGD-OIS", "EUR-OIS", "JPY-OIS"),
        commodities=("GC",),
    )
    eur_spot = env_live.get_fx_spot("EURUSD")
    jpy_spot = env_live.get_fx_spot("USDJPY")
    assert eur_spot is not None and eur_spot > 0
    assert jpy_spot is not None and jpy_spot > 0

    sgd_5y_r = env_live.get_rate("SGD", 5.0)
    assert sgd_5y_r is not None
    book = [
        InterestRateSwapInstrument("SGD_5Y_PAY", currency="SGD", maturity_years=5, fixed_rate=sgd_5y_r, notional=10_000_000.0, payer=True),
        FxBarrierInstrument("EURUSD_3M_ERKO", pair="EURUSD", strike=round(eur_spot * 1.01, 4), barrier=round(eur_spot * 1.05, 4), tenor_months=3, is_call=True, monitoring="european", notional=1_000_000.0),
        FxDualDigitalInstrument("EUR_JPY_DD", pair1="EURUSD", pair2="USDJPY", strike1=round(eur_spot * 1.01, 4), strike2=round(jpy_spot * 0.99, 2), is_call1=True, is_call2=False, tenor_months=3, notional=1_000_000.0),
    ]
    gc_px = env_live.get_commodity_price("GC", 0)
    if gc_px is not None and env_live.get_commodity_vol("GC") is not None:
        book.append(CommodityOptionInstrument("GC_3M_C", symbol="GC", strike=round(gc_px * 1.02, 1), tenor_years=0.25, is_call=True, quantity=5.0, contract_multiplier=100.0))

    scenarios = {
        "hawkish_usd": {"rates_bp": {"USD": +50.0, "SGD": +25.0}, "fx_pct": {"EURUSD": -0.02, "USDJPY": +0.02}},
        "risk_off_vol": {"fx_pct": {"USDJPY": -0.03}, "vol_pts": {"ALL": +2.0}, "commodity_pct": {"GC": +0.04}},
    }
    df = compute_book_scenario_pnl(book, env_live, scenarios)
    assert not df.empty
    assert df.iloc[-1]["instrument_id"] == "TOTAL"
    for col in ("base_pv_usd", "hawkish_usd_pnl_usd", "risk_off_vol_pnl_usd"):
        assert math.isfinite(float(df.iloc[-1][col]))


def test_lazy_domain_package_imports_zero_breakage() -> None:
    from src.pricing import commodities, fx, rates, vol

    assert FXForwardPricer is not None
    assert callable(fx.sabr_slv.calibrate_fx_sabr_smile)
    assert hasattr(rates.SingaporeRatesEngine, "compute_piecewise_comparison")
    assert hasattr(commodities.futures_curve, "FuturesCurvePricer")
    assert hasattr(vol.variance_swap, "__name__")
    reg = default_pricer_registry()
    assert {"irs", "fx_vanilla", "fx_digital", "fx_barrier", "fx_touch", "fx_dual_digital", "commodity_future", "commodity_option"}.issubset(set(reg.supported_kinds()))


def test_fxvol_surface_noarb_strip_and_cross_asset_book_lab_ui() -> None:
    from src.dash_app.components.cross_asset_book_lab import update_cross_asset_book_lab
    from src.dash_app.tabs import fxvol_tab

    strip = fxvol_tab._build_surface_noarb_strip("EURUSD")
    strip_str = str(strip)
    assert "Butterfly No-Arb" in strip_str
    assert "Calendar No-Arb" in strip_str
    assert "Joint(EUR,USD)" in strip_str

    kpis, rows, fig_scen, fig_greek = update_cross_asset_book_lab(
        "three-layer-book", 1, 50.0, 25.0, -2.0, 2.0, 1.5, 0.10, 3.0
    )
    assert kpis is not None
    assert len(rows) >= 4
    assert rows[-1]["instrument_id"] == "TOTAL"
    json.dumps(rows, allow_nan=False)
    json.dumps(fig_scen.to_plotly_json(), allow_nan=False)
    json.dumps(fig_greek.to_plotly_json(), allow_nan=False)
    assert len(fig_scen.data) == 3
    assert len(fig_greek.data) == 1

