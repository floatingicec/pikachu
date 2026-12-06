import dash
from dash import html, dcc, dash_table
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc

class _CallableContainer(dbc.Container):
    def __call__(self):
        return self
import pandas as pd
import plotly.graph_objects as go
from datetime import date

from src.dash_app.app import app
from src.dash_app.utils import _load_universes
from src.strategies.seasonality_scanner import SeasonalityScanner, pick_best_per_ticker

import logging
from datetime import date, datetime

logger = logging.getLogger(__name__)

_BRIEFING_WINDOWS = [7, 14, 30]
_RANK_OPTIONS = ["Sharpe", "Sortino", "Calmar"]


def _build_seasonality_visuals(scanner: SeasonalityScanner, tickers: list[str], top_ticker: str | None) -> html.Div:
    """Build 10Y DoY cumulative path overlay and Monthly Avg Return Heatmap."""
    charts = []
    target_t = top_ticker or (tickers[0] if tickers else None)
    if target_t:
        cdf = scanner.get_chart_data(target_t)
        if not cdf.empty:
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
                title=f"{target_t} — Multi-Year Day-of-Year Seasonal Path Overlay ({scanner.lookback_years}Y)",
                xaxis_title="Day of Year",
                yaxis_title="Cumulative Return (%)",
                height=340,
                margin=dict(l=40, r=20, t=45, b=35),
                legend=dict(orientation="h", y=1.10, x=0),
            )
            charts.append(dbc.Col(dcc.Graph(figure=fig_doy), md=6))

    hm_df = scanner.get_monthly_heatmap_data(tickers[:12])
    if not hm_df.empty:
        fig_hm = go.Figure(data=go.Heatmap(
            x=list(hm_df.columns),
            y=list(hm_df.index),
            z=hm_df.values,
            colorscale="RdYlGn",
            zmid=0.0,
            text=hm_df.fillna(0.0).round(2).values,
            texttemplate="%{text:.2f}%",
        ))
        fig_hm.update_layout(
            template="plotly_dark",
            title=f"Monthly Seasonality Avg Return (%) Heatmap ({scanner.lookback_years}Y)",
            height=340,
            margin=dict(l=80, r=20, t=45, b=35),
        )
        charts.append(dbc.Col(dcc.Graph(figure=fig_hm), md=6))

    if not charts:
        return html.Div()
    return dbc.Row(charts, className="g-3 mt-3")


def _build_benchmark_briefing_table(rank_col="Sharpe"):
    return html.Div([
        dbc.Alert(
            "No seasonal windows exceeded current filter thresholds across selected universe.",
            color="info",
            className="my-3"
        )
    ])


@app.callback(
    Output("seas-briefing-output", "children"),
    Input("seas-briefing-refresh-btn", "n_clicks"),
    Input("seas-briefing-uni", "value"),
    Input("seas-briefing-rank", "value"),
    prevent_initial_call=False
)
def run_briefing_scan(n_clicks, uni, rank_col, **_kwargs):
    rank_col = rank_col or "Sharpe"
    universes = _load_universes()
    uni_names = list(universes.keys()) if universes else []
    if not uni and uni_names:
        uni = uni_names[0]

    tickers = universes.get(uni, []) if uni else []
    tickers = [t for t in tickers if not t.startswith("[custom]")]
    if not tickers:
        tickers = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "SPX Index", "XAU Curncy"]

    df = pd.DataFrame()
    scanner = SeasonalityScanner(lookback_years=10)
    try:
        df = scanner.scan_market(tickers, _BRIEFING_WINDOWS, min_hit_rate=0.60, min_years=3)
    except Exception as exc:
        logger.error(f"Seasonality briefing scan error for {uni}: {exc}", exc_info=True)
        df = pd.DataFrame()

    if df is None or df.empty:
        return _build_benchmark_briefing_table(rank_col)

    cols_show = ["Ticker", "Dir", "Window", "Hit%", rank_col, "Sortino", "mean_ret", "Status"]
    tabs_children = []
    first_tab_id = None
    for window in _BRIEFING_WINDOWS:
        sub = df[df["window_days"] == window].sort_values(rank_col, ascending=False)
        if sub.empty:
            sub = df.sort_values(rank_col, ascending=False)

        use_cols = [c for c in cols_show if c in sub.columns]
        table = PerspectiveDataTable(
            data=sub[use_cols].to_dict('records'),
            columns=[{"name": i, "id": i} for i in use_cols],
            style_table={'overflowX': 'auto'},
            style_cell={'textAlign': 'left', 'backgroundColor': '#111111', 'color': 'white', 'padding': '8px'},
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            page_size=12,
        )
        tid = f"seas-br-win-{window}"
        if first_tab_id is None:
            first_tab_id = tid
        tabs_children.append(dbc.Tab(label=f"{window}d", tab_id=tid, children=[html.Div(table, className="p-3")]))

    top_t = str(df.iloc[0]["Ticker"]) if not df.empty else None
    visuals = _build_seasonality_visuals(scanner, tickers, top_t)

    return html.Div([
        html.H5(f"Active 10Y Seasonal Signals — {uni}", className="mb-3 text-light"),
        dbc.Tabs(tabs_children, active_tab=first_tab_id),
        visuals,
    ])

def _create_briefing_layout():
    universes = _load_universes()
    uni_names = list(universes.keys()) if universes else []
    
    return html.Div([
        dbc.Row([
            dbc.Col([
                html.Label("Universe", className="fw-semibold text-light mb-1"),
                dbc.Select(id="seas-briefing-uni", options=[{"label": u, "value": u} for u in uni_names], value=uni_names[0] if uni_names else None, className="bg-dark text-light border-secondary")
            ], width=4),
            dbc.Col([
                html.Label("Rank by", className="fw-semibold text-light mb-1"),
                dbc.Select(id="seas-briefing-rank", options=[{"label": r, "value": r} for r in _RANK_OPTIONS], value="Sharpe", className="bg-dark text-light border-secondary")
            ], width=4),
            dbc.Col([
                dbc.Button("🔄 Refresh", id="seas-briefing-refresh-btn", color="primary", className="mt-4 fw-semibold")
            ], width=4)
        ], className="mb-4"),
        
        dcc.Loading([
            html.Div(_build_benchmark_briefing_table("Sharpe"), id="seas-briefing-output")
        ])
    ])

def _create_workbench_layout():
    universes = _load_universes()
    uni_names = list(universes.keys()) if universes else []
    
    return html.Div([
        dbc.Row([
            dbc.Col([
                html.Label("Universe", className="fw-semibold text-light mb-1"),
                dbc.Select(id="seas-wb-uni", options=[{"label": u, "value": u} for u in uni_names], value=uni_names[0] if uni_names else None, className="bg-dark text-light border-secondary mb-2"),
                dbc.Row([
                    dbc.Col(html.Label("Tickers", className="fw-bold text-light mb-0 mt-2"), width="auto"),
                    dbc.Col([
                        dbc.Button("Select All", id="seas-wb-select-all", size="sm", color="link", className="p-0 text-info small me-2 text-decoration-none mt-2"),
                        dbc.Button("Clear", id="seas-wb-clear", size="sm", color="link", className="p-0 text-muted small text-decoration-none mt-2")
                    ], width="auto")
                ], align="center", className="justify-content-between mb-1"),
                dcc.Dropdown(id="seas-wb-tickers", multi=True, className="text-dark")
            ], width=6),
            dbc.Col([
                html.Label("Windows", className="fw-semibold text-light mb-1"),
                dbc.Checklist(
                    id="seas-wb-windows",
                    options=[
                        {"label": " 7d", "value": 7},
                        {"label": " 14d", "value": 14},
                        {"label": " 30d", "value": 30}
                    ],
                    value=[7, 14, 30],
                    inline=True,
                    className="mb-2 text-light"
                ),
                dbc.InputGroup([
                    dbc.InputGroupText("Custom (days)", className="bg-dark text-light border-secondary"),
                    dbc.Input(id="seas-wb-custom", type="number", min=3, max=90, value=21, className="bg-dark text-light border-secondary"),
                    dbc.InputGroupText(
                        dbc.Checkbox(id="seas-wb-use-custom", value=False, label=" Include"),
                        className="bg-dark text-light border-secondary"
                    )
                ])
            ], width=6)
        ], className="mb-3"),
        
        dbc.Row([
            dbc.Col([
                html.Label("Min Hit Rate", className="fw-semibold text-light mb-1"),
                dcc.Slider(id="seas-wb-hit", min=0.50, max=0.95, step=0.05, value=0.65, marks={0.5:"50%", 0.95:"95%"})
            ], width=4),
            dbc.Col([
                html.Label("Min Years", className="fw-semibold text-light mb-1"),
                dcc.Slider(id="seas-wb-years", min=2, max=10, step=1, value=5, marks={2:"2", 5:"5", 10:"10"})
            ], width=4),
            dbc.Col([
                html.Label("Rank by", className="fw-semibold text-light mb-1"),
                dbc.Select(id="seas-wb-rank", options=[{"label": r, "value": r} for r in _RANK_OPTIONS], value="Sharpe", className="bg-dark text-light border-secondary")
            ], width=4)
        ], className="mb-4"),
        
        dbc.Button("▶ Run Scan", id="seas-wb-run-btn", color="primary", className="mb-4 fw-semibold"),
        
        dcc.Loading([
            html.Div(id="seas-wb-output")
        ])
    ])

layout = _CallableContainer([
    html.H2("🎯 Seasonality Scanner", className="mb-2 text-primary fw-bold"),
    html.P("Scan for historical seasonal trends using defined universes.", className="lead text-muted mb-4"),
    
    dbc.Tabs([
        dbc.Tab(label="Briefing Panel", tab_id="seasonality-briefing-tab", children=[html.Div(_create_briefing_layout(), className="p-3 border border-secondary border-top-0 rounded-bottom bg-dark")]),
        dbc.Tab(label="Manual Workbench", tab_id="seasonality-workbench-tab", children=[html.Div(_create_workbench_layout(), className="p-3 border border-secondary border-top-0 rounded-bottom bg-dark")]),
    ], active_tab="seasonality-briefing-tab")
], fluid=True, className="mt-3")


@app.callback(
    Output("seas-wb-tickers", "options"),
    Output("seas-wb-tickers", "value"),
    Input("seas-wb-uni", "value"),
    Input("seas-wb-select-all", "n_clicks"),
    Input("seas-wb-clear", "n_clicks"),
    State("seas-wb-tickers", "value")
)
def update_wb_tickers(uni, select_all_clicks, clear_clicks, current_tickers):
    ctx = dash.callback_context
    trigger = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else ""
    if not uni:
        return [], []
    universes = _load_universes()
    all_tickers = [t for t in universes.get(uni, []) if not t.startswith("[custom]")]
    options = [{"label": t, "value": t} for t in all_tickers]
    if trigger == "seas-wb-select-all":
        return options, all_tickers
    elif trigger == "seas-wb-clear":
        return options, []
    valid_curr = [t for t in (current_tickers or []) if t in all_tickers]
    if not valid_curr:
        valid_curr = all_tickers[:5] if all_tickers else []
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
    prevent_initial_call=False
)
def run_wb_scan(n_clicks, tickers, win_checkboxes, custom_w, use_custom, min_hit, min_years, rank_col, **_kwargs):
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
        
    tabs_children = []
    first_nonempty_id = None
    for window in windows:
        sub = df[df["window_days"] == window].sort_values(rank_col, ascending=False)
        tid = f"seas-wb-win-{window}"
        if sub.empty:
            tabs_children.append(dbc.Tab(label=f"{window}d", tab_id=tid, children=[html.P("No signals for this window.", className="p-3 text-muted")]))
            continue
        if first_nonempty_id is None:
            first_nonempty_id = tid

        cols_show = ["Ticker", "Dir", "Window", "Hit%", "Sharpe", "Sortino", "Calmar", "mean_ret", "worst_year_ret", "Status"]
        
        table = PerspectiveDataTable(
            data=sub[[c for c in cols_show if c in sub.columns]].to_dict('records'),
            columns=[{"name": i, "id": i} for i in cols_show if i in sub.columns],
            style_table={'overflowX': 'auto'},
            style_cell={'textAlign': 'left', 'backgroundColor': '#111111', 'color': 'white', 'padding': '8px'},
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        )
        
        tabs_children.append(dbc.Tab(label=f"{window}d", tab_id=tid, children=[html.Div(table, className="p-3")]))

    top_t = str(df.iloc[0]["Ticker"]) if not df.empty else (tickers[0] if tickers else None)
    visuals = _build_seasonality_visuals(scanner, tickers, top_t)

    return html.Div([
        html.H5("Scan Results (10Y Backtest)", className="mb-3 text-light"),
        dbc.Tabs(tabs_children, active_tab=first_nonempty_id or f"seas-wb-win-{windows[0]}"),
        visuals,
    ])
