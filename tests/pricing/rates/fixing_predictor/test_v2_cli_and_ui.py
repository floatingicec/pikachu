from __future__ import annotations

import datetime
import json
import time
from pathlib import Path
from unittest.mock import patch

import dash
import pandas as pd
from click.testing import CliRunner

from src.dash_app.components.fixing_predictor_view import (
    build_fwd30_window_strip,
    build_gate_badges,
    build_intraday_status_pill,
    build_lead_lag_table,
    register_fixing_predictor_callbacks,
    render_fixing_predictor_tab,
    run_fixing_optimization_job,
)
from src.data.access.types import DataResult, DataStatus, DataWarning
from src.pricing.rates.fixing_predictor.cli import cli
from src.pricing.rates.fixing_predictor.types import BenchmarkId


def _proxy_panel_result(df: pd.DataFrame) -> DataResult[pd.DataFrame]:
    proxied = df.copy()
    proxied.attrs["is_curve_proxy"] = True
    return DataResult(
        data=proxied,
        status=DataStatus.DEGRADED,
        source="DAO_DATABASE",
        coverage=1.0,
        warnings=(
            DataWarning(
                code="CURVE_PROXY_RESEARCH_ONLY",
                message="Fixing proxied from OIS front pillar (research-only).",
                severity="warning",
            ),
        ),
    )


def test_cli_exposes_v2_flags() -> None:
    runner = CliRunner()
    opt_help = runner.invoke(cli, ["optimize", "--help"])
    bt_help = runner.invoke(cli, ["backtest", "--help"])
    assert opt_help.exit_code == 0 and "--allow-curve-proxy" in opt_help.output and "--lead-lag-screen" in opt_help.output
    assert bt_help.exit_code == 0 and "--allow-curve-proxy" in bt_help.output and "--lead-lag-screen" in bt_help.output


def test_v2_ui_controls_and_builders() -> None:
    root_text = str(render_fixing_predictor_tab())
    for cid in (
        "fp-intraday-status-pill",
        "fp-lead-lag-table",
        "fp-fwd30-window-strip",
        "fp-curve-proxy-toggle",
        "fp-lead-lag-toggle",
    ):
        assert cid in root_text

    ll_tbl = build_lead_lag_table({
        "n_folds": 5,
        "survival_threshold": 0.60,
        "surviving_leaders": ["cnh_cnrr007_chg_1d"],
        "leaders": [
            {
                "column": "cnh_cnrr007_chg_1d",
                "survival_rate": 0.80,
                "median_granger_p": 0.004,
                "median_fdr_q": 0.02,
                "survives_threshold": True,
            }
        ],
    })
    assert "cnh_cnrr007_chg_1d" in str(ll_tbl)

    strip = build_fwd30_window_strip({
        "fwd30_turn_count": 2.0,
        "fwd30_turn_prior_bps_sum": 3.5,
        "fwd30_turn_roll_delta_bps": 1.2,
        "fwd30_fomc_count": 1.0,
    })
    assert "3.5" in str(strip) or "+1.2" in str(strip)


def test_build_lead_lag_table_handles_dict_list_and_empty() -> None:
    empty_txt = str(build_lead_lag_table(None))
    assert "LeadLag" in empty_txt or "no leaders" in empty_txt.lower()

    dict_payload = {
        "n_folds": 5,
        "survival_threshold": 0.60,
        "surviving_leaders": ["us_sofr_pit"],
        "leaders": {
            "us_sofr_pit": {
                "column": "us_sofr_pit",
                "n_folds": 5,
                "n_selected": 4,
                "survival_rate": 0.80,
                "median_granger_p": 0.0031,
                "median_fdr_q": 0.015,
                "survives_threshold": True,
            },
            "cip_basis_pit": {
                "column": "cip_basis_pit",
                "n_folds": 5,
                "n_selected": 1,
                "survival_rate": 0.20,
                "median_granger_p": None,
                "median_fdr_q": float("nan"),
                "survives_threshold": False,
            },
        },
    }
    rendered = str(build_lead_lag_table(dict_payload))
    assert "us_sofr_pit" in rendered
    assert "cip_basis_pit" in rendered
    assert "80%" in rendered
    assert ">= 60%" in rendered
    assert "N/A" in rendered

    malformed_payload = {
        "n_folds": 4,
        "survival_threshold": "bad",
        "leaders": [
            {"column": "cnh_cnrr007", "survival_rate": "not_a_float", "survives_threshold": False},
            {"column": "us_sofr_pit", "survival_rate": float("nan"), "survives_threshold": True},
            {"column": "ois_1m_pit", "survival_rate": None, "survives_threshold": False},
        ],
    }
    malformed_rendered = str(build_lead_lag_table(malformed_payload))
    assert "cnh_cnrr007" in malformed_rendered
    assert "us_sofr_pit" in malformed_rendered
    assert "0%" in malformed_rendered


def test_build_intraday_status_pill_live_capped_and_offline() -> None:
    offline_txt = str(build_intraday_status_pill(None))
    assert "PRE-FIX BASELINE (BBG OFFLINE)" in offline_txt

    offline_dict_txt = str(build_intraday_status_pill({"microstructure_notes": {"intraday_live": False}}))
    assert "PRE-FIX BASELINE (BBG OFFLINE)" in offline_dict_txt

    live_txt = str(
        build_intraday_status_pill(
            {
                "microstructure_notes": {
                    "intraday_live": True,
                    "intraday_applied_bps": 2.35,
                    "intraday_was_capped": False,
                }
            }
        )
    )
    assert "LIVE BDP" in live_txt
    assert "+2.4 bps" in live_txt

    capped_txt = str(
        build_intraday_status_pill(
            {"intraday_live": True, "intraday_applied_bps": -10.0, "intraday_was_capped": True}
        )
    )
    assert "LIVE BDP" in capped_txt
    assert "-10.0 bps" in capped_txt
    assert "CAP" in capped_txt


def test_build_gate_badges_renders_data_integrity_and_christoffersen_ind() -> None:
    rendered = str(
        build_gate_badges(
            {
                "status": "OK",
                "is_curve_proxy": True,
                "summary": {
                    "dm_vs_rw": {"p_value_one_sided": 0.01},
                    "spa_vs_rw": {"p_value": 0.02},
                    "cw_vs_rw": {"p_value_one_sided": 0.005},
                    "loss_pbo": {"pbo": 0.10},
                    "dsr": {"dsr": 0.98},
                    "kupiec_90": {"p_value": 0.60},
                    "christoffersen_90": {"p_value": 0.50, "p_value_ind": 0.42},
                },
                "decision": {
                    "gates": {
                        "data_integrity": {"value": "CURVE_PROXY_RESEARCH_ONLY", "status": "FAIL"},
                        "sample_size": {"value": 400, "status": "PASS"},
                        "rmse_skill": {"status": "PASS"},
                        "clark_west": {"status": "PASS"},
                        "cscv_loss_pbo": {"status": "PASS"},
                        "plateau_stability": {"status": "PASS"},
                        "ci90_coverage": {"status": "PASS"},
                        "christoffersen_ind": {"value": 0.42, "status": "PASS"},
                        "randomized_wf": {"status": "PASS"},
                        "trading_dsr": {"status": "PASS"},
                    }
                },
            }
        )
    )
    assert "Data Integrity" in rendered
    assert "CURVE_PROXY_RESEARCH_ONLY" in rendered
    assert "Christoffersen Ind" in rendered
    assert "0.4200" in rendered or "0.420" in rendered


def test_cli_optimize_and_backtest_proxy_warning_and_block_promotion(
    rates_panel_factory, tmp_path: Path
) -> None:
    runner = CliRunner()
    panel = rates_panel_factory(BenchmarkId.SORA_ON, n_days=320)
    params_path = tmp_path / "fixing_params_proxy.json"

    with (
        patch(
            "src.pricing.rates.fixing_predictor.dao.UnifiedFixingDAO.load_historical_panel",
            return_value=_proxy_panel_result(panel),
        ),
        patch(
            "src.pricing.rates.fixing_predictor.cli.DEFAULT_PARAMS_PATH",
            params_path,
        ),
    ):
        bt_res = runner.invoke(
            cli,
            ["backtest", "--benchmark", "SORA_ON", "--days", "320", "--allow-curve-proxy", "--lead-lag-screen"],
        )
        assert bt_res.exit_code == 0, bt_res.output
        assert "DEGRADED / RESEARCH ONLY" in bt_res.output
        assert "PROMOTION BLOCKED" in bt_res.output

        opt_res = runner.invoke(
            cli,
            [
                "optimize",
                "--benchmark",
                "SORA_ON",
                "--outer-splits",
                "3",
                "--inner-splits",
                "2",
                "--days",
                "320",
                "--allow-curve-proxy",
                "--lead-lag-screen",
                "--fast",
                "--promote",
                "--force",
            ],
        )
        assert opt_res.exit_code == 0, opt_res.output
        assert "DEGRADED / RESEARCH ONLY" in opt_res.output
        assert "PROMOTION BLOCKED" in opt_res.output
        assert "data_integrity" in opt_res.output
        assert "christoffersen_ind" in opt_res.output
        if params_path.exists():
            stored = json.loads(params_path.read_text(encoding="utf-8"))
            entry = (stored.get("benchmarks") or {}).get("SORA_ON") or {}
            assert entry.get("promoted") is not True


def test_cli_live_includes_intraday_and_fwd30_summary(rates_panel_factory) -> None:
    runner = CliRunner()
    panel = rates_panel_factory(BenchmarkId.HIBOR_1M, n_days=260)
    panel.index = pd.bdate_range(end=datetime.date.today(), periods=len(panel), name="date")
    res_obj = DataResult(data=panel, status=DataStatus.VALID, source="PARQUET_CACHE", coverage=1.0)
    with patch(
        "src.pricing.rates.fixing_predictor.dao.UnifiedFixingDAO.load_historical_panel",
        return_value=res_obj,
    ):
        live_res = runner.invoke(cli, ["live", "--benchmark", "HIBOR_1M"])
    assert live_res.exit_code == 0, live_res.output
    assert "Intraday" in live_res.output
    assert "Fwd30d" in live_res.output


def test_render_fixing_predictor_tab_fast_and_proxy_toggle_warning() -> None:
    with patch(
        "src.pricing.rates.fixing_predictor.dao.UnifiedFixingDAO.load_historical_panel",
        side_effect=AssertionError("render_fixing_predictor_tab must never touch DAO"),
    ):
        t0 = time.perf_counter()
        root = render_fixing_predictor_tab()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 200.0, f"Tab render took {elapsed_ms:.1f}ms"
    assert "session" in str(root)

    test_app = dash.Dash(__name__, suppress_callback_exceptions=True)
    register_fixing_predictor_callbacks(test_app)
    proxy_cb = next(
        cb["callback"].__wrapped__
        for out_id, cb in test_app.callback_map.items()
        if "fp-proxy-warning-banner.children" in out_id
    )
    on_banner = str(proxy_cb(True))
    assert "DEGRADED / RESEARCH ONLY" in on_banner
    assert "PROMOTION BLOCKED" in on_banner
    off_banner = str(proxy_cb(False))
    assert "PROMOTION BLOCKED" not in off_banner


def test_ui_job_runner_propagates_lead_lag_and_curve_proxy(rates_panel_factory) -> None:
    panel = rates_panel_factory(BenchmarkId.SORA_ON, n_days=320)
    with patch(
        "src.pricing.rates.fixing_predictor.dao.UnifiedFixingDAO.load_historical_panel",
        return_value=_proxy_panel_result(panel),
    ) as load_spy:
        job_res = run_fixing_optimization_job(
            {
                "benchmark_id": "SORA_ON",
                "cv_mode": "expanding",
                "lookback_days": 320,
                "cost_multiplier": 1.0,
                "fast": True,
                "allow_curve_proxy": True,
                "lead_lag_screen": True,
            }
        )
    assert load_spy.call_args.kwargs.get("allow_curve_proxy") is True
    assert job_res["status"] == "OK"
    assert job_res["is_curve_proxy"] is True
    assert job_res["decision"]["gates"]["data_integrity"]["status"] == "FAIL"
    assert isinstance(job_res.get("lead_lag_stability"), dict)
    assert job_res["lead_lag_stability"].get("n_folds", 0) >= 2
    assert json.dumps(job_res)
