"""Dash AG Grid & Plotly view for Consolidated Major Commodities Move Radar."""

from __future__ import annotations

import logging
import math
from typing import Any, Mapping, Optional

import dash_ag_grid as dag
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, dcc, html, no_update
from plotly.subplots import make_subplots

from src.analytics.commodities.overview_engine import CommodityOverviewEngine
from src.analytics.commodities.universe import SECTOR_ORDER
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

_BG_DARK = "#111520"
_GRID_COLOR = "#262d3d"
_TEXT_MAIN = "#e6eaf2"
_TEXT_MUTED = "#8d96a8"
_REGISTERED_APP_IDS: set[int] = set()
_SHARED_ENGINE: Optional[CommodityOverviewEngine] = None

_SECTOR_COLORS: dict[str, str] = {
    "Energy": "#ff922b",
    "Precious": "#ffd43b",
    "Industrial": "#4dabf7",
    "Agriculture": "#20c997",
}

_X_LABELS: dict[str, str] = {
    "sigma_1d": "1D Vol-Adjusted Move (σ)",
    "sigma_5d": "5D Vol-Adjusted Move (σ)",
    "ret_21d_pct": "1M (21D) Return (%)",
}
_Y_LABELS: dict[str, str] = {
    "rvol_20d": "Relative Volume (RVOL vs 20D Avg)",
    "iv_1d_chg": "30D Implied Vol 1D Change (pts)",
    "iv_1y_pctile": "30D Implied Vol 1Y Percentile (%)",
}


def _get_engine() -> CommodityOverviewEngine:
    global _SHARED_ENGINE
    if _SHARED_ENGINE is None:
        _SHARED_ENGINE = CommodityOverviewEngine(cache_ttl_sec=300.0)
    return _SHARED_ENGINE


def _fmt(val: Any, spec: str = ".2f", suffix: str = "") -> str:
    if val is None or isinstance(val, bool):
        return "N/A"
    try:
        fv = float(val)
        return f"{fv:{spec}}{suffix}" if math.isfinite(fv) else "N/A"
    except (TypeError, ValueError):
        return "N/A"


def _json_safe_row(row: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, float):
            out[k] = round(v, 4) if math.isfinite(v) else None
        else:
            out[k] = v
    return out


def _apply_dark_layout(
    fig: go.Figure, title: str, height: int = 440, top_margin: int = 84
) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, x=0.01, y=0.98, yanchor="top", font=dict(size=13, color=_TEXT_MAIN)),
        template="plotly_dark",
        paper_bgcolor=_BG_DARK,
        plot_bgcolor=_BG_DARK,
        height=height,
        margin=dict(l=52, r=24, t=top_margin, b=42),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, x=0.0, font=dict(size=10)),
    )
    fig.update_xaxes(showgrid=True, gridcolor=_GRID_COLOR, zeroline=False)
    fig.update_yaxes(showgrid=True, gridcolor=_GRID_COLOR, zeroline=False)
    return fig


def _empty_fig(title: str, msg: str, height: int = 380) -> go.Figure:
    fig = go.Figure()
    _apply_dark_layout(fig, title, height=height)
    fig.add_annotation(
        text=msg, xref="paper", yref="paper", x=0.5, y=0.5,
        showarrow=False, font=dict(size=12, color=_TEXT_MUTED),
    )
    return fig


def _build_status_banner(
    status: Any, warnings: list[str], extra_msg: Optional[str] = None
) -> html.Div:
    st_name = status.name if hasattr(status, "name") else str(status or "READY").upper()
    if st_name == "VALID" and not warnings and not extra_msg:
        return html.Div(
            dbc.Alert(
                "DataStatus.VALID — Consolidated price, roll-free aggregate volume/OI, and 30D ATM IV loaded via Unified DAO.",
                color="success", className="py-2 mb-2 small",
            )
        )
    color = "danger" if "UNAVAILABLE" in st_name else ("warning" if "DEGRADED" in st_name else "info")
    parts = ([extra_msg] if extra_msg else []) + [str(w) for w in warnings[:3] if w]
    msg = "; ".join(parts) or "Loaded partial commodity market snapshot."
    return html.Div(dbc.Alert(f"DataStatus.{st_name}: {msg}", color=color, className="py-2 mb-2 small"))


def _kpi_card(title: str, value: str, sub: str, color_cls: str) -> dbc.Col:
    return dbc.Col(
        dbc.Card(
            dbc.CardBody([
                html.Small(title, className="text-muted d-block"),
                html.H5(value, className=f"{color_cls} mb-0 fw-bold"),
                html.Small(sub, className="text-secondary d-block text-truncate"),
            ], className="py-2 px-3"),
            className="bg-dark border-secondary h-100",
        ),
        xs=6, md=True,
    )


def build_kpi_strip(kpis: Mapping[str, Any]) -> html.Div:
    """Render 5-card institutional summary strip for major commodity moves."""
    tm = kpis.get("top_mover") or {}
    tv = kpis.get("top_vol") or {}
    ti = kpis.get("top_iv") or {}
    alerts_val = f"{kpis.get('critical', 0)} Crit · {kpis.get('high', 0)} High"
    alerts_sub = f"{kpis.get('watch', 0)} Watch | As-of {kpis.get('latest_date', 'N/A')}"
    cov_val = f"{kpis.get('covered', 0)}/{kpis.get('total', 0)}"
    cov_sub = f"IV {kpis.get('iv_covered', 0)} · AggVol {kpis.get('agg_vol_covered', 0)}"
    tm_val = f"{tm.get('code', '--')} {_fmt(tm.get('ret_1d_pct'), '+.2f', '%')}"
    tm_sub = f"1D {_fmt(tm.get('sigma_1d'), '+.2f', 'σ')} · 5D {_fmt(tm.get('ret_5d_pct'), '+.1f', '%')}"
    tv_val = f"{tv.get('code', '--')} {_fmt(tv.get('rvol_20d'), '.2f', 'x')}"
    tv_sub = f"Vol Z {_fmt(tv.get('vol_z_60d'), '+.2f')} ({tv.get('vol_source', 'N/A')})"
    ti_val = f"{ti.get('code', '--')} {_fmt(ti.get('iv_30d'), '.1f', '%')}"
    ti_sub = f"1D {_fmt(ti.get('iv_1d_chg'), '+.1f', 'pt')} · Slope {_fmt(ti.get('iv_term_slope'), '+.1f', 'pt')}"
    cards = [
        _kpi_card("Universe Coverage", cov_val, cov_sub, "text-info"),
        _kpi_card("Active Move Alerts", alerts_val, alerts_sub, "text-warning"),
        _kpi_card("Top Price Shock", tm_val, tm_sub, "text-danger" if (tm.get("ret_1d_pct") or 0) < 0 else "text-success"),
        _kpi_card("Top Volume Surge", tv_val, tv_sub, "text-primary"),
        _kpi_card("Top IV Stress", ti_val, ti_sub, "text-warning"),
    ]
    return html.Div(dbc.Row(cards, className="g-2 mb-2"))


def _overview_column_defs() -> list[dict[str, Any]]:
    pct_fmt = {"valueFormatter": {"function": "params.value == null ? 'N/A' : (params.value >= 0 ? '+' : '') + d3.format('.2f')(params.value) + '%'"}}
    num2 = {"valueFormatter": {"function": "params.value == null ? 'N/A' : d3.format(',.2f')(params.value)"}}
    sgn1 = {"valueFormatter": {"function": "params.value == null ? 'N/A' : (params.value >= 0 ? '+' : '') + d3.format('.2f')(params.value)"}}
    rvol_fmt = {"valueFormatter": {"function": "params.value == null ? 'N/A' : d3.format('.2f')(params.value) + 'x'"}}
    pct0 = {"valueFormatter": {"function": "params.value == null ? 'N/A' : d3.format('.0f')(params.value) + '%'"}}
    pnl_style = {"function": "params.value == null ? {color:'#8d96a8'} : (params.value > 0 ? {color:'#20c997',fontWeight:'600'} : (params.value < 0 ? {color:'#fa5252',fontWeight:'600'} : {color:'#e6eaf2'}))"}
    tier_style = {"function": "({'CRITICAL':{color:'#ff5252',fontWeight:'700'},'HIGH':{color:'#ffb300',fontWeight:'700'},'WATCH':{color:'#4dabf7',fontWeight:'600'},'NORMAL':{color:'#868e96'}})[params.value] || {color:'#adb5bd'}"}
    rvol_style = {"function": "params.value != null && params.value >= 1.5 ? {color:'#ff922b',fontWeight:'700'} : {color:'#e6eaf2'}"}
    ivchg_style = {"function": "params.value != null && params.value >= 2.0 ? {color:'#ff5252',fontWeight:'700'} : (params.value != null && params.value <= -2.5 ? {color:'#4dabf7',fontWeight:'700'} : {color:'#e6eaf2'})"}
    return [
        {"field": "name", "headerName": "Commodity", "pinned": "left", "minWidth": 152, "filter": True},
        {"field": "sector", "headerName": "Sector", "pinned": "left", "width": 112, "filter": True},
        {"field": "alert_tier", "headerName": "Tier", "pinned": "left", "width": 94, "cellStyle": tier_style},
        {"field": "flags_label", "headerName": "Move Flags", "pinned": "left", "minWidth": 185, "filter": True},
        {"field": "alert_score", "headerName": "Score", "width": 78, "type": "numericColumn", **num2},
        {"field": "last_price", "headerName": "Last", "width": 96, "type": "numericColumn", **num2},
        {"field": "ret_1d_pct", "headerName": "1D %", "width": 94, "type": "numericColumn", "cellStyle": pnl_style, **pct_fmt},
        {"field": "sigma_1d", "headerName": "1D σ", "width": 78, "type": "numericColumn", "cellStyle": pnl_style, **sgn1},
        {"field": "ret_5d_pct", "headerName": "5D %", "width": 94, "type": "numericColumn", "cellStyle": pnl_style, **pct_fmt},
        {"field": "ret_21d_pct", "headerName": "1M %", "width": 94, "type": "numericColumn", "cellStyle": pnl_style, **pct_fmt},
        {"field": "ret_ytd_pct", "headerName": "YTD %", "width": 94, "type": "numericColumn", "cellStyle": pnl_style, **pct_fmt},
        {"field": "rvol_20d", "headerName": "RVOL", "width": 80, "type": "numericColumn", "cellStyle": rvol_style, **rvol_fmt},
        {"field": "vol_z_60d", "headerName": "Vol Z", "width": 76, "type": "numericColumn", **sgn1},
        {"field": "oi_5d_pct", "headerName": "OI 5D%", "width": 84, "type": "numericColumn", **pct_fmt},
        {"field": "iv_30d", "headerName": "30D IV", "width": 82, "type": "numericColumn", **num2},
        {"field": "iv_1d_chg", "headerName": "IV 1DΔ", "width": 82, "type": "numericColumn", "cellStyle": ivchg_style, **sgn1},
        {"field": "iv_1y_pctile", "headerName": "IV %ile", "width": 80, "type": "numericColumn", **pct0},
        {"field": "iv_rv_spread", "headerName": "IV-RV", "width": 80, "type": "numericColumn", **sgn1},
        {"field": "iv_term_slope", "headerName": "1M-2M IV", "width": 90, "type": "numericColumn", **sgn1},
        {"field": "rv_20d_ann", "headerName": "20D RV", "width": 82, "type": "numericColumn", **num2},
        {"field": "cot_z", "headerName": "COT Z", "width": 76, "type": "numericColumn", **sgn1},
        {"field": "reasons", "headerName": "Flag Details", "minWidth": 220},
        {"field": "sources", "headerName": "Vol / IV Src", "minWidth": 150},
        {"field": "as_of_date", "headerName": "As-Of", "width": 100},
    ]


def build_overview_grid(rows: Optional[list[Mapping[str, Any]]] = None) -> dag.AgGrid:
    """Build dark-themed consolidated AG Grid (zero legacy DataTable)."""
    safe_rows = [_json_safe_row(r) for r in (rows or [])]
    return dag.AgGrid(
        id="comm-ov-grid",
        className="ag-theme-alpine-dark",
        columnDefs=_overview_column_defs(),
        rowData=safe_rows,
        defaultColDef={"sortable": True, "resizable": True, "filter": False},
        dashGridOptions={
            "rowSelection": "single",
            "animateRows": False,
            "domLayout": "normal",
            "suppressCellFocus": True,
        },
        style={"height": "420px", "width": "100%"},
    )


def build_radar_figure(
    rows: list[Mapping[str, Any]],
    *,
    x_metric: str = "sigma_1d",
    y_metric: str = "rvol_20d",
) -> go.Figure:
    """Render cross-commodity Move & Stress Radar scatter with threshold crosshairs."""
    if not rows:
        return _empty_fig("Cross-Commodity Move & Stress Radar", "No commodity rows match current filter.")
    fig = go.Figure()
    for sec in SECTOR_ORDER:
        grp = [r for r in rows if r.get("sector") == sec and r.get(x_metric) is not None and r.get(y_metric) is not None]
        if not grp:
            continue
        xs = [float(r[x_metric]) for r in grp]
        ys = [float(r[y_metric]) for r in grp]
        sizes = [max(10.0, min(32.0, 10.0 + float(r.get("alert_score") or 0.0) * 0.24)) for r in grp]
        texts = [str(r["code"]) for r in grp]
        hovers = [
            f"<b>{r['name']}</b> ({r['sector']})<br>Tier: {r['alert_tier']} (Score {r['alert_score']})<br>"
            f"1D: {_fmt(r.get('ret_1d_pct'), '+.2f', '%')} ({_fmt(r.get('sigma_1d'), '+.2f', 'σ')})<br>"
            f"RVOL: {_fmt(r.get('rvol_20d'), '.2f', 'x')} | 30D IV: {_fmt(r.get('iv_30d'), '.1f', '%')} ({_fmt(r.get('iv_1d_chg'), '+.1f', 'pt')})<br>"
            f"Flags: {r['flags_label']}"
            for r in grp
        ]
        fig.add_trace(
            go.Scatter(
                x=xs, y=ys, mode="markers+text", name=sec, text=texts,
                textposition="top center", textfont=dict(size=10, color=_TEXT_MAIN),
                hovertext=hovers, hoverinfo="text",
                marker=dict(size=sizes, color=_SECTOR_COLORS.get(sec, "#adb5bd"), opacity=0.88, line=dict(width=1, color="#ffffff")),
            )
        )
    if x_metric in ("sigma_1d", "sigma_5d"):
        fig.add_vline(x=2.0, line_dash="dot", line_color="rgba(255,82,82,0.55)")
        fig.add_vline(x=-2.0, line_dash="dot", line_color="rgba(255,82,82,0.55)")
    if y_metric == "rvol_20d":
        fig.add_hline(y=1.5, line_dash="dot", line_color="rgba(255,146,43,0.65)", annotation_text="1.5x Vol Surge", annotation_position="top left")
    elif y_metric == "iv_1d_chg":
        fig.add_hline(y=2.0, line_dash="dot", line_color="rgba(255,82,82,0.65)", annotation_text="+2pt IV Spike", annotation_position="top left")
        fig.add_hline(y=-2.5, line_dash="dot", line_color="rgba(77,171,247,0.65)", annotation_text="-2.5pt IV Crush", annotation_position="bottom left")
    elif y_metric == "iv_1y_pctile":
        fig.add_hline(y=85.0, line_dash="dot", line_color="rgba(255,82,82,0.65)", annotation_text="85%ile High IV", annotation_position="top left")
    _apply_dark_layout(fig, "Cross-Commodity Move & Stress Radar", height=440, top_margin=84)
    fig.update_xaxes(title_text=_X_LABELS.get(x_metric, x_metric), zeroline=True, zerolinecolor="rgba(255,255,255,0.22)")
    fig.update_yaxes(title_text=_Y_LABELS.get(y_metric, y_metric))
    return fig


def build_drilldown_figure(
    selected_code: Optional[str], payload: Mapping[str, Any]
) -> go.Figure:
    """Render 3-panel Price/MA, Aggregate Volume/RVOL, and 30D IV vs 20D RV drilldown."""
    rows = payload.get("rows") or []
    hist_map = payload.get("history_map") or {}
    if not rows:
        return _empty_fig("Selected Commodity Drilldown", "No data available to chart.", height=440)
    code = selected_code if selected_code in hist_map else rows[0]["code"]
    row = next((r for r in rows if r["code"] == code), rows[0])
    df = hist_map.get(code)
    if df is None or df.empty:
        return _empty_fig(f"{row['name']} Drilldown", "No historical series available.", height=440)
    fig = make_subplots(
        rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.06,
        row_heights=[0.46, 0.27, 0.27],
    )
    fig.add_trace(go.Scatter(x=df["date"], y=df["close"], name="Price", line=dict(color="#4dabf7", width=2.0)), row=1, col=1)
    fig.add_trace(go.Scatter(x=df["date"], y=df["ma20"], name="MA20", line=dict(color="#ffd43b", width=1.1, dash="dot")), row=1, col=1)
    fig.add_trace(go.Scatter(x=df["date"], y=df["ma50"], name="MA50", line=dict(color="#adb5bd", width=1.1, dash="dash")), row=1, col=1)
    vol_valid = df["volume"].dropna()
    if not vol_valid.empty:
        bar_clrs = ["#ff922b" if (pd.notna(rv) and float(rv) >= 1.5) else "#3b4c6b" for rv in df["rvol"]]
        fig.add_trace(go.Bar(x=df["date"], y=df["volume"], name="Agg Vol", marker_color=bar_clrs), row=2, col=1)
        fig.add_trace(go.Scatter(x=df["date"], y=df["vol_ma20"], name="Vol MA20", line=dict(color="#20c997", width=1.3)), row=2, col=1)
    iv_valid = df["iv30"].dropna()
    if not iv_valid.empty:
        fig.add_trace(go.Scatter(x=df["date"], y=df["iv30"], name="30D IV", line=dict(color="#ff5252", width=1.8)), row=3, col=1)
    fig.add_trace(go.Scatter(x=df["date"], y=df["rv20"], name="20D RV", line=dict(color="#00d4ff", width=1.4, dash="dash")), row=3, col=1)
    slope_txt = f" · IV Slope {_fmt(row.get('iv_term_slope'), '+.1f', 'pt')}" if row.get("iv_term_slope") is not None else ""
    title = f"{row['name']} · {row['alert_tier']} ({row['flags_label']}){slope_txt}"
    _apply_dark_layout(fig, title, height=440, top_margin=96)
    fig.update_layout(hovermode="x unified", legend=dict(orientation="h", yanchor="bottom", y=1.01, x=0.0, font=dict(size=10)))
    fig.update_yaxes(title_text=row["unit"], row=1, col=1)
    fig.update_yaxes(title_text="Vol", row=2, col=1)
    fig.update_yaxes(title_text="Vol %", row=3, col=1)
    return fig


def _filter_rows(rows: list[dict[str, Any]], flag_filter: str) -> list[dict[str, Any]]:
    if not flag_filter or flag_filter == "ALL":
        return rows
    if flag_filter == "FLAGGED":
        return [r for r in rows if r.get("flags")]
    if flag_filter == "IV_STRESS":
        return [r for r in rows if any(f in (r.get("flags") or []) for f in ("IV SPIKE", "IV CRUSH", "IV INVERTED"))]
    if flag_filter == "POS":
        return [r for r in rows if any(f in (r.get("flags") or []) for f in ("OI BUILD", "OI UNWIND", "COT EXTREME"))]
    return [r for r in rows if flag_filter in (r.get("flags") or [])]


def _build_control_bar() -> dbc.Row:
    return dbc.Row([
        dbc.Col([
            html.Small("Sector", className="text-muted"),
            dcc.Dropdown(
                id="comm-ov-sector",
                options=[{"label": "All Sectors", "value": "all"}] + [{"label": s, "value": s} for s in SECTOR_ORDER],
                value="all", clearable=False, style={"color": "#111"},
            ),
        ], md=2),
        dbc.Col([
            html.Small("Signal Filter", className="text-muted"),
            dcc.Dropdown(
                id="comm-ov-flag-filter",
                options=[
                    {"label": "All Commodities", "value": "ALL"},
                    {"label": "Flagged Moves Only", "value": "FLAGGED"},
                    {"label": "Price Shock (>=2σ)", "value": "PRICE SHOCK"},
                    {"label": "Volume Surge (RVOL>=1.5x)", "value": "VOL SURGE"},
                    {"label": "IV Spike / Crush / Inverted", "value": "IV_STRESS"},
                    {"label": "OI / COT Positioning", "value": "POS"},
                ],
                value="ALL", clearable=False, style={"color": "#111"},
            ),
        ], md=3),
        dbc.Col([
            html.Small("Radar X-Axis", className="text-muted"),
            dcc.Dropdown(
                id="comm-ov-x-metric",
                options=[{"label": v, "value": k} for k, v in _X_LABELS.items()],
                value="sigma_1d", clearable=False, style={"color": "#111"},
            ),
        ], md=2),
        dbc.Col([
            html.Small("Radar Y-Axis", className="text-muted"),
            dcc.Dropdown(
                id="comm-ov-y-metric",
                options=[{"label": v, "value": k} for k, v in _Y_LABELS.items()],
                value="rvol_20d", clearable=False, style={"color": "#111"},
            ),
        ], md=3),
        dbc.Col([
            html.Small("Actions", className="text-muted d-block"),
            dbc.ButtonGroup([
                dbc.Button("Refresh BBG", id="comm-ov-bbg-btn", color="warning", size="sm", outline=True),
                dbc.Button("Reload", id="comm-ov-reload-btn", color="info", size="sm", outline=True),
            ], className="w-100"),
        ], md=2),
    ], className="g-2 mb-3 align-items-end")


def build_commodity_overview_layout() -> html.Div:
    """Build the Market Overview & Move Radar subtab layout."""
    return html.Div([
        html.H4("🌐 Major Commodities Movement & Move-Flagging Radar", className="mb-1"),
        html.P(
            "Consolidated cross-commodity tape tracking multi-horizon price shocks, roll-free aggregate volume/OI surges, and 30D ATM implied volatility stress.",
            className="text-muted small mb-3",
        ),
        dcc.Store(id="comm-ov-refresh-token", data={"seq": 0, "msg": None}),
        _build_control_bar(),
        html.Div(id="comm-ov-status-banner"),
        html.Div(id="comm-ov-kpi-strip"),
        html.Div(build_overview_grid([]), className="mb-3"),
        dbc.Row([
            dbc.Col(dcc.Graph(id="comm-ov-radar-fig", figure=_empty_fig("Cross-Commodity Move Radar", "Loading...")), lg=6),
            dbc.Col(dcc.Graph(id="comm-ov-drilldown-fig", figure=_empty_fig("Selected Commodity Drilldown", "Click any row above...")), lg=6),
        ], className="g-3"),
    ])


def _execute_refresh(trig_id: Optional[str], state: Optional[dict[str, Any]]) -> dict[str, Any]:
    seq = int((state or {}).get("seq", 0)) + 1
    _get_engine().clear_cache()
    if trig_id != "comm-ov-bbg-btn":
        return {"seq": seq, "msg": None}
    try:
        from src.data.ingestion.commodity_metrics_ingest import sync_commodity_universe
        info = sync_commodity_universe(lookback_days=45)
        msg = f"BBG Synced {info['symbols_updated']} symbols ({info['metrics_rows']} IV/vol rows, {info['price_rows']} px rows)."
        if info.get("warnings"):
            msg += " Warnings: " + "; ".join(info["warnings"][:2])
        return {"seq": seq, "msg": msg}
    except Exception as exc:
        return {"seq": seq, "msg": f"BBG refresh failed (DB cache retained): {exc}"}


def _render_overview_outputs(
    sector: str, flag_filter: str, x_metric: str, y_metric: str,
    token: Optional[dict[str, Any]], selected_rows: Optional[list[dict[str, Any]]],
) -> tuple[Any, ...]:
    payload = _get_engine().get_overview(sector=None if sector == "all" else sector, allow_ingest=False)
    filtered = _filter_rows(payload.get("rows") or [], flag_filter)
    banner = _build_status_banner(payload.get("status"), payload.get("warnings") or [], (token or {}).get("msg"))
    kpis = build_kpi_strip(payload.get("summary_kpis") or {})
    grid_rows = [_json_safe_row(r) for r in filtered]
    radar = build_radar_figure(filtered, x_metric=x_metric or "sigma_1d", y_metric=y_metric or "rvol_20d")
    sel_code = selected_rows[0].get("code") if selected_rows else (filtered[0]["code"] if filtered else None)
    drill = build_drilldown_figure(sel_code, payload)
    return banner, kpis, grid_rows, radar, drill


def register_commodity_overview_callbacks(app: Any) -> None:
    """Register idempotent Dash callbacks for the Commodity Market Overview tab."""
    app_id = id(app)
    if app_id in _REGISTERED_APP_IDS:
        return
    _REGISTERED_APP_IDS.add(app_id)

    @app.callback(
        Output("comm-ov-refresh-token", "data"),
        [Input("comm-ov-bbg-btn", "n_clicks"), Input("comm-ov-reload-btn", "n_clicks")],
        [State("comm-ov-refresh-token", "data")],
        prevent_initial_call=True,
    )
    def _handle_refresh(bbg_clicks: Optional[int], rel_clicks: Optional[int], state: Optional[dict[str, Any]]):
        import dash
        return _execute_refresh(dash.ctx.triggered_id, state)

    @app.callback(
        [
            Output("comm-ov-status-banner", "children"),
            Output("comm-ov-kpi-strip", "children"),
            Output("comm-ov-grid", "rowData"),
            Output("comm-ov-radar-fig", "figure"),
            Output("comm-ov-drilldown-fig", "figure"),
        ],
        [
            Input("comm-ov-sector", "value"),
            Input("comm-ov-flag-filter", "value"),
            Input("comm-ov-x-metric", "value"),
            Input("comm-ov-y-metric", "value"),
            Input("comm-ov-refresh-token", "data"),
            Input("comm-ov-grid", "selectedRows"),
        ],
        prevent_initial_call=False,
    )
    def _render_overview(
        sector: str, flag_filter: str, x_metric: str, y_metric: str,
        token: Optional[dict[str, Any]], selected_rows: Optional[list[dict[str, Any]]],
    ):
        return _render_overview_outputs(sector, flag_filter, x_metric, y_metric, token, selected_rows)
