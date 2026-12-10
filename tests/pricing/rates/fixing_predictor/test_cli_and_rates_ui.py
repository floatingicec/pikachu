from __future__ import annotations

import datetime
import json
import time
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import plotly.graph_objects as go
import pytest
from click.testing import CliRunner

from src.data.access.types import DataResult, DataStatus
from src.pricing.rates.fixing_predictor.cli import cli
from src.pricing.rates.fixing_predictor.types import BenchmarkId


def _panel_result(df: pd.DataFrame, source: str = "PARQUET_CACHE") -> DataResult[pd.DataFrame]:
    return DataResult(data=df, status=DataStatus.VALID, source=source, coverage=1.0)


def _unavailable_result() -> DataResult[pd.DataFrame]:
    return DataResult(
        data=pd.DataFrame(),
        status=DataStatus.UNAVAILABLE,
        source="PARQUET_CACHE",
        coverage=0.0,
        missing=("fixing",),
    )


def test_cli_registers_optimization_subcommands() -> None:
    runner = CliRunner()
    res = runner.invoke(cli, ["--help"])
    assert res.exit_code == 0
    for cmd in ("live", "backfill", "backtest", "optimize", "stress", "export-tearsheet", "fit"):
        assert cmd in res.output


def test_cli_backfill_prints_status_table(rates_panel_factory) -> None:
    runner = CliRunner()
    sample = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=120)
    with patch(
        "src.pricing.rates.fixing_predictor.dao.UnifiedFixingDAO.backfill",
        return_value=_panel_result(sample),
    ):
        res = runner.invoke(cli, ["backfill", "--benchmark", "HIBOR_ON", "--start", "2024-01-01"])
    assert res.exit_code == 0, res.output
    for col in ("Benchmark", "Status", "Rows", "Source", "Warnings"):
        assert col in res.output
    assert "HIBOR_ON" in res.output
    assert "VALID" in res.output


def test_cli_live_handles_unavailable_and_json_out(tmp_path: Path) -> None:
    runner = CliRunner()
    with patch(
        "src.pricing.rates.fixing_predictor.dao.UnifiedFixingDAO.get_market_observation",
        return_value=None,
    ):
        res = runner.invoke(cli, ["live", "--benchmark", "HIBOR_ON"])
        assert res.exit_code == 0, res.output
        assert "UNAVAILABLE" in res.output

        res_json = runner.invoke(cli, ["live", "--benchmark", "ALL", "--json-out"])
        assert res_json.exit_code == 0, res_json.output
        payload = json.loads(res_json.output)
        assert set(payload.keys()) == {b.value for b in BenchmarkId}
        assert payload["HIBOR_ON"]["data_status"] == "UNAVAILABLE"


def test_cli_backtest_unavailable_and_valid(rates_panel_factory) -> None:
    runner = CliRunner()
    with patch(
        "src.pricing.rates.fixing_predictor.dao.UnifiedFixingDAO.load_historical_panel",
        return_value=_unavailable_result(),
    ):
        res_unavail = runner.invoke(cli, ["backtest", "--benchmark", "HIBOR_ON", "--days", "120"])
        assert res_unavail.exit_code == 0, res_unavail.output
        assert "UNAVAILABLE" in res_unavail.output

    panel = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=300)
    with patch(
        "src.pricing.rates.fixing_predictor.dao.UnifiedFixingDAO.load_historical_panel",
        return_value=_panel_result(panel),
    ):
        res_ok = runner.invoke(
            cli,
            [
                "backtest",
                "--benchmark",
                "HIBOR_ON",
                "--days",
                "300",
                "--cv-mode",
                "expanding",
                "--splits",
                "5",
                "--cost-bps",
                "0.75",
                "--model-family",
                "ridge_ecm",
                "--anchor-mode",
                "ewls_ecm",
                "--threshold-bps",
                "1.5",
            ],
        )
    assert res_ok.exit_code == 0, res_ok.output
    for token in ("RMSE", "RW RMSE", "Skill vs RW", "Winkler 90", "Sharpe", "Month-End MAE", "Quarter-End MAE"):
        assert token in res_ok.output


def test_cli_optimize_fast_stress_and_tearsheet(rates_panel_factory, tmp_path: Path) -> None:
    runner = CliRunner()
    panel = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=360)
    params_path = tmp_path / "fixing_params.json"
    tearsheet_path = tmp_path / "hibor_on_tearsheet.html"

    with (
        patch(
            "src.pricing.rates.fixing_predictor.dao.UnifiedFixingDAO.load_historical_panel",
            return_value=_panel_result(panel),
        ),
        patch(
            "src.pricing.rates.fixing_predictor.cli.DEFAULT_PARAMS_PATH",
            params_path,
        ),
    ):
        res_opt = runner.invoke(
            cli,
            [
                "optimize",
                "--benchmark",
                "HIBOR_ON",
                "--cv-mode",
                "expanding",
                "--outer-splits",
                "3",
                "--inner-splits",
                "2",
                "--days",
                "360",
                "--fast",
                "--promote",
                "--out-dir",
                str(tmp_path),
            ],
        )
        assert res_opt.exit_code == 0, res_opt.output
        assert "clark_west" in res_opt.output
        assert "cscv_loss_pbo" in res_opt.output

        res_stress = runner.invoke(cli, ["stress", "--benchmark", "HIBOR_ON", "--days", "360"])
        assert res_stress.exit_code == 0, res_stress.output
        assert "Low" in res_stress.output and "Normal" in res_stress.output and "Crisis" in res_stress.output
        assert "0.0x" in res_stress.output and "5.0x" in res_stress.output

        res_tear = runner.invoke(
            cli,
            [
                "export-tearsheet",
                "--benchmark",
                "HIBOR_ON",
                "--out",
                str(tearsheet_path),
                "--days",
                "360",
                "--fast",
            ],
        )
        assert res_tear.exit_code == 0, res_tear.output
        assert tearsheet_path.exists()
        html_txt = tearsheet_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in html_txt and "HIBOR_ON" in html_txt


def test_rates_tab_includes_fixing_predictor_subtab() -> None:
    from src.dash_app.tabs.rates_tab import layout as rates_layout, render_rates_content

    root = rates_layout()
    assert "tab-fixing-predictor" in str(root)
    assert "APAC Fixing Predictor" in str(root)

    t0 = time.perf_counter()
    content = render_rates_content("tab-fixing-predictor")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 200.0, f"Tab switch took {elapsed_ms:.1f}ms"

    rendered = str(content)
    for comp_id in (
        "fp-benchmark-select",
        "fp-cv-mode-select",
        "fp-lookback-input",
        "fp-cost-mult-input",
        "fp-refresh-live-btn",
        "fp-run-opt-btn",
        "fp-export-html-btn",
        "fp-download-html",
        "fp-results-store",
        "fp-job-store",
        "fp-job-poll",
    ):
        assert comp_id in rendered
    assert "session" in rendered


def test_fixing_predictor_view_figures_and_job_runner(rates_panel_factory) -> None:
    from src.dash_app.components.fixing_predictor_view import (
        build_bootstrap_histogram_figure,
        build_friction_curve_figure,
        build_oos_walkforward_figure,
        build_sensitivity_heatmap_figure,
        build_unavailable_alert,
        build_waterfall_figure,
        run_fixing_optimization_job,
    )
    from src.pricing.rates.fixing_predictor import dashboard as fp_dashboard

    assert "np.linspace(1.2, 0.4" not in Path(fp_dashboard.__file__).read_text(encoding="utf-8")
    assert fp_dashboard.serve_layout() is not None

    panel = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=320)
    with patch(
        "src.pricing.rates.fixing_predictor.dao.UnifiedFixingDAO.load_historical_panel",
        return_value=_panel_result(panel),
    ):
        job_res = run_fixing_optimization_job(
            {
                "benchmark_id": "HIBOR_ON",
                "cv_mode": "expanding",
                "lookback_days": 320,
                "cost_multiplier": 1.0,
                "fast": True,
            }
        )
    assert job_res["status"] == "OK"
    assert json.dumps(job_res)

    wf_fig = build_waterfall_figure(
        {
            "prior_fixing": 4.20,
            "anchor_rate": 4.22,
            "ml_spread_adjustment": 0.03,
            "vwap_observed": 4.26,
            "vwap_weight": 0.25,
            "predicted_fixing": 4.2525,
            "microstructure_notes": {
                "policy_contribution": 0.21,
                "cip_contribution": 0.21,
                "sofr_contribution": 0.42,
            },
        }
    )
    assert isinstance(wf_fig, go.Figure) and len(wf_fig.data) >= 1

    oos_fig = build_oos_walkforward_figure(job_res.get("oos_series", {}))
    assert isinstance(oos_fig, go.Figure) and len(oos_fig.data) >= 3

    hm_fig = build_sensitivity_heatmap_figure(job_res.get("sensitivity", {}))
    assert isinstance(hm_fig, go.Figure) and len(hm_fig.data) >= 1

    boot_fig = build_bootstrap_histogram_figure(job_res.get("loss_bootstrap", {}))
    assert isinstance(boot_fig, go.Figure) and len(boot_fig.data) >= 1

    fric_fig = build_friction_curve_figure(job_res.get("friction", {}))
    assert isinstance(fric_fig, go.Figure) and len(fric_fig.data) >= 1

    alert = build_unavailable_alert("UNAVAILABLE", ["No cached rows"])
    assert "UNAVAILABLE" in str(alert)


def test_export_tearsheet_cb_rejects_stale_and_empty_without_sync_opt() -> None:
    import dash
    from src.dash_app.components.fixing_predictor_view import register_fixing_predictor_callbacks

    test_app = dash.Dash(__name__, suppress_callback_exceptions=True)
    register_fixing_predictor_callbacks(test_app)
    export_cb = next(
        cb["callback"].__wrapped__
        for out_id, cb in test_app.callback_map.items()
        if "fp-download-html.data" in out_id
    )
    stale = {"status": "OK", "benchmark_id": "HIBOR_ON", "oos_series": {}}
    with patch(
        "src.dash_app.components.fixing_predictor_view.run_fixing_optimization_job",
        side_effect=AssertionError("Must never run optimization synchronously inside export callback!"),
    ):
        dl_empty, alert_empty = export_cb(1, "HIBOR_ON", None)
        assert dl_empty is dash.no_update
        assert "HIBOR_ON" in str(alert_empty)

        dl_stale, alert_stale = export_cb(1, "HIBOR_1M", stale)
        assert dl_stale is dash.no_update
        assert "HIBOR_1M" in str(alert_stale)

    matched = {
        "status": "OK",
        "benchmark_id": "HIBOR_ON",
        "oos_series": {"actual": [3.0, 3.1], "predicted": [3.01, 3.09], "cum_net_pnl_bps": [0.5, 1.0]},
        "summary": {"rmse_bps": 1.0, "rmse_rw_bps": 1.5, "rmse_skill_vs_rw": 0.33},
        "decision": {"overall_status": "PASS", "gates": {}},
    }
    dl_ok, alert_ok = export_cb(1, "HIBOR_ON", matched)
    assert isinstance(dl_ok, dict) and dl_ok["filename"] == "fixing_hibor_on_tearsheet.html"
    assert "<!DOCTYPE html>" in dl_ok["content"]
    assert alert_ok is dash.no_update


def test_waterfall_reconciles_exact_and_handles_zero_prior() -> None:
    from src.dash_app.components.fixing_predictor_view import build_gate_badges, build_waterfall_figure

    fig = build_waterfall_figure(
        {
            "prior_fixing": 0.0,
            "anchor_rate": 0.15,
            "ml_spread_adjustment": -0.02,
            "predicted_fixing": 0.17,
        }
    )
    trace = fig.data[0]
    y_vals = list(trace.y)
    assert y_vals[0] == pytest.approx(0.0)
    assert y_vals[1] == pytest.approx(0.15)
    assert y_vals[2] == pytest.approx(-0.02)
    assert y_vals[3] == pytest.approx(0.04)
    assert sum(y_vals[:-1]) == pytest.approx(0.17)

    badges = str(
        build_gate_badges(
            {
                "status": "OK",
                "summary": {
                    "dm_vs_rw": {"p_value_one_sided": 0.02},
                    "spa_vs_rw": {"p_value": 0.08},
                    "cw_vs_rw": {"p_value_one_sided": 0.01},
                    "loss_pbo": {"pbo": 0.05},
                    "dsr": {"dsr": 0.99},
                    "kupiec_90": {"p_value": 0.8},
                    "christoffersen_90": {"p_value": 0.7},
                },
                "decision": {
                    "gates": {
                        "sample_size": {"value": 500, "status": "PASS"},
                        "rmse_skill": {"status": "PASS"},
                        "clark_west": {"status": "PASS"},
                        "cscv_loss_pbo": {"status": "PASS"},
                        "plateau_stability": {"status": "PASS"},
                        "ci90_coverage": {"status": "PASS"},
                        "randomized_wf": {"status": "CAUTION"},
                        "trading_dsr": {"status": "PASS"},
                    }
                },
            }
        )
    )
    for label in ("Sample Size", "RMSE Skill", "DM/HLN p", "Hansen SPA p", "Randomized WF %"):
        assert label in badges
    assert "CAUTION" in badges


def test_cli_optimize_and_tearsheet_use_own_rec_cfg_for_randomized_wf(rates_panel_factory, tmp_path: Path) -> None:
    runner = CliRunner()
    panel = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=320)
    out_dir = tmp_path / "opt_tearsheets"
    tearsheet_path = tmp_path / "audit_hibor_on.html"

    with (
        patch(
            "src.pricing.rates.fixing_predictor.dao.UnifiedFixingDAO.load_historical_panel",
            return_value=_panel_result(panel),
        ),
        patch(
            "src.pricing.rates.fixing_predictor.cli.run_multiple_randomized_backtests",
            wraps=__import__(
                "src.pricing.rates.fixing_predictor.robustness",
                fromlist=["run_multiple_randomized_backtests"],
            ).run_multiple_randomized_backtests,
        ) as rand_spy,
    ):
        res_opt = runner.invoke(
            cli,
            [
                "optimize", "--benchmark", "HIBOR_ON", "--outer-splits", "3", "--inner-splits", "2",
                "--days", "320", "--fast", "--out-dir", str(out_dir),
            ],
        )
        assert res_opt.exit_code == 0, res_opt.output
        assert "randomized_wf" in res_opt.output
        assert (out_dir / "fixing_hibor_on_tearsheet.html").exists()
        assert rand_spy.call_count >= 1
        cfgs_passed = rand_spy.call_args_list[0].args[1]
        assert list(cfgs_passed.keys()) == [BenchmarkId.HIBOR_ON]

        res_tear = runner.invoke(
            cli,
            ["export-tearsheet", "--benchmark", "HIBOR_ON", "--out", str(tearsheet_path), "--days", "320", "--fast"],
        )
        assert res_tear.exit_code == 0, res_tear.output
        assert "randomized_wf" in tearsheet_path.read_text(encoding="utf-8")


def test_ui_job_uses_forecast_axes_cost_mult_and_guards_export_and_live_cb(rates_panel_factory) -> None:
    import dash
    from src.dash_app.components.fixing_predictor_view import (
        register_fixing_predictor_callbacks,
        run_fixing_optimization_job,
    )

    panel = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=320)
    with patch(
        "src.pricing.rates.fixing_predictor.dao.UnifiedFixingDAO.load_historical_panel",
        return_value=_panel_result(panel),
    ):
        job_res = run_fixing_optimization_job(
            {
                "benchmark_id": "HIBOR_ON",
                "cv_mode": "rolling",
                "lookback_days": 320,
                "cost_multiplier": 3.0,
                "fast": True,
            }
        )
    assert job_res["status"] == "OK"
    assert job_res["sensitivity"]["param_y"] != "trade_threshold_bps"
    assert job_res["summary"]["cost_bps_per_trade"] == pytest.approx(0.75 * 3.0)
    assert job_res["summary"]["cv_mode"] == "rolling"
    assert job_res["friction"]["base_cost_bps"] == pytest.approx(0.75 * 3.0)

    test_app = dash.Dash(__name__, suppress_callback_exceptions=True)
    register_fixing_predictor_callbacks(test_app)
    export_cb = next(
        cb["callback"].__wrapped__
        for out_id, cb in test_app.callback_map.items()
        if "fp-download-html.data" in out_id
    )
    mismatched = {
        "status": "OK",
        "benchmark_id": "HIBOR_ON",
        "oos_series": {"actual": [3.0, 3.1], "predicted": [3.01, 3.09], "cum_net_pnl_bps": []},
        "summary": {"rmse_bps": 1.0, "rmse_rw_bps": 1.5, "rmse_skill_vs_rw": 0.33},
        "decision": {"overall_status": "PASS", "gates": {}},
    }
    dl_ok, _ = export_cb(1, "HIBOR_ON", mismatched)
    assert isinstance(dl_ok, dict) and "<!DOCTYPE html>" in dl_ok["content"]

    live_cb = next(
        cb["callback"].__wrapped__
        for out_id, cb in test_app.callback_map.items()
        if "fp-live-kpis.children" in out_id
    )
    panel_live = panel.copy()
    panel_live.index = pd.bdate_range(end=datetime.date.today(), periods=len(panel_live), name="date")
    with (
        patch(
            "src.pricing.rates.fixing_predictor.dao.UnifiedFixingDAO.load_historical_panel",
            return_value=_panel_result(panel_live),
        ) as load_spy,
    ):
        kpis, wf_fig, badge, _ = live_cb(1, "HIBOR_ON")
    assert load_spy.call_count == 1
    assert isinstance(wf_fig, go.Figure) and len(wf_fig.data) == 1
    expected_prior = float(panel_live.loc[panel_live.index < pd.Timestamp(datetime.date.today()), "fixing"].iloc[-1])
    assert wf_fig.data[0].y[0] == pytest.approx(expected_prior)
    assert kpis is not None and badge is not None
