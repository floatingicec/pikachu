"""Central Bank Policy Monitor & Hawk/Dove Speech Classifier Dash tab.

Strictly Zero-Mock: all policy rates, CME FedWatch probabilities, multi-meeting
FOMC implied rate paths, breakevens, real yields, and cross-currency sovereign
divergence metrics are loaded live from ``CBPolicyMonitor`` and canonical DAO
sources. When a feed is unavailable, the UI fails closed with an explicit alert.
"""

from __future__ import annotations

from datetime import date
import math

import dash
from dash import html, dcc, Input, Output, State, callback
import dash_bootstrap_components as dbc
from dash_iconify import DashIconify
import numpy as np
import pandas as pd
import plotly.graph_objects as go

from src.core.economic_calendar import get_next_cb_meeting
from src.dash_app.app import cache
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.dash_app.components.rates_desk_chrome import render_rates_provenance_bar
from src.core.copilot_commands import DESK_COMMAND_SPECS, consume_copilot_page_command
from src.dash_app.utils import apply_plotly_theme
from src.data.access.types import DataStatus
from src.rag.scorers.hawk_dove_cascade import HawkDoveCascadeScorer
from src.risk.cb_policy_monitor import (
    CBPolicyMonitor,
    OIS_TENOR_YEARS,
    build_fomc_path_comparison,
)
from src.risk.taylor_rule_engine import TaylorRuleEngine

_COMPARE_STYLE: dict[str, tuple[str, str, str]] = {
    "1W": ("1W Ago", "#ffd43b", "dash"),
    "1M": ("1M Ago", "#ff922b", "dashdot"),
    "3M": ("3M Ago", "#f06595", "dot"),
}
_DEFAULT_COMPARE_OFFSETS: list[str] = ["1W", "1M"]


@cache.memoize(timeout=300)
def cached_fetch_all():
    try:
        from src.data.access.materialized_views import (
            VIEW_CB_POLICY,
            get_default_materialized_store,
            hydrate_cb_policy_monitor,
            pack_cb_policy_monitor,
        )
        store = get_default_materialized_store()
        if store is not None:
            rec = store.load_latest_view(VIEW_CB_POLICY)
            if rec is not None and isinstance(rec.payload, dict):
                return hydrate_cb_policy_monitor(rec.payload)
    except Exception:
        store = None
    monitor = CBPolicyMonitor()
    monitor.refresh()
    try:
        if store is not None:
            store.save_view(VIEW_CB_POLICY, pack_cb_policy_monitor(monitor), ttl_seconds=43_200)
    except Exception:
        pass
    return monitor


def layout():
    return dbc.Container([
        dbc.Tabs([
            dbc.Tab(label="🏦 Market Policy Rates & Yield Paths", tab_id="cb-tab-market", label_class_name="fw-semibold"),
            dbc.Tab(label="🎙️ Hawk/Dove Speech Classifier", tab_id="cb-tab-hawk-dove", label_class_name="fw-semibold"),
            dbc.Tab(label="📐 Taylor Rule & Policy Neutrality", tab_id="cb-tab-taylor", label_class_name="fw-semibold"),
        ], id="cb-main-tabs", active_tab="cb-tab-market", className="mb-4"),

        dcc.Loading(html.Div(id="cb-tab-content")),
    ], fluid=True, className="mt-3")


def _map_country_to_taylor_region(country: str | None) -> str:
    """Map ISO country or currency code to a cb-taylor-region dropdown option."""
    code = str(country or "").strip().upper()
    if code in {"US", "USA", "EU", "EUR", "UK", "GB", "GBP", "JP", "JPY", "CA", "CAD", "AU", "AUD", "NZ", "NZD"}:
        return "G7"
    if code in {"SG", "SGD", "KR", "KRW", "CN", "CNH", "CNY", "HK", "HKD", "IN", "INR", "TH", "THB", "TW", "TWD"}:
        return "Asia"
    return "ALL"


@callback(
    Output("cb-main-tabs", "active_tab"),
    Input("copilot-page-command", "data"),
    Input("url", "pathname"),
    prevent_initial_call=True,
)
def apply_cb_policy_copilot_command(cmd, pathname):
    """Apply Copilot subtab navigation commands strictly when on /cb-policy."""
    norm_path = str(pathname or "").strip().lower().rstrip("/")
    if norm_path != "/cb-policy":
        return dash.no_update
    parsed = consume_copilot_page_command(cmd, "/cb-policy")
    if not parsed:
        return dash.no_update
    subtab = parsed.get("subtab")
    if subtab in DESK_COMMAND_SPECS["/cb-policy"]["subtabs"]:
        return subtab
    return dash.no_update


@callback(
    Output("cb-tab-content", "children"),
    Input("cb-main-tabs", "active_tab"),
    State("copilot-page-command", "data"),
)
def render_cb_tab(active_tab, copilot_cmd=None):
    if active_tab == "cb-tab-hawk-dove":
        return _render_hawk_dove_classifier_view()
    if active_tab == "cb-tab-taylor":
        parsed = consume_copilot_page_command(copilot_cmd, "/cb-policy")
        country = (parsed or {}).get("params", {}).get("country")
        return _render_taylor_neutrality_view(default_region=_map_country_to_taylor_region(country))
    return _render_market_rates_view()


# =============================================================================
# SUB-VIEW 1: MARKET RATES & YIELD PATHS (LIVE ZERO-MOCK)
# =============================================================================

def _resolve_next_fomc_meeting(meeting_date: str | None = None, *, as_of: date | None = None) -> str:
    """Return the strictly upcoming FOMC meeting date from the official calendar."""
    ref = as_of or date.today()
    ref_iso = ref.isoformat()
    d = str(meeting_date or "").strip()[:10]
    if d and d >= ref_iso:
        return d
    return get_next_cb_meeting("FOMC", as_of=ref) or "TBD"


def _normalize_prob_pct(val) -> float:
    """Interpret probabilities strictly as 0..100 percentage points without mis-scaling <= 1%."""
    if val is None:
        return 0.0
    try:
        v = float(val)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(v):
        return 0.0
    return max(0.0, min(100.0, v))


def _format_prob_label(prob: float) -> str:
    """Format a 0..100 probability cleanly without rounding small non-zero values to 0%."""
    if 0.0 < prob < 1.0 or (abs(prob - round(prob)) >= 0.05):
        return f"{prob:.1f}%"
    return f"{prob:.0f}%"


def _finite_float(val) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _unavailable_alert(section: str, detail: str = "") -> dbc.Alert:
    suffix = f" ({detail})" if detail else ""
    return dbc.Alert(
        f"{section} unavailable{suffix}. No hardcoded benchmark or synthetic data was substituted.",
        color="warning",
        className="mb-3",
    )


def _build_fed_snapshot_view(snap: dict | None):
    """Format live Fed funds rate, next FOMC meeting, Taylor estimate, GDP nowcast, and implied probabilities."""
    if not snap or str(snap.get("data_status", "")).upper() == "UNAVAILABLE":
        return _unavailable_alert("Live Federal Reserve policy rate snapshot")

    curr_rate = _finite_float(snap.get("current_rate"))
    if curr_rate is None:
        return _unavailable_alert("Live Federal Reserve policy rate snapshot", "missing effective rate")

    rng_str = str(snap.get("current_range") or "N/A")
    next_m = _resolve_next_fomc_meeting(snap.get("next_meeting"))
    implied_post = _finite_float(snap.get("implied_post_rate"))
    priced_bps = _finite_float(snap.get("priced_change_bps"))
    contract_used = str(snap.get("contract_used") or "").strip()

    taylor_est = _finite_float(snap.get("taylor_rule_estimate"))
    gdp_now = _finite_float(snap.get("gdp_nowcast"))

    if implied_post is not None and priced_bps is not None:
        next_sub = f"Implied: {implied_post:.2f}% ({priced_bps:+.1f} bps" + (f" via {contract_used})" if contract_used else ")")
    else:
        next_sub = "Official FOMC calendar"

    if taylor_est is not None:
        taylor_val_str = f"{taylor_est:.2f}%"
        taylor_sub = f"Gap: {taylor_est - curr_rate:+.2f}%"
    else:
        taylor_val_str = "N/A"
        taylor_sub = "Macro inputs unavailable"

    gdp_val_str = f"{gdp_now:.1f}%" if gdp_now is not None else "N/A"

    sofr_rate = _finite_float(snap.get("sofr_rate"))
    sofr_line = (
        f" | SOFR: {sofr_rate:.2f}% ({(sofr_rate - curr_rate) * 100:+.1f}bp)"
        if sofr_rate is not None
        else ""
    )

    kpi_cards = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("Fed Funds (EFFR) / SOFR", className="text-muted"),
            html.H4(f"{curr_rate:.2f}%", className="text-primary mb-1"),
            html.Small(f"Target: {rng_str}{sofr_line}", className="text-muted"),
        ])), md=3, sm=6, className="mb-2"),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("Next FOMC Meeting", className="text-muted"),
            html.H4(str(next_m), className="text-info mb-1"),
            html.Small(next_sub, className="text-muted"),
        ])), md=3, sm=6, className="mb-2"),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("Taylor Rule Est.", className="text-muted"),
            html.H4(taylor_val_str, className="text-warning mb-1"),
            html.Small(taylor_sub, className="text-muted"),
        ])), md=3, sm=6, className="mb-2"),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("US Real GDP (QoQ Ann.)", className="text-muted"),
            html.H4(gdp_val_str, className="text-success mb-1"),
            html.Small("Canonical Macro Feed", className="text-muted"),
        ])), md=3, sm=6, className="mb-2"),
    ], className="mb-3")

    labels = ["Cut 50bp", "Cut 25bp", "Hold", "Hike 25bp", "Hike 50bp"]
    raw_probs = [
        snap.get("cut_50bp_prob"),
        snap.get("cut_25bp_prob"),
        snap.get("hold_prob"),
        snap.get("hike_25bp_prob"),
        snap.get("hike_50bp_prob"),
    ]
    if all(p is None for p in raw_probs):
        prob_section = _unavailable_alert("CME FedWatch implied probabilities", "FF futures unavailable")
    else:
        probs = [_normalize_prob_pct(p) for p in raw_probs]
        colors = ["#ff1744", "#ffa000", "#00c853", "#ffa000", "#ff1744"]
        max_prob = max(probs) if probs else 0.0

        prob_cols = []
        for label, prob, color in zip(labels, probs, colors):
            is_dominant = prob > 0.0 and prob == max_prob
            border_style = f"2px solid {color}" if is_dominant else f"1px solid {color}40"
            prob_cols.append(dbc.Col(
                html.Div([
                    html.Div(_format_prob_label(prob), style={"fontSize": "24px", "fontWeight": "bold", "color": color}),
                    html.Div(label, style={"fontSize": "11px", "color": "#a0aec0"}),
                ], style={
                    "textAlign": "center",
                    "padding": "12px",
                    "borderRadius": "8px",
                    "backgroundColor": f"{color}15",
                    "border": border_style,
                }),
                md=2, sm=4, className="mb-2",
            ))
        prob_section = dbc.Row(prob_cols, className="justify-content-center mb-3")

    return html.Div([
        kpi_cards,
        html.H5(f"Implied Probabilities — Next FOMC ({next_m})", className="mt-3 mb-2"),
        prob_section,
    ])


def _build_fomc_and_ff_figures(
    path_df: pd.DataFrame | None,
    ff_curve: dict | None,
    curr_rate: float | None,
    compare_offsets: list[str] | tuple[str, ...] | None = None,
    comparison: dict | None = None,
) -> tuple[go.Figure | None, go.Figure | None, list]:
    """Build FOMC meeting implied rate path & FF1..FF12 curve figures with optional 1W / 1M / 3M overlays."""
    selected = [str(x).strip().upper() for x in (compare_offsets or []) if str(x).strip().upper() in _COMPARE_STYLE]
    curves_map = (comparison or {}).get("curves", {}) if isinstance(comparison, dict) else {}
    now_curve_meta = curves_map.get("NOW", {}) if isinstance(curves_map, dict) else {}
    now_date_lbl = str(now_curve_meta.get("as_of_date") or "").strip()
    now_suffix = f" ({now_date_lbl})" if now_date_lbl else ""

    path_fig: go.Figure | None = None
    ff_fig: go.Figure | None = None
    shift_badges: list = []

    if path_df is not None and not path_df.empty:
        work = path_df.copy()
        work["implied_post_rate"] = pd.to_numeric(work["implied_post_rate"], errors="coerce")
        work["cumulative_bps"] = pd.to_numeric(work["cumulative_bps"], errors="coerce")
        work = work.dropna(subset=["implied_post_rate"])

        if not work.empty:
            x_meetings = work["meeting_date"].astype(str).tolist()
            now_m_rates = {m: float(r) for m, r in zip(x_meetings, work["implied_post_rate"])}
            path_fig = go.Figure()
            path_fig.add_trace(go.Bar(
                x=x_meetings,
                y=work["cumulative_bps"].fillna(0.0).astype(float).tolist(),
                name="Cumulative Change (bps)",
                yaxis="y2",
                marker_color="rgba(0, 212, 255, 0.24)",
                hovertemplate="Meeting: %{x}<br>Cumulative: %{y:+.1f} bps<extra></extra>",
            ))
            path_fig.add_trace(go.Scatter(
                x=x_meetings,
                y=work["implied_post_rate"].astype(float).tolist(),
                mode="lines+markers+text",
                name=f"Now{now_suffix}",
                text=[f"{v:.2f}%" for v in work["implied_post_rate"]],
                textposition="top center",
                line=dict(color="#00f5d4", width=2.8),
                marker=dict(size=8, color="#00f5d4"),
                hovertemplate="Meeting: %{x}<br>Now Implied Rate: %{y:.2f}%<extra></extra>",
            ))
            for key in selected:
                hist = curves_map.get(key)
                if not hist:
                    continue
                hist_rates = hist.get("meeting_rates") or {}
                xs_h, ys_h, deltas_h = [], [], []
                for m in x_meetings:
                    rv = _finite_float(hist_rates.get(m))
                    if rv is not None:
                        xs_h.append(m)
                        ys_h.append(round(rv, 4))
                        now_v = now_m_rates.get(m)
                        deltas_h.append(round((now_v - rv) * 100.0, 1) if now_v is not None else 0.0)
                if xs_h:
                    lbl_base, clr, dash_style = _COMPARE_STYLE[key]
                    dt_s = str(hist.get("as_of_date") or "")
                    trace_lbl = f"{lbl_base} ({dt_s})" if dt_s else lbl_base
                    path_fig.add_trace(go.Scatter(
                        x=xs_h,
                        y=ys_h,
                        customdata=deltas_h,
                        mode="lines+markers",
                        name=trace_lbl,
                        line=dict(color=clr, width=2.0, dash=dash_style),
                        marker=dict(size=5, color=clr),
                        hovertemplate=(
                            f"{trace_lbl}<br>Meeting: %{{x}}<br>"
                            "Implied Rate: %{y:.2f}%<br>"
                            "Repricing (Now − Hist): %{customdata:+.1f} bps<extra></extra>"
                        ),
                    ))
                    # Add shift summary badge at the furthest overlapping meeting
                    far_delta = deltas_h[-1]
                    b_color = "danger" if far_delta > 2.0 else ("success" if far_delta < -2.0 else "secondary")
                    shift_badges.append(
                        dbc.Badge(
                            f"vs {key} ({xs_h[-1][:7]}): {far_delta:+.1f} bps",
                            color=b_color,
                            className="me-1 px-2 py-1",
                        )
                    )
            if curr_rate is not None:
                path_fig.add_hline(
                    y=curr_rate,
                    line_dash="dash",
                    line_color="#ffbe0b",
                    annotation_text=f"Current EFFR ({curr_rate:.2f}%)",
                )
            path_fig.update_layout(
                title="Upcoming FOMC Meeting Implied Rate Path (Calendar-Aligned Now vs. Historical)",
                height=385,
                yaxis=dict(title="Implied Rate (%)"),
                yaxis2=dict(title="Cumulative (bps)", overlaying="y", side="right", showgrid=False),
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0),
            )
            path_fig = apply_plotly_theme(path_fig)

    if ff_curve:
        def _ff_sort_key(item):
            k = str(item[0]).upper().replace(" COMDTY", "").strip()
            digits = "".join(ch for ch in k if ch.isdigit())
            return (int(digits) if digits else 999, k)

        sorted_ff = []
        for k, v in sorted(ff_curve.items(), key=_ff_sort_key):
            fv = _finite_float(v)
            if fv is not None:
                implied_rate = (100.0 - fv) if fv > 50.0 else fv
                sorted_ff.append((str(k).replace(" Comdty", "").strip().upper(), round(implied_rate, 4)))

        if sorted_ff:
            ff_labels = [x[0] for x in sorted_ff]
            now_ff_map = {x[0]: x[1] for x in sorted_ff}
            ff_fig = go.Figure()
            ff_fig.add_trace(go.Scatter(
                x=ff_labels,
                y=[x[1] for x in sorted_ff],
                mode="lines+markers",
                name=f"Now{now_suffix}",
                line=dict(color="#00d4ff", width=2.8),
                marker=dict(size=7, color="#00d4ff"),
                hovertemplate="%{x} Now: %{y:.3f}%<extra></extra>",
            ))
            for key in selected:
                hist = curves_map.get(key)
                if not hist:
                    continue
                hist_ff = hist.get("ff_rates") or {}
                xs_f, ys_f, deltas_f = [], [], []
                for lbl in ff_labels:
                    rv = _finite_float(hist_ff.get(lbl))
                    if rv is not None:
                        xs_f.append(lbl)
                        ys_f.append(round(rv, 4))
                        deltas_f.append(round((now_ff_map[lbl] - rv) * 100.0, 1))
                if xs_f:
                    lbl_base, clr, dash_style = _COMPARE_STYLE[key]
                    dt_s = str(hist.get("as_of_date") or "")
                    trace_lbl = f"{lbl_base} ({dt_s})" if dt_s else lbl_base
                    ff_fig.add_trace(go.Scatter(
                        x=xs_f,
                        y=ys_f,
                        customdata=deltas_f,
                        mode="lines+markers",
                        name=trace_lbl,
                        line=dict(color=clr, width=2.0, dash=dash_style),
                        marker=dict(size=5, color=clr),
                        hovertemplate=(
                            f"{trace_lbl}<br>%{{x}}: %{{y:.3f}}%<br>"
                            "Repricing (Now − Hist): %{customdata:+.1f} bps<extra></extra>"
                        ),
                    ))
            if curr_rate is not None:
                ff_fig.add_hline(y=curr_rate, line_dash="dot", line_color="#ffbe0b")
            ff_fig.update_layout(
                title="Fed Funds Futures Implied Rate Curve (FF1..FF12)",
                xaxis_title="Contract",
                yaxis_title="Implied Rate (%)",
                height=385,
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0),
            )
            ff_fig = apply_plotly_theme(ff_fig)

    return path_fig, ff_fig, shift_badges


def _build_fomc_path_section(monitor, snap: dict | None, compare_offsets: list[str] | None = None):
    """Build Live Market-Implied FOMC Rate Path & FF1..FF12 Curve section with 1W/1M/3M historical comparison."""
    path_df = pd.DataFrame()
    ff_curve: dict = {}
    snapshots: dict = {}
    if monitor is not None:
        try:
            path_df = monitor.get_fomc_meeting_path()
        except Exception:
            path_df = pd.DataFrame()
        try:
            ff_curve = monitor.get_ff_curve() or {}
        except Exception:
            ff_curve = {}
        try:
            if hasattr(monitor, "get_curve_comparison_snapshots"):
                snapshots = monitor.get_curve_comparison_snapshots() or {}
        except Exception:
            snapshots = {}

    if (path_df is None or path_df.empty) and not ff_curve:
        return html.Div([
            html.H4("Live Market-Implied FOMC Rate Path (Fed Funds Futures)", className="mt-4"),
            _unavailable_alert("Fed Funds futures implied FOMC rate path"),
        ])

    active_offsets = _DEFAULT_COMPARE_OFFSETS if compare_offsets is None else list(compare_offsets)
    meeting_dates = path_df["meeting_date"].astype(str).tolist() if (path_df is not None and not path_df.empty and "meeting_date" in path_df.columns) else None
    comparison = build_fomc_path_comparison(meeting_dates=meeting_dates, offsets=("1W", "1M", "3M"), snapshots=snapshots) if snapshots else {}

    curr_rate = _finite_float(snap.get("current_rate")) if isinstance(snap, dict) else None
    path_fig, ff_fig, shift_badges = _build_fomc_and_ff_figures(
        path_df,
        ff_curve,
        curr_rate,
        compare_offsets=active_offsets,
        comparison=comparison,
    )

    compare_bar = dbc.Row([
        dbc.Col([
            html.Span("Compare Curve vs:", className="small text-muted fw-semibold me-2"),
            dbc.Checklist(
                id="cb-curve-compare",
                options=[
                    {"label": " 1W Ago", "value": "1W"},
                    {"label": " 1M Ago", "value": "1M"},
                    {"label": " 3M Ago", "value": "3M"},
                ],
                value=active_offsets,
                inline=True,
                switch=True,
                className="d-inline-flex gap-3 small mb-0",
            ),
        ], md=6, className="d-flex align-items-center flex-wrap"),
        dbc.Col(
            html.Div(id="cb-curve-shift-badges", children=shift_badges, className="d-flex flex-wrap justify-content-md-end gap-1"),
            md=6,
            className="d-flex align-items-center justify-content-md-end mt-2 mt-md-0",
        ),
    ], className="mb-2 align-items-center")

    children = [
        html.H4("Live Market-Implied FOMC Rate Path (Fed Funds Futures)", className="mt-4"),
        html.P(
            "CME FedWatch implied post-meeting rates, cumulative bps priced across upcoming FOMC meetings, and FF1..FF12 futures curve. Toggle 1W / 1M / 3M Ago to compare curve repricing.",
            className="text-muted mb-2",
        ),
        compare_bar,
    ]

    chart_cols = []
    if path_fig is not None:
        chart_cols.append(dbc.Col(dcc.Graph(id="cb-fomc-path-graph", figure=path_fig), md=7))
    if ff_fig is not None:
        chart_cols.append(dbc.Col(dcc.Graph(id="cb-ff-curve-graph", figure=ff_fig), md=5 if chart_cols else 12))

    if chart_cols:
        children.append(dbc.Row(chart_cols, className="mb-3"))

    if path_df is not None and not path_df.empty:
        disp = pd.DataFrame({
            "Meeting": path_df["meeting_date"].astype(str),
            "Contract": path_df["contract_used"].astype(str),
            "Pre Rate": path_df["pre_rate"].apply(lambda x: f"{float(x):.2f}%" if _finite_float(x) is not None else "N/A"),
            "Implied Post": path_df["implied_post_rate"].apply(lambda x: f"{float(x):.2f}%" if _finite_float(x) is not None else "N/A"),
            "Step (bps)": path_df["step_change_bps"].apply(lambda x: f"{float(x):+.1f}" if _finite_float(x) is not None else "N/A"),
            "Cumul. (bps)": path_df["cumulative_bps"].apply(lambda x: f"{float(x):+.1f}" if _finite_float(x) is not None else "N/A"),
            "Cut 25bp": path_df["cut_25bp_prob"].apply(lambda x: _format_prob_label(_normalize_prob_pct(x))),
            "Hold": path_df["hold_prob"].apply(lambda x: _format_prob_label(_normalize_prob_pct(x))),
            "Hike 25bp": path_df["hike_25bp_prob"].apply(lambda x: _format_prob_label(_normalize_prob_pct(x))),
            "Dominant": path_df["dominant_outcome"].astype(str) + " (" + path_df["dominant_prob"].apply(lambda x: _format_prob_label(_normalize_prob_pct(x))) + ")",
        })
        path_table = PerspectiveDataTable(
            data=disp.to_dict("records"),
            columns=[{"name": c, "id": c} for c in disp.columns],
            style_table={"overflowX": "auto"},
            style_cell={"textAlign": "left"},
            style_header={"backgroundColor": "rgb(30, 30, 30)", "color": "white"},
            style_data={"backgroundColor": "rgb(50, 50, 50)", "color": "white"},
        )
        children.append(path_table)

    return html.Div(children)


def _format_global_cb_row(r: dict) -> dict[str, str]:
    rate = _finite_float(r.get("current_rate"))
    taylor = _finite_float(r.get("taylor_rule_estimate"))
    mkt_spread = _finite_float(r.get("market_spread_bps"))
    ois_3m, ois_1y = _finite_float(r.get("ois_3m")), _finite_float(r.get("ois_1y"))
    ois_1y_bps = _finite_float(r.get("ois_1y_implied_bps"))
    hike_p, cut_p, hold_p = _finite_float(r.get("hike_25bp_prob")), _finite_float(r.get("cut_25bp_prob")), _finite_float(r.get("hold_prob"))
    if hike_p is not None and hold_p is not None:
        imp = f"Hike {hike_p:.0f}% / Hold {hold_p:.0f}%" if hike_p >= (cut_p or 0.0) else f"Cut {cut_p:.0f}% / Hold {hold_p:.0f}%"
    else:
        imp = "N/A"
    pol_dt = str(r.get("as_of_date") or "")[:10]
    pol_disp = f"{rate:.2f}%" if rate is not None else str(r.get("current_range") or "N/A")
    if rate is not None and pol_dt:
        pol_disp = f"{pol_disp} ({pol_dt[5:]})"
    mkt_disp = str(r.get("market_rate_display") or "N/A")
    mkt_dt = str(r.get("market_rate_as_of") or "")[:10]
    if mkt_disp != "N/A" and mkt_dt:
        mkt_disp = f"{mkt_disp} ({mkt_dt[5:]})"
    ois_lbl = str(r.get("ois_curve_label") or "")
    ois_dt = str(r.get("ois_as_of") or "")[:10]
    ois_disp = f"{ois_lbl} ({ois_dt[5:]})" if (ois_lbl and ois_dt) else (ois_lbl or "N/A")
    return {
        "Central Bank": str(r.get("central_bank") or ""),
        "CCY": str(r.get("currency") or ""),
        "Policy Rate": pol_disp,
        "Market Rate (Bench)": mkt_disp,
        "Mkt − Pol (bps)": f"{mkt_spread:+.1f}" if mkt_spread is not None else "N/A",
        "OIS / Swap Curve": ois_disp,
        "3M OIS": f"{ois_3m:.2f}%" if ois_3m is not None else "N/A",
        "1Y OIS": f"{ois_1y:.2f}%" if ois_1y is not None else "N/A",
        "1Y − Pol (bps)": f"{ois_1y_bps:+.1f}" if ois_1y_bps is not None else "N/A",
        "Next Meeting": str(r.get("next_meeting") or "TBD")[:10],
        "Market Implied": imp,
        "Taylor Rule": f"{taylor:.2f}%" if taylor is not None else "N/A",
        "Gap (T − P)": f"{taylor - rate:+.2f}%" if (taylor is not None and rate is not None) else "N/A",
    }


def _build_global_ois_curves_chart(monitor):
    """Build multi-currency short-end OIS/swap curve chart on continuous maturity years."""
    curves = {}
    if monitor is not None and hasattr(monitor, "get_global_ois_curves"):
        try:
            curves = monitor.get_global_ois_curves() or {}
        except Exception:
            curves = {}
    if not curves:
        return None
    fig = go.Figure()
    for cb_code, entry in curves.items():
        pts = sorted(
            ((OIS_TENOR_YEARS[t], float(v), t) for t, v in (entry.get("tenors") or {}).items()
             if t in OIS_TENOR_YEARS and _finite_float(v) is not None),
            key=lambda item: item[0],
        )
        if len(pts) < 2:
            continue
        ccy, lbl = str(entry.get("currency") or cb_code), str(entry.get("curve_label") or "OIS")
        dt_s = str(entry.get("as_of_date") or "")[:10]
        trace_name = lbl if lbl.upper().startswith(ccy.upper()) else f"{ccy} {lbl}"
        fig.add_trace(go.Scatter(
            x=[p[0] for p in pts], y=[p[1] for p in pts], text=[p[2] for p in pts],
            mode="lines+markers", marker=dict(size=5), name=trace_name,
            hovertemplate=f"{trace_name} ({dt_s})<br>Tenor: %{{text}} (%{{x:.2f}}Y)<br>Rate: %{{y:.2f}}%<extra></extra>",
        ))
    if not fig.data:
        return None
    fig.update_layout(
        title="Global Short-End OIS & Swap Curves (1W–5Y, Numeric Time Axis)",
        height=410,
        margin=dict(t=48, b=115, l=50, r=20),
        xaxis=dict(
            type="linear",
            tickvals=[0.25, 0.5, 1.0, 2.0, 3.0, 5.0],
            ticktext=["3M", "6M", "1Y", "2Y", "3Y", "5Y"],
        ),
        yaxis_title="Rate (%)",
        legend=dict(orientation="h", yanchor="top", y=-0.18, xanchor="left", x=0.0),
    )
    return dcc.Graph(id="cb-global-ois-curves-graph", figure=apply_plotly_theme(fig), className="mt-3")


def _build_policy_market_rates_chart(monitor):
    """Build trailing 180D line chart of policy-linked overnight/money-market rates."""
    mkt_df = pd.DataFrame()
    if monitor is not None and hasattr(monitor, "get_policy_market_rates"):
        try:
            mkt_df = _clean_ts_frame(monitor.get_policy_market_rates())
        except Exception:
            mkt_df = pd.DataFrame()
    if mkt_df.empty:
        return None
    fig = go.Figure()
    for col in mkt_df.columns:
        s = mkt_df[col].dropna()
        if not s.empty:
            fig.add_trace(go.Scatter(
                x=[pd.Timestamp(t).strftime("%Y-%m-%d") for t in s.index],
                y=s.astype(float).tolist(),
                mode="lines",
                name=str(col),
            ))
    fig.update_layout(
        title="Policy-Linked Money Market Benchmark Rates (180D)",
        height=410,
        margin=dict(t=48, b=115, l=50, r=20),
        yaxis_title="Rate (%)",
        legend=dict(orientation="h", yanchor="top", y=-0.18, xanchor="left", x=0.0),
    )
    return dcc.Graph(id="cb-policy-market-rates-graph", figure=apply_plotly_theme(fig), className="mt-3")


def _build_global_cb_snapshots_section(monitor):
    """Render live global central bank policy rates, market benchmarks, OIS curves, and Taylor gaps."""
    df = pd.DataFrame()
    if monitor is not None and hasattr(monitor, "get_global_cb_snapshots"):
        try:
            df = monitor.get_global_cb_snapshots()
        except Exception:
            df = pd.DataFrame()
    if df is None or df.empty:
        return html.Div([
            html.H4("Global Central Bank Policy, Benchmarks & OIS Curves (Live DAO)", className="mt-4"),
            _unavailable_alert("Global central bank policy snapshots"),
        ])
    rows = [_format_global_cb_row(r) for r in df.to_dict("records")]
    tbl = PerspectiveDataTable(
        data=rows,
        columns=[{"name": k, "id": k} for k in rows[0].keys()],
        style_table={"overflowX": "auto"},
        style_cell={"textAlign": "left"},
        style_header={"backgroundColor": "rgb(30, 30, 30)", "color": "white"},
        style_data={"backgroundColor": "rgb(50, 50, 50)", "color": "white"},
    )
    children = [
        html.H4("Global Central Bank Policy, Benchmarks & OIS Curves (Live DAO)", className="mt-4"),
        html.P(
            "Official policy rates paired with live overnight benchmarks and short-end OIS/swap curves "
            "(SOFR OIS, €STR OIS, SONIA OIS, TONAR OIS, AONIA OIS, 7D-Repo OIS, KRW NDIRS, NZD/CAD 3M Swaps, SORA OIS) "
            "with date-aligned spreads.",
            className="text-muted mb-2",
        ),
        tbl,
    ]
    ois_chart = _build_global_ois_curves_chart(monitor)
    mkt_chart = _build_policy_market_rates_chart(monitor)
    chart_cols = []
    if ois_chart is not None:
        chart_cols.append(dbc.Col(ois_chart, lg=6 if mkt_chart is not None else 12))
    if mkt_chart is not None:
        chart_cols.append(dbc.Col(mkt_chart, lg=6 if ois_chart is not None else 12))
    if chart_cols:
        children.append(dbc.Row(chart_cols))
    return html.Div(children)


def _clean_ts_frame(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    work = df.apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
    work = work.dropna(how="all")
    return work


def _build_policy_view(monitor=None):
    # 1. Fed Snapshot
    snap = None
    if monitor is not None:
        try:
            snap = monitor.get_fed_snapshot()
        except Exception:
            snap = None

    fed_snapshot_view = _build_fed_snapshot_view(snap)
    if snap and str(snap.get("data_status", "")).upper() != "UNAVAILABLE" and _finite_float(snap.get("current_rate")) is not None:
        unemp = _finite_float(snap.get("unemployment"))
        ogap = _finite_float(snap.get("output_gap"))
        unemp_str = f"{unemp:.1f}%" if unemp is not None else "N/A"
        ogap_str = f"{ogap:+.2f}pp" if ogap is not None else "N/A"
        caption = html.Small(
            f"Source: {snap.get('source', 'CME FedWatch / Live DAO')} | "
            f"Last updated: {snap.get('last_updated') or 'N/A'} | "
            f"Status: {snap.get('data_status', 'VALID')} | "
            f"Unemployment: {unemp_str} | Output gap: {ogap_str}",
            className="text-muted",
        )
    else:
        caption = html.Small("Status: UNAVAILABLE — awaiting live canonical rate feeds.", className="text-muted")

    fed_div = html.Div([
        html.H4("Federal Reserve — Policy Rate Snapshot"),
        html.P("Live market-implied probabilities from Fed Funds Futures (CME FedWatch methodology)", className="text-muted"),
        fed_snapshot_view,
        caption,
    ])

    # 2. Live Market-Implied FOMC Rate Path & FF1..FF12 Curve (replaces synthetic NLP chart)
    fomc_path_div = _build_fomc_path_section(monitor, snap)

    # 3. USD Breakeven Inflation (using singular get_breakeven())
    be_df = pd.DataFrame()
    if monitor is not None:
        try:
            be_df = _clean_ts_frame(monitor.get_breakeven())
        except Exception:
            be_df = pd.DataFrame()

    if be_df.empty:
        be_div = html.Div([
            html.H4("USD Breakeven Inflation"),
            html.P("10Y Breakeven and 5y5y Forward Inflation Expectation Rate", className="text-muted"),
            _unavailable_alert("USD breakeven inflation series"),
        ])
    else:
        be_fig = go.Figure()
        for col in be_df.columns:
            s = be_df[col].dropna()
            if not s.empty:
                be_fig.add_trace(go.Scatter(
                    x=[pd.Timestamp(t).strftime("%Y-%m-%d") for t in s.index],
                    y=s.astype(float).tolist(),
                    mode="lines",
                    name=str(col),
                ))
        be_fig.update_layout(title="US Breakeven Inflation Rates (%)", height=350, yaxis_title="Rate (%)")
        be_fig = apply_plotly_theme(be_fig)

        be_table_df = be_df.tail(5).copy()
        be_idx = pd.to_datetime(be_table_df.index, errors="coerce")
        be_table_df.index = be_idx.strftime("%Y-%m-%d") if not be_idx.isna().all() else be_table_df.index.astype(str)
        be_table_df = be_table_df.reset_index().rename(columns={"index": "Date"})
        for col in be_df.columns:
            be_table_df[col] = be_table_df[col].apply(lambda x: f"{float(x):.2f}%" if _finite_float(x) is not None else "N/A")
        be_table = PerspectiveDataTable(
            data=be_table_df.to_dict("records"),
            columns=[{"name": str(i), "id": str(i)} for i in be_table_df.columns],
            style_table={"overflowX": "auto"},
            style_cell={"textAlign": "left"},
            style_header={"backgroundColor": "rgb(30, 30, 30)", "color": "white"},
            style_data={"backgroundColor": "rgb(50, 50, 50)", "color": "white"},
        )
        be_div = html.Div([
            html.H4("USD Breakeven Inflation"),
            html.P("10Y Breakeven and 5y5y Forward Inflation Expectation Rate", className="text-muted"),
            dcc.Graph(figure=be_fig),
            be_table,
        ])

    # 4. USD Real Yields
    ry_df = pd.DataFrame()
    if monitor is not None:
        try:
            ry_df = _clean_ts_frame(monitor.get_real_yields())
        except Exception:
            ry_df = pd.DataFrame()

    if ry_df.empty:
        ry_div = html.Div([
            html.H4("USD Real Yields"),
            html.P("Nominal yield minus breakeven inflation = real yield", className="text-muted"),
            _unavailable_alert("USD real yield (TIPS / Nominal minus Breakeven) series"),
        ])
    else:
        ry_fig = go.Figure()
        for col in ry_df.columns:
            s = ry_df[col].dropna()
            if not s.empty:
                ry_fig.add_trace(go.Scatter(
                    x=[pd.Timestamp(t).strftime("%Y-%m-%d") for t in s.index],
                    y=s.astype(float).tolist(),
                    mode="lines",
                    name=str(col),
                ))
        ry_fig.update_layout(title="US Real Yields (TIPS) (%)", height=350, yaxis_title="Yield (%)")
        ry_fig = apply_plotly_theme(ry_fig)

        ry_table_df = ry_df.tail(5).copy()
        ry_idx = pd.to_datetime(ry_table_df.index, errors="coerce")
        ry_table_df.index = ry_idx.strftime("%Y-%m-%d") if not ry_idx.isna().all() else ry_table_df.index.astype(str)
        ry_table_df = ry_table_df.reset_index().rename(columns={"index": "Date"})
        for col in ry_df.columns:
            ry_table_df[col] = ry_table_df[col].apply(lambda x: f"{float(x):.2f}%" if _finite_float(x) is not None else "N/A")
        ry_table = PerspectiveDataTable(
            data=ry_table_df.to_dict("records"),
            columns=[{"name": str(i), "id": str(i)} for i in ry_table_df.columns],
            style_table={"overflowX": "auto"},
            style_cell={"textAlign": "left"},
            style_header={"backgroundColor": "rgb(30, 30, 30)", "color": "white"},
            style_data={"backgroundColor": "rgb(50, 50, 50)", "color": "white"},
        )
        ry_div = html.Div([
            html.H4("USD Real Yields"),
            html.P("Nominal yield minus breakeven inflation = real yield", className="text-muted"),
            dcc.Graph(figure=ry_fig),
            ry_table,
        ])

    # 5. Cross-Currency Policy Divergence
    yc = pd.DataFrame()
    div_df = pd.DataFrame()
    if monitor is not None:
        try:
            yc_raw = monitor.get_yield_comparison()
            if yc_raw is not None and not yc_raw.empty:
                yc = yc_raw.copy()
                yc["yield_2Y_pct"] = pd.to_numeric(yc["yield_2Y_pct"], errors="coerce")
                yc = yc.dropna(subset=["yield_2Y_pct"])
        except Exception:
            yc = pd.DataFrame()
        try:
            div_df = _clean_ts_frame(monitor.get_divergence())
        except Exception:
            div_df = pd.DataFrame()

    div_children = [
        html.H4("Cross-Currency Policy Divergence"),
        html.P("Dispersion of 2Y government bond yields across major central banks", className="text-muted"),
    ]
    if yc.empty:
        div_children.append(_unavailable_alert("Cross-currency 2Y sovereign yield comparison"))
    else:
        yc_vals = yc["yield_2Y_pct"].astype(float).tolist()
        yc_labels = (yc["ccy"].astype(str) + " (" + yc["code"].astype(str) + ")").tolist()
        colors_list = ["#ff1744" if v > 3.0 else "#ffa000" if v > 1.5 else "#00c853" for v in yc_vals]
        yc_fig = go.Figure()
        yc_fig.add_trace(go.Bar(
            x=yc_labels,
            y=yc_vals,
            marker_color=colors_list,
            text=[f"{v:.2f}%" for v in yc_vals],
            textposition="outside",
        ))
        yc_fig.update_layout(title="2Y Government Bond Yield by Currency", height=320, yaxis_title="Yield (%)")
        yc_fig = apply_plotly_theme(yc_fig)
        div_children.append(dcc.Graph(figure=yc_fig))

        yc_disp = yc.copy()
        yc_disp["yield_2Y_pct"] = yc_disp["yield_2Y_pct"].apply(lambda x: f"{float(x):.2f}%")
        yc_table = PerspectiveDataTable(
            data=yc_disp.to_dict("records"),
            columns=[{"name": str(i), "id": str(i)} for i in yc_disp.columns],
            style_table={"overflowX": "auto"},
            style_cell={"textAlign": "left"},
            style_header={"backgroundColor": "rgb(30, 30, 30)", "color": "white"},
            style_data={"backgroundColor": "rgb(50, 50, 50)", "color": "white"},
        )
        div_children.append(html.Div([html.H5("Yield Comparison Details", className="mt-3"), yc_table]))

    if div_df.empty:
        div_children.append(_unavailable_alert("Cross-currency yield dispersion time series"))
    else:
        div_fig = go.Figure()
        palette = ["#4a90d9", "#ff6b6b", "#ffa000", "#00c853", "#a855f7"]
        for col in div_df.columns:
            s = div_df[col].dropna()
            if s.empty:
                continue
            name = str(col).replace("divergence_", "")
            color_idx = ["2Y", "5Y", "10Y"].index(name) % len(palette) if name in ["2Y", "5Y", "10Y"] else -1
            line_color = palette[color_idx] if color_idx != -1 else "#78909c"
            div_fig.add_trace(go.Scatter(
                x=[pd.Timestamp(t).strftime("%Y-%m-%d") for t in s.index],
                y=s.astype(float).tolist(),
                mode="lines",
                name=name,
                line=dict(color=line_color),
            ))
        div_fig.update_layout(title="Cross-Currency Yield Dispersion (Std Dev %)", height=300, yaxis_title="Std Dev (%)")
        div_fig = apply_plotly_theme(div_fig)
        div_children.append(dcc.Graph(figure=div_fig, className="mt-3"))

    div_div = html.Div(div_children)

    global_cb_div = _build_global_cb_snapshots_section(monitor)

    missing_feeds: list[str] = []
    if not snap or str(snap.get("data_status", "")).upper() == "UNAVAILABLE":
        missing_feeds.append("Fed Policy Snapshot")
    if be_df.empty:
        missing_feeds.append("USD Breakevens")
    if ry_df.empty:
        missing_feeds.append("USD Real Yields")
    if yc.empty:
        missing_feeds.append("Cross-Currency 2Y Yields")

    raw_status = str((snap or {}).get("data_status", "UNAVAILABLE")).upper()
    if raw_status == "VALID" and not missing_feeds:
        prov_status = DataStatus.VALID
    elif raw_status in {"VALID", "DEGRADED"}:
        prov_status = DataStatus.DEGRADED
    else:
        prov_status = DataStatus.UNAVAILABLE

    prov_bar = render_rates_provenance_bar(
        status=prov_status,
        as_of_date=(snap or {}).get("last_updated"),
        source=(snap or {}).get("source", "CBPolicyMonitor / Live DAO"),
        snapshot_id="CB-POLICY-LIVE",
        missing_feeds=missing_feeds or None,
    )

    return html.Div([
        prov_bar,
        dbc.Row([dbc.Col(fed_div, width=12)], className="mb-4"),
        dbc.Row([dbc.Col(global_cb_div, width=12)], className="mb-4"),
        dbc.Row([dbc.Col(fomc_path_div, width=12)], className="mb-4"),
        dbc.Row([dbc.Col(be_div, md=6), dbc.Col(ry_div, md=6)], className="mb-4"),
        dbc.Row([dbc.Col(div_div, width=12)], className="mb-4"),
    ])


@callback(
    Output("cb-fomc-path-graph", "figure"),
    Output("cb-ff-curve-graph", "figure"),
    Output("cb-curve-shift-badges", "children"),
    Input("cb-curve-compare", "value"),
    prevent_initial_call=True,
)
def update_cb_curve_comparison(compare_offsets):
    """Toggle 1W / 1M / 3M ago historical curve overlays on both FOMC path and FF1..FF12 charts."""
    try:
        monitor = cached_fetch_all()
        snap = monitor.get_fed_snapshot()
        path_df = monitor.get_fomc_meeting_path()
        ff_curve = monitor.get_ff_curve() or {}
        snapshots = monitor.get_curve_comparison_snapshots() or {}
    except Exception:
        return dash.no_update, dash.no_update, dash.no_update

    meeting_dates = path_df["meeting_date"].astype(str).tolist() if (path_df is not None and not path_df.empty and "meeting_date" in path_df.columns) else None
    comparison = build_fomc_path_comparison(meeting_dates=meeting_dates, offsets=("1W", "1M", "3M"), snapshots=snapshots) if snapshots else {}
    curr_rate = _finite_float(snap.get("current_rate")) if isinstance(snap, dict) else None
    path_fig, ff_fig, shift_badges = _build_fomc_and_ff_figures(
        path_df,
        ff_curve,
        curr_rate,
        compare_offsets=list(compare_offsets or []),
        comparison=comparison,
    )
    return (
        path_fig if path_fig is not None else dash.no_update,
        ff_fig if ff_fig is not None else dash.no_update,
        shift_badges,
    )


@callback(
    Output("cb-policy-output", "children"),
    Input("cb-refresh-btn", "n_clicks"),
    prevent_initial_call=True,
)
def fetch_cb_policy(n_clicks):
    if not n_clicks:
        return dash.no_update
    try:
        cache.delete_memoized(cached_fetch_all)
    except Exception:
        pass
    try:
        from src.data.access.materialized_views import VIEW_CB_POLICY, get_default_materialized_store
        store = get_default_materialized_store()
        if store is not None:
            store.invalidate_view(VIEW_CB_POLICY)
    except Exception:
        pass
    monitor = None
    try:
        monitor = cached_fetch_all()
        if hasattr(monitor, "refresh_snapshot"):
            monitor.refresh_snapshot(force=True)
    except Exception:
        monitor = None
    return _build_policy_view(monitor)


def _render_market_rates_view():
    monitor = None
    try:
        monitor = cached_fetch_all()
        if hasattr(monitor, "refresh_snapshot") and not getattr(monitor, "_hydrated_from_snapshot", False):
            monitor.refresh_snapshot(force=True)
    except Exception:
        monitor = None
    return html.Div([
        dbc.Button("Refresh Policy Data", id="cb-refresh-btn", color="primary", className="mb-4"),
        dcc.Loading(html.Div(id="cb-policy-output", children=_build_policy_view(monitor))),
    ])


# =============================================================================
# SUB-VIEW 2: HAWK/DOVE SPEECH CLASSIFIER & 2-TIER CASCADE
# =============================================================================

def _render_hawk_dove_classifier_view():
    today_iso = date.today().isoformat()
    speakers = [
        {"label": "Jerome H. Powell (Fed Chair)", "value": "Jerome H. Powell|Fed"},
        {"label": "Christopher J. Waller (Fed Governor)", "value": "Christopher J. Waller|Fed"},
        {"label": "Michelle W. Bowman (Fed Governor)", "value": "Michelle W. Bowman|Fed"},
        {"label": "Christine Lagarde (ECB President)", "value": "Christine Lagarde|ECB"},
        {"label": "Isabel Schnabel (ECB Board)", "value": "Isabel Schnabel|ECB"},
        {"label": "Andrew Bailey (BoE Governor)", "value": "Andrew Bailey|BoE"},
        {"label": "Kazuo Ueda (BoJ Governor)", "value": "Kazuo Ueda|BoJ"},
        {"label": "Chia Der Jiun (MAS Managing Director)", "value": "Chia Der Jiun|MAS"},
        {"label": "Sanjay Malhotra (RBI Governor)", "value": "Sanjay Malhotra|RBI"},
        {"label": "Pan Gongsheng (PBOC Governor)", "value": "Pan Gongsheng|PBOC"},
        {"label": "Rhee Chang-yong (BoK Governor)", "value": "Rhee Chang-yong|BoK"},
        {"label": "Michele Bullock (RBA Governor)", "value": "Michele Bullock|RBA"},
    ]

    return html.Div([
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader(html.H5("Evaluate Central Bank Speech or Press Conference", className="mb-0 fw-semibold")),
                    dbc.CardBody([
                        dbc.Row([
                            dbc.Col([
                                dbc.Label("Central Bank Official", className="small text-muted"),
                                dbc.Select(
                                    id="hd-speaker-select",
                                    options=speakers,
                                    value="Michelle W. Bowman|Fed",
                                    className="mb-3",
                                ),
                            ], width=6),
                            dbc.Col([
                                dbc.Label("Speech Date", className="small text-muted"),
                                dbc.Input(
                                    id="hd-speech-date",
                                    type="text",
                                    value=today_iso,
                                    className="mb-3",
                                ),
                            ], width=6),
                        ]),

                        dbc.Label("Speech Excerpt / Transcript Text", className="small text-muted"),
                        dbc.Textarea(
                            id="hd-speech-text",
                            rows=5,
                            placeholder="Enter transcript or speech text...",
                            value="Inflation persistence remains our primary challenge. We see clear upside risks to inflation and believe it is premature to discuss rate cuts. Restrictive monetary policy and further tightening is required.",
                            className="mb-3",
                        ),

                        html.Div([
                            html.Span("Sample Transcripts: ", className="small text-muted fw-semibold me-2"),
                            dbc.Button("Hawkish Persistence", id="hd-btn-hawkish", color="danger", outline=True, size="sm", className="me-2 mb-2"),
                            dbc.Button("Dovish Disinflation", id="hd-btn-dovish", color="success", outline=True, size="sm", className="me-2 mb-2"),
                            dbc.Button("Non-Monetary Structural Lecture (Abstention Gate)", id="hd-btn-abstain", color="secondary", outline=True, size="sm", className="mb-2"),
                        ], className="d-flex flex-wrap align-items-center mb-3"),

                        dbc.Button(
                            [DashIconify(icon="akar-icons:computing", className="me-2"), "Run Hawk/Dove Speech Classifier"],
                            id="hd-evaluate-btn",
                            color="primary",
                            className="w-100 fw-semibold",
                        ),
                    ]),
                ], className="shadow-sm mb-4 border-0"),
            ], width=6),

            dbc.Col([
                dcc.Loading(
                    html.Div(
                        id="hd-evaluation-output-container",
                        children=evaluate_speech_stance(
                            1,
                            "Michelle W. Bowman|Fed",
                            today_iso,
                            "Inflation persistence remains our primary challenge. We see clear upside risks to inflation and believe it is premature to discuss rate cuts. Restrictive monetary policy and further tightening is required.",
                        ),
                    ),
                    type="circle",
                    color="#0d6efd",
                ),
            ], width=6),
        ]),
    ])


@callback(
    Output("hd-speech-text", "value"),
    Input("hd-btn-hawkish", "n_clicks"),
    Input("hd-btn-dovish", "n_clicks"),
    Input("hd-btn-abstain", "n_clicks"),
    prevent_initial_call=True,
)
def populate_sample_speech(n_hawk, n_dove, n_abs):
    ctx = dash.callback_context
    if not ctx.triggered:
        return dash.no_update
    btn_id = ctx.triggered[0]["prop_id"].split(".")[0]

    if btn_id == "hd-btn-hawkish":
        return "Inflation persistence remains our primary challenge. We see clear upside risks to inflation and believe it is premature to discuss rate cuts. Restrictive monetary policy and further tightening is required."
    elif btn_id == "hd-btn-dovish":
        return "Recent inflation data shows substantial progress toward our 2 percent target. With labor market cooling and downside risks to growth emerging, the policy stance is overly restrictive and scope for rate cuts is opening."
    elif btn_id == "hd-btn-abstain":
        return "Today's lecture provides an historical retrospection on the founding of the central banking system and the evolution of clearing house mechanisms in the nineteenth century."
    return dash.no_update


@callback(
    Output("hd-evaluation-output-container", "children"),
    Input("hd-evaluate-btn", "n_clicks"),
    State("hd-speaker-select", "value"),
    State("hd-speech-date", "value"),
    State("hd-speech-text", "value"),
    prevent_initial_call=False,
)
def evaluate_speech_stance(n_clicks, speaker_val, speech_date, speech_text):
    if not speech_text or not speech_text.strip():
        return html.Div("Enter speech text on the left to evaluate.", className="text-muted")

    speaker_name, institution = speaker_val.split("|") if "|" in speaker_val else ("Official", "Central Bank")

    cascade_fn = getattr(HawkDoveCascadeScorer, "score_text_cascade", None)
    if callable(cascade_fn):
        extract = cascade_fn(
            text=speech_text,
            speaker_name=speaker_name,
            institution=institution,
            date=speech_date or date.today().isoformat(),
        )
    else:
        extract = HawkDoveCascadeScorer.score_text_heuristic(
            text=speech_text,
            speaker_name=speaker_name,
            institution=institution,
            date=speech_date or date.today().isoformat(),
        )

    ensemble_mode = str(getattr(getattr(extract, "ensemble", None), "mode", "heuristic_offline") or "heuristic_offline")
    is_heuristic = "heuristic" in ensemble_mode.lower()
    escalated = bool(getattr(getattr(extract, "ensemble", None), "escalated", False))

    if not extract.expresses_conjuncture_view:
        return dbc.Card([
            dbc.CardHeader(html.H5("Abstention Gate Triggered", className="mb-0 text-warning fw-semibold")),
            dbc.CardBody([
                dbc.Alert([
                    html.H6("No Monetary Policy Conjuncture View Expressed", className="fw-bold alert-heading"),
                    html.P("This speech has been filtered by the Abstention Gate because it discusses historical, academic, or administrative matters without forward-looking interest rate guidance.", className="mb-1"),
                    html.Small(f"Score: None | Confidence: {extract.confidence * 100:.0f}%", className="text-muted"),
                ], color="warning"),
                html.P(f"Reasoning: {extract.reasoning}", className="text-secondary small"),
            ]),
        ], className="shadow-sm border-warning border-opacity-50")

    score_val = extract.score if extract.score is not None else 0
    score_color = "danger" if score_val > 0 else ("success" if score_val < 0 else "info")

    gauge_fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=score_val,
        title={"text": f"Hawk/Dove Score: {score_val:+d} / 10 ({extract.bias.upper()})"},
        gauge={
            "axis": {"range": [-10, 10], "tickvals": [-10, -5, 0, 5, 10], "ticktext": ["-10 (Dovish)", "-5", "0 (Neutral)", "+5", "+10 (Hawkish)"]},
            "bar": {"color": "#ff1744" if score_val > 0 else "#00e676"},
            "steps": [
                {"range": [-10, -2], "color": "rgba(0, 230, 118, 0.2)"},
                {"range": [-2, 2], "color": "rgba(255, 183, 77, 0.2)"},
                {"range": [2, 10], "color": "rgba(255, 23, 68, 0.2)"},
            ],
        },
    ))
    gauge_fig.update_layout(template="plotly_dark", height=220, margin=dict(l=30, r=30, t=40, b=20), plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")

    summary_df = pd.DataFrame([{
        "Official": extract.speaker_name,
        "Institution": extract.institution,
        "Bias": extract.bias.upper(),
        "Stance": extract.stance.title(),
        "Next Move": extract.next_move.upper(),
        "Confidence": f"{extract.confidence * 100:.0f}%",
        "Score": f"{score_val:+d} / 10",
    }])
    summary_table = PerspectiveDataTable(
        data=summary_df.to_dict("records"),
        columns=[{"name": i, "id": i} for i in summary_df.columns],
        style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
        style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "center", "padding": "6px"},
        style_data_conditional=[
            {"if": {"column_id": "Score"}, "color": "#ff1744" if score_val > 0 else "#00e676", "fontWeight": "bold"}
        ],
    )

    return dbc.Card([
        dbc.CardHeader([
            html.Span(f"{extract.speaker_name} ({extract.institution})", className="fw-bold fs-5 text-primary"),
            dbc.Badge(f"Score: {score_val:+d} / 10", color=score_color, className="float-end fs-6 p-2"),
        ], className="bg-transparent py-3"),
        dbc.CardBody([
            dcc.Graph(figure=gauge_fig, className="mb-3"),
            html.Div(summary_table, className="mb-3"),
            dbc.Row([
                dbc.Col([
                    html.Small("Policy Bias", className="text-muted d-block"),
                    html.H5(extract.bias.upper(), className=f"text-{score_color} fw-bold"),
                ], width=4),
                dbc.Col([
                    html.Small("Current Stance", className="text-muted d-block"),
                    html.H5(extract.stance.title(), className="text-light fw-bold"),
                ], width=4),
                dbc.Col([
                    html.Small("Next Move", className="text-muted d-block"),
                    html.H5(extract.next_move.upper(), className=f"text-{score_color} fw-bold"),
                ], width=4),
            ], className="mb-3 pb-2 border-bottom"),

            html.H6("Policy Reasoning & Signals", className="fw-semibold mb-2"),
            html.P(extract.reasoning, className="text-secondary small mb-3"),

            html.H6("Key Detected Phrases", className="fw-semibold mb-2"),
            dbc.ListGroup([
                dbc.ListGroupItem(phrase, className="small py-1 text-muted")
                for phrase in extract.key_phrases
            ], className="mb-3"),

            html.Div([
                dbc.Badge(
                    "Heuristic Keyword Fallback" if is_heuristic else ("2-Tier Escalation: Flagship Pass 2" if escalated else "2-Tier Cascade: Pass 1 Resolved"),
                    color="warning" if is_heuristic else ("info" if escalated else "success"),
                    className="me-2",
                ),
                dbc.Badge("Abstention Gate: Passed", color="primary"),
            ]),
        ]),
    ], className="shadow-sm border-0")


# =============================================================================
# SUB-VIEW 3: TAYLOR RULE & POLICY NEUTRALITY (G10 + APAC)
# =============================================================================


def _build_taylor_neutrality_output(variant: str = "classic", region: str = "ALL"):
    """Compute and render G10 + APAC Taylor Rule & Policy Neutrality analysis."""
    df = pd.DataFrame()
    error_detail = ""
    try:
        eng = TaylorRuleEngine()
        df = eng.compute_all_countries(variant=variant or "classic", region=region or "ALL")
    except Exception as exc:
        error_detail = str(exc)
        df = pd.DataFrame()

    if df is None or df.empty:
        return html.Div([
            render_rates_provenance_bar(
                status=DataStatus.UNAVAILABLE,
                as_of_date=None,
                source="TaylorRuleEngine / Unified DAO",
                missing_feeds=["macro.taylor.inputs.latest_all"],
            ),
            _unavailable_alert("Taylor Rule & Policy Neutrality inputs", error_detail),
        ])

    statuses = df["data_status"].astype(str).str.upper().tolist() if "data_status" in df.columns else []
    degraded_rows = df.loc[df["data_status"].astype(str).str.upper() != "VALID", "country"].tolist() if "data_status" in df.columns else []
    overall_status = DataStatus.VALID if (statuses and not degraded_rows) else DataStatus.DEGRADED
    as_of_dates = sorted(str(x)[:10] for x in df["as_of_date"].dropna().tolist()) if "as_of_date" in df.columns else []
    latest_as_of = as_of_dates[-1] if as_of_dates else None
    missing_note = [f"Stale (>30d): {', '.join(degraded_rows)}"] if degraded_rows else None

    prov_bar = render_rates_provenance_bar(
        status=overall_status,
        as_of_date=latest_as_of,
        source="TaylorRuleEngine / Unified DAO",
        snapshot_id=f"TAYLOR-{str(variant).upper()}-{str(region).upper()}",
        missing_feeds=missing_note,
    )

    work = df.sort_values("gap_bps", ascending=False).copy()
    labels = (work["country"].astype(str) + " (" + work["currency"].astype(str) + ")").tolist()
    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=labels, y=work["actual_rate"].astype(float).tolist(),
        name="Actual Policy Rate (%)", marker_color="#38bdf8",
    ))
    fig.add_trace(go.Bar(
        x=labels, y=work["taylor_rate"].astype(float).tolist(),
        name=f"Taylor Implied ({str(variant).title()}) (%)", marker_color="#f59e0b",
    ))
    fig.update_layout(
        title="Actual Policy Rate vs Taylor Rule Implied Neutrality (G10 & APAC)",
        barmode="group",
        height=390,
        yaxis_title="Rate (%)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0),
    )
    fig = apply_plotly_theme(fig)

    disp = pd.DataFrame({
        "Country": work["country"].astype(str),
        "Central Bank": work["cb_name"].astype(str),
        "CCY": work["currency"].astype(str),
        "Policy Rate": work["actual_rate"].apply(lambda v: f"{float(v):.2f}%"),
        "Taylor Rate": work["taylor_rate"].apply(lambda v: f"{float(v):.2f}%"),
        "Gap (bps)": work["gap_bps"].apply(lambda v: f"{float(v):+.1f}"),
        "Inflation": work["inflation"].apply(lambda v: f"{float(v):.2f}%"),
        "Target": work["inflation_target"].apply(lambda v: f"{float(v):.2f}%"),
        "Output Gap": work["output_gap"].apply(lambda v: f"{float(v):+.2f}%"),
        "r*": work["neutral_rate"].apply(lambda v: f"{float(v):.2f}%"),
        "Stance": work["stance"].astype(str),
        "As-Of": work["as_of_date"].astype(str).str[:10],
        "Status": work["data_status"].astype(str).str.upper(),
    })
    table = PerspectiveDataTable(
        data=disp.to_dict("records"),
        columns=[{"name": c, "id": c} for c in disp.columns],
        style_table={"overflowX": "auto"},
        style_header={"backgroundColor": "#222222", "color": "white"},
        style_data={"backgroundColor": "#111111", "color": "white"},
    )
    return html.Div([
        prov_bar,
        dcc.Graph(id="cb-taylor-chart", figure=fig, className="mb-3"),
        table,
    ])


def _render_taylor_neutrality_view(default_region: str = "ALL"):
    region = default_region if default_region in {"ALL", "G7", "Asia", "EM"} else "ALL"
    return html.Div([
        dbc.Row([
            dbc.Col([
                dbc.Label("Taylor Rule Variant", className="small text-muted"),
                dcc.Dropdown(
                    id="cb-taylor-variant",
                    options=[
                        {"label": "Classic (1993) [0.5π, 0.5y]", "value": "classic"},
                        {"label": "Modified (1999) [0.5π, 1.0y]", "value": "modified"},
                        {"label": "Balanced Approach [1.0π, 1.0y]", "value": "balanced"},
                        {"label": "Inertial / Smoothed [0.7 lag]", "value": "inertial"},
                        {"label": "Inflation-Focused [1.0π, 0.5y]", "value": "hawkish"},
                    ],
                    value="classic",
                    clearable=False,
                    className="text-dark",
                ),
            ], md=4),
            dbc.Col([
                dbc.Label("Region Scope", className="small text-muted"),
                dcc.Dropdown(
                    id="cb-taylor-region",
                    options=[
                        {"label": "All (G10 + APAC)", "value": "ALL"},
                        {"label": "G7 / G10", "value": "G7"},
                        {"label": "Asia / APAC", "value": "Asia"},
                        {"label": "EM Asia", "value": "EM"},
                    ],
                    value=region,
                    clearable=False,
                    className="text-dark",
                ),
            ], md=3),
        ], className="mb-3"),
        dcc.Loading(html.Div(id="cb-taylor-output", children=_build_taylor_neutrality_output("classic", region))),
    ])


@callback(
    Output("cb-taylor-output", "children"),
    [Input("cb-taylor-variant", "value"), Input("cb-taylor-region", "value")],
    prevent_initial_call=True,
)
def update_cb_taylor_view(variant, region):
    return _build_taylor_neutrality_output(variant or "classic", region or "ALL")
