import numpy as np
import pandas as pd
from src.pricing.rates.fixing_predictor.lead_lag_screener import (
    screen_cross_market_leaders,
    summarize_fold_lead_lag_stability,
)
from src.pricing.rates.fixing_predictor.types import LeadLagLeaderSummary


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
    expected_keys = {
        "column",
        "n_folds",
        "n_selected",
        "survival_rate",
        "median_granger_p",
        "median_fdr_q",
        "survives_threshold",
    }
    assert set(leader.keys()) == expected_keys
    validated = LeadLagLeaderSummary(**leader)
    assert validated.column == "delta_fwd_points"
    assert validated.n_folds == 3 and validated.n_selected == 2
    assert abs(validated.survival_rate - 2 / 3) < 1e-12
    assert validated.survives_threshold is True
    assert stab["surviving_leaders"] == ["delta_fwd_points"]


def test_screener_selects_cointegrated_leader_via_vecm():
    rng = np.random.default_rng(2)
    n = 260
    idx = pd.bdate_range("2025-01-02", periods=n)
    x = np.cumsum(rng.normal(0.0, 0.02, n)) + 4.0
    y = np.zeros(n)
    y[0] = x[0]
    for t in range(1, n):
        y[t] = y[t - 1] + 0.12 * (x[t - 1] - y[t - 1]) + rng.normal(0.0, 0.03)
    y_ser = pd.Series(y, index=idx)
    X = pd.DataFrame({
        "prior_fixing": y_ser.shift(1),
        "us_sofr_pit": pd.Series(x, index=idx),
    }).dropna()
    res = screen_cross_market_leaders(X, y_ser.loc[X.index], candidate_cols=["us_sofr_pit"])
    rec = res.candidates[0]
    assert "us_sofr_pit" in res.selected_columns
    assert rec["fdr_q"] > res.fdr_alpha  # Granger alone was weak; VECM selected it
    assert rec["vecm_p"] <= 0.05
    assert rec["vecm_alpha_y"] < 0.0
    assert rec["vecm_alpha_p"] <= 0.05
    assert rec["vecm_fdr_q"] <= res.fdr_alpha


def test_screener_rejects_reverse_causal_cointegrated_series():
    rng = np.random.default_rng(77)
    n = 260
    idx = pd.bdate_range("2025-01-02", periods=n)
    y = np.cumsum(rng.normal(0.0, 0.05, n)) + 4.0
    y_ser = pd.Series(y, index=idx)
    rev_ecm = np.zeros(n)
    rev_ecm[0] = y[0]
    for t in range(1, n):
        rev_ecm[t] = rev_ecm[t - 1] + 0.12 * (y[t - 1] - rev_ecm[t - 1]) + rng.normal(0.0, 0.015)
    X = pd.DataFrame({
        "prior_fixing": y_ser.shift(1),
        "us_sofr_pit": y_ser.shift(1),
        "cnh_cnrr007_pit": pd.Series(rev_ecm, index=idx),
    }).dropna()
    res = screen_cross_market_leaders(
        X, y_ser.loc[X.index], candidate_cols=["us_sofr_pit", "cnh_cnrr007_pit"]
    )
    assert "us_sofr_pit" not in res.selected_columns
    assert "cnh_cnrr007_pit" not in res.selected_columns
    by_col = {c["column"]: c for c in res.candidates}
    assert by_col["cnh_cnrr007_pit"]["vecm_p"] <= 0.05
    assert by_col["cnh_cnrr007_pit"]["selected"] is False


def test_screener_bh_fdr_rejects_raw_significant_candidate_under_noise():
    rng = np.random.default_rng(3)
    n = 200
    idx = pd.bdate_range("2025-01-02", periods=n)
    dy = rng.normal(0.0, 1.0, n)
    weak = rng.normal(0.0, 1.0, n)
    dy[1:] = 0.18 * weak[:-1] + rng.normal(0.0, 1.0, n - 1)
    y_ser = pd.Series(np.cumsum(dy), index=idx)
    cols = ["delta_fwd_points"] + [f"noise_cand_{i}" for i in range(11)]
    data = {"prior_fixing": y_ser.shift(1), "delta_fwd_points": pd.Series(weak, index=idx)}
    for col in cols[1:]:
        data[col] = pd.Series(rng.normal(0.0, 1.0, n), index=idx)
    X = pd.DataFrame(data).dropna()
    res = screen_cross_market_leaders(X, y_ser.loc[X.index], candidate_cols=cols, fdr_alpha=0.10)
    by_col = {c["column"]: c for c in res.candidates}
    assert by_col["delta_fwd_points"]["granger_p"] <= res.fdr_alpha
    assert by_col["delta_fwd_points"]["fdr_q"] > res.fdr_alpha
    assert by_col["delta_fwd_points"]["selected"] is False
    assert "delta_fwd_points" not in res.selected_columns
