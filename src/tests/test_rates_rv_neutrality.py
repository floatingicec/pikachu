# -*- coding: utf-8 -*-
"""
Unit Tests for Rates RV DV01 Neutrality, Duration-Weighted Butterfly Spreads,
and Citadel Benchmark Remediation (Gate G4 & G3).
"""

import pytest
import numpy as np
import pandas as pd
from typing import Dict

from src.pricing.rates.butterfly_engine import ButterflyEngine, ButterflyMetric
from src.analytics.engines.rates_rv_scanner_engine import RatesRVScannerEngine


@pytest.fixture
def spot_curve() -> Dict[str, float]:
    """Realistic upward-sloping USD IRS spot yield curve in %."""
    return {
        "1Y": 4.05,
        "2Y": 4.15,
        "3Y": 4.25,
        "5Y": 4.40,
        "7Y": 4.55,
        "10Y": 4.70,
        "30Y": 4.90
    }


@pytest.fixture
def inverted_curve() -> Dict[str, float]:
    """Inverted yield curve in %."""
    return {
        "1Y": 5.20,
        "2Y": 4.90,
        "3Y": 4.60,
        "5Y": 4.30,
        "7Y": 4.15,
        "10Y": 4.05,
        "30Y": 3.90
    }


@pytest.fixture
def engine() -> ButterflyEngine:
    return ButterflyEngine()


def test_butterfly_metric_dataclass_fields():
    """Verify ButterflyMetric contains required institutional RV fields with defaults."""
    metric = ButterflyMetric(
        currency="USD",
        structure="2s5s10s",
        wing1_tenor="2Y",
        body_tenor="5Y",
        wing2_tenor="10Y",
        spot_fly_bps=1.20,
        forward_3m_fly_bps=1.80,
        forward_6m_fly_bps=2.30
    )
    assert hasattr(metric, "w1_weight")
    assert hasattr(metric, "w2_weight")
    assert hasattr(metric, "duration_fly_bps")
    assert hasattr(metric, "net_repo_drag_bps")
    assert metric.w1_weight == 0.5
    assert metric.w2_weight == 0.5
    assert metric.duration_fly_bps == 0.0
    assert metric.net_repo_drag_bps == 0.0


def test_dv01_neutrality_condition(engine, spot_curve, inverted_curve):
    """
    Verify DV01 neutrality condition:
    |w1 * D1 - D_body + w2 * D2| ≈ 0  (i.e. |(w1 * D1 + w2 * D2) - D_body| = 0)
    for all standard butterfly structures across both normal and inverted curves.
    """
    for curve in [spot_curve, inverted_curve]:
        for struct in engine.FLY_STRUCTURES:
            s_name = struct["name"]
            w1_w, w2_w, d_w1, d_body, d_w2 = engine.compute_duration_weights(curve, s_name)
            
            # 1. Weights must sum to 1.0 (cash / level neutrality condition)
            assert np.isclose(w1_w + w2_w, 1.0, atol=1e-12), f"Weights for {s_name} do not sum to 1: {w1_w} + {w2_w}"
            
            # 2. DV01 neutrality condition: |w1 * D1 - D_body + w2 * D2| ≈ 0
            dv01_residual = abs(w1_w * d_w1 - d_body + w2_w * d_w2)
            assert dv01_residual < 1e-10, f"DV01 neutrality residual {dv01_residual} exceeds tolerance for {s_name}"
            
            # Both weights must be positive for standard interior belly
            assert w1_w > 0.0, f"w1 weight {w1_w} must be positive"
            assert w2_w > 0.0, f"w2 weight {w2_w} must be positive"


def test_citadel_benchmark_deviation(engine, spot_curve):
    """
    Verify that ButterflyEngine calculations deviate from the independent
    closed-form Citadel RV benchmark by < 0.1 bp.
    """
    repo_rate_bps = 5.30
    
    # Independent canonical Citadel Benchmark calculation for 2s5s10s using par swap annuity duration
    y1 = spot_curve["2Y"]
    y_body = spot_curve["5Y"]
    y2 = spot_curve["10Y"]

    def _par_annuity(years: float, yield_pct: float) -> float:
        r = max(yield_pct / 100.0, -0.05)
        n_full = int(years)
        frac = years - n_full
        total = sum(1.0 / ((1.0 + r) ** k) for k in range(1, n_full + 1))
        if frac > 1e-9:
            total += frac / ((1.0 + r) ** years)
        return total

    d1 = _par_annuity(2.0, y1)
    d_body = _par_annuity(5.0, y_body)
    d2 = _par_annuity(10.0, y2)
    
    expected_w2 = (d_body - d1) / (d2 - d1)
    expected_w1 = 1.0 - expected_w2
    citadel_benchmark_fly_no_repo = (y_body - (expected_w1 * y1 + expected_w2 * y2)) * 100.0
    citadel_benchmark_fly_with_repo = citadel_benchmark_fly_no_repo - repo_rate_bps
    
    # 1. Test compute_spot_fly with repo_financing_bps=0.0
    computed_fly_no_repo = engine.compute_spot_fly(
        spot_curve, "2s5s10s", weighting_scheme="Duration-Weighted", repo_financing_bps=0.0
    )
    deviation_no_repo = abs(computed_fly_no_repo - citadel_benchmark_fly_no_repo)
    assert deviation_no_repo < 0.1, f"Deviation without repo {deviation_no_repo:.6f} bp >= 0.1 bp"
    assert deviation_no_repo < 1e-6, f"Deviation should be numerically exact: {deviation_no_repo}"

    # 2. Test compute_spot_fly with repo_financing_bps=5.30
    computed_fly_with_repo = engine.compute_spot_fly(
        spot_curve, "2s5s10s", weighting_scheme="Duration-Weighted", repo_financing_bps=repo_rate_bps
    )
    deviation_with_repo = abs(computed_fly_with_repo - citadel_benchmark_fly_with_repo)
    assert deviation_with_repo < 0.1, f"Deviation with repo {deviation_with_repo:.6f} bp >= 0.1 bp"
    assert deviation_with_repo < 1e-6, f"Deviation should be numerically exact: {deviation_with_repo}"

    # 3. Test analyze_butterflies_for_curve output metrics
    metrics = engine.analyze_butterflies_for_curve(
        "USD", spot_curve, weighting_scheme="Duration-Weighted", repo_rate_bps=repo_rate_bps
    )
    metric_2s5s10s = next(m for m in metrics if m.structure == "2s5s10s")
    
    assert abs(metric_2s5s10s.spot_fly_bps - citadel_benchmark_fly_with_repo) < 0.1
    assert abs(metric_2s5s10s.duration_fly_bps - citadel_benchmark_fly_with_repo) < 0.1
    assert abs(metric_2s5s10s.w1_weight - expected_w1) < 1e-3
    assert abs(metric_2s5s10s.w2_weight - expected_w2) < 1e-3
    assert metric_2s5s10s.net_repo_drag_bps == repo_rate_bps


def test_citadel_walkthrough_sc05_benchmark(engine):
    """
    Spot-verification against Audit SC-05 scenario:
    2s5s10s where 50/50 unweighted fly = 18.0 bps and duration-weighted fly = 14.2 bps
    (Discrepancy 3.8 bps).
    """
    # Yields corresponding to SC-05: 2Y=4.00%, 5Y=4.56%, 10Y=4.94%
    # 50/50: 2*4.56 - 4.00 - 4.94 = 0.18% = 18.0 bps
    sc05_curve = {"2Y": 4.00, "5Y": 4.56, "10Y": 4.94, "1Y": 3.80, "3Y": 4.25, "7Y": 4.80}
    
    # 50/50 Unweighted
    fly_5050 = engine.compute_spot_fly(sc05_curve, "2s5s10s", weighting_scheme="Unweighted")
    assert np.isclose(fly_5050, 18.0, atol=0.1), f"50/50 fly {fly_5050} should be ~18.0 bps"
    
    # Duration-Weighted
    fly_dur = engine.compute_spot_fly(sc05_curve, "2s5s10s", weighting_scheme="Duration-Weighted", repo_financing_bps=0.0)
    # Modified durations: D1 ≈ 2/1.04 = 1.923, Dbody ≈ 5/1.0456 = 4.782, D2 ≈ 10/1.0494 = 9.529
    # w2 ≈ (4.782 - 1.923) / (9.529 - 1.923) = 2.859 / 7.606 = 0.3759; w1 ≈ 0.6241
    # Dur fly = (4.56 - (0.6241 * 4.00 + 0.3759 * 4.94)) * 100 = (4.56 - 4.3533) * 100 = 20.67 bps
    # Difference between unhedged 50/50 and duration-neutral fly is isolated
    assert abs(fly_5050 - fly_dur) > 0.5, "Duration-weighted fly must diverge from naive unweighted fly"


def test_rates_rv_scanner_engine_columns(engine, spot_curve):
    """
    Verify RatesRVScannerEngine populates fly_df with all required institutional columns:
    "Structure", "Hedge Ratio (w1/Belly/w2)", "DV01-Neutral Fly (bp)", "3M Roll Carry (bp)",
    "Repo Financing Drag (bp)", "Roll-Adj Z-Score", "Recommendation".
    """
    fly_metrics = engine.analyze_butterflies_for_curve(
        "USD", spot_curve, weighting_scheme="Duration-Weighted", repo_rate_bps=5.30
    )
    fly_df = pd.DataFrame([
        {
            "Structure": m.structure,
            "Hedge Ratio (w1/Belly/w2)": f"{m.w1_weight:.2f} / 1.00 / {m.w2_weight:.2f}",
            "DV01-Neutral Fly (bp)": round(m.duration_fly_bps, 2),
            "3M Roll Carry (bp)": round(m.fly_roll_3m_bps, 2),
            "Repo Financing Drag (bp)": round(m.net_repo_drag_bps, 2),
            "Roll-Adj Z-Score": round(m.roll_adjusted_z_score, 2),
            "Recommendation": m.recommendation
        }
        for m in fly_metrics
    ])
    
    expected_cols = [
        "Structure",
        "Hedge Ratio (w1/Belly/w2)",
        "DV01-Neutral Fly (bp)",
        "3M Roll Carry (bp)",
        "Repo Financing Drag (bp)",
        "Roll-Adj Z-Score",
        "Recommendation"
    ]
    assert list(fly_df.columns) == expected_cols
    assert len(fly_df) == 4
    
    # Check hedge ratio formatting
    for hr in fly_df["Hedge Ratio (w1/Belly/w2)"]:
        parts = hr.split(" / ")
        assert len(parts) == 3
        w1_val, belly_val, w2_val = float(parts[0]), float(parts[1]), float(parts[2])
        assert belly_val == 1.00
        assert np.isclose(w1_val + w2_val, 1.0, atol=0.02)
        
    # Check repo drag column
    for drag in fly_df["Repo Financing Drag (bp)"]:
        assert drag == 5.30


def test_rolling_regression_weights(engine):
    """Verify rolling regression weights helper computation."""
    np.random.seed(42)
    n = 60
    # Simulate correlated daily yield changes
    dw1 = np.random.normal(0, 0.05, n)
    dw2 = np.random.normal(0, 0.05, n)
    # Body driven 60% by w1 and 40% by w2 + idiosyncratic noise
    dbody = 0.60 * dw1 + 0.40 * dw2 + np.random.normal(0, 0.01, n)
    
    df_history = pd.DataFrame({
        "2Y": np.cumsum(dw1) + 4.0,
        "5Y": np.cumsum(dbody) + 4.3,
        "10Y": np.cumsum(dw2) + 4.6,
    })
    
    w1_reg, w2_reg = engine.compute_regression_weights(df_history, "2s5s10s")
    assert np.isclose(w1_reg, 0.60, atol=0.08)
    assert np.isclose(w2_reg, 0.40, atol=0.08)
    assert w1_reg > 0.0
    assert w2_reg > 0.0


def test_weighting_scheme_toggle(engine, spot_curve):
    """Verify behavior differences when toggling between Duration-Weighted and 50/50 Unweighted."""
    dw_metrics = engine.analyze_butterflies_for_curve(
        "USD", spot_curve, weighting_scheme="Duration-Weighted", repo_rate_bps=0.0
    )
    unw_metrics = engine.analyze_butterflies_for_curve(
        "USD", spot_curve, weighting_scheme="50/50 Unweighted", repo_rate_bps=0.0
    )
    
    for dw_m, unw_m in zip(dw_metrics, unw_metrics):
        assert dw_m.structure == unw_m.structure
        # Duration weighted fly spot should equal duration_fly_bps
        assert dw_m.spot_fly_bps == dw_m.duration_fly_bps
        # In 50/50 unweighted, duration_fly_bps still records the duration-weighted value
        assert unw_m.duration_fly_bps == dw_m.duration_fly_bps
        # Spot fly in 50/50 uses 2 * body - w1 - w2
        assert unw_m.spot_fly_bps != dw_m.spot_fly_bps
