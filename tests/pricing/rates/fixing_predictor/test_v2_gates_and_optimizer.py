"""TDD tests for Task 6: Tightened Promotion Gates, v2 Search Grid & LeadLag Persistence."""

from __future__ import annotations

import json

from src.data.access.types import DataStatus
from src.pricing.rates.fixing_predictor.artifact_store import (
    export_fixing_html_tearsheet,
    save_calibrated_params,
)
from src.pricing.rates.fixing_predictor.backtester import BacktestConfig, BacktestSummaryMetrics
from src.pricing.rates.fixing_predictor.optimizer import (
    NestedWFResult,
    _resolve_axis_values,
    build_default_search_grid,
    run_nested_walk_forward_optimization,
    select_forecast_sensitivity_axes,
)
from src.pricing.rates.fixing_predictor.robustness import evaluate_promotion_gates
from src.pricing.rates.fixing_predictor.types import BenchmarkId, GateStatus, PromotionDecision


def _passing_wf(
    data_status=DataStatus.VALID,
    is_curve_proxy=False,
    spa_p=0.01,
    chr_p=0.45,
    lead_lag_stability=None,
):
    summ = BacktestSummaryMetrics(
        benchmark_id=BenchmarkId.HIBOR_ON,
        data_status=data_status,
        n_observations=200,
        rmse_bps=25.0,
        mae_bps=18.0,
        rmse_rw_bps=30.0,
        rmse_skill_vs_rw=0.167,
        mae_rw_bps=22.0,
        hit_ratio_pct=62.0,
        coverage_80_pct=80.5,
        coverage_90_pct=90.0,
        coverage_99_pct=99.0,
        pinball_90_bps=5.0,
        winkler_90_bps=95.0,
        gross_pnl_bps=120.0,
        net_pnl_bps=90.0,
        total_pnl_bps=90.0,
        cost_bps_per_trade=0.75,
        n_trades=40,
        turnover_pct=20.0,
        sharpe_ratio=1.8,
        max_drawdown_bps=15.0,
        month_end_mae_bps=22.0,
        quarter_end_mae_bps=24.0,
        normal_mae_bps=17.0,
        is_curve_proxy=is_curve_proxy,
    )
    chr_dict = {} if chr_p is None else {"p_value_ind": chr_p, "p_value_cc": chr_p}
    spa_dict = {} if spa_p is None else {"p_value": spa_p}
    return NestedWFResult(
        benchmark_id=BenchmarkId.HIBOR_ON,
        data_status=data_status,
        is_curve_proxy=is_curve_proxy,
        lead_lag_stability=lead_lag_stability or {},
        n_oos_observations=200,
        n_trials=6,
        oos_rmse_bps=25.0,
        oos_mae_bps=18.0,
        oos_rw_rmse_bps=30.0,
        oos_skill_vs_rw=0.167,
        oos_summary=summ,
        cw_vs_rw={"p_value_one_sided": 0.002},
        spa_vs_rw=spa_dict,
        loss_pbo={"pbo": 0.05, "n_combinations": 70, "gate_status": "PASS"},
        kupiec_90={"p_value": 0.85},
        christoffersen_90=chr_dict,
        dsr={"dsr": 0.99, "n_obs": 200},
    )


def test_curve_proxy_hard_blocks_promotion_even_when_all_stat_gates_pass(tmp_path):
    wf = _passing_wf(data_status=DataStatus.DEGRADED, is_curve_proxy=True)
    sens = {"skill_plateau": {"plateau_score": 0.90, "plateau_status": "ROBUST_PLATEAU"}}
    boot = {"data_status": "VALID", "prob_worse_than_bench": 0.01}
    dec = evaluate_promotion_gates(wf, sens, boot, {}, is_curve_proxy=True)
    assert dec.approved is False
    assert dec.gates["data_integrity"]["status"] == GateStatus.FAIL.value
    assert dec.gates["data_integrity"]["value"] == "CURVE_PROXY_RESEARCH_ONLY"

    # Artifact store refuses promoted=True for proxy even with force=True
    p = tmp_path / "params.json"
    ll_stab = {
        "n_folds": 3,
        "survival_threshold": 0.60,
        "surviving_leaders": ["us_sofr_pit"],
        "leaders": {},
    }
    saved = save_calibrated_params(
        BenchmarkId.SORA_ON,
        BacktestConfig(),
        dec,
        {"is_curve_proxy": True, "lead_lag_stability": ll_stab},
        path=p,
        force=True,
    )
    assert saved is True
    entry = json.loads(p.read_text(encoding="utf-8"))["benchmarks"]["SORA_ON"]
    assert entry["promoted"] is False
    assert entry["is_curve_proxy"] is True
    assert entry["lead_lag_stability"]["surviving_leaders"] == ["us_sofr_pit"]

    # Even if a caller passes approved=True with is_curve_proxy=True & force=True, promoted stays False
    spoof_dec = PromotionDecision(
        benchmark_id=BenchmarkId.SORA_ON,
        approved=True,
        overall_status=GateStatus.PASS,
        gates={},
        reasons=[],
    )
    assert save_calibrated_params(
        BenchmarkId.SORA_ON,
        BacktestConfig(),
        spoof_dec,
        {"is_curve_proxy": True},
        path=p,
        force=True,
    ) is True
    assert json.loads(p.read_text(encoding="utf-8"))["benchmarks"]["SORA_ON"]["promoted"] is False


def test_noisy_positive_skill_and_clustered_ci_misses_do_not_promote():
    sens = {"skill_plateau": {"plateau_score": 0.85, "plateau_status": "ROBUST_PLATEAU"}}
    wf_noisy = _passing_wf(spa_p=0.35, chr_p=0.50)
    boot_noisy = {"data_status": "VALID", "prob_worse_than_bench": 0.232}
    dec_noisy = evaluate_promotion_gates(wf_noisy, sens, boot_noisy, {})
    assert dec_noisy.approved is False
    assert dec_noisy.gates["rmse_skill"]["status"] == GateStatus.CAUTION.value

    # SPA p < 0.05 rescues rmse_skill even if boot_p_worse >= 0.10
    wf_spa_ok = _passing_wf(spa_p=0.02, chr_p=0.50)
    dec_spa_ok = evaluate_promotion_gates(wf_spa_ok, sens, boot_noisy, {})
    assert dec_spa_ok.gates["rmse_skill"]["status"] == GateStatus.PASS.value
    assert dec_spa_ok.approved is True

    # Missing both boot and SPA falls back to skill > 0.0
    wf_no_sig = _passing_wf(spa_p=None, chr_p=0.50)
    dec_no_sig = evaluate_promotion_gates(wf_no_sig, sens, None, {})
    assert dec_no_sig.gates["rmse_skill"]["status"] == GateStatus.PASS.value

    # Christoffersen clustered miss -> FAIL
    wf_cluster = _passing_wf(spa_p=0.01, chr_p=0.002)
    boot_ok = {"data_status": "VALID", "prob_worse_than_bench": 0.01}
    dec_cluster = evaluate_promotion_gates(wf_cluster, sens, boot_ok, {})
    assert dec_cluster.approved is False
    assert dec_cluster.gates["christoffersen_ind"]["status"] == GateStatus.FAIL.value

    # Christoffersen borderline 0.01..0.05 -> CAUTION
    wf_border = _passing_wf(spa_p=0.01, chr_p=0.03)
    dec_border = evaluate_promotion_gates(wf_border, sens, boot_ok, {})
    assert dec_border.approved is False
    assert dec_border.gates["christoffersen_ind"]["status"] == GateStatus.CAUTION.value

    # Christoffersen missing -> UNAVAILABLE
    wf_chr_miss = _passing_wf(spa_p=0.01, chr_p=None)
    dec_chr_miss = evaluate_promotion_gates(wf_chr_miss, sens, boot_ok, {})
    assert dec_chr_miss.approved is False
    assert dec_chr_miss.gates["christoffersen_ind"]["status"] == GateStatus.UNAVAILABLE.value


def test_v2_search_grid_includes_kalman_shallow_huber_and_term_curve_ecm(rates_panel_factory):
    g_1m = build_default_search_grid(BenchmarkId.HIBOR_1M)
    assert any(c.anchor_mode == "term_curve_ecm" for c in g_1m)
    assert any(c.anchor_mode == "term_curve_ecm" and c.model_family == "lgbm_huber_shallow" for c in g_1m)
    assert any(c.anchor_mode == "term_curve_ecm" and c.model_family == "zero" and c.anchor_alpha >= 50.0 for c in g_1m)
    assert any(c.anchor_mode == "kalman_tvp" for c in g_1m)
    assert any(c.model_family == "lgbm_huber_shallow" for c in g_1m)
    assert any(c.model_family == "turn_regime_hybrid" for c in g_1m)

    # No overfitting max_depth=3 or reg_lambda=2.0 defaults remain
    for cfg in g_1m:
        assert cfg.model_params.get("max_depth") != 3
        assert cfg.model_params.get("reg_lambda") != 2.0
    shallow_cfgs = [c for c in g_1m if c.model_family == "lgbm_huber_shallow"]
    assert len(shallow_cfgs) >= 4
    assert {c.model_params["max_depth"] for c in shallow_cfgs} == {2}
    assert {c.model_params["min_child_samples"] for c in shallow_cfgs} == {20, 35}
    assert {c.model_params["reg_lambda"] for c in shallow_cfgs} == {10.0, 20.0}
    assert {c.model_params["learning_rate"] for c in shallow_cfgs} == {0.03}

    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=280, seed=4)
    grid = [
        BacktestConfig(
            anchor_mode="kalman_tvp",
            model_family="lgbm_huber_shallow",
            model_params={"n_estimators": 20},
        ),
        BacktestConfig(anchor_mode="ewls_ecm", model_family="turn_regime_hybrid"),
    ]
    res = run_nested_walk_forward_optimization(
        df,
        BenchmarkId.HIBOR_ON,
        outer_splits=3,
        inner_splits=2,
        candidate_configs=grid,
        lead_lag_screen=True,
    )
    assert res.lead_lag_stability.get("n_folds") == 3
    assert res.lead_lag_stability.get("survival_threshold") == 0.60
    assert res.is_curve_proxy is False

    # Even with a "zero"-only grid and df.attrs proxy flag, fold-local screen & proxy propagate
    df_proxy = df.copy()
    df_proxy.attrs["is_curve_proxy"] = True
    res_zero = run_nested_walk_forward_optimization(
        df_proxy,
        BenchmarkId.HIBOR_ON,
        outer_splits=2,
        inner_splits=2,
        candidate_configs=[BacktestConfig(anchor_mode="fixed_prior", model_family="zero")],
        lead_lag_screen=True,
    )
    assert res_zero.lead_lag_stability.get("n_folds") == 2
    assert res_zero.is_curve_proxy is True
    assert res_zero.oos_summary is not None and res_zero.oos_summary.is_curve_proxy is True


def test_select_forecast_sensitivity_axes_v2_models():
    assert select_forecast_sensitivity_axes(
        BacktestConfig(anchor_mode="kalman_tvp", model_family="lgbm_huber_shallow")
    ) == ("anchor_halflife", "anchor_alpha")
    assert select_forecast_sensitivity_axes(
        BacktestConfig(anchor_mode="term_curve_ecm", model_family="ridge_ecm")
    ) == ("anchor_halflife", "anchor_alpha")
    assert select_forecast_sensitivity_axes(
        BacktestConfig(anchor_mode="fixed_prior", model_family="lgbm_huber_shallow")
    ) == ("reg_lambda", "min_child_samples")
    assert select_forecast_sensitivity_axes(
        BacktestConfig(anchor_mode="fixed_prior", model_family="turn_regime_hybrid")
    ) == ("alpha", "anchor_alpha")


def test_lead_lag_stability_informational_gate_never_blocks_approval():
    sens = {"skill_plateau": {"plateau_score": 0.85, "plateau_status": "ROBUST_PLATEAU"}}
    boot = {"data_status": "VALID", "prob_worse_than_bench": 0.01}

    # Zero surviving leaders (pure local model) still PASSES and never blocks approval
    wf_local = _passing_wf(
        lead_lag_stability={
            "n_folds": 3,
            "survival_threshold": 0.60,
            "surviving_leaders": [],
            "leaders": {},
        }
    )
    dec_local = evaluate_promotion_gates(wf_local, sens, boot, {})
    assert dec_local.approved is True
    assert dec_local.gates["lead_lag_stability"]["status"] == GateStatus.PASS.value
    assert dec_local.gates["lead_lag_stability"]["value"] == 0

    # Surviving leaders reported accurately
    wf_leaders = _passing_wf(
        lead_lag_stability={
            "n_folds": 5,
            "survival_threshold": 0.60,
            "surviving_leaders": ["us_sofr_pit", "cip_basis_pit"],
            "leaders": {},
        }
    )
    dec_leaders = evaluate_promotion_gates(wf_leaders, sens, boot, {})
    assert dec_leaders.approved is True
    assert dec_leaders.gates["lead_lag_stability"]["value"] == 2
    assert "us_sofr_pit" in dec_leaders.gates["lead_lag_stability"]["detail"]

    # Omitted when n_folds < 2
    wf_short = _passing_wf(lead_lag_stability={"n_folds": 1, "surviving_leaders": []})
    dec_short = evaluate_promotion_gates(wf_short, sens, boot, {})
    assert "lead_lag_stability" not in dec_short.gates


def test_html_tearsheet_renders_lead_lag_table_proxy_badge_and_escapes_xss(tmp_path):
    dec = PromotionDecision(
        benchmark_id=BenchmarkId.SORA_ON,
        approved=False,
        overall_status=GateStatus.FAIL,
        gates={
            "data_integrity": {
                "value": "CURVE_PROXY_RESEARCH_ONLY",
                "threshold": "VALID & non-proxy",
                "status": "FAIL",
                "detail": "Proxy series blocked",
            }
        },
        reasons=["data_integrity: FAIL"],
    )
    lead_lag = {
        "n_folds": 4,
        "survival_threshold": 0.60,
        "surviving_leaders": ["us_sofr_pit", '<script>alert("ll")</script>'],
        "leaders": {
            "us_sofr_pit": {
                "column": "us_sofr_pit",
                "n_folds": 4,
                "n_selected": 3,
                "survival_rate": 0.75,
                "median_granger_p": 0.008,
                "median_fdr_q": 0.04,
                "survives_threshold": True,
            },
            '<script>alert("ll")</script>': {
                "column": '<script>alert("ll")</script>',
                "n_folds": 4,
                "n_selected": 4,
                "survival_rate": 1.0,
                "median_granger_p": 0.001,
                "median_fdr_q": 0.01,
                "survives_threshold": True,
            },
        },
    }
    out = tmp_path / "v2_tearsheet.html"
    export_fixing_html_tearsheet(
        {
            "benchmark_id": BenchmarkId.SORA_ON,
            "decision": dec,
            "is_curve_proxy": True,
            "lead_lag_stability": lead_lag,
        },
        out,
    )
    html_text = out.read_text(encoding="utf-8")
    assert "LeadLag Surviving Leaders" in html_text
    assert "us_sofr_pit" in html_text
    assert "75.0%" in html_text
    assert "CURVE_PROXY_RESEARCH_ONLY" in html_text
    assert '<script>alert("ll")</script>' not in html_text
    assert "&lt;script&gt;alert(&quot;ll&quot;)&lt;/script&gt;" in html_text


def test_non_proxy_degraded_partial_features_panel_fails_data_integrity_and_blocks_promotion(
    rates_panel_factory,
):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=260, seed=13).drop(columns=["fwd_points"])
    df.attrs["data_status"] = DataStatus.DEGRADED.value
    df.attrs["is_curve_proxy"] = False
    grid = [BacktestConfig(anchor_mode="ewls_ecm", model_family="ridge_ecm")]
    wf_res = run_nested_walk_forward_optimization(
        df,
        BenchmarkId.HIBOR_ON,
        outer_splits=3,
        inner_splits=2,
        candidate_configs=grid,
    )
    assert wf_res.data_status == DataStatus.DEGRADED
    assert wf_res.is_curve_proxy is False
    assert wf_res.oos_summary is not None
    assert wf_res.oos_summary.data_status == DataStatus.DEGRADED

    sens = {"skill_plateau": {"plateau_score": 0.90, "plateau_status": "ROBUST_PLATEAU"}}
    boot = {"data_status": "VALID", "prob_worse_than_bench": 0.01}
    dec = evaluate_promotion_gates(wf_res, sens, boot, {}, min_obs=10)
    assert dec.gates["data_integrity"]["status"] == GateStatus.FAIL.value
    assert dec.gates["data_integrity"]["value"] == DataStatus.DEGRADED.value
    assert dec.approved is False


def test_lgbm_huber_shallow_reg_lambda_sensitivity_grid_distinct_and_above_floor():
    for mp in ({}, {"reg_lambda": 10.0}, {"reg_lambda": 20.0}):
        cfg = BacktestConfig(
            anchor_mode="fixed_prior",
            model_family="lgbm_huber_shallow",
            model_params=mp,
        )
        vals = _resolve_axis_values(cfg, "reg_lambda", None)
        assert len(vals) == 5
        assert len(set(vals)) == 5
        assert all(v >= 8.0 for v in vals)


def test_html_tearsheet_lead_lag_handles_malformed_and_list_payloads(tmp_path):
    malformed_dict_ll = {
        "n_folds": "5",
        "survival_threshold": None,
        "surviving_leaders": ["<img src=x onerror=alert(1)>"],
        "leaders": {
            "bad_none": None,
            "bad_str": "corrupt",
            "<img src=x onerror=alert(1)>": {
                "column": "<img src=x onerror=alert(1)>",
                "n_selected": None,
                "n_folds": "bad",
                "survival_rate": "not_a_number",
                "median_granger_p": None,
                "median_fdr_q": float("nan"),
                "survives_threshold": True,
            },
        },
    }
    out_dict = tmp_path / "malformed_dict.html"
    export_fixing_html_tearsheet(
        {"benchmark_id": BenchmarkId.HIBOR_ON, "lead_lag_stability": malformed_dict_ll},
        out_dict,
    )
    txt1 = out_dict.read_text(encoding="utf-8")
    assert "LeadLag Surviving Leaders" in txt1
    assert "<img src=x onerror=alert(1)>" not in txt1
    assert "&lt;img src=x onerror=alert(1)&gt;" in txt1

    list_ll = {
        "n_folds": 4,
        "survival_threshold": 0.60,
        "surviving_leaders": ["us_sofr_pit"],
        "leaders": [
            None,
            "junk",
            {
                "column": "us_sofr_pit",
                "n_selected": 3,
                "n_folds": 4,
                "survival_rate": 0.75,
                "median_granger_p": 0.012,
                "median_fdr_q": 0.045,
                "survives_threshold": True,
            },
        ],
    }
    out_list = tmp_path / "list_leaders.html"
    export_fixing_html_tearsheet(
        {"benchmark_id": BenchmarkId.HIBOR_ON, "lead_lag_stability": list_ll},
        out_list,
    )
    txt2 = out_list.read_text(encoding="utf-8")
    assert "us_sofr_pit" in txt2
    assert "75.0%" in txt2
