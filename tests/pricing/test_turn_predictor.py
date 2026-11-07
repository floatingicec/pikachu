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
    pred = TurnPredictor.predict_turn(
        pair="USDJPY",
        turn=target_turn,
        spot=155.0,
        historical_turns=analogs,
        ref_date=dt.date(2026, 11, 1),
        half_life_years=2.0,
    )
    assert pred["source"] == "historical_similar"
    assert pred["n_obs"] == 2
    # Recency-weighted mean/median leans closer to 2025 (-220 bps) than 2024 (-140 bps)
    assert -225.0 <= pred["jump_rate_bps"] <= -180.0
    assert pred["min_bps"] <= pred["jump_rate_bps"] <= pred["max_bps"]
    assert pred["jump_points"] < 0.0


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
