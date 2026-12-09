"""
TDD tests for Task 5: HAR-RV Volatility Scaling in ACI & Live Intraday Bloomberg bdp/bdbars Pass-Through.
"""

from __future__ import annotations

import datetime
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from src.data.access.types import DataResult, DataStatus
from src.pricing.rates.fixing_predictor.backtester import (
    BacktestConfig,
    FixingBacktester,
)
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.intraday import fetch_live_intraday_delta
from src.pricing.rates.fixing_predictor.predictor import RealTimeFixingPredictor
from src.pricing.rates.fixing_predictor.stage3_bayesian import compute_har_rv_scale
from src.pricing.rates.fixing_predictor.types import BenchmarkId, IntradayUpdateResult


def test_intraday_returns_offline_immediately_when_bbg_closed():
    with patch("src.pricing.rates.fixing_predictor.intraday.bbg_healthcheck", return_value={"available": False}):
        res = fetch_live_intraday_delta(
            BenchmarkId.HIBOR_ON,
            prior_row={"spot_fx_pit": 7.80, "fwd_points_pit": -1.0, "us_sofr_pit": 4.35, "cip_implied_pit": 4.00},
            sensitivities={"cip_beta": 0.25, "ois_beta": 0.20},
        )
    assert isinstance(res, IntradayUpdateResult)
    assert res.intraday_live is False and res.applied_update_bps == 0.0 and res.source == "OFFLINE"


def test_intraday_applies_beta_weighted_cip_delta_with_outlier_cap():
    mock_bdp = pd.DataFrame({"PX_LAST": [7.80, 12.0]}, index=["USDHKD Curncy", "HKDON Curncy"])
    with patch("src.pricing.rates.fixing_predictor.intraday.bbg_healthcheck", return_value={"available": True}), \
         patch("src.pricing.rates.fixing_predictor.intraday.bbg_bdp", return_value=mock_bdp):
        res = fetch_live_intraday_delta(
            BenchmarkId.HIBOR_ON,
            prior_row={"spot_fx_pit": 7.80, "fwd_points_pit": -1.0, "us_sofr_pit": 4.35, "cip_implied_pit": 4.00},
            sensitivities={"cip_beta": 0.50, "ois_beta": 0.0},
            as_of=datetime.datetime(2026, 12, 8, 10, 0),
            max_cap_bps=50.0,
        )
    assert res.intraday_live is True and res.was_capped is True
    assert res.source == "BLOOMBERG_BDP"
    assert abs(res.applied_update_bps - 50.0) < 1e-6


def test_har_rv_scale_reacts_faster_to_day1_volatility_jump():
    calm = compute_har_rv_scale({"har_rv_1d": 0.02, "har_rv_5d": 0.02, "har_rv_22d": 0.02})
    spike = compute_har_rv_scale({"har_rv_1d": 0.20, "har_rv_5d": 0.05, "har_rv_22d": 0.02})
    assert spike > calm * 3.0 and calm >= 1e-4


def test_intraday_bdbars_fallback_when_bdp_misses():
    bar_idx = pd.date_range("2026-12-08 09:30", periods=3, freq="5min")
    bars_map = {
        "USDHKD Curncy": pd.DataFrame({"close": [7.80, 7.80, 7.80]}, index=bar_idx),
        "HKD1M Curncy": pd.DataFrame({"close": [-40.0, -35.0, -30.0]}, index=bar_idx),
        "HDSOAA Curncy": pd.DataFrame({"close": [4.10, 4.12, 4.15]}, index=bar_idx),
    }

    def _fake_bdbars(ticker, date1, date2, barsize=5, timezone="Asia/Singapore"):
        return bars_map.get(ticker, pd.DataFrame())

    with patch("src.pricing.rates.fixing_predictor.intraday.bbg_healthcheck", return_value={"available": True}), \
         patch("src.pricing.rates.fixing_predictor.intraday.bbg_bdp", return_value=None), \
         patch("src.pricing.rates.fixing_predictor.intraday.bbg_bdbars", side_effect=_fake_bdbars):
        res = fetch_live_intraday_delta(
            BenchmarkId.HIBOR_1M,
            prior_row={
                "spot_fx_pit": 7.80,
                "fwd_points_pit": -40.0,
                "us_sofr_pit": 4.35,
                "cip_implied_pit": 3.78,
                "ois_1m_pit": 4.05,
            },
            sensitivities={"cip_beta": 0.25, "ois_beta": 0.40},
            as_of=datetime.datetime(2026, 12, 8, 10, 0),
            max_cap_bps=50.0,
        )
    assert res.intraday_live is True
    assert res.source == "BLOOMBERG_BDBARS"
    assert res.ois_delta_bps == pytest.approx(10.0, abs=1e-6)
    assert res.cip_delta_bps > 0.0
    assert res.was_capped is False
    expected = 0.25 * res.cip_delta_bps + 0.40 * res.ois_delta_bps
    assert res.applied_update_bps == pytest.approx(expected, abs=1e-6)


def test_intraday_negative_outlier_cap_at_minus_50_bps():
    mock_bdp = pd.DataFrame({"PX_LAST": [7.80, -18.0]}, index=["USDHKD Curncy", "HKDON Curncy"])
    with patch("src.pricing.rates.fixing_predictor.intraday.bbg_healthcheck", return_value={"available": True}), \
         patch("src.pricing.rates.fixing_predictor.intraday.bbg_bdp", return_value=mock_bdp):
        res = fetch_live_intraday_delta(
            BenchmarkId.HIBOR_ON,
            prior_row={"spot_fx_pit": 7.80, "fwd_points_pit": -1.0, "us_sofr_pit": 4.35, "cip_implied_pit": 4.00},
            sensitivities={"cip_beta": 0.50, "ois_beta": 0.0},
            as_of=datetime.datetime(2026, 12, 8, 10, 0),
            max_cap_bps=50.0,
        )
    assert res.intraday_live is True
    assert res.was_capped is True
    assert res.raw_update_bps < -50.0
    assert res.applied_update_bps == pytest.approx(-50.0, abs=1e-6)


def test_har_rv_scale_handles_partial_nan_all_nan_dataframe_and_floor():
    partial = compute_har_rv_scale({"har_rv_1d": np.nan, "har_rv_5d": 0.04, "har_rv_22d": 0.02})
    assert partial == pytest.approx((0.30 * 0.04 + 0.20 * 0.02) / 0.50, abs=1e-12)

    all_nan = compute_har_rv_scale(
        {"har_rv_1d": np.nan, "har_rv_5d": np.nan, "har_rv_22d": np.nan},
        fallback_scale=0.075,
    )
    assert all_nan == pytest.approx(0.075, abs=1e-12)

    floored = compute_har_rv_scale({"har_rv_1d": 0.0, "har_rv_5d": 0.0, "har_rv_22d": 0.0})
    assert floored == pytest.approx(1e-4, abs=1e-12)

    tiny_fb = compute_har_rv_scale({}, fallback_scale=1e-7)
    assert tiny_fb == pytest.approx(1e-4, abs=1e-12)

    df = pd.DataFrame({"har_rv_1d": [0.01, 0.10], "har_rv_5d": [0.01, 0.04], "har_rv_22d": [0.01, 0.02]})
    assert compute_har_rv_scale(df) == pytest.approx(0.50 * 0.10 + 0.30 * 0.04 + 0.20 * 0.02, abs=1e-12)
    assert compute_har_rv_scale(pd.DataFrame(), fallback_scale=0.06) == pytest.approx(0.06, abs=1e-12)


def test_predictor_include_intraday_live_updates_stage3_and_notes(tmp_path, rates_panel_factory):
    end_d = datetime.date(2026, 12, 8)
    panel = rates_panel_factory(BenchmarkId.HIBOR_1M, n_days=120, seed=11)
    panel.index = pd.bdate_range(end=end_d, periods=len(panel), name="date")
    dao = UnifiedFixingDAO(cache_dir=tmp_path)
    dao._write_parquet_cache(BenchmarkId.HIBOR_1M, panel)
    predictor = RealTimeFixingPredictor(dao=dao, config_path=tmp_path / "missing_params.json")
    as_of = datetime.datetime(2026, 12, 8, 10, 0)

    with patch.object(dao, "_read_canonical_sql", return_value=None):
        off_res = predictor.predict(BenchmarkId.HIBOR_1M, as_of, auto_fit=True, include_intraday_live=False)

    for key in (
        "fwd30_turn_count", "fwd30_turn_prior_bps_sum", "fwd30_turn_roll_delta_bps", "fwd30_fomc_count",
        "intraday_live", "intraday_source", "intraday_applied_bps", "intraday_cip_delta_bps",
        "intraday_ois_delta_bps", "intraday_was_capped",
    ):
        assert key in off_res.microstructure_notes
    assert off_res.microstructure_notes["intraday_live"] is False
    assert off_res.microstructure_notes["intraday_source"] == "OFFLINE"

    mock_bdp = pd.DataFrame(
        {"PX_LAST": [7.80, 120.0, float(panel["ois_1m"].iloc[-2]) + 0.25]},
        index=["USDHKD Curncy", "HKD1M Curncy", "HDSOAA Curncy"],
    )
    with patch.object(dao, "_read_canonical_sql", return_value=None), \
         patch("src.pricing.rates.fixing_predictor.intraday.bbg_healthcheck", return_value={"available": True}), \
         patch("src.pricing.rates.fixing_predictor.intraday.bbg_bdp", return_value=mock_bdp):
        live_res = predictor.predict(BenchmarkId.HIBOR_1M, as_of, include_intraday_live=True)

    applied_bps = float(live_res.microstructure_notes["intraday_applied_bps"])
    assert live_res.microstructure_notes["intraday_live"] is True
    assert live_res.microstructure_notes["intraday_source"] == "BLOOMBERG_BDP"
    assert applied_bps > 0.0
    assert live_res.predicted_fixing == pytest.approx(off_res.predicted_fixing + applied_bps / 100.0, abs=2e-4)


def test_backtester_propagates_is_curve_proxy_and_lead_lag_screen(tmp_path, rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=220, seed=17)
    df.attrs["is_curve_proxy"] = True
    cfg = BacktestConfig(
        cv_mode="expanding",
        n_splits=3,
        model_family="ridge_ecm",
        lead_lag_screen=True,
        allow_curve_proxy=True,
    )
    with patch(
        "src.pricing.rates.fixing_predictor.stage2_residual.screen_cross_market_leaders",
        wraps=__import__(
            "src.pricing.rates.fixing_predictor.lead_lag_screener",
            fromlist=["screen_cross_market_leaders"],
        ).screen_cross_market_leaders,
    ) as spy_screen:
        summary, detail = FixingBacktester().run_backtest_on_frame(df, BenchmarkId.HIBOR_ON, cfg)
    assert summary.data_status == DataStatus.DEGRADED
    assert summary.is_curve_proxy is True
    assert len(detail) > 50
    assert spy_screen.call_count >= 3

    dao = UnifiedFixingDAO(cache_dir=tmp_path)
    bt = FixingBacktester(dao=dao)
    res_obj = DataResult(data=df, status=DataStatus.DEGRADED, source="DAO_DATABASE")
    with patch.object(dao, "load_historical_panel", return_value=res_obj) as mock_load:
        s2, _ = bt.run_backtest(BenchmarkId.HIBOR_ON, df.index[0].date(), df.index[-1].date(), cfg)
    assert s2.data_status == DataStatus.DEGRADED
    assert s2.is_curve_proxy is True
    assert mock_load.call_args.kwargs.get("allow_curve_proxy") is True


def test_intraday_strict_tenor_matched_ois_prevents_cross_tenor_bias():
    # SORA_ON uses 1M SDSOAA Curncy -> must strictly use ois_1m_pit even when ois_1w_pit is present
    sora_bdp = pd.DataFrame({"PX_LAST": [3.55]}, index=["SDSOAA Curncy"])
    with patch("src.pricing.rates.fixing_predictor.intraday.bbg_healthcheck", return_value={"available": True}), \
         patch("src.pricing.rates.fixing_predictor.intraday.bbg_bdp", return_value=sora_bdp):
        sora_res = fetch_live_intraday_delta(
            BenchmarkId.SORA_ON,
            prior_row={"ois_1w_pit": 3.10, "ois_1m_pit": 3.45},
            sensitivities={"cip_beta": 0.0, "ois_beta": 0.50},
            as_of=datetime.datetime(2026, 12, 8, 10, 0),
            use_bdbars_fallback=False,
        )
    assert sora_res.intraday_live is True
    assert sora_res.ois_delta_bps == pytest.approx(10.0, abs=1e-6)
    assert sora_res.applied_update_bps == pytest.approx(5.0, abs=1e-6)

    # HIBOR_ON uses 1W HDSO1Z Curncy -> with ONLY ois_1m_pit (no ois_1w_pit), ois_delta_bps must be 0.0
    hk_bdp = pd.DataFrame({"PX_LAST": [7.80, -1.0, 4.20]}, index=["USDHKD Curncy", "HKDON Curncy", "HDSO1Z Curncy"])
    with patch("src.pricing.rates.fixing_predictor.intraday.bbg_healthcheck", return_value={"available": True}), \
         patch("src.pricing.rates.fixing_predictor.intraday.bbg_bdp", return_value=hk_bdp):
        hk_res = fetch_live_intraday_delta(
            BenchmarkId.HIBOR_ON,
            prior_row={
                "spot_fx_pit": 7.80,
                "fwd_points_pit": -1.0,
                "us_sofr_pit": 4.35,
                "ois_1m_pit": 3.80,
            },
            sensitivities={"cip_beta": 0.50, "ois_beta": 0.50},
            as_of=datetime.datetime(2026, 12, 8, 10, 0),
            use_bdbars_fallback=False,
        )
    assert hk_res.intraday_live is True
    assert hk_res.ois_delta_bps == pytest.approx(0.0, abs=1e-12)


def test_intraday_bdbars_normalizes_tz_aware_as_of_to_naive_sgt():
    captured_calls = []
    bar_idx = pd.date_range("2026-12-08 09:50", periods=2, freq="5min")
    bars_map = {
        "USDHKD Curncy": pd.DataFrame({"close": [7.80, 7.80]}, index=bar_idx),
        "HKDON Curncy": pd.DataFrame({"close": [0.0, 2.0]}, index=bar_idx),
    }

    def _spy_bdbars(ticker, date1, date2, barsize=5, timezone="Asia/Singapore"):
        captured_calls.append((ticker, date1, date2))
        return bars_map.get(ticker, pd.DataFrame())

    as_of_utc = datetime.datetime(2026, 12, 8, 2, 0, tzinfo=datetime.timezone.utc)
    with patch("src.pricing.rates.fixing_predictor.intraday.bbg_healthcheck", return_value={"available": True}), \
         patch("src.pricing.rates.fixing_predictor.intraday.bbg_bdp", return_value=None), \
         patch("src.pricing.rates.fixing_predictor.intraday.bbg_bdbars", side_effect=_spy_bdbars):
        res = fetch_live_intraday_delta(
            BenchmarkId.HIBOR_ON,
            prior_row={"spot_fx_pit": 7.80, "fwd_points_pit": -1.0, "us_sofr_pit": 4.35, "cip_implied_pit": 4.00},
            sensitivities={"cip_beta": 0.25, "ois_beta": 0.0},
            as_of=as_of_utc,
        )
    assert res.intraday_live is True and res.source == "BLOOMBERG_BDBARS"
    assert len(captured_calls) == 2
    for _, start_dt, end_dt in captured_calls:
        assert start_dt.tzinfo is None and end_dt.tzinfo is None
        assert end_dt == datetime.datetime(2026, 12, 8, 10, 0)
        assert start_dt == datetime.datetime(2026, 12, 8, 6, 0)

