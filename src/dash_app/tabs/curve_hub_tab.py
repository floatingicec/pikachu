"""Curve Hub (Data Hub) — Explorer & Overlay, Spreads & Flies, and Ops & Freshness."""

from __future__ import annotations

from datetime import date, timedelta as _td
import math
from typing import Any, Optional

import dash
from dash import html, dcc, callback_context
from dash.dash_table.Format import Format, Scheme
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go

from src.analytics.curves.curve_cache_manager import (
    get_monitor_data,
    load_registry,
    purge_curve_cache,
    refresh_preloaded_curves,
    refresh_selected_curves,
    toggle_preload,
)
from src.analytics.curves.tenor_utils import _tenor_sort_key, _tenor_to_years
from src.analytics.engines.curve_browser_engine import CurveBrowserEngine
from src.dash_app.app import app
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.dash_app.components.rates_bg_jobs import get_rates_job_status, submit_rates_job
from src.dash_app.components.rates_desk_chrome import (
    render_rates_provenance_bar,
    stage_rates_trade_idea,
)
from src.core.copilot_commands import DESK_COMMAND_SPECS, consume_copilot_page_command
from src.data.access.facade import DataAccessConfigurationError
from src.data.access.types import DataStatus, DataUnavailableError

_OVERLAY_COLORS = ("#10b981", "#f472b6", "#a78bfa")
_OVERLAY_DASHES = ("dash", "dot", "dashdot")
_OPS_JOB_KEY = "curve-hub-ops-refresh"

engine = CurveBrowserEngine()


def _curve_unavailable_alert(exc):
    """Return a governed warning for a typed DAO outage."""
    return dbc.Alert(
        f"Curve data is currently unavailable: {exc}",
        color="warning",
        className="mb-3",
    )


def _default_curve_and_date() -> tuple[str, str]:
    """Resolve best available curve key and its most recent snapshot date cleanly."""
    try:
        keys = engine.load_curve_keys()
        if keys:
            key_names = [k[0] for k in keys]
            pref = next((p for p in ("USD-OIS", "SGD-OIS", "EUR-OIS", "USD-SOFR") if p in key_names), key_names[0])
            dates = engine.load_curve_dates(pref)
            if dates:
                return pref, dates[0].isoformat()
            return pref, date.today().isoformat()
    except Exception:
        pass
    return "SGD-OIS", date.today().isoformat()


def _compute_discount_factors(
    sorted_tenors: list[str], tenors_map: dict[str, float]
) -> tuple[list[float], list[float], bool]:
    """Return (rates_pct, discount_factors, is_yield_curve) with DF = exp(-r_dec * t)."""
    raw_vals = [float(tenors_map[t]) for t in sorted_tenors]
    if not raw_vals:
        return [], [], True
    is_df_input = (
        all(0.0 < v <= 1.05 for v in raw_vals)
        and any(v < 0.99 for v in raw_vals)
        and (raw_vals[-1] < raw_vals[0])
    )
    if is_df_input:
        dfs = raw_vals
        rates_pct = []
        for t, df_v in zip(sorted_tenors, raw_vals):
            yrs = max(_tenor_to_years(t), 1.0 / 365.0)
            rates_pct.append((-math.log(max(df_v, 1e-6)) / yrs) * 100.0)
        return rates_pct, dfs, False
    scale = 100.0 if max(abs(v) for v in raw_vals) < 0.25 else 1.0
    rates_pct = [v * scale for v in raw_vals]
    dfs = [
        round(math.exp(-(rp / 100.0) * max(_tenor_to_years(t), 0.0)), 6)
        for t, rp in zip(sorted_tenors, rates_pct)
    ]
    return rates_pct, dfs, True


def _interp_linear(xs: list[float], ys: list[float], target_x: float) -> Optional[float]:
    """Linearly interpolate ys(xs) at target_x strictly inside [min(xs), max(xs)]."""
    if not xs or len(xs) != len(ys):
        return None
    pairs = sorted((x, y) for x, y in zip(xs, ys) if math.isfinite(x) and math.isfinite(y))
    if not pairs:
        return None
    if target_x < pairs[0][0] - 1e-9 or target_x > pairs[-1][0] + 1e-9:
        return None
    for x, y in pairs:
        if abs(x - target_x) <= 1e-6:
            return y
    for (x0, y0), (x1, y1) in zip(pairs, pairs[1:]):
        if x0 <= target_x <= x1:
            if abs(x1 - x0) <= 1e-12:
                return y0
            w = (target_x - x0) / (x1 - x0)
            return y0 + w * (y1 - y0)
    return None


def compute_forward_1y_curve(
    sorted_tenors: list[str],
    rates_pct: list[float],
    dfs: list[float],
) -> tuple[list[Optional[float]], Optional[str]]:
    """Compute continuously compounded 1Y forward rates (%) from discount factors."""
    yrs = [_tenor_to_years(t) for t in sorted_tenors]
    pts = [(y, math.log(d)) for y, d in zip(yrs, dfs) if d is not None and d > 0 and math.isfinite(y)]
    if len(pts) < 2:
        return [], "DataStatus.UNAVAILABLE: insufficient tenors to compute 1Y forward rates."
    pts.sort(key=lambda p: p[0])
    max_y = pts[-1][0]
    min_y = pts[0][0]
    if (max_y - min_y) < 1.0 - 1e-6:
        return [], "DataStatus.UNAVAILABLE: insufficient tenors to compute 1Y forward rates (span < 1Y)."
    px = [p[0] for p in pts]
    py = [p[1] for p in pts]
    fwds: list[Optional[float]] = []
    for y, d in zip(yrs, dfs):
        if d is None or d <= 0 or (y + 1.0) > max_y + 1e-6:
            fwds.append(None)
            continue
        ln_df_end = _interp_linear(px, py, y + 1.0)
        if ln_df_end is None:
            fwds.append(None)
            continue
        fwds.append(round((math.log(d) - ln_df_end) * 100.0, 4))
    if not any(v is not None for v in fwds):
        return [], "DataStatus.UNAVAILABLE: insufficient tenors for 1Y forward projection."
    return fwds, None


def compute_par_rates_from_dfs(sorted_tenors: list[str], dfs: list[float]) -> list[Optional[float]]:
    """Compute par swap/yield curve (%) from discount factors using semi-annual schedule."""
    yrs = [_tenor_to_years(t) for t in sorted_tenors]
    valid = [(y, d) for y, d in zip(yrs, dfs) if d is not None and d > 0 and math.isfinite(y)]
    if not valid:
        return [None] * len(sorted_tenors)
    px = [p[0] for p in valid]
    py = [p[1] for p in valid]
    out: list[Optional[float]] = []
    for y, d in zip(yrs, dfs):
        if d is None or d <= 0 or y <= 0:
            out.append(None)
            continue
        if y < 0.5:
            out.append(round(((1.0 / d) - 1.0) / y * 100.0, 4))
            continue
        n_steps = max(1, int(round(y / 0.5)))
        step = y / n_steps
        annuity = 0.0
        ok = True
        for k in range(1, n_steps + 1):
            t_k = k * step
            df_k = d if k == n_steps else _interp_linear(px, py, t_k)
            if df_k is None:
                ok = False
                break
            annuity += step * df_k
        out.append(round(((1.0 - d) / annuity) * 100.0, 4) if (ok and annuity > 0) else None)
    return out


def compute_curve_spreads_and_flies(
    sorted_tenors: list[str],
    rates_pct: list[float],
    base_curve: str = "",
    overlay_curves: Optional[dict[str, tuple[list[str], list[float]]]] = None,
) -> list[dict[str, Any]]:
    """Compute standard slopes, butterflies, and optional cross-curve spreads in bps."""
    yrs = [_tenor_to_years(t) for t in sorted_tenors]

    def _at(yr: float) -> Optional[float]:
        return _interp_linear(yrs, rates_pct, yr)

    r2, r5, r10, r30 = _at(2.0), _at(5.0), _at(10.0), _at(30.0)
    defs = [
        ("2s5s", "5Y - 2Y", None if (r2 is None or r5 is None) else (r5 - r2) * 100.0),
        ("2s10s", "10Y - 2Y", None if (r2 is None or r10 is None) else (r10 - r2) * 100.0),
        ("5s30s", "30Y - 5Y", None if (r5 is None or r30 is None) else (r30 - r5) * 100.0),
        ("2s5s10s", "2x5Y - 2Y - 10Y", None if (r2 is None or r5 is None or r10 is None) else (2 * r5 - r2 - r10) * 100.0),
        ("5s10s30s", "2x10Y - 5Y - 30Y", None if (r5 is None or r10 is None or r30 is None) else (2 * r10 - r5 - r30) * 100.0),
    ]
    rows: list[dict[str, Any]] = [
        {
            "Structure": name,
            "Legs": legs,
            "Level (bps)": None if val is None else round(val, 2),
            "Status": "UNAVAILABLE" if val is None else "VALID",
        }
        for name, legs, val in defs
    ]
    lbl_base = base_curve or "Base"
    for ov_key, (ov_tenors, ov_rates) in (overlay_curves or {}).items():
        ov_yrs = [_tenor_to_years(t) for t in ov_tenors]
        for tn, ty in (("2Y", 2.0), ("5Y", 5.0), ("10Y", 10.0)):
            b_val = _at(ty)
            o_val = _interp_linear(ov_yrs, ov_rates, ty)
            diff = None if (b_val is None or o_val is None) else round((b_val - o_val) * 100.0, 2)
            rows.append({
                "Structure": f"{lbl_base} vs {ov_key} {tn}",
                "Legs": f"{lbl_base} {tn} - {ov_key} {tn}",
                "Level (bps)": diff,
                "Status": "UNAVAILABLE" if diff is None else "VALID",
            })
    return rows


def _staleness_status(date_str: str) -> tuple[DataStatus, int]:
    """Return (DataStatus, business-day lag) for a snapshot date string."""
    try:
        snap_d = date.fromisoformat(str(date_str)[:10])
    except Exception:
        return DataStatus.UNAVAILABLE, 9999
    today = date.today()
    last_bday = today - _td(days=1) if today.weekday() == 5 else (today - _td(days=2) if today.weekday() == 6 else today)
    lag = max(0, (last_bday - snap_d).days)
    if lag <= 3:
        return DataStatus.VALID, lag
    return DataStatus.DEGRADED, lag


def _staleness_alert(date_str: str) -> dbc.Alert:
    """Build explicit freshness/staleness banner so stale curve snapshots are never masked as Fresh."""
    status, lag = _staleness_status(date_str)
    if status == DataStatus.UNAVAILABLE:
        return dbc.Alert(f"Unknown Snapshot Date: {date_str}", color="warning", className="mb-3")
    if status == DataStatus.VALID:
        return dbc.Alert(f"Fresh Canonical Curve Snapshot · As-Of {date_str[:10]} ({lag}d lag vs last business day)", color="success", className="mb-3 py-2")
    if lag <= 14:
        return dbc.Alert(f"Stale Curve Snapshot ({lag}d behind last business day) · As-Of {date_str[:10]}", color="warning", className="mb-3 py-2")
    return dbc.Alert(f"Severely Stale Curve Snapshot ({lag}d old) · As-Of {date_str[:10]} — Click 'Refresh Live' or inspect Curve Monitor before pricing.", color="danger", className="mb-3 py-2")


def _load_overlay_curves(overlay_keys: list[str] | None, target_date: date) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Load up to 3 overlay curve snapshots on or before target_date; track missing feeds."""
    loaded: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    for ov_key in list(overlay_keys or [])[:3]:
        snap = None
        used_dt = target_date
        try:
            snap = engine.load_curve_snapshot(ov_key, target_date)
            if not snap or not snap.get("tenor_rates"):
                avail = [d for d in engine.load_curve_dates(ov_key) if d <= target_date]
                if avail:
                    used_dt = avail[0]
                    snap = engine.load_curve_snapshot(ov_key, used_dt)
        except Exception:
            snap = None
        if not snap or not snap.get("tenor_rates"):
            missing.append(ov_key)
            continue
        t_map = snap["tenor_rates"]
        s_tenors = sorted(t_map.keys(), key=_tenor_sort_key)
        r_pct, dfs, _ = _compute_discount_factors(s_tenors, t_map)
        loaded[ov_key] = {"tenors": s_tenors, "rates_pct": r_pct, "dfs": dfs, "as_of": used_dt.isoformat()}
    return loaded, missing


def _series_for_view(
    sorted_tenors: list[str], rates_pct: list[float], dfs: list[float], view_mode: str
) -> tuple[list[Optional[float]], str, Optional[str]]:
    mode = str(view_mode or "zero").lower()
    if mode == "par":
        return compute_par_rates_from_dfs(sorted_tenors, dfs), "Par Rate (%)", None
    if mode == "fwd1y":
        fwds, err = compute_forward_1y_curve(sorted_tenors, rates_pct, dfs)
        return fwds, "1Y Forward (%)", err
    return list(rates_pct), "Zero Rate (%)", None


def _build_spreads_panel(curve_key: str, date_str: str, overlay_keys: list[str] | None = None):
    """Render Spreads & Flies table and return (component, rows_for_store)."""
    try:
        dt = date.fromisoformat(str(date_str)[:10])
        snap = engine.load_curve_snapshot(curve_key, dt)
    except Exception:
        snap = None
    if not snap or not snap.get("tenor_rates"):
        return dbc.Alert(
            f"DataStatus.UNAVAILABLE: Spreads & Flies unavailable for {curve_key} on {date_str}.",
            color="warning",
        ), []
    t_map = snap["tenor_rates"]
    s_tenors = sorted(t_map.keys(), key=_tenor_sort_key)
    r_pct, _, _ = _compute_discount_factors(s_tenors, t_map)
    ov_loaded, missing = _load_overlay_curves(overlay_keys, dt)
    ov_simple = {k: (v["tenors"], v["rates_pct"]) for k, v in ov_loaded.items()}
    rows = compute_curve_spreads_and_flies(s_tenors, r_pct, base_curve=curve_key, overlay_curves=ov_simple)
    cols = [
        {"name": "Structure", "id": "Structure"},
        {"name": "Legs", "id": "Legs"},
        {"name": "Level (bps)", "id": "Level (bps)", "type": "numeric", "format": Format(precision=2, scheme=Scheme.fixed)},
        {"name": "Status", "id": "Status"},
    ]
    tbl = PerspectiveDataTable(
        data=rows,
        columns=cols,
        style_header={"backgroundColor": "#222222", "color": "white"},
        style_cell={"backgroundColor": "#111111", "color": "white"},
    )
    children: list[Any] = [
        render_rates_provenance_bar(
            status=_staleness_status(date_str)[0],
            as_of_date=date_str,
            source=snap.get("source", "Canonical DAO"),
            snapshot_id=f"{curve_key}@{date_str}",
            missing_feeds=missing or None,
        ),
        tbl,
    ]
    return html.Div(children), rows


def _render_ops_summary_and_table():
    try:
        frame = get_monitor_data()
    except Exception as exc:
        return dbc.Alert(f"DataStatus.UNAVAILABLE: Curve monitor data unavailable ({exc}).", color="warning"), [], []
    if frame is None or frame.empty:
        return dbc.Alert("DataStatus.UNAVAILABLE: No registered curves returned by DAO.", color="warning"), [], []
    total = len(frame)
    fresh = int(frame["up_to_date"].sum())
    stale = int((~frame["up_to_date"] & frame["max_date"].notna()).sum())
    never = int(frame["max_date"].isna().sum())
    preloaded = int(frame["preload"].sum())
    ratio = fresh / max(1, total)
    status = DataStatus.VALID if ratio >= 0.80 else (DataStatus.DEGRADED if ratio >= 0.25 else DataStatus.UNAVAILABLE)
    bar = render_rates_provenance_bar(
        status=status,
        as_of_date=date.today().isoformat(),
        source="Curve Cache Registry / DAO",
        snapshot_id=f"{fresh}/{total} fresh · {stale} stale · {never} never · {preloaded} preloaded",
    )
    rows = []
    for _, r in frame.iterrows():
        md = r["max_date"].isoformat() if pd.notna(r["max_date"]) and isinstance(r["max_date"], date) else "—"
        st = "Current" if r["up_to_date"] else (f"{int(r['staleness_days'])}d stale" if int(r["staleness_days"]) > 0 else "Never fetched")
        rows.append({
            "Curve": r["curve_key"],
            "Region": r["region"],
            "CCY": r["currency"],
            "Preload": "YES" if bool(r["preload"]) else "NO",
            "Days Cached": int(r["days_cached"]),
            "Latest Snapshot": md,
            "Status": st,
        })
    opts = [{"label": r["curve_key"], "value": r["curve_key"]} for _, r in frame.iterrows()]
    return bar, rows, opts


def _build_ops_panel():
    bar, rows, opts = _render_ops_summary_and_table()
    cols = [{"name": k, "id": k} for k in (rows[0].keys() if rows else ["Curve", "Region", "CCY", "Preload", "Days Cached", "Latest Snapshot", "Status"])]
    tbl = PerspectiveDataTable(
        data=rows,
        columns=cols,
        page_size=15,
        style_header={"backgroundColor": "#222222", "color": "white"},
        style_cell={"backgroundColor": "#111111", "color": "white"},
    )
    return html.Div([
        html.Div(id="curve-ops-summary", children=bar),
        dbc.Row([
            dbc.Col([
                dbc.Card(dbc.CardBody([
                    html.H6("Refresh Actions (Single-Flight Guarded)", className="card-subtitle mb-2 text-info"),
                    dbc.Button("Refresh Preloaded", id="curve-ops-refresh-preloaded-btn", color="primary", size="sm", className="me-2"),
                    dbc.Button("Refresh Selected Curves", id="curve-ops-refresh-selected-btn", color="info", size="sm", className="me-2"),
                    dbc.Button("Purge Local Cache", id="curve-ops-purge-btn", color="warning", outline=True, size="sm"),
                ]), className="bg-dark border-secondary h-100"),
            ], md=6),
            dbc.Col([
                dbc.Card(dbc.CardBody([
                    html.H6("Preload Registry Control (Separated from Refresh)", className="card-subtitle mb-2 text-success"),
                    dbc.Row([
                        dbc.Col(dcc.Dropdown(id="curve-ops-preload-curve-select", options=opts, multi=True, placeholder="Select curves to toggle preload...", className="text-dark"), md=8),
                        dbc.Col(dbc.Button("Toggle Preload Flag", id="curve-ops-preload-toggle-btn", color="success", outline=True, size="sm", className="w-100 mt-1"), md=4),
                    ]),
                ]), className="bg-dark border-secondary h-100"),
            ], md=6),
        ], className="mb-3"),
        html.Div(id="curve-ops-status", className="mb-2"),
        dcc.Interval(id="curve-ops-poll-interval", interval=1500, disabled=True),
        html.Div(id="curve-ops-table-container", children=tbl),
        html.Div(
            dcc.Link("Open Full Curve Monitor (/curve-monitor) →", href="/curve-monitor", className="small text-info"),
            className="mt-2",
        ),
    ])


def _resolve_curve_key_option(curve_key: str, curve_opts: Any) -> Optional[str]:
    """Match normalized curve_key (e.g. USD_OIS) against hyphenated options (e.g. USD-OIS)."""
    raw = str(curve_key or "").strip().upper()
    if not raw:
        return None
    target_norm = raw.replace("_", "-").replace(" ", "-")
    opts = [
        str(o.get("value"))
        for o in (curve_opts or [])
        if isinstance(o, dict) and o.get("value")
    ]
    if opts:
        for opt in opts:
            if opt.strip().upper().replace("_", "-").replace(" ", "-") == target_norm:
                return opt
        return None
    return raw.replace("_", "-")


def _normalize_curve_view_mode(raw_mode: Any) -> Optional[str]:
    """Map Copilot view_mode tokens into curve-view-mode radio values."""
    token = str(raw_mode or "").strip().lower().replace("-", "_")
    if token in {"par", "zero", "fwd1y"}:
        return token
    if token in {"forward", "1y_fwd", "fwd_1y", "1y_forward"}:
        return "fwd1y"
    return None


@app.callback(
    Output("curve-hub-tabs", "active_tab"),
    Output("curve-select", "value", allow_duplicate=True),
    Output("curve-view-mode", "value"),
    Input("copilot-page-command", "data"),
    Input("url", "pathname"),
    State("curve-select", "options"),
    prevent_initial_call=True,
)
def apply_curve_hub_copilot_command(cmd, pathname, curve_opts):
    """Apply Copilot subtab, curve_key, and view_mode commands strictly on /curve-hub."""
    norm_path = str(pathname or "").strip().lower().rstrip("/")
    if norm_path != "/curve-hub":
        return dash.no_update, dash.no_update, dash.no_update
    parsed = consume_copilot_page_command(cmd, "/curve-hub")
    if not parsed:
        return dash.no_update, dash.no_update, dash.no_update
    subtab = parsed.get("subtab")
    sub_out = subtab if subtab in DESK_COMMAND_SPECS["/curve-hub"]["subtabs"] else dash.no_update
    params = parsed.get("params") or {}
    ck_resolved = _resolve_curve_key_option(params.get("curve_key"), curve_opts) if params.get("curve_key") else None
    vm_resolved = _normalize_curve_view_mode(params.get("view_mode")) if params.get("view_mode") else None
    return (
        sub_out,
        ck_resolved if ck_resolved is not None else dash.no_update,
        vm_resolved if vm_resolved is not None else dash.no_update,
    )


@app.callback(
    Output("curve-content", "children"),
    [
        Input("curve-select", "value"),
        Input("curve-date", "value"),
        Input("curve-overlay-select", "value"),
        Input("curve-view-mode", "value"),
    ],
)
def render_curve_snapshot(curve_key=None, date_str=None, overlay_keys=None, view_mode="zero"):
    if not curve_key or not date_str:
        def_ck, def_dt = _default_curve_and_date()
        curve_key = curve_key or def_ck
        date_str = date_str or def_dt

    snap = None
    try:
        dt = date.fromisoformat(str(date_str)[:10])
        snap = engine.load_curve_snapshot(curve_key, dt)
    except Exception:
        dt = date.today()
        snap = None

    if not snap or not snap.get("tenor_rates"):
        return html.Div([
            render_rates_provenance_bar(
                status=DataStatus.UNAVAILABLE,
                as_of_date=date_str,
                source="Canonical DAO",
                snapshot_id=f"{curve_key}@{date_str}",
                missing_feeds=[curve_key],
            ),
            dbc.Alert(
                f"DataStatus.UNAVAILABLE: No yield curve snapshot available in DAO for {curve_key} on {date_str}. "
                "Please run curve ingestion pipeline.",
                color="warning",
                className="my-3",
            ),
        ])

    registry_entry = load_registry().get("curves", {}).get(curve_key, {})
    bbg_ticker = snap.get("bbg_ticker") or registry_entry.get("bbg_ticker") or "N/A"
    status_enum, _ = _staleness_status(date_str)

    ov_loaded, missing_ov = _load_overlay_curves(overlay_keys, dt)
    prov_bar = render_rates_provenance_bar(
        status=status_enum,
        as_of_date=date_str,
        source=snap.get("source", "Canonical DAO"),
        snapshot_id=f"{curve_key}@{date_str}",
        missing_feeds=missing_ov or None,
    )
    freshness_banner = _staleness_alert(date_str)

    meta_row = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Source", className="card-subtitle"), html.H4(snap.get("source", "-"))]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Currency", className="card-subtitle"), html.H4(snap.get("currency") or registry_entry.get("currency", "-"))]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Curve Type", className="card-subtitle"), html.H4(snap.get("curve_type") or registry_entry.get("type", "-"))]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("BBG Ticker", className="card-subtitle"), html.H4(bbg_ticker)]))),
    ], className="mb-4")

    tenors = snap.get("tenor_rates", {})
    sorted_tenors = sorted(tenors.keys(), key=_tenor_sort_key)
    rates_pct, dfs, _ = _compute_discount_factors(sorted_tenors, tenors)
    view_vals, view_label, view_err = _series_for_view(sorted_tenors, rates_pct, dfs, view_mode)
    df = pd.DataFrame({"Tenor": sorted_tenors, "Rate (%)": rates_pct, view_label: view_vals, "Discount Factor": dfs})

    cols = [{"name": i, "id": i} for i in df.columns]
    for c in cols:
        if c["name"] in ("Rate (%)", view_label):
            c["type"] = "numeric"
            c["format"] = Format(precision=4, scheme=Scheme.fixed)
        elif c["name"] == "Discount Factor":
            c["type"] = "numeric"
            c["format"] = Format(precision=5, scheme=Scheme.fixed)
    table = PerspectiveDataTable(
        data=df.to_dict("records"),
        columns=cols,
        style_header={"backgroundColor": "#222222", "color": "white"},
        style_cell={"backgroundColor": "#111111", "color": "white"},
    )

    numeric_x = [_tenor_to_years(t) for t in sorted_tenors]
    fig = go.Figure()
    if view_err is None:
        fig.add_trace(go.Scatter(
            x=numeric_x,
            y=view_vals,
            mode="lines+markers",
            name=f"{curve_key} {view_label} @ {date_str}",
            customdata=sorted_tenors,
            hovertemplate="<b>%{customdata}</b><br>Rate: %{y:.4f}%<extra>%{fullData.name}</extra>",
            line=dict(color="#38bdf8", width=2.5),
        ))
    fig.add_trace(go.Scatter(
        x=numeric_x,
        y=df["Discount Factor"],
        mode="lines+markers",
        name="Discount Factor DF(t)",
        customdata=sorted_tenors,
        hovertemplate="<b>%{customdata}</b><br>DF: %{y:.5f}<extra></extra>",
        line=dict(color="#f59e0b", width=2.0, dash="dot"),
        yaxis="y2",
    ))

    tick_map = dict(zip(numeric_x, sorted_tenors))
    for idx, (ov_key, ov_data) in enumerate(ov_loaded.items()):
        ov_vals, _, ov_err = _series_for_view(ov_data["tenors"], ov_data["rates_pct"], ov_data["dfs"], view_mode)
        if ov_err is not None:
            continue
        ov_x = [_tenor_to_years(t) for t in ov_data["tenors"]]
        tick_map.update(dict(zip(ov_x, ov_data["tenors"])))
        fig.add_trace(go.Scatter(
            x=ov_x,
            y=ov_vals,
            mode="lines+markers",
            name=f"{ov_key} {view_label} @ {ov_data['as_of']}",
            customdata=ov_data["tenors"],
            hovertemplate="<b>%{customdata}</b><br>Rate: %{y:.4f}%<extra>%{fullData.name}</extra>",
            line=dict(color=_OVERLAY_COLORS[idx % len(_OVERLAY_COLORS)], width=2.0, dash=_OVERLAY_DASHES[idx % len(_OVERLAY_DASHES)]),
        ))

    sorted_ticks = sorted(tick_map.keys())
    fig.update_layout(
        title=f"{curve_key} ({view_label}) — {date_str}",
        xaxis_title="Tenor (Years to Maturity)",
        yaxis=dict(title=view_label),
        yaxis2=dict(title="Discount Factor DF(t)", overlaying="y", side="right", showgrid=False),
        height=450,
        hovermode="x unified",
        xaxis=dict(tickvals=sorted_ticks, ticktext=[tick_map[x] for x in sorted_ticks], tickangle=-45),
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", y=1.08, x=0),
    )

    chart_header: list[Any] = [html.H5(f"{view_label} & Discount Factor")]
    if view_err:
        chart_header.append(dbc.Alert(view_err, color="warning", className="py-1 px-2 small mb-2"))
    chart_header.append(dcc.Graph(figure=fig, style={"height": "450px", "width": "100%", "minHeight": "0"}))

    return html.Div([
        prov_bar,
        freshness_banner,
        meta_row,
        dbc.Row([
            dbc.Col([html.H5("Tenor Rates & Discount Factors"), table], md=4),
            dbc.Col(chart_header, md=8),
        ]),
    ])


_DEF_CURVE, _DEF_DATE = _default_curve_and_date()
_INIT_SPREADS_DIV, _INIT_SPREADS_ROWS = _build_spreads_panel(_DEF_CURVE, _DEF_DATE)

layout = html.Div([
    html.H3("📈 Curve Hub (Data Hub)"),
    html.P("Browse interest rate curve snapshots, multi-curve overlays, spreads/flies, and cache freshness", className="text-muted"),
    html.Hr(),
    dcc.Store(id="curve-spreads-store", storage_type="session", data=_INIT_SPREADS_ROWS),
    dbc.Tabs([
        dbc.Tab(
            label="Curve Explorer & Overlay",
            tab_id="curve-hub-tab-explorer",
            children=html.Div([
                dbc.Row([
                    dbc.Col([html.Label("Region"), dcc.Dropdown(id="curve-region", value="All", className="text-light")], md=2),
                    dbc.Col([html.Label("Currency"), dcc.Dropdown(id="curve-currency", value="All", className="text-light")], md=2),
                    dbc.Col([html.Label("Curve Type"), dcc.Dropdown(id="curve-type", multi=True, className="text-light")], md=3),
                    dbc.Col([html.Label("Search"), dbc.Input(id="curve-search", placeholder="e.g. USOSFR...", type="text")], md=3),
                    dbc.Col([dbc.Checkbox(id="curve-live-only", label="BBG Only", value=False, className="mt-4")], md=2),
                ], className="mb-3 mt-3"),
                html.Div(id="curve-hub-filters-status", className="text-muted mb-2"),
                dbc.Row([
                    dbc.Col([html.Label("Select Curve"), dcc.Dropdown(id="curve-select", value=_DEF_CURVE, className="text-light")], md=6),
                    dbc.Col([html.Label("As of Date"), dcc.Dropdown(id="curve-date", value=_DEF_DATE, className="text-light")], md=4),
                    dbc.Col([html.Label(" "), dbc.Button("🔄 Refresh Live", id="curve-refresh-btn", color="primary", outline=True, className="w-100 mt-1")], md=2),
                ], className="mb-3"),
                dbc.Row([
                    dbc.Col([
                        html.Label("Overlay Curves (up to 3)"),
                        dcc.Dropdown(id="curve-overlay-select", multi=True, placeholder="Compare up to 3 curves...", className="text-light"),
                    ], md=7),
                    dbc.Col([
                        html.Label("Curve View Mode"),
                        dbc.RadioItems(
                            id="curve-view-mode",
                            options=[
                                {"label": "Par", "value": "par"},
                                {"label": "Zero", "value": "zero"},
                                {"label": "1Y Forward", "value": "fwd1y"},
                            ],
                            value="zero",
                            inline=True,
                            className="mt-1",
                        ),
                    ], md=5),
                ], className="mb-3"),
                html.Div(id="curve-refresh-status", className="mb-3"),
                html.Div(id="curve-content", children=render_curve_snapshot(_DEF_CURVE, _DEF_DATE)),
                html.Hr(className="mt-5"),
                html.H4("Historical Tenor Comparison"),
                dbc.Row([
                    dbc.Col([html.Label("Compare with date"), dcc.Dropdown(id="curve-compare-date", className="text-light")], md=4),
                ], className="mb-4"),
                html.Div(id="curve-compare-content"),
            ]),
        ),
        dbc.Tab(
            label="Spreads & Flies",
            tab_id="curve-hub-tab-spreads",
            children=html.Div([
                html.H5("Live Tenor Spreads, Butterflies & Cross-Curve Differentials", className="mt-3 mb-2"),
                html.Div(id="curve-spreads-content", children=_INIT_SPREADS_DIV),
                dbc.Card(dbc.CardBody([
                    dbc.Row([
                        dbc.Col([
                            html.Label("Structure to Stage", className="small text-muted"),
                            dcc.Dropdown(
                                id="curve-stage-structure-select",
                                options=[{"label": r["Structure"], "value": r["Structure"]} for r in _INIT_SPREADS_ROWS],
                                value=(_INIT_SPREADS_ROWS[0]["Structure"] if _INIT_SPREADS_ROWS else None),
                                className="text-dark",
                            ),
                        ], md=5),
                        dbc.Col([
                            html.Label("DV01 ($)", className="small text-muted"),
                            dbc.Input(id="curve-stage-dv01", type="number", value=10000, className="text-light"),
                        ], md=3),
                        dbc.Col([
                            html.Label(" ", className="d-block"),
                            dbc.Button("Stage to Trade Funnel", id="curve-stage-trade-btn", color="success", className="w-100"),
                        ], md=4),
                    ]),
                    html.Div(id="curve-stage-trade-status"),
                ]), className="bg-dark border-secondary mt-3"),
            ]),
        ),
        dbc.Tab(
            label="Ops & Freshness",
            tab_id="curve-hub-tab-ops",
            children=html.Div([
                html.H5("Curve Cache Freshness & Refresh Operations", className="mt-3 mb-2"),
                _build_ops_panel(),
            ]),
        ),
    ], id="curve-hub-tabs", active_tab="curve-hub-tab-explorer", className="mb-3"),
])


@app.callback(
    [Output("curve-region", "options"), Output("curve-currency", "options"), Output("curve-type", "options")],
    [Input("curve-region", "value"), Input("curve-currency", "value")],
)
def populate_filter_dropdowns(selected_region, selected_currency):
    try:
        curves = engine.load_curve_keys()
    except (DataAccessConfigurationError, DataUnavailableError):
        return [], [], []
    if not curves:
        return [], [], []

    registry = load_registry().get("curves", {})
    records = []
    for ck, ccy, ctype, bbg, snaps in curves:
        entry = registry.get(ck, {})
        records.append({
            "curve_key": ck, "currency": ccy, "curve_type": ctype, "bbg_ticker": bbg, "snapshots": snaps,
            "region": entry.get("region", "Other"), "name": entry.get("name", ck), "refresh_priority": entry.get("refresh_priority", 999),
        })
    regions = ["All"] + sorted({r["region"] for r in records})
    curr_records = [r for r in records if r["region"] == selected_region] if (selected_region and selected_region != "All") else records
    currencies = ["All"] + sorted({r["currency"] for r in curr_records if r["currency"]})
    type_records = [r for r in curr_records if r["currency"] == selected_currency] if (selected_currency and selected_currency != "All") else curr_records
    types = sorted({r["curve_type"] for r in type_records if r["curve_type"]})
    return (
        [{"label": r, "value": r} for r in regions],
        [{"label": c, "value": c} for c in currencies],
        [{"label": t, "value": t} for t in types],
    )


@app.callback(
    [Output("curve-select", "options"), Output("curve-select", "value"), Output("curve-hub-filters-status", "children")],
    [Input("curve-region", "value"), Input("curve-currency", "value"), Input("curve-type", "value"), Input("curve-search", "value"), Input("curve-live-only", "value")],
)
def filter_curves(region, currency, types, search, live_only):
    try:
        curves = engine.load_curve_keys()
    except (DataAccessConfigurationError, DataUnavailableError) as exc:
        return [], None, f"Curve data unavailable: {exc}"
    if not curves:
        return [], None, "No curves found."

    registry = load_registry().get("curves", {})
    records = []
    for ck, ccy, ctype, bbg, snaps in curves:
        entry = registry.get(ck, {})
        records.append({
            "curve_key": ck, "currency": ccy, "curve_type": ctype, "bbg_ticker": bbg, "snapshots": snaps,
            "region": entry.get("region", "Other"), "name": entry.get("name", ck), "refresh_priority": entry.get("refresh_priority", 999),
        })
    res = sorted(records, key=lambda r: (r.get("refresh_priority", 999), r.get("curve_key", "")))
    if region and region != "All":
        res = [r for r in res if r["region"] == region]
    if currency and currency != "All":
        res = [r for r in res if r["currency"] == currency]
    if types:
        res = [r for r in res if r["curve_type"] in types]
    if search:
        s = search.lower()
        res = [r for r in res if s in r.get("name", "").lower() or s in (r.get("bbg_ticker") or "").lower() or s in r.get("curve_key", "").lower()]
    if live_only:
        res = [r for r in res if r.get("bbg_ticker")]

    options = []
    for r in res:
        label = f"{r['curve_key']} ({r['currency']} {r['curve_type']})"
        if r.get("bbg_ticker"):
            label += f" [{r['bbg_ticker']}]"
        label += f" — {r['snapshots']} snapshots"
        options.append({"label": label, "value": r["curve_key"]})
    default_val = _DEF_CURVE if any(o["value"] == _DEF_CURVE for o in options) else (options[0]["value"] if options else None)
    return options, default_val, f"Showing {len(res)} of {len(records)} curves"


@app.callback(
    Output("curve-overlay-select", "options"),
    Input("curve-select", "options"),
    Input("curve-select", "value"),
)
def populate_overlay_options(curve_options, selected_curve):
    if not curve_options:
        return []
    return [o for o in curve_options if o.get("value") != selected_curve]


@app.callback(
    [Output("curve-date", "options"), Output("curve-date", "value"), Output("curve-refresh-status", "children")],
    [Input("curve-select", "value"), Input("curve-refresh-btn", "n_clicks")],
    prevent_initial_call=False,
)
def update_dates(curve_key, n_clicks):
    if not curve_key:
        return [], None, html.Div()
    ctx = callback_context
    status_msg = html.Div()
    if ctx.triggered and ctx.triggered[0]["prop_id"].startswith("curve-refresh-btn") and n_clicks:
        engine.clear_cache()
        from src.data import unified_dao
        from src.data.access.requests import RefreshRequest
        try:
            req = RefreshRequest(dataset_id="curves.snapshots", symbols=(curve_key,))
            res = unified_dao.admin.refresh(req)
            if res.status in ["COMPLETED", "PARTIAL"]:
                status_msg = dbc.Alert(f"Successfully fetched latest {curve_key} snapshot from Bloomberg.", color="success", dismissable=True)
            else:
                status_msg = dbc.Alert(f"Bloomberg refresh for {curve_key}: {res.message or res.status}", color="warning", dismissable=True)
        except Exception as exc:
            status_msg = dbc.Alert(f"Refresh failed: {exc}", color="danger", dismissable=True)
    try:
        dates = engine.load_curve_dates(curve_key)
    except (DataAccessConfigurationError, DataUnavailableError):
        return [], None, status_msg
    options = [{"label": d.isoformat(), "value": d.isoformat()} for d in dates]
    return options, (options[0]["value"] if options else None), status_msg


@app.callback(
    [Output("curve-compare-date", "options"), Output("curve-compare-date", "value")],
    Input("curve-date", "options"),
)
def update_compare_dates(date_options):
    if not date_options:
        return [], None
    default_idx = min(len(date_options) - 1, 5)
    return date_options, date_options[default_idx]["value"] if len(date_options) > default_idx else date_options[-1]["value"]


@app.callback(
    Output("curve-compare-content", "children"),
    [Input("curve-select", "value"), Input("curve-date", "value"), Input("curve-compare-date", "value")],
)
def render_curve_comparison(curve_key, date_str, compare_date_str):
    if not curve_key or not date_str or not compare_date_str:
        return html.Div()
    if date_str == compare_date_str:
        return dbc.Alert("Please select a different date for comparison.", color="info")
    dt1 = date.fromisoformat(date_str)
    dt2 = date.fromisoformat(compare_date_str)
    try:
        snap1 = engine.load_curve_snapshot(curve_key, dt1)
        snap2 = engine.load_curve_snapshot(curve_key, dt2)
    except (DataAccessConfigurationError, DataUnavailableError) as exc:
        return _curve_unavailable_alert(exc)
    if not snap1 or not snap2:
        return html.Div()
    tenors1 = snap1.get("tenor_rates", {})
    tenors2 = snap2.get("tenor_rates", {})
    sorted_tenors1 = sorted(tenors1.keys(), key=_tenor_sort_key)
    sorted_tenors2 = sorted(tenors2.keys(), key=_tenor_sort_key)
    numeric_x1 = [_tenor_to_years(t) for t in sorted_tenors1]
    numeric_x2 = [_tenor_to_years(t) for t in sorted_tenors2]
    fig2 = go.Figure()
    fig2.add_trace(go.Scatter(
        x=numeric_x1, y=[tenors1[t] for t in sorted_tenors1],
        mode="lines+markers", name=date_str, line=dict(width=3),
        customdata=sorted_tenors1, hovertemplate="<b>%{customdata}</b><br>Rate: %{y:.4f}<extra>%{name}</extra>",
    ))
    fig2.add_trace(go.Scatter(
        x=numeric_x2, y=[tenors2[t] for t in sorted_tenors2],
        mode="lines+markers", name=compare_date_str, line=dict(width=3, dash="dash"),
        customdata=sorted_tenors2, hovertemplate="<b>%{customdata}</b><br>Rate: %{y:.4f}<extra>%{name}</extra>",
    ))
    combined = dict(zip(numeric_x1, sorted_tenors1))
    combined.update(dict(zip(numeric_x2, sorted_tenors2)))
    cx = sorted(combined.keys())
    fig2.update_layout(
        title=f"{curve_key} - {date_str} vs {compare_date_str}",
        xaxis_title="Tenor (Years to Maturity)", yaxis_title="Rate / Discount Factor",
        height=450, hovermode="closest", template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(tickvals=cx, ticktext=[combined[x] for x in cx], tickangle=-45),
    )
    common_tenors = [t for t in sorted_tenors1 if t in tenors2]
    if common_tenors:
        df_diff = pd.DataFrame({
            "Tenor": common_tenors,
            date_str: [tenors1[t] for t in common_tenors],
            compare_date_str: [tenors2[t] for t in common_tenors],
            "Change": [round(tenors1[t] - tenors2[t], 6) for t in common_tenors],
        })
        cols = [{"name": i, "id": i} for i in df_diff.columns]
        for c in cols:
            if c["name"] != "Tenor":
                c["type"] = "numeric"
                c["format"] = Format(precision=4, scheme=Scheme.fixed)
        table = PerspectiveDataTable(
            data=df_diff.to_dict("records"), columns=cols,
            style_header={"backgroundColor": "#222222", "color": "white"},
            style_cell={"backgroundColor": "#111111", "color": "white"},
        )
        return dbc.Row([
            dbc.Col([html.H5("Difference"), table], md=4),
            dbc.Col([html.H5("Comparison Plot"), dcc.Graph(figure=fig2, style={"height": "450px", "width": "100%", "minHeight": "0"})], md=8),
        ])
    return html.Div([html.H5("Comparison Plot"), dcc.Graph(figure=fig2, style={"height": "450px", "width": "100%", "minHeight": "0"})])


@app.callback(
    [
        Output("curve-spreads-content", "children"),
        Output("curve-spreads-store", "data"),
        Output("curve-stage-structure-select", "options"),
        Output("curve-stage-structure-select", "value"),
    ],
    [Input("curve-select", "value"), Input("curve-date", "value"), Input("curve-overlay-select", "value")],
    prevent_initial_call=True,
)
def update_spreads_and_flies(curve_key, date_str, overlay_keys):
    if not curve_key or not date_str:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update
    panel, rows = _build_spreads_panel(curve_key, date_str, overlay_keys)
    opts = [{"label": f"{r['Structure']} ({r['Level (bps)']} bps)" if r["Level (bps)"] is not None else f"{r['Structure']} (UNAVAILABLE)", "value": r["Structure"]} for r in rows]
    val = rows[0]["Structure"] if rows else None
    return panel, rows, opts, val


@app.callback(
    Output("curve-stage-trade-status", "children"),
    Input("curve-stage-trade-btn", "n_clicks"),
    [
        State("curve-stage-structure-select", "value"),
        State("curve-stage-dv01", "value"),
        State("curve-spreads-store", "data"),
        State("curve-select", "value"),
        State("curve-date", "value"),
    ],
    prevent_initial_call=True,
)
def stage_curve_spread_trade(n_clicks, structure, dv01, rows, curve_key, date_str):
    if not n_clicks or not structure:
        return dash.no_update
    rec = next((r for r in (rows or []) if r.get("Structure") == structure), None)
    if rec is None or rec.get("Level (bps)") is None:
        return dbc.Alert(f"Cannot stage '{structure}': DataStatus.UNAVAILABLE.", color="warning", dismissable=True, className="mt-2 mb-0")
    ccy = str(curve_key or "").split("-")[0][:3]
    rationale = f"Curve snapshot {curve_key} @ {date_str}, level={rec['Level (bps)']}bps"
    return stage_rates_trade_idea(
        structure=structure,
        legs=f"{curve_key} {rec.get('Legs', structure)}",
        dv01=dv01,
        carry_roll_bps=None,
        z_score=None,
        source_page="/curve-hub",
        currency=ccy,
        rationale=rationale,
    )


@app.callback(
    [
        Output("curve-ops-status", "children"),
        Output("curve-ops-poll-interval", "disabled"),
    ],
    [
        Input("curve-ops-refresh-preloaded-btn", "n_clicks"),
        Input("curve-ops-refresh-selected-btn", "n_clicks"),
        Input("curve-ops-purge-btn", "n_clicks"),
        Input("curve-ops-preload-toggle-btn", "n_clicks"),
        Input("curve-ops-poll-interval", "n_intervals"),
    ],
    State("curve-ops-preload-curve-select", "value"),
    prevent_initial_call=True,
)
def handle_curve_ops_action(n_pre, n_sel, n_purge, n_toggle, _n_int, selected_curves):
    triggered = getattr(dash.ctx, "triggered_id", None)
    if triggered == "curve-ops-purge-btn" and n_purge:
        res = purge_curve_cache()
        return dbc.Alert(res.get("message", "Cache purge complete."), color="success" if res.get("cleared") else "info", dismissable=True), True
    if triggered == "curve-ops-preload-toggle-btn" and n_toggle:
        keys = list(selected_curves or [])
        if not keys:
            return dbc.Alert("Select one or more curves to toggle preload flag.", color="warning", dismissable=True), True
        reg = load_registry().get("curves", {})
        for ck in keys:
            curr = bool(reg.get(ck, {}).get("preload", False))
            toggle_preload(ck, not curr)
        return dbc.Alert(f"Toggled preload flag for {len(keys)} curve(s): {', '.join(keys)}.", color="success", dismissable=True), True
    if triggered == "curve-ops-refresh-preloaded-btn" and n_pre:
        job = submit_rates_job(_OPS_JOB_KEY, refresh_preloaded_curves)
        msg = "Refresh already running (single-flight guard)." if job["status"] == "RUNNING" else "Submitted background refresh for preloaded curves..."
        return dbc.Alert(msg, color="info", dismissable=True), False
    if triggered == "curve-ops-refresh-selected-btn" and n_sel:
        keys = tuple(selected_curves or [])
        if not keys:
            return dbc.Alert("Select one or more curves before clicking Refresh Selected.", color="warning", dismissable=True), True
        job = submit_rates_job(_OPS_JOB_KEY, refresh_selected_curves, keys)
        msg = "Refresh already running (single-flight guard)." if job["status"] == "RUNNING" else f"Submitted background refresh for {len(keys)} selected curve(s)..."
        return dbc.Alert(msg, color="info", dismissable=True), False
    st = get_rates_job_status(_OPS_JOB_KEY)
    if st["status"] == "RUNNING":
        return dbc.Alert("Curve refresh running in background...", color="info"), False
    if st["status"] == "DONE":
        res = st["result"]
        status_str = getattr(res, "status", "COMPLETED")
        recs = getattr(res, "records_updated", 0)
        return dbc.Alert(f"Background curve refresh {status_str}: {recs} records updated.", color="success" if status_str == "COMPLETED" else "warning", dismissable=True), True
    if st["status"] == "ERROR":
        return dbc.Alert(f"Background curve refresh failed: {st['error']}", color="danger", dismissable=True), True
    return dash.no_update, True
