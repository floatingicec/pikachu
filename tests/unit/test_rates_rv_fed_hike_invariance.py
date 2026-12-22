"""Mathematical & UI tests for Fed-hike invariance and policy-regime guards in RiskV Pre-Trade Rates RV."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from src.analytics.engines.rates_rv_scanner_engine import (
    RatesRVScannerEngine,
    build_rates_history_snapshot,
    build_rates_rv_candidates,
    detect_policy_regime_shift,
)
from src.dash_app.tabs import rates_rv_scanner_tab


def _make_synthetic_curve_history(
    n_days: int = 65,
    hike_last_k: int = 5,
    hike_profile: dict[str, float] | None = None,
    kink_last_day: dict[str, float] | None = None,
    seed: int = 42,
) -> pd.DataFrame:
    """Create a realistic 11-tenor curve history with optional Fed hike step and single-tenor RV kink."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2026-08-01", periods=n_days)
    base_curve = {
        "1M": 3.75,
        "3M": 3.80,
        "6M": 3.85,
        "1Y": 3.92,
        "2Y": 4.00,
        "3Y": 4.06,
        "5Y": 4.15,
        "7Y": 4.24,
        "10Y": 4.35,
        "20Y": 4.52,
        "30Y": 4.58,
    }
    tenors = list(base_curve.keys())
    mat_y = np.array([1 / 12, 0.25, 0.5, 1, 2, 3, 5, 7, 10, 20, 30], dtype=float)
    slope_load = np.linspace(-0.5, 0.5, len(tenors))
    curv_load = np.exp(-0.5 * ((np.log(mat_y) - np.log(5.0)) / 0.8) ** 2) - 0.35

    lvl = np.cumsum(rng.normal(0.0, 0.015, n_days))
    slp = np.cumsum(rng.normal(0.0, 0.012, n_days))
    crv = np.cumsum(rng.normal(0.0, 0.008, n_days))
    idio = rng.normal(0.0, 0.004, (n_days, len(tenors)))

    rows = []
    for i, d in enumerate(dates):
        tr = {}
        is_post_hike = i >= (n_days - hike_last_k)
        is_last = i == (n_days - 1)
        for j, t in enumerate(tenors):
            val = base_curve[t] + lvl[i] + slp[i] * slope_load[j] + crv[i] * curv_load[j] + idio[i, j]
            if is_post_hike and hike_profile:
                val += hike_profile.get(t, 0.0)
            if is_last and kink_last_day:
                val += kink_last_day.get(t, 0.0)
            tr[t] = round(float(val), 5)
        rows.append({"as_of_date": d.date(), "tenor_rates": tr})
    return pd.DataFrame(rows)


def test_parallel_fed_hike_produces_false_raw_alarms_but_zero_pca_rv_dislocations() -> None:
    """A pure +50 bp parallel Fed hike has ZERO relative value dislocation:
    raw_level fires bogus extremes on every tenor, while pca_3f/pca_2f/policy_spread fire zero."""
    parallel_50bp = {t: 0.50 for t in ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y"]}
    hist = _make_synthetic_curve_history(n_days=65, hike_last_k=5, hike_profile=parallel_50bp)

    snap_raw = build_rates_history_snapshot(hist, lookback=65, dislocation_mode="raw_level")
    outright_raw = snap_raw[~snap_raw["Tenor"].isin(["2Y10Y", "5Y30Y"])]
    # Reproduces the exact user complaint under raw_level: every outright lights up Z > +2.0
    assert (outright_raw["Z-Score"] > 2.0).all()
    cands_raw = build_rates_rv_candidates(snap_raw, pd.DataFrame(), "USD")
    assert len(cands_raw) >= 10

    # Under PCA-3F, PCA-2F, and Policy-Spread, a pure parallel Fed hike creates ZERO false outright candidates
    for mode in ("pca_3f", "pca_2f", "policy_spread"):
        snap_rv = build_rates_history_snapshot(hist, lookback=65, dislocation_mode=mode, min_residual_bps=2.0)
        regime = snap_rv.attrs["policy_regime"]
        assert regime["detected"] is True
        assert regime["anchor_tenor"] == "1M"
        assert regime["max_step_bps"] >= 40.0

        cands_rv = build_rates_rv_candidates(snap_rv, pd.DataFrame(), "USD")
        outright_cands = cands_rv[cands_rv["Expression"] != "Curve spread"] if not cands_rv.empty else cands_rv
        assert outright_cands.empty, f"Mode {mode} emitted false post-hike outright candidates: {outright_cands}"

        # Sub-1Y policy tenors must be explicitly neutralized in PCA modes
        if mode in ("pca_3f", "pca_2f"):
            mm_rows = snap_rv[snap_rv["Tenor"].isin(["1M", "3M", "6M"])]
            assert (mm_rows["Z-Score"] == 0.0).all()
            assert (mm_rows["RV Scope"] == "Policy / MM (<1Y)").all()
            # Yet Raw Level Z is preserved transparently for comparison
            assert (mm_rows["Raw Level Z"] > 2.0).all()


def test_bear_flattening_fed_hike_plus_true_5y_kink_isolates_only_5y() -> None:
    """After a realistic bear-flattening Fed hike (+50bp front, +25bp 2Y, +10bp 10Y) PLUS a genuine
    +12 bp idiosyncratic 5Y cheapening kink, PCA 3-Factor RV suppresses policy tenors and isolates 5Y."""
    bear_flat = {
        "1M": 0.50,
        "3M": 0.46,
        "6M": 0.40,
        "1Y": 0.32,
        "2Y": 0.25,
        "3Y": 0.21,
        "5Y": 0.16,
        "7Y": 0.13,
        "10Y": 0.10,
        "20Y": 0.06,
        "30Y": 0.04,
    }
    hist = _make_synthetic_curve_history(
        n_days=65,
        hike_last_k=4,
        hike_profile=bear_flat,
        kink_last_day={"5Y": 0.12},  # +12 bp genuine single-tenor belly dislocation
    )

    snap_pca = build_rates_history_snapshot(hist, lookback=65, dislocation_mode="pca_3f", min_residual_bps=2.0)
    row_5y = snap_pca[snap_pca["Tenor"] == "5Y"].iloc[0]
    assert row_5y["Z-Score"] > 2.0
    assert row_5y["Residual (bp)"] > 5.0
    assert bool(row_5y["Actionable"]) is True

    cands = build_rates_rv_candidates(snap_pca, pd.DataFrame(), "USD")
    swap_cands = cands[cands["Expression"] == "Swap RV"]
    assert "USD 5Y RECEIVE" in swap_cands["Candidate"].tolist()
    # Zero sub-1Y policy tenors may ever appear as actionable swap RV candidates
    assert not any(f"USD {mm} " in c for c in cands["Candidate"].tolist() for mm in ("1M", "3M", "6M"))


def test_min_residual_hurdle_filters_sub_bid_ask_spline_noise() -> None:
    """A 0.5 bp residual with tiny historical std (high Z) must be filtered out by the 2.0 bp hurdle."""
    hist = _make_synthetic_curve_history(n_days=65, hike_last_k=0, kink_last_day={"7Y": 0.006}, seed=7)
    snap_strict = build_rates_history_snapshot(hist, lookback=65, dislocation_mode="pca_3f", min_residual_bps=2.0)
    row_7y = snap_strict[snap_strict["Tenor"] == "7Y"].iloc[0]
    assert abs(float(row_7y["Residual (bp)"])) < 2.0
    assert bool(row_7y["Actionable"]) is False

    cands = build_rates_rv_candidates(snap_strict, pd.DataFrame(), "USD", min_residual_bps=2.0)
    assert not any("7Y" in c for c in cands["Candidate"].tolist())


def test_post_shift_window_and_corrupt_partial_snapshot_hygiene() -> None:
    """Verify post_shift_only slices cleanly to post-hike observations and corrupt 6-tenor rows are filtered."""
    parallel_40bp = {t: 0.40 for t in ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y"]}
    hist = _make_synthetic_curve_history(n_days=50, hike_last_k=15, hike_profile=parallel_40bp, seed=11)

    # Inject 3 corrupt partial snapshots (only 4 tenors, bogus 3Y = 0.30%) + 1 duplicate date
    corrupt = pd.DataFrame([
        {"as_of_date": hist.iloc[0]["as_of_date"], "tenor_rates": {"2Y": 0.15, "3Y": 0.30, "5Y": 0.80, "10Y": 1.60}},
        {"as_of_date": pd.Timestamp("2026-07-28").date(), "tenor_rates": {"2Y": 0.15, "3Y": 0.30, "5Y": 0.80, "10Y": 1.60}},
        {"as_of_date": pd.Timestamp("2026-07-29").date(), "tenor_rates": {"2Y": 0.15, "3Y": 0.30, "5Y": 0.80, "10Y": 1.60}},
    ])
    dirty_hist = pd.concat([corrupt, hist], ignore_index=True)

    snap_full = build_rates_history_snapshot(dirty_hist, lookback=65, dislocation_mode="pca_3f", post_shift_only=False)
    row_3y = snap_full[snap_full["Tenor"] == "3Y"].iloc[0]
    # Without corrupt-row filtering, 3Y Std would explode > 1.0%; with filtering it stays realistic (< 0.30%)
    assert float(row_3y["Std"]) < 0.35

    snap_post = build_rates_history_snapshot(dirty_hist, lookback=65, dislocation_mode="pca_3f", post_shift_only=True)
    reg = snap_post.attrs["policy_regime"]
    assert reg["detected"] is True
    assert reg["post_shift_window_applied"] is True
    assert reg["effective_obs"] == 15


def test_riskv_ui_renders_strict_json_across_all_dislocation_modes() -> None:
    """Verify RiskV Pre-Trade tab renders cleanly with strict allow_nan=False JSON across all modes."""
    def _find_graphs(node, out):
        if isinstance(node, list):
            for item in node:
                _find_graphs(item, out)
        elif hasattr(node, "figure") and getattr(node, "figure", None) is not None:
            out.append(node.figure)
        if hasattr(node, "children") and getattr(node, "children", None) is not None:
            _find_graphs(node.children, out)

    for mode in ("pca_3f", "pca_2f", "policy_spread", "raw_level"):
        container = rates_rv_scanner_tab.compute_rates_rv(
            1,
            weighting_scheme="Duration-Weighted",
            lookback=65,
            dislocation_mode=mode,
            regime_window="full",
            min_residual_bps=2.0,
            currency="USD",
            curve_key="USD-IRS",
            forward_months=3,
            repo_rate=0.0,
        )
        figs = []
        _find_graphs(container, figs)
        assert len(figs) >= 1
        for fig in figs:
            json.dumps(fig.to_plotly_json(), allow_nan=False)
