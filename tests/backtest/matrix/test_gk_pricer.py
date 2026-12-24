"""Parity and edge-case tests for vectorized Garman-Kohlhagen pricer & smile."""

from __future__ import annotations

import datetime as dt
import warnings

import numpy as np
import pytest
import QuantLib as ql

from src.backtest.matrix.gk_pricer import (
    gk_price_and_greeks,
    malz_smile_vol,
    reprice_fixed_strike_mtm,
    solve_strike_from_delta,
)
from src.pricing.ql_opt import ql_opt as FXOptionPricer


def _ql_european_greeks(
    spot: float,
    strike: float,
    val_date: dt.date,
    expiry: dt.date,
    rd: float,
    rf: float,
    vol: float,
    is_call: bool,
) -> dict[str, float]:
    """Reference QuantLib AnalyticEuropeanEngine price and annualized Greeks."""
    day_counter = ql.Actual365Fixed()
    ql_val = FXOptionPricer._to_ql_date(val_date)
    ql_exp = FXOptionPricer._to_ql_date(expiry)
    ql.Settings.instance().evaluationDate = ql_val

    process = FXOptionPricer._create_process(
        spot, rd, vol, rf, val_date, day_counter
    )
    opt_type = ql.Option.Call if is_call else ql.Option.Put
    option = ql.VanillaOption(
        ql.PlainVanillaPayoff(opt_type, strike),
        ql.EuropeanExercise(ql_exp),
    )
    option.setPricingEngine(ql.AnalyticEuropeanEngine(process))
    return {
        "price": float(option.NPV()),
        "delta": float(option.delta()),
        "gamma": float(option.gamma()),
        "vega": float(option.vega()),
        "theta": float(option.theta()),
    }


def test_gk_pricer_matches_quantlib_within_1e6():
    val_date = dt.date(2025, 6, 2)
    expiry = dt.date(2025, 7, 2)  # 30 days
    tau = 30.0 / 365.0
    spot, rd, rf, vol = 1.0850, 0.045, 0.025, 0.085
    for is_call, opt_type in [(True, "call"), (False, "put")]:
        k_ql = FXOptionPricer.solve_strike_for_delta(
            spot,
            expiry,
            val_date,
            rd,
            rf,
            vol,
            0.25 if is_call else -0.25,
            option_type=opt_type,
            delta_type="spot",
        )
        k_vec = float(
            solve_strike_from_delta(spot, tau, rd, rf, vol, 0.0, 0.0, 0.25, is_call)
        )
        assert abs(k_vec - k_ql) / spot < 1e-5
        res = gk_price_and_greeks(spot, k_vec, tau, rd, rf, vol, is_call)
        assert abs(abs(float(res["delta"])) - 0.25) < 1e-6


@pytest.mark.parametrize(
    "spot,rd,rf,vol,days",
    [
        (1.0850, 0.045, 0.025, 0.085, 30),    # positive carry (EURUSD-like)
        (152.50, 0.005, 0.050, 0.115, 91),    # negative carry (USDJPY-like)
        (0.8850, -0.005, 0.040, 0.075, 7),    # negative domestic rate, 1W
    ],
)
@pytest.mark.parametrize("target_delta", [0.50, 0.25, 0.10])
@pytest.mark.parametrize("is_call", [True, False])
def test_gk_full_parity_against_quantlib_analytic_engine(
    spot: float,
    rd: float,
    rf: float,
    vol: float,
    days: int,
    target_delta: float,
    is_call: bool,
):
    val_date = dt.date(2025, 6, 2)
    expiry = val_date + dt.timedelta(days=days)
    tau = days / 365.0
    opt_type = "call" if is_call else "put"

    k_vec = float(
        solve_strike_from_delta(
            spot, tau, rd, rf, vol, 0.0, 0.0, target_delta, is_call
        )
    )
    if target_delta == 0.50:
        k_ql = FXOptionPricer._atm_dns_strike(spot, tau, rd, rf, vol, "spot")
    else:
        signed_delta = target_delta if is_call else -target_delta
        k_ql = FXOptionPricer.solve_strike_for_delta(
            spot, expiry, val_date, rd, rf, vol, signed_delta, opt_type, "spot"
        )
    assert abs(k_vec - k_ql) / spot < 1e-5

    res = gk_price_and_greeks(spot, k_vec, tau, rd, rf, vol, is_call)
    ref = _ql_european_greeks(spot, k_vec, val_date, expiry, rd, rf, vol, is_call)

    assert abs(float(res["price"]) - ref["price"]) < 1e-6
    assert abs(float(res["delta"]) - ref["delta"]) < 1e-6
    assert abs(float(res["gamma"]) - ref["gamma"]) < 1e-6
    assert abs(float(res["vega_raw"]) - ref["vega"]) < 1e-6
    assert abs(float(res["theta_annual"]) - ref["theta"]) < 1e-5

    if target_delta != 0.50:
        assert abs(abs(float(res["delta"])) - target_delta) < 1e-6


def test_atm_dns_straddle_is_exact_delta_neutral():
    spot, tau, rd, rf, vol = 1.10, 30.0 / 365.0, 0.045, 0.020, 0.10
    k_call = float(solve_strike_from_delta(spot, tau, rd, rf, vol, 0.0, 0.0, 0.50, True))
    k_put = float(solve_strike_from_delta(spot, tau, rd, rf, vol, 0.0, 0.0, 0.50, False))
    assert k_call == pytest.approx(k_put, rel=1e-12)

    c_res = gk_price_and_greeks(spot, k_call, tau, rd, rf, vol, True)
    p_res = gk_price_and_greeks(spot, k_put, tau, rd, rf, vol, False)
    assert abs(float(c_res["delta"]) + float(p_res["delta"])) < 1e-12


def test_gk_pricer_put_call_parity_vectorized():
    spots = np.array([1.05, 1.10, 1.15, 150.0])
    strikes = np.array([1.08, 1.10, 1.12, 148.0])
    taus = np.array([7.0 / 365.0, 14.0 / 365.0, 30.0 / 365.0, 91.0 / 365.0])
    rds = np.array([0.04, 0.045, 0.03, 0.005])
    rfs = np.array([0.02, 0.025, 0.05, 0.045])
    vols = np.array([0.08, 0.10, 0.12, 0.11])

    call = gk_price_and_greeks(spots, strikes, taus, rds, rfs, vols, True)
    put = gk_price_and_greeks(spots, strikes, taus, rds, rfs, vols, False)

    expected_diff = spots * np.exp(-rfs * taus) - strikes * np.exp(-rds * taus)
    assert np.allclose(call["price"] - put["price"], expected_diff, atol=1e-12)
    assert np.allclose(call["delta"] - put["delta"], np.exp(-rfs * taus), atol=1e-12)
    assert np.allclose(call["gamma"], put["gamma"], atol=1e-12)
    assert np.allclose(call["vega"], put["vega"], atol=1e-12)


def test_gk_pricer_near_expiry_and_extreme_spot_stays_finite():
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        res_exp = gk_price_and_greeks(
            spot=np.array([1.10, 0.90]),
            strike=np.array([1.05, 1.05]),
            tau=np.array([0.0, 1e-10]),
            rd=0.04,
            rf=0.02,
            vol=0.10,
            is_call=True,
        )
        assert np.allclose(res_exp["price"], [0.05, 0.0], atol=1e-9)
        assert np.allclose(res_exp["delta"], [1.0, 0.0], atol=1e-6)
        assert np.allclose(res_exp["gamma"], [0.0, 0.0], atol=1e-12)
        assert np.allclose(res_exp["vega"], [0.0, 0.0], atol=1e-12)
        assert np.allclose(res_exp["theta"], [0.0, 0.0], atol=1e-12)
        assert all(np.all(np.isfinite(v)) for v in res_exp.values())

        res_put = gk_price_and_greeks(
            spot=np.array([0.95, 1.05, 1.15]),
            strike=np.array([1.05, 1.05, 1.05]),
            tau=np.array([0.0, -1e-6, 1e-10]),
            rd=0.04,
            rf=0.02,
            vol=0.10,
            is_call=False,
        )
        assert np.allclose(res_put["price"], [0.10, 0.0, 0.0], atol=1e-9)
        assert np.allclose(res_put["delta"], [-1.0, -0.5, 0.0], atol=1e-6)
        assert all(np.all(np.isfinite(v)) for v in res_put.values())

        res_extreme = gk_price_and_greeks(
            spot=np.array([1e-4, 1e4, 1.10, 1.10]),
            strike=np.array([1.0, 1.0, 1.0, 1.0]),
            tau=np.array([30.0 / 365.0, 30.0 / 365.0, 30.0 / 365.0, 30.0 / 365.0]),
            rd=0.04,
            rf=0.02,
            vol=np.array([0.10, 0.10, 0.0, 1e-6]),
            is_call=np.array([True, False, True, False]),
        )
        assert all(np.all(np.isfinite(v)) for v in res_extreme.values())
        assert np.all(res_extreme["price"] >= 0.0)


def test_solve_strike_from_delta_near_expiry_returns_spot_finite():
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        strikes = solve_strike_from_delta(
            spot=np.array([1.08, 150.0]),
            tau=np.array([0.0, 1e-10]),
            rd=0.04,
            rf=0.02,
            atm_vol=0.10,
            rr25=-0.01,
            bf25=0.004,
            target_abs_delta=0.25,
            is_call=True,
        )
    assert np.allclose(strikes, [1.08, 150.0], atol=1e-12)
    assert np.all(np.isfinite(strikes))


def test_malz_smile_vol_3pt_and_5pt_and_floor():
    atm, rr25, bf25 = 0.09, -0.012, 0.004
    deltas = np.array([0.25, 0.50, 0.75])
    vols = malz_smile_vol(deltas, atm, rr25, bf25)
    expected = np.array([
        atm + bf25 + 0.5 * rr25,  # 25D call (delta_c = 0.25)
        atm,                       # ATM (delta_c = 0.50)
        atm + bf25 - 0.5 * rr25,  # 25D put (delta_c = 0.75)
    ])
    assert np.allclose(vols, expected, atol=1e-12)
    assert float(vols[0] - vols[2]) == pytest.approx(rr25, abs=1e-12)

    # 5-point cubic spline matches all 5 anchor quotes exactly
    rr10, bf10 = -0.024, 0.014
    knots = np.array([0.10, 0.25, 0.50, 0.75, 0.90])
    vols_5 = malz_smile_vol(knots, atm, rr25, bf25, rr10=rr10, bf10=bf10)
    expected_5 = np.array([
        atm + bf10 + 0.5 * rr10,
        atm + bf25 + 0.5 * rr25,
        atm,
        atm + bf25 - 0.5 * rr25,
        atm + bf10 - 0.5 * rr10,
    ])
    assert np.allclose(vols_5, expected_5, atol=1e-12)

    # Exact consistency when 10D quotes lie on the 3-point Malz quadratic
    grid = np.linspace(0.10, 0.90, 17)
    v_quad = malz_smile_vol(grid, atm, rr25, bf25)
    v_spline_quad = malz_smile_vol(
        grid, atm, rr25, bf25, rr10=1.6 * rr25, bf10=2.56 * bf25
    )
    assert np.allclose(v_spline_quad, v_quad, atol=1e-12)

    # Vectorized mixed finite / NaN 10D inputs fall back per-element to 3-point
    mixed = malz_smile_vol(
        np.array([0.10, 0.10]),
        atm,
        rr25,
        bf25,
        rr10=np.array([rr10, np.nan]),
        bf10=np.array([bf10, np.nan]),
    )
    assert mixed[0] == pytest.approx(atm + bf10 + 0.5 * rr10, abs=1e-12)
    assert mixed[1] == pytest.approx(float(malz_smile_vol(0.10, atm, rr25, bf25)), abs=1e-12)

    # Floor at 0.005 even under extreme negative wing quotes
    floored = malz_smile_vol(np.array([0.10, 0.50, 0.90]), 0.002, -0.05, -0.03)
    assert np.all(floored >= 0.005)
    assert np.all(np.isfinite(floored))


def test_reprice_fixed_strike_mtm_tracks_smile_without_changing_strike():
    out = reprice_fixed_strike_mtm(
        spot=1.12,
        fixed_strike=1.10,
        tau=15.0 / 365.0,
        rd=0.04,
        rf=0.02,
        atm_vol=0.09,
        rr25=-0.012,
        bf25=0.004,
        is_call=True,
    )
    assert float(out["price"]) > 0.02
    assert 0.5 < float(out["delta"]) < 1.0

    # Negative RR25 makes downside strikes (K < S) richer than flat ATM vol
    flat = gk_price_and_greeks(1.12, 1.10, 15.0 / 365.0, 0.04, 0.02, 0.09, True)
    assert float(out["price"]) > float(flat["price"])

    # Put-call parity holds identically at fixed strike K
    out_put = reprice_fixed_strike_mtm(
        spot=1.12,
        fixed_strike=1.10,
        tau=15.0 / 365.0,
        rd=0.04,
        rf=0.02,
        atm_vol=0.09,
        rr25=-0.012,
        bf25=0.004,
        is_call=False,
    )
    tau = 15.0 / 365.0
    parity = 1.12 * np.exp(-0.02 * tau) - 1.10 * np.exp(-0.04 * tau)
    assert float(out["price"]) - float(out_put["price"]) == pytest.approx(parity, abs=1e-12)

    # Expiry boundary remains exact intrinsic and finite
    exp_out = reprice_fixed_strike_mtm(
        spot=1.12,
        fixed_strike=1.10,
        tau=0.0,
        rd=0.04,
        rf=0.02,
        atm_vol=0.09,
        rr25=-0.012,
        bf25=0.004,
        is_call=True,
    )
    assert float(exp_out["price"]) == pytest.approx(0.02, abs=1e-12)
    assert float(exp_out["delta"]) == pytest.approx(1.0, abs=1e-12)
    assert all(np.all(np.isfinite(v)) for v in exp_out.values())


def test_strike_monotonicity_across_delta_grid_with_5pt_smile():
    spot, tau, rd, rf = 1.085, 30.0 / 365.0, 0.045, 0.025
    atm, rr25, bf25, rr10, bf10 = 0.085, -0.010, 0.004, -0.020, 0.013

    k_10p = float(solve_strike_from_delta(spot, tau, rd, rf, atm, rr25, bf25, 0.10, False, rr10, bf10))
    k_25p = float(solve_strike_from_delta(spot, tau, rd, rf, atm, rr25, bf25, 0.25, False, rr10, bf10))
    k_35p = float(solve_strike_from_delta(spot, tau, rd, rf, atm, rr25, bf25, 0.35, False, rr10, bf10))
    k_atm = float(solve_strike_from_delta(spot, tau, rd, rf, atm, rr25, bf25, 0.50, True, rr10, bf10))
    k_35c = float(solve_strike_from_delta(spot, tau, rd, rf, atm, rr25, bf25, 0.35, True, rr10, bf10))
    k_25c = float(solve_strike_from_delta(spot, tau, rd, rf, atm, rr25, bf25, 0.25, True, rr10, bf10))
    k_10c = float(solve_strike_from_delta(spot, tau, rd, rf, atm, rr25, bf25, 0.10, True, rr10, bf10))
    assert k_10p < k_25p < k_35p < k_atm < k_35c < k_25c < k_10c

    # Verify exact delta recovery at the smile vol for every non-ATM wing
    for delta_tgt, is_call, strike in [
        (0.10, False, k_10p),
        (0.25, False, k_25p),
        (0.35, False, k_35p),
        (0.35, True, k_35c),
        (0.25, True, k_25c),
        (0.10, True, k_10c),
    ]:
        dc = delta_tgt if is_call else float(np.exp(-rf * tau) - delta_tgt)
        v = float(malz_smile_vol(dc, atm, rr25, bf25, rr10=rr10, bf10=bf10, rf=rf, tau=tau))
        res = gk_price_and_greeks(spot, strike, tau, rd, rf, v, is_call)
        assert abs(abs(float(res["delta"])) - delta_tgt) < 1e-10


def test_reprice_fixed_strike_mtm_vectorized_path_with_10d_wings():
    spots = np.array([1.08, 1.10, 1.13, 1.06, 1.11])
    taus = np.array([21.0, 15.0, 10.0, 3.0, 0.0]) / 365.0
    fixed_k = 1.09
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        out = reprice_fixed_strike_mtm(
            spot=spots,
            fixed_strike=fixed_k,
            tau=taus,
            rd=0.045,
            rf=0.025,
            atm_vol=0.09,
            rr25=-0.012,
            bf25=0.004,
            is_call=True,
            rr10=-0.022,
            bf10=0.013,
            include_full_greeks=True,
        )
    assert {"price", "delta", "gamma", "vega", "vega_raw", "theta", "theta_annual"}.issubset(out.keys())
    assert all(v.shape == spots.shape and np.all(np.isfinite(v)) for v in out.values())
    assert out["price"][-1] == pytest.approx(0.02, abs=1e-12)
    assert out["delta"][-1] == pytest.approx(1.0, abs=1e-12)


@pytest.mark.parametrize("is_call", [True, False])
@pytest.mark.parametrize(
    "bad_kwargs",
    [
        {"spot": np.nan},
        {"vol": np.nan},
        {"strike": np.nan},
        {"tau": np.nan},
        {"rd": np.nan},
        {"rf": np.nan},
        {"spot": np.inf},
        {"vol": -np.inf},
        {"rd": -np.inf},
    ],
)
def test_gk_price_and_greeks_propagates_nan_for_non_finite_inputs(
    is_call: bool, bad_kwargs: dict[str, float]
):
    params = {
        "spot": 1.10,
        "strike": 1.05,
        "tau": 30.0 / 365.0,
        "rd": 0.04,
        "rf": 0.02,
        "vol": 0.10,
        "is_call": is_call,
    }
    params.update(bad_kwargs)
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        res = gk_price_and_greeks(**params)
    assert all(np.isnan(float(v)) for v in res.values())


def test_gk_price_and_greeks_mixed_finite_degenerate_and_nan_vectorized():
    spots = np.array([1.10, np.nan, 1.10, 1.10, 1.10])
    strikes = np.array([1.05, 1.05, 1.05, 1.05, 1.05])
    taus = np.array([30.0 / 365.0, 30.0 / 365.0, 30.0 / 365.0, 0.0, 30.0 / 365.0])
    vols = np.array([0.10, 0.10, np.nan, 0.10, 0.0])
    is_call = np.array([True, False, True, True, False])

    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        res = gk_price_and_greeks(
            spot=spots,
            strike=strikes,
            tau=taus,
            rd=0.04,
            rf=0.02,
            vol=vols,
            is_call=is_call,
        )

    ref_active = gk_price_and_greeks(1.10, 1.05, 30.0 / 365.0, 0.04, 0.02, 0.10, True)
    ref_expiry = gk_price_and_greeks(1.10, 1.05, 0.0, 0.04, 0.02, 0.10, True)
    ref_zero_vol = gk_price_and_greeks(1.10, 1.05, 30.0 / 365.0, 0.04, 0.02, 0.0, False)

    for key, arr in res.items():
        assert arr.shape == (5,)
        assert arr[0] == pytest.approx(float(ref_active[key]), abs=1e-12)
        assert np.isnan(arr[1])  # spot=np.nan put must NOT return strike PV
        assert np.isnan(arr[2])  # vol=np.nan call must NOT return intrinsic
        assert arr[3] == pytest.approx(float(ref_expiry[key]), abs=1e-12)
        assert arr[4] == pytest.approx(float(ref_zero_vol[key]), abs=1e-12)


@pytest.mark.parametrize("tau", [15.0 / 365.0, 0.0])
@pytest.mark.parametrize("bad_atm", [np.nan, np.inf, -np.inf])
def test_reprice_fixed_strike_mtm_propagates_nan_for_non_finite_atm_vol(
    tau: float, bad_atm: float
):
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        out = reprice_fixed_strike_mtm(
            spot=1.12,
            fixed_strike=1.10,
            tau=tau,
            rd=0.04,
            rf=0.02,
            atm_vol=bad_atm,
            rr25=-0.012,
            bf25=0.004,
            is_call=False,
        )
    assert all(np.isnan(float(v)) for v in out.values())


def test_reprice_fixed_strike_mtm_mixed_finite_and_nan_vectorized():
    spots = np.array([1.12, np.nan, 1.12, 1.12])
    taus = np.array([15.0 / 365.0, 15.0 / 365.0, 15.0 / 365.0, 0.0])
    atm_vols = np.array([0.09, 0.09, np.nan, 0.09])

    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        out = reprice_fixed_strike_mtm(
            spot=spots,
            fixed_strike=1.10,
            tau=taus,
            rd=0.04,
            rf=0.02,
            atm_vol=atm_vols,
            rr25=-0.012,
            bf25=0.004,
            is_call=True,
        )

    ref_valid = reprice_fixed_strike_mtm(
        1.12, 1.10, 15.0 / 365.0, 0.04, 0.02, 0.09, -0.012, 0.004, True
    )
    for key, arr in out.items():
        assert arr.shape == (4,)
        assert arr[0] == pytest.approx(float(ref_valid[key]), abs=1e-12)
        assert np.isnan(arr[1])  # spot=np.nan
        assert np.isnan(arr[2])  # atm_vol=np.nan
        assert np.isfinite(arr[3])  # valid expiry element preserved
    assert out["price"][3] == pytest.approx(0.02, abs=1e-12)
    assert out["delta"][3] == pytest.approx(1.0, abs=1e-12)


def test_solve_strike_from_delta_mixed_finite_and_nan_vectorized():
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        strikes = solve_strike_from_delta(
            spot=np.array([1.085, np.nan, 1.085, 1.085, 1.085]),
            tau=np.array([30.0 / 365.0, 30.0 / 365.0, np.nan, 30.0 / 365.0, 0.0]),
            rd=0.045,
            rf=0.025,
            atm_vol=np.array([0.085, 0.085, 0.085, np.nan, 0.085]),
            rr25=-0.010,
            bf25=0.004,
            target_abs_delta=0.25,
            is_call=True,
        )
    ref = float(
        solve_strike_from_delta(1.085, 30.0 / 365.0, 0.045, 0.025, 0.085, -0.010, 0.004, 0.25, True)
    )
    assert strikes[0] == pytest.approx(ref, abs=1e-12)
    assert np.isnan(strikes[1])
    assert np.isnan(strikes[2])
    assert np.isnan(strikes[3])
    assert strikes[4] == pytest.approx(1.085, abs=1e-12)


