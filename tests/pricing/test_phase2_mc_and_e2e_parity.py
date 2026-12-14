from __future__ import annotations

import datetime as dt
import math
import numpy as np
import pytest
from scipy import stats

from src.backtest.matrix.gk_pricer import gk_price_and_greeks
from src.pricing.mc_options_pricer import (
    compute_greeks,
    price_american_barrier_option,
    price_continuous_barrier_option,
    price_european_option,
    price_option_result,
    run_exotic_options_simulation,
    run_options_simulation,
    simulate_underlying_paths,
)
from src.pricing.ql_opt import ql_opt
from src.pricing.valuation_result import ValuationStatus


def test_simulate_underlying_paths_honors_dividend_yield_q_and_antithetic():
    S0, r, q, sigma, T = 100.0, 0.05, 0.04, 0.20, 1.0
    paths = simulate_underlying_paths(
        S0, r, sigma, T, n_paths=40_000, n_steps=50, seed=42, q=q, antithetic=True
    )
    assert paths.shape == (40_000, 51)
    # E[S_T] = S0 * exp((r - q) * T)
    expected_mean = S0 * math.exp((r - q) * T)
    assert float(np.mean(paths[:, -1])) == pytest.approx(expected_mean, rel=0.005)

    # European call MC price matches Garman-Kohlhagen analytical price with q=0.04
    mc_px, mc_se = price_european_option(paths, K=100.0, option_type="call", r=r, T=T)
    gk = gk_price_and_greeks(S0, 100.0, T, r, q, sigma, True)
    assert abs(mc_px - float(gk["price"])) < max(4.0 * mc_se, 0.15)


def test_continuous_barrier_brownian_bridge_matches_quantlib_analytic():
    S0, K, B, r, q, sigma, T = 100.0, 100.0, 118.0, 0.05, 0.02, 0.20, 1.0
    paths = simulate_underlying_paths(
        S0, r, sigma, T, n_paths=30_000, n_steps=25, seed=7, q=q, antithetic=True
    )
    # Coarse 25-step discrete monitoring overprices KO; Brownian-bridge correction removes bias
    px_disc, _ = price_continuous_barrier_option(
        paths, K, B, "knockout", "up", "call", r=r, T=T, sigma=None
    )
    px_bb, se_bb = price_continuous_barrier_option(
        paths, K, B, "knockout", "up", "call", r=r, T=T, sigma=sigma
    )
    val_date = dt.date(2026, 6, 15)
    ql_ref = ql_opt.barrier_opt(
        S0, K, val_date + dt.timedelta(days=365), val_date, "call", r, sigma, B, "UpOut", div_yield=q
    )["price"]
    assert abs(px_bb - ql_ref) < abs(px_disc - ql_ref)
    assert abs(px_bb - ql_ref) < max(5.0 * se_bb, 0.20)

    # Also test down-and-in put with Brownian-bridge continuity correction
    B_down = 85.0
    px_di, se_di = price_continuous_barrier_option(
        paths, K, B_down, "knockin", "down", "put", r=r, T=T, sigma=sigma
    )
    ql_di = ql_opt.barrier_opt(
        S0, K, val_date + dt.timedelta(days=365), val_date, "put", r, sigma, B_down, "DownIn", div_yield=q
    )["price"]
    assert abs(px_di - ql_di) < max(5.0 * se_di, 0.25)


def test_american_barrier_knockout_is_strictly_causal_and_never_exercises_dead_paths():
    # Construct deterministic paths where path 0 knocks out at t=1 (S>=110) then drops deep ITM (put K=100)
    # Path 1 stays alive below barrier and drops deep ITM at t=2
    paths = np.array(
        [
            [100.0, 115.0, 60.0, 55.0],  # Breached UP barrier 110 at t=1 -> DEAD forever!
            [100.0, 102.0, 60.0, 55.0],  # Alive entire path -> value = 45 (or 40 at t=2)
        ]
    )
    px, _ = price_american_barrier_option(
        paths, K=100.0, barrier=110.0, barrier_type="knockout", direction="up", option_type="put", r=0.0, T=1.0
    )
    # Old buggy code let path 0 exercise at t=2 for 40.0, yielding mean ~42.5 instead of 22.5!
    assert px == pytest.approx(22.5, abs=1e-9)

    # Also verify causal invariance: breaching UP barrier at t=3 MUST NOT kill early exercise at t=2
    # if optimal early exercise happens at t=2 (before the future breach at t=3)!
    paths_future_breach = np.array(
        [
            [100.0, 80.0, 50.0, 120.0],  # Deep ITM put at t=2 (intrinsic 50), breaches UP at t=3
            [100.0, 80.0, 50.0, 50.0],   # Identical through t=2, stays at 50 at t=3
        ]
    )
    px_ko, _ = price_american_barrier_option(
        paths_future_breach, K=100.0, barrier=110.0, barrier_type="knockout", direction="up", option_type="put", r=0.05, T=1.0
    )
    # Both paths are alive at t=1 and t=2 with intrinsic=50, so early exercise value must be > 40
    assert px_ko > 40.0

    # Verify knockin causality: path that never hits barrier stays 0, path that hits at t=1 can exercise
    paths_ki = np.array(
        [
            [100.0, 115.0, 60.0, 55.0],  # Hit UP barrier 110 at t=1 -> active from t=1 onward -> terminal 45
            [100.0, 102.0, 60.0, 55.0],  # Never hit barrier -> 0
        ]
    )
    px_ki, _ = price_american_barrier_option(
        paths_ki, K=100.0, barrier=110.0, barrier_type="knockin", direction="up", option_type="put", r=0.0, T=1.0
    )
    assert px_ki == pytest.approx(22.5, abs=1e-9)


def test_compute_greeks_uses_paths_and_respects_dividend_yield_q():
    S0, K, r, q, sigma, T = 100.0, 100.0, 0.05, 0.04, 0.20, 1.0
    paths = simulate_underlying_paths(
        S0, r, sigma, T, n_paths=50_000, n_steps=50, seed=123, q=q, antithetic=True
    )
    greeks = compute_greeks(paths, S0, K, r, sigma, T, option_type="call", q=q)
    gk = gk_price_and_greeks(S0, K, T, r, q, sigma, True)

    # Delta, Gamma, Vega (per 1% vol), Theta (per day), Rho (per 1% rate) must all reflect q=0.04!
    assert greeks["Delta"] == pytest.approx(float(gk["delta"]), abs=0.015)
    assert greeks["Gamma"] == pytest.approx(float(gk["gamma"]), rel=0.08)
    assert greeks["Vega"] == pytest.approx(float(gk["vega"]) / 100.0, rel=0.05)
    assert greeks["Theta"] == pytest.approx(float(gk["theta"]) / 365.0, abs=0.004)
    # For call with q=0.04, BSM q=0 delta would be ~0.637 whereas true q=0.04 delta is ~0.538
    assert greeks["Delta"] < 0.56

    d2 = (math.log(S0 / K) + (r - q - 0.5 * sigma**2) * T) / (sigma * math.sqrt(T))
    rho_ref = K * T * math.exp(-r * T) * float(stats.norm.cdf(d2)) / 100.0
    assert greeks["Rho"] == pytest.approx(rho_ref, abs=0.015)

    # Also verify put Greeks with q
    greeks_put = compute_greeks(paths, S0, K, r, sigma, T, option_type="put", q=q)
    gk_put = gk_price_and_greeks(S0, K, T, r, q, sigma, False)
    assert greeks_put["Delta"] == pytest.approx(float(gk_put["delta"]), abs=0.015)
    assert greeks_put["Gamma"] == pytest.approx(float(gk_put["gamma"]), rel=0.08)
    assert greeks_put["Vega"] == pytest.approx(float(gk_put["vega"]) / 100.0, rel=0.05)
    assert greeks_put["Theta"] == pytest.approx(float(gk_put["theta"]) / 365.0, abs=0.004)


def test_run_simulations_propagate_q_to_quantlib_and_mc():
    S0, K, T, r, q, sigma = 100.0, 100.0, 1.0, 0.05, 0.04, 0.20
    gk = gk_price_and_greeks(S0, K, T, r, q, sigma, True)

    res_ql = run_options_simulation(
        S0=S0, K=K, T=T, r=r, sigma=sigma, q=q, option_type="call", engine="quantlib", n_paths=500, n_steps=10
    )
    assert res_ql["price"] == pytest.approx(float(gk["price"]), abs=0.05)
    assert res_ql["greeks"]["Delta"] == pytest.approx(float(gk["delta"]), abs=0.01)

    res_mc = run_options_simulation(
        S0=S0, K=K, T=T, r=r, sigma=sigma, q=q, option_type="call", engine="monte_carlo",
        n_paths=20_000, n_steps=25, seed=99
    )
    assert res_mc["price"] == pytest.approx(float(gk["price"]), abs=0.15)
    assert res_mc["greeks"]["Delta"] == pytest.approx(float(gk["delta"]), abs=0.02)

    res_ex = run_exotic_options_simulation(
        S0=S0, K=K, T=T, r=r, sigma=sigma, q=q, option_type="call", exotic_type="vanilla",
        n_paths=20_000, n_steps=25, seed=99
    )
    assert res_ex["price"] == pytest.approx(float(gk["price"]), abs=0.15)


def test_price_option_result_returns_canonical_valuation_result():
    vr = price_option_result(
        S0=100.0,
        K=100.0,
        T=0.5,
        r=0.05,
        q=0.02,
        sigma=0.20,
        option_type="call",
        engine="monte_carlo",
        n_paths=10_000,
        n_steps=25,
        seed=42,
        currency="USD",
        base_currency="USD",
    )
    assert vr.is_valid()
    assert vr.present_value > 0.0
    assert "delta" in vr.greeks
    assert vr.inputs_hash != ""

    # QuantLib engine + currency conversion
    vr_ql = price_option_result(
        S0=100.0,
        K=100.0,
        T=0.5,
        r=0.05,
        q=0.02,
        sigma=0.20,
        option_type="call",
        engine="quantlib",
        currency="EUR",
        base_currency="USD",
        fx_rate_to_base=1.10,
        valuation_date=dt.date(2026, 6, 15),
    )
    assert vr_ql.is_valid()
    assert vr_ql.present_value_base == pytest.approx(vr_ql.present_value * 1.10, rel=1e-9)

    bad = price_option_result(S0=-10.0, K=100.0, T=0.5, r=0.05, sigma=0.20)
    assert bad.status == ValuationStatus.ERROR
    assert bad.is_valid() is False


def test_price_option_result_rejects_quantlib_american_barrier_and_zero_paths():
    am_barrier_ql = price_option_result(
        S0=100.0,
        K=100.0,
        T=1.0,
        r=0.05,
        sigma=0.20,
        option_type="call",
        option_style="american",
        engine="quantlib",
        barrier=115.0,
        barrier_type="knockout",
        barrier_direction="up",
    )
    assert am_barrier_ql.status == ValuationStatus.ERROR
    assert am_barrier_ql.is_valid() is False
    assert "European barriers only" in am_barrier_ql.message

    zero_paths = price_option_result(
        S0=100.0, K=100.0, T=1.0, r=0.05, sigma=0.20, engine="monte_carlo", n_paths=0
    )
    assert zero_paths.status == ValuationStatus.ERROR
    assert zero_paths.is_valid() is False

    zero_steps = price_option_result(
        S0=100.0, K=100.0, T=1.0, r=0.05, sigma=0.20, engine="monte_carlo", n_steps=0
    )
    assert zero_steps.status == ValuationStatus.ERROR
    assert zero_steps.is_valid() is False


def test_mc_barrier_delta_is_negative_near_upper_knockout_and_typos_raise():
    vr_ko = price_option_result(
        S0=115.0,
        K=100.0,
        T=1.0,
        r=0.05,
        q=0.0,
        sigma=0.20,
        option_type="call",
        option_style="european",
        engine="monte_carlo",
        barrier=118.0,
        barrier_type="knockout",
        barrier_direction="up",
        n_paths=20_000,
        n_steps=100,
        seed=42,
        valuation_date=dt.date(2026, 6, 15),
        fx_rate_to_base=1.0,
    )
    assert vr_ko.is_valid()
    assert vr_ko.greeks["delta"] < 0.0

    # American barrier via MC also succeeds with negative delta near upper KO barrier
    vr_am_ko = price_option_result(
        S0=115.0,
        K=100.0,
        T=1.0,
        r=0.05,
        q=0.0,
        sigma=0.20,
        option_type="call",
        option_style="american",
        engine="monte_carlo",
        barrier=118.0,
        barrier_type="knockout",
        barrier_direction="up",
        n_paths=10_000,
        n_steps=50,
        seed=42,
        valuation_date=dt.date(2026, 6, 15),
    )
    assert vr_am_ko.is_valid()
    assert vr_am_ko.greeks["delta"] < 0.0

    # inputs_hash changes with valuation_date and fx_rate_to_base
    vr_ko_other = price_option_result(
        S0=115.0,
        K=100.0,
        T=1.0,
        r=0.05,
        q=0.0,
        sigma=0.20,
        option_type="call",
        option_style="european",
        engine="monte_carlo",
        barrier=118.0,
        barrier_type="knockout",
        barrier_direction="up",
        n_paths=20_000,
        n_steps=100,
        seed=42,
        valuation_date=dt.date(2026, 6, 16),
        fx_rate_to_base=1.25,
    )
    assert vr_ko.inputs_hash != vr_ko_other.inputs_hash

    paths = simulate_underlying_paths(100.0, 0.05, 0.20, 1.0, n_paths=100, n_steps=10, seed=1)
    with pytest.raises(ValueError, match="barrier_type"):
        price_continuous_barrier_option(paths, 100.0, 115.0, barrier_type="knock_out", direction="up")
    with pytest.raises(ValueError, match="direction"):
        price_continuous_barrier_option(paths, 100.0, 115.0, barrier_type="knockout", direction="sideways")
    with pytest.raises(ValueError, match="barrier_type"):
        price_american_barrier_option(paths, 100.0, 115.0, barrier_type="knock_out", direction="up")
    with pytest.raises(ValueError, match="direction"):
        price_american_barrier_option(paths, 100.0, 115.0, barrier_type="knockout", direction="sideways")
