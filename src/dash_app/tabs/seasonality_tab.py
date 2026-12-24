import logging
from datetime import datetime

import dash
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from dash import dcc, html
from dash.dependencies import Input, Output, State

from src.dash_app.app import app
from src.core.trade_ticket import TradeTicket
from src.dash_app.components.idea_handoff_bar import (
    build_idea_handoff_bar,
    register_idea_handoff_callbacks,
)
from src.dash_app.components.perspective_grid import PerspectiveDataTable

register_idea_handoff_callbacks(app, "seas")
from src.dash_app.utils import _load_universes
from src.strategies.seasonality_scanner import (
    ASSET_CLASSES,
    SeasonalityScanner,
    classify_asset_class,
    get_ticker_change_spec,
    pick_best_per_ticker,
    sort_seasonality_results,
)


class _CallableContainer(dbc.Container):
    def __call__(self):
        return self


logger = logging.getLogger(__name__)

_BRIEFING_WINDOWS = [7, 14, 30]
_RANK_OPTIONS = ["Sharpe", "Sortino", "Calmar"]
_ALL_UNIVERSES_VAL = "__ALL__"
_ASSET_CLASS_OPTIONS = [{"label": "All Asset Classes", "value": "All"}] + [
    {"label": ac, "value": ac} for ac in ASSET_CLASSES
]
_STATUS_FILTER_OPTIONS = [
    {"label": "Active & Upcoming First (All)", "value": "active_first"},
    {"label": "Active & Upcoming Only", "value": "active_upcoming"},
    {"label": "Active Only", "value": "active_only"},
]
_STATUS_CONDITIONAL_STYLES = [
    {
        "if": {"filter_query": '{Status} = "Active"'},
        "backgroundColor": "rgba(16, 185, 129, 0.14)",
        "color": "#ecfdf5",
    },
    {
        "if": {"filter_query": '{Status} = "Active"', "column_id": "Status"},
        "color": "#34d399",
        "fontWeight": "bold",
    },
    {
        "if": {"filter_query": '{Status} = "Upcoming"'},
        "backgroundColor": "rgba(56, 189, 248, 0.12)",
        "color": "#f0f9ff",
    },
    {
        "if": {"filter_query": '{Status} = "Upcoming"', "column_id": "Status"},
        "color": "#38bdf8",
        "fontWeight": "bold",
    },
    {
        "if": {"filter_query": '{Status} = "Past"', "column_id": "Status"},
        "color": "#94a3b8",
    },
]


def _resolve_filtered_tickers(
    universes: dict[str, list[str]],
    uni: str | None,
    asset_class: str | None = "All",
) -> list[str]:
    """Resolve deduplicated tickers from universe selection and optional asset-class filter."""
    ac = str(asset_class or "All").strip()
    if not universes:
        raw_pairs: list[tuple[str, str | None]] = [
            (t, None) for t in ("EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "SPX Index", "XAU Curncy")
        ]
    elif not uni or uni == _ALL_UNIVERSES_VAL:
        seen: set[str] = set()
        raw_pairs = []
        for u_name, t_list in universes.items():
            for t in (t_list or []):
                if not t or str(t).startswith("[custom]") or t in seen:
                    continue
                seen.add(t)
                raw_pairs.append((t, u_name))
    else:
        raw_pairs = [
            (t, uni)
            for t in (universes.get(uni, []) or [])
            if t and not str(t).startswith("[custom]")
        ]

    if ac and ac != "All":
        filtered = [t for t, hint in raw_pairs if classify_asset_class(t, universe_hint=hint) == ac]
        return filtered
    return [t for t, _ in raw_pairs]


def _build_seasonality_table(sub: pd.DataFrame, cols_show: list[str], *, page_size: int = 15):
    use_cols = list(dict.fromkeys(c for c in cols_show if c in sub.columns))
    return PerspectiveDataTable(
        data=sub[use_cols].to_dict("records"),
        columns=[{"name": i, "id": i} for i in use_cols],
        style_table={"overflowX": "auto"},
        style_cell={
            "textAlign": "left",
            "backgroundColor": "#111111",
            "color": "white",
            "padding": "8px",
        },
        style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
        style_data_conditional=_STATUS_CONDITIONAL_STYLES,
        page_size=page_size,
    )


def _build_status_kpi_strip(df: pd.DataFrame) -> html.Div:
    if df is None or df.empty:
        return html.Div()
    n_active = int((df["Status"] == "Active").sum()) if "Status" in df.columns else 0
    n_upcoming = int((df["Status"] == "Upcoming").sum()) if "Status" in df.columns else 0
    n_total = int(len(df))
    n_classes = int(df["Asset Class"].nunique()) if "Asset Class" in df.columns else 0
    top_row = df.iloc[0]
    top_lbl = f"{top_row.get('Ticker', '')} {top_row.get('Dir', '')} ({top_row.get('Status', '')})"
    top_sub = f"{top_row.get('Window', '')} · {top_row.get('Timing', '')}"

    return dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("ACTIVE WINDOWS NOW", className="text-muted d-block"),
            html.H5(f"{n_active}", className="mb-0 text-success fw-bold"),
        ], className="py-2 px-3"), className="bg-dark border-secondary"), md=2, sm=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("UPCOMING (≤30D)", className="text-muted d-block"),
            html.H5(f"{n_upcoming}", className="mb-0 text-info fw-bold"),
        ], className="py-2 px-3"), className="bg-dark border-secondary"), md=2, sm=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("TOTAL SIGNALS", className="text-muted d-block"),
            html.H5(f"{n_total} ({n_classes} classes)", className="mb-0 text-light"),
        ], className="py-2 px-3"), className="bg-dark border-secondary"), md=3, sm=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("TOP PRIORITY SIGNAL", className="text-muted d-block"),
            html.Div(top_lbl, className="fw-semibold text-light small"),
            html.Small(top_sub, className="text-muted"),
        ], className="py-2 px-3"), className="bg-dark border-secondary"), md=5, sm=12),
    ], className="g-2 mb-3")


def _build_monthly_heatmap_figure(
    hm_df: pd.DataFrame,
    *,
    unit: str,
    lookback_years: int,
) -> go.Figure:
    """Build a unit-pure Monthly Seasonality Heatmap (never mixing % returns with bps yield changes)."""
    if unit == "bps":
        title = f"Rates & Spreads — Monthly Avg Change (bps) Heatmap ({lookback_years}Y)"
        text_vals = hm_df.fillna(0.0).round(1).values
        text_tpl = "%{text:+.1f}bp"
        hover_tpl = "%{y} · %{x}<br>Avg Change: %{z:+.1f} bps<extra></extra>"
        cb_title = "Δ (bps)"
        cscale = "RdBu_r"
    else:
        title = f"Price Assets (Stocks / FX / Cmdty) — Monthly Avg Return (%) Heatmap ({lookback_years}Y)"
        text_vals = hm_df.fillna(0.0).round(2).values
        text_tpl = "%{text:+.2f}%"
        hover_tpl = "%{y} · %{x}<br>Avg Return: %{z:+.2f}%<extra></extra>"
        cb_title = "Ret (%)"
        cscale = "RdYlGn"

    fig_hm = go.Figure(
        data=go.Heatmap(
            x=list(hm_df.columns),
            y=list(hm_df.index),
            z=hm_df.values,
            colorscale=cscale,
            zmid=0.0,
            text=text_vals,
            texttemplate=text_tpl,
            hovertemplate=hover_tpl,
            colorbar=dict(title=cb_title, thickness=12),
        )
    )
    height_px = max(320, min(480, 120 + 24 * len(hm_df)))
    fig_hm.update_layout(
        template="plotly_dark",
        title=title,
        height=height_px,
        margin=dict(l=110, r=20, t=48, b=35),
    )
    return fig_hm


def _build_seasonality_visuals(scanner: SeasonalityScanner, tickers: list[str], top_ticker: str | None) -> html.Div:
    """Build 10Y DoY cumulative path overlay and unit-separated Monthly Heatmaps (% vs bps)."""
    doy_col = None
    target_t = top_ticker or (tickers[0] if tickers else None)
    if target_t:
        cdf = scanner.get_chart_data(target_t)
        if not cdf.empty:
            unit_lbl = cdf.attrs.get("unit") or get_ticker_change_spec(target_t)[2]
            y_title = "Cumulative Change (bps)" if unit_lbl == "bps" else (
                "Cumulative Change (pts)" if unit_lbl == "pts" else "Cumulative Return (%)"
            )
            fig_doy = go.Figure()
            curr_yr = str(datetime.now().year)
            for col in cdf.columns:
                ser = cdf[col].dropna()
                if ser.empty:
                    continue
                if col == "Seasonal Avg":
                    fig_doy.add_trace(go.Scatter(x=ser.index, y=ser.values, mode="lines", name="10Y Seasonal Avg", line=dict(color="#f59e0b", width=3)))
                elif col == curr_yr:
                    fig_doy.add_trace(go.Scatter(x=ser.index, y=ser.values, mode="lines", name=f"{col} YTD", line=dict(color="#38bdf8", width=2.8)))
                else:
                    fig_doy.add_trace(go.Scatter(x=ser.index, y=ser.values, mode="lines", name=str(col), line=dict(color="rgba(148,163,184,0.28)", width=1), hoverinfo="skip"))
            fig_doy.add_hline(y=0, line_dash="dot", line_color="grey")
            fig_doy.update_layout(
                template="plotly_dark",
                title=f"{target_t} — Multi-Year Day-of-Year Seasonal Path Overlay ({scanner.lookback_years}Y · {unit_lbl})",
                xaxis_title="Day of Year",
                yaxis_title=y_title,
                height=340,
                margin=dict(l=48, r=20, t=48, b=35),
                legend=dict(orientation="h", y=1.10, x=0),
            )
            doy_col = dcc.Graph(id="seas-doy-overlay-graph", figure=fig_doy)

    # Strictly separate Price Assets (% return) from Rates/Spreads (bps change) before building heatmaps
    pct_tickers = [t for t in tickers if get_ticker_change_spec(t)[2] == "%"][:12]
    bps_tickers = [t for t in tickers if get_ticker_change_spec(t)[2] == "bps"][:12]

    hm_pct_df = scanner.get_monthly_heatmap_data(pct_tickers, unit_filter="%") if pct_tickers else pd.DataFrame()
    hm_bps_df = scanner.get_monthly_heatmap_data(bps_tickers, unit_filter="bps") if bps_tickers else pd.DataFrame()

    hm_graphs = []
    if not hm_pct_df.empty:
        hm_graphs.append(
            dcc.Graph(
                id="seas-heatmap-pct-graph",
                figure=_build_monthly_heatmap_figure(hm_pct_df, unit="%", lookback_years=scanner.lookback_years),
            )
        )
    if not hm_bps_df.empty:
        hm_graphs.append(
            dcc.Graph(
                id="seas-heatmap-bps-graph",
                figure=_build_monthly_heatmap_figure(hm_bps_df, unit="bps", lookback_years=scanner.lookback_years),
            )
        )

    rows = []
    if doy_col is not None and len(hm_graphs) == 1:
        rows.append(dbc.Row([dbc.Col(doy_col, md=6), dbc.Col(hm_graphs[0], md=6)], className="g-3 mt-3"))
    else:
        if doy_col is not None:
            rows.append(dbc.Row([dbc.Col(doy_col, md=12)], className="g-3 mt-3"))
        if len(hm_graphs) == 2:
            rows.append(dbc.Row([dbc.Col(hm_graphs[0], md=6), dbc.Col(hm_graphs[1], md=6)], className="g-3 mt-2"))
        elif len(hm_graphs) == 1:
            rows.append(dbc.Row([dbc.Col(hm_graphs[0], md=12)], className="g-3 mt-2"))

    if not rows:
        return html.Div()
    return html.Div(rows)


def _build_benchmark_briefing_table(rank_col="Sharpe"):
    return html.Div([
        dbc.Alert(
            "No seasonal windows exceeded current filter thresholds across selected asset class / universe.",
            color="info",
            className="my-3",
        )
    ])


def _apply_status_filter(df: pd.DataFrame, status_filter: str | None) -> pd.DataFrame:
    mode = str(status_filter or "active_first").strip().lower()
    if mode == "active_only":
        return df[df["Status"] == "Active"].copy()
    if mode == "active_upcoming":
        return df[df["Status"].isin(["Active", "Upcoming"])].copy()
    return df.copy()


@app.callback(
    Output("seas-briefing-output", "children"),
    Input("seas-briefing-refresh-btn", "n_clicks"),
    Input("seas-briefing-asset-class", "value"),
    Input("seas-briefing-uni", "value"),
    Input("seas-briefing-rank", "value"),
    Input("seas-briefing-status", "value"),
    prevent_initial_call=False,
)
def run_briefing_scan(
    n_clicks,
    asset_class="All",
    uni=_ALL_UNIVERSES_VAL,
    rank_col="Sharpe",
    status_filter="active_first",
    **_kwargs,
):
    rank_col = rank_col or "Sharpe"
    asset_class = asset_class or "All"
    universes = _load_universes()
    tickers = _resolve_filtered_tickers(universes, uni, asset_class=asset_class)
    if not tickers:
        return _build_benchmark_briefing_table(rank_col)

    df = pd.DataFrame()
    scanner = SeasonalityScanner(lookback_years=10)
    try:
        df = scanner.scan_market(tickers, _BRIEFING_WINDOWS, min_hit_rate=0.60, min_years=3)
    except Exception as exc:
        logger.error(f"Seasonality briefing scan error for {uni}/{asset_class}: {exc}", exc_info=True)
        df = pd.DataFrame()

    if df is None or df.empty:
        return _build_benchmark_briefing_table(rank_col)

    if asset_class != "All" and "Asset Class" in df.columns:
        df = df[df["Asset Class"] == asset_class].copy()

    df = _apply_status_filter(df, status_filter)
    if df.empty:
        return _build_benchmark_briefing_table(rank_col)

    df = sort_seasonality_results(df, rank_col=rank_col)
    cols_show = ["Status", "Timing", "Asset Class", "Ticker", "Dir", "Window", "Hit%", rank_col, "Sortino", "mean_ret", "Unit"]

    tabs_children = []
    # First tab: unified cross-window view showing Active & Upcoming right at the top
    n_au = int(df["Status"].isin(["Active", "Upcoming"]).sum())
    all_table = _build_seasonality_table(df, cols_show, page_size=15)
    tabs_children.append(
        dbc.Tab(
            label=f"All Windows ({n_au} Active/Upc)",
            tab_id="seas-br-win-all",
            children=[html.Div(all_table, className="p-3")],
        )
    )

    for window in _BRIEFING_WINDOWS:
        sub = sort_seasonality_results(df[df["window_days"] == window], rank_col=rank_col)
        tid = f"seas-br-win-{window}"
        if sub.empty:
            tabs_children.append(
                dbc.Tab(
                    label=f"{window}d (0)",
                    tab_id=tid,
                    children=[html.P("No qualifying signals for this window.", className="p-3 text-muted")],
                )
            )
            continue
        w_au = int(sub["Status"].isin(["Active", "Upcoming"]).sum())
        table = _build_seasonality_table(sub, cols_show, page_size=12)
        tabs_children.append(
            dbc.Tab(
                label=f"{window}d ({w_au} Act/Upc)",
                tab_id=tid,
                children=[html.Div(table, className="p-3")],
            )
        )

    top_t = str(df.iloc[0]["Ticker"]) if not df.empty else None
    visuals = _build_seasonality_visuals(scanner, tickers, top_t)
    scope_lbl = "All Universes" if (not uni or uni == _ALL_UNIVERSES_VAL) else uni
    ac_lbl = "All Asset Classes" if asset_class == "All" else asset_class

    # Build 1-click Idea Handoff selector & bar from top seasonal windows
    seas_ticket_map: dict[str, dict] = {}
    seas_opts: list[dict[str, str]] = []
    for idx_r, srow in df.head(25).iterrows():
        tkr = str(srow.get("Ticker") or "").strip()
        if not tkr:
            continue
        dir_raw = str(srow.get("Dir") or "LONG").upper()
        direction = "SHORT" if "SHORT" in dir_raw or "SELL" in dir_raw else "LONG"
        win_lbl = str(srow.get("Window") or "")
        win_days = int(srow.get("window_days") or 30)
        st_lbl = str(srow.get("Status") or "")
        tm_lbl = str(srow.get("Timing") or "")
        def _parse_num(val):
            if val is None or pd.isna(val):
                return None
            try:
                f = float(str(val).replace("%", "").replace(",", "").strip())
                return f if f == f else None
            except (TypeError, ValueError):
                return None

        hit_v = _parse_num(srow.get("Hit%"))
        sh_v = _parse_num(srow.get("Sharpe"))
        ac_raw = str(srow.get("Asset Class") or "")
        key = f"{idx_r}||{tkr}||{win_lbl}"
        tk = TradeTicket(
            symbol=tkr,
            asset_class=ac_raw,
            instrument_type="spot",
            direction=direction,
            notional=10_000_000.0,
            horizon_days=win_days,
            strategy=f"seasonality_{win_lbl}",
            conviction=min(99.0, hit_v) if hit_v is not None else 65.0,
            source_tab="seasonality_tab",
            backtest_target="strategy",
            backtest_params={
                "strategy_name": "seasonality",
                "lookback_days": 1095,
                "window_days": win_days,
                "window_label": win_lbl,
            },
            signal_snapshot={
                "status": st_lbl,
                "timing": tm_lbl,
                "hit_rate_pct": hit_v,
                "sharpe": sh_v,
                "window": win_lbl,
            },
            rationale=f"[{st_lbl} · {tm_lbl}] {direction} {tkr} ({win_lbl}) · Hit {hit_v:.0f}% · Sharpe {sh_v:.2f}" if (hit_v is not None and sh_v is not None) else f"[{st_lbl}] {direction} {tkr} ({win_lbl})",
        )
        seas_ticket_map[key] = tk.to_dict()
        seas_opts.append({
            "label": f"[{st_lbl}] {direction} {tkr} · {win_lbl} ({tm_lbl}) | Hit {hit_v:.0f}% · SR {sh_v:.2f}" if (hit_v is not None and sh_v is not None) else f"[{st_lbl}] {direction} {tkr} · {win_lbl}",
            "value": key,
        })

    def_seas_key = seas_opts[0]["value"] if seas_opts else None
    seas_handoff_block = html.Div([
        dcc.Store(id="seas-br-ticket-map", data=seas_ticket_map),
        dbc.Row([
            dbc.Col([
                html.Label("Select Seasonal Signal for 1-Click Backtest / Trade Tracker Handoff", className="small text-muted mb-1"),
                dcc.Dropdown(
                    id="seas-br-handoff-select",
                    options=seas_opts,
                    value=def_seas_key,
                    clearable=False,
                    className="text-dark",
                ),
            ], md=12),
        ], className="mb-2"),
        build_idea_handoff_bar(
            "seas",
            initial_ticket=seas_ticket_map.get(def_seas_key) if def_seas_key else None,
            backtest_btn_label="⚡ Jump to Backtest",
            track_btn_label="📌 Track Idea",
        ),
    ])

    return html.Div([
        html.H5(f"Active & Upcoming 10Y Seasonal Signals — {ac_lbl} ({scope_lbl})", className="mb-2 text-light"),
        _build_status_kpi_strip(df),
        seas_handoff_block,
        dbc.Tabs(tabs_children, active_tab="seas-br-win-all"),
        visuals,
    ])


@app.callback(
    Output("seas-handoff-ticket", "data"),
    Input("seas-br-handoff-select", "value"),
    State("seas-br-ticket-map", "data"),
    prevent_initial_call=True,
)
def sync_seasonality_handoff_ticket(selected_key, ticket_map):
    """Sync selected Seasonality window into the 1-click Idea Handoff Bar."""
    if not selected_key or not isinstance(ticket_map, dict):
        return dash.no_update
    tk = ticket_map.get(selected_key)
    return tk if tk is not None else dash.no_update


def _universe_options(universes: dict[str, list[str]]) -> list[dict[str, str]]:
    uni_names = [u for u in (universes.keys() if universes else []) if u != "Custom"]
    return [{"label": "All Universes", "value": _ALL_UNIVERSES_VAL}] + [
        {"label": u, "value": u} for u in uni_names
    ]


def _create_briefing_layout():
    universes = _load_universes()
    uni_opts = _universe_options(universes)

    return html.Div([
        dbc.Row([
            dbc.Col([
                html.Label("Asset Class", className="fw-semibold text-light mb-1"),
                dbc.Select(
                    id="seas-briefing-asset-class",
                    options=_ASSET_CLASS_OPTIONS,
                    value="All",
                    className="bg-dark text-light border-secondary",
                ),
            ], md=3, sm=6),
            dbc.Col([
                html.Label("Universe", className="fw-semibold text-light mb-1"),
                dbc.Select(
                    id="seas-briefing-uni",
                    options=uni_opts,
                    value=_ALL_UNIVERSES_VAL,
                    className="bg-dark text-light border-secondary",
                ),
            ], md=3, sm=6),
            dbc.Col([
                html.Label("Window Status", className="fw-semibold text-light mb-1"),
                dbc.Select(
                    id="seas-briefing-status",
                    options=_STATUS_FILTER_OPTIONS,
                    value="active_first",
                    className="bg-dark text-light border-secondary",
                ),
            ], md=3, sm=6),
            dbc.Col([
                html.Label("Rank by", className="fw-semibold text-light mb-1"),
                dbc.Select(
                    id="seas-briefing-rank",
                    options=[{"label": r, "value": r} for r in _RANK_OPTIONS],
                    value="Sharpe",
                    className="bg-dark text-light border-secondary",
                ),
            ], md=2, sm=4),
            dbc.Col([
                dbc.Button("🔄 Refresh", id="seas-briefing-refresh-btn", color="primary", className="mt-4 fw-semibold w-100"),
            ], md=1, sm=2),
        ], className="g-2 mb-4"),

        dcc.Loading([
            html.Div(_build_benchmark_briefing_table("Sharpe"), id="seas-briefing-output")
        ]),
    ])


def _create_workbench_layout():
    universes = _load_universes()
    uni_opts = _universe_options(universes)

    return html.Div([
        dbc.Row([
            dbc.Col([
                dbc.Row([
                    dbc.Col([
                        html.Label("Asset Class", className="fw-semibold text-light mb-1"),
                        dbc.Select(
                            id="seas-wb-asset-class",
                            options=_ASSET_CLASS_OPTIONS,
                            value="All",
                            className="bg-dark text-light border-secondary mb-2",
                        ),
                    ], width=6),
                    dbc.Col([
                        html.Label("Universe", className="fw-semibold text-light mb-1"),
                        dbc.Select(
                            id="seas-wb-uni",
                            options=uni_opts,
                            value=_ALL_UNIVERSES_VAL,
                            className="bg-dark text-light border-secondary mb-2",
                        ),
                    ], width=6),
                ], className="g-2"),
                dbc.Row([
                    dbc.Col(html.Label("Tickers", className="fw-bold text-light mb-0 mt-2"), width="auto"),
                    dbc.Col([
                        dbc.Button("Select All", id="seas-wb-select-all", size="sm", color="link", className="p-0 text-info small me-2 text-decoration-none mt-2"),
                        dbc.Button("Clear", id="seas-wb-clear", size="sm", color="link", className="p-0 text-muted small text-decoration-none mt-2"),
                    ], width="auto"),
                ], align="center", className="justify-content-between mb-1"),
                dcc.Dropdown(id="seas-wb-tickers", multi=True, className="text-dark"),
            ], width=6),
            dbc.Col([
                html.Label("Windows", className="fw-semibold text-light mb-1"),
                dbc.Checklist(
                    id="seas-wb-windows",
                    options=[
                        {"label": " 7d", "value": 7},
                        {"label": " 14d", "value": 14},
                        {"label": " 30d", "value": 30},
                    ],
                    value=[7, 14, 30],
                    inline=True,
                    className="mb-2 text-light",
                ),
                dbc.InputGroup([
                    dbc.InputGroupText("Custom (days)", className="bg-dark text-light border-secondary"),
                    dbc.Input(id="seas-wb-custom", type="number", min=3, max=90, value=21, className="bg-dark text-light border-secondary"),
                    dbc.InputGroupText(
                        dbc.Checkbox(id="seas-wb-use-custom", value=False, label=" Include"),
                        className="bg-dark text-light border-secondary",
                    ),
                ]),
            ], width=6),
        ], className="mb-3"),

        dbc.Row([
            dbc.Col([
                html.Label("Min Hit Rate", className="fw-semibold text-light mb-1"),
                dcc.Slider(id="seas-wb-hit", min=0.50, max=0.95, step=0.05, value=0.65, marks={0.5: "50%", 0.95: "95%"}),
            ], width=3),
            dbc.Col([
                html.Label("Min Years", className="fw-semibold text-light mb-1"),
                dcc.Slider(id="seas-wb-years", min=2, max=10, step=1, value=5, marks={2: "2", 5: "5", 10: "10"}),
            ], width=3),
            dbc.Col([
                html.Label("Window Status", className="fw-semibold text-light mb-1"),
                dbc.Select(
                    id="seas-wb-status",
                    options=_STATUS_FILTER_OPTIONS,
                    value="active_first",
                    className="bg-dark text-light border-secondary",
                ),
            ], width=3),
            dbc.Col([
                html.Label("Rank by", className="fw-semibold text-light mb-1"),
                dbc.Select(
                    id="seas-wb-rank",
                    options=[{"label": r, "value": r} for r in _RANK_OPTIONS],
                    value="Sharpe",
                    className="bg-dark text-light border-secondary",
                ),
            ], width=3),
        ], className="mb-4"),

        dbc.Button("▶ Run Scan", id="seas-wb-run-btn", color="primary", className="mb-4 fw-semibold"),

        dcc.Loading([
            html.Div(id="seas-wb-output")
        ]),
    ])


layout = _CallableContainer([
    html.H2("🎯 Seasonality Scanner", className="mb-2 text-primary fw-bold"),
    html.P("Scan historical seasonal windows filtered by asset class, prioritizing active and upcoming windows first.", className="lead text-muted mb-4"),

    dbc.Tabs([
        dbc.Tab(label="Briefing Panel", tab_id="seasonality-briefing-tab", children=[html.Div(_create_briefing_layout(), className="p-3 border border-secondary border-top-0 rounded-bottom bg-dark")]),
        dbc.Tab(label="Manual Workbench", tab_id="seasonality-workbench-tab", children=[html.Div(_create_workbench_layout(), className="p-3 border border-secondary border-top-0 rounded-bottom bg-dark")]),
    ], active_tab="seasonality-briefing-tab"),
], fluid=True, className="mt-3")


@app.callback(
    Output("seas-wb-tickers", "options"),
    Output("seas-wb-tickers", "value"),
    Input("seas-wb-uni", "value"),
    Input("seas-wb-asset-class", "value"),
    Input("seas-wb-select-all", "n_clicks"),
    Input("seas-wb-clear", "n_clicks"),
    State("seas-wb-tickers", "value"),
)
def update_wb_tickers(uni, asset_class, select_all_clicks, clear_clicks, current_tickers):
    trigger = ""
    try:
        ctx = dash.callback_context
        trigger = ctx.triggered[0]["prop_id"].split(".")[0] if ctx and ctx.triggered else ""
    except Exception:
        trigger = ""
    universes = _load_universes()
    all_tickers = _resolve_filtered_tickers(universes, uni, asset_class=asset_class)
    options = [
        {"label": f"{t} [{classify_asset_class(t)}]", "value": t}
        for t in all_tickers
    ]
    if trigger == "seas-wb-select-all":
        return options, all_tickers
    if trigger == "seas-wb-clear":
        return options, []
    if trigger in ("seas-wb-asset-class", "seas-wb-uni"):
        return options, all_tickers[:10] if len(all_tickers) > 10 else all_tickers
    valid_curr = [t for t in (current_tickers or []) if t in all_tickers]
    if not valid_curr:
        valid_curr = all_tickers[:8] if all_tickers else []
    return options, valid_curr


@app.callback(
    Output("seas-wb-output", "children"),
    Input("seas-wb-run-btn", "n_clicks"),
    State("seas-wb-tickers", "value"),
    State("seas-wb-windows", "value"),
    State("seas-wb-custom", "value"),
    State("seas-wb-use-custom", "value"),
    State("seas-wb-hit", "value"),
    State("seas-wb-years", "value"),
    State("seas-wb-rank", "value"),
    State("seas-wb-status", "value"),
    prevent_initial_call=False,
)
def run_wb_scan(
    n_clicks,
    tickers,
    win_checkboxes,
    custom_w,
    use_custom,
    min_hit,
    min_years,
    rank_col,
    status_filter="active_first",
    **_kwargs,
):
    if not tickers:
        return html.Div("Select at least one ticker.", className="text-warning")

    windows = list(win_checkboxes or [])
    if use_custom and custom_w is not None:
        try:
            cw = int(custom_w)
            if cw > 0 and cw not in windows:
                windows.append(cw)
        except Exception:
            pass

    if not windows:
        return html.Div("Select at least one window.", className="text-warning")

    try:
        scanner = SeasonalityScanner(lookback_years=10)
        df = scanner.scan_market(tickers, windows, min_hit_rate=min_hit, min_years=min_years)
    except Exception as e:
        return html.Div(f"Error running scan: {e}", className="text-danger")

    if df.empty:
        return html.Div("No signals found. Try lowering Min Hit Rate or Min Years.", className="text-info")

    df = _apply_status_filter(df, status_filter)
    if df.empty:
        return html.Div("No Active/Upcoming signals matched current thresholds. Try widening Window Status or Min Hit Rate.", className="text-info")

    rank_col = rank_col or "Sharpe"
    df = sort_seasonality_results(df, rank_col=rank_col)
    cols_show = ["Status", "Timing", "Asset Class", "Ticker", "Dir", "Window", "Hit%", "Sharpe", "Sortino", "Calmar", "mean_ret", "worst_year_ret", "Unit"]

    tabs_children = []
    n_au = int(df["Status"].isin(["Active", "Upcoming"]).sum())
    tabs_children.append(
        dbc.Tab(
            label=f"All Windows ({n_au} Act/Upc)",
            tab_id="seas-wb-win-all",
            children=[html.Div(_build_seasonality_table(df, cols_show, page_size=15), className="p-3")],
        )
    )

    for window in windows:
        sub = sort_seasonality_results(df[df["window_days"] == window], rank_col=rank_col)
        tid = f"seas-wb-win-{window}"
        if sub.empty:
            tabs_children.append(dbc.Tab(label=f"{window}d (0)", tab_id=tid, children=[html.P("No signals for this window.", className="p-3 text-muted")]))
            continue
        w_au = int(sub["Status"].isin(["Active", "Upcoming"]).sum())
        table = _build_seasonality_table(sub, cols_show, page_size=12)
        tabs_children.append(dbc.Tab(label=f"{window}d ({w_au} Act/Upc)", tab_id=tid, children=[html.Div(table, className="p-3")]))

    top_t = str(df.iloc[0]["Ticker"]) if not df.empty else (tickers[0] if tickers else None)
    visuals = _build_seasonality_visuals(scanner, tickers, top_t)

    return html.Div([
        html.H5("Scan Results (10Y Backtest · Active & Upcoming First)", className="mb-2 text-light"),
        _build_status_kpi_strip(df),
        dbc.Tabs(tabs_children, active_tab="seas-wb-win-all"),
        visuals,
    ])
