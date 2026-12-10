# -*- coding: utf-8 -*-
"""Unit & integration tests for FX Vol Surface Loader & Mispricing Screener.

Covers:
  - Causal realized volatility estimators (close_to_close, parkinson, garman_klass)
  - Zero-mock fail-closed behavior (missing OHLC -> NaN, empty/unknown pair -> UNAVAILABLE, no fillna(10.0))
  - Event-implied variance extraction (closed-form sigma_short > sigma_base vs inverted == 0.0)
  - Exact GK ATM DNS straddle breakeven parity (% and pips)
  - Strict point-in-time causality (perturbing spot & ATM vol after as_of_date leaves output bitwise equal)
  - Screener schema contract (24 columns, signal labels, VRP = IV - HV21)
  - Live canonical DB spot-check (read-only, allow_ingest=False)
"""

from __future__ import annotations

import ast
import datetime as dt
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.analytics.engines.fx_vol_screener_engine import (
    SCREENER_COLUMNS,
    compute_event_implied_vol,
    compute_gk_atm_straddle_breakeven,
    screen_fx_vol_mispricing,
)
from src.data.fx_vol_surface_loader import (
    DEFAULT_FX_VOL_UNIVERSE,
    DEFAULT_VOL_TENORS,
    FXVolSurfaceBundle,
    TENOR_TO_YEARS,
    compute_realized_vol_21d,
    get_fx_pip_scale,
    load_fx_vol_surface_history,
    normalize_fx_pair,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _make_synthetic_bundle(
    pair: str = "USDJPY",
    n_days: int = 300,
    iv_1m: float = 0.10,
    iv_1w: float = 0.12,
    rr25: float = -0.012,
    bf25: float = 0.004,
    rd: float = 0.005,
    rf: float = 0.045,
    spot_vol: float = 0.08,
    seed: int = 42,
) -> FXVolSurfaceBundle:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2025-10-01", periods=n_days)
    log_rets = rng.normal(0.0, spot_vol / math.sqrt(252.0), size=n_days)
    spot = pd.Series(150.0 * np.exp(np.cumsum(log_rets)), index=idx, name=pair)
    atm = pd.DataFrame(
        {
            "1W": np.full(n_days, iv_1w, dtype=float),
            "1M": np.linspace(iv_1m * 0.85, iv_1m, n_days),
            "3M": np.full(n_days, iv_1m * 1.02, dtype=float),
        },
        index=idx,
    )
    rr_df = pd.DataFrame({"1M": np.linspace(rr25 * 0.5, rr25, n_days)}, index=idx)
    bf_df = pd.DataFrame({"1M": np.linspace(bf25 * 0.5, bf25, n_days)}, index=idx)
    empty = pd.DataFrame(index=idx, dtype=float)
    return FXVolSurfaceBundle(
        pair=pair,
        spot=spot,
        ohlc=None,
        atm=atm,
        rr25=rr_df,
        bf25=bf_df,
        rr10=empty,
        bf10=empty,
        rd=pd.Series(rd, index=idx),
        rf=pd.Series(rf, index=idx),
        data_status="VALID",
        warnings=[],
        freshness_date=idx[-1].date(),
        coverage_pct=100.0,
        provenance={"pip_scale": get_fx_pip_scale(pair), "rates_source": "injected_test"},
    )


def test_realized_vol_estimators_causality_and_fail_closed():
    rng = np.random.default_rng(7)
    idx = pd.bdate_range("2025-01-01", periods=120)
    sigma_true = 0.12
    rets = rng.normal(0.0, sigma_true / math.sqrt(252.0), size=len(idx))
    close = pd.Series(100.0 * np.exp(np.cumsum(rets)), index=idx)
    ohlc = pd.DataFrame(
        {
            "open": close.shift(1).fillna(close.iloc[0]),
            "high": close * 1.006,
            "low": close * 0.994,
            "close": close,
        },
        index=idx,
    )

    rv_c2c = compute_realized_vol_21d(close, window=21, estimator="close_to_close", causal_shift=0)
    rv_c2c_shift = compute_realized_vol_21d(close, window=21, estimator="close_to_close", causal_shift=1)
    pd.testing.assert_series_equal(rv_c2c_shift, rv_c2c.shift(1))
    assert rv_c2c.dropna().between(0.03, 0.30).all()

    # Future perturbation after index 80 must NOT alter any HV value at or before index 80
    close_shocked = close.copy()
    close_shocked.iloc[81:] *= 3.0
    rv_shocked = compute_realized_vol_21d(close_shocked, window=21, estimator="close_to_close", causal_shift=0)
    pd.testing.assert_series_equal(rv_c2c.iloc[:81], rv_shocked.iloc[:81])

    # Parkinson & Garman-Klass work with valid OHLC and fail closed to NaN when ohlc=None
    rv_pk = compute_realized_vol_21d(close, ohlc=ohlc, window=21, estimator="parkinson")
    rv_gk = compute_realized_vol_21d(close, ohlc=ohlc, window=21, estimator="garman_klass")
    assert rv_pk.dropna().gt(0.0).all()
    assert rv_gk.dropna().gt(0.0).all()
    assert compute_realized_vol_21d(close, ohlc=None, window=21, estimator="parkinson").isna().all()
    assert compute_realized_vol_21d(close, ohlc=None, window=21, estimator="garman_klass").isna().all()

    # Negative causal_shift (look-ahead!) must raise ValueError
    with pytest.raises(ValueError):
        compute_realized_vol_21d(close, window=21, causal_shift=-1)


def test_loader_no_hardcoded_10pct_fallback_and_contracts():
    for rel in (
        "src/data/fx_vol_surface_loader.py",
        "src/analytics/engines/fx_vol_screener_engine.py",
    ):
        tree = ast.parse((PROJECT_ROOT / rel).read_text(encoding="utf-8"))
        bad_calls = [
            n.lineno
            for n in ast.walk(tree)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "fillna"
            and n.args
            and isinstance(n.args[0], ast.Constant)
            and n.args[0].value in (10, 10.0)
        ]
        assert not bad_calls, f"Prohibited .fillna(10.0) call in {rel} at lines {bad_calls}"

    assert normalize_fx_pair("usd/jpy") == "USDJPY"
    assert get_fx_pip_scale("USDJPY") == 100.0
    assert get_fx_pip_scale("EURUSD") == 10000.0
    assert "XAUUSD" in DEFAULT_FX_VOL_UNIVERSE
    assert "1M" in DEFAULT_VOL_TENORS and TENOR_TO_YEARS["1Y"] == 1.0


def test_event_implied_vol_and_gk_straddle_breakeven_closed_form():
    # Exact variance extraction: sigma_ev = sqrt((s_short^2 * T_short - s_base^2 * (T_short - T_ev)) / T_ev)
    t_short = 7.0 / 365.0
    t_ev = 1.0 / 365.0
    s_short, s_base = 0.12, 0.08
    expected = math.sqrt((s_short**2 * t_short - s_base**2 * (t_short - t_ev)) / t_ev)
    assert compute_event_implied_vol(s_short, t_short, s_base, t_ev) == pytest.approx(expected, rel=1e-12)
    assert expected == pytest.approx(math.sqrt(0.0624), rel=1e-12)

    # Inverted curve (sigma_short < sigma_base) clamps strictly to 0.0
    assert compute_event_implied_vol(0.06, t_short, 0.10, t_ev) == 0.0
    # Flat curve equals sigma_base
    assert compute_event_implied_vol(0.09, t_short, 0.09, t_ev) == pytest.approx(0.09, rel=1e-12)

    # GK ATM DNS straddle breakeven matches sqrt(2/pi) * sigma * sqrt(T) * exp(-r*T) to first order
    spot, tau, r, sig = 150.0, 30.0 / 365.0, 0.04, 0.10
    be_pct, be_pips = compute_gk_atm_straddle_breakeven(spot, tau, r, r, sig, pip_scale=100.0)
    approx_pct = math.sqrt(2.0 / math.pi) * sig * math.sqrt(tau) * math.exp(-r * tau) * 100.0
    assert be_pct == pytest.approx(approx_pct, rel=0.01)
    assert be_pips == pytest.approx((be_pct / 100.0) * spot * 100.0, rel=1e-9)


def test_screener_schema_vrp_causality_and_fail_closed_bundle():
    b_jpy = _make_synthetic_bundle("USDJPY", n_days=300, iv_1m=0.14, iv_1w=0.18, spot_vol=0.06, seed=11)
    empty_dt = pd.DatetimeIndex([])
    b_empty = FXVolSurfaceBundle(
        pair="XYZABC",
        spot=pd.Series(dtype=float, index=empty_dt),
        ohlc=None,
        atm=pd.DataFrame(index=empty_dt),
        rr25=pd.DataFrame(index=empty_dt),
        bf25=pd.DataFrame(index=empty_dt),
        rr10=pd.DataFrame(index=empty_dt),
        bf10=pd.DataFrame(index=empty_dt),
        rd=pd.Series(dtype=float, index=empty_dt),
        rf=pd.Series(dtype=float, index=empty_dt),
        data_status="UNAVAILABLE",
        warnings=["No live quotes"],
        freshness_date=None,
        coverage_pct=0.0,
        provenance={},
    )
    cutoff = b_jpy.spot.index[220].date()
    res_base = screen_fx_vol_mispricing(
        pairs=["USDJPY", "XYZABC"],
        as_of_date=cutoff,
        tenor="1M",
        lookback_days=200,
        hv_window=21,
        bundles={"USDJPY": b_jpy, "XYZABC": b_empty},
    )
    df = res_base["df_screener"]
    assert list(df.columns) == list(SCREENER_COLUMNS)
    assert len(df) == 2

    row_jpy = df[df["pair"] == "USDJPY"].iloc[0]
    assert row_jpy["data_status"] == "VALID"
    assert row_jpy["vrp_pts"] == pytest.approx(row_jpy["iv_pct"] - row_jpy["hv21_pct"], abs=1e-6)
    assert row_jpy["signal_label"] in {"CHEAP VOL", "RICH VOL", "EVENT GAMMA", "SKEW EXTREME", "NEUTRAL"}
    assert row_jpy["straddle_be_pct"] > 0.0 and row_jpy["straddle_be_pips"] > 0.0

    row_bad = df[df["pair"] == "XYZABC"].iloc[0]
    assert row_bad["data_status"] == "UNAVAILABLE"
    assert pd.isna(row_bad["iv_pct"])

    # Strict causality: corrupting spot & ATM AFTER cutoff must produce bitwise identical row for USDJPY
    b_shocked = _make_synthetic_bundle("USDJPY", n_days=300, iv_1m=0.14, iv_1w=0.18, spot_vol=0.06, seed=11)
    b_shocked.spot.iloc[221:] *= 4.0
    b_shocked.atm.iloc[221:] *= 5.0
    res_shocked = screen_fx_vol_mispricing(
        pairs=["USDJPY"],
        as_of_date=cutoff,
        tenor="1M",
        lookback_days=200,
        hv_window=21,
        bundles={"USDJPY": b_shocked},
    )
    pd.testing.assert_frame_equal(
        df[df["pair"] == "USDJPY"].reset_index(drop=True),
        res_shocked["df_screener"].reset_index(drop=True),
        check_dtype=False,  # 2-row frame had NaN in XYZABC promoting days_to_event int64 -> float64
    )


def test_live_canonical_db_loader_and_unknown_pair_fail_closed():
    bad = load_fx_vol_surface_history("XYZABC", allow_ingest=False)
    assert bad.data_status == "UNAVAILABLE"
    assert bad.atm.empty or bad.atm.isna().all().all()

    jpy = load_fx_vol_surface_history(
        "USDJPY",
        start_date=dt.date(2026, 1, 1),
        end_date=dt.date(2026, 12, 4),
        tenors=("1W", "1M", "3M"),
        allow_ingest=False,
    )
    if jpy.data_status == "UNAVAILABLE":
        pytest.skip("Canonical USDJPY FX vol data unavailable in this environment")
    assert jpy.data_status in ("VALID", "DEGRADED")
    assert "1M" in jpy.atm.columns and jpy.atm["1M"].dropna().between(0.01, 1.0).all()
