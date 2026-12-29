"""Unit tests for TurnPredictor: historical similar-turn TN extraction, recency weighting, and manual overrides."""
from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import pandas as pd
import pytest

from src.pricing.fx_forward_pricer import FXForwardPricer
from src.pricing.turn_predictor import TurnPredictor
from src.strategies.turn_detector import (
    add_joint_business_days,
    get_turns_in_interval,
    is_joint_business_day,
)


def _build_synthetic_tn_history(
    pair: str = "USDJPY",
    spot_val: float = 150.0,
    normal_daily_pts: float = -1.5,
    ye_2024_jump_bps: float = -160.0,
    ye_2025_jump_bps: float = -220.0,
) -> tuple[pd.Series, pd.Series]:
    """Constructs a 2.5-year daily TN and Spot history with known Year-End turn spikes."""
    start = dt.date(2024, 6, 1)
    end = dt.date(2026, 10, 31)

    ye_turns = get_turns_in_interval(start, end, pair=pair, types=["Year-End"])
    turn_by_start = {t["turn_start"]: t for t in ye_turns}

    dates = []
    tn_vals = []
    spot_vals = []

    cur = start
    while cur <= end:
        if is_joint_business_day(cur, pair=pair):
            # In T+2 pairs, trade date T_obs has TOM = cur + 1bd, SPOT = cur + 2bd
            tom_date = add_joint_business_days(cur, 1, pair=pair)
            spot_date = add_joint_business_days(tom_date, 1, pair=pair)
            period_days = max(1, (spot_date - tom_date).days)
            pts = normal_daily_pts * float(period_days)

            if tom_date in turn_by_start:
                t_info = turn_by_start[tom_date]
                bps = ye_2024_jump_bps if tom_date.year == 2024 else ye_2025_jump_bps
                jump_pts = FXForwardPricer.turn_jump_to_points(
                    spot=spot_val,
                    jump_rate_bps=bps,
                    pair=pair,
                    turn_days=t_info["turn_days"],
                )
                pts += jump_pts

            dates.append(pd.Timestamp(cur))
            tn_vals.append(pts)
            spot_vals.append(spot_val)
        cur += dt.timedelta(days=1)

    idx = pd.DatetimeIndex(dates)
    return pd.Series(tn_vals, index=idx, name="TN"), pd.Series(spot_vals, index=idx, name="Spot")


def test_measure_historical_turns_recovers_injected_jumps():
    hist_tn, hist_spot = _build_synthetic_tn_history(
        pair="USDJPY",
        spot_val=150.0,
        normal_daily_pts=-1.5,
        ye_2024_jump_bps=-160.0,
        ye_2025_jump_bps=-220.0,
    )
    analogs = TurnPredictor.measure_historical_turns(
        pair="USDJPY",
        hist_tn=hist_tn,
        hist_spot=hist_spot,
        ref_date=dt.date(2026, 11, 1),
        types=["Year-End"],
    )
    ye_analogs = [a for a in analogs if a["signature"] == "Year-End"]
    assert len(ye_analogs) == 2
    bps_2024 = [a["jump_rate_bps"] for a in ye_analogs if a["turn_start"].year == 2024][0]
    bps_2025 = [a["jump_rate_bps"] for a in ye_analogs if a["turn_start"].year == 2025][0]
    assert math.isclose(bps_2024, -160.0, abs_tol=2.0)
    assert math.isclose(bps_2025, -220.0, abs_tol=2.0)


def test_predict_turn_recency_weighted_and_band():
    hist_tn, hist_spot = _build_synthetic_tn_history(
        pair="USDJPY",
        spot_val=150.0,
        normal_daily_pts=-1.5,
        ye_2024_jump_bps=-140.0,
        ye_2025_jump_bps=-220.0,
    )
    analogs = TurnPredictor.measure_historical_turns(
        pair="USDJPY",
        hist_tn=hist_tn,
        hist_spot=hist_spot,
        ref_date=dt.date(2026, 11, 1),
        types=["Year-End"],
    )
    target_turn = get_turns_in_interval(
        dt.date(2026, 12, 15), dt.date(2027, 1, 10), pair="USDJPY", types=["Year-End"]
    )[0]
    # Pure recency-weighted estimate (prior_weight=0.0) leans closer to 2025 (-220 bps) than 2024 (-140 bps)
    pred = TurnPredictor.predict_turn(
        pair="USDJPY",
        turn=target_turn,
        spot=155.0,
        historical_turns=analogs,
        ref_date=dt.date(2026, 11, 1),
        half_life_years=2.0,
        prior_weight=0.0,
    )
    assert pred["source"] == "historical_similar"
    assert pred["n_obs"] == 2
    assert -225.0 <= pred["jump_rate_bps"] <= -180.0
    assert pred["min_bps"] <= pred["jump_rate_bps"] <= pred["max_bps"]
    assert pred["jump_points"] < 0.0

    # Default Empirical-Bayes shrinkage (prior_weight=2.0) shrinks toward USDJPY Year-End prior (-145 bps)
    pred_eb = TurnPredictor.predict_turn(
        pair="USDJPY",
        turn=target_turn,
        spot=155.0,
        historical_turns=analogs,
        ref_date=dt.date(2026, 11, 1),
        half_life_years=2.0,
    )
    assert pred["jump_rate_bps"] < pred_eb["jump_rate_bps"] < -145.0


def test_override_crud_and_precedence(tmp_path: Path):
    cfg_file = tmp_path / "turn_overrides.json"
    hist_tn, hist_spot = _build_synthetic_tn_history(
        pair="USDJPY",
        spot_val=150.0,
        normal_daily_pts=-1.5,
        ye_2024_jump_bps=-150.0,
        ye_2025_jump_bps=-190.0,
    )

    # 1. Pure historical prediction (no overrides)
    resolved_hist = TurnPredictor.resolve_turns(
        pair="USDJPY",
        start_date=dt.date(2026, 12, 15),
        end_date=dt.date(2027, 1, 10),
        spot=155.0,
        types=["Year-End"],
        hist_tn=hist_tn,
        hist_spot=hist_spot,
        overrides_path=cfg_file,
    )
    assert len(resolved_hist) == 1
    assert resolved_hist[0]["source"] == "historical_similar"

    # 2. Save signature override (-250 bps) -> takes precedence over historical_similar
    TurnPredictor.set_override(
        pair="USDJPY",
        key="Year-End",
        jump_rate_bps=-250.0,
        mode="signature",
        note="Signature-level override",
        path=cfg_file,
    )
    resolved_sig = TurnPredictor.resolve_turns(
        pair="USDJPY",
        start_date=dt.date(2026, 12, 15),
        end_date=dt.date(2027, 1, 10),
        spot=155.0,
        types=["Year-End"],
        hist_tn=hist_tn,
        hist_spot=hist_spot,
        overrides_path=cfg_file,
    )
    assert resolved_sig[0]["source"] == "config_signature"
    assert math.isclose(resolved_sig[0]["jump_rate_bps"], -250.0, rel_tol=1e-6)

    # 3. Save specific date override (-310 bps on 2026-12-30) -> takes precedence over config_signature
    TurnPredictor.set_override(
        pair="USDJPY",
        key="2026-12-30",
        jump_rate_bps=-310.0,
        mode="date",
        note="Date-level override",
        path=cfg_file,
    )
    resolved_date = TurnPredictor.resolve_turns(
        pair="USDJPY",
        start_date=dt.date(2026, 12, 15),
        end_date=dt.date(2027, 1, 10),
        spot=155.0,
        types=["Year-End"],
        hist_tn=hist_tn,
        hist_spot=hist_spot,
        overrides_path=cfg_file,
    )
    assert resolved_date[0]["source"] == "config_date"
    assert math.isclose(resolved_date[0]["jump_rate_bps"], -310.0, rel_tol=1e-6)

    # 4. Per-call override (-400 bps) -> highest precedence
    resolved_call = TurnPredictor.resolve_turns(
        pair="USDJPY",
        start_date=dt.date(2026, 12, 15),
        end_date=dt.date(2027, 1, 10),
        spot=155.0,
        types=["Year-End"],
        turn_overrides={"2026-12-30": {"jump_rate_bps": -400.0, "note": "Call override"}},
        hist_tn=hist_tn,
        hist_spot=hist_spot,
        overrides_path=cfg_file,
    )
    assert resolved_call[0]["source"] == "call_override"
    assert math.isclose(resolved_call[0]["jump_rate_bps"], -400.0, rel_tol=1e-6)

    # 5. Remove date override -> falls back to config_signature (-250 bps)
    TurnPredictor.remove_override(pair="USDJPY", key="2026-12-30", mode="date", path=cfg_file)
    resolved_after_rm = TurnPredictor.resolve_turns(
        pair="USDJPY",
        start_date=dt.date(2026, 12, 15),
        end_date=dt.date(2027, 1, 10),
        spot=155.0,
        types=["Year-End"],
        hist_tn=hist_tn,
        hist_spot=hist_spot,
        overrides_path=cfg_file,
    )
    assert resolved_after_rm[0]["source"] == "config_signature"
    assert math.isclose(resolved_after_rm[0]["jump_rate_bps"], -250.0, rel_tol=1e-6)


def test_strip_live_market_turns_ignores_post_horizon_dirty_brackets(tmp_path: Path):
    """Post-horizon brackets (p_far > end_date) must not be treated as turn-free reference slopes."""
    # Pre-turn clean bracket: -1.30 pts/d (2026-12-22 -> 2026-12-29, 7d)
    # Year-End bracket: 2026-12-29 -> 2027-01-08 (10d), carry -13.0 + turn jump -3.2 = -16.2 pts
    # Post-horizon dirty bracket: 2027-01-08 -> 2027-02-08 (31d), extreme slope -3.0 pts/d (outside horizon_end)
    pillar_dates = [
        dt.date(2026, 12, 8),
        dt.date(2026, 12, 22),
        dt.date(2026, 12, 29),
        dt.date(2027, 1, 8),
        dt.date(2027, 2, 8),
    ]
    pillar_points = [0.0, -18.2, -27.3, -43.5, -136.5]
    turns = get_turns_in_interval(dt.date(2026, 12, 7), dt.date(2027, 1, 15), pair="USDJPY")

    stripped_guarded = TurnPredictor.strip_live_market_turns(
        pair="USDJPY",
        spot=155.0,
        turns=turns,
        pillar_dates=pillar_dates,
        pillar_points=pillar_points,
        horizon_end=dt.date(2027, 1, 15),
    )
    ye_turn = next(t for t in turns if t["signature"] == "Year-End")
    ye_key = str(ye_turn["turn_start"])[:10]
    assert math.isclose(stripped_guarded[ye_key]["baseline_slope"], -1.30, abs_tol=1e-3)
    assert math.isclose(stripped_guarded[ye_key]["jump_points"], -3.20, abs_tol=1e-2)
    assert stripped_guarded[ye_key]["jump_rate_bps"] < -100.0

    # resolve_turns automatically passes horizon_end=end_date
    empty_cfg = tmp_path / "empty_overrides.json"
    empty_cfg.write_text('{"by_date": {}, "by_signature": {}}', encoding="utf-8")
    resolved = TurnPredictor.resolve_turns(
        pair="USDJPY",
        start_date=dt.date(2026, 12, 7),
        end_date=dt.date(2027, 1, 15),
        spot=155.0,
        pillar_dates=pillar_dates,
        pillar_points=pillar_points,
        historical_turns=[],
        overrides_path=empty_cfg,
    )
    ye_row = next(t for t in resolved if t["signature"] == "Year-End")
    assert ye_row["source"] == "market_implied_live"
    assert math.isclose(ye_row["jump_points"], -3.20, abs_tol=1e-2)
    assert ye_row["jump_rate_bps"] < -100.0


def test_usdjpy_friday_quote_anchor_prevents_holiday_shift_sign_flip(monkeypatch, tmp_path: Path):
    """Anchoring Fri 2026-12-04 quotes to as_of_date prevents Mon 2026-12-07's +3d JP holiday shift."""
    from src.analytics.engines import fx_points_engine as fpe_mod

    fri_df = pd.DataFrame(
        {
            "Days": [1, 7, 14, 21, 31, 62, 90, 121],
            "Points": [-1.212, -9.260, -18.670, -27.670, -43.850, -84.380, -121.900, -164.000],
        },
        index=["SN", "1W", "2W", "3W", "1M", "2M", "3M", "4M"],
    )

    class _StubScanner:
        def __init__(self, ccy_pair: str = "USDJPY"):
            self.pair = ccy_pair
            self.spot = 155.0
            self.as_of_date = dt.date(2026, 12, 4)
            self.data_source = "canonical_daily_prices"

        def run_analysis(self):
            return fri_df

    monkeypatch.setattr(fpe_mod, "ForwardScanner", _StubScanner)

    calls: list[dt.date | None] = []

    def _stub_measure(cls, pair, hist_tn=None, hist_spot=None, lookback_years=5, ref_date=None, types=None):
        calls.append(ref_date)
        return []

    monkeypatch.setattr(TurnPredictor, "measure_historical_turns", classmethod(_stub_measure))

    empty_cfg = tmp_path / "empty_overrides.json"
    empty_cfg.write_text('{"by_date": {}, "by_signature": {}}', encoding="utf-8")

    res = fpe_mod.FXPointsEngine().get_turn_analysis(
        pair="USDJPY",
        days_lookahead=120,
        val_date=dt.date(2026, 12, 7),
        overrides_path=str(empty_cfg),
    )
    assert res["success"] is True
    assert res["quote_as_of_date"] == "2026-12-04"
    # Historical analogs must be fetched once (reused inside resolve_turns) anchored to quote date
    assert calls == [dt.date(2026, 12, 4)]

    df_t = res["df_turns"]
    ye = df_t[df_t["Signature"] == "Year-End"].iloc[0]
    jan_me = df_t[df_t["Turn Start"] == "2027-01-29"].iloc[0]
    assert ye["Source"] == "market_implied_live"
    assert float(ye["Jump (bps)"]) < -100.0
    assert float(jan_me["Jump (bps)"]) > -100.0
    assert "Trade Signal" in df_t.columns
    assert "Conviction" in df_t.columns
    assert "Edge (pips)" in df_t.columns
    assert isinstance(res.get("turn_trade_ideas"), list)
    assert isinstance(res.get("high_conviction_turn_count"), int)
    assert any(it["trade_conviction"] == "HIGH" for it in res["turn_trade_ideas"])


def test_turn_trade_idea_classification_and_ui_card():
    """TurnPredictor classifies |Rich/Cheap| >= 50 bps as HIGH BUY/SELL TURN and 25-50 bps as WATCH."""
    high_sell = TurnPredictor.classify_turn_trade_idea(
        {"pair": "USDJPY", "turn_days": 5, "market_implied_bps": -125.5, "rich_cheap_bps": 76.7},
        spot=155.0,
    )
    assert high_sell["trade_signal"] == "SELL TURN"
    assert high_sell["trade_conviction"] == "HIGH"
    assert high_sell["expected_edge_bps"] == 76.7
    assert high_sell["expected_edge_pips"] > 0

    high_buy = TurnPredictor.classify_turn_trade_idea(
        {"pair": "USDCNH", "turn_days": 1, "market_implied_bps": -110.2, "rich_cheap_bps": -115.8},
        spot=6.70,
    )
    assert high_buy["trade_signal"] == "BUY TURN"
    assert high_buy["trade_conviction"] == "HIGH"

    watch_buy = TurnPredictor.classify_turn_trade_idea(
        {"pair": "USDHKD", "turn_days": 3, "market_implied_bps": 2.2, "rich_cheap_bps": -29.9},
        spot=7.84,
    )
    assert watch_buy["trade_signal"] == "WATCH BUY"
    assert watch_buy["trade_conviction"] == "WATCH"

    neutral = TurnPredictor.classify_turn_trade_idea(
        {"pair": "USDJPY", "turn_days": 3, "market_implied_bps": -15.0, "rich_cheap_bps": -10.0},
        spot=155.0,
    )
    assert neutral["trade_signal"] == "NEUTRAL"
    assert neutral["trade_conviction"] == "NONE"

    no_strip = TurnPredictor.classify_turn_trade_idea(
        {"pair": "USDJPY", "turn_days": 3, "market_implied_bps": None, "rich_cheap_bps": None},
        spot=155.0,
    )
    assert no_strip["trade_signal"] == "NEUTRAL"
    assert no_strip["expected_edge_pips"] is None


def test_forward_scanner_scoring_is_symmetric_without_negative_carry_short_bias():
    """Cheap tenors (Z < -1.5) emit BUY even on negative-carry pairs, and curve signal is mean-reverting."""
    from src.strategies.fwdscanner import ForwardScanner

    # Marginal 1.6σ alone without basis/momentum confirmation stays WATCH (avoids low-conviction churn)
    score_watch, lbl_watch = ForwardScanner.score_tenor_signal(
        z_score=-1.6, basis_z=0.0, roll_down_bps=0.0, mom_1m=0.0
    )
    assert 1.0 <= score_watch < 3.0
    assert lbl_watch == "WATCH"

    # Strong cheap extreme (or Z + Basis confirmation) fires BUY even on negative-carry pairs
    score_cheap, lbl_cheap = ForwardScanner.score_tenor_signal(
        z_score=-2.4, basis_z=-0.5, roll_down_bps=0.0, mom_1m=-0.02
    )
    assert score_cheap >= 3.0
    assert lbl_cheap == "BUY"

    score_rich, lbl_rich = ForwardScanner.score_tenor_signal(
        z_score=2.4, basis_z=0.5, roll_down_bps=0.0, mom_1m=0.02
    )
    assert score_rich <= -3.0
    assert lbl_rich == "SELL"
    assert math.isclose(score_cheap, -score_rich, abs_tol=1e-9)

    score_flat, lbl_flat = ForwardScanner.score_tenor_signal(
        z_score=0.0, basis_z=0.0, roll_down_bps=0.0, mom_1m=0.0
    )
    assert score_flat == 0.0
    assert lbl_flat == "NEUTRAL"

    # Mean-reverting curve signal at 2.0 sigma threshold
    assert ForwardScanner.classify_curve_signal(-2.5) == "STEEPENER"
    assert ForwardScanner.classify_curve_signal(2.5) == "FLATTENER"
    assert ForwardScanner.classify_curve_signal(-1.6) == "NEUTRAL"
    assert ForwardScanner.classify_curve_signal(1.6) == "NEUTRAL"


