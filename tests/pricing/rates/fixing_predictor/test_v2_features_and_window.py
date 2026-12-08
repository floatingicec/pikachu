# tests/pricing/rates/fixing_predictor/test_v2_features_and_window.py
import numpy as np
import pandas as pd
import pytest
from src.pricing.rates.fixing_predictor.features import (
    PIT_FEATURE_COLUMNS,
    build_pit_feature_matrix,
    compute_forward_calendar_window,
)
from src.pricing.rates.fixing_predictor.types import BENCHMARK_SPECS, BenchmarkId


def test_hibor_1m_1d_purge_and_term_horizon_contract():
    spec = BENCHMARK_SPECS[BenchmarkId.HIBOR_1M]
    assert spec.default_purge_gap == 2
    assert spec.term_horizon_days == 22
    assert BENCHMARK_SPECS[BenchmarkId.HIBOR_ON].term_horizon_days == 1


def test_hkma_opening_balance_shock_is_prefix_causal_and_closing_leakage_free(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=120, seed=7)
    X1, _, _ = build_pit_feature_matrix(df, BenchmarkId.HIBOR_ON)
    probe = X1.index[60]
    assert "hkma_opening_bal_shock" in PIT_FEATURE_COLUMNS

    # Shocking day-T fixing & closing_balance and all future rows must NOT change X_t
    df_future = df.copy()
    df_future.loc[probe:, "fixing"] += 4.0
    df_future.loc[probe:, "closing_balance"] -= 25.0
    df_future.loc[df_future.index > probe, "opening_balance"] -= 30.0
    X2, _, _ = build_pit_feature_matrix(df_future, BenchmarkId.HIBOR_ON)
    np.testing.assert_allclose(X1.loc[probe].to_numpy(float), X2.loc[probe].to_numpy(float), atol=1e-12, equal_nan=True)

    # Shocking ONLY day-T opening_balance (pre-fix 08:30 HKT release) moves hkma_opening_bal_shock by exact delta
    df_open = df.copy()
    df_open.loc[probe, "opening_balance"] -= 10.0
    X3, _, _ = build_pit_feature_matrix(df_open, BenchmarkId.HIBOR_ON)
    assert abs((X3.loc[probe, "hkma_opening_bal_shock"] - X1.loc[probe, "hkma_opening_bal_shock"]) + 10.0) < 1e-10


def test_hkma_shock_disabled_explicitly_and_for_non_hkd(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=60, seed=3)
    X_off, _, _ = build_pit_feature_matrix(df, BenchmarkId.HIBOR_ON, use_opening_balance=False)
    assert (X_off["hkma_opening_bal_shock"] == 0.0).all()
    df.loc[df.index[30], "opening_balance"] += 5.0  # fixture opening == prior close; inject a real shock
    X_on, _, _ = build_pit_feature_matrix(df, BenchmarkId.HIBOR_ON)
    assert (X_on["hkma_opening_bal_shock"] != 0.0).any()
    sora = rates_panel_factory(BenchmarkId.SORA_ON, n_days=60, seed=3)
    X_s, _, _ = build_pit_feature_matrix(sora, BenchmarkId.SORA_ON)
    assert (X_s["hkma_opening_bal_shock"] == 0.0).all()


def test_forward_30d_calendar_window_captures_year_end_roll_in_and_roll_out():
    idx = pd.bdate_range("2026-11-15", "2027-01-15")
    win = compute_forward_calendar_window(idx, pair="USDHKD", horizon_days=30)
    assert (win["fwd30_turn_roll_delta_bps"] > 0.5).any()   # Year-end enters [T, T+30d] ~Dec 1
    assert (win["fwd30_turn_roll_delta_bps"] < -0.5).any()  # Year-end exits [T, T+30d] Jan 1
    assert (win["fwd30_fomc_count"] >= 0.0).all()


def test_forward_window_is_deterministic_and_fast():
    import time
    idx = pd.bdate_range("2020-01-01", periods=1700)
    t0 = time.perf_counter()
    w1 = compute_forward_calendar_window(idx, "USDHKD")
    assert time.perf_counter() - t0 < 0.25
    pd.testing.assert_frame_equal(w1, compute_forward_calendar_window(idx, "USDHKD"))
    assert list(w1.columns) == [
        "fwd30_turn_count", "fwd30_turn_prior_bps_sum", "fwd30_turn_roll_delta_bps",
        "fwd30_fomc_count", "fwd30_fomc_roll_delta",
    ]
    assert not w1.isna().any().any()


def test_har_rv_and_spillover_columns_strictly_lagged(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_1M, n_days=140, seed=9)
    X1, _, _ = build_pit_feature_matrix(df, BenchmarkId.HIBOR_1M)
    for col in ("har_rv_1d", "har_rv_5d", "har_rv_22d", "fed_on_rrp_chg_5d", "cnh_cnrr007_pit", "fwd30_turn_roll_delta_bps"):
        assert col in X1.columns
    probe = X1.index[80]
    df_s = df.copy()
    df_s.loc[probe:, ["fixing", "fed_on_rrp", "us_tga", "cnh_cnrr007", "ois_1m", "ois_3m"]] += 10.0
    X2, _, _ = build_pit_feature_matrix(df_s, BenchmarkId.HIBOR_1M)
    np.testing.assert_allclose(X1.loc[probe].to_numpy(float), X2.loc[probe].to_numpy(float), atol=1e-12, equal_nan=True)
