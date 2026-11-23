"""Cross-Asset Multi-Horizon Strategy Backtest Matrix UI Panel Component.

Mounts the unified 1W-3M Strategy Matrix panel with top controls, instant client/cache
filtering, DataTable/Heatmap views, interactive row drilldown, and institutional
tearsheet export.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any, Sequence

import dash
from dash import Input, Output, State, callback, callback_context, dcc, dash_table, html, no_update
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.backtest.matrix import (
    MatrixConfig,
    MatrixRunResult,
    StrategyDetail,
    build_horizon_pivot,
    filter_result_by_regime,
    load_matrix_snapshot,
    run_strategy_matrix,
    save_matrix_snapshot,
)
from src.backtest.matrix.types import (
    DEFAULT_ASSET_CLASSES,
    DEFAULT_FX_PAIRS,
    DEFAULT_RATES_CURVES,
    DEFAULT_WINDOWS,
)
from src.backtest.validation import export_html_tearsheet
from src.dash_app.background_manager import background_callback_manager

logger = logging.getLogger(__name__)

# Module-level memory cache for sub-millisecond drilldown queries (max 5 runs)
_MAX_CACHE_SIZE = 5
_MEMORY_RESULT_CACHE: dict[str, MatrixRunResult] = {}


def _set_memory_cache(key: str, val: MatrixRunResult) -> None:
    """Store result in memory cache, bounding size to at most 5 entries."""
    if key in _MEMORY_RESULT_CACHE:
        _MEMORY_RESULT_CACHE.pop(key, None)
    _MEMORY_RESULT_CACHE[key] = val
    while len(_MEMORY_RESULT_CACHE) > _MAX_CACHE_SIZE:
        oldest_key = next(iter(_MEMORY_RESULT_CACHE))
        _MEMORY_RESULT_CACHE.pop(oldest_key, None)


def _make_opts(items: Sequence[str]) -> list[dict[str, str]]:
    """Format string sequence into Dash dropdown options."""
    return [{"label": str(x), "value": str(x)} for x in items]


def _col(label: str, comp: Any, md: int = 2) -> dbc.Col:
    """Wrap component with small muted label in a responsive column."""
    return dbc.Col([html.Label(label, className="small text-muted mb-1 d-block"), comp], md=md)


def _build_controls_row1() -> dbc.Row:
    """Build first row of top controls: date range, asset classes, fx pairs, rates."""
    c_start = dcc.DatePickerSingle(id="smx-start", date=dt.date(2021, 1, 1), display_format="YYYY-MM-DD", className="d-block text-dark")
    c_end = dcc.DatePickerSingle(id="smx-end", date=dt.date.today(), display_format="YYYY-MM-DD", className="d-block text-dark")
    c_assets = dcc.Dropdown(id="smx-asset-classes", options=_make_opts(DEFAULT_ASSET_CLASSES), value=list(DEFAULT_ASSET_CLASSES), multi=True, className="text-dark")
    c_pairs = dcc.Dropdown(id="smx-fx-pairs", options=_make_opts(DEFAULT_FX_PAIRS), value=list(DEFAULT_FX_PAIRS), multi=True, className="text-dark")
    c_curves = dcc.Dropdown(id="smx-rates-curves", options=_make_opts(DEFAULT_RATES_CURVES), value=list(DEFAULT_RATES_CURVES), multi=True, className="text-dark")
    return dbc.Row([_col("Start Date", c_start, 2), _col("End Date", c_end, 2), _col("Asset Classes", c_assets, 3), _col("FX Pairs", c_pairs, 3), _col("Rates Curves", c_curves, 2)], className="g-2 mb-2")


def _build_controls_row2() -> dbc.Row:
    """Build second row of controls: windows, strike mode, roll days, moneyness, hedge."""
    c_win = dcc.Dropdown(id="smx-windows", options=_make_opts(DEFAULT_WINDOWS), value=list(DEFAULT_WINDOWS), multi=True, className="text-dark")
    c_sm = dcc.Dropdown(id="smx-strike-mode", options=[{"label": "Fixed (Hold)", "value": "fixed"}, {"label": "Floating (Roll)", "value": "floating"}], value="fixed", clearable=False, className="text-dark")
    c_rd = dcc.Dropdown(id="smx-floating-roll-days", options=[{"label": f"{d}d", "value": d} for d in (1, 5, 10, 21)], value=5, disabled=True, clearable=False, className="text-dark")
    c_mm = dcc.Dropdown(id="smx-moneyness-mode", options=[{"label": "Delta (10D-50D)", "value": "delta"}, {"label": "% OTM Wings", "value": "pct_otm"}], value="delta", clearable=False, className="text-dark")
    c_hm = dcc.Dropdown(id="smx-hedge-mode", options=[{"label": "Both", "value": "both"}, {"label": "Unhedged", "value": "unhedged"}, {"label": "Delta-Hedged", "value": "delta_hedged"}], value="both", clearable=False, className="text-dark")
    return dbc.Row([_col("Windows", c_win, 2), _col("Strike Mode", c_sm, 2), _col("Roll Days", c_rd, 2), _col("Moneyness", c_mm, 3), _col("Option Hedge", c_hm, 3)], className="g-2 mb-2")


def _build_controls_row3() -> dbc.Row:
    """Build third row of controls: fly weights, entry, signal, sampling, actions."""
    c_fw = dcc.Dropdown(id="smx-fly-weights", options=[{"label": "Duration-Neutral (DV01)", "value": "duration_neutral"}, {"label": "Equal (50/50)", "value": "equal_50_50"}], value="duration_neutral", clearable=False, className="text-dark")
    c_em = dcc.Dropdown(id="smx-entry-mode", options=[{"label": "Unconditional", "value": "unconditional"}, {"label": "Signal-Gated", "value": "signal"}], value="unconditional", clearable=False, className="text-dark")
    c_sn = dcc.Dropdown(id="smx-signal-name", options=[{"label": "TSMOM", "value": "tsmom"}, {"label": "Carry Diff", "value": "carry"}, {"label": "Mean-Rev Z", "value": "zscore"}, {"label": "25D Skew", "value": "skew_25d"}, {"label": "25D Fly", "value": "fly_25d"}, {"label": "Rates Fly Z", "value": "fly_z"}], value="tsmom", clearable=False, className="text-dark")
    c_sm = dcc.Dropdown(id="smx-sampling-mode", options=[{"label": "Non-Overlapping", "value": "non_overlapping"}, {"label": "Overlapping (Daily)", "value": "overlapping"}], value="non_overlapping", clearable=False, className="text-dark")
    btns = dbc.ButtonGroup([dbc.Button("🚀 Run Matrix", id="smx-run-btn", color="primary", size="sm"), dbc.Button("🛑 Cancel", id="smx-cancel-btn", color="danger", size="sm", disabled=True)], className="w-100")
    return dbc.Row([_col("Fly Weights", c_fw, 2), _col("Entry Mode", c_em, 2), _col("Signal", c_sn, 2), _col("Sampling", c_sm, 3), _col("Execute", btns, 3)], className="g-2")


def _build_top_controls() -> dbc.Card:
    """Build collapsible top parameter control card."""
    header = dbc.CardHeader(html.Span("⚙️ Matrix Generation Parameters", className="fw-bold text-info small"))
    body = dbc.CardBody([_build_controls_row1(), _build_controls_row2(), _build_controls_row3()], className="p-3")
    return dbc.Card([header, body], className="mb-3 bg-dark border-secondary shadow-sm")


def _build_filter_bar() -> dbc.Card:
    """Build instant client/cache filter bar."""
    c_vm = dbc.RadioItems(id="smx-view-mode", options=[{"label": "Unified Table", "value": "Unified Table"}, {"label": "1W–3M Pivot Heatmap", "value": "1W–3M Pivot Heatmap"}], value="Unified Table", inline=True, className="small text-light")
    c_reg = dbc.RadioItems(id="smx-regime-filter", options=[{"label": "All Regimes", "value": "All"}, {"label": "Low Vol", "value": "Low"}, {"label": "Normal Vol", "value": "Normal"}, {"label": "Crisis Vol", "value": "Crisis"}], value="All", inline=True, className="small text-light")
    c_fa = dcc.Dropdown(id="smx-filter-asset", options=_make_opts(["All", "FX Spot", "FX Options", "Rates"]), value="All", clearable=False, className="text-dark small")
    c_fw = dcc.Dropdown(id="smx-filter-window", options=_make_opts(["All", "1W", "2W", "1M", "3M"]), value="All", clearable=False, className="text-dark small")
    hedge_opts = [
        {"label": "All Hedges", "value": "All"},
        {"label": "Unhedged", "value": "Unhedged"},
        {"label": "Delta-Hedged", "value": "Delta-Hedged"},
        {"label": "DV01-Neutral", "value": "DV01-Neutral"},
    ]
    c_fh = dcc.Dropdown(id="smx-filter-hedge", options=hedge_opts, value="All", clearable=False, className="text-dark small")
    cols = [_col("View Mode", c_vm, 3), _col("Regime Filter", c_reg, 3), _col("Asset Filter", c_fa, 2), _col("Window Filter", c_fw, 2), _col("Hedge Filter", c_fh, 2)]
    return dbc.Card(dbc.CardBody(dbc.Row(cols, className="g-2 align-items-center"), className="p-2"), className="mb-3 bg-dark border-secondary shadow-sm")


def _get_table_columns() -> list[dict[str, Any]]:
    """Define columns for the primary DataTable."""
    return [
        {"name": "Asset", "id": "asset_class"}, {"name": "Instrument", "id": "instrument"},
        {"name": "Strategy", "id": "strategy"}, {"name": "Window", "id": "window"},
        {"name": "Dir", "id": "direction"}, {"name": "Moneyness", "id": "moneyness"},
        {"name": "Strike", "id": "strike_mode"}, {"name": "Hedge", "id": "hedge_mode"},
        {"name": "Total PnL", "id": "native_total_pnl", "type": "numeric"},
        {"name": "Unit", "id": "native_unit"},
        {"name": "Carry/Theta %", "id": "carry_theta_share_pct", "type": "numeric"},
        {"name": "Ann Ret % (10%V)", "id": "ann_return_pct", "type": "numeric"},
        {"name": "Vol %", "id": "ann_vol_pct", "type": "numeric"},
        {"name": "Sharpe", "id": "sharpe", "type": "numeric"},
        {"name": "Sortino", "id": "sortino", "type": "numeric"},
        {"name": "Calmar", "id": "calmar", "type": "numeric"},
        {"name": "Max DD %", "id": "max_dd_pct", "type": "numeric"},
        {"name": "DSR", "id": "dsr", "type": "numeric"},
        {"name": "Hit Rate %", "id": "hit_rate_pct", "type": "numeric"},
        {"name": "Trades", "id": "n_trades", "type": "numeric"},
        {"name": "Status", "id": "data_status"},
    ]


def _build_table_view(initial_data: list[dict[str, Any]]) -> html.Div:
    """Build DataTable view container."""
    dt_comp = dash_table.DataTable(
        id="smx-results-table",
        columns=_get_table_columns(),
        data=initial_data,
        row_selectable="single",
        selected_rows=[0] if initial_data else [],
        sort_action="native",
        filter_action="native",
        page_size=15,
        style_header={"backgroundColor": "#1a1e24", "color": "#0dcaf0", "fontWeight": "bold", "fontSize": "11px", "textAlign": "center", "border": "1px solid #2d3748"},
        style_cell={"backgroundColor": "#0d1117", "color": "#c9d1d9", "fontSize": "11px", "textAlign": "center", "padding": "4px 8px", "border": "1px solid #21262d", "whiteSpace": "nowrap"},
        style_data_conditional=[
            {"if": {"state": "selected"}, "backgroundColor": "#1f6feb", "color": "#ffffff"},
            {"if": {"filter_query": "{data_status} eq 'UNAVAILABLE'"}, "color": "#ff7b72"},
            {"if": {"filter_query": "{sharpe} > 1.0"}, "color": "#3fb950", "fontWeight": "bold"},
            {"if": {"filter_query": "{sharpe} < 0.0"}, "color": "#f85149"},
        ],
    )
    return html.Div(id="smx-table-container", children=[dt_comp], style={"display": "block"})


def _build_pivot_view(initial_fig: go.Figure) -> html.Div:
    """Build horizontal horizon pivot heatmap container."""
    return html.Div(id="smx-pivot-container", children=[dcc.Graph(id="smx-pivot-chart", figure=initial_fig)], style={"display": "none"})


def _build_drilldown_view() -> html.Div:
    """Build drill-down detail container."""
    hdr_btns = dbc.ButtonGroup([dbc.Button("📥 Export CSV", id="smx-export-csv-btn", color="secondary", size="sm"), dbc.Button("📄 Export Tearsheet", id="smx-export-html-btn", color="info", size="sm")], className="float-end")
    card_hdr = dbc.CardHeader(dbc.Row([dbc.Col(html.Span(id="smx-drilldown-header", className="fw-bold text-light small"), md=8), dbc.Col(hdr_btns, md=4)], className="align-items-center"))
    charts_row = dbc.Row([dbc.Col(dcc.Graph(id="smx-regime-chart", style={"height": "240px"}), md=6), dbc.Col(dcc.Graph(id="smx-horizon-comparison-chart", style={"height": "240px"}), md=6)], className="g-2 mb-2")
    ledger_tbl = dash_table.DataTable(id="smx-trade-ledger-table", page_size=8, sort_action="native", filter_action="native", style_header={"backgroundColor": "#1a1e24", "color": "#0dcaf0", "fontSize": "11px"}, style_cell={"backgroundColor": "#0d1117", "color": "#c9d1d9", "fontSize": "11px", "padding": "4px"})
    card_body = dbc.CardBody([dcc.Graph(id="smx-equity-drawdown-chart", style={"height": "340px"}), charts_row, html.H6("📜 Trade Execution Ledger", className="text-muted small mt-2 mb-1"), ledger_tbl])
    return html.Div(id="smx-drilldown-container", children=[dbc.Card([card_hdr, card_body], className="bg-dark border-secondary shadow-sm mt-3")])


def _load_starter_snapshot() -> tuple[list[dict[str, Any]], go.Figure, str]:
    """Auto-hydrate starter snapshot from cache or run default config."""
    cache_key = "default_snapshot"
    snap = load_matrix_snapshot(cache_key)
    if snap is None:
        try:
            snap = run_strategy_matrix(MatrixConfig(), use_cache=True, cache_key=cache_key)
        except Exception as e:
            logger.warning("Cold-start snapshot generation deferred: %s", e)
            return [], go.Figure(), cache_key
    _set_memory_cache(cache_key, snap)
    raw_rows = [r.to_dict() for r in snap.rows]
    formatted = _format_table_rows(raw_rows)
    pivot_df = build_horizon_pivot(snap.summary_df, metric="sharpe")
    fig = _build_pivot_heatmap_figure(pivot_df)
    return formatted, fig, cache_key


def render_strategy_matrix_panel() -> html.Div:
    """Render the complete Cross-Asset Strategy Matrix panel."""
    initial_rows, initial_pivot_fig, cache_key = _load_starter_snapshot()
    stores = [
        dcc.Store(id="smx-data-store", storage_type="memory", data={"cache_key": cache_key, "rows": initial_rows}),
        dcc.Store(id="smx-selected-row-store", storage_type="memory", data=initial_rows[0]["row_id"] if initial_rows else None),
        dcc.Download(id="smx-download-tearsheet-csv"),
        dcc.Download(id="smx-download-tearsheet-html"),
    ]
    title_block = html.Div([
        html.H4("🌐 Cross-Asset Multi-Horizon Strategy Matrix", className="text-light mb-1"),
        html.P("Institutional 1W/2W/1M/3M multi-horizon backtesting across FX Spot, FX Options (Fixed & Floating Strike), and Rates Curves with causal 3-State HMM regime decomposition & Deflated Sharpe Ratio (DSR).", className="text-muted small mb-3"),
    ])
    views = [html.Div(id="smx-status-banner", className="mb-2"), _build_top_controls(), _build_filter_bar(), _build_table_view(initial_rows), _build_pivot_view(initial_pivot_fig), _build_drilldown_view()]
    return html.Div(stores + [title_block] + views, className="p-3")


def _format_table_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Round and format raw numeric fields for display and native table sorting."""
    out = []
    for r in rows:
        item = dict(r)
        for num_col in ("ann_return_pct", "ann_vol_pct", "sharpe", "sortino", "calmar", "max_dd_pct", "carry_theta_share_pct"):
            val = item.get(num_col)
            item[num_col] = round(float(val), 2) if val is not None else None
        for fine_col in ("native_total_pnl", "native_mean_trade_pnl", "dsr"):
            val = item.get(fine_col)
            item[fine_col] = round(float(val), 3) if val is not None else None
        if item.get("hit_rate_pct") is not None:
            item["hit_rate_pct"] = round(float(item["hit_rate_pct"]), 1)
        out.append(item)
    return out


def _build_pivot_heatmap_figure(pivot_df: pd.DataFrame) -> go.Figure:
    """Build Plotly heatmap figure from horizontal horizon pivot table."""
    fig = go.Figure()
    if pivot_df.empty or "1W" not in pivot_df.columns:
        fig.update_layout(template="plotly_dark", title="No Pivot Data Available")
        return fig
    windows = [w for w in ("1W", "2W", "1M", "3M") if w in pivot_df.columns]
    y_labels = [f"{r.get('instrument', '')} {r.get('strategy', '')} {r.get('direction', '')} ({r.get('hedge_mode', '')})" for _, r in pivot_df.iterrows()]
    z_vals = pivot_df[windows].to_numpy(dtype=float)
    fig.add_trace(go.Heatmap(z=z_vals, x=windows, y=y_labels, colorscale="Viridis", text=np.where(np.isnan(z_vals), "N/A", np.round(z_vals, 2).astype(str)), texttemplate="%{text}", colorbar=dict(title="Sharpe")))
    fig.update_layout(template="plotly_dark", title="Cross-Asset Multi-Horizon Sharpe Ratio Pivot", height=max(450, len(y_labels) * 16), margin=dict(l=220, r=40, t=50, b=40))
    return fig


def _build_equity_dd_figure(detail: StrategyDetail, row: dict[str, Any]) -> go.Figure:
    """Build multi-trace equity curve and drawdown chart for drilldown view."""
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.7, 0.3], vertical_spacing=0.08)
    if not detail.dates:
        fig.update_layout(template="plotly_dark", title="No Historical Detail Available")
        return fig
    fig.add_trace(go.Scatter(x=detail.dates, y=detail.vol_target_equity, name="10% Vol Target Eq ($)", line=dict(color="#0dcaf0", width=1.8)), row=1, col=1)
    fig.add_trace(go.Scatter(x=detail.dates, y=detail.native_equity, name=f"Native PnL ({row.get('native_unit', '%')})", line=dict(color="#20c997", width=1.2, dash="dot")), row=1, col=1)
    fig.add_trace(go.Scatter(x=detail.dates, y=detail.drawdown_pct, name="Drawdown %", fill="tozeroy", line=dict(color="#f85149", width=1.0)), row=2, col=1)
    fig.update_layout(template="plotly_dark", title=f"Performance Trajectory — {row.get('instrument', '')} {row.get('strategy', '')} ({row.get('window', '')})", height=340, margin=dict(l=50, r=30, t=40, b=30), legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))
    return fig


def _build_regime_bar_figure(detail: StrategyDetail) -> go.Figure:
    """Build 3-State HMM regime performance breakdown bar chart."""
    regimes = ["Low", "Normal", "Crisis"]
    sharpes = [detail.regime_stats.get(r, {}).get("sharpe", 0.0) or 0.0 for r in regimes]
    colors = ["#238636", "#1f6feb", "#da3633"]
    fig = go.Figure(go.Bar(x=regimes, y=sharpes, marker_color=colors, text=[f"{s:.2f}" for s in sharpes], textposition="auto"))
    fig.update_layout(template="plotly_dark", title="Sharpe by HMM Vol Regime", height=240, margin=dict(l=40, r=20, t=40, b=30))
    return fig


def _build_horizon_comparison_figure(all_rows: list[dict[str, Any]], sel: dict[str, Any]) -> go.Figure:
    """Build 1W/2W/1M/3M horizon comparison bar chart for selected strategy."""
    keys = ("instrument", "strategy", "direction", "moneyness", "strike_mode", "hedge_mode")
    matched = [r for r in all_rows if all(r.get(k) == sel.get(k) for k in keys)]
    w_order = ["1W", "2W", "1M", "3M"]
    matched_by_w = {r.get("window"): r.get("sharpe", 0.0) or 0.0 for r in matched}
    y_vals = [matched_by_w.get(w, 0.0) for w in w_order]
    colors = ["#0dcaf0" if w == sel.get("window") else "#484f58" for w in w_order]
    fig = go.Figure(go.Bar(x=w_order, y=y_vals, marker_color=colors, text=[f"{v:.2f}" for v in y_vals], textposition="auto"))
    fig.update_layout(template="plotly_dark", title="Sharpe Across Horizons (1W–3M)", height=240, margin=dict(l=40, r=20, t=40, b=30))
    return fig


def _get_detail_from_cache(cache_key: str, row_id: str) -> StrategyDetail | None:
    """Lookup StrategyDetail from memory cache or disk snapshot."""
    res = _MEMORY_RESULT_CACHE.get(cache_key)
    if res is None:
        res = load_matrix_snapshot(cache_key)
        if res is not None:
            _set_memory_cache(cache_key, res)
    if res is not None and row_id in res.details:
        return res.details[row_id]
    return None


def _filter_matrix_rows(rows: list[dict[str, Any]], regime: str, asset: str, window: str, hedge: str, cache_key: str) -> list[dict[str, Any]]:
    """Filter rows by asset class, window, hedge mode, and HMM regime."""
    res = _MEMORY_RESULT_CACHE.get(cache_key) or load_matrix_snapshot(cache_key)
    if res is not None and cache_key not in _MEMORY_RESULT_CACHE:
        _set_memory_cache(cache_key, res)
    if regime != "All" and res is not None:
        df_sliced = filter_result_by_regime(res, regime)
        candidate_rows = df_sliced.to_dict(orient="records") if not df_sliced.empty else rows
    else:
        candidate_rows = rows
    filtered = []
    for r in candidate_rows:
        if asset != "All" and r.get("asset_class") != asset:
            continue
        if window != "All" and r.get("window") != window:
            continue
        if hedge != "All":
            r_h = str(r.get("hedge_mode") or "").strip().lower().replace("-", "_")
            h_val = str(hedge).strip().lower().replace("-", "_")
            if r_h != h_val:
                continue
        filtered.append(r)
    return _format_table_rows(filtered)


def _extract_config_from_inputs(
    start: str | None, end: str | None, assets: list[str] | None, pairs: list[str] | None,
    rates: list[str] | None, windows: list[str] | None, strike_mode: str | None, roll_days: int | None,
    moneyness: str | None, hedge: str | None, fly_weights: str | None, entry: str | None,
    signal: str | None, sampling: str | None,
) -> MatrixConfig:
    """Build MatrixConfig from UI top control inputs."""
    s_date = dt.date.fromisoformat(str(start)[:10]) if start else dt.date(2021, 1, 1)
    e_date = dt.date.fromisoformat(str(end)[:10]) if end else dt.date.today()
    return MatrixConfig(
        start_date=s_date, end_date=e_date,
        asset_classes=tuple(assets) if assets else DEFAULT_ASSET_CLASSES,
        fx_pairs=tuple(pairs) if pairs else DEFAULT_FX_PAIRS,
        rates_curves=tuple(rates) if rates else DEFAULT_RATES_CURVES,
        windows=tuple(windows) if windows else DEFAULT_WINDOWS,
        strike_mode=strike_mode or "fixed", floating_roll_days=int(roll_days or 5),
        moneyness_mode=moneyness or "delta", hedge_mode=hedge or "both",
        fly_weight_mode=fly_weights or "duration_neutral", entry_mode=entry or "unconditional",
        signal_name=signal or "tsmom", sampling_mode=sampling or "non_overlapping",
    )


@callback(
    Output("smx-floating-roll-days", "disabled"),
    Input("smx-strike-mode", "value"),
)
def smx_toggle_floating_roll_days(strike_mode: str) -> bool:
    """Enable floating roll days selection only when strike mode is floating."""
    return strike_mode != "floating"


@callback(
    [Output("smx-table-container", "style"), Output("smx-pivot-container", "style")],
    Input("smx-view-mode", "value"),
)
def smx_toggle_view_mode(view_mode: str) -> tuple[dict[str, str], dict[str, str]]:
    """Toggle visibility between primary DataTable and 1W-3M Horizon Pivot Heatmap."""
    if view_mode == "1W–3M Pivot Heatmap":
        return {"display": "none"}, {"display": "block"}
    return {"display": "block"}, {"display": "none"}


@callback(
    [Output("smx-data-store", "data"), Output("smx-status-banner", "children")],
    Input("smx-run-btn", "n_clicks"),
    [
        State("smx-start", "date"), State("smx-end", "date"), State("smx-asset-classes", "value"),
        State("smx-fx-pairs", "value"), State("smx-rates-curves", "value"), State("smx-windows", "value"),
        State("smx-strike-mode", "value"), State("smx-floating-roll-days", "value"),
        State("smx-moneyness-mode", "value"), State("smx-hedge-mode", "value"),
        State("smx-fly-weights", "value"), State("smx-entry-mode", "value"),
        State("smx-signal-name", "value"), State("smx-sampling-mode", "value"),
        State("smx-data-store", "data"),
    ],
    background=True,
    manager=background_callback_manager,
    running=[
        (Output("smx-run-btn", "disabled"), True, False),
        (Output("smx-cancel-btn", "disabled"), False, True),
    ],
    cancel=[Input("smx-cancel-btn", "n_clicks")],
    prevent_initial_call=True,
)
def smx_run_matrix_callback(n_clicks, start, end, assets, pairs, rates, windows, strike, roll, money, hedge, fly_w, entry, sig, samp, current_store):
    """Execute strategy matrix calculation on button click and update data store."""
    if not n_clicks:
        return no_update, no_update
    config = _extract_config_from_inputs(start, end, assets, pairs, rates, windows, strike, roll, money, hedge, fly_w, entry, sig, samp)
    cache_key = f"run_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}"
    try:
        res = run_strategy_matrix(config, use_cache=True, cache_key=cache_key)
        _set_memory_cache(cache_key, res)
        raw_rows = [r.to_dict() for r in res.rows]
        banner = dbc.Alert(f"✅ Matrix execution complete: {len(raw_rows)} rows evaluated across {len(config.windows)} horizons (Status: {res.data_status}).", color="success", dismissable=True)
        return {"cache_key": cache_key, "rows": raw_rows}, banner
    except Exception as e:
        logger.exception("Matrix execution failed")
        return current_store or no_update, dbc.Alert(f"❌ Execution failed: {e}", color="danger", dismissable=True)


@callback(
    [Output("smx-results-table", "data"), Output("smx-pivot-chart", "figure")],
    [
        Input("smx-data-store", "data"), Input("smx-regime-filter", "value"),
        Input("smx-filter-asset", "value"), Input("smx-filter-window", "value"),
        Input("smx-filter-hedge", "value"),
    ],
)
def smx_filter_and_pivot_callback(store_data, regime, asset, window, hedge):
    """Filter DataTable rows and rebuild Horizon Pivot heatmap upon filter adjustments."""
    if not store_data or "rows" not in store_data:
        return [], go.Figure()
    rows = store_data.get("rows", [])
    cache_key = store_data.get("cache_key", "default_snapshot")
    filtered_rows = _filter_matrix_rows(rows, regime or "All", asset or "All", window or "All", hedge or "All", cache_key)
    df_filtered = pd.DataFrame(filtered_rows)
    pivot_df = build_horizon_pivot(df_filtered, metric="sharpe") if not df_filtered.empty else pd.DataFrame()
    fig = _build_pivot_heatmap_figure(pivot_df)
    return filtered_rows, fig


@callback(
    [
        Output("smx-drilldown-header", "children"), Output("smx-equity-drawdown-chart", "figure"),
        Output("smx-regime-chart", "figure"), Output("smx-horizon-comparison-chart", "figure"),
        Output("smx-trade-ledger-table", "columns"), Output("smx-trade-ledger-table", "data"),
        Output("smx-selected-row-store", "data"),
    ],
    [Input("smx-results-table", "selected_rows"), Input("smx-results-table", "data")],
    State("smx-data-store", "data"),
)
def smx_drilldown_callback(selected_rows, table_data, store_data):
    """Update interactive drill-down views when a user selects a table row."""
    if not table_data:
        return "No row selected", go.Figure(), go.Figure(), go.Figure(), [], [], None
    idx = selected_rows[0] if selected_rows and len(selected_rows) > 0 and selected_rows[0] < len(table_data) else 0
    row = table_data[idx]
    row_id = str(row.get("row_id", ""))
    cache_key = store_data.get("cache_key", "default_snapshot") if store_data else "default_snapshot"
    detail = _get_detail_from_cache(cache_key, row_id) or StrategyDetail(row_id=row_id)
    header = f"🔍 Drilldown: {row.get('asset_class')} | {row.get('instrument')} | {row.get('strategy')} | {row.get('window')} | {row.get('direction')} | Sharpe: {row.get('sharpe')}"
    eq_fig = _build_equity_dd_figure(detail, row)
    reg_fig = _build_regime_bar_figure(detail)
    all_dataset_rows = store_data.get("rows", []) if (store_data and store_data.get("rows")) else table_data
    horiz_fig = _build_horizon_comparison_figure(all_dataset_rows, row)
    cols, data = [], []
    if isinstance(detail.trade_ledger, pd.DataFrame) and not detail.trade_ledger.empty:
        cols = [{"name": c, "id": c} for c in detail.trade_ledger.columns]
        data = detail.trade_ledger.to_dict(orient="records")
    return header, eq_fig, reg_fig, horiz_fig, cols, data, row_id


@callback(
    Output("smx-download-tearsheet-csv", "data"),
    Input("smx-export-csv-btn", "n_clicks"),
    [State("smx-selected-row-store", "data"), State("smx-data-store", "data")],
    prevent_initial_call=True,
)
def smx_export_csv_callback(n_clicks, selected_row_id, store_data):
    """Export selected strategy's trade execution ledger to CSV."""
    if not n_clicks or not selected_row_id or not store_data:
        return no_update
    cache_key = store_data.get("cache_key", "default_snapshot")
    detail = _get_detail_from_cache(cache_key, selected_row_id)
    if detail is None or not isinstance(detail.trade_ledger, pd.DataFrame) or detail.trade_ledger.empty:
        return dcc.send_string("entry_date,exit_date,pnl\n", filename=f"matrix_{selected_row_id}_ledger.csv")
    return dcc.send_data_frame(detail.trade_ledger.to_csv, filename=f"matrix_{selected_row_id}_ledger.csv", index=False)


@callback(
    Output("smx-download-tearsheet-html", "data"),
    Input("smx-export-html-btn", "n_clicks"),
    [State("smx-selected-row-store", "data"), State("smx-data-store", "data")],
    prevent_initial_call=True,
)
def smx_export_html_callback(n_clicks, selected_row_id, store_data):
    """Build and download standalone institutional HTML tearsheet."""
    if not n_clicks or not selected_row_id or not store_data:
        return no_update
    cache_key = store_data.get("cache_key", "default_snapshot")
    detail = _get_detail_from_cache(cache_key, selected_row_id)
    if detail is None or not detail.daily_returns:
        return no_update
    ret_series = pd.Series(detail.daily_returns, index=pd.to_datetime(detail.dates) if detail.dates else None)
    eq_series = pd.Series(detail.vol_target_equity, index=pd.to_datetime(detail.dates) if detail.dates else None)
    html_content = export_html_tearsheet(
        returns=ret_series,
        equity_curve=eq_series,
        title=f"Strategy Matrix Tearsheet — {selected_row_id}",
    )
    return dcc.send_string(html_content, filename=f"strategy_matrix_{selected_row_id}_tearsheet.html")
