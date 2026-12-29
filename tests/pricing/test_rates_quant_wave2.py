# -*- coding: utf-8 -*-
"""Wave 2 quantitative rates engines TDD suite.

Covers:
  * src.pricing.rates.cross_market_beta_spread
  * src.pricing.rates.multi_window_regression
  * src.pricing.rates.curve_dynamics
  * AST check enforcing <= 50 lines per function/method in all three modules.
"""

from __future__ import annotations

import ast
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.pricing.rates.cross_market_beta_spread import (
    STATUS_INSUFFICIENT_HISTORY,
    STATUS_UNAVAILABLE,
    STATUS_VALID,
    compute_cross_market_beta_spread,
    rolling_ols_beta,
)
from src.pricing.rates.curve_dynamics import (
    STANDARD_SLOPE_PAIRS,
    compute_forward_forward_slopes,
    compute_forward_forward_slopes_by_horizon,
    compute_risk_budget_notional,
)
from src.pricing.rates.multi_window_regression import (
    STATUS_INSUFFICIENT_DATA,
    align_to_target_calendar,
    compute_imm_strip_residuals,
    run_multi_window_regression,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
NEW_MODULES = [
    REPO_ROOT / "src" / "pricing" / "rates" / "cross_market_beta_spread.py",
    REPO_ROOT / "src" / "pricing" / "rates" / "multi_window_regression.py",
    REPO_ROOT / "src" / "pricing" / "rates" / "curve_dynamics.py",
]


def _bdays(n: int, start: str = "2025-01-01") -> pd.DatetimeIndex:
    return pd.bdate_range(start=start, periods=n)


# ---------------------------------------------------------------------------
# 1. Cross-market beta-hedged spread engine
# ---------------------------------------------------------------------------


def test_beta_spread_explicit_beta_exact_math() -> None:
    idx = _bdays(80)
    # Deterministic alternating daily changes in bps so std(diff) is exact.
    steps = np.array([1.0 if i % 2 == 0 else -1.0 for i in range(80)])
    # Cumulative sum gives alternating +1/-1 daily changes in spread S = A - beta * B
    spot_b = pd.Series(np.full(80, 300.0), index=idx)
    spot_a = pd.Series(400.0 + np.cumsum(steps), index=idx)
    fwd_b = spot_b + 6.0
    fwd_a = spot_a + 18.0
    beta = 0.5

    res = compute_cross_market_beta_spread(
        spot_a, spot_b, fwd_a, fwd_b,
        beta=beta, horizon_months=3, rv_window=63, pnl_window=21,
    )

    assert res.status == STATUS_VALID
    assert res.beta_source == "explicit"
    assert res.beta == pytest.approx(0.5)
    assert res.spot_spread == pytest.approx(float(spot_a.iloc[-1]) - 0.5 * 300.0)
    expected_roll = 18.0 - 0.5 * 6.0  # 15.0 bps over 3M
    assert res.fwd_spread - res.spot_spread == pytest.approx(expected_roll)
    assert res.monthly_roll_up == pytest.approx(5.0)

    # Trailing 63 daily changes are alternating +1/-1 (odd count: 32 of one sign, 31 of other).
    expected_std = float(np.std(np.diff(spot_a.to_numpy())[-63:], ddof=1))
    expected_rv = expected_std * math.sqrt(63)
    assert res.horizon_rv_bps == pytest.approx(expected_rv)
    assert res.carry_rv_ratio == pytest.approx(expected_roll / expected_rv)

    # Rolling 21d carry-adjusted P&L = delta_spread_21d + accrued_roll_21d
    pnl = res.carry_adjusted_pnl_21d
    expected_last_delta = float(res.spread_series.iloc[-1] - res.spread_series.iloc[-22])
    expected_accrued = expected_roll * (21.0 / 63.0)
    assert pnl.iloc[-1] == pytest.approx(expected_last_delta + expected_accrued)
    assert pnl.iloc[:21].isna().all()


def test_beta_spread_rolling_ols_causal_and_exact_slope() -> None:
    idx = _bdays(140)
    # Construct B with varying increments so Var(dB) > 0, and exact linear relationship A = 50 + 0.8 * B + noise
    rng = np.random.default_rng(7)
    db = rng.normal(0.0, 2.0, size=140)
    spot_b = pd.Series(350.0 + np.cumsum(db), index=idx)
    spot_a = pd.Series(50.0 + 0.8 * spot_b.to_numpy(), index=idx)
    fwd_b = spot_b + 3.0
    fwd_a = spot_a + 12.0

    # Verify strict causality: perturbing future point must not change earlier beta.
    beta_full = rolling_ols_beta(spot_a, spot_b, window=63, mode="changes")
    spot_a_mut = spot_a.copy()
    spot_a_mut.iloc[-1] += 500.0
    beta_mut = rolling_ols_beta(spot_a_mut, spot_b, window=63, mode="changes")
    pd.testing.assert_series_equal(beta_full.iloc[:-1], beta_mut.iloc[:-1])
    assert beta_full.iloc[-1] == pytest.approx(0.8, abs=1e-10)

    res = compute_cross_market_beta_spread(
        spot_a, spot_b, fwd_a, fwd_b,
        beta=None, beta_window=63, rv_window=63, horizon_months=3,
    )
    assert res.status == STATUS_VALID
    assert res.beta_source == "rolling_ols"
    assert res.beta == pytest.approx(0.8, abs=1e-10)
    assert res.monthly_roll_up == pytest.approx((12.0 - 0.8 * 3.0) / 3.0, abs=1e-10)
    assert math.isnan(res.carry_rv_ratio) or abs(res.horizon_rv_bps) <= 1e-9


def test_beta_spread_zero_vol_yields_nan_carry_rv_ratio() -> None:
    idx = _bdays(70)
    spot_a = pd.Series(np.full(70, 420.0), index=idx)
    spot_b = pd.Series(np.full(70, 380.0), index=idx)
    fwd_a = spot_a + 9.0
    fwd_b = spot_b + 3.0

    res = compute_cross_market_beta_spread(
        spot_a, spot_b, fwd_a, fwd_b, beta=1.0, rv_window=63, horizon_months=3,
    )
    assert res.status == STATUS_VALID
    assert res.horizon_rv_bps == pytest.approx(0.0)
    assert math.isnan(res.carry_rv_ratio)


def test_beta_spread_insufficient_history_and_unavailable_contract() -> None:
    idx = _bdays(30)
    s = pd.Series(np.linspace(400.0, 410.0, 30), index=idx)
    res_short = compute_cross_market_beta_spread(s, s, s + 1.0, s + 1.0, beta=0.5, rv_window=63)
    assert res_short.status == STATUS_INSUFFICIENT_HISTORY
    assert res_short.n_obs == 30
    assert math.isnan(res_short.spot_spread)
    assert math.isnan(res_short.carry_rv_ratio)
    assert "30" in res_short.message

    # Rolling OLS requires beta_window + rv_window + 1 observations
    idx_mid = _bdays(100)
    s_mid = pd.Series(np.linspace(400.0, 420.0, 100), index=idx_mid)
    res_roll_short = compute_cross_market_beta_spread(
        s_mid, s_mid, s_mid + 1.0, s_mid + 1.0, beta=None, beta_window=63, rv_window=63,
    )
    assert res_roll_short.status == STATUS_INSUFFICIENT_HISTORY
    assert res_roll_short.n_obs == 100

    empty = pd.Series(dtype=float)
    res_empty = compute_cross_market_beta_spread(empty, empty, empty, empty, beta=1.0)
    assert res_empty.status == STATUS_UNAVAILABLE
    assert res_empty.message

    with pytest.raises(ValueError, match="horizon_months"):
        compute_cross_market_beta_spread(s, s, s, s, beta=1.0, horizon_months=0)


# ---------------------------------------------------------------------------
# 2. Multi-window fair-value OLS regression engine
# ---------------------------------------------------------------------------


def test_calendar_alignment_ffill_limit_and_filled_count() -> None:
    target_idx = _bdays(12)
    target = pd.Series(np.linspace(4.0, 4.5, 12), index=target_idx, name="y")
    # Drop indices 2,3 (2-day gap, should fill) and 5..11 (7-day gap, only 5 filled: 5,6,7,8,9; 10,11 NaN)
    pred_vals = np.linspace(3.0, 3.5, 12)
    pred = pd.Series(pred_vals, index=target_idx, name="x")
    pred.iloc[[2, 3, 5, 6, 7, 8, 9, 10, 11]] = np.nan

    aligned_df, filled_counts = align_to_target_calendar(target, {"x": pred}, max_ffill=5)
    assert filled_counts["x"] == 7  # 2 days in first gap + 5 days in second gap
    assert aligned_df["x"].iloc[2] == pytest.approx(pred_vals[1])
    assert aligned_df["x"].iloc[3] == pytest.approx(pred_vals[1])
    assert aligned_df["x"].iloc[9] == pytest.approx(pred_vals[4])
    assert math.isnan(aligned_df["x"].iloc[10])
    assert math.isnan(aligned_df["x"].iloc[11])


def test_multi_window_regression_exact_ols_and_stability_stable() -> None:
    rng = np.random.default_rng(42)
    n = 260
    idx = _bdays(n)
    x = pd.Series(3.5 + np.cumsum(rng.normal(0.0, 0.03, n)), index=idx, name="us5y")
    noise = rng.normal(0.0, 0.02, n)
    noise[-1] = 0.05  # +5 bps residual at the latest observation (before refit slight shift)
    y = pd.Series(1.25 + 0.80 * x.to_numpy() + noise, index=idx, name="em5y")

    res = run_multi_window_regression(y, {"us5y": x}, windows=(63, 126, 252), input_unit="pct")
    assert res.status == STATUS_VALID
    assert res.beta_stability_flag == "STABLE"
    assert res.filled_obs_count == {"us5y": 0}

    # Cross-check 63d window directly with numpy OLS
    yw = y.iloc[-63:].to_numpy()
    xw = x.iloc[-63:].to_numpy()
    X = np.column_stack([np.ones(63), xw])
    theta, *_ = np.linalg.lstsq(X, yw, rcond=None)
    resid = yw - X @ theta
    rss = float(np.dot(resid, resid))
    tss = float(np.sum((yw - yw.mean()) ** 2))
    s2 = rss / (63 - 2)
    se_beta = math.sqrt(s2 * np.linalg.inv(X.T @ X)[1, 1])

    w63 = res.windows[63]
    assert w63.status == STATUS_VALID
    assert w63.intercept == pytest.approx(float(theta[0]), abs=1e-10)
    assert w63.beta["us5y"] == pytest.approx(float(theta[1]), abs=1e-10)
    assert w63.se_beta["us5y"] == pytest.approx(se_beta, abs=1e-10)
    assert w63.r2 == pytest.approx(1.0 - rss / tss, abs=1e-10)
    expected_f = ((tss - rss) / 1.0) / (rss / 61.0)
    assert w63.f_stat == pytest.approx(expected_f, rel=1e-9)
    assert w63.residual_se_bps == pytest.approx(math.sqrt(s2) * 100.0, abs=1e-8)
    assert w63.current_residual_bps == pytest.approx(float(resid[-1]) * 100.0, abs=1e-8)


def test_multi_window_regression_unstable_sign_flip_and_insufficient_data() -> None:
    rng = np.random.default_rng(123)
    n = 260
    idx = _bdays(n)
    x = pd.Series(3.0 + rng.normal(0.0, 0.2, n), index=idx)
    # Positive beta in earlier history, strongly negative beta in last 63d -> sign flip
    y_vals = 1.0 + 1.0 * x.to_numpy()
    y_vals[-63:] = 1.0 - 1.0 * x.to_numpy()[-63:]
    y = pd.Series(y_vals + rng.normal(0.0, 0.01, n), index=idx)

    res_flip = run_multi_window_regression(y, {"x": x}, windows=(63, 126, 252))
    assert res_flip.beta_stability_flag == "UNSTABLE"

    # Only 80 obs -> only 63d window valid -> INSUFFICIENT_DATA stability flag
    res_one = run_multi_window_regression(y.iloc[-80:], {"x": x.iloc[-80:]}, windows=(63, 126, 252))
    assert res_one.windows[63].status == STATUS_VALID
    assert res_one.windows[126].status == STATUS_INSUFFICIENT_DATA
    assert res_one.windows[252].status == STATUS_INSUFFICIENT_DATA
    assert res_one.beta_stability_flag == STATUS_INSUFFICIENT_DATA

    # Too short for any window
    res_short = run_multi_window_regression(y.iloc[-20:], {"x": x.iloc[-20:]}, windows=(63, 126, 252))
    assert res_short.status == STATUS_INSUFFICIENT_DATA
    assert res_short.beta_stability_flag == STATUS_INSUFFICIENT_DATA


def test_compute_imm_strip_residuals_progression() -> None:
    n = 100
    idx = _bdays(n)
    x = pd.Series(np.linspace(3.0, 4.0, n), index=idx, name="us")
    y = pd.Series(1.0 + 0.5 * x.to_numpy(), index=idx, name="em")

    res = run_multi_window_regression(y, {"us": x}, windows=(63,), input_unit="pct")
    fit = res.windows[63]

    strip = compute_imm_strip_residuals(
        fit,
        spot_x=4.0,
        imm_x_by_contract={"IMM1": 4.2, "IMM2": 4.4, "IMM3": 4.6},
        imm_y_by_contract={"IMM1": 3.15, "IMM2": 3.30, "IMM3": 3.25},
    )
    # Model: y_hat = 1.0 + 0.5 * x
    # spot: exact fit -> 0 bps
    # IMM1: 3.15 - (1.0 + 2.10) = +0.05% = +5 bps
    # IMM2: 3.30 - (1.0 + 2.20) = +0.10% = +10 bps
    # IMM3: 3.25 - (1.0 + 2.30) = -0.05% = -5 bps
    assert list(strip.keys()) == ["spot", "IMM1", "IMM2", "IMM3"]
    assert strip["spot"] == pytest.approx(0.0, abs=1e-8)
    assert strip["IMM1"] == pytest.approx(5.0, abs=1e-8)
    assert strip["IMM2"] == pytest.approx(10.0, abs=1e-8)
    assert strip["IMM3"] == pytest.approx(-5.0, abs=1e-8)

    # Missing contract in imm_x_by_contract produces NaN (Zero-Mock)
    strip_missing = compute_imm_strip_residuals(
        fit,
        spot_x=4.0,
        imm_x_by_contract={"IMM1": 4.2},
        imm_y_by_contract={"IMM1": 3.15, "IMM2": 3.30},
    )
    assert math.isnan(strip_missing["IMM2"])


# ---------------------------------------------------------------------------
# 3. Curve dynamics & risk-budget sizing
# ---------------------------------------------------------------------------


def test_forward_forward_slopes_exact_math_and_units() -> None:
    spot = {"2Y": 4.00, "3Y": 4.05, "5Y": 4.15, "7Y": 4.25, "10Y": 4.40}
    fwd = {"2Y": 3.90, "3Y": 4.00, "5Y": 4.20, "7Y": 4.35, "10Y": 4.50}

    assert set(STANDARD_SLOPE_PAIRS) == {"2s5s", "2s10s", "3s7s"}
    df = compute_forward_forward_slopes(spot, fwd, horizon_months=6, input_unit="pct")
    by_pair = df.set_index("pair")

    # 2s5s: spot = +15 bps, fwd = +30 bps, chg = +15 bps, n_qtr = 2 -> +7.5 bps/qtr
    assert by_pair.loc["2s5s", "status"] == STATUS_VALID
    assert by_pair.loc["2s5s", "spot_slope_bps"] == pytest.approx(15.0)
    assert by_pair.loc["2s5s", "fwd_slope_bps"] == pytest.approx(30.0)
    assert by_pair.loc["2s5s", "implied_steepening_per_qtr_bps"] == pytest.approx(7.5)

    # 2s10s: spot = +40 bps, fwd = +60 bps -> +10 bps/qtr
    assert by_pair.loc["2s10s", "spot_slope_bps"] == pytest.approx(40.0)
    assert by_pair.loc["2s10s", "fwd_slope_bps"] == pytest.approx(60.0)
    assert by_pair.loc["2s10s", "implied_steepening_per_qtr_bps"] == pytest.approx(10.0)

    # 3s7s: spot = +20 bps, fwd = +35 bps -> +7.5 bps/qtr
    assert by_pair.loc["3s7s", "implied_steepening_per_qtr_bps"] == pytest.approx(7.5)

    # bps input unit
    spot_bps = {k: v * 100.0 for k, v in spot.items()}
    fwd_bps = {k: v * 100.0 for k, v in fwd.items()}
    df_bps = compute_forward_forward_slopes(spot_bps, fwd_bps, horizon_months=6, input_unit="bps")
    assert df_bps.set_index("pair").loc["2s5s", "implied_steepening_per_qtr_bps"] == pytest.approx(7.5)

    # Missing tenor -> UNAVAILABLE + NaN
    df_miss = compute_forward_forward_slopes(
        {"2Y": 4.0}, {"2Y": 3.9}, horizon_months=3, pairs={"2s5s": ("2Y", "5Y")},
    )
    assert df_miss.iloc[0]["status"] == STATUS_UNAVAILABLE
    assert math.isnan(df_miss.iloc[0]["spot_slope_bps"])

    # Horizon-indexed helper
    multi = compute_forward_forward_slopes_by_horizon(spot, {3: fwd, 6: fwd})
    assert set(multi["horizon_months"].unique()) == {3, 6}

    with pytest.raises(ValueError, match="horizon_months"):
        compute_forward_forward_slopes(spot, fwd, horizon_months=0)
    with pytest.raises(ValueError, match="horizon_months"):
        compute_forward_forward_slopes(spot, fwd, horizon_months=-3)


def test_risk_budget_notional_exact_and_boundaries() -> None:
    # $100k risk budget, 20 bps RV, $450 DV01 per $1MM -> 100000 / (20 * 450) = 11.1111... MM
    notional = compute_risk_budget_notional(100_000.0, 20.0, 450.0)
    assert notional == pytest.approx(100_000.0 / 9_000.0)

    for bad_args in [
        (0.0, 20.0, 450.0),
        (-1000.0, 20.0, 450.0),
        (100_000.0, 0.0, 450.0),
        (100_000.0, -5.0, 450.0),
        (100_000.0, 20.0, 0.0),
        (100_000.0, 20.0, -10.0),
        (float("nan"), 20.0, 450.0),
        (100_000.0, float("inf"), 450.0),
        (100_000.0, 20.0, float("nan")),
    ]:
        with pytest.raises(ValueError):
            compute_risk_budget_notional(*bad_args, raise_on_invalid=True)
        assert compute_risk_budget_notional(*bad_args, raise_on_invalid=False) is None


# ---------------------------------------------------------------------------
# 4. AST length guard (<= 50 lines per function/method)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("module_path", NEW_MODULES, ids=lambda p: p.name)
def test_all_functions_within_50_lines(module_path: Path) -> None:
    assert module_path.exists(), f"Missing module: {module_path}"
    tree = ast.parse(module_path.read_text(encoding="utf-8"), filename=str(module_path))
    offenders = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            length = (node.end_lineno or node.lineno) - node.lineno + 1
            if length > 50:
                offenders.append(f"{node.name}: {length} lines (L{node.lineno}-L{node.end_lineno})")
    assert not offenders, f"Functions exceeding 50 lines in {module_path.name}: {offenders}"
