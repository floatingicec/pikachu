# -*- coding: utf-8 -*-
"""Unit & live-DB verification tests for the FX Options Trade-Idea Board & P0 fixes."""
from __future__ import annotations

import json
import math
import time

import numpy as np
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.analytics.engines.fx_options_idea_engine import (
    IDEA_COLUMNS,
    PLAYBOOK_LABELS,
    build_fx_options_idea_board,
    format_pair_direction,
)
from src.analytics.engines.fx_vol_screener_engine import _classify_and_score
from src.pricing.fx_exotics_grid_engine import (
    _compute_regime_mask,
    _rolling_path_extremes,
    compute_exotics_grids,
    compute_vanilla_spread_grids,
)
from src.pricing.fx_sabr_slv_pricer import (
    _fx_delta_scalar,
    calibrate_fx_sabr_smile,
    sabr_halfway_decay,
    sabr_monthly_roll_down,
    sabr_strike_for_delta,
    vv_solve_dnt_corridor,
)
from src.pricing.options_scanner import OptionsScanner


def test_format_pair_direction_unambiguous():
    assert format_pair_direction("EURUSD", "CALL") == "EUR Call / USD Put"
    assert format_pair_direction("EURUSD", "CALL", short=True) == "EUR C / USD P"
    assert format_pair_direction("EURUSD", "PUT", short=True) == "EUR P / USD C"
    assert format_pair_direction("USDJPY", "CALL", short=True) == "USD C / JPY P"
    assert format_pair_direction("USDJPY", "PUT", short=True) == "USD P / JPY C"


def test_sabr_strike_for_delta_spot_and_pa_spot():
    tau = 91.0 / 365.0
    for pair, spot, rd, rf, atm, rr25, bf25 in (
        ("EURUSD", 1.0700, 0.043, 0.028, 0.068, -0.008, 0.002),
        ("USDJPY", 161.50, 0.013, 0.043, 0.075, -0.015, 0.0035),
    ):
        sm = calibrate_fx_sabr_smile(pair, spot, tau, rd, rf, atm, rr25=rr25, bf25=bf25)
        for is_call in (True, False):
            for target_d in (0.25, 0.15):
                k = sabr_strike_for_delta(sm, target_d, is_call)
                assert k > 0.0 and math.isfinite(k)
                achieved = abs(_fx_delta_scalar(spot, k, tau, rd, rf, sm.vol(k), is_call, sm.delta_type))
                assert achieved == pytest.approx(target_d, abs=0.015)


def test_signed_roll_down_and_true_digital_decay():
    tau = 91.0 / 365.0
    sm_jp = calibrate_fx_sabr_smile("USDJPY", 161.50, tau, 0.013, 0.043, 0.075, rr25=-0.015, bf25=0.0035)
    k_c = sabr_strike_for_delta(sm_jp, 0.25, True)
    b_c = sabr_strike_for_delta(sm_jp, 0.10, True)

    van_dec = sabr_halfway_decay(sm_jp, k_c, True, opt_class="vanilla")
    dig_dec = sabr_halfway_decay(sm_jp, k_c, True, opt_class="digital", payout_role="BASE")
    assert math.isfinite(van_dec) and math.isfinite(dig_dec)
    assert abs(van_dec - dig_dec) > 1.0, f"Digital decay should differ from vanilla: van={van_dec}, dig={dig_dec}"

    # Verify unclamped signed roll-down returns real non-zero values (negative allowed when positive carry!)
    rko_roll = sabr_monthly_roll_down(sm_jp, k_c, True, "rko", barrier=b_c)
    erko_roll = sabr_monthly_roll_down(sm_jp, k_c, True, "erko", barrier=b_c)
    assert math.isfinite(rko_roll) and math.isfinite(erko_roll)
    assert abs(rko_roll) > 0.01 or abs(erko_roll) > 0.01


def test_vv_dnt_corridor_responds_to_smile_bf():
    tau = 91.0 / 365.0
    sm_low_bf = calibrate_fx_sabr_smile("EURUSD", 1.07, tau, 0.043, 0.028, 0.070, rr25=0.0, bf25=0.0005)
    sm_hi_bf = calibrate_fx_sabr_smile("EURUSD", 1.07, tau, 0.043, 0.028, 0.070, rr25=0.0, bf25=0.0080)
    d_lo = vv_solve_dnt_corridor(sm_low_bf, 0.10, payout_role="QUOTE")
    d_hi = vv_solve_dnt_corridor(sm_hi_bf, 0.10, payout_role="QUOTE")
    assert d_lo["price_pct"] == pytest.approx(10.0, abs=0.25)
    assert d_hi["price_pct"] == pytest.approx(10.0, abs=0.25)
    assert abs(d_hi["otms_pct"] - d_lo["otms_pct"]) > 0.02


def test_ohlc_path_extremes_and_regime_masks():
    close = np.array([100.0, 100.5, 100.2, 100.8, 100.4, 101.0])
    high = np.array([100.4, 102.5, 100.6, 101.2, 100.9, 101.5])
    low = np.array([99.5, 99.9, 98.0, 100.1, 100.0, 100.4])
    pmax_c, pmin_c = _rolling_path_extremes(close, 3)
    pmax_o, pmin_o = _rolling_path_extremes(high, 3, low_arr=low)
    assert np.all(pmax_o >= pmax_c)
    assert np.all(pmin_o <= pmin_c)
    assert pmax_o[0] == pytest.approx(102.5)
    assert pmin_o[0] == pytest.approx(98.0)

    # Regime filters strictly causal & return valid subsets
    idx = pd.bdate_range("2023-01-01", periods=300)
    rng = np.random.default_rng(123)
    rets = rng.normal(0.0, 0.005, size=300)
    rets[150:220] *= 2.8  # high-vol regime
    ser = pd.Series(100.0 * np.exp(np.cumsum(rets)), index=idx)
    base_mask = np.ones(len(ser) - 21, dtype=bool)
    for mode in ("all", "vol_match", "trend_match", "low_vol", "high_vol"):
        mask, summary = _compute_regime_mask(ser, base_mask, mode)
        assert len(mask) == len(base_mask)
        assert int(np.sum(mask)) >= 15
        assert isinstance(summary, str) and len(summary) > 3


def test_low_vol_rich_vrp_signal_classification():
    # Exact live USDJPY profile that used to get suppressed to NEUTRAL!
    score, label, struct = _classify_and_score({
        "iv_pct": 6.00,
        "vrp_pts": 2.31,
        "iv_hv_ratio": 6.00 / 3.70,
        "iv_zscore_1y": -1.6,
        "rr25_zscore_1y": -0.4,
        "bf25_zscore_1y": 0.2,
        "be_beat_rate_pct": 44.0,
        "days_to_event": 28.0,
        "event_implied_vol_pct": float("nan"),
    })
    assert label == "RICH VOL"
    assert "DNT" in struct or "Carry" in struct
    assert score >= 25.0


def test_live_12pair_scanner_speed_and_idea_board_end_to_end():
    pairs_12 = [
        "EURUSD", "USDJPY", "GBPUSD", "AUDUSD", "NZDUSD", "USDCHF",
        "USDCAD", "USDCNH", "USDKRW", "USDSGD", "USDINR", "USDMXN",
    ]
    sc = OptionsScanner()
    t0 = time.perf_counter()
    mats = sc.calculate_scanner_metrics(pairs_12, strike_mode="delta_25", rko_mode="vv_fast")
    scan_s = time.perf_counter() - t0
    assert scan_s < 8.0, f"12-pair delta_25 scan too slow: {scan_s:.2f}s"
    assert mats["strike_mode"] == "delta_25"
    assert not mats["Vanilla"]["CALL"].empty
    assert "1m_%tile" in mats["Vanilla"]["CALL"].columns
    assert "3m_Dir_Label" in mats["Vanilla"]["CALL"].columns
    assert "3m_Hist_Surv_%" in mats["DNT"].columns
    assert "3m_DNT_Edge_%" in mats["DNT"].columns
    assert "3m_Spot in range" not in mats["DNT"].columns

    # No fake 300x USDCNH digital multiple under 25D convention!
    dig_c = mats["Digital"]["CALL"]
    cnh_row = dig_c[dig_c["CCY"] == "USDCNH"]
    if not cnh_row.empty:
        cnh_px = float(cnh_row.iloc[0]["3m_Price"])
        assert 5.0 < cnh_px < 60.0, f"USDCNH 25D Call Digital unrealistic: {cnh_px}%"

    # Idea board end-to-end
    board = build_fx_options_idea_board(
        pairs_12[:10], tenor="3M", strike_mode="delta_25", regime_filter="all", scanner_matrices=mats
    )
    ideas = board["ideas_df"]
    assert list(ideas.columns) == list(IDEA_COLUMNS)
    assert len(ideas) >= 5
    assert set(ideas["playbook"].unique()).issubset(set(PLAYBOOK_LABELS.keys()))
    assert board["elapsed_s"] < 15.0

    # Strict JSON serializability check on top records
    top_df = ideas.head(10).astype(object)
    sample_records = top_df.where(pd.notnull(top_df), None).to_dict("records")
    json.dumps(sample_records, cls=PlotlyJSONEncoder, allow_nan=False)

    # Live exotics grid now exposes Long_Edge_%, Short_Edge_%, OHLC monitoring %, and catalysts
    grid = compute_exotics_grids("EURUSD", direction="CALL", erko_tenor_months=3, lookback_years=3, regime_filter="vol_match")
    assert {"Long_Edge_%", "Short_Edge_%"}.issubset(grid["digital_df"].columns)
    assert {"Long_Edge_%", "Short_Edge_%", "RKO_Sweet_Hit_%"}.issubset(grid["erko_df"].columns)
    assert grid["regime_filter"] == "vol_match"
    assert isinstance(grid["ohlc_monitoring_pct"], float)
    assert isinstance(grid["catalysts_in_tenor"], list)


def test_live_vanilla_call_and_put_spread_grids_invariants():
    pack = compute_vanilla_spread_grids("EURUSD", tenor_months=3, lookback_years=3, regime_filter="all")
    assert pack["pair"] == "EURUSD" and pack["tenor"] == "3M"
    for key in ("call_spread_df", "put_spread_df"):
        df = pack[key]
        assert not df.empty and len(df) >= 15
        for _, r in df.iterrows():
            assert 0.0 <= float(r["Bid_%"]) <= float(r["Spread_%"]) <= float(r["Ask_%"])
            assert float(r["Spread_%"]) <= float(r["Long_Leg_%"]) + 1e-6
            assert float(r["Max_Payout_%"]) == pytest.approx(float(r["K2_OTM_%"]) - float(r["K1_OTM_%"]), abs=0.05)
            if float(r["Spread_%"]) > 1e-4:
                assert float(r["Max_Payout_x"]) == pytest.approx(float(r["Max_Payout_%"]) / float(r["Spread_%"]), rel=0.02)
            # Undiscounted prob of profit >= max payout hit rate whenever spread < width
            if r["Prob_Profit_%"] is not None and r["Max_Pay_Hit_%"] is not None and float(r["Max_Payout_%"]) > float(r["Spread_%"]):
                assert float(r["Prob_Profit_%"]) >= float(r["Max_Pay_Hit_%"]) - 1e-6
        assert {"Long_Edge_%", "Short_Edge_%", "Roll_1M_%", "Hist_ROI_%"}.issubset(df.columns)
    assert isinstance(pack["catalysts_in_tenor"], list)
