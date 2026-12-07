# -*- coding: utf-8 -*-
"""TDD tests for LeadLagEngine statistics, validation, and orchestration."""
from __future__ import annotations

import math
import time
from typing import Any

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.analytics.lead_lag import (
    LeadLagEngine,
    benjamini_hochberg_fdr,
    block_bootstrap_ccf_ci,
    classify_verdict,
    compute_bidirectional_granger,
    compute_ccf,
    compute_local_projections,
    compute_rolling_lead_lag,
    compute_vecm_price_discovery,
    expanding_oos_lag_test,
    lag_neighborhood_plateau,
    make_stationary,
    purged_kfold_lag_r2,
    regime_conditional_lead_lag,
)
from src.data.access.types import DataStatus


def _bday_index(n: int, start: str = "2022-01-03") -> pd.DatetimeIndex:
    return pd.bdate_range(start=start, periods=n)


def _make_var_lag2(n: int = 600, beta: float = 0.65, seed: int = 7) -> tuple[pd.Series, pd.Series]:
    rng = np.random.default_rng(seed)
    idx = _bday_index(n)
    x = rng.normal(0.0, 1.0, size=n)
    eps = rng.normal(0.0, 0.7, size=n)
    y = np.zeros(n, dtype=float)
    for t in range(2, n):
        y[t] = 0.15 * y[t - 1] + beta * x[t - 2] + eps[t]
    return pd.Series(x, index=idx, name="x"), pd.Series(y, index=idx, name="y")


def _make_sqlite_daily_prices(series_map: dict[str, pd.Series]) -> Any:
    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE daily_prices ("
                "symbol TEXT, field TEXT, trade_date TEXT, close_price REAL)"
            )
        )
        rows = []
        for sym, ser in series_map.items():
            for dt, val in ser.items():
                rows.append(
                    {
                        "symbol": sym,
                        "field": "close_price",
                        "trade_date": pd.Timestamp(dt).strftime("%Y-%m-%d"),
                        "close_price": float(val),
                    }
                )
        conn.execute(
            text(
                "INSERT INTO daily_prices (symbol, field, trade_date, close_price) "
                "VALUES (:symbol, :field, :trade_date, :close_price)"
            ),
            rows,
        )
    return eng


def test_make_stationary_transforms_random_walk() -> None:
    rng = np.random.default_rng(10)
    idx = _bday_index(400)
    px = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.01, size=400))), index=idx)
    res = make_stationary(px, "logret")
    assert len(res.series) == 399
    assert res.adf_pvalue < 0.05
    assert res.is_stationary is True


def test_ccf_and_granger_recover_lag2_signal() -> None:
    x, y = _make_var_lag2(n=650, beta=0.7, seed=11)
    ccf = compute_ccf(x, y, max_lag=6)
    expected_cols = {"lag", "corr", "bartlett_se", "bartlett_z", "hac_se", "hac_t", "hac_p", "n_obs"}
    assert expected_cols.issubset(set(ccf.columns))
    assert list(ccf["lag"]) == list(range(-6, 7))

    pos = ccf[ccf["lag"] > 0]
    best_row = pos.loc[pos["corr"].abs().idxmax()]
    assert int(best_row["lag"]) == 2
    assert float(best_row["corr"]) > 0.45
    assert float(best_row["hac_p"]) < 1e-4

    gr = compute_bidirectional_granger(x, y, max_lag=4, level_x=x.cumsum(), level_y=y.cumsum())
    assert gr["x_to_y"]["max_p"] < 1e-4
    assert gr["y_to_x"]["max_p"] > 0.05
    assert gr["toda_yamamoto"] is not None
    assert gr["toda_yamamoto"]["x_to_y_wald_p"] < 1e-3
    assert gr["toda_yamamoto"]["y_to_x_wald_p"] > 0.05


def test_local_projections_cumulative_jump_at_h2() -> None:
    x, y = _make_var_lag2(n=650, beta=0.7, seed=19)
    irf = compute_local_projections(x, y, max_horizon=6, control_lags=2)
    assert {"horizon", "beta", "se", "ci_low", "ci_high", "t_stat", "p_val", "n_obs"}.issubset(
        set(irf.columns)
    )
    b1 = float(irf.loc[irf["horizon"] == 1, "beta"].iloc[0])
    b2 = float(irf.loc[irf["horizon"] == 2, "beta"].iloc[0])
    p2 = float(irf.loc[irf["horizon"] == 2, "p_val"].iloc[0])
    assert abs(b1) < 0.15
    assert b2 > 0.45
    assert p2 < 1e-4
    assert (irf["ci_low"] <= irf["beta"]).all()
    assert (irf["beta"] <= irf["ci_high"]).all()


def test_vecm_price_discovery_identifies_true_leader() -> None:
    rng = np.random.default_rng(23)
    n = 600
    idx = _bday_index(n)
    x = np.zeros(n, dtype=float)
    y = np.zeros(n, dtype=float)
    x[0], y[0] = 100.0, 100.0
    for t in range(1, n):
        x[t] = x[t - 1] + rng.normal(0.0, 0.5)
        y[t] = y[t - 1] + 0.35 * (x[t - 1] - y[t - 1]) + rng.normal(0.0, 0.3)
    res = compute_vecm_price_discovery(pd.Series(x, index=idx), pd.Series(y, index=idx))
    assert res["cointegrated"] is True
    assert res["gg_share_x"] > 0.70
    assert abs((res["gg_share_x"] + res["gg_share_y"]) - 1.0) < 1e-6
    assert res["hasbrouck_mid_x"] > 0.65


def test_rolling_lead_lag_columns_and_bounds() -> None:
    x, y = _make_var_lag2(n=400, beta=0.6, seed=31)
    roll = compute_rolling_lead_lag(x, y, lag=2, window=120, step=10)
    assert list(roll.columns) == ["date", "corr", "beta", "hac_t"]
    assert len(roll) > 10
    assert float(roll["corr"].median()) > 0.4


def test_bh_fdr_monotonicity_and_nan_preservation() -> None:
    raw = [0.001, float("nan"), 0.04, 0.01, 0.80, 0.02]
    q = benjamini_hochberg_fdr(raw)
    assert len(q) == len(raw)
    assert math.isnan(q[1])
    valid_pairs = sorted((p, qv) for p, qv in zip(raw, q) if not math.isnan(p))
    q_sorted = [qv for _, qv in valid_pairs]
    assert all(q_sorted[i] <= q_sorted[i + 1] + 1e-12 for i in range(len(q_sorted) - 1))
    assert all(0.0 <= qv <= 1.0 for qv in q_sorted)


def test_validation_oos_bootstrap_purged_regime_and_plateau() -> None:
    x, y = _make_var_lag2(n=550, beta=0.65, seed=41)
    oos = expanding_oos_lag_test(x, y, min_lag=2, max_lag=2, min_train=180, refit_step=5)
    assert oos["n_oos"] > 200
    assert oos["oos_r2"] > 0.20
    assert oos["rmse_skill"] > 0.10
    assert oos["cw_p"] < 0.01

    lo, hi = block_bootstrap_ccf_ci(x, y, lag=2, n_boot=200, block_size=10, seed=42)
    assert lo > 0.35 and hi > lo

    pk_r2 = purged_kfold_lag_r2(x, y, min_lag=2, max_lag=2, n_splits=5, purge=5, embargo=5)
    assert pk_r2 > 0.20

    rng = np.random.default_rng(55)
    vix = pd.Series(18.0 + np.abs(rng.normal(0.0, 6.0, size=len(x))), index=x.index)
    reg = regime_conditional_lead_lag(x, y, vix, lag=2)
    assert reg["high_vol_n"] > 20 and reg["low_vol_n"] > 50
    assert math.isfinite(reg["corr_gap"])

    ccf = pd.DataFrame(
        {
            "lag": [-1, 0, 1, 2, 3],
            "corr": [0.02, 0.90, 0.25, 0.45, 0.01],
            "hac_t": [0.3, 12.0, 2.2, 5.1, 0.2],
        }
    )
    assert pytest.approx(lag_neighborhood_plateau(ccf, best_lag=2, t_thresh=1.5), abs=1e-6) == 2.0 / 3.0
    assert pytest.approx(lag_neighborhood_plateau(ccf, best_lag=1, t_thresh=1.5), abs=1e-6) == 1.0


def test_white_noise_gives_no_signal_and_confirmed_lead_on_var2() -> None:
    rng = np.random.default_rng(101)
    idx = _bday_index(500)
    px_x = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.01, size=500))), index=idx)
    px_y = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.01, size=500))), index=idx)
    eng_wn = _make_sqlite_daily_prices({"SPX Index": px_x, "HYG US Equity": px_y})
    ll_wn = LeadLagEngine(engine=eng_wn)
    res_wn = ll_wn.analyze_pair("SPX", "HYG", max_lag=5, lookback_days=2500)
    assert res_wn["data_status"] == DataStatus.VALID
    assert res_wn["verdict"] == "NO_SIGNAL"

    rx, ry = _make_var_lag2(n=550, beta=0.70, seed=102)
    px_lx = pd.Series(100.0 * np.exp(np.cumsum(rx * 0.01)), index=rx.index)
    px_ly = pd.Series(100.0 * np.exp(np.cumsum(ry * 0.01)), index=ry.index)
    eng_sig = _make_sqlite_daily_prices({"SPX Index": px_lx, "HYG US Equity": px_ly})
    ll_sig = LeadLagEngine(engine=eng_sig)
    res_sig = ll_sig.analyze_pair("SPX", "HYG", max_lag=6, lookback_days=2500)
    assert res_sig["verdict"] == "CONFIRMED_LEAD"
    assert res_sig["summary"]["best_tradable_lag"] == 2


def test_tz_gap_only_verdict_for_spx_to_nky() -> None:
    rng = np.random.default_rng(202)
    n = 550
    idx = _bday_index(n)
    rx = rng.normal(0.0, 0.01, size=n)
    ry = rng.normal(0.0, 0.008, size=n)
    ry[1:] += 0.75 * rx[:-1]  # Pure lag-1 overnight gap, zero lag >= 2 signal
    px_spx = pd.Series(4000.0 * np.exp(np.cumsum(rx)), index=idx)
    px_nky = pd.Series(30000.0 * np.exp(np.cumsum(ry)), index=idx)
    eng = _make_sqlite_daily_prices({"SPX Index": px_spx, "NKY Index": px_nky})
    ll = LeadLagEngine(engine=eng)
    res = ll.analyze_pair("SPX", "NKY", max_lag=6, lookback_days=2500, sync_only=True)
    assert res["alignment"].status == "NON_SYNCHRONOUS_TZ"
    assert res["alignment"].lag1_is_tz_gap is True
    assert res["alignment"].tradable_min_lag == 2
    assert res["verdict"] == "TZ_GAP_ONLY"


def test_ttl_cache_expires_with_real_time() -> None:
    rx, ry = _make_var_lag2(n=120, beta=0.5, seed=303)
    px_x = pd.Series(100.0 * np.exp(np.cumsum(rx * 0.01)), index=rx.index)
    px_y = pd.Series(100.0 * np.exp(np.cumsum(ry * 0.01)), index=ry.index)
    eng = _make_sqlite_daily_prices({"SPX Index": px_x, "HYG US Equity": px_y})
    ll = LeadLagEngine(engine=eng, cache_ttl_sec=0.05)

    r1 = ll.analyze_pair("SPX", "HYG", max_lag=4, lookback_days=2500)
    r2 = ll.analyze_pair("SPX", "HYG", max_lag=4, lookback_days=2500)
    assert r1 is r2
    time.sleep(0.08)
    r3 = ll.analyze_pair("SPX", "HYG", max_lag=4, lookback_days=2500)
    assert r3 is not r1


def test_classify_verdict_edge_cases() -> None:
    assert classify_verdict({"n_obs": 10, "data_status": "UNAVAILABLE"}) == "INSUFFICIENT_DATA"
    stale = {
        "n_obs": 400,
        "data_status": "VALID",
        "alignment_status": "STALE_MATRIX_INDEX",
        "best_tradable_p": 0.42,
        "best_tradable_t": 0.8,
        "best_tradable_lag": 2,
        "lag1_hac_t": 5.2,
        "lag1_p": 1e-6,
        "granger_xy_p": 0.50,
        "granger_yx_p": 0.60,
        "best_rev_p": 0.40,
        "best_rev_abs_t": 0.8,
        "oos_r2": -0.01,
        "cw_p": 0.60,
        "boot_low": -0.05,
        "boot_high": 0.08,
    }
    assert classify_verdict(stale) == "STALE_INDEX_LAG"


def test_screen_universe_applies_fdr_and_fail_closed_statuses() -> None:
    rx, ry = _make_var_lag2(n=450, beta=0.65, seed=404)
    px_x = pd.Series(100.0 * np.exp(np.cumsum(rx * 0.01)), index=rx.index)
    px_y = pd.Series(100.0 * np.exp(np.cumsum(ry * 0.01)), index=ry.index)
    eng = _make_sqlite_daily_prices({"SPX Index": px_x, "HYG US Equity": px_y})
    ll = LeadLagEngine(engine=eng)

    screen = ll.screen_universe(
        "custom_test",
        pairs=[("SPX", "HYG"), ("SPX", "TLT")],
        freq="D",
        max_lag=5,
        lookback_days=2500,
    )
    assert screen["data_status"] == DataStatus.DEGRADED
    assert screen["kpis"]["valid"] == 1 and screen["kpis"]["total"] == 2
    assert screen["rows"][0]["pair"] == "SPX -> HYG"
    assert screen["rows"][0]["verdict"] == "CONFIRMED_LEAD"
    assert screen["rows"][0]["q_fdr"] < 0.01
    assert screen["rows"][1]["verdict"] == "INSUFFICIENT_DATA"

    empty_screen = ll.screen_universe("nonexistent_preset")
    assert empty_screen["data_status"] == DataStatus.UNAVAILABLE

