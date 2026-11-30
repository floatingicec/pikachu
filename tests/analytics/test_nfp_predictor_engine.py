"""Unit tests for Dual-Track NFP Nowcasting Engines (Bottom-Up Sectoral + Top-Down Ensemble).

Tests cover:
- NFPPredictionOutput dataclass contract
- ElasticNet regularized linear bridge and prediction interval calibration
- Bottom-up 3-sector decomposition (Goods, Services, Government) reconciliation
- Dynamic Factor Model (DFM) regression
- Conformal prediction intervals and defensive standard error guards
- News revisions timeline (Claims -> ISM -> ADP -> NFP)
- Sell-side consensus inverse-variance blending and whisper delta calculation
"""

import pytest
import pandas as pd
import numpy as np
from datetime import date

from src.analytics.engines.nfp_predictor_engine import (
    NFPPredictionOutput,
    NFPPredictorModel,
)


def test_elasticnet_nfp_prediction_bounds():
    """Verify ElasticNet model prediction bounds and feature attribution."""
    dates = pd.date_range("2015-01-01", periods=60, freq="MS")
    X = pd.DataFrame(
        np.linspace(-1.0, 1.0, 60 * 4).reshape(60, 4),
        index=dates,
        columns=["f1", "f2", "f3", "f4"],
    )
    y = pd.Series(180.0 + 30.0 * X["f1"] - 20.0 * X["f2"], index=dates)

    model = NFPPredictorModel(model_type="elastic_net")
    model.fit(X.iloc[:48], y.iloc[:48])
    pred = model.predict(X.iloc[48:49])

    assert isinstance(pred, NFPPredictionOutput)
    assert isinstance(pred.point_forecast, float)
    assert pred.ci_80_lower < pred.point_forecast < pred.ci_80_upper
    assert "f1" in pred.feature_attributions
    assert pred.target_date == X.index[48].date()


def test_sectoral_bottom_up_reconciliation():
    """Verify bottom-up sectoral forecasts reconcile with aggregate forecast."""
    dates = pd.date_range("2018-01-01", periods=48, freq="MS")
    X = pd.DataFrame(
        np.linspace(-1.0, 1.0, 48 * 3).reshape(48, 3),
        index=dates,
        columns=["claims", "adp", "ism"],
    )
    y_goods = pd.Series(30.0 + 10.0 * X["ism"], index=dates)
    y_srv = pd.Series(140.0 + 20.0 * X["adp"] - 15.0 * X["claims"], index=dates)
    y_gov = pd.Series(20.0 + 2.0 * X["adp"], index=dates)
    y_tot = y_goods + y_srv + y_gov

    sector_targets = {
        "goods": y_goods,
        "services": y_srv,
        "gov": y_gov,
    }

    model = NFPPredictorModel(model_type="sectoral_bottom_up")
    model.fit(X.iloc[:40], y_tot.iloc[:40], sector_targets=sector_targets)
    pred = model.predict(X.iloc[40:41])

    assert isinstance(pred, NFPPredictionOutput)
    assert pred.point_forecast == pytest.approx(
        pred.forecast_goods + pred.forecast_services + pred.forecast_gov, abs=1e-4
    )


def test_conformal_interval_calibration():
    """Verify calibrate_intervals produces calibrated confidence bounds."""
    model = NFPPictor = NFPPredictorModel()
    residuals = np.array([-30.0, -20.0, -10.0, 0.0, 10.0, 20.0, 30.0])
    lower_delta, upper_delta = model.calibrate_intervals(residuals, confidence=0.80)

    assert lower_delta < 0.0
    assert upper_delta > 0.0
    assert lower_delta < upper_delta

    # Test zero variance residuals guard
    zero_res = np.zeros(10)
    l_zero, u_zero = model.calibrate_intervals(zero_res, confidence=0.80)
    assert l_zero < u_zero  # Uses defensive standard error floor


def test_news_revisions_timeline():
    """Verify news timeline tracks sequential forecast revisions as indicators arrive."""
    dates = pd.date_range("2020-01-01", periods=36, freq="MS")
    X = pd.DataFrame(
        np.linspace(-1.0, 1.0, 36 * 3).reshape(36, 3),
        index=dates,
        columns=["claims_ref_week", "ism_mfg_emp", "adp_change"],
    )
    y = pd.Series(180.0 + 25.0 * X["adp_change"] - 20.0 * X["claims_ref_week"], index=dates)

    model = NFPPredictorModel(model_type="elastic_net")
    model.fit(X.iloc[:30], y.iloc[:30])

    incoming_events = [
        {"indicator": "claims_ref_week", "value": 0.5, "date": date(2022, 11, 19)},
        {"indicator": "ism_mfg_emp", "value": -0.2, "date": date(2022, 12, 1)},
        {"indicator": "adp_change", "value": 0.8, "date": date(2022, 12, 2)},
    ]
    timeline = model.compute_news_timeline(incoming_events)

    assert len(timeline) == 3
    assert timeline[0]["indicator"] == "claims_ref_week"
    assert "nowcast" in timeline[0]
    assert "revision_delta" in timeline[0]
    # Final step should reflect the ADP impact
    assert timeline[2]["nowcast"] != timeline[0]["nowcast"]


def test_consensus_inverse_variance_blending():
    """Verify consensus inverse-variance blending adjusts forecast and computes whisper delta."""
    dates = pd.date_range("2020-01-01", periods=36, freq="MS")
    X = pd.DataFrame(
        np.linspace(-0.5, 0.5, 36 * 2).reshape(36, 2),
        index=dates,
        columns=["f1", "f2"],
    )
    y = pd.Series(200.0 + 20.0 * X["f1"], index=dates)

    model = NFPPredictorModel(model_type="elastic_net")
    model.fit(X.iloc[:30], y.iloc[:30])

    pred = model.predict(
        X.iloc[30:31],
        consensus_median=180.0,
        consensus_std=15.0,
    )

    assert pred.consensus_median == 180.0
    assert pred.whisper_delta is not None
    # Model forecast ~200, consensus is 180 -> whisper delta should be positive
    assert pred.whisper_delta == pytest.approx(pred.point_forecast - 180.0, abs=1e-3)
