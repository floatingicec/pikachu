"""
TDD regression suite for FX forward points turn estimation remediation.

Covers:
1. US Fedwire FX settlement calendar (removing NYSE Good Friday, adding Columbus/Veterans Day,
   Saturday-open rule, keeping 2021-12-31 open) while retaining Good Friday for EU/UK/HK/SG.
2. USDJPY March 2024 JP-Fiscal-Year-End alignment & realized negative jump sign.
3. QuantLib 2018-2023 holiday backfill for all 7 core regions (US, EU, UK, JP, CN, HK, SG).
4. Tenor-aware short-tenor value windows (ON, TN, SN) and deep-series selection (CNHON vs CNHTN).
5. Synthetic constant-ratio / sign-inverted fx_forwards rejection (Zero-Mock rule).
6. Strict causal guard in predict_turn (no future analog leakage).
7. Fixed _HIST_CACHE population and types-filter isolation in measure_historical_turns.
8. Causal backward baseline carry estimation vs opt-in symmetric window.
9. Empirical-Bayes shrinkage (default half_life_years=3.0, prior_weight=2.0) and opt-outs.
10. Unified turn_days vs accrual_days denominator option and accrual_jump_rate_bps column.
11. Signature-specific turn non-fallback to generic Quarter-End.
12. Minor Seasonality/Tax-Fiscal turn slope-contamination flagging & 1W/1M stripping gate.
"""
from __future__ import annotations

import datetime as dt
import inspect

import numpy as np
import pandas as pd
import pytest

from src.pricing.turn_predictor import TurnPredictor
from src.strategies import turn_detector as td
from src.strategies.turn_detector import (
    HOLIDAYS_BY_REGION,
    add_joint_business_days,
    get_holidays_for_regions,
    get_spot_date,
    get_tn_value_window,
    last_joint_business_day_of_month,
)


def _usdjpy_mar2024_series() -> tuple[pd.Series, pd.Series]:
    """Verified canonical Bloomberg JPYTN and USDJPY quotes around March 2024 JP FYE."""
    rows = [
        ("2024-03-11", -2.250, 146.95),
        ("2024-03-12", -2.260, 147.60),
        ("2024-03-13", -2.255, 147.75),
        ("2024-03-14", -6.780, 148.30),  # 3d weekend roll
        ("2024-03-15", -2.260, 149.05),
        ("2024-03-18", -2.265, 149.15),
        ("2024-03-19", -2.270, 150.85),
        ("2024-03-20", -2.275, 151.26),
        ("2024-03-21", -6.670, 151.62),  # 3d weekend roll
        ("2024-03-22", -2.340, 151.41),
        ("2024-03-25", -2.261, 151.42),
        ("2024-03-26", -2.260, 151.56),
        ("2024-03-27", -2.311, 151.33),  # 1d: Mar 28 -> Mar 29
        ("2024-03-28", -11.685, 151.38),  # 3d FYE turn: Mar 29 -> Apr 1
        ("2024-03-29", -2.403, 151.35),  # Good Friday: US Fedwire & JP open
        ("2024-04-01", -2.345, 151.65),
        ("2024-04-02", -2.265, 151.56),
        ("2024-04-03", -2.297, 151.70),
        ("2024-04-04", -6.836, 151.34),  # 3d weekend roll
        ("2024-04-05", -2.300, 151.62),
    ]
    idx = pd.to_datetime([r[0] for r in rows])
    return (
        pd.Series([r[1] for r in rows], index=idx, name="JPYTN Curncy", dtype=float),
        pd.Series([r[2] for r in rows], index=idx, name="USDJPY Curncy", dtype=float),
    )


def test_us_calendar_uses_fedwire_settlement_not_nyse():
    us_static = set(HOLIDAYS_BY_REGION["US"])
    us_full = get_holidays_for_regions(["US"])

    good_fridays = [
        dt.date(2024, 3, 29),
        dt.date(2025, 4, 18),
        dt.date(2026, 4, 3),
        dt.date(2027, 3, 26),
        dt.date(2028, 4, 14),
        dt.date(2029, 3, 30),
        dt.date(2030, 4, 19),
    ]
    for gf in good_fridays:
        assert gf not in us_static, f"NYSE Good Friday {gf} must not be in US Fedwire calendar"
        assert gf not in us_full, f"NYSE Good Friday {gf} leaked into dynamic US calendar"

    # Good Friday remains closed in EU, UK, HK, SG
    for reg in ("EU", "UK", "HK", "SG"):
        assert dt.date(2024, 3, 29) in get_holidays_for_regions([reg])

    # Columbus Day and Veterans Day are Fedwire holidays
    for fed_hol in (
        dt.date(2024, 10, 14),
        dt.date(2025, 10, 13),
        dt.date(2026, 10, 12),
        dt.date(2024, 11, 11),
        dt.date(2025, 11, 11),
        dt.date(2026, 11, 11),
        dt.date(2029, 11, 12),
    ):
        assert fed_hol in us_static, f"Fedwire holiday {fed_hol} missing from US calendar"

    # Fedwire Saturday-open rule (Friday preceding a Saturday holiday stays open)
    for sat_open_fri in (
        dt.date(2021, 12, 31),
        dt.date(2026, 7, 3),
        dt.date(2027, 6, 18),
        dt.date(2027, 12, 24),
    ):
        assert sat_open_fri not in us_full, f"Fedwire open day {sat_open_fri} falsely marked closed"


def test_usdjpy_march_2024_fiscal_year_end_alignment_and_negative_jump():
    assert last_joint_business_day_of_month(2024, 3, "USDJPY") == dt.date(2024, 3, 29)
    assert get_tn_value_window(dt.date(2024, 3, 27), "USDJPY") == (
        dt.date(2024, 3, 28),
        dt.date(2024, 3, 29),
        1,
    )
    assert get_tn_value_window(dt.date(2024, 3, 28), "USDJPY") == (
        dt.date(2024, 3, 29),
        dt.date(2024, 4, 1),
        3,
    )

    s_tn, s_spot = _usdjpy_mar2024_series()
    analogs = TurnPredictor.measure_historical_turns(
        "USDJPY",
        hist_tn=s_tn,
        hist_spot=s_spot,
        ref_date=dt.date(2024, 4, 5),
        types=["Quarter-End"],
    )
    assert len(analogs) == 1
    fye = analogs[0]
    assert fye["signature"] == "JP-Fiscal-Year-End"
    assert fye["turn_start"] == dt.date(2024, 3, 29)
    assert fye["trade_date"] == dt.date(2024, 3, 28)
    assert fye["raw_tn_points"] == pytest.approx(-11.685, abs=1e-3)
    assert fye["jump_points"] < -3.0
    assert fye["jump_rate_bps"] < 0.0


def test_pre_2024_holiday_backfill_for_core_regions():
    for reg in ("US", "EU", "UK", "JP", "CN", "HK", "SG"):
        hols = get_holidays_for_regions([reg])
        pre_2024 = [d for d in hols if dt.date(2018, 1, 1) <= d <= dt.date(2023, 12, 31) and d.weekday() < 5]
        assert len(pre_2024) >= 20, f"Region {reg} missing 2018-2023 backfill (found {len(pre_2024)})"

    # USDJPY Year-End 2021 & 2022 span JP Bank Act Dec 31 / Jan 1-3 holidays (5d gaps)
    ye21 = last_joint_business_day_of_month(2021, 12, "USDJPY")
    assert ye21 == dt.date(2021, 12, 30)
    assert add_joint_business_days(ye21, 1, "USDJPY") == dt.date(2022, 1, 4)

    ye22 = last_joint_business_day_of_month(2022, 12, "USDJPY")
    assert ye22 == dt.date(2022, 12, 30)
    assert add_joint_business_days(ye22, 1, "USDJPY") == dt.date(2023, 1, 4)

    # EURUSD Year-End 2021 stays on 2021-12-31 (both Fedwire and TARGET are open)
    assert last_joint_business_day_of_month(2021, 12, "EURUSD") == dt.date(2021, 12, 31)


def test_get_short_tenor_value_window_on_tn_sn():
    assert hasattr(td, "get_short_tenor_value_window")
    fn = td.get_short_tenor_value_window

    # O/N starts on trade_date
    vs_on, ve_on, d_on = fn(dt.date(2025, 9, 30), pair="USDCNH", tenor="ON")
    assert vs_on == dt.date(2025, 9, 30)
    assert ve_on == add_joint_business_days(dt.date(2025, 9, 30), 1, pair="USDCNH")
    assert d_on == (ve_on - vs_on).days and d_on >= 8

    # Slash alias works
    assert fn(dt.date(2025, 9, 30), pair="USDCNH", tenor="O/N") == (vs_on, ve_on, d_on)

    # T/N delegates to get_tn_value_window
    assert fn(dt.date(2024, 3, 28), pair="USDJPY", tenor="TN") == get_tn_value_window(
        dt.date(2024, 3, 28), pair="USDJPY"
    )
    assert fn(dt.date(2024, 3, 28), pair="USDJPY", tenor="T/N") == get_tn_value_window(
        dt.date(2024, 3, 28), pair="USDJPY"
    )

    # S/N spans Spot -> next joint bday after Spot
    spot = get_spot_date(dt.date(2024, 3, 25), pair="EURUSD")
    exp_end = add_joint_business_days(spot, 1, pair="EURUSD")
    assert fn(dt.date(2024, 3, 25), pair="EURUSD", tenor="SN") == (spot, exp_end, (exp_end - spot).days)

    with pytest.raises(ValueError):
        fn(dt.date(2024, 3, 25), pair="EURUSD", tenor="1W")


def test_select_best_short_tenor_prefers_deep_on_over_shallow_tn():
    idx_short = pd.bdate_range("2026-01-12", periods=235)
    idx_deep = pd.bdate_range("2021-12-01", periods=1272)
    idx_mod = pd.bdate_range("2025-12-01", periods=260)

    # Shallow TN (<500) + deep ON (>=2x TN) -> choose ON
    t_name, s_out = TurnPredictor._select_best_short_tenor(
        {"TN": pd.Series(-5.0, index=idx_short), "ON": pd.Series(-5.0, index=idx_deep)}
    )
    assert t_name == "ON"
    assert s_out is not None and len(s_out) == 1272
    assert s_out.attrs.get("tenor_type") == "ON"

    # Deep TN (>=500) -> keep TN even if ON is equally deep
    t_name2, s_out2 = TurnPredictor._select_best_short_tenor(
        {"TN": pd.Series(-2.0, index=idx_deep), "ON": pd.Series(-2.0, index=idx_deep)}
    )
    assert t_name2 == "TN"
    assert s_out2 is not None and s_out2.attrs.get("tenor_type") == "TN"

    # Shallow TN with ON < 2x TN -> keep TN
    t_name3, _ = TurnPredictor._select_best_short_tenor(
        {"TN": pd.Series(-5.0, index=idx_short), "ON": pd.Series(-5.0, index=idx_mod)}
    )
    assert t_name3 == "TN"


def test_measure_historical_turns_respects_on_tenor_alignment():
    rows = [
        ("2025-12-18", -5.20),
        ("2025-12-19", -15.60),
        ("2025-12-22", -5.30),
        ("2025-12-23", -5.35),
        ("2025-12-24", -10.70),
        ("2025-12-26", -15.90),
        ("2025-12-29", -5.44),
        ("2025-12-30", -9.13),
        ("2025-12-31", -25.07),  # O/N crosses Year-End starting 2025-12-31
        ("2026-01-05", -5.40),
        ("2026-01-06", -5.30),
    ]
    idx = pd.to_datetime([r[0] for r in rows])
    s_on = pd.Series([r[1] for r in rows], index=idx, dtype=float)
    s_on.attrs["tenor_type"] = "ON"
    s_spot = pd.Series(7.05, index=idx, dtype=float)

    analogs = TurnPredictor.measure_historical_turns(
        "USDCNH",
        hist_tn=s_on,
        hist_spot=s_spot,
        ref_date=dt.date(2026, 1, 15),
        types=["Year-End"],
    )
    assert len(analogs) == 1
    ye = analogs[0]
    assert ye["trade_date"] == dt.date(2025, 12, 31)
    assert ye["raw_tn_points"] == pytest.approx(-25.07, abs=1e-3)
    assert ye["tenor_type"] == "ON"


def test_rejects_synthetic_constant_ratio_and_sign_inverted_fx_forwards():
    idx = pd.bdate_range("2025-01-02", periods=25)
    w1 = pd.Series(np.linspace(10.0, 12.0, 25), index=idx)

    # (a) Cross-pair constant ratio (matches real corrupt fx_forwards table pattern)
    fx_wide_varying = pd.DataFrame({"1W": w1, "1M": w1 * np.linspace(3.4, 3.6, 25)}, index=idx)
    ref_ratios = pd.DataFrame(
        {
            "USDCNY": np.linspace(3.4, 3.6, 25),
            "EURUSD": np.linspace(3.4, 3.6, 25) + 1e-5,
            "USDJPY": np.linspace(3.4, 3.6, 25) - 1e-5,
        },
        index=idx,
    )
    is_bad, reason = TurnPredictor._is_synthetic_fx_forwards(fx_wide_varying, {}, ref_ratios=ref_ratios)
    assert is_bad is True and "cross_pair" in reason

    # (b) Within-pair perfectly flat constant ratio
    fx_wide_flat = pd.DataFrame({"1W": w1, "1M": w1 * 3.5}, index=idx)
    is_bad_flat, reason_flat = TurnPredictor._is_synthetic_fx_forwards(fx_wide_flat, {})
    assert is_bad_flat is True and "within_pair" in reason_flat

    # (c) Sign inversion vs canonical short tenor already loaded in out
    rng = np.random.default_rng(42)
    real_ratios = 4.4 + rng.normal(0.0, 0.35, size=25)
    fx_wide_inv = pd.DataFrame({"1W": -w1, "1M": -w1 * real_ratios}, index=idx)
    is_bad_inv, reason_inv = TurnPredictor._is_synthetic_fx_forwards(
        fx_wide_inv, {"TN": pd.Series(1.5, index=idx)}
    )
    assert is_bad_inv is True and "sign_inverted" in reason_inv

    # (d) Authentic dispersed ratios with matching sign -> accepted
    fx_wide_ok = pd.DataFrame({"1W": w1, "1M": w1 * real_ratios}, index=idx)
    ref_ok = pd.DataFrame(
        {
            "USDCNY": real_ratios,
            "EURUSD": 4.2 + rng.normal(0.0, 0.4, size=25),
            "USDJPY": 4.5 + rng.normal(0.0, 0.5, size=25),
        },
        index=idx,
    )
    is_bad_ok, _ = TurnPredictor._is_synthetic_fx_forwards(
        fx_wide_ok, {"TN": pd.Series(1.5, index=idx)}, ref_ratios=ref_ok
    )
    assert is_bad_ok is False

    # (e) Read-only DB check: live fx_forwards table in pikachu_v2 is rejected
    out_live: dict[str, pd.Series] = {}
    used = TurnPredictor._supplement_fx_forwards_history(
        "USDCNY", dt.date(2025, 7, 1), dt.date(2026, 7, 1), out_live
    )
    assert used is False
    assert "1W" not in out_live and "1M" not in out_live


def test_predict_turn_strictly_excludes_future_analogs():
    unsliced_history = [
        {
            "pair": "USDJPY",
            "signature": "Year-End",
            "turn_type": "Year-End",
            "trade_date": dt.date(2019, 12, 27),
            "turn_start": dt.date(2019, 12, 30),
            "turn_end": dt.date(2020, 1, 6),
            "jump_rate_bps": -100.0,
        },
        {
            # Still open across ref_date=2020-12-31 (turn_end > ref_date)
            "pair": "USDJPY",
            "signature": "Year-End",
            "turn_type": "Year-End",
            "trade_date": dt.date(2020, 12, 29),
            "turn_start": dt.date(2020, 12, 30),
            "turn_end": dt.date(2021, 1, 4),
            "jump_rate_bps": -800.0,
        },
        {
            # Strictly future turn
            "pair": "USDJPY",
            "signature": "Year-End",
            "turn_type": "Year-End",
            "trade_date": dt.date(2023, 12, 28),
            "turn_start": dt.date(2023, 12, 29),
            "turn_end": dt.date(2024, 1, 4),
            "jump_rate_bps": -950.0,
        },
    ]
    target_turn = {
        "turn_date": dt.date(2021, 12, 30),
        "turn_start": dt.date(2021, 12, 30),
        "turn_end": dt.date(2022, 1, 4),
        "turn_type": "Year-End",
        "signature": "Year-End",
        "turn_days": 5,
    }
    pred = TurnPredictor.predict_turn(
        "USDJPY",
        target_turn,
        spot=103.5,
        historical_turns=unsliced_history,
        ref_date=dt.date(2020, 12, 31),
        use_default_priors=False,
        prior_weight=0.0,
    )
    assert pred["n_obs"] == 1
    assert pred["predicted_rate_bps"] == pytest.approx(-100.0, abs=1e-2)
    assert all(a["turn_end"] <= dt.date(2020, 12, 31) for a in pred["historical_analogs"])


def test_measure_historical_turns_populates_hist_cache_and_isolates_types(monkeypatch):
    # Use EURUSD so 2024-03-20 (IMM) is a joint business day (JP Vernal Equinox closes USDJPY)
    dates = pd.bdate_range("2024-03-01", "2024-04-05")
    s_tn = pd.Series(0.25, index=dates, dtype=float)
    s_spot = pd.Series(1.085, index=dates, dtype=float)
    calls = {"n": 0}

    def _fake_fetch(cls, pair, lookback_years=5, ref_date=None, **kwargs):
        calls["n"] += 1
        return s_tn.copy(), s_spot.copy()

    TurnPredictor._HIST_CACHE.clear()
    monkeypatch.setattr(TurnPredictor, "_fetch_short_tenor_history", classmethod(_fake_fetch))

    qe_only = TurnPredictor.measure_historical_turns(
        "EURUSD", lookback_years=1, ref_date=dt.date(2024, 4, 5), types=["Quarter-End"]
    )
    all_turns = TurnPredictor.measure_historical_turns(
        "EURUSD", lookback_years=1, ref_date=dt.date(2024, 4, 5), types=None
    )
    assert calls["n"] == 1, "_HIST_CACHE must cache fetched turns across calls"
    assert len(qe_only) == 1
    assert len(all_turns) >= 2  # Includes IMM (2024-03-20) as well as Quarter-End (2024-03-28)
    assert {a["turn_type"] for a in all_turns} >= {"IMM", "Quarter-End"}


def test_measure_historical_turns_causal_baseline_ignores_future_quotes():
    # 4 clean pre-turn days + 10 post-turn days so mutating post-turn rows shifts the symmetric median
    # while leaving the strictly causal backward median completely invariant.
    dates = pd.bdate_range("2024-03-22", "2024-04-12")
    vals = []
    for ts in dates:
        d = ts.date()
        vs, _, pdays = get_tn_value_window(d, pair="USDJPY")
        vals.append(-11.685 if vs == dt.date(2024, 3, 29) else -2.25 * pdays)
    s_tn_a = pd.Series(vals, index=dates, dtype=float)
    s_spot = pd.Series(151.4, index=dates, dtype=float)
    s_tn_b = s_tn_a.copy()
    # Mutate all quotes strictly after Mar 28 to extreme values
    s_tn_b.loc[s_tn_b.index > pd.Timestamp("2024-03-28")] = -50.0

    # Default and explicit causal mode must be completely invariant to post-turn mutations
    res_a = TurnPredictor.measure_historical_turns(
        "USDJPY", hist_tn=s_tn_a, hist_spot=s_spot, ref_date=dt.date(2024, 4, 12), types=["Quarter-End"]
    )
    res_b = TurnPredictor.measure_historical_turns(
        "USDJPY",
        hist_tn=s_tn_b,
        hist_spot=s_spot,
        ref_date=dt.date(2024, 4, 12),
        types=["Quarter-End"],
        baseline_mode="causal",
    )
    assert res_a[0]["baseline_daily_pts"] == pytest.approx(res_b[0]["baseline_daily_pts"], abs=1e-6)
    assert res_a[0]["jump_points"] == pytest.approx(res_b[0]["jump_points"], abs=1e-6)

    # Symmetric mode DOES react to post-turn observations
    sym_a = TurnPredictor.measure_historical_turns(
        "USDJPY",
        hist_tn=s_tn_a,
        hist_spot=s_spot,
        ref_date=dt.date(2024, 4, 12),
        types=["Quarter-End"],
        baseline_mode="symmetric",
    )
    sym_b = TurnPredictor.measure_historical_turns(
        "USDJPY",
        hist_tn=s_tn_b,
        hist_spot=s_spot,
        ref_date=dt.date(2024, 4, 12),
        types=["Quarter-End"],
        baseline_mode="symmetric",
    )
    assert sym_b[0]["baseline_daily_pts"] < sym_a[0]["baseline_daily_pts"] - 1.0


def test_predict_turn_empirical_bayes_shrinkage_and_defaults():
    sig = inspect.signature(TurnPredictor.predict_turn)
    assert sig.parameters["half_life_years"].default == pytest.approx(3.0)
    assert sig.parameters["prior_weight"].default == pytest.approx(2.0)

    # 1 extreme outlier analog at age ~0 (weight ~1.0); USDJPY Year-End prior is -145.0 bps
    ref = dt.date(2026, 1, 5)
    outlier = [
        {
            "pair": "USDJPY",
            "signature": "Year-End",
            "turn_type": "Year-End",
            "trade_date": dt.date(2025, 12, 29),
            "turn_start": dt.date(2025, 12, 30),
            "turn_end": dt.date(2026, 1, 5),
            "jump_rate_bps": -500.0,
        }
    ]
    target = {
        "turn_date": dt.date(2026, 12, 30),
        "turn_start": dt.date(2026, 12, 30),
        "turn_end": dt.date(2027, 1, 4),
        "turn_type": "Year-End",
        "signature": "Year-End",
        "turn_days": 5,
    }
    w = 2.0 ** (-((ref - dt.date(2025, 12, 30)).days / 365.25) / 3.0)
    expected = (w * -500.0 + 2.0 * -145.0) / (w + 2.0)

    shrunk = TurnPredictor.predict_turn("USDJPY", target, spot=155.0, historical_turns=outlier, ref_date=ref)
    assert shrunk["predicted_rate_bps"] == pytest.approx(expected, abs=0.05)
    assert shrunk["raw_w_med_bps"] == pytest.approx(-500.0, abs=1e-2)
    assert shrunk["prior_weight"] == pytest.approx(2.0)

    unshrunk = TurnPredictor.predict_turn(
        "USDJPY", target, spot=155.0, historical_turns=outlier, ref_date=ref, prior_weight=0.0
    )
    assert unshrunk["predicted_rate_bps"] == pytest.approx(-500.0, abs=1e-2)

    no_prior = TurnPredictor.predict_turn(
        "USDJPY", target, spot=155.0, historical_turns=outlier, ref_date=ref, use_default_priors=False
    )
    assert no_prior["predicted_rate_bps"] == pytest.approx(-500.0, abs=1e-2)


def test_measure_historical_turns_day_count_norm_and_accrual_bps():
    # USDJPY 2026-09-30 is Wed -> Thu 2026-10-01: accrual_days=1, turn_days=3
    dates = pd.bdate_range("2026-09-10", "2026-10-06")
    vals = []
    for ts in dates:
        d = ts.date()
        vs, ve, pdays = get_tn_value_window(d, pair="USDJPY")
        base = -2.0 * pdays
        if vs == dt.date(2026, 9, 30):
            base -= 0.60  # excess turn = -0.60 pips over 1 accrual day
        vals.append(base)
    s_tn = pd.Series(vals, index=dates, dtype=float)
    s_spot = pd.Series(150.0, index=dates, dtype=float)

    by_turn = TurnPredictor.measure_historical_turns(
        "USDJPY", hist_tn=s_tn, hist_spot=s_spot, ref_date=dt.date(2026, 10, 6), types=["Quarter-End"]
    )[0]
    by_accrual = TurnPredictor.measure_historical_turns(
        "USDJPY",
        hist_tn=s_tn,
        hist_spot=s_spot,
        ref_date=dt.date(2026, 10, 6),
        types=["Quarter-End"],
        day_count_norm="accrual_days",
    )[0]
    assert by_turn["accrual_days"] == 1 and by_turn["turn_days"] == 3
    assert "accrual_jump_rate_bps" in by_turn
    assert by_turn["accrual_jump_rate_bps"] == pytest.approx(by_turn["jump_rate_bps"] * 3.0, abs=0.1)
    assert by_accrual["jump_rate_bps"] == pytest.approx(by_turn["accrual_jump_rate_bps"], abs=0.05)


def test_signature_specific_turn_never_falls_back_to_generic_quarter_end():
    generic_qe = [
        {
            "pair": "USDCNH",
            "signature": f"Quarter-End-Q{q}",
            "turn_type": "Quarter-End",
            "trade_date": dt.date(2025, q * 3, 28),
            "turn_start": dt.date(2025, q * 3, 28),
            "turn_end": dt.date(2025, q * 3, 30),
            "jump_rate_bps": -80.0,
        }
        for q in (1, 2)
    ]
    gw_turn = {
        "turn_date": dt.date(2026, 9, 30),
        "turn_start": dt.date(2026, 9, 30),
        "turn_end": dt.date(2026, 10, 8),
        "turn_type": "Quarter-End",
        "signature": "CN-Golden-Week",
        "turn_days": 8,
    }
    pred = TurnPredictor.predict_turn(
        "USDCNH", gw_turn, spot=7.10, historical_turns=generic_qe, ref_date=dt.date(2026, 9, 1)
    )
    assert pred["source"] == "model_default"
    assert pred["n_obs"] == 0
    assert pred["predicted_rate_bps"] > 0.0


def test_track_turn_evolution_gates_and_flags_minor_turns():
    # Sloped yield curve (1W carry -2.0/d, 1M carry -2.15/d) with NO actual turn on Gotobi
    dates = pd.bdate_range("2026-08-03", "2026-10-08")
    tn_vals, w1_vals, m1_vals = [], [], []
    for ts in dates:
        d = ts.date()
        pillars = td.get_standard_pillar_dates(d, "USDJPY", tenors=["Spot", "1W", "1M"])
        sp_d = pillars["Spot"]
        d_1w = max(1, (pillars["1W"] - sp_d).days)
        d_1m = max(1, (pillars["1M"] - sp_d).days)
        vs, _, pdays = get_tn_value_window(d, pair="USDJPY")
        qe_jump = -0.5 if vs == dt.date(2026, 9, 30) else 0.0
        tn_vals.append(-2.0 * pdays + qe_jump)
        w1_jump = -0.5 if (sp_d <= dt.date(2026, 9, 30) < pillars["1W"]) else 0.0
        m1_jump = -0.5 if (sp_d <= dt.date(2026, 9, 30) < pillars["1M"]) else 0.0
        w1_vals.append(-2.0 * d_1w + w1_jump)
        m1_vals.append(-2.15 * d_1m + m1_jump)

    hist_data = {
        "spot": pd.Series(150.0, index=dates, dtype=float),
        "TN": pd.Series(tn_vals, index=dates, dtype=float),
        "1W": pd.Series(w1_vals, index=dates, dtype=float),
        "1M": pd.Series(m1_vals, index=dates, dtype=float),
    }

    # Default strip_minor_turns=False: gates 1W/1M implied stripping for Seasonality/Tax-Fiscal
    gated = TurnPredictor.track_turn_evolution(
        "USDJPY",
        ref_date=dt.date(2026, 10, 8),
        turn_profile="seasonality",
        hist_data=hist_data,
    )
    cp_g = gated["checkpoints_df"]
    daily_g = gated["daily_evolution_df"]
    assert {"is_minor_turn", "slope_contaminated"}.issubset(cp_g.columns)
    assert {"is_minor_turn", "slope_contaminated"}.issubset(daily_g.columns)

    gotobi_cp = cp_g[cp_g["signature"].str.startswith("JP-Gotobi")]
    assert not gotobi_cp.empty
    assert bool(gotobi_cp["is_minor_turn"].all()) is True
    assert bool(gotobi_cp["slope_contaminated"].all()) is True
    assert gotobi_cp["1W Out (-5bd)"].isna().all()
    assert gotobi_cp["1M Out (-20bd)"].isna().all()
    assert gotobi_cp["Realized T/N (0bd)"].notna().any()

    qe_cp = cp_g[cp_g["signature"] == "JP-Fiscal-Half-Year"]
    assert not qe_cp.empty
    assert bool(qe_cp["is_minor_turn"].iloc[0]) is False
    assert bool(qe_cp["slope_contaminated"].iloc[0]) is False
    assert pd.notna(qe_cp["1W Out (-5bd)"].iloc[0])

    # Opt-in strip_minor_turns=True: computes raw 1W implied but flags slope_contaminated=True
    ungated = TurnPredictor.track_turn_evolution(
        "USDJPY",
        ref_date=dt.date(2026, 10, 8),
        turn_profile="seasonality",
        hist_data=hist_data,
        strip_minor_turns=True,
    )
    gotobi_u = ungated["checkpoints_df"][ungated["checkpoints_df"]["signature"].str.startswith("JP-Gotobi")]
    assert gotobi_u["1W Out (-5bd)"].notna().any()
    assert bool(gotobi_u["slope_contaminated"].all()) is True


def test_usdsgd_calibrated_mas_sneer_priors():
    from src.pricing.turn_predictor import _default_prior_bps

    assert _default_prior_bps("USDSGD", "Year-End", "Year-End") == pytest.approx(-7.0)
    assert _default_prior_bps("USDSGD", "Quarter-End-Q1", "Quarter-End") == pytest.approx(0.0)
    assert _default_prior_bps("USDSGD", "Quarter-End", "Quarter-End") == pytest.approx(0.0)
    assert _default_prior_bps("USDSGD", "Month-End", "Month-End") == pytest.approx(1.5)
    assert _default_prior_bps("USDSGD", "IMM", "IMM") == pytest.approx(-1.5)
    assert _default_prior_bps("USDSGD", "Lunar-New-Year", "Holiday") == pytest.approx(0.0)
    assert _default_prior_bps("USDSGD", "SG-Hari-Raya", "Holiday") == pytest.approx(0.0)
    assert _default_prior_bps("USDSGD", "SG-Deepavali", "Holiday") == pytest.approx(0.0)
