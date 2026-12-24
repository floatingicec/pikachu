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
from dash import ALL, Input, Output, State, callback, callback_context, dcc, dash_table, html, no_update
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
from src.backtest.manifest import sanitize_strict_json
from src.backtest.validation import export_html_tearsheet
from src.core.copilot_commands import (
    build_matrix_cache_key,
    match_matrix_row_index,
    normalize_backtest_horizon,
    normalize_fx_pair_code,
)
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


def _build_controls_row1(defaults: dict[str, Any] | None = None) -> dbc.Row:
    """Build first row of top controls: date range, asset classes, fx pairs, rates."""
    d = defaults or {}
    pair_vals = list(d.get("fx_pairs", DEFAULT_FX_PAIRS))
    pair_opts = list(dict.fromkeys(list(DEFAULT_FX_PAIRS) + pair_vals))
    c_start = dcc.DatePickerSingle(id="smx-start", date=d.get("start_date", dt.date(2021, 1, 1)), display_format="YYYY-MM-DD", className="d-block text-dark")
    c_end = dcc.DatePickerSingle(id="smx-end", date=d.get("end_date", dt.date.today()), display_format="YYYY-MM-DD", className="d-block text-dark")
    c_assets = dcc.Dropdown(id="smx-asset-classes", options=_make_opts(DEFAULT_ASSET_CLASSES), value=list(d.get("asset_classes", DEFAULT_ASSET_CLASSES)), multi=True, className="text-dark")
    c_pairs = dcc.Dropdown(id="smx-fx-pairs", options=_make_opts(pair_opts), value=pair_vals, multi=True, className="text-dark")
    c_curves = dcc.Dropdown(id="smx-rates-curves", options=_make_opts(DEFAULT_RATES_CURVES), value=list(d.get("rates_curves", DEFAULT_RATES_CURVES)), multi=True, className="text-dark")
    return dbc.Row([_col("Start Date", c_start, 2), _col("End Date", c_end, 2), _col("Asset Classes", c_assets, 3), _col("FX Pairs", c_pairs, 3), _col("Rates Curves", c_curves, 2)], className="g-2 mb-2")


def _build_controls_row2(defaults: dict[str, Any] | None = None) -> dbc.Row:
    """Build second row of controls: windows, strike mode, roll days, moneyness, hedge."""
    d = defaults or {}
    strike_val = d.get("strike_mode", "fixed")
    c_win = dcc.Dropdown(id="smx-windows", options=_make_opts(DEFAULT_WINDOWS), value=list(d.get("windows", DEFAULT_WINDOWS)), multi=True, className="text-dark")
    c_sm = dcc.Dropdown(id="smx-strike-mode", options=[{"label": "Fixed (Hold)", "value": "fixed"}, {"label": "Floating (Roll)", "value": "floating"}], value=strike_val, clearable=False, className="text-dark")
    c_rd = dcc.Dropdown(id="smx-floating-roll-days", options=[{"label": f"{day}d", "value": day} for day in (1, 5, 10, 21)], value=int(d.get("floating_roll_days", 5)), disabled=(strike_val != "floating"), clearable=False, className="text-dark")
    c_mm = dcc.Dropdown(id="smx-moneyness-mode", options=[{"label": "Delta (10D-50D)", "value": "delta"}, {"label": "% OTM Wings", "value": "pct_otm"}], value=d.get("moneyness_mode", "delta"), clearable=False, className="text-dark")
    c_hm = dcc.Dropdown(id="smx-hedge-mode", options=[{"label": "Both", "value": "both"}, {"label": "Unhedged", "value": "unhedged"}, {"label": "Delta-Hedged", "value": "delta_hedged"}], value=d.get("hedge_mode", "both"), clearable=False, className="text-dark")
    return dbc.Row([_col("Windows", c_win, 2), _col("Strike Mode", c_sm, 2), _col("Roll Days", c_rd, 2), _col("Moneyness", c_mm, 3), _col("Option Hedge", c_hm, 3)], className="g-2 mb-2")


def _build_controls_row3(defaults: dict[str, Any] | None = None) -> dbc.Row:
    """Build third row of controls: fly weights, entry, signal, sampling, actions."""
    d = defaults or {}
    c_fw = dcc.Dropdown(id="smx-fly-weights", options=[{"label": "Duration-Neutral (DV01)", "value": "duration_neutral"}, {"label": "Equal (50/50)", "value": "equal_50_50"}], value=d.get("fly_weight_mode", "duration_neutral"), clearable=False, className="text-dark")
    c_em = dcc.Dropdown(id="smx-entry-mode", options=[{"label": "Unconditional", "value": "unconditional"}, {"label": "Signal-Gated", "value": "signal"}], value=d.get("entry_mode", "unconditional"), clearable=False, className="text-dark")
    c_sn = dcc.Dropdown(
        id="smx-signal-name",
        options=[
            {"label": "TSMOM", "value": "tsmom"},
            {"label": "Carry Z", "value": "carry_z"},
            {"label": "Mean-Rev Z", "value": "mean_reversion"},
            {"label": "VRP", "value": "vrp"},
            {"label": "25D Skew Z", "value": "skew_z"},
            {"label": "25D / Rates Fly Z", "value": "fly_z"},
        ],
        value=d.get("signal_name", "tsmom"),
        clearable=False,
        className="text-dark",
    )
    c_sm = dcc.Dropdown(id="smx-sampling-mode", options=[{"label": "Non-Overlapping", "value": "non_overlapping"}, {"label": "Overlapping (Daily)", "value": "overlapping"}], value=d.get("sampling_mode", "non_overlapping"), clearable=False, className="text-dark")
    btns = dbc.ButtonGroup([dbc.Button("🚀 Run Matrix", id="smx-run-btn", color="primary", size="sm"), dbc.Button("🛑 Cancel", id="smx-cancel-btn", color="danger", size="sm", disabled=True)], className="w-100")
    return dbc.Row([_col("Fly Weights", c_fw, 2), _col("Entry Mode", c_em, 2), _col("Signal", c_sn, 2), _col("Sampling", c_sm, 3), _col("Execute", btns, 3)], className="g-2")


def _build_top_controls(defaults: dict[str, Any] | None = None) -> dbc.Card:
    """Build collapsible top parameter control card."""
    header = dbc.CardHeader(html.Span("⚙️ Matrix Generation Parameters", className="fw-bold text-info small"))
    body = dbc.CardBody([_build_controls_row1(defaults), _build_controls_row2(defaults), _build_controls_row3(defaults)], className="p-3")
    return dbc.Card([header, body], className="mb-3 bg-dark border-secondary shadow-sm")


def _build_filter_bar(defaults: dict[str, Any] | None = None) -> dbc.Card:
    """Build instant client/cache filter bar."""
    d = defaults or {}
    c_vm = dbc.RadioItems(id="smx-view-mode", options=[{"label": "Unified Table", "value": "Unified Table"}, {"label": "1W–3M Pivot Heatmap", "value": "1W–3M Pivot Heatmap"}], value="Unified Table", inline=True, className="small text-light")
    c_reg = dbc.RadioItems(id="smx-regime-filter", options=[{"label": "All Regimes", "value": "All"}, {"label": "Low Vol", "value": "Low"}, {"label": "Normal Vol", "value": "Normal"}, {"label": "Crisis Vol", "value": "Crisis"}], value="All", inline=True, className="small text-light")
    c_fa = dcc.Dropdown(id="smx-filter-asset", options=_make_opts(["All", "FX Spot", "FX Options", "Rates"]), value=d.get("filter_asset", "All"), clearable=False, className="text-dark small")
    c_fw = dcc.Dropdown(id="smx-filter-window", options=_make_opts(["All", "1W", "2W", "1M", "3M"]), value=d.get("filter_window", "All"), clearable=False, className="text-dark small")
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


def _build_table_view(initial_data: list[dict[str, Any]], selected_index: int = 0) -> html.Div:
    """Build DataTable view container."""
    safe_idx = selected_index if (initial_data and 0 <= selected_index < len(initial_data)) else 0
    dt_comp = dash_table.DataTable(
        id="smx-results-table",
        columns=_get_table_columns(),
        data=initial_data,
        row_selectable="single",
        selected_rows=[safe_idx] if initial_data else [],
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


def _load_starter_snapshot() -> tuple[list[dict[str, Any]], go.Figure, str, str | None]:
    """Auto-hydrate starter snapshot from cache or run default config, hiding empty UNAVAILABLE clutter."""
    cache_key = "default_snapshot"
    snap = load_matrix_snapshot(cache_key)
    if snap is None:
        try:
            snap = run_strategy_matrix(MatrixConfig(), use_cache=True, cache_key=cache_key)
        except Exception as e:
            logger.warning("Cold-start snapshot generation deferred: %s", e)
            return [], go.Figure(), cache_key, "Cold-start matrix snapshot deferred; select parameters and click Run Matrix."
    _set_memory_cache(cache_key, snap)
    raw_rows = [r.to_dict() for r in snap.rows]
    valid_rows = [
        r for r in raw_rows
        if str(r.get("data_status", "")).upper() != "UNAVAILABLE" and (r.get("n_trades") or 0) > 0
    ]
    hidden_count = len(raw_rows) - len(valid_rows)
    formatted = _format_table_rows(valid_rows)
    pivot_df = build_horizon_pivot(snap.summary_df, metric="sharpe") if valid_rows else pd.DataFrame()
    fig = _build_pivot_heatmap_figure(pivot_df)
    banner_msg = (
        f"No completed canonical matrix runs in starter snapshot ({hidden_count} UNAVAILABLE / 0-trade rows hidden). Select a focused universe and click 'Run Matrix'."
        if not valid_rows and raw_rows
        else (f"Showing {len(valid_rows)} valid matrix strategies ({hidden_count} UNAVAILABLE rows hidden)." if hidden_count > 0 else None)
    )
    return formatted, fig, cache_key, banner_msg


def _is_matrix_copilot_command(command: Any) -> bool:
    return (
        isinstance(command, dict)
        and command.get("target_route") == "/backtest"
        and command.get("subtab") == "bt-tab-matrix"
    )


def resolve_matrix_command_defaults(command: dict[str, Any]) -> dict[str, Any]:
    """Resolve normalized Strategy Matrix UI control defaults from a Copilot page command."""
    p = command.get("params") if isinstance(command.get("params"), dict) else {}
    assets = list(p["asset_classes"]) if p.get("asset_classes") else list(DEFAULT_ASSET_CLASSES)
    pairs = [normalize_fx_pair_code(x) for x in p["fx_pairs"]] if p.get("fx_pairs") else list(DEFAULT_FX_PAIRS)
    default_curves = [] if (p.get("asset_classes") and "Rates" not in assets) else list(DEFAULT_RATES_CURVES)
    curves = list(p["rates_curves"]) if p.get("rates_curves") is not None else default_curves
    windows = [normalize_backtest_horizon(w) for w in p["windows"]] if p.get("windows") else list(DEFAULT_WINDOWS)
    return {
        "start_date": str(p.get("start_date") or "2021-01-01")[:10],
        "end_date": str(p.get("end_date") or dt.date.today().isoformat())[:10],
        "asset_classes": assets,
        "fx_pairs": pairs,
        "rates_curves": curves,
        "windows": windows,
        "strike_mode": p.get("strike_mode") or "fixed",
        "floating_roll_days": int(p.get("floating_roll_days") or 5),
        "moneyness_mode": p.get("moneyness_mode") or "delta",
        "hedge_mode": p.get("hedge_mode") or "both",
        "fly_weight_mode": p.get("fly_weight_mode") or "duration_neutral",
        "entry_mode": p.get("entry_mode") or "unconditional",
        "signal_name": p.get("signal_name") or "tsmom",
        "sampling_mode": p.get("sampling_mode") or "non_overlapping",
        "spot_tc_bps": p.get("spot_tc_bps"),
        "em_spot_tc_bps": p.get("em_spot_tc_bps"),
        "target_vol": p.get("target_vol"),
        "strategy_focus": p.get("strategy_focus"),
        "filter_asset": assets[0] if len(assets) == 1 else "All",
        "filter_window": windows[0] if len(windows) == 1 else "All",
    }


def _config_from_defaults(d: dict[str, Any]) -> MatrixConfig:
    kw: dict[str, Any] = {}
    if d.get("spot_tc_bps") is not None:
        kw["spot_tc_bps"] = float(d["spot_tc_bps"])
    if d.get("em_spot_tc_bps") is not None:
        kw["em_spot_tc_bps"] = float(d["em_spot_tc_bps"])
    if d.get("target_vol") is not None:
        kw["target_vol"] = float(d["target_vol"])
    return MatrixConfig(
        start_date=dt.date.fromisoformat(str(d["start_date"])[:10]),
        end_date=dt.date.fromisoformat(str(d["end_date"])[:10]),
        asset_classes=tuple(d["asset_classes"]),
        fx_pairs=tuple(d["fx_pairs"]),
        rates_curves=tuple(d["rates_curves"]),
        windows=tuple(d["windows"]),
        strike_mode=d["strike_mode"],
        floating_roll_days=int(d["floating_roll_days"]),
        moneyness_mode=d["moneyness_mode"],
        hedge_mode=d["hedge_mode"],
        fly_weight_mode=d["fly_weight_mode"],
        entry_mode=d["entry_mode"],
        signal_name=d["signal_name"],
        sampling_mode=d["sampling_mode"],
        **kw,
    )


def _execute_copilot_matrix_run(d: dict[str, Any], preferred_key: str | None = None):
    """Run or load cached MatrixConfig from Copilot defaults and return rows, fig, key, sel_idx, banner, ctx."""
    cfg = _config_from_defaults(d)
    cache_key = preferred_key or build_matrix_cache_key(cfg)
    snap = load_matrix_snapshot(cache_key)
    if snap is None or snap.config != cfg:
        snap = run_strategy_matrix(cfg, use_cache=True, cache_key=cache_key)
    _set_memory_cache(cache_key, snap)
    raw_rows = [r.to_dict() for r in snap.rows]
    valid_rows = [r for r in raw_rows if str(r.get("data_status", "")).upper() != "UNAVAILABLE" and (r.get("n_trades") or 0) > 0]
    formatted = _format_table_rows(valid_rows)
    sel_idx = match_matrix_row_index(
        formatted,
        pair=d["fx_pairs"][0] if d["fx_pairs"] else None,
        window=d["windows"][0] if d["windows"] else None,
        strategy_focus=d.get("strategy_focus"),
    )
    pivot_df = build_horizon_pivot(snap.summary_df, metric="sharpe") if valid_rows else pd.DataFrame()
    fig = _build_pivot_heatmap_figure(pivot_df)
    top_row = formatted[sel_idx] if formatted else {}
    tc_note = f" | TC {cfg.spot_tc_bps:.1f} bps"
    banner = (
        f"Copilot Matrix run complete: {len(formatted)} valid rows "
        f"({', '.join(cfg.fx_pairs)} | {', '.join(cfg.windows)}{tc_note} | Status: {snap.data_status})."
    )
    ctx_summary = (
        f"{top_row.get('instrument', ','.join(cfg.fx_pairs))} {top_row.get('window', ','.join(cfg.windows))} "
        f"{top_row.get('strategy', '')} Sharpe={top_row.get('sharpe')} Carry%={top_row.get('carry_theta_share_pct')} "
        f"({len(formatted)} valid rows, Status={snap.data_status})"
    ).strip()
    page_ctx = {
        "route": "/backtest",
        "subtab": "bt-tab-matrix",
        "summary": ctx_summary,
        "params": {
            "fx_pairs": list(cfg.fx_pairs),
            "windows": list(cfg.windows),
            "asset_classes": list(cfg.asset_classes),
            "start_date": cfg.start_date.isoformat(),
            "end_date": cfg.end_date.isoformat(),
            "spot_tc_bps": cfg.spot_tc_bps,
            "signal_name": cfg.signal_name,
        },
    }
    return raw_rows, formatted, fig, cache_key, sel_idx, banner, snap.data_status, page_ctx


def render_strategy_matrix_panel(initial_command: dict[str, Any] | None = None) -> html.Div:
    """Render the complete Cross-Asset Strategy Matrix panel, optionally hydrated by a Copilot command."""
    defaults: dict[str, Any] | None = None
    last_cmd_id: str | None = None
    tc_overrides: dict[str, Any] | None = None
    selected_idx = 0
    banner_color = "info"

    if _is_matrix_copilot_command(initial_command):
        defaults = resolve_matrix_command_defaults(initial_command)
        last_cmd_id = initial_command.get("command_id")
        tc_overrides = {
            k: defaults[k] for k in ("spot_tc_bps", "em_spot_tc_bps", "target_vol") if defaults.get(k) is not None
        } or None
        if initial_command.get("auto_run", True):
            try:
                raw_rows, initial_rows, initial_pivot_fig, cache_key, selected_idx, banner_msg, status, _ = (
                    _execute_copilot_matrix_run(defaults, preferred_key=initial_command.get("cache_key"))
                )
                store_rows = raw_rows
                banner_color = "success" if initial_rows else "warning"
            except Exception as exc:
                logger.warning("Copilot initial matrix run failed: %s", exc)
                store_rows, initial_rows, initial_pivot_fig, cache_key = [], [], go.Figure(), "copilot_error"
                banner_msg, banner_color = f"DataStatus.UNAVAILABLE: Matrix execution failed ({exc}).", "danger"
        else:
            initial_rows, initial_pivot_fig, cache_key, _ = _load_starter_snapshot()
            store_rows = initial_rows
            banner_msg = "Copilot prefilled Matrix parameters. Review and click 'Run Matrix'."
    else:
        initial_rows, initial_pivot_fig, cache_key, banner_msg = _load_starter_snapshot()
        store_rows = initial_rows

    selected_row_id = initial_rows[selected_idx]["row_id"] if (initial_rows and selected_idx < len(initial_rows)) else None
    stores = [
        dcc.Store(id={"type": "smx-cmd-relay", "index": "main"}, storage_type="memory", data=None),
        dcc.Store(id="smx-data-store", storage_type="memory", data={"cache_key": cache_key, "rows": sanitize_strict_json(store_rows)}),
        dcc.Store(id="smx-selected-row-store", storage_type="session", data=selected_row_id),
        dcc.Store(id="smx-last-cmd-id", storage_type="session", data=last_cmd_id),
        dcc.Store(id="smx-tc-overrides", storage_type="session", data=sanitize_strict_json(tc_overrides)),
        dcc.Download(id="smx-download-tearsheet-csv"),
        dcc.Download(id="smx-download-tearsheet-html"),
    ]
    title_block = html.Div([
        html.H4("🌐 Cross-Asset Multi-Horizon Strategy Matrix", className="text-light mb-1"),
        html.P("Institutional 1W/2W/1M/3M multi-horizon backtesting across FX Spot, FX Options (Fixed & Floating Strike), and Rates Curves with causal 3-State HMM regime decomposition & Deflated Sharpe Ratio (DSR).", className="text-muted small mb-3"),
    ])
    init_banner = dbc.Alert(banner_msg, color=banner_color, className="py-2 small") if banner_msg else None
    views = [html.Div(id="smx-status-banner", children=init_banner, className="mb-2"), _build_top_controls(defaults), _build_filter_bar(defaults), _build_table_view(initial_rows, selected_index=selected_idx), _build_pivot_view(initial_pivot_fig), _build_drilldown_view()]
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
    asset_target = str(asset or "All").strip().lower()
    window_target = str(window or "All").strip().lower()
    for r in candidate_rows:
        if str(r.get("data_status", "")).upper() == "UNAVAILABLE" or (r.get("n_trades") or 0) <= 0:
            continue
        r_asset = str(r.get("asset_class") or "").strip().lower()
        if asset_target != "all" and r_asset != asset_target:
            continue
        r_win = str(r.get("window") or "").strip().lower()
        if window_target != "all" and r_win != window_target:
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
        State("smx-tc-overrides", "data"),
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
def smx_run_matrix_callback(n_clicks, start, end, assets, pairs, rates, windows, strike, roll, money, hedge, fly_w, entry, sig, samp, current_store, tc_overrides=None):
    """Execute strategy matrix calculation in background with live cancellation support."""
    if not n_clicks:
        return no_update, no_update
    config = _extract_config_from_inputs(start, end, assets, pairs, rates, windows, strike, roll, money, hedge, fly_w, entry, sig, samp)
    if isinstance(tc_overrides, dict):
        if tc_overrides.get("spot_tc_bps") is not None:
            config.spot_tc_bps = float(tc_overrides["spot_tc_bps"])
        if tc_overrides.get("em_spot_tc_bps") is not None:
            config.em_spot_tc_bps = float(tc_overrides["em_spot_tc_bps"])
        if tc_overrides.get("target_vol") is not None:
            config.target_vol = float(tc_overrides["target_vol"])
    use_default = (config == MatrixConfig())
    cache_key = "default_snapshot" if use_default else f"run_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}"
    try:
        res = run_strategy_matrix(config, use_cache=use_default, cache_key=cache_key)
        _set_memory_cache(cache_key, res)
        raw_rows = sanitize_strict_json([r.to_dict() for r in res.rows])
        valid_cnt = sum(1 for r in raw_rows if str(r.get("data_status", "")).upper() != "UNAVAILABLE" and (r.get("n_trades") or 0) > 0)
        cfg_short = (getattr(res.manifest, "config_hash", "") or "")[:12]
        pit_note = f" | Grading={res.data_grading}" + (f" | PIT warnings={len(res.pit_warnings)}" if res.pit_warnings else "")
        manifest_note = f" | Manifest={cfg_short}" if cfg_short else ""
        banner = dbc.Alert(
            f"✅ Matrix execution complete: {valid_cnt} valid rows ({len(raw_rows)} evaluated across {len(config.windows)} horizons; Status: {res.data_status}{pit_note}{manifest_note}).",
            color="success" if valid_cnt > 0 and res.data_status == "VALID" else "warning",
            dismissable=True,
        )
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
    res = _MEMORY_RESULT_CACHE.get(cache_key) or load_matrix_snapshot(cache_key)
    detail = _get_detail_from_cache(cache_key, selected_row_id)
    if detail is None or not detail.daily_returns:
        return no_update
    ret_series = pd.Series(detail.daily_returns, index=pd.to_datetime(detail.dates) if detail.dates else None)
    eq_series = pd.Series(detail.vol_target_equity, index=pd.to_datetime(detail.dates) if detail.dates else None)
    html_content = export_html_tearsheet(
        returns=ret_series,
        equity_curve=eq_series,
        title=f"Strategy Matrix Tearsheet — {selected_row_id}",
        data_snapshot_ids=res.data_snapshot_ids if res is not None else None,
        data_grading=res.data_grading if res is not None else None,
        pit_warnings=res.pit_warnings if res is not None else None,
        manifest=res.manifest if res is not None else None,
    )
    return dcc.send_string(html_content, filename=f"strategy_matrix_{selected_row_id}_tearsheet.html")


@callback(
    Output({"type": "smx-cmd-relay", "index": ALL}, "data"),
    Input("copilot-page-command", "data"),
    State({"type": "smx-cmd-relay", "index": ALL}, "id"),
    prevent_initial_call=True,
)
def _relay_copilot_command_to_mounted_matrix(command, relay_ids):
    """Forward Copilot commands only when Strategy Matrix is mounted, avoiding nonexistent-Output errors."""
    if not relay_ids:
        return []
    payload = command if _is_matrix_copilot_command(command) else no_update
    return [payload for _ in relay_ids]


@callback(
    [
        Output("smx-start", "date"),
        Output("smx-end", "date"),
        Output("smx-asset-classes", "value"),
        Output("smx-fx-pairs", "options"),
        Output("smx-fx-pairs", "value"),
        Output("smx-rates-curves", "value"),
        Output("smx-windows", "value"),
        Output("smx-strike-mode", "value"),
        Output("smx-floating-roll-days", "value"),
        Output("smx-moneyness-mode", "value"),
        Output("smx-hedge-mode", "value"),
        Output("smx-fly-weights", "value"),
        Output("smx-entry-mode", "value"),
        Output("smx-signal-name", "value"),
        Output("smx-sampling-mode", "value"),
        Output("smx-filter-asset", "value"),
        Output("smx-filter-window", "value"),
        Output("smx-tc-overrides", "data"),
        Output("smx-data-store", "data", allow_duplicate=True),
        Output("smx-status-banner", "children", allow_duplicate=True),
        Output("smx-results-table", "selected_rows"),
        Output("smx-last-cmd-id", "data"),
        Output("copilot-page-context", "data", allow_duplicate=True),
    ],
    Input({"type": "smx-cmd-relay", "index": "main"}, "data"),
    [State("smx-last-cmd-id", "data"), State("smx-data-store", "data")],
    prevent_initial_call=True,
)
def smx_apply_copilot_command(command, last_cmd_id, current_store):
    """Apply typed Copilot page commands to an already-mounted Strategy Matrix panel."""
    if not _is_matrix_copilot_command(command):
        return (no_update,) * 23
    cmd_id = command.get("command_id")
    if cmd_id and cmd_id == last_cmd_id:
        return (no_update,) * 23

    d = resolve_matrix_command_defaults(command)
    pair_opts = _make_opts(list(dict.fromkeys(list(DEFAULT_FX_PAIRS) + list(d["fx_pairs"]))))
    tc_overrides = {
        k: d[k] for k in ("spot_tc_bps", "em_spot_tc_bps", "target_vol") if d.get(k) is not None
    } or None

    store_out: Any = no_update
    banner_out: Any = dbc.Alert("Copilot prefilled Matrix parameters. Click 'Run Matrix' to execute.", color="info", dismissable=True)
    sel_out: Any = no_update
    page_ctx: dict[str, Any] = {
        "route": "/backtest",
        "subtab": "bt-tab-matrix",
        "summary": f"Prefilled {', '.join(d['fx_pairs'])} {', '.join(d['windows'])} (pending run)",
        "params": {"fx_pairs": d["fx_pairs"], "windows": d["windows"], "start_date": d["start_date"], "end_date": d["end_date"]},
    }
    if command.get("auto_run", True):
        try:
            raw_rows, formatted, _, cache_key, sel_idx, msg, _, page_ctx = _execute_copilot_matrix_run(
                d, preferred_key=command.get("cache_key")
            )
            store_out = {"cache_key": cache_key, "rows": raw_rows}
            banner_out = dbc.Alert(msg, color="success" if formatted else "warning", dismissable=True)
            sel_out = [sel_idx] if formatted else []
        except Exception as exc:
            logger.exception("Copilot Matrix command failed")
            store_out = current_store or no_update
            banner_out = dbc.Alert(f"DataStatus.UNAVAILABLE: Matrix execution failed ({exc}).", color="danger", dismissable=True)
            page_ctx["summary"] = f"Matrix execution failed: {exc}"

    return (
        d["start_date"], d["end_date"], d["asset_classes"], pair_opts, d["fx_pairs"],
        d["rates_curves"], d["windows"], d["strike_mode"], d["floating_roll_days"],
        d["moneyness_mode"], d["hedge_mode"], d["fly_weight_mode"], d["entry_mode"],
        d["signal_name"], d["sampling_mode"], d["filter_asset"], d["filter_window"],
        tc_overrides, store_out, banner_out, sel_out, cmd_id, page_ctx,
    )
