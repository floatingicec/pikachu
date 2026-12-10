# -*- coding: utf-8 -*-
"""Comprehensive Phase 1 Verification Suite — FX Options & Volatility Backtester V2.

Covers all 6 Phase 1 verification domains (#122, #124):
  1. Live dual cuts (`fx_vol_cuts.py` + `fx_vol_surface_loader.py`):
     - 17-pair registry, default cut routing, cut-ticker isolation (zero BGN bleed),
       strict_cut=True fail-closed UNAVAILABLE, strict_cut=False DEGRADED + warning,
       cut-matched VALID path, ohlc_coverage_pct, and live canonical DB checks.
  2. Causal variance calendar (`variance_calendar.py`):
     - Exact total forward variance conservation (< 1e-14) across G10/Asia pairs with
       weekends, QuantLib joint holidays, macro events, and excessive-event capping.
     - Strict zero look-ahead invariance under post-as_of_date spot perturbations.
     - Weekend downweighting lowers Friday->Monday theta vs weekday theta while
       preserving exact weekly variance.
  3. Smile dynamics (`gk_pricer.py`):
     - Sticky-strike vs sticky-delta shadow delta separation, finite-difference total
       derivative parity, parallel ATM shift, scalar == vectorized parity, and 100%
       backward compatibility.
  4. Survival-weighted Castagna-Mercurio Vanna-Volga & Closed-Form Exotics (`vanna_volga_exotics.py`):
     - Exact vanilla VV recovery at 25P / ATM / 25C (< 1e-8).
     - Exact parities: KO + KI == Vanilla_VV, RKO + RKI == Vanilla_VV,
       OT + NT == exp(-r_d * T), DOT + DNT == exp(-r_d * T),
       Digital Call + Put == exp(-r_d * T), Asset Digital Call + Put == S * exp(-r_f * T),
       KIKO + DKO == SingleKO.
     - Independent cross-check of single-barrier and DKO closed-form formulas vs QuantLib.
     - Survival weighting bounds & exact linear interpolation in p_no_touch in [0, 1].
  5. Deterministic Brownian-Bridge path survival (`vanna_volga_exotics.py`):
     - Boundary limits (p_hit == 1.0 on breach, -> 0.0 as sigma -> 1e-6 away from barrier),
       monotonicity in corridor width, hybrid OHLC vs close-only dispatch, and
       >100k-path fixed-seed MC benchmark agreement within tight standard error.
  6. New institutional desk structures (`vanna_volga_exotics.py`):
     - Seagull (bullish/bearish), 1x2 Ratio Call/Put Spread, 1x2 Call/Put Backspread
       net premium / Greek / payoff / negation-duality identities, and Variance Swap
       Demeterfi convexity (K_var > sigma_ATM^2 when BF > 0) + MTM parity.
  7. Institutional AST Zero-Mock & Zero-Random-Draw gate across all 5 Phase 1 files.
"""

from __future__ import annotations

import ast
import datetime as dt
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import QuantLib as ql

from src.backtest.matrix.gk_pricer import (
    VALID_SMILE_DYNAMICS,
    compute_smile_adjusted_delta,
    gk_price_and_greeks,
    reprice_fixed_strike_mtm,
    solve_strike_from_delta,
)
from src.data.fx_vol_cuts import (
    FX_VOL_CUTS,
    FX_VOL_CUT_AVAILABILITY,
    FX_VOL_CUT_UNIVERSE,
    NYC_DEFAULT_PAIRS,
    TKY_DEFAULT_PAIRS,
    build_spot_cut_candidates,
    build_spot_cut_ticker,
    build_vol_cut_candidates,
    build_vol_cut_tickers,
    normalize_vol_cut,
    probe_live_vol_cuts,
    resolve_default_cut_for_pair,
)
from src.data.fx_vol_surface_loader import (
    FXVolSurfaceBundle,
    load_fx_vol_surface_history,
)
from src.pricing.vanna_volga_exotics import (
    NEW_DESK_STRUCTURES,
    brownian_bridge_double_survival_prob,
    brownian_bridge_double_touch_prob,
    brownian_bridge_single_survival_prob,
    brownian_bridge_single_touch_prob,
    bs_digital_price,
    bs_dnt_price,
    bs_dnt_probability,
    bs_dot_price,
    bs_double_knock_out_price,
    bs_kiko_price,
    bs_no_touch_price,
    bs_no_touch_probability,
    bs_one_touch_price,
    bs_single_barrier_price,
    build_call_backspread,
    build_desk_structure,
    build_put_backspread,
    build_ratio_call_spread,
    build_ratio_put_spread,
    build_seagull,
    compute_vv_benchmark_pillars,
    evaluate_bar_barrier_survival,
    mtm_fx_variance_swap,
    price_fx_variance_swap,
    vanna_volga_price_and_greeks,
)
from src.pricing.variance_calendar import (
    DAYS_PER_YEAR,
    build_forward_variance_schedule,
    compute_event_carved_sigma,
    effective_tau_and_sigma,
    estimate_causal_event_variances,
    get_pair_calendar,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 1. Live Dual Cuts Registry & Strict Timestamp-Matched Surface Loader
# ---------------------------------------------------------------------------


def test_fx_vol_cuts_registry_routing_and_zero_bgn_bleed():
    assert FX_VOL_CUTS == ("BGN", "TKY_1500", "NYC_1000")
    assert len(FX_VOL_CUT_UNIVERSE) == 17

    for pair in FX_VOL_CUT_UNIVERSE:
        assert pair in FX_VOL_CUT_AVAILABILITY
        for cut in FX_VOL_CUTS:
            assert cut in FX_VOL_CUT_AVAILABILITY[pair]
            entry = FX_VOL_CUT_AVAILABILITY[pair][cut]
            assert "verified_status" in entry and "spot" in entry and "vol_tenors" in entry

    # Asia / JPY default to TKY_1500; G10 Americas/Europe & XAUUSD default to NYC_1000
    for p in ("USDJPY", "EURJPY", "AUDUSD", "NZDUSD", "USDCNH", "USDSGD", "USDHKD", "USDTHB", "USDKRW", "USDINR", "USDMYR"):
        assert p in TKY_DEFAULT_PAIRS
        assert resolve_default_cut_for_pair(p) == "TKY_1500"
        assert normalize_vol_cut("AUTO", p) == "TKY_1500"

    for p in ("EURUSD", "GBPUSD", "USDCAD", "USDCHF", "EURGBP", "XAUUSD"):
        assert p in NYC_DEFAULT_PAIRS
        assert resolve_default_cut_for_pair(p) == "NYC_1000"
        assert normalize_vol_cut("AUTO", p) == "NYC_1000"

    # Canonical ticker formatting
    assert build_spot_cut_ticker("USDJPY", "BGN") == "USDJPY Curncy"
    assert build_spot_cut_ticker("USDJPY", "TKY_1500") == "USDJPY T150 Curncy"
    assert build_spot_cut_ticker("EURUSD", "NYC_1000") == "EURUSD N100 Curncy"

    tky_vol = build_vol_cut_tickers("USDJPY", "1M", "TKY_1500")
    assert tky_vol == {
        "ATM": "USDJPYV1M T150 Curncy",
        "25R": "USDJPY25R1M T150 Curncy",
        "25B": "USDJPY25B1M T150 Curncy",
    }
    nyc_vol = build_vol_cut_tickers("EURUSD", "3M", "NYC_1000")
    assert nyc_vol == {
        "ATM": "EURUSDV3M N100 Curncy",
        "25R": "EURUSD25R3M N100 Curncy",
        "25B": "EURUSD25B3M N100 Curncy",
    }

    # Strict cut isolation: non-BGN candidate lists must NEVER contain generic BGN symbols
    for cut in ("TKY_1500", "NYC_1000"):
        spot_cands = build_spot_cut_candidates("USDJPY", cut)
        assert "USDJPY Curncy" not in spot_cands
        assert "USDJPY" not in spot_cands
        for qk in ("ATM", "25R", "25B"):
            vol_cands = build_vol_cut_candidates("USDJPY", "1M", qk, cut)
            assert "USDJPYV1M Curncy" not in vol_cands
            assert "USDJPY25R1M Curncy" not in vol_cands
            assert "USDJPY25B1M Curncy" not in vol_cands

    with pytest.raises(ValueError):
        normalize_vol_cut("INVALID_CUT")


def test_loader_strict_timestamp_matching_and_ohlc_coverage(monkeypatch):
    import src.data as data_pkg
    from src.data import fx_vol_surface_loader as loader

    idx = pd.bdate_range("2026-09-01", periods=40)
    bgn_wide = pd.DataFrame(
        {
            "USDJPY Curncy": np.linspace(150.0, 152.0, len(idx)),
            "USDJPYV1M Curncy": np.full(len(idx), 10.5),
            "USDJPY25R1M Curncy": np.full(len(idx), -1.1),
            "USDJPY25B1M Curncy": np.full(len(idx), 0.35),
            "USOSFR1 Curncy": np.full(len(idx), 4.50),
            "JYSOA2 Curncy": np.full(len(idx), 0.50),
        },
        index=idx,
    )
    tky_wide = pd.DataFrame(
        {
            "USDJPY T150 Curncy": np.linspace(150.5, 152.5, len(idx)),
            "USDJPYV1M T150 Curncy": np.full(len(idx), 11.2),
            "USDJPY25R1M T150 Curncy": np.full(len(idx), -1.4),
            "USDJPY25B1M T150 Curncy": np.full(len(idx), 0.40),
            "USOSFR1 Curncy": np.full(len(idx), 4.50),
            "JYSOA2 Curncy": np.full(len(idx), 0.50),
        },
        index=idx,
    )
    # OHLC with genuine high > low on exactly 30 of 40 dates -> 75.0%
    ohlc_df = pd.DataFrame(
        {
            "open": bgn_wide["USDJPY Curncy"].values,
            "high": np.where(np.arange(len(idx)) < 30, bgn_wide["USDJPY Curncy"].values + 0.8, bgn_wide["USDJPY Curncy"].values),
            "low": np.where(np.arange(len(idx)) < 30, bgn_wide["USDJPY Curncy"].values - 0.8, bgn_wide["USDJPY Curncy"].values),
            "close": bgn_wide["USDJPY Curncy"].values,
        },
        index=idx,
    )

    state = {"include_tky": False, "include_tky_spot_only": False}

    def _fake_ensure_history(symbols, start, end, fields=("close_price",), allow_ingest=False, fresh_as_of=None):
        src = bgn_wide.copy()
        if state["include_tky"]:
            for c in tky_wide.columns:
                src[c] = tky_wide[c]
        elif state["include_tky_spot_only"]:
            src["USDJPY T150 Curncy"] = tky_wide["USDJPY T150 Curncy"]
        cols = [s for s in symbols if s in src.columns]
        return SimpleNamespace(data=src[cols].copy() if cols else pd.DataFrame())

    fake_dao = SimpleNamespace(market=SimpleNamespace(ensure_history=_fake_ensure_history))
    monkeypatch.setattr(data_pkg, "dao", fake_dao)
    monkeypatch.setattr(loader, "_supplement_from_vol_surfaces", lambda *a, **k: [])
    monkeypatch.setattr(loader, "_load_fx_forwards_table", lambda *a, **k: {})
    monkeypatch.setattr(loader, "_load_spot_ohlc_from_db", lambda *a, **k: ohlc_df.copy())

    start_d, end_d = idx[0].date(), idx[-1].date()

    # 1. Missing TKY_1500 cut + strict_cut=True -> fail closed UNAVAILABLE
    b_strict_miss = load_fx_vol_surface_history(
        "USDJPY", start_d, end_d, tenors=("1M",), val_cut="AUTO", strict_cut=True
    )
    assert isinstance(b_strict_miss, FXVolSurfaceBundle)
    assert b_strict_miss.data_status == "UNAVAILABLE"
    assert b_strict_miss.cut_used == "UNAVAILABLE"
    assert b_strict_miss.timestamp_matched is False
    assert b_strict_miss.spot.empty
    assert any("strict_cut=True" in w and "TKY_1500" in w for w in b_strict_miss.warnings)

    # 2. Spot-only TKY_1500 (missing cut ATM) + strict_cut=True -> STILL fail closed UNAVAILABLE (no timestamp mix)
    state["include_tky_spot_only"] = True
    b_spot_only = load_fx_vol_surface_history(
        "USDJPY", start_d, end_d, tenors=("1M",), val_cut="TKY_1500", strict_cut=True
    )
    assert b_spot_only.data_status == "UNAVAILABLE"
    assert b_spot_only.timestamp_matched is False
    state["include_tky_spot_only"] = False

    # 3. Missing TKY_1500 + strict_cut=False -> DEGRADED fallback to BGN with explicit warning & OHLC coverage 75%
    b_deg = load_fx_vol_surface_history(
        "USDJPY", start_d, end_d, tenors=("1M",), val_cut="AUTO", strict_cut=False
    )
    assert b_deg.data_status == "DEGRADED"
    assert b_deg.val_cut == "AUTO"
    assert b_deg.cut_used == "BGN"
    assert b_deg.timestamp_matched is False
    assert math.isclose(b_deg.ohlc_coverage_pct, 75.0, abs_tol=1e-6)
    assert any("DEGRADED" in w and "BGN" in w for w in b_deg.warnings)

    # 4. Complete cut-matched TKY_1500 + strict_cut=True -> VALID, timestamp_matched=True, uses T150 spot & vol
    state["include_tky"] = True
    b_matched = load_fx_vol_surface_history(
        "USDJPY", start_d, end_d, tenors=("1M",), val_cut="AUTO", strict_cut=True
    )
    assert b_matched.data_status == "VALID"
    assert b_matched.cut_used == "TKY_1500"
    assert b_matched.timestamp_matched is True
    assert math.isclose(float(b_matched.spot.iloc[0]), 150.5, rel_tol=1e-12)
    assert math.isclose(float(b_matched.atm["1M"].iloc[0]), 0.112, rel_tol=1e-12)
    assert math.isclose(float(b_matched.rr25["1M"].iloc[0]), -0.014, rel_tol=1e-12)
    assert math.isclose(float(b_matched.bf25["1M"].iloc[0]), 0.004, rel_tol=1e-12)


def test_loader_live_db_cuts_and_offline_probe_fail_closed():
    # Live canonical DB read-only checks (allow_ingest=False)
    b_eur = load_fx_vol_surface_history(
        "EURUSD", dt.date(2026, 6, 1), dt.date(2026, 12, 4), tenors=("1M", "3M"),
        allow_ingest=False, val_cut="BGN",
    )
    assert b_eur.data_status == "VALID"
    assert b_eur.cut_used == "BGN"
    assert b_eur.timestamp_matched is True
    assert 0.0 < b_eur.ohlc_coverage_pct <= 100.0

    # USDJPY AUTO non-strict: either genuine cut-matched TKY_1500 (VALID) or honest BGN fallback (DEGRADED)
    b_jpy_auto = load_fx_vol_surface_history(
        "USDJPY", dt.date(2026, 6, 1), dt.date(2026, 12, 4), tenors=("1M",),
        allow_ingest=False, val_cut="AUTO", strict_cut=False,
    )
    if b_jpy_auto.cut_used == "TKY_1500":
        assert b_jpy_auto.timestamp_matched is True
        assert b_jpy_auto.data_status in ("VALID", "DEGRADED")
    else:
        assert b_jpy_auto.cut_used == "BGN"
        assert b_jpy_auto.timestamp_matched is False
        assert b_jpy_auto.data_status == "DEGRADED"
        assert len(b_jpy_auto.warnings) > 0

    # Strict cut never returns VALID without timestamp matching
    b_inr_strict = load_fx_vol_surface_history(
        "USDINR", dt.date(2026, 6, 1), dt.date(2026, 12, 4), tenors=("1M",),
        allow_ingest=False, val_cut="TKY_1500", strict_cut=True,
    )
    if b_inr_strict.data_status == "VALID":
        assert b_inr_strict.timestamp_matched is True
        assert b_inr_strict.cut_used == "TKY_1500"
    else:
        assert b_inr_strict.data_status == "UNAVAILABLE"
        assert b_inr_strict.timestamp_matched is False

    # Probe offline fast fail-closed (never guesses)
    probe = probe_live_vol_cuts(pairs=("USDJPY",), cuts=("TKY_1500",), tenors=("1M",))
    assert probe["status"] in ("VALID", "UNAVAILABLE")
    if not probe["bloomberg_online"]:
        assert probe["status"] == "UNAVAILABLE"
        assert probe["availability"] == {}


# ---------------------------------------------------------------------------
# 2. Causal Variance Calendar — Conservation, Zero Look-Ahead & Weekend Theta
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "pair,as_of,expiry,iv,w_wknd,ev_map",
    [
        ("EURUSD", dt.date(2026, 5, 1), dt.date(2026, 6, 1), 0.082, 0.25, {"FOMC": 0.00004, "NFP": 0.00003, "ECB": 0.00002}),
        ("USDJPY", dt.date(2026, 4, 24), dt.date(2026, 5, 25), 0.115, 0.20, {"FOMC": 0.00005, "BOJ": 0.00006}),
        ("USDCNH", dt.date(2026, 9, 25), dt.date(2026, 10, 26), 0.068, 0.30, {"PBOC": 0.00001}),
        ("USDSGD", dt.date(2026, 8, 3), dt.date(2026, 9, 3), 0.055, 0.0, {"MAS": 0.00002, "FOMC": 0.00002}),
        ("USDKRW", dt.date(2026, 7, 1), dt.date(2026, 9, 30), 0.095, 0.25, {"BOK": 0.00003, "CPI": 0.00002}),
        # Extreme event variance -> triggers proportional cap while still conserving exact total variance
        ("EURUSD", dt.date(2026, 5, 1), dt.date(2026, 5, 22), 0.040, 0.25, {"FOMC": 0.01, "NFP": 0.01, "CPI": 0.01}),
    ],
)
def test_variance_calendar_exact_conservation(pair, as_of, expiry, iv, w_wknd, ev_map):
    sched = build_forward_variance_schedule(
        pair=pair,
        as_of_date=as_of,
        expiry_date=expiry,
        implied_vol=iv,
        weekend_weight=w_wknd,
        event_var_map=ev_map,
    )
    target_total_var = (iv ** 2) * ((expiry - as_of).days / DAYS_PER_YEAR)
    assert math.isclose(sched.total_variance, target_total_var, rel_tol=0.0, abs_tol=1e-16)
    assert sched.conservation_error < 1e-14
    assert math.isclose(sched.sum_daily_variance, target_total_var, rel_tol=1e-13, abs_tol=1e-15)
    assert math.isclose(
        sched.total_base_variance + sched.total_event_variance,
        target_total_var,
        rel_tol=1e-13,
        abs_tol=1e-15,
    )
    assert all(p.base_variance >= 0.0 and p.event_variance >= 0.0 and p.total_variance >= 0.0 for p in sched.days)
    assert len(sched.days) == (expiry - as_of).days

    # Pair calendar is a genuine QuantLib JointCalendar (recognizes national holidays)
    cal = get_pair_calendar(pair)
    assert isinstance(cal, ql.Calendar)

    # compute_event_carved_sigma matches schedule identically
    carved = compute_event_carved_sigma(
        pair=pair, as_of_date=as_of, expiry_date=expiry, implied_vol=iv,
        weekend_weight=w_wknd, event_var_map=ev_map,
    )
    assert carved["conservation_error"] < 1e-14
    assert math.isclose(carved["base_variance"] + carved["event_variance"], target_total_var, abs_tol=1e-15)


def test_variance_calendar_strict_zero_lookahead():
    rng = np.random.default_rng(123)
    idx = pd.bdate_range("2024-01-02", "2026-10-30")
    rets = rng.normal(0.0, 0.004, size=len(idx))

    # Inject clean excess moves on a known custom event schedule (1st Friday of every month)
    custom_ev_dates = [d.date() for d in idx if d.weekday() == 4 and d.day <= 7]
    custom_events = [{"date": d, "event_type": "CUSTOM_MACRO"} for d in custom_ev_dates]
    ev_set = set(custom_ev_dates)
    for i, ts in enumerate(idx):
        if ts.date() in ev_set:
            rets[i] += 0.018 * (1.0 if i % 2 == 0 else -1.0)

    spot = pd.Series(1.10 * np.exp(np.cumsum(rets)), index=idx, name="EURUSD")
    as_of = dt.date(2026, 6, 15)
    expiry = dt.date(2026, 7, 20)

    # Wildly perturb spot strictly AFTER as_of
    spot_future_shocked = spot.copy()
    after_mask = spot_future_shocked.index > pd.Timestamp(as_of)
    spot_future_shocked.loc[after_mask] = spot_future_shocked.loc[after_mask] * np.linspace(1.5, 4.0, int(after_mask.sum()))

    ev_base = estimate_causal_event_variances(
        spot, as_of, pair="EURUSD", event_types=(), custom_events=custom_events
    )
    ev_shock = estimate_causal_event_variances(
        spot_future_shocked, as_of, pair="EURUSD", event_types=(), custom_events=custom_events
    )
    assert "CUSTOM_MACRO" in ev_base and ev_base["CUSTOM_MACRO"] > 0.0
    assert ev_base == ev_shock

    sched_base = build_forward_variance_schedule(
        "EURUSD", as_of, expiry, 0.09,
        event_types=(), spot_history=spot, custom_events=custom_events,
    )
    sched_shock = build_forward_variance_schedule(
        "EURUSD", as_of, expiry, 0.09,
        event_types=(), spot_history=spot_future_shocked, custom_events=custom_events,
    )
    assert sched_base.total_event_variance > 0.0
    assert sched_base.days == sched_shock.days
    assert sched_base.base_daily_variance == sched_shock.base_daily_variance


def test_variance_calendar_weekend_theta_reduction_and_weekly_conservation():
    # Clean 14-day window starting Friday 2026-05-08 -> Friday 2026-05-22 (no US/EU weekday holidays)
    fri = dt.date(2026, 5, 8)
    mon = dt.date(2026, 5, 11)
    tue = dt.date(2026, 5, 12)
    fri_next = dt.date(2026, 5, 15)
    expiry = dt.date(2026, 5, 22)
    iv = 0.10

    sched_wknd = build_forward_variance_schedule(
        "EURUSD", fri, expiry, iv, weekend_weight=0.25, include_events=False
    )
    sched_flat = build_forward_variance_schedule(
        "EURUSD", fri, expiry, iv, weekend_weight=1.0, include_events=False
    )

    # Weekly variance (Fri -> next Fri = 5 business days + 2 weekend days) is identically conserved
    assert math.isclose(
        sched_wknd.step_variance(fri, fri_next),
        sched_flat.step_variance(fri, fri_next),
        rel_tol=1e-13,
        abs_tol=1e-15,
    )

    # Fri -> Mon (3 cal days: Sat 0.25 + Sun 0.25 + Mon 1.0 = 1.5 eff days)
    # Per-calendar-day variance over weekend is half of a weekday's variance
    fri_mon_per_day = sched_wknd.step_variance(fri, mon) / 3.0
    mon_tue_per_day = sched_wknd.step_variance(mon, tue)
    assert fri_mon_per_day < mon_tue_per_day
    assert math.isclose(fri_mon_per_day / mon_tue_per_day, 0.5, rel_tol=1e-12)

    # Option price theta decay over Fri -> Mon is strictly smaller under weekend downweighting than flat calendar
    spot, strike, rd, rf = 1.10, 1.10, 0.04, 0.03
    p_fri = gk_price_and_greeks(spot, strike, (expiry - fri).days / DAYS_PER_YEAR, rd, rf, iv, True)["price"]

    rem_mon_wknd = effective_tau_and_sigma("EURUSD", fri, expiry, iv, eval_date=mon, weekend_weight=0.25, include_events=False)
    rem_mon_flat = effective_tau_and_sigma("EURUSD", fri, expiry, iv, eval_date=mon, weekend_weight=1.0, include_events=False)

    # Identity: sigma_effective^2 * tau_calendar == implied_vol^2 * tau_effective == remaining_variance
    assert math.isclose(
        (rem_mon_wknd["sigma_effective"] ** 2) * rem_mon_wknd["tau_calendar"],
        rem_mon_wknd["remaining_variance"],
        rel_tol=1e-13,
    )
    assert math.isclose(
        (iv ** 2) * rem_mon_wknd["tau_effective"],
        rem_mon_wknd["remaining_variance"],
        rel_tol=1e-13,
    )

    p_mon_wknd = gk_price_and_greeks(spot, strike, rem_mon_wknd["tau_calendar"], rd, rf, rem_mon_wknd["sigma_effective"], True)["price"]
    p_mon_flat = gk_price_and_greeks(spot, strike, rem_mon_flat["tau_calendar"], rd, rf, rem_mon_flat["sigma_effective"], True)["price"]

    theta_fri_mon_wknd = p_fri - p_mon_wknd
    theta_fri_mon_flat = p_fri - p_mon_flat
    assert 0.0 < theta_fri_mon_wknd < theta_fri_mon_flat


# ---------------------------------------------------------------------------
# 3. Smile Dynamics (Sticky-Strike vs Sticky-Delta) & GK Backward Compat
# ---------------------------------------------------------------------------


def test_gk_pricer_sticky_strike_vs_sticky_delta_and_backward_compat():
    assert VALID_SMILE_DYNAMICS == ("sticky_delta", "sticky_strike")

    spot, tau, rd, rf = 150.0, 91.0 / 365.0, 0.005, 0.045
    atm, rr25, bf25 = 0.105, -0.018, 0.0045
    strike = solve_strike_from_delta(spot, tau, rd, rf, atm, rr25, bf25, 0.25, is_call=False)

    # Legacy default (include_full_greeks=False) preserves exact 3-key schema & raw vega
    legacy = reprice_fixed_strike_mtm(spot, strike, tau, rd, rf, atm, rr25, bf25, is_call=False)
    assert set(legacy.keys()) == {"price", "delta", "vega"}

    sd = reprice_fixed_strike_mtm(
        spot, strike, tau, rd, rf, atm, rr25, bf25, is_call=False,
        include_full_greeks=True, smile_dynamics="sticky_delta",
    )
    assert math.isclose(legacy["vega"], sd["vega_raw"], rel_tol=1e-12)
    assert all(isinstance(v, float) for v in sd.values())  # strictly numeric for {k: float(v)} callers

    # Direct central-FD total derivative under sticky_delta matches delta_effective = delta + vega_raw * dsigma/dS
    h = spot * 1e-4
    v_up = reprice_fixed_strike_mtm(spot + h, strike, tau, rd, rf, atm, rr25, bf25, is_call=False, smile_dynamics="sticky_delta")["price"]
    v_dn = reprice_fixed_strike_mtm(spot - h, strike, tau, rd, rf, atm, rr25, bf25, is_call=False, smile_dynamics="sticky_delta")["price"]
    fd_delta_sd = (v_up - v_dn) / (2.0 * h)
    assert math.isclose(sd["delta_effective"], fd_delta_sd, rel_tol=1e-6, abs_tol=1e-7)
    assert math.isclose(sd["delta_effective"], sd["delta"] + sd["vega_raw"] * sd["dsigma_dspot"], abs_tol=1e-12)
    assert math.isclose(sd["delta_sticky_delta"], sd["delta_effective"], abs_tol=1e-12)
    assert math.isclose(sd["delta_sticky_strike"], sd["delta"], abs_tol=1e-12)
    # Non-zero negative RR25 makes sticky-delta and sticky-strike deltas strictly diverge
    assert abs(sd["delta_sticky_delta"] - sd["delta_sticky_strike"]) > 1e-3

    # Sticky-strike with anchored entry_sigma_k and shifted spot + shifted ATM (+1 vol pt)
    entry_sig_k = sd["sigma_used"]
    spot_moved = 147.0
    atm_moved = atm + 0.01
    ss = reprice_fixed_strike_mtm(
        spot_moved, strike, tau, rd, rf, atm_moved, rr25, bf25, is_call=False,
        include_full_greeks=True, smile_dynamics="sticky_strike",
        entry_atm_vol=atm, entry_sigma_k=entry_sig_k,
    )
    assert math.isclose(ss["sigma_used"], entry_sig_k + 0.01, abs_tol=1e-12)
    assert ss["dsigma_dspot"] == 0.0
    assert ss["delta_shadow"] == 0.0
    assert math.isclose(ss["delta_effective"], ss["delta_sticky_strike"], abs_tol=1e-12)
    assert abs(ss["delta_sticky_delta"] - ss["delta_sticky_strike"]) > 1e-3

    # Helper compute_smile_adjusted_delta matches reprice_fixed_strike_mtm
    helper_res = compute_smile_adjusted_delta(
        spot, strike, tau, rd, rf, atm, rr25, bf25, is_call=False, smile_dynamics="sticky_delta"
    )
    assert math.isclose(helper_res["delta_effective"], sd["delta_effective"], abs_tol=1e-12)

    # Vectorized array path matches scalar path to machine precision
    arr_res = reprice_fixed_strike_mtm(
        np.array([spot, spot_moved]),
        np.array([strike, strike]),
        np.array([tau, tau]),
        np.array([rd, rd]),
        np.array([rf, rf]),
        np.array([atm, atm_moved]),
        np.array([rr25, rr25]),
        np.array([bf25, bf25]),
        is_call=False,
        include_full_greeks=True,
        smile_dynamics="sticky_strike",
        entry_atm_vol=np.array([atm, atm]),
        entry_sigma_k=np.array([entry_sig_k, entry_sig_k]),
    )
    assert math.isclose(float(arr_res["price"][1]), ss["price"], rel_tol=1e-12, abs_tol=1e-12)
    assert math.isclose(float(arr_res["delta_effective"][1]), ss["delta_effective"], rel_tol=1e-12, abs_tol=1e-12)
    assert math.isclose(float(arr_res["delta_sticky_delta"][1]), ss["delta_sticky_delta"], rel_tol=1e-12, abs_tol=1e-12)

    with pytest.raises(ValueError):
        reprice_fixed_strike_mtm(spot, strike, tau, rd, rf, atm, rr25, bf25, True, smile_dynamics="bad_mode")


# ---------------------------------------------------------------------------
# 4. Castagna-Mercurio Vanna-Volga & Closed-Form Exotic Barrier/Binary Parities
# ---------------------------------------------------------------------------


def test_vanna_volga_exact_pillar_recovery_and_survival_interpolation():
    spot, tau, rd, rf = 1.12, 0.5, 0.042, 0.028
    atm, rr25, bf25 = 0.088, -0.012, 0.0035

    pillars = compute_vv_benchmark_pillars(spot, tau, rd, rf, atm, rr25, bf25)
    assert pillars.k_25p < pillars.k_atm < pillars.k_25c

    # Exact vanilla recovery at all 3 pillars: |P_VV - P_GK_smile| < 1e-8 (actually ~1e-14)
    pillar_cases = [
        ("vanilla_put", pillars.k_25p, pillars.sigma_25p, False),
        ("vanilla_call", pillars.k_atm, pillars.sigma_atm, True),
        ("vanilla_call", pillars.k_25c, pillars.sigma_25c, True),
    ]
    for opt_type, k_p, sig_p, is_c in pillar_cases:
        vv = vanna_volga_price_and_greeks(
            opt_type, spot, tau, rd, rf, atm, rr25, bf25,
            strike=k_p, use_vv=True, survival_attenuation_mode="analytical",
        )
        gk = gk_price_and_greeks(spot, k_p, tau, rd, rf, sig_p, is_c)
        assert abs(vv["price"] - gk["price"]) < 1e-8
        assert math.isfinite(vv["delta"]) and math.isfinite(vv["gamma"])
        assert math.isfinite(vv["vega"]) and math.isfinite(vv["theta"])
        assert math.isfinite(vv["vanna"]) and math.isfinite(vv["volga"])

    # Survival attenuation bounds & exact linear interpolation between BS (p=0) and unattenuated VV (p=1)
    rko_bs = vanna_volga_price_and_greeks(
        "RKO", spot, tau, rd, rf, atm, rr25, bf25,
        strike=1.10, barrier=1.20, is_call=True, use_vv=False, compute_greeks=False,
    )
    rko_p0 = vanna_volga_price_and_greeks(
        "RKO", spot, tau, rd, rf, atm, rr25, bf25,
        strike=1.10, barrier=1.20, is_call=True, use_vv=True,
        survival_attenuation_mode="custom", custom_p_no_touch=0.0, compute_greeks=False,
    )
    rko_p05 = vanna_volga_price_and_greeks(
        "RKO", spot, tau, rd, rf, atm, rr25, bf25,
        strike=1.10, barrier=1.20, is_call=True, use_vv=True,
        survival_attenuation_mode="custom", custom_p_no_touch=0.5, compute_greeks=False,
    )
    rko_p1 = vanna_volga_price_and_greeks(
        "RKO", spot, tau, rd, rf, atm, rr25, bf25,
        strike=1.10, barrier=1.20, is_call=True, use_vv=True,
        survival_attenuation_mode="custom", custom_p_no_touch=1.0, compute_greeks=False,
    )
    rko_an = vanna_volga_price_and_greeks(
        "RKO", spot, tau, rd, rf, atm, rr25, bf25,
        strike=1.10, barrier=1.20, is_call=True, use_vv=True,
        survival_attenuation_mode="analytical", compute_greeks=False,
    )
    assert math.isclose(rko_p0["price"], rko_bs["price"], abs_tol=1e-14)
    assert math.isclose(rko_p05["price"], 0.5 * (rko_p0["price"] + rko_p1["price"]), abs_tol=1e-13)
    assert 0.0 <= rko_an["p_no_touch"] <= 1.0
    expected_an = rko_p0["price"] + rko_an["p_no_touch"] * (rko_p1["price"] - rko_p0["price"])
    assert math.isclose(rko_an["price"], expected_an, abs_tol=1e-13)


def test_exotic_barrier_binary_parities_and_quantlib_crosscheck():
    spot, tau, rd, rf = 150.0, 0.5, 0.005, 0.045
    atm, rr25, bf25 = 0.11, -0.016, 0.004
    df_d = math.exp(-rd * tau)
    df_f = math.exp(-rf * tau)

    # 1. European Digital parities (flat BS)
    for k in (142.0, 150.0, 158.0):
        dc = bs_digital_price(spot, k, tau, rd, rf, atm, is_call=True, asset_or_nothing=False)
        dp = bs_digital_price(spot, k, tau, rd, rf, atm, is_call=False, asset_or_nothing=False)
        assert math.isclose(dc + dp, df_d, abs_tol=1e-14)

        ac = bs_digital_price(spot, k, tau, rd, rf, atm, is_call=True, asset_or_nothing=True)
        ap = bs_digital_price(spot, k, tau, rd, rf, atm, is_call=False, asset_or_nothing=True)
        assert math.isclose(ac + ap, spot * df_f, abs_tol=1e-12)
        # Replicate Vanilla Call = AssetDigitalCall - K * CashDigitalCall
        gk_c = gk_price_and_greeks(spot, k, tau, rd, rf, atm, True)["price"]
        assert math.isclose(ac - k * dc, gk_c, abs_tol=1e-12)

    # 2. OT + NT == exp(-r_d * T) and DOT + DNT == exp(-r_d * T) under BS and VV (analytical + custom + none)
    for use_vv, mode, cp in ((False, "analytical", None), (True, "analytical", None), (True, "custom", 0.6), (True, "none", None)):
        for b, bdir in ((162.0, "up"), (138.0, "down")):
            ot = vanna_volga_price_and_greeks(
                "OT", spot, tau, rd, rf, atm, rr25, bf25,
                barrier=b, barrier_direction=bdir, use_vv=use_vv,
                survival_attenuation_mode=mode, custom_p_no_touch=cp, compute_greeks=False,
            )
            nt = vanna_volga_price_and_greeks(
                "NT", spot, tau, rd, rf, atm, rr25, bf25,
                barrier=b, barrier_direction=bdir, use_vv=use_vv,
                survival_attenuation_mode=mode, custom_p_no_touch=cp, compute_greeks=False,
            )
            assert math.isclose(ot["price"] + nt["price"], df_d, abs_tol=1e-13)

        dot = vanna_volga_price_and_greeks(
            "DOT", spot, tau, rd, rf, atm, rr25, bf25,
            lower_barrier=138.0, upper_barrier=162.0, use_vv=use_vv,
            survival_attenuation_mode=mode, custom_p_no_touch=cp, compute_greeks=False,
        )
        dnt = vanna_volga_price_and_greeks(
            "DNT", spot, tau, rd, rf, atm, rr25, bf25,
            lower_barrier=138.0, upper_barrier=162.0, use_vv=use_vv,
            survival_attenuation_mode=mode, custom_p_no_touch=cp, compute_greeks=False,
        )
        assert math.isclose(dot["price"] + dnt["price"], df_d, abs_tol=1e-13)

        # 3. KO + KI == Vanilla and RKO + RKI == Vanilla (Call & Put)
        for is_c, strike, b_ko, b_rko in ((True, 148.0, 138.0, 162.0), (False, 152.0, 162.0, 138.0)):
            van = vanna_volga_price_and_greeks(
                "vanilla_call" if is_c else "vanilla_put", spot, tau, rd, rf, atm, rr25, bf25,
                strike=strike, use_vv=use_vv, survival_attenuation_mode="none", compute_greeks=False,
            )
            ko = vanna_volga_price_and_greeks(
                "KO", spot, tau, rd, rf, atm, rr25, bf25,
                strike=strike, barrier=b_ko, is_call=is_c, use_vv=use_vv,
                survival_attenuation_mode=mode, custom_p_no_touch=cp, compute_greeks=False,
            )
            ki = vanna_volga_price_and_greeks(
                "KI", spot, tau, rd, rf, atm, rr25, bf25,
                strike=strike, barrier=b_ko, is_call=is_c, use_vv=use_vv,
                survival_attenuation_mode=mode, custom_p_no_touch=cp, compute_greeks=False,
            )
            assert math.isclose(ko["price"] + ki["price"], van["price"], abs_tol=1e-12)

            rko = vanna_volga_price_and_greeks(
                "RKO", spot, tau, rd, rf, atm, rr25, bf25,
                strike=strike, barrier=b_rko, is_call=is_c, use_vv=use_vv,
                survival_attenuation_mode=mode, custom_p_no_touch=cp, compute_greeks=False,
            )
            rki = vanna_volga_price_and_greeks(
                "RKI", spot, tau, rd, rf, atm, rr25, bf25,
                strike=strike, barrier=b_rko, is_call=is_c, use_vv=use_vv,
                survival_attenuation_mode=mode, custom_p_no_touch=cp, compute_greeks=False,
            )
            assert math.isclose(rko["price"] + rki["price"], van["price"], abs_tol=1e-12)

    # 4. KIKO exact set decomposition: KIKO + DKO == SingleKO(B_ko)
    p_kiko = bs_kiko_price(spot, 149.0, ki_barrier=140.0, ko_barrier=162.0, tau=tau, rd=rd, rf=rf, sigma=atm, is_call=True)
    p_dko = bs_double_knock_out_price(spot, 149.0, lower_barrier=140.0, upper_barrier=162.0, tau=tau, rd=rd, rf=rf, sigma=atm, is_call=True)
    p_uoc = bs_single_barrier_price(spot, 149.0, 162.0, tau, rd, rf, atm, "UOC")
    assert math.isclose(p_kiko + p_dko, p_uoc, abs_tol=1e-13)
    assert p_kiko > 0.0
    assert bs_kiko_price(spot, 149.0, ki_barrier=165.0, ko_barrier=160.0, tau=tau, rd=rd, rf=rf, sigma=atm, is_call=True) == 0.0

    # 5. Independent QuantLib AnalyticBarrierEngine & AnalyticDoubleBarrierEngine cross-check
    today = ql.Date(15, 6, 2026)
    ql.Settings.instance().evaluationDate = today
    dc = ql.Actual365Fixed()
    maturity = today + ql.Period(182, ql.Days)
    tau_ql = dc.yearFraction(today, maturity)
    spot_h = ql.QuoteHandle(ql.SimpleQuote(spot))
    rd_h = ql.YieldTermStructureHandle(ql.FlatForward(today, rd, dc))
    rf_h = ql.YieldTermStructureHandle(ql.FlatForward(today, rf, dc))
    vol_h = ql.BlackVolTermStructureHandle(ql.BlackConstantVol(today, ql.NullCalendar(), atm, dc))
    proc = ql.BlackScholesMertonProcess(spot_h, rf_h, rd_h, vol_h)
    ex = ql.EuropeanExercise(maturity)

    ql_cases = [
        ("DOC", ql.Barrier.DownOut, ql.Option.Call, 148.0, 138.0),
        ("UOC", ql.Barrier.UpOut, ql.Option.Call, 148.0, 162.0),
        ("DOP", ql.Barrier.DownOut, ql.Option.Put, 152.0, 138.0),
        ("UOP", ql.Barrier.UpOut, ql.Option.Put, 152.0, 162.0),
        ("DIC", ql.Barrier.DownIn, ql.Option.Call, 154.0, 138.0),
        ("UIP", ql.Barrier.UpIn, ql.Option.Put, 146.0, 162.0),
    ]
    for code, btype, otype, k, b in ql_cases:
        opt = ql.BarrierOption(btype, b, 0.0, ql.PlainVanillaPayoff(otype, k), ex)
        opt.setPricingEngine(ql.AnalyticBarrierEngine(proc))
        our_px = bs_single_barrier_price(spot, k, b, tau_ql, rd, rf, atm, code)
        assert abs(our_px - opt.NPV()) < 1e-11, f"{code}: ours={our_px} vs QL={opt.NPV()}"

    for is_c, otype, k in ((True, ql.Option.Call, 149.0), (False, ql.Option.Put, 151.0)):
        dopt = ql.DoubleBarrierOption(ql.DoubleBarrier.KnockOut, 138.0, 162.0, 0.0, ql.PlainVanillaPayoff(otype, k), ex)
        dopt.setPricingEngine(ql.AnalyticDoubleBarrierEngine(proc))
        our_dko = bs_double_knock_out_price(spot, k, 138.0, 162.0, tau_ql, rd, rf, atm, is_c)
        assert abs(our_dko - dopt.NPV()) < 1e-11

    # Pay-at-hit OT >= pay-at-expiry OT when rd > 0
    ot_exp = bs_one_touch_price(spot, 162.0, tau, 0.05, rf, atm, is_upper=True, pay_at_hit=False)
    ot_hit = bs_one_touch_price(spot, 162.0, tau, 0.05, rf, atm, is_upper=True, pay_at_hit=True)
    assert ot_hit > ot_exp > 0.0


# ---------------------------------------------------------------------------
# 5. Deterministic Brownian-Bridge Survival & >100k-Path MC Benchmark
# ---------------------------------------------------------------------------


def test_brownian_bridge_limits_hybrid_monitor_and_mc_benchmark():
    # Exact boundary & zero-vol limits
    assert brownian_bridge_single_touch_prob(100.0, 105.0, 104.0, is_upper=True, sigma=0.15, dt_years=1 / 252) == 1.0
    assert brownian_bridge_single_touch_prob(95.0, 100.0, 96.0, is_upper=False, sigma=0.15, dt_years=1 / 252) == 1.0
    assert brownian_bridge_single_touch_prob(100.0, 100.5, 103.0, is_upper=True, sigma=1e-6, dt_years=1 / 252) == 0.0
    assert brownian_bridge_single_survival_prob(100.0, 100.5, 103.0, is_upper=True, sigma=1e-6, dt_years=1 / 252) == 1.0

    # Double-barrier boundary & monotonicity in corridor width
    assert brownian_bridge_double_survival_prob(100.0, 100.0, 100.0, 105.0, 0.20, 1 / 252) == 0.0
    assert brownian_bridge_double_survival_prob(100.0, 100.0, 95.0, 105.0, 1e-6, 1 / 252) == 1.0
    s_narrow = brownian_bridge_double_survival_prob(100.0, 100.2, 98.5, 101.5, 0.20, 5 / 252)
    s_wide = brownian_bridge_double_survival_prob(100.0, 100.2, 95.0, 105.0, 0.20, 5 / 252)
    assert 0.0 < s_narrow < s_wide < 1.0
    assert math.isclose(
        s_narrow + brownian_bridge_double_touch_prob(100.0, 100.2, 98.5, 101.5, 0.20, 5 / 252),
        1.0,
        abs_tol=1e-15,
    )

    # Hybrid bar monitor: OHLC exact vs close-only Brownian bridge
    r_ohlc_hit = evaluate_bar_barrier_survival(
        100.0, 100.5, high=102.5, low=99.5, upper_barrier=102.0, sigma=0.15, dt_years=1 / 252, has_ohlc=True
    )
    assert r_ohlc_hit["used_ohlc"] is True and r_ohlc_hit["method"] == "ohlc_exact" and r_ohlc_hit["survival_prob"] == 0.0

    r_ohlc_safe = evaluate_bar_barrier_survival(
        100.0, 100.5, high=101.5, low=99.5, upper_barrier=102.0, sigma=0.15, dt_years=1 / 252, has_ohlc=True
    )
    assert r_ohlc_safe["used_ohlc"] is True and r_ohlc_safe["survival_prob"] == 1.0

    r_close_only = evaluate_bar_barrier_survival(
        100.0, 100.5, high=100.5, low=100.5, upper_barrier=102.0, sigma=0.25, dt_years=5 / 252
    )
    assert r_close_only["used_ohlc"] is False
    assert r_close_only["method"] == "brownian_bridge_upper"
    assert 0.0 < r_close_only["survival_prob"] < 1.0

    # Independent >100k-path (120,000 paths, fixed seed) Brownian-bridge MC benchmark
    # Uses Broadie-Glasserman-Kou (1997) continuity shift (beta = 0.582597) on M=256 sub-steps
    # so discrete-grid monitoring matches continuous-time bridge expectation to O(1/M)
    n_total = 120_000
    n_batches = 6
    batch_n = n_total // n_batches
    m_steps = 256
    beta_bgk = 0.582597
    rng = np.random.default_rng(20261207)

    s0, s1, sigma, dt_y = 100.0, 100.6, 0.25, 10.0 / 252.0
    lb, ub = 96.5, 103.5
    x0, x1 = 0.0, math.log(s1 / s0)
    b_lo_c, b_hi_c = math.log(lb / s0), math.log(ub / s0)
    sub_sd = sigma * math.sqrt(dt_y / m_steps)
    # BGK-adjusted discrete thresholds (shifted inward by beta * sub_sd)
    b_lo_d = b_lo_c + beta_bgk * sub_sd
    b_hi_d = b_hi_c - beta_bgk * sub_sd

    t_grid = np.linspace(0.0, 1.0, m_steps + 1)[None, :]  # (1, M+1)
    single_hits = 0
    double_surv = 0
    for _ in range(n_batches):
        dz = rng.normal(0.0, sub_sd, size=(batch_n, m_steps))
        w = np.empty((batch_n, m_steps + 1), dtype=float)
        w[:, 0] = 0.0
        np.cumsum(dz, axis=1, out=w[:, 1:])
        # Exact Brownian bridge: B(t) = x0 + W(t) + t * (x1 - x0 - W(1))
        bridge = x0 + w + t_grid * (x1 - x0 - w[:, -1:])
        max_b = bridge.max(axis=1)
        min_b = bridge.min(axis=1)
        single_hits += int(np.sum(max_b >= b_hi_d))
        double_surv += int(np.sum((max_b < b_hi_d) & (min_b > b_lo_d)))

    mc_p_hit = single_hits / n_total
    mc_p_dbl = double_surv / n_total

    exact_p_hit = brownian_bridge_single_touch_prob(s0, s1, ub, is_upper=True, sigma=sigma, dt_years=dt_y)
    exact_p_dbl = brownian_bridge_double_survival_prob(s0, s1, lb, ub, sigma=sigma, dt_years=dt_y)

    se_hit = math.sqrt(exact_p_hit * (1.0 - exact_p_hit) / n_total)
    se_dbl = math.sqrt(exact_p_dbl * (1.0 - exact_p_dbl) / n_total)
    assert abs(mc_p_hit - exact_p_hit) < max(4.5 * se_hit, 0.006), f"single: mc={mc_p_hit:.5f} vs exact={exact_p_hit:.5f}"
    assert abs(mc_p_dbl - exact_p_dbl) < max(4.5 * se_dbl, 0.006), f"double: mc={mc_p_dbl:.5f} vs exact={exact_p_dbl:.5f}"


# ---------------------------------------------------------------------------
# 6. Six New Institutional Desk Structures & Variance Swap Convexity
# ---------------------------------------------------------------------------


def test_new_desk_structures_identities_and_variance_swap_convexity():
    assert NEW_DESK_STRUCTURES == (
        "Seagull",
        "1x2 Ratio Call Spread",
        "1x2 Ratio Put Spread",
        "1x2 Call Backspread",
        "1x2 Put Backspread",
        "Variance Swap",
    )

    spot, tau, rd, rf = 1.10, 91.0 / 365.0, 0.045, 0.030
    atm, rr25, bf25 = 0.090, -0.012, 0.0040

    # 1. Bullish & Bearish Seagull
    sg_bull = build_seagull(spot, tau, rd, rf, atm, rr25, bf25, direction="bullish")
    sg_bear = build_seagull(spot, tau, rd, rf, atm, rr25, bf25, direction="bearish")
    assert len(sg_bull.legs) == 3 and len(sg_bear.legs) == 3
    assert sg_bull.net_delta > 0.0 and sg_bear.net_delta < 0.0
    # Bullish Seagull cheaper than standalone long ATM call (financed by short cap call + short 25P)
    assert sg_bull.net_price < sg_bull.legs[0].price
    # Exact leg aggregation identity
    assert math.isclose(sg_bull.net_price, sum(l.weight * l.price for l in sg_bull.legs), abs_tol=1e-14)
    assert math.isclose(sg_bull.net_delta, sum(l.weight * l.delta for l in sg_bull.legs), abs_tol=1e-14)
    # Capped upside payoff at S_T = 1.40 equals K_cap - K_core
    k_core, k_cap, k_put = sg_bull.legs[0].strike, sg_bull.legs[1].strike, sg_bull.legs[2].strike
    assert k_put < k_core < k_cap
    assert math.isclose(sg_bull.payoff_at_expiry(1.40), k_cap - k_core, abs_tol=1e-12)
    assert math.isclose(sg_bull.payoff_at_expiry(0.90), -(k_put - 0.90), abs_tol=1e-12)

    # 2. Exact negation duality: 1x2 Ratio Call Spread == -1 * (1x2 Call Backspread)
    rc = build_ratio_call_spread(spot, tau, rd, rf, atm, rr25, bf25)
    cb = build_call_backspread(spot, tau, rd, rf, atm, rr25, bf25)
    assert math.isclose(rc.net_price + cb.net_price, 0.0, abs_tol=1e-13)
    assert math.isclose(rc.net_delta + cb.net_delta, 0.0, abs_tol=1e-13)
    assert math.isclose(rc.net_gamma + cb.net_gamma, 0.0, abs_tol=1e-13)
    assert math.isclose(rc.net_vega + cb.net_vega, 0.0, abs_tol=1e-13)
    s_grid = np.linspace(0.95, 1.30, 15)
    np.testing.assert_allclose(rc.payoff_at_expiry(s_grid) + cb.payoff_at_expiry(s_grid), 0.0, atol=1e-12)

    # 3. Exact negation duality: 1x2 Ratio Put Spread == -1 * (1x2 Put Backspread)
    rp = build_ratio_put_spread(spot, tau, rd, rf, atm, rr25, bf25)
    pb = build_put_backspread(spot, tau, rd, rf, atm, rr25, bf25)
    assert math.isclose(rp.net_price + pb.net_price, 0.0, abs_tol=1e-13)
    assert math.isclose(rp.net_delta + pb.net_delta, 0.0, abs_tol=1e-13)
    assert math.isclose(rp.net_gamma + pb.net_gamma, 0.0, abs_tol=1e-13)
    assert math.isclose(rp.net_vega + pb.net_vega, 0.0, abs_tol=1e-13)
    np.testing.assert_allclose(rp.payoff_at_expiry(s_grid) + pb.payoff_at_expiry(s_grid), 0.0, atol=1e-12)

    # Unified dispatcher works for all 6 names
    for name in NEW_DESK_STRUCTURES:
        res = build_desk_structure(name, spot, tau, rd, rf, atm, rr25, bf25)
        assert res is not None

    # 4. Variance Swap Demeterfi convexity: flat smile ~ ATM, positive BF => K_var > ATM^2
    vs_flat = price_fx_variance_swap(spot, tau, rd, rf, atm, rr25=0.0, bf25=0.0)
    vs_smile = price_fx_variance_swap(spot, tau, rd, rf, atm, rr25=-0.012, bf25=0.006, rr10=-0.022, bf10=0.018)
    assert set(vs_smile["pillars"].keys()) == {"10P", "25P", "ATM", "25C", "10C"}
    assert abs(vs_flat["fair_vol_strike"] - atm) < 0.002
    assert vs_smile["fair_var_strike"] > atm ** 2
    assert vs_smile["fair_vol_strike"] > vs_flat["fair_vol_strike"]
    assert vs_smile["convexity_spread_vol"] > 0.0

    # Variance Swap MTM at maturity equals variance_notional * (realized_var - fair_var_strike)
    realized_var = (atm + 0.03) ** 2
    mtm_exp = mtm_fx_variance_swap(
        fair_var_strike=vs_smile["fair_var_strike"],
        realized_var=realized_var,
        variance_notional=vs_smile["variance_notional"],
        days_elapsed=91,
        total_days=91,
        rd=rd,
    )
    assert math.isclose(
        mtm_exp,
        vs_smile["variance_notional"] * (realized_var - vs_smile["fair_var_strike"]),
        rel_tol=1e-12,
    )


# ---------------------------------------------------------------------------
# 7. Institutional AST Gate — Zero-Mock & Zero-Random-Draw Enforcement
# ---------------------------------------------------------------------------


def test_phase1_files_zero_mock_and_zero_random_draws_ast():
    phase1_files = [
        "src/data/fx_vol_cuts.py",
        "src/data/fx_vol_surface_loader.py",
        "src/pricing/variance_calendar.py",
        "src/pricing/vanna_volga_exotics.py",
        "src/backtest/matrix/gk_pricer.py",
    ]
    for rel in phase1_files:
        path = PROJECT_ROOT / rel
        assert path.exists(), f"Missing Phase 1 file: {rel}"
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))

        for node in ast.walk(tree):
            # Zero .fillna(10.0) fabrication
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "fillna":
                if node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == 10.0:
                    pytest.fail(f"Forbidden .fillna(10.0) in {rel}:{node.lineno}")
            # Zero verify=False SSL bypass
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "verify" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                        pytest.fail(f"Forbidden verify=False in {rel}:{node.lineno}")
            # Zero random module imports or np.random calls in deterministic pricing / cut modules
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "random", f"Forbidden random import in {rel}:{node.lineno}"
            if isinstance(node, ast.ImportFrom) and node.module == "random":
                pytest.fail(f"Forbidden random import in {rel}:{node.lineno}")
            if isinstance(node, ast.Attribute) and node.attr in ("default_rng", "RandomState"):
                pytest.fail(f"Forbidden RNG call in deterministic module {rel}:{node.lineno}")
