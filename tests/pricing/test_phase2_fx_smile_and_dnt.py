from __future__ import annotations

import datetime as dt
import math
import numpy as np
import pytest

from src.backtest.dnt_barrier_backtester import compute_ql_dnt_fair_value
from src.backtest.matrix.gk_pricer import (
    calibrate_market_strangle_wings,
    gk_price_and_greeks,
    malz_smile_vol,
    reprice_fixed_strike_mtm,
    solve_strike_from_delta,
)
from src.pricing.ql_opt import BGK_BETA, bgk_adjust_barriers, ql_opt
from src.pricing.valuation_result import ValuationStatus


def test_reprice_fixed_strike_mtm_roundtrips_spot_delta_smile_with_high_rf():
    # High rf * tau amplifies the old forward-delta N(d1) vs spot-delta exp(-rf*tau)*N(d1) bug!
    spot, tau, rd, rf = 150.0, 1.0, 0.005, 0.08
    atm, rr25, bf25 = 0.12, -0.025, 0.008
    df_f = math.exp(-rf * tau)

    for tgt_d, is_call in [(0.25, True), (0.25, False)]:
        k = float(solve_strike_from_delta(spot, tau, rd, rf, atm, rr25, bf25, tgt_d, is_call))
        mtm = reprice_fixed_strike_mtm(spot, k, tau, rd, rf, atm, rr25, bf25, is_call)
        # Spot delta must round-trip to tgt_d within 1e-8 (old 2-step forward-delta failed by >0.015!)
        assert abs(abs(float(mtm["delta"])) - tgt_d) < 1e-8
        dc_spot = tgt_d if is_call else (df_f - tgt_d)
        v_expected = float(malz_smile_vol(dc_spot, atm, rr25, bf25, rf=rf, tau=tau))
        ref = gk_price_and_greeks(spot, k, tau, rd, rf, v_expected, is_call)
        assert float(mtm["price"]) == pytest.approx(float(ref["price"]), abs=1e-10)

    # Standalone 50D option under atm_convention="spot_delta" must hit exact 0.50 spot delta (not DNS)
    k_50c = float(
        solve_strike_from_delta(
            spot, tau, rd, rf, atm, rr25, bf25, 0.50, True, atm_convention="spot_delta"
        )
    )
    k_dns = float(
        solve_strike_from_delta(
            spot, tau, rd, rf, atm, rr25, bf25, 0.50, True, atm_convention="dns"
        )
    )
    assert k_50c != pytest.approx(k_dns, rel=1e-3)
    res_50c = reprice_fixed_strike_mtm(spot, k_50c, tau, rd, rf, atm, rr25, bf25, True)
    assert float(res_50c["delta"]) == pytest.approx(0.50, abs=1e-8)


def test_market_strangle_wing_calibration_matches_ql_opt():
    val_date = dt.date(2026, 6, 15)
    expiry = val_date + dt.timedelta(days=91)
    tau = 91.0 / 365.0
    spot, rd, rf = 1.085, 0.045, 0.025
    atm, rr25, bf25 = 0.095, -0.018, 0.006

    vc_gk, vp_gk = calibrate_market_strangle_wings(spot, tau, rd, rf, atm, rr25, bf25, 0.25)
    vc_ql, vp_ql, _, _, _ = ql_opt._calibrate_wing_pair(
        spot, expiry, val_date, rd, rf, atm, rr25, bf25, 0.25, delta_type="spot"
    )
    assert vc_gk == pytest.approx(vc_ql, abs=1e-6)
    assert vp_gk == pytest.approx(vp_ql, abs=1e-6)


def test_dnt_native_binary_bgk_discrete_and_vanna_volga_adjustment():
    as_of = dt.date(2026, 6, 15)
    spot, lower, upper = 1.10, 1.07, 1.13
    rd, rf, vol, tau = 0.04, 0.03, 0.08, 30.0 / 365.0

    # BGK discrete barrier adjustment shifts knock-out barriers outward
    l_eff, u_eff = bgk_adjust_barriers(lower, upper, vol, 1.0 / 252.0)
    expected_shift = math.exp(BGK_BETA * vol * math.sqrt(1.0 / 252.0))
    assert l_eff == pytest.approx(lower / expected_shift, rel=1e-12)
    assert u_eff == pytest.approx(upper * expected_shift, rel=1e-12)

    # Discrete daily-close DNT must be strictly worth MORE than continuous DNT
    cont = ql_opt.price_dnt_option(
        spot, lower, upper, rd, rf, vol, tau, as_of_date=as_of, monitoring_dt_years=0.0
    )
    disc = ql_opt.price_dnt_option(
        spot, lower, upper, rd, rf, vol, tau, as_of_date=as_of, monitoring_dt_years=1.0 / 252.0
    )
    assert 0.0 < cont["price"] < disc["price"] < 1.0

    # Vanna-Volga smile convexity with positive BF25 changes DNT fair value cleanly
    vv = ql_opt.price_dnt_option(
        spot, lower, upper, rd, rf, vol, tau, as_of_date=as_of, rr25=-0.015, bf25=0.008
    )
    assert "vv_adjustment" in vv
    assert vv["price"] != pytest.approx(cont["price"], abs=1e-6)
    assert 0.0 <= vv["price"] <= 1.0

    # Backtester helper wires BGK for monitoring_mode="close" vs "continuous"
    fv_cont = compute_ql_dnt_fair_value(
        spot, lower, upper, vol, tau, r=rd, q=rf, as_of_date=as_of, monitoring_mode="continuous"
    )
    fv_disc = compute_ql_dnt_fair_value(
        spot, lower, upper, vol, tau, r=rd, q=rf, as_of_date=as_of, monitoring_mode="close"
    )
    assert fv_disc > fv_cont

    # Canonical ValuationResult wrapper
    vr = ql_opt.price_dnt_result(
        spot, lower, upper, rd, rf, vol, tau, notional=1_000_000.0, as_of_date=as_of
    )
    assert vr.is_valid()
    assert vr.present_value == pytest.approx(cont["price"] * 1_000_000.0, rel=1e-9)

    # FX base-currency conversion & inputs_hash sensitivity
    vr_jpy = ql_opt.price_dnt_result(
        spot, lower, upper, rd, rf, vol, tau, notional=1_000_000.0, as_of_date=as_of,
        currency="JPY", base_currency="USD", fx_rate_to_base=1.0 / 150.0,
    )
    assert vr_jpy.is_valid()
    assert vr_jpy.currency == "JPY"
    assert vr_jpy.base_currency == "USD"
    assert vr_jpy.present_value_base == pytest.approx(vr_jpy.present_value / 150.0, rel=1e-12)
    assert vr_jpy.inputs_hash != vr.inputs_hash

    # Knocked-out / expired DNT dicts preserve effective barrier keys
    ko_dnt = ql_opt.price_dnt_option(upper, lower, upper, rd, rf, vol, tau, as_of_date=as_of)
    assert ko_dnt["lower_barrier_eff"] == pytest.approx(lower)
    assert ko_dnt["upper_barrier_eff"] == pytest.approx(upper)


def test_digital_opt_returns_real_greeks_and_vv_barrier_fails_closed():
    val_date = dt.date(2026, 6, 15)
    expiry = val_date + dt.timedelta(days=60)
    dig = ql_opt.digital_opt(
        spot=100.0,
        strike=102.0,
        expiry=expiry,
        val_date=val_date,
        option_type="call",
        rf_rate=0.04,
        vol_structure=0.20,
        div_yield=0.01,
        cash_payoff=1.0,
    )
    # Previously digital_opt had a NameError bug silently swallowed, returning NO greeks!
    assert dig["price"] > 0.0
    assert {"delta", "gamma", "vega", "theta"}.issubset(dig.keys())
    assert dig["delta"] > 0.0

    # vv_barrier_opt with a broken vol surface object must NOT silently substitute vol=0.10
    class _BrokenSurface:
        def blackVol(self, *args, **kwargs):
            raise RuntimeError("Surface unavailable")

    res_vv = ql_opt.vv_barrier_opt(
        spot=100.0,
        strike=100.0,
        expiry=expiry,
        val_date=val_date,
        option_type="call",
        rf_rate=0.04,
        vol_structure=_BrokenSurface(),
        barrier=115.0,
        barrier_type="UpOut",
    )
    assert res_vv == {} or res_vv.get("status") == ValuationStatus.UNAVAILABLE.value
