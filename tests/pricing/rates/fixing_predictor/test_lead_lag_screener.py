import numpy as np
import pandas as pd
from src.pricing.rates.fixing_predictor.lead_lag_screener import (
    screen_cross_market_leaders,
    summarize_fold_lead_lag_stability,
)


def test_screener_selects_true_causal_leader_and_rejects_noise():
    rng = np.random.default_rng(12)
    n = 260
    idx = pd.bdate_range("2025-01-02", periods=n)
    leader = np.cumsum(rng.normal(0.0, 0.05, n))
    noise = np.cumsum(rng.normal(0.0, 0.05, n))
    y = np.zeros(n)
    for t in range(2, n):
        y[t] = 0.7 * y[t - 1] + 0.65 * (leader[t - 1] - leader[t - 2]) + rng.normal(0.0, 0.015)
    X = pd.DataFrame({
        "prior_fixing": pd.Series(y, index=idx).shift(1),
        "cnh_cnrr007_chg_1d": pd.Series(leader, index=idx).diff().shift(1),
        "fed_on_rrp_chg_5d": pd.Series(noise, index=idx).diff().shift(1),
    }).dropna()
    res = screen_cross_market_leaders(X, pd.Series(y, index=idx).loc[X.index], candidate_cols=["cnh_cnrr007_chg_1d", "fed_on_rrp_chg_5d"])
    assert "cnh_cnrr007_chg_1d" in res.selected_columns
    assert "fed_on_rrp_chg_5d" not in res.selected_columns


def _future_signal_frame():
    rng = np.random.default_rng(77)
    n = 240
    idx = pd.bdate_range("2025-01-02", periods=n)
    x = rng.normal(0.0, 1.0, n)
    y = rng.normal(0.0, 1.0, n)
    # Inject strong signal ONLY in test half [160:]
    y[161:] = 0.9 * x[160:-1] + rng.normal(0.0, 0.05, n - 161)
    X_full = pd.DataFrame({"prior_fixing": pd.Series(y, index=idx).shift(1), "delta_fwd_points": pd.Series(x, index=idx).shift(1)}).dropna()
    return X_full, pd.Series(y, index=idx).loc[X_full.index]


def test_screener_ignores_future_test_fold_signal_and_aggregates_survival():
    X_full, y_full = _future_signal_frame()
    res_train = screen_cross_market_leaders(X_full.iloc[:150], y_full.iloc[:150], candidate_cols=["delta_fwd_points"])
    assert "delta_fwd_points" not in res_train.selected_columns

    stab = summarize_fold_lead_lag_stability([res_train, res_train, res_train], survival_threshold=0.60)
    assert stab["n_folds"] == 3 and stab["surviving_leaders"] == []


def test_screener_deterministic_and_skips_degenerate_candidates():
    X_full, y_full = _future_signal_frame()
    X = X_full.iloc[:150].copy()
    X["us_tga_chg_20d"] = 0.0
    X["cnh_cnrr007_pit"] = np.nan
    cols = ["delta_fwd_points", "us_tga_chg_20d", "cnh_cnrr007_pit", "missing_col"]
    a = screen_cross_market_leaders(X, y_full.iloc[:150], candidate_cols=cols)
    b = screen_cross_market_leaders(X, y_full.iloc[:150], candidate_cols=cols)
    assert repr(a.model_dump()) == repr(b.model_dump())  # repr: NaN != NaN
    by_col = {c["column"]: c for c in a.candidates}
    for col in cols[1:]:
        assert by_col[col]["selected"] is False and by_col[col]["reason"]
    assert a.n_screened == 1


def test_stability_summary_survival_rate():
    X_full, y_full = _future_signal_frame()
    res = screen_cross_market_leaders(X_full.iloc[:150], y_full.iloc[:150], candidate_cols=["delta_fwd_points"])
    sel = res.model_copy(update={"selected_columns": ["delta_fwd_points"]})
    stab = summarize_fold_lead_lag_stability([sel, sel, res], survival_threshold=0.60)
    leader = stab["leaders"]["delta_fwd_points"]
    assert abs(leader["survival_rate"] - 2 / 3) < 1e-12
    assert stab["surviving_leaders"] == ["delta_fwd_points"]
