# -*- coding: utf-8 -*-
"""Unit Tests for Point72 Equity Long/Short Remediation (Gate G4 & G2).

Verifies:
1. Barra/Fama-French single-stock beta residualization with strict factor orthogonality:
   |corr(residual, benchmark)| < 10^-10.
2. Short Interest Days-to-Cover & Borrow Fee Tiers (General Collateral, Warm, Hard-to-Borrow)
   and Squeeze Risk Scores.
3. Korea (KRX) foreign flow segmentation into Active Hedge Funds (Fast Money)
   vs. Passive Index Trackers (ETFs), guaranteeing fast_money + passive == total_foreign_net_buy.
4. Equity UI KPI badges for Idiosyncratic Alpha, Market Beta, DTC, and Borrow Fee Tier.
"""

import numpy as np
import pandas as pd
import pytest

from src.dash_app.tabs.equity_tab import (
    decompose_stock_return,
    compute_borrow_and_short_interest,
    render_point72_kpi_badges,
    _create_index_tracker_layout,
)
from src.dash_app.tabs.korea_flows_tab import segment_krx_foreign_flows


# ============================================================================
# 1. Barra/Fama-French Residualization & Factor Orthogonality Tests
# ============================================================================

def test_decompose_stock_return_factor_orthogonality():
    """Verify decompose_stock_return yields orthogonal residuals: |corr(epsilon, R_m)| < 10^-10."""
    np.random.seed(42)
    n = 252
    dates = pd.date_range("2024-01-01", periods=n, freq="B")

    bench_returns = pd.Series(np.random.normal(0.0004, 0.012, n), index=dates, name="SPX")
    noise = np.random.normal(0.0, 0.008, n)
    true_beta = 1.35
    true_alpha = 0.0003
    stock_returns = pd.Series(true_alpha + true_beta * bench_returns.values + noise, index=dates, name="StockA")

    res = decompose_stock_return(stock_returns, bench_returns)

    # Required output keys
    assert "beta" in res
    assert "alpha_annualized" in res
    assert "r_squared" in res
    assert "idiosyncratic_vol" in res
    assert "residual_series" in res

    # Check beta and R^2 are reasonable
    assert 1.1 < res["beta"] < 1.6
    assert 0.5 < res["r_squared"] < 0.95

    # Strict factor orthogonality guarantee: |corr(epsilon, R_m)| < 10^-10
    residual = res["residual_series"]
    assert len(residual) == n
    corr = np.corrcoef(residual.to_numpy(), bench_returns.to_numpy())[0, 1]
    assert abs(corr) < 1e-10, f"Factor orthogonality violated: |corr| = {abs(corr)}"


@pytest.mark.parametrize("beta_mult", [-1.5, 0.0, 0.5, 1.0, 2.5])
def test_decompose_stock_return_varying_betas(beta_mult):
    """Verify factor orthogonality holds across diverse beta regimes."""
    np.random.seed(int(abs(beta_mult) * 100) + 7)
    n = 200
    dates = pd.date_range("2023-01-01", periods=n, freq="D")
    bench = pd.Series(np.random.normal(0.0002, 0.015, n), index=dates)
    stock = pd.Series(0.0001 + beta_mult * bench.values + np.random.normal(0, 0.01, n), index=dates)

    res = decompose_stock_return(stock, bench)
    corr = np.corrcoef(res["residual_series"].to_numpy(), bench.to_numpy())[0, 1]
    assert abs(corr) < 1e-10


def test_decompose_stock_return_perfect_correlation():
    """Verify decompose_stock_return with noiseless relationship yields R^2 ~ 1 and orthogonal residual."""
    dates = pd.date_range("2024-01-01", periods=100)
    bench = pd.Series(np.linspace(-0.02, 0.02, 100), index=dates)
    stock = pd.Series(2.0 * bench.values + 0.001, index=dates)

    res = decompose_stock_return(stock, bench)
    assert pytest.approx(res["beta"], rel=1e-4) == 2.0
    assert pytest.approx(res["r_squared"], abs=1e-4) == 1.0
    assert pytest.approx(res["idiosyncratic_vol"], abs=1e-4) == 0.0
    corr = np.corrcoef(res["residual_series"].to_numpy(), bench.to_numpy())[0, 1]
    assert np.isnan(corr) or abs(corr) < 1e-10


def test_decompose_stock_return_missing_data_alignment():
    """Verify series alignment handles mismatched dates and NaNs."""
    dates1 = pd.date_range("2024-01-01", periods=50)
    dates2 = pd.date_range("2024-01-10", periods=50)
    bench = pd.Series(np.random.randn(50) * 0.01, index=dates1)
    stock = pd.Series(np.random.randn(50) * 0.01, index=dates2)

    res = decompose_stock_return(stock, bench)
    common_idx = dates1.intersection(dates2)
    assert len(res["residual_series"]) == len(common_idx)
    bench_aligned = bench.loc[common_idx]
    corr = np.corrcoef(res["residual_series"].to_numpy(), bench_aligned.to_numpy())[0, 1]
    assert abs(corr) < 1e-10


# ============================================================================
# 2. Short Interest & Borrow Fee Tiers Tests
# ============================================================================

def test_compute_borrow_and_short_interest_tiers():
    """Verify compute_borrow_and_short_interest identifies GC, Warm, and Hard-to-Borrow tiers."""
    adv = 100_000.0

    # 1. General Collateral (< 50 bps)
    gc_low = compute_borrow_and_short_interest(short_interest_shares=200_000.0, adv_30d=adv, borrow_rate_bps=15.0)
    assert gc_low["borrow_tier"] == "General Collateral (<50 bps)"
    assert gc_low["days_to_cover"] == 2.0

    gc_boundary = compute_borrow_and_short_interest(short_interest_shares=300_000.0, adv_30d=adv, borrow_rate_bps=49.9)
    assert gc_boundary["borrow_tier"] == "General Collateral (<50 bps)"

    # 2. Warm (50-300 bps)
    warm_boundary_low = compute_borrow_and_short_interest(short_interest_shares=500_000.0, adv_30d=adv, borrow_rate_bps=50.0)
    assert warm_boundary_low["borrow_tier"] == "Warm (50-300 bps)"
    assert warm_boundary_low["days_to_cover"] == 5.0

    warm_mid = compute_borrow_and_short_interest(short_interest_shares=600_000.0, adv_30d=adv, borrow_rate_bps=175.0)
    assert warm_mid["borrow_tier"] == "Warm (50-300 bps)"

    warm_boundary_high = compute_borrow_and_short_interest(short_interest_shares=700_000.0, adv_30d=adv, borrow_rate_bps=300.0)
    assert warm_boundary_high["borrow_tier"] == "Warm (50-300 bps)"

    # 3. Hard-to-Borrow (> 300 bps)
    htb_boundary = compute_borrow_and_short_interest(short_interest_shares=800_000.0, adv_30d=adv, borrow_rate_bps=300.5)
    assert htb_boundary["borrow_tier"] == "Hard-to-Borrow (>300 bps)"
    assert htb_boundary["days_to_cover"] == 8.0

    htb_extreme = compute_borrow_and_short_interest(short_interest_shares=1_500_000.0, adv_30d=adv, borrow_rate_bps=1200.0)
    assert htb_extreme["borrow_tier"] == "Hard-to-Borrow (>300 bps)"
    assert htb_extreme["days_to_cover"] == 15.0


def test_compute_borrow_and_short_interest_squeeze_risk_score():
    """Verify squeeze risk score scales monotonically between 1 and 10."""
    gc = compute_borrow_and_short_interest(short_interest_shares=50_000, adv_30d=100_000, borrow_rate_bps=20)
    warm = compute_borrow_and_short_interest(short_interest_shares=400_000, adv_30d=100_000, borrow_rate_bps=150)
    htb = compute_borrow_and_short_interest(short_interest_shares=1_200_000, adv_30d=100_000, borrow_rate_bps=800)

    assert 1.0 <= gc["squeeze_risk_score"] <= 10.0
    assert 1.0 <= warm["squeeze_risk_score"] <= 10.0
    assert 1.0 <= htb["squeeze_risk_score"] <= 10.0
    assert gc["squeeze_risk_score"] < warm["squeeze_risk_score"] < htb["squeeze_risk_score"]


def test_compute_borrow_zero_adv_safeguard():
    """Verify safe handling of zero ADV prevents ZeroDivisionError."""
    res = compute_borrow_and_short_interest(short_interest_shares=500_000.0, adv_30d=0.0, borrow_rate_bps=45.0)
    assert res["days_to_cover"] == 500_000.0
    assert res["borrow_tier"] == "General Collateral (<50 bps)"


# ============================================================================
# 3. Korea (KRX) Foreign Flow Segmentation Tests
# ============================================================================

def test_segment_krx_foreign_flows_sum_equality():
    """Verify fast_money + passive == total_foreign_net_buy identity holds strictly."""
    np.random.seed(123)
    n = 100
    dates = pd.date_range("2024-01-01", periods=n, freq="B")
    raw_flows = pd.Series(np.random.normal(25.0, 150.0, n), index=dates, name="total_foreign_net_buy")

    df = segment_krx_foreign_flows(raw_flows)

    assert "Fast Money (Active Hedge Funds)" in df.columns
    assert "Passive Index Trackers (ETFs)" in df.columns

    fast_money = df["Fast Money (Active Hedge Funds)"]
    passive = df["Passive Index Trackers (ETFs)"]

    # Strict sum identity check
    np.testing.assert_allclose(fast_money + passive, raw_flows, atol=1e-10)
    assert ((fast_money + passive - raw_flows).abs() < 1e-10).all()


def test_segment_krx_foreign_flows_frequency_separation():
    """Verify passive component is smoothed 30D centered trend and fast money is residual."""
    dates = pd.date_range("2024-01-01", periods=60, freq="D")
    # Low frequency trend + high frequency oscillation
    trend = np.linspace(-100.0, 100.0, 60)
    oscillation = 30.0 * np.sin(np.arange(60) * 1.5)
    total_flow = pd.Series(trend + oscillation, index=dates)

    df = segment_krx_foreign_flows(total_flow)
    fast_money = df["Fast Money (Active Hedge Funds)"]
    passive = df["Passive Index Trackers (ETFs)"]

    # Total must equal sum
    np.testing.assert_allclose(fast_money + passive, total_flow, atol=1e-10)
    # Passive component should be smoother (lower standard deviation of first differences)
    assert passive.diff().dropna().std() < fast_money.diff().dropna().std()


def test_segment_krx_foreign_flows_empty_and_short():
    """Verify graceful handling of empty or single-element flow series."""
    empty_res = segment_krx_foreign_flows(pd.Series(dtype=float))
    assert "Fast Money (Active Hedge Funds)" in empty_res.columns
    assert "Passive Index Trackers (ETFs)" in empty_res.columns
    assert empty_res.empty

    single_flow = pd.Series([42.0], index=[pd.Timestamp("2024-01-01")])
    single_res = segment_krx_foreign_flows(single_flow)
    assert len(single_res) == 1
    np.testing.assert_allclose(
        single_res["Fast Money (Active Hedge Funds)"] + single_res["Passive Index Trackers (ETFs)"],
        single_flow,
        atol=1e-10,
    )


# ============================================================================
# 4. Equity UI KPI Badges Rendering Tests
# ============================================================================

def test_render_point72_kpi_badges_content():
    """Verify render_point72_kpi_badges produces required KPI badge texts."""
    badges = render_point72_kpi_badges(
        alpha_annualized=5.2,
        beta=1.12,
        days_to_cover=4.5,
        borrow_tier="Warm (50-300 bps)",
        squeeze_risk_score=4.8,
        borrow_rate_bps=120.0,
    )

    rendered_str = str(badges)
    assert "Idiosyncratic Alpha" in rendered_str
    assert "Market Beta" in rendered_str
    assert "Short Interest Days-to-Cover" in rendered_str
    assert "Borrow Fee Tier" in rendered_str
    assert "Warm (50-300 bps)" in rendered_str


def test_equity_index_tracker_layout_contains_kpi_container():
    """Verify equity index tracker cold layout includes eq-index-kpi-container without synthetic Point72 mocks."""
    layout = _create_index_tracker_layout()
    layout_str = str(layout)
    assert "eq-index-kpi-container" in layout_str
    assert "eq-waterfall-chart" in layout_str
    assert "eq-sector-treemap" in layout_str
    assert "eq-constituent-table" in layout_str
