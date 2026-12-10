import datetime as dt
import pytest
import math
from src.pricing.fx_forward_pricer import FXForwardPricer

def test_pip_scaling_conventions():
    # JPY crosses and 2-decimal pip currencies: 100
    assert FXForwardPricer.pip_scale("USDJPY") == 100.0
    assert FXForwardPricer.pip_scale("EURJPY") == 100.0
    assert FXForwardPricer.pip_scale("USD/JPY Curncy") == 100.0
    assert FXForwardPricer.pip_scale("USDTHB") == 100.0
    assert FXForwardPricer.pip_scale("USDINR") == 100.0
    assert FXForwardPricer.pip_scale("USDHUF") == 100.0

    # 3-decimal pip currencies: 1000
    assert FXForwardPricer.pip_scale("USDCZK") == 1000.0

    # High nominal / full-unit NDFs: 1.0
    assert FXForwardPricer.pip_scale("USDKRW") == 1.0
    assert FXForwardPricer.pip_scale("USDIDR") == 1.0
    assert FXForwardPricer.pip_scale("USDTWD") == 1.0
    assert FXForwardPricer.pip_scale("USDPHP") == 1.0
    assert FXForwardPricer.pip_scale("USDVND") == 1.0

    # Standard 4-decimal G10 & EM: 10000.0
    assert FXForwardPricer.pip_scale("EURUSD") == 10000.0
    assert FXForwardPricer.pip_scale("GBPUSD") == 10000.0
    assert FXForwardPricer.pip_scale("USDCNH") == 10000.0
    assert FXForwardPricer.pip_scale("USDSGD") == 10000.0
    assert FXForwardPricer.pip_scale("USDTRY") == 10000.0

    # Pip value inverse check
    assert math.isclose(FXForwardPricer.pip_value("EURUSD"), 0.0001)
    assert math.isclose(FXForwardPricer.pip_value("USDJPY"), 0.01)
    assert math.isclose(FXForwardPricer.pip_value("USDTHB"), 0.01)
    assert math.isclose(FXForwardPricer.pip_value("USDCZK"), 0.001)
    assert math.isclose(FXForwardPricer.pip_value("USDKRW"), 1.0)

def test_points_to_outright_and_back():
    spot = 1.0850
    points = 25.5  # 25.5 pips = +0.00255
    pair = "EURUSD"
    
    outright = FXForwardPricer.points_to_outright(spot, points, pair)
    assert math.isclose(outright, 1.08755, rel_tol=1e-6)
    
    recalc_points = FXForwardPricer.outright_to_points(spot, outright, pair)
    assert math.isclose(recalc_points, points, rel_tol=1e-6)

    # JPY Test
    spot_jpy = 155.00
    pts_jpy = -45.0  # -0.45 yen
    outright_jpy = FXForwardPricer.points_to_outright(spot_jpy, pts_jpy, "USDJPY")
    assert math.isclose(outright_jpy, 154.55, rel_tol=1e-6)
    assert math.isclose(FXForwardPricer.outright_to_points(spot_jpy, outright_jpy, "USDJPY"), pts_jpy, rel_tol=1e-6)

def test_cip_theoretical_forward():
    spot = 1.0000
    r_base = 0.05  # 5% USD
    r_quote = 0.03 # 3% EUR
    tau = 1.0      # 1 year
    
    # F = S * (1 + 0.03) / (1 + 0.05) = 1.03 / 1.05 = 0.980952
    expected = 1.03 / 1.05
    fwd = FXForwardPricer.cip_theoretical_forward(spot, r_base, r_quote, tau)
    assert math.isclose(fwd, expected, rel_tol=1e-6)

    # Continuous
    fwd_cont = FXForwardPricer.cip_theoretical_forward(spot, r_base, r_quote, tau, convention="continuous")
    assert math.isclose(fwd_cont, math.exp(-0.02), rel_tol=1e-6)

def test_implied_yield_and_basis():
    spot = 100.0
    r_base = 0.04
    tau = 0.5 # 6 months
    
    # Generate an outright with r_quote = 0.06
    # F = 100 * (1 + 0.06*0.5) / (1 + 0.04*0.5) = 100 * 1.03 / 1.02 = 100.980392
    market_fwd = FXForwardPricer.cip_theoretical_forward(spot, r_base, 0.06, tau)
    
    implied_quote = FXForwardPricer.implied_quote_yield(spot, market_fwd, r_base, tau)
    assert math.isclose(implied_quote, 0.06, rel_tol=1e-6)

    # Basis vs benchmark quote rate of 0.055 -> should be +50 bps
    basis = FXForwardPricer.cross_currency_basis_bps(market_fwd, spot, r_base, 0.055, tau)
    assert math.isclose(basis, 50.0, rel_tol=1e-4)

def test_calendar_spread():
    fwd_1m = 1.0860
    fwd_3m = 1.0880
    t1 = 1.0 / 12.0
    t2 = 3.0 / 12.0
    
    res = FXForwardPricer.calendar_spread(fwd_1m, fwd_3m, t1, t2)
    assert math.isclose(res["spread_outright"], 0.0020, rel_tol=1e-6)
    assert res["annualized_roll_yield"] > 0

def test_basis_divisor():
    assert FXForwardPricer.basis_divisor("EURUSD") == 360.0
    assert FXForwardPricer.basis_divisor("USDJPY") == 360.0
    assert FXForwardPricer.basis_divisor("USDCNH") == 360.0
    assert FXForwardPricer.basis_divisor("EURGBP") == 365.0
    assert FXForwardPricer.basis_divisor("USDAUD") == 365.0
    assert FXForwardPricer.basis_divisor("USDCAD") == 365.0


def test_turn_jump_roundtrip():
    spot = 1.0850
    pair = "EURUSD"
    bps_in = 200.0
    turn_days = 5

    # bps -> points
    pts = FXForwardPricer.turn_jump_to_points(spot, bps_in, pair, turn_days=turn_days)
    assert pts > 0.0

    # points -> bps
    bps_out = FXForwardPricer.points_to_turn_jump(spot, pts, pair, turn_days=turn_days)
    assert math.isclose(bps_out, bps_in, rel_tol=1e-6)

    # JPY pair roundtrip
    spot_jpy = 155.0
    pts_jpy = FXForwardPricer.turn_jump_to_points(spot_jpy, 150.0, "USDJPY", turn_days=3)
    bps_jpy = FXForwardPricer.points_to_turn_jump(spot_jpy, pts_jpy, "USDJPY", turn_days=3)
    assert math.isclose(bps_jpy, 150.0, rel_tol=1e-6)


def test_interpolate_broken_date_at_pillars():
    spot = 1.0850
    pair = "EURUSD"
    d1 = dt.date(2024, 12, 1)
    d2 = dt.date(2025, 1, 15)
    pts1 = 15.0
    pts2 = 45.0
    turns = [{"turn_date": dt.date(2024, 12, 31), "jump_points": 10.0}]

    # At near pillar
    res1 = FXForwardPricer.interpolate_broken_date_points(
        d1, d1, d2, pts1, pts2, spot, pair, turns=turns
    )
    assert math.isclose(res1["broken_points"], pts1, rel_tol=1e-6)
    assert math.isclose(res1["turn_adjustment"], 0.0, abs_tol=1e-6)

    # At far pillar
    res2 = FXForwardPricer.interpolate_broken_date_points(
        d2, d1, d2, pts1, pts2, spot, pair, turns=turns
    )
    assert math.isclose(res2["broken_points"], pts2, rel_tol=1e-6)


def test_interpolate_broken_date_pre_and_post_turn():
    spot = 1.0850
    pair = "EURUSD"
    d1 = dt.date(2024, 12, 1)
    d2 = dt.date(2025, 1, 15) # 45 days
    pts1 = 15.0
    pts2 = 45.0
    turns = [{"turn_date": dt.date(2024, 12, 31), "jump_points": 10.0}]

    # Broken date before turn (Dec 20 = 19 days)
    # m_smooth = (30 - 10) / 45 = 20/45
    # Expected points = 15.0 + (20/45)*19 = 23.4444...
    dec20 = dt.date(2024, 12, 20)
    res_dec20 = FXForwardPricer.interpolate_broken_date_points(
        dec20, d1, d2, pts1, pts2, spot, pair, turns=turns
    )
    expected_dec20 = 15.0 + (20.0 / 45.0) * 19.0
    assert math.isclose(res_dec20["broken_points"], expected_dec20, rel_tol=1e-4)
    # Naive linear overestimates before turn -> turn_adjustment is negative
    assert res_dec20["turn_adjustment"] < 0
    assert len(res_dec20["turns_applied"]) == 0

    # Broken date after turn (Jan 5 = 35 days)
    # Expected points = 15.0 + (20/45)*35 + 10.0 = 40.5555...
    jan5 = dt.date(2025, 1, 5)
    res_jan5 = FXForwardPricer.interpolate_broken_date_points(
        jan5, d1, d2, pts1, pts2, spot, pair, turns=turns
    )
    expected_jan5 = 15.0 + (20.0 / 45.0) * 35.0 + 10.0
    assert math.isclose(res_jan5["broken_points"], expected_jan5, rel_tol=1e-4)
    # Naive linear underestimates after turn -> turn_adjustment is positive
    assert res_jan5["turn_adjustment"] > 0
    assert len(res_jan5["turns_applied"]) == 1


def test_strip_turn_effect():
    spot = 1.0850
    pair = "EURUSD"
    d1 = dt.date(2024, 12, 1)
    d2 = dt.date(2024, 12, 31) # 30 days
    pts1 = 10.0
    pts2 = 35.0 # spread = 25.0
    smooth_slope = 0.3 # 0.3 pts/day -> 9.0 pts smooth

    res = FXForwardPricer.strip_turn_effect(
        near_points=pts1,
        far_points=pts2,
        near_date=d1,
        far_date=d2,
        spot=spot,
        pair=pair,
        smooth_slope_daily=smooth_slope,
        turn_days=5,
    )
    assert math.isclose(res["smooth_points_spread"], 9.0, rel_tol=1e-6)
    assert math.isclose(res["turn_points_jump"], 16.0, rel_tol=1e-6)
    assert res["turn_jump_rate_bps"] > 0


def test_turn_adjusted_forward_curve():
    spot = 1.0850
    pair = "EURUSD"
    p_dates = [dt.date(2024, 12, 1), dt.date(2025, 1, 15), dt.date(2025, 2, 15)]
    p_points = [10.0, 40.0, 55.0]
    grid_dates = [dt.date(2024, 12, 15), dt.date(2025, 1, 5), dt.date(2025, 2, 1)]
    turns = [{"turn_date": dt.date(2024, 12, 31), "jump_points": 10.0}]

    curve = FXForwardPricer.turn_adjusted_forward_curve(
        grid_dates=grid_dates,
        pillar_dates=p_dates,
        pillar_points=p_points,
        spot=spot,
        pair=pair,
        turns=turns,
    )
    assert len(curve) == 3
    assert all("broken_points" in item for item in curve)
    assert all("broken_outright" in item for item in curve)
    assert curve[0]["broken_points"] < curve[1]["broken_points"] < curve[2]["broken_points"]

def test_fx_points_engine_price_broken_date():
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    engine = FXPointsEngine()
    res = engine.price_broken_date(
        pair="EURUSD",
        broken_date=dt.date(2024, 12, 20),
        near_date=dt.date(2024, 12, 1),
        far_date=dt.date(2025, 1, 15),
        near_points=15.0,
        far_points=45.0,
        spot=1.0850,
        turns=[{"turn_date": dt.date(2024, 12, 31), "jump_points": 10.0}],
    )
    assert res["success"] is True
    assert math.isclose(res["broken_points"], 23.44444, rel_tol=1e-4)
    assert res["turn_adjustment"] < 0
    assert len(res["turns_applied"]) == 0

def test_ois_meeting_step_rate():
    val_date = dt.date(2024, 1, 1)
    tenor_date = dt.date(2024, 2, 15) # 45 days
    initial_r = 0.0525
    meetings = [
        {"meeting_date": dt.date(2024, 1, 31), "delta_bps": -25.0, "name": "FOMC Jan 31"}
    ]

    res = FXForwardPricer.ois_meeting_step_rate(
        val_date=val_date,
        tenor_date=tenor_date,
        initial_rate=initial_r,
        meetings=meetings,
        compounding="daily",
        day_count_basis=360.0,
    )
    assert res["days"] == 45
    assert len(res["meetings_crossed"]) == 1
    # Post-meeting instantaneous rate must be 5.00%
    assert math.isclose(res["instantaneous_rate"], 0.0500, rel_tol=1e-5)
    # Cumulative OIS rate is a blend of 5.25% (30 days) and 5.00% (15 days)
    assert 0.0500 < res["ois_rate"] < 0.0525


def test_interpolate_broken_date_with_meeting_steps():
    spot = 1.0850
    pair = "EURUSD"
    d1 = dt.date(2024, 1, 15)
    d2 = dt.date(2024, 3, 15) # 60 days
    pts1 = 20.0
    pts2 = 55.0
    # Fed cuts 25 bps on Jan 31
    meetings = [
        {"meeting_date": dt.date(2024, 1, 31), "delta_bps": -25.0, "leg": "quote"}
    ]

    # Exact pillar matches
    res_p1 = FXForwardPricer.interpolate_broken_date_with_meeting_steps(
        d1, d1, d2, pts1, pts2, spot, pair, meetings=meetings
    )
    assert math.isclose(res_p1["broken_points"], pts1, rel_tol=1e-6)

    res_p2 = FXForwardPricer.interpolate_broken_date_with_meeting_steps(
        d2, d1, d2, pts1, pts2, spot, pair, meetings=meetings
    )
    assert math.isclose(res_p2["broken_points"], pts2, rel_tol=1e-5)

    # Broken date before meeting: Jan 25
    res_pre = FXForwardPricer.interpolate_broken_date_with_meeting_steps(
        dt.date(2024, 1, 25), d1, d2, pts1, pts2, spot, pair, meetings=meetings
    )
    # Broken date after meeting: Feb 15
    res_post = FXForwardPricer.interpolate_broken_date_with_meeting_steps(
        dt.date(2024, 2, 15), d1, d2, pts1, pts2, spot, pair, meetings=meetings
    )

    # Post-meeting slope must be strictly lower than pre-meeting slope by delta_m
    delta_m_expected = spot * (-0.0025 / 360.0) * 10000.0
    slope_diff = res_post["current_slope_daily"] - res_pre["current_slope_daily"]
    assert math.isclose(slope_diff, delta_m_expected, rel_tol=1e-4)


def test_front_end_ois_forward_curve():
    spot = 1.0850
    pair = "EURUSD"
    val_date = dt.date(2024, 1, 1)
    meetings = [
        {"meeting_date": dt.date(2024, 1, 20), "delta_bps": -25.0, "leg": "quote", "description": "FOMC Cut"}
    ]

    curve = FXForwardPricer.front_end_ois_forward_curve(
        spot=spot,
        pair=pair,
        val_date=val_date,
        days_lookahead=30,
        base_rate=0.035,
        quote_rate=0.0525,
        meetings=meetings,
    )
    assert len(curve) == 31
    # On meeting date (Day 20), daily slope drops by ~0.0753 pts/day
    slope_day19 = [c["daily_slope"] for c in curve if c["days"] == 19][0]
    slope_day20 = [c["daily_slope"] for c in curve if c["days"] == 20][0]
    assert slope_day20 < slope_day19
    assert math.isclose(slope_day20 - slope_day19, -0.07535, abs_tol=1e-4)


def test_fx_points_engine_front_end_meeting_analysis():
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    engine = FXPointsEngine()
    res = engine.get_front_end_meeting_analysis(
        pair="EURUSD",
        spot=1.0850,
        base_rate=0.035,
        quote_rate=0.0525,
        days_lookahead=60,
    )
    assert res["success"] is True
    assert len(res["df_curve"]) == 61
    assert res["fig_steps"] is not None
    assert res["fig_cumulative"] is not None

def test_build_daily_points_ladder_structure():
    spot = 1.0850
    pair = "EURUSD"
    d1 = dt.date(2024, 1, 15)
    d2 = dt.date(2024, 2, 15)
    p_dates = [d1, d2]
    p_points = [20.0, 38.0]
    meetings = [
        {"meeting_date": dt.date(2024, 1, 31), "central_bank": "FOMC", "currency": "USD", "leg": "quote", "delta_bps": -25.0}
    ]

    ladder = FXForwardPricer.build_daily_points_ladder(
        spot=spot,
        pair=pair,
        val_date=d1,
        days_lookahead=31,
        pillar_dates=p_dates,
        pillar_points=p_points,
        meetings=meetings,
    )
    assert len(ladder) == 32
    first = ladder[0]
    assert first["days"] == 0
    assert first["tenor"] == "Spot"
    assert math.isclose(first["forward_points"], 20.0, rel_tol=1e-5)
    assert "date" in first
    assert "outright" in first
    assert "daily_slope" in first
    assert "event" in first


def test_build_daily_points_ladder_flags_meeting_and_turns():
    spot = 1.0850
    pair = "EURUSD"
    d1 = dt.date(2024, 1, 15)
    d2 = dt.date(2024, 2, 15)
    meetings = [
        {"meeting_date": dt.date(2024, 1, 31), "central_bank": "FOMC", "currency": "USD", "leg": "quote", "delta_bps": -25.0}
    ]

    ladder = FXForwardPricer.build_daily_points_ladder(
        spot=spot,
        pair=pair,
        val_date=d1,
        days_lookahead=31,
        pillar_dates=[d1, d2],
        pillar_points=[20.0, 38.0],
        meetings=meetings,
    )
    meeting_rows = [r for r in ladder if r["is_meeting"]]
    assert len(meeting_rows) == 1
    m_row = meeting_rows[0]
    assert m_row["date"] == dt.date(2024, 1, 31)
    assert m_row["cb_meeting"] == "FOMC"
    assert m_row["cb_step_bps"] == -25.0
    assert "[CB] FOMC (-25 bps)" in m_row["event"]


def test_fx_points_engine_get_daily_points_ladder():
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    engine = FXPointsEngine()
    res = engine.get_daily_points_ladder(
        pair="EURUSD",
        spot=1.0850,
        days_lookahead=40,
        val_date=dt.date(2024, 1, 15),
        pillar_dates=[dt.date(2024, 1, 15), dt.date(2024, 2, 25)],
        pillar_points=[20.0, 45.0],
        meetings=[
            {"meeting_date": dt.date(2024, 1, 31), "central_bank": "FOMC", "currency": "USD", "leg": "quote", "delta_bps": -25.0}
        ],
    )
    assert res["success"] is True
    assert len(res["df_ladder"]) == 41
    assert res["meetings_count"] >= 1
    assert res["df_styled"] is not None
    assert res["fig_ladder"] is not None

def test_auto_detected_turns_produce_nonzero_adjustment():
    """Verify turns=None auto-predicts market-specific turns and produces non-zero turn adjustments."""
    spot = 155.0
    pair = "USDJPY"
    d1 = dt.date(2026, 12, 15)
    d2 = dt.date(2027, 1, 15)
    # Broken date before turn
    res_pre = FXForwardPricer.interpolate_broken_date_points(
        broken_date=dt.date(2026, 12, 28),
        near_pillar_date=d1,
        far_pillar_date=d2,
        near_points=-50.0,
        far_points=-120.0,
        spot=spot,
        pair=pair,
        turns=None,
    )
    assert abs(res_pre["total_turn_jump"]) > 0.0
    assert abs(res_pre["turn_adjustment"]) > 0.0


def test_meeting_steps_interpolator_honours_jump_rate_bps():
    """Verify interpolate_broken_date_with_meeting_steps supports jump_rate_bps just like interpolate_broken_date_points."""
    spot = 155.0
    pair = "USDJPY"
    d1 = dt.date(2026, 12, 1)
    d2 = dt.date(2027, 1, 15)
    turns_bps = [{
        "turn_date": dt.date(2026, 12, 30),
        "turn_start": dt.date(2026, 12, 30),
        "turn_end": dt.date(2027, 1, 4),
        "turn_type": "Year-End",
        "jump_rate_bps": -300.0,
        "turn_days": 5,
    }]
    res_a = FXForwardPricer.interpolate_broken_date_points(
        dt.date(2027, 1, 5), d1, d2, -50.0, -120.0, spot, pair, turns=turns_bps
    )
    res_b = FXForwardPricer.interpolate_broken_date_with_meeting_steps(
        dt.date(2027, 1, 5), d1, d2, -50.0, -120.0, spot, pair, meetings=[], turns=turns_bps
    )
    assert math.isclose(res_a["broken_points"], res_b["broken_points"], rel_tol=1e-5)
    assert abs(res_b["meeting_adjustment"]) > 0.0


def test_turn_window_accrual_pre_during_and_post_turn():
    """Verify 0% of turn jump is booked on turn_start, 1/N per day across the turn, and 100% on turn_end."""
    spot = 155.0
    pair = "USDJPY"
    d1 = dt.date(2026, 12, 15)
    d2 = dt.date(2027, 1, 15)
    ye_turn = [{
        "turn_date": dt.date(2026, 12, 30),
        "turn_start": dt.date(2026, 12, 30),
        "turn_end": dt.date(2027, 1, 4),
        "accrual_days": 5,
        "turn_days": 5,
        "turn_type": "Year-End",
        "jump_points": -15.0,
    }]
    # On pre-turn value date (2026-12-30): 0% of turn jump applied
    r_pre = FXForwardPricer.interpolate_broken_date_points(
        dt.date(2026, 12, 30), d1, d2, -50.0, -120.0, spot, pair, turns=ye_turn
    )
    assert len(r_pre["turns_applied"]) == 0

    # On first post-turn value date (2027-01-04): 100% of turn jump applied
    r_post = FXForwardPricer.interpolate_broken_date_points(
        dt.date(2027, 1, 4), d1, d2, -50.0, -120.0, spot, pair, turns=ye_turn
    )
    assert len(r_post["turns_applied"]) == 1

    # Across the 5 nights (Dec 31..Jan 4), total change equals 5 * m_smooth + (-15.0)
    m_smooth = r_pre["smooth_slope_daily"]
    expected_5d_change = 5.0 * m_smooth - 15.0
    assert math.isclose(r_post["broken_points"] - r_pre["broken_points"], expected_5d_change, abs_tol=1e-4)


def test_ois_forward_curve_and_ladder_incorporate_turns():
    """Verify front_end_ois_forward_curve and build_daily_points_ladder (OIS mode) price turns."""
    spot = 155.0
    pair = "USDJPY"
    val_date = dt.date(2026, 12, 20)
    ye_turn = [{
        "turn_date": dt.date(2026, 12, 30),
        "turn_start": dt.date(2026, 12, 30),
        "turn_end": dt.date(2027, 1, 4),
        "accrual_days": 5,
        "turn_days": 5,
        "turn_type": "Year-End",
        "jump_points": -15.0,
    }]
    lad_with = FXForwardPricer.build_daily_points_ladder(
        spot=spot,
        pair=pair,
        val_date=val_date,
        days_lookahead=20,
        base_rate=0.045,
        quote_rate=0.005,
        meetings=[],
        turns=ye_turn,
    )
    lad_without = FXForwardPricer.build_daily_points_ladder(
        spot=spot,
        pair=pair,
        val_date=val_date,
        days_lookahead=20,
        base_rate=0.045,
        quote_rate=0.005,
        meetings=[],
        turns=[],
    )
    # After 2027-01-04, ladder with -15.0 turn must be 15.0 points lower than ladder without turn
    end_diff = lad_with[-1]["forward_points"] - lad_without[-1]["forward_points"]
    assert math.isclose(end_diff, -15.0, abs_tol=1e-3)


def test_lseg_value_dates_schedule_mode_ladder():
    """Verify schedule_mode='value_dates' skips weekends/holidays and reports period_days and pts_per_day."""
    spot = 155.0
    pair = "USDJPY"
    val_date = dt.date(2026, 12, 28)
    lad_vd = FXForwardPricer.build_daily_points_ladder(
        spot=spot,
        pair=pair,
        val_date=val_date,
        days_lookahead=12,
        base_rate=0.045,
        quote_rate=0.005,
        meetings=[],
        schedule_mode="value_dates",
    )
    # Every row in value_dates mode must be a valid joint business day (no Dec 31 or Jan 1-3 for USDJPY)
    dates = [r["date"] for r in lad_vd]
    assert dt.date(2026, 12, 30) in dates
    assert dt.date(2026, 12, 31) not in dates
    assert dt.date(2027, 1, 1) not in dates
    assert dt.date(2027, 1, 4) in dates
    jan4_row = [r for r in lad_vd if r["date"] == dt.date(2027, 1, 4)][0]
    assert jan4_row["period_days"] == 5
    assert math.isclose(jan4_row["pts_per_day"] * jan4_row["period_days"], jan4_row["period_points"], abs_tol=1e-3)



def test_fx_points_engine_get_turn_analysis():
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    engine = FXPointsEngine()
    res = engine.get_turn_analysis(
        pair="USDJPY",
        spot=155.0,
        days_lookahead=60,
        val_date=dt.date(2026, 12, 1),
        broken_date=dt.date(2027, 1, 5),
        schedule_mode="calendar",
        turn_overrides={"Year-End": {"jump_rate_bps": -220.0, "note": "Unit test override"}},
    )
    assert res["success"] is True
    assert not res["df_turns"].empty
    ye_rows = res["df_turns"][res["df_turns"]["Signature"] == "Year-End"]
    assert not ye_rows.empty
    assert math.isclose(float(ye_rows.iloc[0]["Active Rate (bps)"]), -220.0, abs_tol=1e-4)
    assert ye_rows.iloc[0]["Source"] == "call_override"
    assert res["broken_res"]["turns_spanned"] >= 1
    assert abs(res["broken_res"]["turn_adjustment_points"]) > 0.0
    assert res["fig_ladder"] is not None
    assert res["fig_turns"] is not None


def test_quantlib_dash_engine_turn_analyzer(tmp_path):
    from src.analytics.engines import quantlib_dash_engine as qde
    cfg_file = tmp_path / "turn_overrides.json"
    save_res = qde.save_turn_override_backend(
        pair="EURUSD",
        key="Year-End",
        jump_rate_bps=125.0,
        mode="signature",
        note="ECB year-end test",
        overrides_path=cfg_file,
    )
    assert save_res["success"] is True
    assert cfg_file.exists()

    clear_res = qde.clear_turn_override_backend(
        pair="EURUSD",
        key="Year-End",
        mode="signature",
        overrides_path=cfg_file,
    )
    assert clear_res["success"] is True
    assert "Year-End" not in clear_res["overrides"]["by_signature"].get("EURUSD", {})

    run_res = qde.run_turn_analyzer_backend(
        pair="USDJPY",
        lookahead_days=45,
        schedule_mode="value_dates",
        broken_date="2027-01-05",
    )
    assert run_res["success"] is True
    assert not run_res["df_ladder"].empty
