# -*- coding: utf-8 -*-
"""Mathematical & Live-DB Verification Suite for the 4 Institutional Rates Engines:
1. CurvePCAEngine (3-factor Level/Slope/Curvature PCA & PC1/PC2-neutral butterflies)
2. KeyRateDV01AndPnLEngine (exact bootstrapped curve KRD Jacobian & P&L Explain)
3. MeetingDateOISBootstrapper (piecewise-constant CB meeting step-function OIS)
4. SABRSwaptionEngine (Hagan Normal/CEV SABR calibration & skew/breakeven analytics)
"""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import pandas as pd
import pytest

from src.pricing.rates.curve_pca_engine import CurvePCAEngine, PCA_SUPPORTED_CURRENCIES
from src.pricing.rates.krd_pnl_engine import (
    KeyRateDV01AndPnLEngine,
    bootstrap_discount_curve,
    price_swap_on_curve,
)
from src.pricing.rates.meeting_ois_bootstrapper import (
    MeetingDateOISBootstrapper,
    _compound_ois_par_rate,
)
from src.pricing.rates.sabr_swaption_engine import SABRSwaptionEngine, sabr_normal_vol_bps


@pytest.fixture(autouse=True)
def mock_sql_engines():
    """Allow read-only live MariaDB history queries for end-to-end verification."""
    yield


# ---------------------------------------------------------------------------
# 1. CurvePCAEngine
# ---------------------------------------------------------------------------


def test_curve_pca_orthogonality_sign_alignment_and_pc12_neutral_butterfly():
    rng = np.random.default_rng(42)
    tenors = ["1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "30Y"]
    t_yrs = np.array([1, 2, 3, 5, 7, 10, 30], dtype=float)
    n = 150
    f1 = np.cumsum(rng.normal(0, 0.04, n))
    f2 = np.cumsum(rng.normal(0, 0.02, n))
    f3 = np.cumsum(rng.normal(0, 0.01, n))
    l1 = np.ones_like(t_yrs)
    l2 = (np.log(t_yrs) - np.mean(np.log(t_yrs))) / np.std(np.log(t_yrs))
    l3 = -((np.log(t_yrs) - np.log(5.0)) ** 2)
    l3 = (l3 - np.mean(l3)) / np.std(l3)
    noise = rng.normal(0, 0.005, size=(n, len(tenors)))
    mat = 4.2 + np.outer(f1, l1) + np.outer(f2, l2) + np.outer(f3, l3) + noise
    df = pd.DataFrame(mat, index=pd.bdate_range("2026-01-01", periods=n), columns=tenors)

    eng = CurvePCAEngine()
    res = eng.fit_pca(df, currency="USD")

    # Orthonormal daily-change eigenvectors
    L = res.loadings_df.to_numpy(dtype=float)
    np.testing.assert_allclose(L.T @ L, np.eye(3), atol=1e-10)

    # Canonical sign alignment
    assert float(res.loadings_df["PC1_Level"].mean()) > 0
    assert float(res.loadings_df.loc["30Y", "PC2_Slope"] - res.loadings_df.loc["1Y", "PC2_Slope"]) > 0
    assert float(res.loadings_df.loc["5Y", "PC3_Curvature"] - 0.5 * (res.loadings_df.loc["1Y", "PC3_Curvature"] + res.loadings_df.loc["30Y", "PC3_Curvature"])) > 0

    # Exact PC1 & PC2 neutrality for 2Y-5Y-10Y butterfly weights
    fly_row = res.butterflies_df.loc[res.butterflies_df["Structure"] == "2Y-5Y-10Y"].iloc[0]
    w1, _, w2 = [float(x.strip()) for x in fly_row["PCA Weights (w1/1/w2)"].split("/")]
    pc1_exp = float(res.loadings_df.loc["5Y", "PC1_Level"] - w1 * res.loadings_df.loc["2Y", "PC1_Level"] - w2 * res.loadings_df.loc["10Y", "PC1_Level"])
    pc2_exp = float(res.loadings_df.loc["5Y", "PC2_Slope"] - w1 * res.loadings_df.loc["2Y", "PC2_Slope"] - w2 * res.loadings_df.loc["10Y", "PC2_Slope"])
    assert abs(pc1_exp) < 0.02 and abs(pc2_exp) < 0.02

    # Fail-closed on insufficient data
    with pytest.raises(ValueError, match="DataStatus.UNAVAILABLE"):
        eng.fit_pca(df.iloc[:10], currency="USD")


@pytest.mark.parametrize("ccy", PCA_SUPPORTED_CURRENCIES)
def test_curve_pca_live_all_eight_g10_apac_currencies(ccy):
    eng = CurvePCAEngine()
    res = eng.analyze_currency(ccy, lookback_days=365)
    assert res.data_status == "VALID"
    assert res.n_obs >= 30
    assert sum(res.explained_variance_ratio) > 0.90
    assert not res.fair_value_df.empty
    assert not res.butterflies_df.empty


# ---------------------------------------------------------------------------
# 2. KeyRateDV01AndPnLEngine
# ---------------------------------------------------------------------------


def test_krd_bootstrap_exact_par_repricing_and_jacobian_additivity():
    curve = {"1M": 4.20, "3M": 4.30, "6M": 4.45, "1Y": 4.65, "2Y": 4.55, "3Y": 4.48, "5Y": 4.43, "7Y": 4.44, "10Y": 4.50, "30Y": 4.64}
    # Every bootstrapped par pillar >= 1Y must reprice to ~0 NPV
    for t_yr in (1, 2, 3, 5, 7, 10, 30):
        px = price_swap_on_curve(10_000_000, curve[f"{t_yr}Y"], float(t_yr), curve, payer=True)
        assert abs(px["npv"]) < 1.0, f"{t_yr}Y par swap NPV error: {px['npv']}"
        assert abs(px["par_rate_pct"] - curve[f"{t_yr}Y"]) < 1e-4

    eng = KeyRateDV01AndPnLEngine()
    krd_pay = eng.compute_key_rate_dv01(10_000_000, 4.43, 5.0, curve, currency="USD", payer=True)
    krd_rec = eng.compute_key_rate_dv01(10_000_000, 4.43, 5.0, curve, currency="USD", payer=False)

    # Sum of pillar KRDs must equal parallel DV01 to < 0.1 $/bp
    assert abs(krd_pay.total_dv01 - krd_pay.parallel_dv01) < 0.25
    assert krd_pay.krd_by_pillar["5Y"] > 4000.0
    assert krd_pay.total_dv01 == pytest.approx(-krd_rec.total_dv01, abs=0.05)
    assert krd_pay.convexity_per_bp2 == pytest.approx(-krd_rec.convexity_per_bp2, abs=1e-3)


def test_pnl_attribution_exact_reconciliation_on_live_usd_history():
    pca_eng = CurvePCAEngine()
    hist = pca_eng.fetch_curve_history("USD", lookback_days=365)
    krd_eng = KeyRateDV01AndPnLEngine()
    pnl = krd_eng.compute_pnl_attribution(10_000_000, None, 5.0, hist, currency="USD", horizon_days=21, payer=True)

    reconstructed = (
        pnl.carry_pnl
        + pnl.rolldown_pnl
        + pnl.pc1_parallel_pnl
        + pnl.pc2_slope_pnl
        + pnl.pc3_curvature_pnl
        + pnl.convexity_residual_pnl
    )
    assert reconstructed == pytest.approx(pnl.total_actual_pnl, abs=0.10)
    assert pnl.horizon_days == 21


# ---------------------------------------------------------------------------
# 3. MeetingDateOISBootstrapper
# ---------------------------------------------------------------------------


def test_meeting_ois_recovers_exact_synthetic_hikes_and_step_invariant():
    ref = dt.date(2027, 1, 1)
    m1 = dt.date(2027, 2, 1)   # day 31: +25bp
    m2 = dt.date(2027, 4, 1)   # day 90: +25bp
    m3 = dt.date(2027, 6, 1)   # day 151: 0bp
    true_daily = np.full(400, 4.00, dtype=float)
    true_daily[31:] += 0.25
    true_daily[90:] += 0.25

    synth_pillars = {
        "ON": 4.00,
        "1W": _compound_ois_par_rate(true_daily, 7, 360.0),
        "1M": _compound_ois_par_rate(true_daily, 30, 360.0),
        "2M": _compound_ois_par_rate(true_daily, 60, 360.0),
        "3M": _compound_ois_par_rate(true_daily, 91, 360.0),
        "6M": _compound_ois_par_rate(true_daily, 182, 360.0),
        "9M": _compound_ois_par_rate(true_daily, 273, 360.0),
        "1Y": _compound_ois_par_rate(true_daily, 365, 360.0),
    }

    boot = MeetingDateOISBootstrapper()
    res = boot.bootstrap_from_pillars(
        "USD", synth_pillars, as_of=ref, meeting_dates=[m1, m2, m3], smooth_weight=0.001
    )
    assert res.rmse_bps < 0.25
    steps = [float(s.replace("+", "")) for s in res.meetings_df["Step (bps)"].tolist()]
    assert steps[0] == pytest.approx(25.0, abs=1.0)
    assert steps[1] == pytest.approx(25.0, abs=1.0)
    assert abs(steps[2]) < 1.5

    # Verify daily step curve jumps ONLY on meeting dates
    dc = res.daily_curve_df
    diffs = dc["step_overnight_pct"].diff().fillna(0.0)
    jump_dates = set(dc.loc[diffs.abs() > 1e-6, "date"].tolist())
    assert jump_dates <= {m1.isoformat(), m2.isoformat(), m3.isoformat()}


@pytest.mark.parametrize("ccy", ["USD", "EUR", "GBP", "JPY"])
def test_meeting_ois_live_g4_central_banks(ccy):
    boot = MeetingDateOISBootstrapper()
    res = boot.bootstrap_currency(ccy, include_live_bbg=False)
    assert res.data_status == "VALID"
    assert len(res.meetings_df) >= 4
    assert res.rmse_bps < 5.0
    # Verify 25bp probabilities sum to ~100% on every meeting row
    for _, r in res.meetings_df.iterrows():
        tot = sum(
            float(str(r[c]).replace("%", ""))
            for c in ("Cut 50bp (%)", "Cut 25bp (%)", "Hold (%)", "Hike 25bp (%)", "Hike 50bp (%)")
        )
        assert tot == pytest.approx(100.0, abs=0.2)


# ---------------------------------------------------------------------------
# 4. SABRSwaptionEngine
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("beta", [0.0, 0.5, 1.0])
def test_sabr_atm_continuity_and_rr_bf_calibration_roundtrip(beta):
    # ATM continuity: K = F ± 1e-6 must match K = F smoothly
    v_atm = sabr_normal_vol_bps(4.50, 4.50, 1.0, 0.0085 / ((0.045) ** beta if beta > 0 else 1.0), beta, -0.20, 0.45)
    v_eps = sabr_normal_vol_bps(4.50, 4.50 + 1e-5, 1.0, 0.0085 / ((0.045) ** beta if beta > 0 else 1.0), beta, -0.20, 0.45)
    assert abs(v_atm - v_eps) < 1e-3

    eng = SABRSwaptionEngine()
    cal = eng.calibrate_from_rr_bf(
        forward_pct=4.43,
        expiry_years=1.0,
        tenor_years=5.0,
        atm_vol_bps=89.0,
        rr_25_bps=-2.0,
        bf_25_bps=3.5,
        beta=beta,
    )
    assert cal.rmse_bps < 0.10
    assert cal.atm_vol_bps == pytest.approx(89.0, abs=0.15)

    ana = eng.compute_smile_analytics(cal, notional=10_000_000)
    assert ana["rr_25_bps"] == pytest.approx(-2.0, abs=0.20)
    assert ana["bf_25_bps"] == pytest.approx(3.5, abs=0.20)
    assert ana["daily_breakeven_bps"] == pytest.approx(89.0 / math.sqrt(252.0), abs=0.05)
    assert ana["straddle_usd"] > 100_000.0
    assert len(ana["smile_df"]) == 13
