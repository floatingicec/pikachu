"""
Versioned Atomic JSON Artifact Store & Standalone HTML5 Audit Tearsheet Generator
for APAC Rates Fixing Predictor (zero pickle serialization).
"""

from __future__ import annotations

import datetime as dt
import html
import json
import logging
import math
import os
import subprocess
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union

import numpy as np
import pandas as pd

from src.pricing.rates.fixing_predictor.backtester import BacktestConfig
from src.pricing.rates.fixing_predictor.types import BenchmarkId, GateStatus, PromotionDecision

logger = logging.getLogger(__name__)

_PROJECT_ROOT: Path = Path(__file__).resolve().parents[4]
DEFAULT_PARAMS_PATH: Path = _PROJECT_ROOT / "config" / "fixing_predictor_params.json"
_SCHEMA_VERSION = 1

_TEARSHEET_CSS = (
    "body{margin:0;padding:24px;background:#0b1220;color:#e2e8f0;"
    "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;}"
    ".wrap{max-width:1180px;margin:0 auto;}h1{margin:0 0 6px;font-size:22px;color:#f8fafc;}"
    "h2{margin:24px 0 10px;font-size:15px;color:#93c5fd;border-bottom:1px solid #1e293b;padding-bottom:6px;}"
    ".meta{color:#94a3b8;font-size:12px;margin-bottom:14px;}"
    ".grid{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;}"
    ".card{background:#111827;border:1px solid #1f2937;border-radius:8px;padding:12px;}"
    ".card .k{font-size:11px;color:#94a3b8;text-transform:uppercase;}"
    ".card .v{font-size:18px;font-weight:700;margin-top:4px;color:#f8fafc;}"
    ".pill{display:inline-block;padding:2px 9px;border-radius:999px;font-size:11px;font-weight:700;}"
    ".pill-pass{background:#065f46;color:#a7f3d0;}.pill-caution{background:#78350f;color:#fde68a;}"
    ".pill-fail{background:#7f1d1d;color:#fecaca;}.pill-unavailable{background:#334155;color:#cbd5e1;}"
    "table{width:100%;border-collapse:collapse;font-size:12px;margin-top:8px;background:#111827;}"
    "th,td{border:1px solid #1f2937;padding:6px 8px;text-align:center;}"
    "th{background:#1e293b;color:#e2e8f0;}.left{text-align:left;}"
    ".svg-box{width:100%;height:auto;background:#111827;border:1px solid #1f2937;border-radius:8px;margin-top:8px;}"
    "@media(max-width:760px){.grid{grid-template-columns:repeat(2,1fr);}}"
)


def _resolve_git_sha() -> str:
    """Resolve current short git SHA defensively with 'unknown' fallback."""
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(_PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        sha = proc.stdout.strip()
        return sha if (proc.returncode == 0 and sha) else "unknown"
    except Exception:
        return "unknown"


def _to_json_safe(obj: Any) -> Any:
    """Recursively sanitize dicts/lists/scalars/numpy objects for strict JSON serialization."""
    if obj is None or isinstance(obj, (bool, str, int)):
        return obj
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, (float, np.floating)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.ndarray):
        return [_to_json_safe(x) for x in obj.tolist()]
    if isinstance(obj, (dt.datetime, dt.date, pd.Timestamp)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): _to_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_json_safe(x) for x in obj]
    return str(obj)


def _read_json_root(target: Path) -> Dict[str, Any]:
    """Read existing JSON params store or return empty dict on absence/corruption."""
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logger.warning("Failed reading existing artifact store %s: %s", target, exc)
        return {}


def _resolve_is_curve_proxy(
    decision: PromotionDecision,
    metrics_snapshot: Dict[str, Any],
    is_curve_proxy: Optional[bool],
) -> bool:
    """Determine whether benchmark entry derives from a curve-proxy series."""
    di = (decision.gates or {}).get("data_integrity") or {}
    gate_proxy = str(di.get("value", "")).upper() == "CURVE_PROXY_RESEARCH_ONLY"
    snap_proxy = bool(isinstance(metrics_snapshot, dict) and metrics_snapshot.get("is_curve_proxy"))
    return bool(is_curve_proxy) or snap_proxy or gate_proxy


def _build_benchmark_entry(
    benchmark_id: BenchmarkId,
    config: BacktestConfig,
    decision: PromotionDecision,
    metrics_snapshot: Dict[str, Any],
    data_range: Optional[Dict[str, Any]],
    now_utc: str,
    *,
    is_curve_proxy: bool = False,
    lead_lag_stability: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build JSON-safe benchmark parameter and gate audit payload."""
    git_sha = _resolve_git_sha()
    eff_promoted = False if is_curve_proxy else bool(decision.approved)
    return _to_json_safe({
        "benchmark_id": benchmark_id.value,
        "schema_version": _SCHEMA_VERSION,
        "updated_utc": now_utc,
        "git_sha": git_sha,
        "model_version": f"v{_SCHEMA_VERSION}-{git_sha}",
        "data_range": data_range or {},
        "is_curve_proxy": bool(is_curve_proxy),
        "promoted": eff_promoted,
        "overall_status": decision.overall_status.value,
        "config": config.model_dump(),
        "gates": decision.gates,
        "reasons": decision.reasons,
        "lead_lag_stability": lead_lag_stability or {},
        "metrics": metrics_snapshot,
    })


def save_calibrated_params(
    benchmark_id: BenchmarkId,
    config: BacktestConfig,
    decision: PromotionDecision,
    metrics_snapshot: Dict[str, Any],
    *,
    data_range: Optional[Dict[str, Any]] = None,
    lead_lag_stability: Optional[Dict[str, Any]] = None,
    is_curve_proxy: Optional[bool] = None,
    path: Path = DEFAULT_PARAMS_PATH,
    force: bool = False,
) -> bool:
    """Atomically persist calibrated parameters to JSON while protecting promoted PASS entries."""
    target = Path(path)
    root = _read_json_root(target)
    benchmarks = dict(root.get("benchmarks", {})) if isinstance(root.get("benchmarks"), dict) else {}
    existing = benchmarks.get(benchmark_id.value)
    eff_proxy = _resolve_is_curve_proxy(decision, metrics_snapshot, is_curve_proxy)
    eff_promoted = (not eff_proxy) and bool(decision.approved)
    if not force and isinstance(existing, dict) and existing.get("promoted") is True and not eff_promoted:
        logger.warning(
            "Preserving promoted %s config; refusing overwrite with non-promoted %s.",
            benchmark_id.value, decision.overall_status.value,
        )
        return False

    eff_ll = (
        lead_lag_stability
        if lead_lag_stability is not None
        else (metrics_snapshot.get("lead_lag_stability") if isinstance(metrics_snapshot, dict) else None)
    )
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    benchmarks[benchmark_id.value] = _build_benchmark_entry(
        benchmark_id, config, decision, metrics_snapshot, data_range, now_utc,
        is_curve_proxy=eff_proxy, lead_lag_stability=eff_ll,
    )
    payload = _to_json_safe({"schema_version": _SCHEMA_VERSION, "updated_utc": now_utc, "benchmarks": benchmarks})
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f"{target.name}.tmp.{os.getpid()}")
    tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp_path, target)
    return True


def load_calibrated_params(
    benchmark_id: BenchmarkId,
    path: Path = DEFAULT_PARAMS_PATH,
) -> Optional[Dict[str, Any]]:
    """Load persisted JSON artifact entry for ``benchmark_id``, or None when absent."""
    root = _read_json_root(Path(path))
    benchmarks = root.get("benchmarks", root)
    if not isinstance(benchmarks, dict):
        return None
    entry = benchmarks.get(benchmark_id.value)
    return entry if isinstance(entry, dict) else None


def _pill_html(status: Any) -> str:
    """Render escaped CSS status badge pill."""
    raw = str(status.value if isinstance(status, GateStatus) else status).upper()
    cls = {
        "PASS": "pill-pass",
        "CAUTION": "pill-caution",
        "FAIL": "pill-fail",
    }.get(raw, "pill-unavailable")
    return f"<span class='pill {cls}'>{html.escape(raw)}</span>"


def _scale_svg_points(vals: Sequence[float], y_min: float, y_max: float, w: int, h: int, pad: int) -> str:
    """Map 1D float sequence into SVG polyline coordinate string."""
    n = len(vals)
    span_x = max(1, w - 2 * pad)
    span_y = max(1e-9, y_max - y_min)
    pts: List[str] = []
    for i, v in enumerate(vals):
        x = pad + (i / max(1, n - 1)) * span_x
        y = pad + (1.0 - (v - y_min) / span_y) * (h - 2 * pad)
        pts.append(f"{x:.1f},{y:.1f}")
    return " ".join(pts)


def _render_actual_pred_svg(detail_df: Optional[pd.DataFrame]) -> str:
    """Render inline SVG comparing actual vs. predicted fixing rates."""
    if (
        detail_df is None
        or detail_df.empty
        or not {"actual_fixing", "predicted_fixing"}.issubset(detail_df.columns)
    ):
        return "<p class='meta'>Actual vs. predicted series unavailable.</p>"
    paired = detail_df[["actual_fixing", "predicted_fixing"]].apply(pd.to_numeric, errors="coerce").dropna()
    if len(paired) < 2:
        return "<p class='meta'>Insufficient points for actual-vs-predicted chart.</p>"
    act = paired["actual_fixing"].to_numpy(dtype=float)
    pred = paired["predicted_fixing"].to_numpy(dtype=float)
    y_min = float(min(np.min(act), np.min(pred)))
    y_max = float(max(np.max(act), np.max(pred)))
    p_act = _scale_svg_points(act, y_min, y_max, 920, 210, 18)
    p_pred = _scale_svg_points(pred, y_min, y_max, 920, 210, 18)
    return (
        "<svg class='svg-box' viewBox='0 0 920 210' xmlns='http://www.w3.org/2000/svg'>"
        f"<polyline fill='none' stroke='#64748b' stroke-width='1.8' points='{p_act}'/>"
        f"<polyline fill='none' stroke='#38bdf8' stroke-width='2.0' points='{p_pred}'/>"
        "<text x='20' y='18' fill='#94a3b8' font-size='11'>Gray: Actual | Cyan: Predicted (%)</text>"
        "</svg>"
    )


def _render_cum_pnl_svg(detail_df: Optional[pd.DataFrame]) -> str:
    """Render inline SVG cumulative net PnL sparkline in basis points."""
    if detail_df is None or detail_df.empty or "net_pnl_bps" not in detail_df.columns:
        return "<p class='meta'>Cumulative PnL series unavailable.</p>"
    pnl = pd.to_numeric(detail_df["net_pnl_bps"], errors="coerce").fillna(0.0).to_numpy(dtype=float)
    if len(pnl) < 2:
        return "<p class='meta'>Insufficient points for cumulative PnL chart.</p>"
    cum = np.cumsum(pnl)
    y_min, y_max = float(min(0.0, np.min(cum))), float(max(0.0, np.max(cum)))
    pts = _scale_svg_points(cum, y_min, y_max, 920, 190, 18)
    stroke = "#34d399" if cum[-1] >= 0.0 else "#f87171"
    return (
        "<svg class='svg-box' viewBox='0 0 920 190' xmlns='http://www.w3.org/2000/svg'>"
        f"<polyline fill='none' stroke='{stroke}' stroke-width='2.2' points='{pts}'/>"
        "<text x='20' y='18' fill='#94a3b8' font-size='11'>Cumulative Net PnL (bps)</text>"
        "</svg>"
    )


def _render_kpi_html(summary: Any) -> str:
    """Render KPI summary cards from BacktestSummaryMetrics or dict."""
    if summary is None:
        return ""
    s = summary.model_dump() if hasattr(summary, "model_dump") else dict(summary)
    cards = [
        ("OOS RMSE (bps)", f"{float(s.get('rmse_bps', 0.0)):.2f}"),
        ("RW RMSE (bps)", f"{float(s.get('rmse_rw_bps', 0.0)):.2f}"),
        ("RMSE Skill vs RW", f"{float(s.get('rmse_skill_vs_rw', 0.0)):.1%}"),
        ("90% Coverage", f"{float(s.get('coverage_90_pct', 0.0)):.1f}%"),
        ("Winkler 90 (bps)", f"{float(s.get('winkler_90_bps', 0.0)):.2f}"),
        ("Net PnL (bps)", f"{float(s.get('net_pnl_bps', 0.0)):.1f}"),
        ("Ann. Sharpe", f"{float(s.get('sharpe_ratio', 0.0)):.2f}"),
        ("Max DD (bps)", f"{float(s.get('max_drawdown_bps', 0.0)):.1f}"),
    ]
    items = "".join(
        f"<div class='card'><div class='k'>{html.escape(k)}</div><div class='v'>{html.escape(v)}</div></div>"
        for k, v in cards
    )
    return f"<section><h2>Out-of-Sample KPI Summary</h2><div class='grid'>{items}</div></section>"


def _render_gates_html(decision: Any) -> str:
    """Render promotion gate statuses and reasons table."""
    if decision is None:
        return ""
    d = decision.model_dump() if hasattr(decision, "model_dump") else dict(decision)
    gates = d.get("gates") or {}
    rows = "".join(
        "<tr>"
        f"<td class='left'>{html.escape(str(name))}</td>"
        f"<td>{html.escape(str(g.get('value', '-')))}</td>"
        f"<td>{html.escape(str(g.get('threshold', '-')))}</td>"
        f"<td>{_pill_html(g.get('status', 'UNAVAILABLE'))}</td>"
        f"<td class='left'>{html.escape(str(g.get('detail', '')))}</td>"
        "</tr>"
        for name, g in gates.items()
    )
    reasons_html = "".join(f"<li>{html.escape(str(r))}</li>" for r in (d.get("reasons") or []))
    notes = f"<ul>{reasons_html}</ul>" if reasons_html else "<p class='meta'>All gates satisfied.</p>"
    return (
        "<section><h2>Promotion &amp; Overfitting Gates</h2>"
        "<table><thead><tr><th class='left'>Gate</th><th>Value</th><th>Threshold</th>"
        "<th>Status</th><th class='left'>Detail</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>{notes}</section>"
    )


def _render_slice_table_html(title: str, slices: Optional[Dict[str, Dict[str, Any]]]) -> str:
    """Render conditional regime or scenario slice table."""
    if not slices:
        return ""
    rows = "".join(
        "<tr>"
        f"<td class='left'>{html.escape(str(lbl))}</td>"
        f"<td>{int(m.get('n_obs', 0))}</td>"
        f"<td>{float(m.get('mae_bps', 0.0)):.2f}</td>"
        f"<td>{float(m.get('rmse_bps', 0.0)):.2f}</td>"
        f"<td>{float(m.get('rmse_skill_vs_rw', 0.0)):.1%}</td>"
        f"<td>{float(m.get('coverage_90_pct', 0.0)):.1f}%</td>"
        f"<td>{float(m.get('net_pnl_bps', 0.0)):.1f}</td>"
        "</tr>"
        for lbl, m in slices.items()
    )
    return (
        f"<section><h2>{html.escape(title)}</h2>"
        "<table><thead><tr><th class='left'>Slice</th><th>N</th><th>MAE (bps)</th>"
        "<th>RMSE (bps)</th><th>Skill vs RW</th><th>Cov 90%</th><th>Net PnL (bps)</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></section>"
    )


def _render_friction_html(friction: Optional[Dict[str, Any]]) -> str:
    """Render execution friction stress sweep table and break-even cost summary."""
    if not friction or not friction.get("sweep"):
        return ""
    be = friction.get("breakeven_cost_bps")
    be_txt = f"{float(be):.3f} bps" if be is not None else "N/A (gross <= 0)"
    rows = "".join(
        "<tr>"
        f"<td>{float(r.get('multiplier', 0.0)):.1f}x</td>"
        f"<td>{float(r.get('cost_bps', 0.0)):.2f}</td>"
        f"<td>{float(r.get('net_pnl_bps', 0.0)):.1f}</td>"
        f"<td>{float(r.get('sharpe_ratio', 0.0)):.2f}</td>"
        f"<td>{float(r.get('dsr', 0.0)):.3f}</td>"
        f"<td>{float(r.get('max_drawdown_bps', 0.0)):.1f}</td>"
        "</tr>"
        for r in friction["sweep"]
    )
    return (
        "<section><h2>Execution Friction Stress Sweep</h2>"
        f"<p class='meta'>Break-even cost per trade: {html.escape(be_txt)}</p>"
        "<table><thead><tr><th>Multiplier</th><th>Cost (bps)</th><th>Net PnL (bps)</th>"
        "<th>Ann. Sharpe</th><th>DSR</th><th>Max DD (bps)</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></section>"
    )


def _fmt_opt_float(val: Any, fmt: str = ".4f") -> str:
    """Format optional numeric value cleanly for HTML table cells."""
    if val is None:
        return "-"
    try:
        num = float(val)
        return format(num, fmt) if math.isfinite(num) else "-"
    except (TypeError, ValueError):
        return "-"


def _safe_float(val: Any, default: float = 0.0) -> float:
    """Coerce scalar to finite float with default fallback."""
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    """Coerce scalar to int with default fallback."""
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
        return int(num) if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _normalize_lead_lag_entries(leaders: Any) -> List[tuple[str, Dict[str, Any]]]:
    """Normalize dict or list lead-lag leaders payload, skipping non-dict entries before sorting."""
    entries: List[tuple[str, Dict[str, Any]]] = []
    if isinstance(leaders, dict):
        for col, info in leaders.items():
            if isinstance(info, dict):
                entries.append((str(info.get("column") or col), info))
    elif isinstance(leaders, list):
        for info in leaders:
            if isinstance(info, dict):
                entries.append((str(info.get("column", "")), info))
    entries.sort(key=lambda kv: (-_safe_float(kv[1].get("survival_rate"), 0.0), kv[0]))
    return entries


def _render_lead_lag_html(lead_lag: Optional[Dict[str, Any]]) -> str:
    """Render cross-fold LeadLag Surviving Leaders table with strict HTML escaping."""
    if not isinstance(lead_lag, dict):
        return ""
    n_folds = _safe_int(lead_lag.get("n_folds"), 0)
    if n_folds <= 0:
        return ""
    thr = _safe_float(lead_lag.get("survival_threshold"), 0.60)
    raw_surv = lead_lag.get("surviving_leaders")
    surv = [str(x) for x in raw_surv] if isinstance(raw_surv, (list, tuple)) else []
    ordered = _normalize_lead_lag_entries(lead_lag.get("leaders"))
    meta = f"Folds: {n_folds} | Survival threshold: {thr:.0%} | Surviving: {len(surv)}"
    if not ordered:
        return (
            "<section><h2>LeadLag Surviving Leaders</h2>"
            f"<p class='meta'>{html.escape(meta)}</p>"
            "<p class='meta'>No cross-market leaders recorded.</p></section>"
        )
    rows = "".join(
        "<tr>"
        f"<td class='left'>{html.escape(col)}</td>"
        f"<td>{_safe_int(info.get('n_selected'), 0)} / {_safe_int(info.get('n_folds'), n_folds)}</td>"
        f"<td>{_safe_float(info.get('survival_rate'), 0.0):.1%}</td>"
        f"<td>{html.escape(_fmt_opt_float(info.get('median_granger_p')))}</td>"
        f"<td>{html.escape(_fmt_opt_float(info.get('median_fdr_q')))}</td>"
        f"<td>{_pill_html('PASS' if info.get('survives_threshold') else 'UNAVAILABLE')}</td>"
        "</tr>"
        for col, info in ordered
    )
    return (
        "<section><h2>LeadLag Surviving Leaders</h2>"
        f"<p class='meta'>{html.escape(meta)}</p>"
        "<table><thead><tr><th class='left'>Leader</th><th>Selected</th><th>Survival</th>"
        "<th>Med. Granger p</th><th>Med. FDR q</th><th>Status</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></section>"
    )


def _is_bundle_proxy(report_bundle: Dict[str, Any], decision: Any) -> bool:
    """Check whether tearsheet bundle represents a curve-proxy series."""
    if report_bundle.get("is_curve_proxy"):
        return True
    summary = report_bundle.get("summary")
    if summary is not None and (
        getattr(summary, "is_curve_proxy", False)
        or (isinstance(summary, dict) and summary.get("is_curve_proxy"))
    ):
        return True
    gates = (decision.gates if isinstance(decision, PromotionDecision) else (decision or {}).get("gates")) or {}
    di = gates.get("data_integrity") or {}
    return str(di.get("value", "")).upper() == "CURVE_PROXY_RESEARCH_ONLY"


def export_fixing_html_tearsheet(
    report_bundle: Dict[str, Any],
    output_path: Union[str, Path],
) -> Path:
    """Write standalone offline HTML5 audit tearsheet with escaped text and inline SVG charts."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    bench = report_bundle.get("benchmark_id", "UNKNOWN")
    bench_str = bench.value if isinstance(bench, BenchmarkId) else str(bench)
    title = str(report_bundle.get("title", f"APAC Fixing Predictor Audit - {bench_str}"))
    decision = report_bundle.get("decision")
    overall = (
        decision.overall_status.value
        if isinstance(decision, PromotionDecision)
        else str((decision or {}).get("overall_status", "UNAVAILABLE"))
    )
    proxy_badge = (
        " <span class='pill pill-fail'>CURVE_PROXY_RESEARCH_ONLY</span>"
        if _is_bundle_proxy(report_bundle, decision)
        else ""
    )
    detail_df = report_bundle.get("detail_df")
    stress = report_bundle.get("stress") or {}
    wf_res = report_bundle.get("wf_res")
    lead_lag = report_bundle.get("lead_lag_stability") or (
        getattr(wf_res, "lead_lag_stability", None) if wf_res is not None else None
    )
    now_str = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")

    doc = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title><style>{_TEARSHEET_CSS}</style></head>"
        f"<body><div class='wrap'><h1>{html.escape(title)} {_pill_html(overall)}{proxy_badge}</h1>"
        f"<div class='meta'>Benchmark: {html.escape(bench_str)} | Generated: {html.escape(now_str)}</div>"
        + _render_kpi_html(report_bundle.get("summary"))
        + _render_gates_html(decision)
        + _render_lead_lag_html(lead_lag)
        + "<section><h2>Actual vs. Predicted Fixing</h2>" + _render_actual_pred_svg(detail_df) + "</section>"
        + "<section><h2>Cumulative Net PnL</h2>" + _render_cum_pnl_svg(detail_df) + "</section>"
        + _render_slice_table_html("Causal HMM Volatility Regimes", stress.get("hmm_regimes"))
        + _render_slice_table_html("Calendar & Turn Subgroups", stress.get("calendar_subgroups"))
        + _render_slice_table_html("HKD LERS Corridor & AggBal", stress.get("lers_corridor"))
        + _render_slice_table_html("Macro Regime Windows", stress.get("macro_windows"))
        + _render_friction_html(report_bundle.get("friction"))
        + "</div></body></html>"
    )
    dest.write_text(doc, encoding="utf-8")
    return dest
