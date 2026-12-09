"""
Analytical CLI for APAC Rates Fixing Predictor.

Supported Subcommands:
- backfill: Populate local Parquet cache from HKMA/MAS/BOT/FRED/SQL (+ optional BBG)
- live: Display real-time fixing predictions, DataStatus, conformal CIs & waterfall
- backtest: Run purged walk-forward or k-fold OOS backtest with risk & net PnL metrics
- optimize: Run nested walk-forward optimization, multiple-testing audit & promotion
- stress: Run causal HMM regime, calendar turn, LERS corridor, and friction sweeps
- export-tearsheet: Generate standalone offline HTML5 audit tearsheet
- fit: Backward-compatible Stage 1-2 recalibration command
"""

from __future__ import annotations

import datetime
import json
import logging
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import click
import pandas as pd

from src.data.access.types import AccessPolicy, DataStatus
from src.pricing.rates.fixing_predictor.artifact_store import (
    DEFAULT_PARAMS_PATH,
    export_fixing_html_tearsheet,
    save_calibrated_params,
)
from src.pricing.rates.fixing_predictor.backtester import (
    BacktestConfig,
    BacktestSummaryMetrics,
    FixingBacktester,
)
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.optimizer import (
    NestedWFResult,
    build_fast_sensitivity_kwargs,
    run_nested_walk_forward_optimization,
    run_parameter_sensitivity_2d,
    select_forecast_sensitivity_axes,
)
from src.pricing.rates.fixing_predictor.predictor import RealTimeFixingPredictor
from src.pricing.rates.fixing_predictor.robustness import (
    evaluate_promotion_gates,
    run_friction_stress_sweep,
    run_multiple_randomized_backtests,
    run_paired_loss_bootstrap,
    run_pnl_bootstrap,
    run_regime_and_scenario_stress,
)
from src.pricing.rates.fixing_predictor.types import (
    BENCHMARK_SPECS,
    BenchmarkId,
    GateStatus,
    PromotionDecision,
)

logger = logging.getLogger(__name__)
_PROXY_BANNER = "DEGRADED / RESEARCH ONLY — PROMOTION BLOCKED"


def _is_panel_curve_proxy(p_res: Any, panel_df: Optional[pd.DataFrame]) -> bool:
    """Detect whether loaded panel derives from an OIS curve proxy."""
    if panel_df is not None and bool(panel_df.attrs.get("is_curve_proxy", False)):
        return True
    for w in getattr(p_res, "warnings", ()) or ():
        if getattr(w, "code", "") == "CURVE_PROXY_RESEARCH_ONLY" or "CURVE_PROXY" in str(getattr(w, "message", w)):
            return True
    return False


def _format_ascii_table(headers: List[str], rows: List[List[str]]) -> str:
    """Format tabular data as a clean ASCII grid without external dependency."""
    col_widths = [len(h) for h in headers]
    for row in rows:
        for idx, val in enumerate(row):
            col_widths[idx] = max(col_widths[idx], len(str(val)))
    sep = "+-" + "-+-".join("-" * w for w in col_widths) + "-+"
    header_str = "| " + " | ".join(h.ljust(col_widths[i]) for i, h in enumerate(headers)) + " |"
    body = [
        "| " + " | ".join(str(val).ljust(col_widths[i]) for i, val in enumerate(row)) + " |"
        for row in rows
    ]
    return "\n".join([sep, header_str, sep] + body + [sep])


def _resolve_benchmarks(benchmark: str) -> List[BenchmarkId]:
    """Resolve benchmark CLI choice ('ALL' or specific ID) into BenchmarkId list."""
    return list(BenchmarkId) if benchmark == "ALL" else [BenchmarkId(benchmark)]


def _parse_iso_date(raw: Optional[str], default: datetime.date) -> datetime.date:
    """Parse optional YYYY-MM-DD date string with fallback default."""
    return datetime.date.fromisoformat(raw) if raw else default


def _build_fast_grid(benchmark_id: BenchmarkId) -> List[BacktestConfig]:
    """Build compact 6-configuration v2 candidate grid for fast optimization runs."""
    spec = BENCHMARK_SPECS[benchmark_id]
    kw = {"purge_gap": spec.default_purge_gap, "cost_bps": spec.default_spread_cost_bps}
    mp_shallow = {
        "max_depth": 2,
        "min_child_samples": 20,
        "reg_lambda": 12.0,
        "learning_rate": 0.03,
        "n_estimators": 60,
    }
    return [
        BacktestConfig(anchor_mode="fixed_prior", model_family="zero", **kw),
        BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=60.0, model_family="ridge_ecm", **kw),
        BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=120.0, model_family="ridge_ecm", **kw),
        BacktestConfig(anchor_mode="kalman_tvp", anchor_halflife=120.0, model_family="ridge_ecm", **kw),
        BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=120.0, model_family="huber", **kw),
        BacktestConfig(
            anchor_mode="ewls_ecm", anchor_halflife=120.0,
            model_family="lgbm_huber_shallow", model_params=mp_shallow, **kw,
        ),
    ]


def _evaluate_robustness_bundle(
    b_id: BenchmarkId,
    panel_df: pd.DataFrame,
    wf_res: NestedWFResult,
    fast: bool,
    *,
    is_curve_proxy: bool = False,
) -> Dict[str, Any]:
    """Compute sensitivity, bootstraps, stress, friction, own-config rand WF & gates."""
    rec_cfg = wf_res.recommended_config or BacktestConfig()
    param_x, param_y = select_forecast_sensitivity_axes(rec_cfg)
    sens_kw = build_fast_sensitivity_kwargs(rec_cfg, param_x, param_y) if fast else {}
    sens_res = run_parameter_sensitivity_2d(
        panel_df, b_id, rec_cfg, param_x, param_y, **sens_kw
    )
    det = wf_res.detail_df
    n_boot = 200 if fast else 1000
    loss_boot = run_paired_loss_bootstrap(det["error_bps"], det["rw_error_bps"], n_bootstrap=n_boot)
    pnl_boot = run_pnl_bootstrap(det["net_pnl_bps"], n_bootstrap=n_boot)
    stress_res = run_regime_and_scenario_stress(det, panel_df, b_id)
    cost_bps = float(rec_cfg.cost_bps if rec_cfg.cost_bps is not None else BENCHMARK_SPECS[b_id].default_spread_cost_bps)
    friction_res = run_friction_stress_sweep(det, cost_bps, n_trials=wf_res.total_trading_trials)
    rand_wf = run_multiple_randomized_backtests(
        {b_id: panel_df}, {b_id: rec_cfg}, n_draws=12 if fast else 60
    )
    decision = evaluate_promotion_gates(
        wf_res, sens_res, loss_boot, stress_res, rand_wf_res=rand_wf, is_curve_proxy=is_curve_proxy,
    )
    return {
        "status": wf_res.data_status.value, "is_curve_proxy": bool(is_curve_proxy),
        "wf_res": wf_res, "sens_res": sens_res,
        "loss_boot": loss_boot, "pnl_boot": pnl_boot, "stress_res": stress_res,
        "friction_res": friction_res, "rand_wf": rand_wf, "decision": decision, "rec_cfg": rec_cfg,
    }


def _run_benchmark_audit(
    b_id: BenchmarkId,
    panel_df: Optional[pd.DataFrame],
    *,
    cv_mode: str = "expanding",
    outer_splits: int = 5,
    inner_splits: int = 3,
    fast: bool = False,
    lead_lag_screen: bool = False,
    is_curve_proxy: bool = False,
    panel_status: Optional[DataStatus] = None,
    warnings: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Run nested WF optimization, own-config randomized WF, and full audit for one benchmark."""
    if panel_df is None or panel_df.empty or len(panel_df) < 40:
        reasons = list(warnings or []) or ["DataStatus.UNAVAILABLE: insufficient canonical/cached history."]
        decision = PromotionDecision(
            benchmark_id=b_id, approved=False, overall_status=GateStatus.UNAVAILABLE,
            gates={}, reasons=reasons,
        )
        return {"status": DataStatus.UNAVAILABLE.value, "is_curve_proxy": bool(is_curve_proxy), "decision": decision}

    cands = _build_fast_grid(b_id) if fast else None
    wf_res = run_nested_walk_forward_optimization(
        panel_df, b_id, outer_splits=outer_splits, inner_splits=inner_splits,
        cv_mode=cv_mode, candidate_configs=cands,
        lead_lag_screen=lead_lag_screen, is_curve_proxy=is_curve_proxy, panel_status=panel_status,
    )
    if wf_res.data_status == DataStatus.UNAVAILABLE or wf_res.oos_summary is None:
        decision = evaluate_promotion_gates(
            wf_res, None, None, None, rand_wf_res=None, is_curve_proxy=is_curve_proxy
        )
        return {"status": DataStatus.UNAVAILABLE.value, "is_curve_proxy": bool(is_curve_proxy), "wf_res": wf_res, "decision": decision}
    return _evaluate_robustness_bundle(b_id, panel_df, wf_res, fast, is_curve_proxy=is_curve_proxy)


def _build_tearsheet_bundle(b_id: BenchmarkId, bundle: Dict[str, Any]) -> Dict[str, Any]:
    """Package audit bundle for export_fixing_html_tearsheet."""
    wf = bundle.get("wf_res")
    data_status = wf.data_status.value if wf is not None else str(bundle.get("status", DataStatus.UNAVAILABLE.value))
    return {
        "benchmark_id": b_id,
        "title": f"APAC Fixing Predictor Audit - {b_id.value}",
        "data_status": data_status,
        "summary": wf.oos_summary if wf is not None else None,
        "detail_df": wf.detail_df if wf is not None else pd.DataFrame(),
        "decision": bundle["decision"],
        "wf_res": wf,
        "is_curve_proxy": bool(bundle.get("is_curve_proxy", False)),
        "lead_lag_stability": wf.lead_lag_stability if wf is not None else {},
        "stress": bundle.get("stress_res") or {},
        "friction": bundle.get("friction_res") or {},
    }


def _snapshot_metrics(wf_res: NestedWFResult, sens_res: Dict[str, Any]) -> Dict[str, Any]:
    """Extract compact JSON-safe metrics snapshot for artifact store persistence."""
    s = wf_res.oos_summary
    plat = (sens_res or {}).get("skill_plateau", {})
    chr_p = (wf_res.christoffersen_90 or {}).get("p_value_ind")
    chr_val = round(float(chr_p), 6) if (chr_p is not None and math.isfinite(float(chr_p))) else None
    return {
        "n_oos_observations": int(wf_res.n_oos_observations),
        "is_curve_proxy": bool(wf_res.is_curve_proxy),
        "rmse_bps": round(float(s.rmse_bps), 4) if s else 0.0,
        "rmse_rw_bps": round(float(s.rmse_rw_bps), 4) if s else 0.0,
        "rmse_skill_vs_rw": round(float(wf_res.oos_skill_vs_rw), 6),
        "mae_bps": round(float(s.mae_bps), 4) if s else 0.0,
        "coverage_90_pct": round(float(s.coverage_90_pct), 2) if s else 0.0,
        "christoffersen_p_ind": chr_val,
        "winkler_90_bps": round(float(wf_res.winkler_90_bps), 4),
        "cw_p_value": round(float((wf_res.cw_vs_rw or {}).get("p_value_one_sided", 1.0)), 6),
        "spa_p_value": round(float((wf_res.spa_vs_rw or {}).get("p_value", 1.0)), 6),
        "cscv_loss_pbo": round(float((wf_res.loss_pbo or {}).get("pbo", 1.0)), 6),
        "plateau_score": round(float(plat.get("plateau_score", 0.0)), 4),
    }


def _format_intraday_status(notes: Dict[str, Any]) -> str:
    """Format concise live Bloomberg bdp pass-through status string."""
    if bool(notes.get("intraday_live")):
        bps = float(notes.get("intraday_applied_bps", 0.0))
        cap = " CAP" if bool(notes.get("intraday_was_capped")) else ""
        return f"LIVE ({bps:+.2f} bps{cap})"
    return "OFFLINE (0.00 bps)"


def _render_live_row(b_str: str, res: Dict[str, Any]) -> List[str]:
    """Format one row of the live prediction ASCII table."""
    spec = BENCHMARK_SPECS[BenchmarkId(b_str)]
    notes = res.get("microstructure_notes") or {}
    status = str(res.get("data_status", "UNAVAILABLE"))
    if hasattr(res.get("data_status"), "value"):
        status = res["data_status"].value
    ci80 = (
        f"[{res['ci_80_lower']:.4f}%, {res['ci_80_upper']:.4f}%]"
        if res.get("ci_80_lower") is not None
        else "N/A"
    )
    return [
        b_str,
        status,
        f"{res['predicted_fixing']:.4f}%",
        f"{res['anchor_rate']:.4f}%",
        f"{res['ml_spread_adjustment']*100:+.2f} bps",
        _format_intraday_status(notes),
        f"{res['vwap_observed']:.4f}%" if res.get("vwap_observed") is not None else "N/A",
        f"{res['vwap_weight']*100:.1f}%",
        ci80,
        f"[{res['ci_90_lower']:.4f}%, {res['ci_90_upper']:.4f}%]",
        f"[{res['ci_99_lower']:.4f}%, {res['ci_99_upper']:.4f}%]",
        f"{res['uncertainty_std']*100:.2f} bps",
        f"{spec.publication_time_local} {spec.currency}",
    ]


def _echo_live_waterfall(b_str: str, res: Dict[str, Any]) -> None:
    """Print Stage 1-3 waterfall, intraday bdp status, and HIBOR_1M 30d window summary."""
    notes = res.get("microstructure_notes") or {}
    intraday_txt = _format_intraday_status(notes)
    click.echo(
        f"  [{b_str}] Waterfall: Anchor={res['anchor_rate']:.4f}% "
        f"(Policy={notes.get('policy_contribution', 0.0):.4f}%, "
        f"SOFR={notes.get('sofr_contribution', 0.0):.4f}%, "
        f"CIP={notes.get('cip_contribution', 0.0):.4f}%) "
        f"-> Stage2 ML={res['ml_spread_adjustment']*100:+.2f} bps "
        f"-> Intraday={intraday_txt} "
        f"-> VWAP Wt={res['vwap_weight']*100:.1f}% -> Forecast={res['predicted_fixing']:.4f}%"
    )
    t_cnt = float(notes.get("fwd30_turn_count", 0.0) or 0.0)
    p_sum = float(notes.get("fwd30_turn_prior_bps_sum", 0.0) or 0.0)
    r_del = float(notes.get("fwd30_turn_roll_delta_bps", 0.0) or 0.0)
    f_cnt = float(notes.get("fwd30_fomc_count", 0.0) or 0.0)
    if b_str == BenchmarkId.HIBOR_1M.value or any(abs(v) > 1e-9 for v in (t_cnt, p_sum, r_del, f_cnt)):
        click.echo(
            f"  [{b_str}] Fwd30d [T,T+30d]: turns={t_cnt:.0f}, "
            f"turn_prior_sum={p_sum:+.2f} bps, roll_delta={r_del:+.2f} bps, fomc={f_cnt:.0f}"
        )


def _echo_backtest_summary(summary: BacktestSummaryMetrics) -> None:
    """Print structured backtest KPI summary table."""
    if summary.is_curve_proxy:
        click.echo(f"\nWARNING [{summary.benchmark_id.value}]: {_PROXY_BANNER}")
    rows = [
        ["Benchmark", f"{summary.benchmark_id.value} ({summary.cv_mode}, purge={summary.purge_gap})"],
        ["Data Integrity", _PROXY_BANNER if summary.is_curve_proxy else ("CANONICAL" if summary.data_status == DataStatus.VALID else f"DEGRADED ({summary.data_status.value})")],
        ["Sample Size", f"{summary.n_observations} days (trades={summary.n_trades})"],
        ["RMSE", f"{summary.rmse_bps:.2f} bps"],
        ["MAE", f"{summary.mae_bps:.2f} bps"],
        ["RW RMSE", f"{summary.rmse_rw_bps:.2f} bps"],
        ["Skill vs RW", f"{summary.rmse_skill_vs_rw * 100:+.2f}%"],
        ["Directional Hit Ratio", f"{summary.hit_ratio_pct:.1f}%"],
        ["80% CI Coverage", f"{summary.coverage_80_pct:.1f}%"],
        ["90% CI Coverage", f"{summary.coverage_90_pct:.1f}%"],
        ["99% CI Coverage", f"{summary.coverage_99_pct:.1f}%"],
        ["Winkler 90", f"{summary.winkler_90_bps:.2f} bps"],
        ["Gross / Net PnL", f"{summary.gross_pnl_bps:+.2f} / {summary.net_pnl_bps:+.2f} bps"],
        ["Sharpe (ddof=1)", f"{summary.sharpe_ratio:.2f}"],
        ["Max Drawdown", f"{summary.max_drawdown_bps:.2f} bps"],
        ["Month-End MAE", f"{summary.month_end_mae_bps:.2f} bps"],
        ["Quarter-End MAE", f"{summary.quarter_end_mae_bps:.2f} bps"],
        ["Normal Day MAE", f"{summary.normal_mae_bps:.2f} bps"],
    ]
    click.echo("\n=== OUT-OF-SAMPLE BACKTEST SUMMARY ===")
    click.echo(_format_ascii_table(["Metric", "Result"], rows))


def _echo_optimize_bundle(b_id: BenchmarkId, bundle: Dict[str, Any]) -> None:
    """Print OOS metrics and gate table for one optimized benchmark."""
    decision: PromotionDecision = bundle["decision"]
    if bundle.get("is_curve_proxy"):
        click.echo(f"\nWARNING [{b_id.value}]: {_PROXY_BANNER}")
    wf_opt = bundle.get("wf_res")
    if bundle.get("status") == DataStatus.UNAVAILABLE.value or wf_opt is None or wf_opt.oos_summary is None:
        click.echo(f"\n[{b_id.value}] Status: {decision.overall_status.value} — {'; '.join(decision.reasons)}")
        return
    wf: NestedWFResult = wf_opt
    s = wf.oos_summary
    plat = bundle["sens_res"].get("skill_plateau", {})
    chr_p = (wf.christoffersen_90 or {}).get("p_value_ind")
    chr_txt = f"{float(chr_p):.4f}" if (chr_p is not None and math.isfinite(float(chr_p))) else "N/A"
    p_worse = float((bundle.get("loss_boot") or {}).get("prob_worse_than_bench", 1.0))
    ll_surv = (wf.lead_lag_stability or {}).get("surviving_leaders") or []
    ll_txt = ", ".join(str(x) for x in ll_surv) if ll_surv else ("None (local-only)" if (wf.lead_lag_stability or {}).get("n_folds") else "Off")
    kpi_rows = [
        ["OOS Obs / Folds", f"{wf.n_oos_observations} / {wf.n_outer_folds}"],
        ["OOS RMSE / RW RMSE", f"{s.rmse_bps:.2f} / {s.rmse_rw_bps:.2f} bps"],
        ["OOS MAE / Skill vs RW", f"{s.mae_bps:.2f} bps / {wf.oos_skill_vs_rw * 100:+.2f}%"],
        ["Boot P(Worse) / Retention", f"{p_worse:.3f} / {wf.is_to_oos_retention:.2f}"],
        ["90% CI Cov / Christ. p_ind", f"{s.coverage_90_pct:.1f}% / {chr_txt}"],
        ["Winkler90 / CW / SPA", f"{wf.winkler_90_bps:.2f} / {wf.cw_vs_rw.get('p_value_one_sided', 1.0):.4f} / {wf.spa_vs_rw.get('p_value', 1.0):.4f}"],
        ["CSCV Loss PBO / Plateau", f"{wf.loss_pbo.get('pbo', 1.0):.3f} / {plat.get('plateau_score', 0.0):.3f}"],
        ["LeadLag Surviving", ll_txt],
        ["Rec. Config", f"{bundle['rec_cfg'].anchor_mode} + {bundle['rec_cfg'].model_family}"],
    ]
    click.echo(f"\n=== OPTIMIZATION AUDIT: {b_id.value} ({decision.overall_status.value}) ===")
    click.echo(_format_ascii_table(["Metric", "Value"], kpi_rows))
    gate_rows = [
        [name, str(g.get("value")), str(g.get("threshold")), str(g.get("status")), str(g.get("detail"))]
        for name, g in decision.gates.items()
    ]
    click.echo(_format_ascii_table(["Gate", "Value", "Threshold", "Status", "Detail"], gate_rows))


def _echo_stress_slice_table(title: str, slices: Dict[str, Dict[str, Any]]) -> None:
    """Print stress regime or subgroup slice table if non-empty."""
    if not slices:
        return
    rows = [
        [
            lbl,
            str(m.get("n_obs", 0)),
            f"{float(m.get('mae_bps', 0.0)):.2f}",
            f"{float(m.get('rmse_bps', 0.0)):.2f}",
            f"{float(m.get('rmse_skill_vs_rw', 0.0)) * 100:+.1f}%",
            f"{float(m.get('coverage_90_pct', 0.0)):.1f}%",
            f"{float(m.get('net_pnl_bps', 0.0)):+.1f}",
        ]
        for lbl, m in slices.items()
    ]
    click.echo(f"\n--- {title} ---")
    click.echo(_format_ascii_table(["Slice", "N", "MAE", "RMSE", "Skill", "Cov90", "NetPnL"], rows))


def _echo_friction_table(friction: Dict[str, Any]) -> None:
    """Print 0x-5x execution friction sweep and break-even bps."""
    be = friction.get("breakeven_cost_bps")
    be_txt = f"{float(be):.3f} bps" if be is not None else "N/A (gross <= 0)"
    rows = [
        [
            f"{float(r['multiplier']):.1f}x",
            f"{float(r['cost_bps']):.2f}",
            f"{float(r['net_pnl_bps']):+.1f}",
            f"{float(r['sharpe_ratio']):.2f}",
            f"{float(r['dsr']):.3f}",
            f"{float(r['max_drawdown_bps']):.1f}",
        ]
        for r in friction.get("sweep", [])
    ]
    click.echo(f"\n--- Friction Stress Sweep (Break-even: {be_txt}) ---")
    click.echo(_format_ascii_table(["Mult", "Cost(bps)", "NetPnL", "Sharpe", "DSR", "MaxDD"], rows))


@click.group()
def cli() -> None:
    """APAC Short-Term Rates Real-Time Fixing Predictor CLI."""


@cli.command("backfill")
@click.option("--benchmark", "-b", type=click.Choice([b.value for b in BenchmarkId] + ["ALL"]), default="ALL")
@click.option("--start", default="2020-01-01", help="Start date (YYYY-MM-DD)")
@click.option("--end", default=None, help="End date (YYYY-MM-DD, defaults to today)")
@click.option("--include-bbg", is_flag=True, help="Attempt optional Bloomberg xbbg merge")
def backfill(benchmark: str, start: str, end: Optional[str], include_bbg: bool) -> None:
    """Backfill FRED (SOFR/DFF/RRPONTSYD/WTREGEN), CNRR007/USD-OIS, CSVs, HKMA/MAS/BOT (+ BBG)."""
    dao = UnifiedFixingDAO()
    start_d = _parse_iso_date(start, datetime.date(2020, 1, 1))
    end_d = _parse_iso_date(end, datetime.date.today())
    rows: List[List[str]] = []
    for b_id in _resolve_benchmarks(benchmark):
        res = dao.backfill(b_id, start_d, end_d, include_bbg=include_bbg)
        n_rows = int(len(res.data)) if res.data is not None else 0
        warns = "; ".join(w.message for w in res.warnings) if res.warnings else "None"
        rows.append([b_id.value, res.status.value, str(n_rows), str(res.source), warns])
    click.echo(_format_ascii_table(["Benchmark", "Status", "Rows", "Source", "Warnings"], rows))


@cli.command("live")
@click.option("--benchmark", "-b", type=click.Choice([b.value for b in BenchmarkId] + ["ALL"]), default="ALL")
@click.option("--json-out", is_flag=True, help="Output predictions in JSON format")
def live(benchmark: str, json_out: bool) -> None:
    """Generate real-time fixing predictions with intraday bdp, DataStatus, CIs, and waterfall."""
    predictor = RealTimeFixingPredictor()
    now = datetime.datetime.now()
    results = {
        b.value: predictor.predict(b, now, auto_fit=True, include_intraday_live=True).model_dump()
        for b in _resolve_benchmarks(benchmark)
    }
    if json_out:
        click.echo(json.dumps(results, indent=2, default=str))
        return
    headers = [
        "Benchmark", "Status", "Forecast", "Anchor", "ML Dev", "Intraday Live", "Obs VWAP",
        "VWAP Wt", "80% CI", "90% CI", "99% CI", "Sigma", "Publication",
    ]
    rows = [_render_live_row(b_str, res) for b_str, res in results.items()]
    click.echo(f"\n=== APAC RATES REAL-TIME FIXING PREDICTOR ({now.strftime('%Y-%m-%d %H:%M:%S')}) ===")
    click.echo(_format_ascii_table(headers, rows))
    for b_str, res in results.items():
        if str(res.get("data_status", "")).endswith("UNAVAILABLE"):
            click.echo(f"  [{b_str}] UNAVAILABLE: {'; '.join(res.get('warnings', []))}")
        else:
            _echo_live_waterfall(b_str, res)


@cli.command("backtest")
@click.option("--benchmark", "-b", type=click.Choice([b.value for b in BenchmarkId]), default="HIBOR_ON")
@click.option("--days", "-d", default=365, type=int, help="Lookback calendar days")
@click.option("--cv-mode", type=click.Choice(["expanding", "rolling", "kfold"]), default="expanding")
@click.option("--splits", default=5, type=int, help="Number of purged CV folds")
@click.option("--cost-bps", default=None, type=float, help="Execution spread cost per trade (bps)")
@click.option("--model-family", default="ridge_ecm", help="Stage 2 residual model family")
@click.option("--anchor-mode", default="ewls_ecm", help="Stage 1 anchor mode")
@click.option("--threshold-bps", default=1.5, type=float, help="Trading execution threshold (bps)")
@click.option("--allow-curve-proxy", is_flag=True, help="Allow OIS front-pillar proxy (DEGRADED / RESEARCH ONLY)")
@click.option("--lead-lag-screen", is_flag=True, help="Enable fold-local Granger/VECM + BH-FDR leader screening")
def backtest(
    benchmark: str,
    days: int,
    cv_mode: str,
    splits: int,
    cost_bps: Optional[float],
    model_family: str,
    anchor_mode: str,
    threshold_bps: float,
    allow_curve_proxy: bool,
    lead_lag_screen: bool,
) -> None:
    """Run purged walk-forward or k-fold out-of-sample backtest."""
    b_id = BenchmarkId(benchmark)
    end_d = datetime.date.today()
    start_d = end_d - datetime.timedelta(days=days)
    cfg = BacktestConfig(
        cv_mode=cv_mode,
        n_splits=splits,
        cost_bps=cost_bps,
        model_family=model_family,
        anchor_mode=anchor_mode,
        trade_threshold_bps=threshold_bps,
        allow_curve_proxy=allow_curve_proxy,
        lead_lag_screen=lead_lag_screen,
    )
    summary, _ = FixingBacktester(trade_threshold_bps=threshold_bps).run_backtest(
        b_id, start_d, end_d, config=cfg
    )
    if summary.data_status == DataStatus.UNAVAILABLE:
        click.echo(f"DataStatus.UNAVAILABLE for {b_id.value} ({start_d} to {end_d}).")
        return
    _echo_backtest_summary(summary)


def _maybe_promote_benchmark(
    b_id: BenchmarkId,
    bundle: Dict[str, Any],
    start_d: datetime.date,
    end_d: datetime.date,
    promote: bool,
    force: bool,
) -> None:
    """Persist calibrated benchmark config if --promote is set, canonical, and gates pass."""
    if not promote:
        return
    wf_res = bundle.get("wf_res")
    if bundle.get("is_curve_proxy") or (wf_res is not None and wf_res.is_curve_proxy):
        click.echo(f"  Promotion blocked ({b_id.value}): {_PROXY_BANNER}")
        return
    if wf_res is None or wf_res.data_status != DataStatus.VALID:
        st_lbl = wf_res.data_status.value if wf_res is not None else str(bundle.get("status", DataStatus.UNAVAILABLE.value))
        click.echo(f"  Promotion blocked ({b_id.value}): DataStatus={st_lbl} (requires VALID)")
        return
    decision: PromotionDecision = bundle["decision"]
    if decision.approved or force:
        saved = save_calibrated_params(
            b_id, bundle["rec_cfg"], decision, _snapshot_metrics(wf_res, bundle["sens_res"]),
            data_range={"start": start_d.isoformat(), "end": end_d.isoformat()},
            lead_lag_stability=wf_res.lead_lag_stability,
            is_curve_proxy=False,
            path=DEFAULT_PARAMS_PATH, force=force,
        )
        click.echo(f"  Promotion write ({b_id.value}): saved={saved} -> {DEFAULT_PARAMS_PATH}")
    else:
        click.echo(f"  Promotion skipped ({b_id.value}): status={decision.overall_status.value}")


def _echo_multi_portfolio_rand_wf(
    panels: Dict[BenchmarkId, pd.DataFrame],
    rec_cfgs: Dict[BenchmarkId, BacktestConfig],
    fast: bool,
) -> None:
    """Print informational multi-benchmark randomized WF summary using each benchmark's rec_cfg."""
    if len(rec_cfgs) < 2:
        return
    multi = run_multiple_randomized_backtests(panels, rec_cfgs, n_draws=12 if fast else 60)
    rows = [[
        ",".join(b.value for b in rec_cfgs),
        str(multi.get("n_draws_valid", 0)),
        f"{float(multi.get('median_rmse_skill', 0.0)) * 100:+.2f}%",
        f"{float(multi.get('pct_beats_rw', 0.0)):.1%}",
        f"{float(multi.get('median_sharpe', 0.0)):.2f}",
    ]]
    click.echo("\n=== INFORMATIONAL MULTI-BENCHMARK PORTFOLIO RANDOMIZED WF ===")
    click.echo(_format_ascii_table(["Benchmarks", "Draws", "Median Skill", "Pct Beats RW", "Median Sharpe"], rows))


@cli.command("optimize")
@click.option("--benchmark", "-b", type=click.Choice([b.value for b in BenchmarkId] + ["ALL"]), default="ALL")
@click.option("--cv-mode", type=click.Choice(["expanding", "rolling", "kfold"]), default="expanding")
@click.option("--outer-splits", default=5, type=int, help="Outer CV folds")
@click.option("--inner-splits", default=3, type=int, help="Inner CV folds")
@click.option("--days", "-d", default=1500, type=int, help="Historical lookback calendar days")
@click.option("--fast", is_flag=True, help="Compact 6-config grid, 200 bootstrap reps, 12 randomized draws")
@click.option("--promote", is_flag=True, help="Persist passing benchmark configs to JSON artifact store")
@click.option("--force", is_flag=True, help="Allow overwriting existing promoted config")
@click.option("--out-dir", default=None, help="Optional directory to export HTML5 tearsheets per benchmark")
@click.option("--allow-curve-proxy", is_flag=True, help="Allow OIS front-pillar proxy (DEGRADED / RESEARCH ONLY)")
@click.option("--lead-lag-screen", is_flag=True, help="Enable fold-local Granger/VECM + BH-FDR leader screening")
def optimize(
    benchmark: str, cv_mode: str, outer_splits: int, inner_splits: int,
    days: int, fast: bool, promote: bool, force: bool, out_dir: Optional[str],
    allow_curve_proxy: bool, lead_lag_screen: bool,
) -> None:
    """Run nested walk-forward optimization, anti-overfitting audit, and promotion gates."""
    dao = UnifiedFixingDAO()
    end_d = datetime.date.today()
    start_d = end_d - datetime.timedelta(days=days)
    elig_panels: Dict[BenchmarkId, pd.DataFrame] = {}
    elig_cfgs: Dict[BenchmarkId, BacktestConfig] = {}
    for b_id in _resolve_benchmarks(benchmark):
        p_res = dao.load_historical_panel(
            b_id, start_d, end_d, policy=AccessPolicy.BACKTEST, allow_curve_proxy=allow_curve_proxy,
        )
        warns = [w.message for w in p_res.warnings]
        panel_df = p_res.data if p_res.status != DataStatus.UNAVAILABLE else None
        is_proxy = _is_panel_curve_proxy(p_res, panel_df)
        bundle = _run_benchmark_audit(
            b_id, panel_df, cv_mode=cv_mode, outer_splits=outer_splits,
            inner_splits=inner_splits, fast=fast,
            lead_lag_screen=lead_lag_screen, is_curve_proxy=is_proxy,
            panel_status=p_res.status, warnings=warns,
        )
        _echo_optimize_bundle(b_id, bundle)
        _maybe_promote_benchmark(b_id, bundle, start_d, end_d, promote, force)
        if bundle.get("status") == DataStatus.VALID.value and panel_df is not None and not is_proxy:
            elig_panels[b_id] = panel_df
            elig_cfgs[b_id] = bundle["rec_cfg"]
        if out_dir is not None:
            dest = export_fixing_html_tearsheet(_build_tearsheet_bundle(b_id, bundle), Path(out_dir) / f"fixing_{b_id.value.lower()}_tearsheet.html")
            click.echo(f"  Exported tearsheet -> {dest}")
    _echo_multi_portfolio_rand_wf(elig_panels, elig_cfgs, fast)


@cli.command("stress")
@click.option("--benchmark", "-b", type=click.Choice([b.value for b in BenchmarkId]), default="HIBOR_ON")
@click.option("--days", "-d", default=1500, type=int, help="Historical lookback calendar days")
@click.option("--cost-bps", default=None, type=float, help="Base cost per trade in bps")
def stress(benchmark: str, days: int, cost_bps: Optional[float]) -> None:
    """Run causal HMM regime, calendar turn, LERS corridor, and 0x-5x friction stress."""
    b_id = BenchmarkId(benchmark)
    dao = UnifiedFixingDAO()
    end_d = datetime.date.today()
    start_d = end_d - datetime.timedelta(days=days)
    panel_res = dao.load_historical_panel(b_id, start_d, end_d, policy=AccessPolicy.BACKTEST)
    if panel_res.status == DataStatus.UNAVAILABLE or panel_res.data is None or panel_res.data.empty:
        click.echo(f"DataStatus.UNAVAILABLE for {b_id.value} stress test.")
        return
    cfg = BacktestConfig(cost_bps=cost_bps)
    summary, detail_df = FixingBacktester().run_backtest_on_frame(
        panel_res.data, b_id, cfg, panel_status=panel_res.status
    )
    if summary.data_status == DataStatus.UNAVAILABLE or detail_df.empty:
        click.echo(f"DataStatus.UNAVAILABLE for {b_id.value} backtest window.")
        return
    stress_res = run_regime_and_scenario_stress(detail_df, panel_res.data, b_id)
    eff_cost = float(cost_bps if cost_bps is not None else BENCHMARK_SPECS[b_id].default_spread_cost_bps)
    friction_res = run_friction_stress_sweep(detail_df, eff_cost)
    _echo_stress_slice_table("HMM Volatility Regimes", stress_res.get("hmm_regimes", {}))
    _echo_stress_slice_table("Calendar & Turn Subgroups", stress_res.get("calendar_subgroups", {}))
    _echo_stress_slice_table("HKD LERS Corridor & AggBal", stress_res.get("lers_corridor", {}))
    _echo_stress_slice_table("Macro Windows", stress_res.get("macro_windows", {}))
    _echo_friction_table(friction_res)


@cli.command("export-tearsheet")
@click.option("--benchmark", "-b", type=click.Choice([b.value for b in BenchmarkId]), default="HIBOR_ON")
@click.option("--out", "out_path", default="outputs/fixing_hibor_on_tearsheet.html", help="Destination HTML path")
@click.option("--days", "-d", default=1500, type=int, help="Historical lookback calendar days")
@click.option("--fast", is_flag=True, help="Use compact 6-config grid for faster generation")
def export_tearsheet(benchmark: str, out_path: str, days: int, fast: bool) -> None:
    """Run optimization/robustness bundle and export standalone HTML5 tearsheet."""
    b_id = BenchmarkId(benchmark)
    dao = UnifiedFixingDAO()
    end_d = datetime.date.today()
    start_d = end_d - datetime.timedelta(days=days)
    p_res = dao.load_historical_panel(b_id, start_d, end_d, policy=AccessPolicy.BACKTEST)
    warns = [w.message for w in p_res.warnings]
    panel_df = p_res.data if p_res.status != DataStatus.UNAVAILABLE else None
    bundle = _run_benchmark_audit(
        b_id, panel_df, cv_mode="expanding", outer_splits=5, inner_splits=3,
        fast=fast, panel_status=p_res.status, warnings=warns,
    )
    dest = export_fixing_html_tearsheet(_build_tearsheet_bundle(b_id, bundle), Path(out_path))
    click.echo(f"Exported HTML5 tearsheet -> {dest}")


@cli.command("fit")
@click.option("--days", "-d", default=180, help="Lookback window for training in days")
def fit(days: int) -> None:
    """Fit or recalibrate Stage 1-2 PIT models on historical data (backward-compatible)."""
    predictor = RealTimeFixingPredictor()
    end_date = datetime.date.today()
    start_date = end_date - datetime.timedelta(days=days)
    click.echo(f"Calibrating PIT residual models across APAC benchmarks ({start_date} to {end_date})...")
    importances = predictor.train_models(start_date=start_date, end_date=end_date)
    for b, imp in importances.items():
        click.echo(f"\n--- Feature Importances for {b.value} ---")
        rows = [[k, f"{v*100:.1f}%"] for k, v in imp.items()]
        click.echo(_format_ascii_table(["Feature", "Importance"], rows))


if __name__ == "__main__":
    cli()
