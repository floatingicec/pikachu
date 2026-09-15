"""Unit tests for the Equity Index Tracker quantitative engine.

Tests attribution mathematics, market breadth, volume surge detection,
concentration analytics, and what-if simulation.
"""

import numpy as np
import pandas as pd
import pytest

from src.pricing.equity_index_tracker import (
    compute_index_attribution,
    compute_index_concentration,
    compute_market_breadth,
    detect_volume_surges,
    load_index_registry,
    simulate_what_if_impact,
)


def test_load_index_registry_valid_codes():
    """Test loading valid index registries with case-insensitivity."""
    hsi = load_index_registry("HSI")
    assert hsi["index_code"] == "HSI"
    assert len(hsi["constituents"]) >= 50

    kospi = load_index_registry("kospi200")
    assert kospi["index_code"] in ("KOSPI200", "KOSPI 200")
    assert len(kospi["constituents"]) >= 100

    a50 = load_index_registry("FTSE_A50")
    assert a50["index_code"] in ("FTSE_A50", "A50", "FTSE China A50")
    assert len(a50["constituents"]) >= 45


def test_load_index_registry_invalid_code():
    """Test loading non-existent index registry raises appropriate error."""
    with pytest.raises((FileNotFoundError, ValueError)):
        load_index_registry("NON_EXISTENT_INDEX")


def test_compute_index_attribution_math():
    """Verify return calculation, point contribution, sector/tag rollups, and mathematical identity."""
    dates = pd.date_range("2026-01-01", periods=5, freq="B")
    reg = load_index_registry("HSI")
    syms = [c["symbol"] for c in reg["constituents"][:5]]
    
    # Mock prices: all 5 stocks up 10%
    data = {s: [100.0, 102.0, 105.0, 108.0, 110.0] for s in syms}
    price_df = pd.DataFrame(data, index=dates)
    
    res = compute_index_attribution(
        index_code="HSI",
        start_date="2026-01-01",
        end_date="2026-01-07",
        price_df=price_df,
        index_start_level=20000.0,
    )
    
    assert "constituent_table" in res
    assert "sector_summary" in res
    assert "tag_summary" in res
    assert "total_index_return_pct" in res
    assert "total_index_points_delta" in res
    assert len(res["constituent_table"]) == len(syms)
    
    # Verify constituent row calculations
    for row in res["constituent_table"]:
        assert row["price_start"] == 100.0
        assert row["price_end"] == 110.0
        assert pytest.approx(row["return_pct"], rel=1e-4) == 10.0
        expected_point_contrib = (row["weight_pct"] / 100.0) * 0.10 * 20000.0
        assert pytest.approx(row["point_contribution"], rel=1e-3) == expected_point_contrib
        expected_pct_contrib = (row["weight_pct"] / 100.0) * 0.10 * 100.0
        assert pytest.approx(row["pct_contribution"], rel=1e-3) == expected_pct_contrib
        
    # Check mathematical attribution identity: sum(ΔI_i) == total_index_points_delta
    sum_pts = sum(row["point_contribution"] for row in res["constituent_table"])
    assert pytest.approx(sum_pts, rel=1e-3) == res["total_index_points_delta"]
    
    # Check sector rollup identity
    sum_sector_pts = sum(sec["point_contribution"] for sec in res["sector_summary"])
    assert pytest.approx(sum_sector_pts, rel=1e-3) == res["total_index_points_delta"]


def test_compute_index_attribution_mixed_returns():
    """Verify attribution with mixed positive and negative returns."""
    dates = pd.date_range("2026-01-01", periods=2, freq="B")
    reg = load_index_registry("HSI")
    c0 = reg["constituents"][0]
    c1 = reg["constituents"][1]
    
    # c0: +5%, c1: -5%
    price_df = pd.DataFrame(
        {
            c0["symbol"]: [100.0, 105.0],
            c1["symbol"]: [200.0, 190.0],
        },
        index=dates,
    )
    
    res = compute_index_attribution(
        index_code="HSI",
        start_date="2026-01-01",
        end_date="2026-01-02",
        price_df=price_df,
        index_start_level=20000.0,
    )
    
    c0_row = next(r for r in res["constituent_table"] if r["symbol"] == c0["symbol"])
    c1_row = next(r for r in res["constituent_table"] if r["symbol"] == c1["symbol"])
    
    assert pytest.approx(c0_row["return_pct"], rel=1e-4) == 5.0
    assert pytest.approx(c1_row["return_pct"], rel=1e-4) == -5.0
    assert c0_row["point_contribution"] > 0
    assert c1_row["point_contribution"] < 0
    
    expected_delta = c0_row["point_contribution"] + c1_row["point_contribution"]
    assert pytest.approx(res["total_index_points_delta"], rel=1e-3) == expected_delta


def test_compute_market_breadth_basic():
    """Verify advancers, decliners, unchanged, AD ratio, and moving average breadth."""
    dates = pd.date_range("2025-01-01", periods=60, freq="B")
    data = {}
    # 8 stocks declining steadily
    for i in range(8):
        data[f"SYM_{i}"] = np.linspace(150.0, 100.0, 60)
    # 2 stocks advancing steadily
    for i in range(8, 10):
        data[f"SYM_{i}"] = np.linspace(100.0, 300.0, 60)
    price_df = pd.DataFrame(data, index=dates)

    breadth = compute_market_breadth(price_df)
    assert breadth["advancers"] == 2
    assert breadth["decliners"] == 8
    assert breadth["unchanged"] == 0
    assert pytest.approx(breadth["ad_ratio"], rel=1e-4) == 0.25
    assert "pct_above_20d_ma" in breadth
    assert "pct_above_50d_ma" in breadth
    assert "pct_above_200d_ma" in breadth
    assert isinstance(breadth["ad_line"], pd.Series)
    assert len(breadth["ad_line"]) == 60


def test_compute_market_breadth_short_history_graceful():
    """Verify % above MA handles short history (<200 days) gracefully without error."""
    dates = pd.date_range("2026-01-01", periods=10, freq="B")
    data = {f"SYM_{i}": np.linspace(100.0, 110.0, 10) for i in range(5)}
    price_df = pd.DataFrame(data, index=dates)

    breadth = compute_market_breadth(price_df)
    assert breadth["advancers"] == 5
    assert breadth["decliners"] == 0
    assert 0.0 <= breadth["pct_above_20d_ma"] <= 100.0
    assert 0.0 <= breadth["pct_above_50d_ma"] <= 100.0
    assert 0.0 <= breadth["pct_above_200d_ma"] <= 100.0


def test_compute_market_breadth_bearish_divergence():
    """Test detection of bearish breadth divergence (index up, but 50D MA breadth collapses & decliners > advancers)."""
    dates = pd.date_range("2025-01-01", periods=60, freq="B")
    data = {}
    # 1 mega cap surges strongly driving average price up
    data["MEGA_CAP"] = np.linspace(100.0, 500.0, 60)
    # 9 other stocks drop below their 50D MA
    for i in range(1, 10):
        data[f"SYM_{i}"] = np.concatenate([
            np.linspace(100.0, 120.0, 30),
            np.linspace(120.0, 70.0, 30),
        ])
    price_df = pd.DataFrame(data, index=dates)

    breadth = compute_market_breadth(price_df)
    assert breadth["advancers"] == 1
    assert breadth["decliners"] == 9
    assert breadth["is_bearish_divergence"] is True
    assert breadth["divergence_flag"] == "BEARISH_DIVERGENCE"


def test_compute_market_breadth_bullish_divergence():
    """Test detection of bullish breadth divergence (index down, but advancers > decliners & 50D MA breadth expands)."""
    dates = pd.date_range("2025-01-01", periods=60, freq="B")
    data = {}
    # 1 mega cap crashes driving average price down
    data["MEGA_CAP"] = np.linspace(500.0, 100.0, 60)
    # 9 other stocks rally above their 50D MA
    for i in range(1, 10):
        data[f"SYM_{i}"] = np.concatenate([
            np.linspace(100.0, 80.0, 30),
            np.linspace(80.0, 130.0, 30),
        ])
    price_df = pd.DataFrame(data, index=dates)

    breadth = compute_market_breadth(price_df)
    assert breadth["advancers"] == 9
    assert breadth["decliners"] == 1
    assert breadth["is_bullish_divergence"] is True
    assert breadth["divergence_flag"] == "BULLISH_DIVERGENCE"


def test_detect_volume_surges():
    """Verify 20D rolling mean/std, volume Z-score, and key driver filtering."""
    dates = pd.date_range("2026-01-01", periods=25, freq="B")
    vol_data = {
        "700 HK Equity": [1_000_000] * 24 + [5_000_000],  # 5x volume spike on day 25, weight 8.0%
        "9988 HK Equity": [1_000_000] * 25,  # Normal volume
        "SMALL_PENN_HK": [100_000] * 24 + [600_000],  # 6x volume spike, but tiny weight (0.1%) & low contrib (1.0 pt)
    }
    vol_df = pd.DataFrame(vol_data, index=dates)
    weights = {
        "700 HK Equity": 8.0,
        "9988 HK Equity": 8.0,
        "SMALL_PENN_HK": 0.1,
    }
    contribs = {
        "700 HK Equity": 50.0,
        "9988 HK Equity": 5.0,
        "SMALL_PENN_HK": 1.0,
    }
    
    surges = detect_volume_surges(vol_df, weights, contribs)
    # Only 700 HK Equity should qualify as a Key Driver Surge
    assert len(surges) == 1
    assert surges[0]["symbol"] == "700 HK Equity"
    assert surges[0]["z_score"] >= 2.0
    assert surges[0]["volume_ratio"] >= 2.0
    assert surges[0]["is_surge"] is True


def test_compute_index_concentration_and_masking():
    """Verify effective N, Top 5/10 concentration, and Index Masking alert."""
    # 10 constituents: 2 heavyweights (30% each) + 8 small (5% each)
    weights = {
        "HEAVY_1": 30.0,
        "HEAVY_2": 30.0,
    }
    for i in range(1, 9):
        weights[f"SMALL_{i}"] = 5.0
        
    contribs = {
        "HEAVY_1": 150.0,
        "HEAVY_2": 100.0,
    }
    for i in range(1, 9):
        contribs[f"SMALL_{i}"] = -10.0

    # Net points = 150 + 100 - 80 = +170 pts
    # Top 3 contribs = 150 + 100 = 250 > 80% of 170
    # Decliners = 8 / 10 = 80% > 60%
    conc = compute_index_concentration(
        weights_map=weights,
        point_contribs=contribs,
        advancers=2,
        decliners=8,
        net_index_points=170.0,
    )
    
    assert conc["is_masking_alert"] is True
    assert conc["top_5_ratio"] == 75.0  # 30 + 30 + 5 + 5 + 5
    assert conc["top_10_ratio"] == 100.0
    # Effective N: 1 / (2*(0.30^2) + 8*(0.05^2)) = 1 / (0.18 + 0.02) = 1 / 0.20 = 5.0
    assert pytest.approx(conc["effective_n"], rel=1e-2) == 5.0


def test_compute_index_concentration_no_masking():
    """Verify concentration when market is healthy and no masking is present."""
    weights = {f"SYM_{i}": 10.0 for i in range(10)}
    contribs = {f"SYM_{i}": 15.0 for i in range(10)}
    
    conc = compute_index_concentration(
        weights_map=weights,
        point_contribs=contribs,
        advancers=10,
        decliners=0,
        net_index_points=150.0,
    )
    assert conc["is_masking_alert"] is False
    assert pytest.approx(conc["effective_n"], rel=1e-2) == 10.0


def test_simulate_what_if_impact():
    """Verify what-if sensitivity calculations: ΔI = I_0 * sum(w_k * shock_pct_k / 100)."""
    weights = {"700 HK Equity": 8.0, "9988 HK Equity": 8.0}
    # Tencent +5%, Alibaba -2% on index 20,000
    # +5% * 8% = +0.40% -> +80 pts; -2% * 8% = -0.16% -> -32 pts; Net = +48 pts
    shocks = {"700 HK Equity": 5.0, "9988 HK Equity": -2.0}
    delta_pts = simulate_what_if_impact(20000.0, shocks, weights)
    assert pytest.approx(delta_pts, abs=0.1) == 48.0


def test_compute_index_level_series_math():
    """Verify exact capitalization-weighted compounded daily index level progression."""
    from src.pricing.equity_index_tracker import compute_index_level_series

    dates = pd.date_range("2026-01-01", periods=3, freq="B")
    weights = {"SYM_A": 60.0, "SYM_B": 40.0}
    
    # SYM_A: 100 -> 110 (+10%) -> 121 (+10%)
    # SYM_B: 200 -> 200 (0%) -> 210 (+5%)
    # Day 1 -> Day 2: 0.6 * 10% + 0.4 * 0% = +6.0% return
    # Day 2 -> Day 3: 0.6 * 10% + 0.4 * 5% = +8.0% return
    price_df = pd.DataFrame(
        {
            "SYM_A": [100.0, 110.0, 121.0],
            "SYM_B": [200.0, 200.0, 210.0],
        },
        index=dates,
    )
    
    base_level = 20000.0
    series = compute_index_level_series(price_df, weights, base_level=base_level)
    
    assert len(series) == 3
    assert series.iloc[0] == 20000.0
    assert pytest.approx(series.iloc[1], rel=1e-4) == 20000.0 * 1.06  # 21,200.0
    assert pytest.approx(series.iloc[2], rel=1e-4) == 21200.0 * 1.08  # 22,896.0


def test_compute_index_attribution_date_range_slicing():
    """Verify that date range slicing correctly tracks starting/ending index levels and dates."""
    dates = pd.date_range("2026-01-01", periods=10, freq="B")
    reg = load_index_registry("HSI")
    sym = reg["constituents"][0]["symbol"]
    
    price_df = pd.DataFrame(
        {sym: [100.0 + i * 2.0 for i in range(10)]},
        index=dates,
    )
    
    res = compute_index_attribution(
        index_code="HSI",
        start_date="2026-01-05",
        end_date="2026-01-09",
        price_df=price_df,
        index_start_level=20000.0,
    )
    
    assert "index_level_series" in res
    assert len(res["index_level_series"]) > 0
    assert res["index_start_level"] == 20000.0
    assert res["index_end_level"] > 20000.0
    assert res["actual_start_date"] >= "2026-01-05"
    assert res["actual_end_date"] <= "2026-01-09"
