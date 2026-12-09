import datetime

import numpy as np
import pytest

from src.pricing.rates.fixing_predictor.stage2_residual import _obs_to_feature_dict
from src.pricing.rates.fixing_predictor.types import BenchmarkId, MarketObservation


def _obs(ts: datetime.datetime, **kw) -> MarketObservation:
    return MarketObservation(
        benchmark_id=BenchmarkId.HIBOR_ON, timestamp=ts, policy_rate=4.75, us_sofr=4.85,
        prior_fixing=4.60, spot_fx=7.80, forward_points=-18.0, forward_tenor_days=1,
        liquidity_metric=48.0, **kw,
    )


def test_obs_dict_populates_deterministic_calendar_keys_only():
    feats = _obs_to_feature_dict(_obs(datetime.datetime(2026, 12, 1, 9, 30)))
    assert feats["fwd30_turn_roll_delta_bps"] == pytest.approx(1.8333333, abs=1e-6)  # year-end rolls in
    assert feats["fwd30_turn_count"] >= 1.0 and np.isfinite(feats["fwd30_turn_prior_bps_sum"])
    assert feats["fwd30_fomc_count"] >= 0.0 and np.isfinite(feats["fwd30_fomc_roll_delta"])
    assert feats["is_any_turn"] == 0.0
    assert "har_rv_1d" not in feats and "cnh_cnrr007_pit" not in feats


def test_obs_dict_is_any_turn_on_year_end_and_roll_out_negative():
    ye = _obs_to_feature_dict(_obs(datetime.datetime(2026, 12, 31, 9, 30), is_month_end=True, is_quarter_end=True))
    assert ye["is_any_turn"] == 1.0
    out = _obs_to_feature_dict(_obs(datetime.datetime(2027, 1, 1, 9, 30)))
    assert out["fwd30_turn_roll_delta_bps"] < -0.5
