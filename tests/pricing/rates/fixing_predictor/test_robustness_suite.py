"""
TDD tests for Task 8: Block Bootstrap, Multiple Randomized Backtests,
HMM/Calendar/LERS/Friction Stress Testing, Promotion Gates & Atomic JSON Artifact Store.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.backtest.validation import bootstrap_performance_ci
from src.data.access.types import DataStatus
from src.pricing.rates.fixing_predictor import (
    BacktestConfig,
    BenchmarkId,
    FixingBacktester,
    GateStatus,
    NestedWFResult,
    PromotionDecision,
    RealTimeFixingPredictor,
    load_calibrated_config,
)
from src.pricing.rates.fixing_predictor.artifact_store import (
    export_fixing_html_tearsheet,
    load_calibrated_params,
    save_calibrated_params,
)
from src.pricing.rates.fixing_predictor.robustness import (
    evaluate_promotion_gates,
    run_friction_stress_sweep,
    run_multiple_randomized_backtests,
    run_paired_loss_bootstrap,
    run_pnl_bootstrap,
    run_regime_and_scenario_stress,
)


def test_paired_loss_bootstrap_unavailable_and_methods():
    unavail = run_paired_loss_bootstrap([0.01] * 10, [0.02] * 10)
    assert unavail["data_status"] == DataStatus.UNAVAILABLE.value
    assert unavail["n_obs"] == 10

    rng = np.random.default_rng(7)
    e_bench = rng.normal(0.0, 4.0, size=120)
    e_model = 0.55 * e_bench + rng.normal(0.0, 0.8, size=120)

    for method in ("stationary", "circular_block", "iid"):
        res = run_paired_loss_bootstrap(e_model, e_bench, method=method, n_bootstrap=200, seed=42)
        assert res["data_status"] == DataStatus.VALID.value
        assert res["method"] == method
        assert res["rmse_diff"]["point_estimate"] < 0.0
        assert res["mae_diff"]["point_estimate"] < 0.0
        assert res["skill_vs_bench"]["point_estimate"] > 0.20
        assert res["prob_worse_than_bench"] < 0.05
        assert len(res["distributions"]["rmse_diff"]) == 200

    res_repeat = run_paired_loss_bootstrap(e_model, e_bench, method="stationary", n_bootstrap=200, seed=42)
    assert res_repeat["rmse_diff"] == run_paired_loss_bootstrap(
        e_model, e_bench, method="stationary", n_bootstrap=200, seed=42
    )["rmse_diff"]


def test_pnl_bootstrap_scales_bps_and_guards_short():
    assert run_pnl_bootstrap([1.0] * 15)["data_status"] == DataStatus.UNAVAILABLE.value

    rng = np.random.default_rng(11)
    pnl_bps = 1.5 + rng.normal(0.0, 2.5, size=120)
    res = run_pnl_bootstrap(pnl_bps, method="stationary", n_bootstrap=200, seed=99)
    ref = bootstrap_performance_ci(pnl_bps / 10000.0, method="stationary", n_bootstrap=200, seed=99)
    assert res["data_status"] == "VALID"
    assert res["sharpe"]["point_estimate"] == pytest.approx(ref["sharpe"]["point_estimate"], abs=1e-12)
    assert res["sharpe"]["ci_low"] == pytest.approx(ref["sharpe"]["ci_low"], abs=1e-12)


def test_multiple_randomized_backtests_reproducible_and_tracks_exclusions(rates_panel_factory):
    panels = {
        BenchmarkId.HIBOR_ON: rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=300, seed=1),
        BenchmarkId.SORA_ON: rates_panel_factory(BenchmarkId.SORA_ON, n_days=40, seed=2),
    }
    cfgs = {b: BacktestConfig(model_family="ridge_ecm", n_splits=3) for b in panels}
    r1 = run_multiple_randomized_backtests(panels, cfgs, n_draws=10, min_window_days=140, seed=42)
    r2 = run_multiple_randomized_backtests(panels, cfgs, n_draws=10, min_window_days=140, seed=42)
    assert r1["data_status"] == DataStatus.VALID.value
    assert r1["excluded_benchmarks"] == ["SORA_ON"]
    assert r1["n_draws_valid"] == 10
    assert r1["median_rmse_skill"] == pytest.approx(r2["median_rmse_skill"], abs=1e-12)
    assert r1["median_sharpe"] == pytest.approx(r2["median_sharpe"], abs=1e-12)
    assert 0.0 <= r1["pct_beats_rw"] <= 1.0
    assert 0.0 <= r1["pct_positive_sharpe"] <= 1.0

    all_short = {BenchmarkId.SORA_ON: panels[BenchmarkId.SORA_ON]}
    r_unavail = run_multiple_randomized_backtests(all_short, cfgs, n_draws=5, min_window_days=126)
    assert r_unavail["data_status"] == DataStatus.UNAVAILABLE.value
    assert r_unavail["n_draws_valid"] == 0


def test_regime_and_scenario_stress_axes(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=340, seed=17)
    cfg = BacktestConfig(model_family="ridge_ecm", n_splits=4, cost_bps=0.5)
    _, detail = FixingBacktester().run_backtest_on_frame(df, BenchmarkId.HIBOR_ON, cfg)

    stress = run_regime_and_scenario_stress(detail, df, BenchmarkId.HIBOR_ON)
    assert stress["data_status"] == DataStatus.VALID.value
    assert set(stress["hmm_regimes"].keys()) == {"Low", "Normal", "Crisis"}
    total_hmm_n = sum(v["n_obs"] for v in stress["hmm_regimes"].values())
    assert total_hmm_n == len(detail)

    expected_cal = {
        "Normal", "Month-End", "Quarter-End", "Year-End",
        "Post-ME Reset", "CB Decision Day", "Holiday Turn",
    }
    assert expected_cal.issubset(stress["calendar_subgroups"].keys())
    assert {"Strong (<7.765)", "Interior", "Weak (>7.835)", "AggBal < 60bn", "AggBal >= 60bn"}.issubset(
        stress["lers_corridor"].keys()
    )
    assert "2024-2026 Cutting Cycle" in stress["macro_windows"]
    assert "2020-2021 ZIRP" not in stress["macro_windows"]

    # Causal HMM check: shocking final 30 rows of raw_df must not alter earlier regime counts/slices
    df_shock = df.copy()
    df_shock.iloc[-30:, df_shock.columns.get_loc("fixing")] += 4.0
    cutoff = df.index[-30]
    detail_pre = detail.loc[detail.index < cutoff]
    stress_base_pre = run_regime_and_scenario_stress(detail_pre, df, BenchmarkId.HIBOR_ON)
    stress_shock_pre = run_regime_and_scenario_stress(detail_pre, df_shock, BenchmarkId.HIBOR_ON)
    assert stress_base_pre["hmm_regimes"] == stress_shock_pre["hmm_regimes"]

    df_sora = rates_panel_factory(BenchmarkId.SORA_ON, n_days=260, seed=19)
    _, detail_sora = FixingBacktester().run_backtest_on_frame(df_sora, BenchmarkId.SORA_ON, cfg)
    stress_sora = run_regime_and_scenario_stress(detail_sora, df_sora, BenchmarkId.SORA_ON)
    assert stress_sora["lers_corridor"] == {}


def test_friction_stress_sweep_monotonic_and_exact_breakeven():
    idx = pd.bdate_range("2025-01-02", periods=100)
    gross = np.array([4.0 if i % 2 == 0 else 0.0 for i in range(100)], dtype=float)
    # Add slight variation across active trades so std > 0 while sum(gross) = 200.0 over 50 trades
    gross[0] = 5.0
    gross[2] = 3.0
    pos = np.array([1 if i % 2 == 0 else 0 for i in range(100)], dtype=int)
    detail = pd.DataFrame({"gross_pnl_bps": gross, "position": pos}, index=idx)

    fric = run_friction_stress_sweep(detail, base_cost_bps=1.0, n_trials=4)
    assert fric["data_status"] == DataStatus.VALID.value
    assert len(fric["sweep"]) == 7
    net_pnls = [row["net_pnl_bps"] for row in fric["sweep"]]
    assert all(net_pnls[i] >= net_pnls[i + 1] - 1e-12 for i in range(len(net_pnls) - 1))
    assert fric["breakeven_cost_bps"] == pytest.approx(4.0, abs=1e-6)
    assert fric["breakeven_multiplier"] == pytest.approx(4.0, abs=1e-6)

    losing_detail = pd.DataFrame({"gross_pnl_bps": -np.ones(40), "position": np.ones(40, dtype=int)}, index=idx[:40])
    fric_lose = run_friction_stress_sweep(losing_detail, base_cost_bps=0.75)
    assert fric_lose["breakeven_cost_bps"] is None
    assert fric_lose["breakeven_multiplier"] is None


def test_evaluate_promotion_gates_pass_caution_fail():
    from src.pricing.rates.fixing_predictor.backtester import BacktestSummaryMetrics

    summary = BacktestSummaryMetrics(
        benchmark_id=BenchmarkId.HIBOR_ON,
        n_observations=180,
        rmse_bps=3.2,
        rmse_rw_bps=4.0,
        rmse_skill_vs_rw=0.20,
        coverage_90_pct=90.0,
        sharpe_ratio=1.6,
    )
    wf_pass = NestedWFResult(
        benchmark_id=BenchmarkId.HIBOR_ON,
        data_status=DataStatus.VALID,
        n_oos_observations=180,
        oos_summary=summary,
        oos_skill_vs_rw=0.20,
        cw_vs_rw={"cw_stat": 3.1, "p_value_one_sided": 0.002},
        loss_pbo={"pbo": 0.10, "n_combinations": 70, "gate_status": "PASS"},
        kupiec_90={"p_value": 0.85, "empirical_coverage": 0.90},
        christoffersen_90={"p_value_ind": 0.50, "p_value_cc": 0.50},
        dsr={"dsr": 0.97, "n_obs": 180},
    )
    sens_pass = {"skill_plateau": {"plateau_score": 0.75, "plateau_status": "ROBUST_PLATEAU"}}
    boot_pass = {"data_status": "VALID", "prob_worse_than_bench": 0.01}
    rand_pass = {"data_status": "VALID", "n_draws_valid": 20, "pct_beats_rw": 0.85}

    dec_ok = evaluate_promotion_gates(wf_pass, sens_pass, boot_pass, {}, rand_wf_res=rand_pass)
    assert dec_ok.approved is True
    assert dec_ok.overall_status == GateStatus.PASS

    # Trading DSR failure alone is informational/overlay and must not fail core forecast approval
    wf_low_dsr = wf_pass.model_copy(update={"dsr": {"dsr": 0.20, "n_obs": 180}})
    dec_dsr_low = evaluate_promotion_gates(wf_low_dsr, sens_pass, boot_pass, {}, rand_wf_res=rand_pass)
    assert dec_dsr_low.approved is True
    assert dec_dsr_low.gates["trading_dsr"]["status"] == "FAIL"

    # Clark-West borderline -> CAUTION, not approved
    wf_caution = wf_pass.model_copy(update={"cw_vs_rw": {"cw_stat": 1.5, "p_value_one_sided": 0.07}})
    dec_caution = evaluate_promotion_gates(wf_caution, sens_pass, boot_pass, {}, rand_wf_res=rand_pass)
    assert dec_caution.approved is False
    assert dec_caution.overall_status == GateStatus.CAUTION

    # CSCV PBO >= 0.50 -> FAIL
    wf_fail = wf_pass.model_copy(update={"loss_pbo": {"pbo": 0.62, "n_combinations": 70, "gate_status": "FAIL"}})
    dec_fail = evaluate_promotion_gates(wf_fail, sens_pass, boot_pass, {}, rand_wf_res=rand_pass)
    assert dec_fail.approved is False
    assert dec_fail.overall_status == GateStatus.FAIL


def test_artifact_store_protects_promoted_config_and_predictor_roundtrip(tmp_path):
    p = tmp_path / "fixing_params.json"
    cfg_good = BacktestConfig(
        anchor_mode="ewls_ecm",
        anchor_halflife=90.0,
        anchor_alpha=5.0,
        model_family="ridge_ecm",
        aci_gamma=0.03,
    )
    dec_pass = PromotionDecision(
        benchmark_id=BenchmarkId.HIBOR_ON,
        approved=True,
        overall_status=GateStatus.PASS,
        gates={"rmse_skill": {"value": 0.15, "status": "PASS"}},
        reasons=[],
    )
    assert save_calibrated_params(
        BenchmarkId.HIBOR_ON,
        cfg_good,
        dec_pass,
        {"rmse_bps": 4.1},
        data_range={"start": "2024-01-02", "end": "2025-06-01"},
        path=p,
    ) is True

    # Save another benchmark to verify multi-benchmark preservation
    dec_sora = PromotionDecision(
        benchmark_id=BenchmarkId.SORA_ON,
        approved=True,
        overall_status=GateStatus.PASS,
        gates={},
        reasons=[],
    )
    assert save_calibrated_params(BenchmarkId.SORA_ON, cfg_good, dec_sora, {"rmse_bps": 3.0}, path=p) is True

    cfg_bad = BacktestConfig(model_family="zero", anchor_halflife=30.0)
    dec_fail = PromotionDecision(
        benchmark_id=BenchmarkId.HIBOR_ON,
        approved=False,
        overall_status=GateStatus.FAIL,
        gates={},
        reasons=["PBO fail"],
    )
    assert save_calibrated_params(BenchmarkId.HIBOR_ON, cfg_bad, dec_fail, {"rmse_bps": 9.9}, path=p) is False
    loaded = load_calibrated_params(BenchmarkId.HIBOR_ON, path=p)
    assert loaded is not None
    assert loaded["config"]["model_family"] == "ridge_ecm"
    assert loaded["promoted"] is True
    assert load_calibrated_params(BenchmarkId.SORA_ON, path=p) is not None

    # Verify seamless round-trip with RealTimeFixingPredictor.load_calibrated_config
    raw_cfg = load_calibrated_config(p)
    assert raw_cfg["schema_version"] == 1
    predictor = RealTimeFixingPredictor(config_path=p)
    assert predictor.residuals[BenchmarkId.HIBOR_ON].model_family == "ridge_ecm"
    assert predictor.anchors[BenchmarkId.HIBOR_ON].halflife_days == pytest.approx(90.0)
    assert predictor.model_versions[BenchmarkId.HIBOR_ON] != "uncalibrated"

    # force=True overrides promoted entry
    assert save_calibrated_params(
        BenchmarkId.HIBOR_ON, cfg_bad, dec_fail, {"rmse_bps": 9.9}, path=p, force=True
    ) is True
    loaded_forced = load_calibrated_params(BenchmarkId.HIBOR_ON, path=p)
    assert loaded_forced is not None and loaded_forced["config"]["model_family"] == "zero"

    # Zero pickle imports in artifact_store.py or robustness.py
    import ast

    for mod_path in (
        Path("src/pricing/rates/fixing_predictor/artifact_store.py"),
        Path("src/pricing/rates/fixing_predictor/robustness.py"),
    ):
        tree = ast.parse(mod_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all("pickle" not in a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert "pickle" not in node.module


def test_export_fixing_html_tearsheet_and_xss_escaping(tmp_path, rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=260, seed=5)
    cfg = BacktestConfig(model_family="ridge_ecm", n_splits=3, cost_bps=0.5)
    summary, detail = FixingBacktester().run_backtest_on_frame(df, BenchmarkId.HIBOR_ON, cfg)
    stress = run_regime_and_scenario_stress(detail, df, BenchmarkId.HIBOR_ON)
    fric = run_friction_stress_sweep(detail, base_cost_bps=0.5)
    dec = PromotionDecision(
        benchmark_id=BenchmarkId.HIBOR_ON,
        approved=False,
        overall_status=GateStatus.CAUTION,
        gates={"rmse_skill": {"value": summary.rmse_skill_vs_rw, "threshold": "> 0.0", "status": "PASS"}},
        reasons=['<script>alert("xss")</script>'],
    )
    out = tmp_path / "tearsheet.html"
    bundle = {
        "title": 'Audit <img src=x onerror="alert(1)">',
        "benchmark_id": BenchmarkId.HIBOR_ON,
        "summary": summary,
        "detail_df": detail,
        "decision": dec,
        "stress": stress,
        "friction": fric,
    }
    res_path = export_fixing_html_tearsheet(bundle, out)
    assert res_path.exists()
    html_text = res_path.read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in html_text
    assert "<svg" in html_text
    assert "CAUTION" in html_text
    assert '<script>alert("xss")</script>' not in html_text
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in html_text
    assert '<img src=x' not in html_text


def test_hardening_tz_strip_unavailable_boot_and_paired_svg_dropna(rates_panel_factory):
    from src.pricing.rates.fixing_predictor.artifact_store import _render_actual_pred_svg
    from src.pricing.rates.fixing_predictor.backtester import BacktestSummaryMetrics

    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=160, seed=13)
    cfg = BacktestConfig(model_family="ridge_ecm", n_splits=3, cost_bps=0.5)
    _, detail = FixingBacktester().run_backtest_on_frame(df, BenchmarkId.HIBOR_ON, cfg)
    detail_tz = detail.copy()
    detail_tz.index = detail_tz.index.tz_localize("UTC")
    stress = run_regime_and_scenario_stress(detail_tz, df, BenchmarkId.HIBOR_ON)
    assert stress["data_status"] == DataStatus.VALID.value

    wf = NestedWFResult(
        benchmark_id=BenchmarkId.HIBOR_ON,
        data_status=DataStatus.VALID,
        n_oos_observations=150,
        oos_summary=BacktestSummaryMetrics(benchmark_id=BenchmarkId.HIBOR_ON, n_observations=150, rmse_skill_vs_rw=0.1),
        oos_skill_vs_rw=0.1,
    )
    unavail_boot = run_paired_loss_bootstrap([0.1] * 5, [0.2] * 5)
    dec = evaluate_promotion_gates(wf, None, unavail_boot, None)
    assert "boot_p_worse" not in dec.gates["rmse_skill"]["detail"]

    misaligned = pd.DataFrame(
        {"actual_fixing": [3.0, np.nan, 3.2], "predicted_fixing": [np.nan, 3.1, 3.25]}
    )
    assert "Insufficient points" in _render_actual_pred_svg(misaligned)
