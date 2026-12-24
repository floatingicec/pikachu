from __future__ import annotations

import datetime as dt
import math
import pytest

from src.pricing.fx_forward_pricer import FXForwardPricer
from src.pricing.valuation_result import ValuationStatus


def test_mixed_basis_meeting_steps_use_per_leg_day_count():
    # EURGBP: EUR (base) is ACT/360, GBP (quote) is ACT/365
    d1 = dt.date(2026, 6, 1)
    d2 = dt.date(2026, 7, 1)  # 30 days
    mid = dt.date(2026, 6, 16)
    spot = 0.8500
    ecb_hike = [{"meeting_date": mid, "delta_bps": 25.0, "leg": "base", "central_bank": "ECB"}]
    boe_hike = [{"meeting_date": mid, "delta_bps": 25.0, "leg": "quote", "central_bank": "BOE"}]

    res_ecb = FXForwardPricer.interpolate_broken_date_with_meeting_steps(
        broken_date=mid,
        near_pillar_date=d1,
        far_pillar_date=d2,
        near_points=10.0,
        far_points=25.0,
        spot=spot,
        pair="EURGBP",
        meetings=ecb_hike,
        turns=[],
    )
    res_boe = FXForwardPricer.interpolate_broken_date_with_meeting_steps(
        broken_date=mid,
        near_pillar_date=d1,
        far_pillar_date=d2,
        near_points=10.0,
        far_points=25.0,
        spot=spot,
        pair="EURGBP",
        meetings=boe_hike,
        turns=[],
    )
    scale = FXForwardPricer.pip_scale("EURGBP")
    expected_ecb_dm = -spot * (0.0025 / 360.0) * scale
    expected_boe_dm = +spot * (0.0025 / 365.0) * scale
    assert res_ecb["meetings_applied"][0]["delta_m"] == pytest.approx(expected_ecb_dm, rel=1e-12)
    assert res_boe["meetings_applied"][0]["delta_m"] == pytest.approx(expected_boe_dm, rel=1e-12)
    # Exact pillar boundary recovery
    res_far = FXForwardPricer.interpolate_broken_date_with_meeting_steps(
        broken_date=d2,
        near_pillar_date=d1,
        far_pillar_date=d2,
        near_points=10.0,
        far_points=25.0,
        spot=spot,
        pair="EURGBP",
        meetings=ecb_hike + boe_hike,
        turns=[],
    )
    assert res_far["broken_points"] == pytest.approx(25.0, abs=1e-5)


def test_build_daily_points_ladder_aggregates_same_day_meetings_and_turns():
    t0 = dt.date(2026, 6, 1)
    event_day = dt.date(2026, 6, 15)
    meetings = [
        {"meeting_date": event_day, "delta_bps": 25.0, "leg": "base", "central_bank": "ECB"},
        {"meeting_date": event_day, "delta_bps": -25.0, "leg": "quote", "central_bank": "BOE"},
    ]
    turns = [
        {"turn_date": event_day, "turn_type": "Tax-Day", "jump_points": 2.0},
        {"turn_date": event_day, "turn_type": "IMM", "jump_points": 3.5},
    ]
    ladder = FXForwardPricer.build_daily_points_ladder(
        spot=0.8500,
        pair="EURGBP",
        val_date=t0,
        days_lookahead=20,
        pillar_dates=[t0, dt.date(2026, 7, 1)],
        pillar_points=[0.0, 20.0],
        meetings=meetings,
        turns=turns,
    )
    row = next(r for r in ladder if r["date"] == event_day)
    assert "ECB" in row["cb_meeting"] and "BOE" in row["cb_meeting"]
    assert "Tax-Day" in row["turn_type"] and "IMM" in row["turn_type"]
    assert row["turn_jump_points"] == pytest.approx(5.5, abs=1e-4)
    assert row["cb_step_bps"] == pytest.approx(0.0, abs=1e-9)


def test_calendar_spread_includes_quote_discounting():
    res = FXForwardPricer.calendar_spread(
        near_outright=1.0860,
        far_outright=1.0920,
        near_tenor_years=0.25,
        far_tenor_years=1.25,
        r_quote=0.05,
        notional_base=1_000_000.0,
        discount_convention="continuous",
    )
    df1 = math.exp(-0.05 * 0.25)
    df2 = math.exp(-0.05 * 1.25)
    expected_pv_quote = 1_000_000.0 * (1.0920 * df2 - 1.0860 * df1)
    expected_disc_spread = 1.0920 * (df2 / df1) - 1.0860
    assert res["df_quote_near"] == pytest.approx(df1, rel=1e-12)
    assert res["df_quote_far"] == pytest.approx(df2, rel=1e-12)
    assert res["pv_quote"] == pytest.approx(expected_pv_quote, rel=1e-9)
    assert res["discounted_spread_outright"] == pytest.approx(expected_disc_spread, rel=1e-9)
    assert res["spread_outright"] == pytest.approx(0.0060, rel=1e-9)


def test_fx_forward_pricer_valuation_result_parity():
    # USDJPY forward: base=USD, quote=JPY; convert quote PV to USD at 1 / spot
    spot = 150.0
    r_usd, r_jpy, tau = 0.05, 0.005, 0.5
    fair_fwd = FXForwardPricer.cip_theoretical_forward(
        spot, r_usd, r_jpy, tau, pair="USDJPY", days=180
    )
    vr_at_fair = FXForwardPricer.price_forward_result(
        spot=spot,
        strike_outright=fair_fwd,
        r_base=r_usd,
        r_quote=r_jpy,
        tenor_years=tau,
        pair="USDJPY",
        notional_base=1_000_000.0,
        days=180,
        base_currency="USD",
        fx_rate_quote_to_base=1.0 / spot,
    )
    assert vr_at_fair.is_valid()
    assert vr_at_fair.currency == "JPY"
    assert abs(vr_at_fair.present_value) < 1e-6
    assert abs(vr_at_fair.present_value_base) < 1e-6

    vr_itm = FXForwardPricer.price_forward_result(
        spot=spot,
        strike_outright=fair_fwd - 2.0,
        r_base=r_usd,
        r_quote=r_jpy,
        tenor_years=tau,
        pair="USDJPY",
        notional_base=1_000_000.0,
        days=180,
        base_currency="USD",
        fx_rate_quote_to_base=1.0 / spot,
    )
    df_jpy = 1.0 / (1.0 + r_jpy * (180.0 / 360.0))
    assert vr_itm.present_value == pytest.approx(1_000_000.0 * 2.0 * df_jpy, rel=1e-9)
    assert vr_itm.present_value_base == pytest.approx(vr_itm.present_value / spot, rel=1e-9)


def test_calendar_spread_simple_discounting_and_defaults():
    res_default = FXForwardPricer.calendar_spread(1.0860, 1.0920, 0.25, 1.25)
    assert res_default["df_quote_near"] == pytest.approx(1.0, rel=1e-12)
    assert res_default["df_quote_far"] == pytest.approx(1.0, rel=1e-12)
    assert res_default["discounted_spread_outright"] == pytest.approx(0.0060, rel=1e-9)
    assert res_default["pv_quote"] == pytest.approx(0.0060, rel=1e-9)

    res_simple = FXForwardPricer.calendar_spread(
        1.0860, 1.0920, 0.25, 1.25, r_quote=0.04, notional_base=2_000_000.0
    )
    df1 = 1.0 / (1.0 + 0.04 * 0.25)
    df2 = 1.0 / (1.0 + 0.04 * 1.25)
    assert res_simple["df_quote_near"] == pytest.approx(df1, rel=1e-12)
    assert res_simple["df_quote_far"] == pytest.approx(df2, rel=1e-12)
    assert res_simple["pv_quote"] == pytest.approx(2_000_000.0 * (1.0920 * df2 - 1.0860 * df1), rel=1e-9)


def test_ois_ladder_preserves_per_leg_bases_and_aggregates_events():
    t0 = dt.date(2026, 6, 1)
    event_day = dt.date(2026, 6, 15)
    meetings = [
        {"meeting_date": event_day, "delta_bps": 25.0, "leg": "base", "central_bank": "ECB"},
        {"meeting_date": event_day, "delta_bps": -25.0, "leg": "quote", "central_bank": "BOE"},
    ]
    turns = [
        {"turn_date": event_day, "turn_type": "Tax-Day", "jump_points": 2.0},
        {"turn_date": event_day, "turn_type": "IMM", "jump_points": 3.5},
    ]
    ladder = FXForwardPricer.build_daily_points_ladder(
        spot=0.8500,
        pair="EURGBP",
        val_date=t0,
        days_lookahead=20,
        base_rate=0.03,
        quote_rate=0.045,
        meetings=meetings,
        turns=turns,
    )
    row_pre = next(r for r in ladder if r["date"] == dt.date(2026, 6, 10))
    # EUR ACT/360 vs GBP ACT/365 before any meetings
    expected_slope = 0.8500 * ((0.045 / 365.0) - (0.03 / 360.0)) * 10000.0
    assert row_pre["daily_slope"] == pytest.approx(expected_slope, abs=1e-4)

    row_ev = next(r for r in ladder if r["date"] == event_day)
    assert row_ev["cb_meeting"] == "ECB + BOE"
    assert row_ev["turn_type"] == "Tax-Day + IMM"
    assert row_ev["turn_jump_points"] == pytest.approx(5.5, abs=1e-4)
    assert row_ev["cb_step_bps"] == pytest.approx(0.0, abs=1e-9)


def test_price_forward_result_eurusd_short_and_error_handling():
    vr_short = FXForwardPricer.price_forward_result(
        spot=1.0850,
        strike_outright=1.0900,
        r_base=0.03,
        r_quote=0.05,
        tenor_years=0.5,
        pair="EURUSD",
        notional_base=500_000.0,
        direction=-1.0,
        valuation_date=dt.date(2026, 6, 1),
    )
    assert vr_short.is_valid()
    assert vr_short.currency == "USD"
    assert vr_short.fx_rate_to_base == pytest.approx(1.0, rel=1e-12)
    assert vr_short.present_value_base == pytest.approx(vr_short.present_value, rel=1e-12)
    assert len(vr_short.inputs_hash) == 16

    vr_err = FXForwardPricer.price_forward_result(
        spot=-1.0,
        strike_outright=1.09,
        r_base=0.03,
        r_quote=0.05,
        tenor_years=0.5,
        pair="EURUSD",
    )
    assert vr_err.status == ValuationStatus.ERROR
    assert not vr_err.is_valid()


def test_ois_ladder_missing_rates_raises_unavailable():
    t0 = dt.date(2026, 6, 1)
    with pytest.raises(ValueError, match="UNAVAILABLE:"):
        FXForwardPricer.build_daily_points_ladder(
            spot=1.0850,
            pair="EURUSD",
            val_date=t0,
            days_lookahead=10,
            base_rate=None,
            quote_rate=None,
            meetings=[],
            turns=[],
        )
    with pytest.raises(ValueError, match="UNAVAILABLE:"):
        FXForwardPricer.build_daily_points_ladder(
            spot=1.0850,
            pair="EURUSD",
            val_date=t0,
            days_lookahead=10,
            base_rate=0.03,
            quote_rate=None,
            meetings=[],
            turns=[],
        )


def test_front_end_ois_curve_normalizes_leg_and_joins_descriptions():
    t0 = dt.date(2026, 6, 1)
    m_day = dt.date(2026, 6, 10)
    meetings = [
        {"meeting_date": m_day, "delta_bps": 25.0, "leg": "BASE", "description": "ECB +25"},
        {"meeting_date": m_day, "delta_bps": 0.0, "leg": "Quote", "description": ""},
        {"meeting_date": m_day, "delta_bps": -25.0, "leg": "Quote", "description": "FOMC -25"},
    ]
    curve = FXForwardPricer.front_end_ois_forward_curve(
        spot=1.1000,
        pair="EURUSD",
        val_date=t0,
        days_lookahead=15,
        base_rate=0.03,
        quote_rate=0.05,
        meetings=meetings,
        turns=[],
    )
    row = next(r for r in curve if r["date"] == m_day)
    row_post = next(r for r in curve if r["date"] == m_day + dt.timedelta(days=1))
    assert row["is_meeting"] is True
    assert row["meeting_event"] == "ECB +25 + FOMC -25"
    assert row_post["base_inst_rate"] == pytest.approx(3.25, abs=1e-4)
    assert row_post["quote_inst_rate"] == pytest.approx(4.75, abs=1e-4)


def test_price_forward_result_invalid_date_and_non_finite_inputs():
    vr_bad_date = FXForwardPricer.price_forward_result(
        spot=1.0850,
        strike_outright=1.0900,
        r_base=0.03,
        r_quote=0.05,
        tenor_years=0.5,
        pair="EURUSD",
        valuation_date="not-a-valid-date",
    )
    assert vr_bad_date.status == ValuationStatus.ERROR
    assert not vr_bad_date.is_valid()

    vr_nan = FXForwardPricer.price_forward_result(
        spot=1.0850,
        strike_outright=float("nan"),
        r_base=0.03,
        r_quote=0.05,
        tenor_years=0.5,
        pair="EURUSD",
    )
    assert vr_nan.status == ValuationStatus.ERROR
    assert not vr_nan.is_valid()

    vr_inf = FXForwardPricer.price_forward_result(
        spot=float("inf"),
        strike_outright=1.0900,
        r_base=0.03,
        r_quote=0.05,
        tenor_years=0.5,
        pair="EURUSD",
    )
    assert vr_inf.status == ValuationStatus.ERROR
    assert not vr_inf.is_valid()


def test_calendar_spread_validates_finite_and_non_negative_near_tenor():
    with pytest.raises(ValueError, match="finite"):
        FXForwardPricer.calendar_spread(float("nan"), 1.0920, 0.25, 1.25)
    with pytest.raises(ValueError, match="finite"):
        FXForwardPricer.calendar_spread(1.0860, 1.0920, 0.25, 1.25, r_quote=float("inf"))
    with pytest.raises(ValueError, match="negative"):
        FXForwardPricer.calendar_spread(1.0860, 1.0920, -0.1, 1.25)


def test_provider_failures_log_warnings(monkeypatch, caplog):
    import logging
    import src.pricing.turn_predictor as tp
    import src.strategies.turn_detector as td

    def _boom(*args, **kwargs):
        raise RuntimeError("provider offline")

    monkeypatch.setattr(td, "get_central_bank_meetings", _boom)
    monkeypatch.setattr(tp.TurnPredictor, "resolve_turns", classmethod(_boom))
    monkeypatch.setattr(td, "get_turns_in_interval", _boom)

    with caplog.at_level(logging.WARNING, logger="src.pricing.fx_forward_pricer"):
        meetings, turns, _ = FXForwardPricer._resolve_ladder_events(
            "EURUSD", dt.date(2026, 6, 1), dt.date(2026, 6, 30), 1.085, 360.0, None, None
        )
    assert meetings == []
    assert turns == []
    assert any("Failed to resolve central bank meetings" in rec.message for rec in caplog.records)
    assert any("TurnPredictor.resolve_turns failed" in rec.message for rec in caplog.records)
    assert any("Fallback get_turns_in_interval failed" in rec.message for rec in caplog.records)
