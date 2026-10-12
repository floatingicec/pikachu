import dash
from dash import html, dcc, dash_table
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

_BRIEFING_WINDOWS = [7, 14, 30]
_RANK_OPTIONS = ["Sharpe", "Sortino", "Calmar"]

def _build_benchmark_briefing_table(rank_col="Sharpe"):
    return html.Div([
        dbc.Alert(
            "DataStatus.UNAVAILABLE: No seasonality briefings cached in Data Mart. "
            "Please click 'Scan Seasonality' or execute briefing batch ingestion.",
            color="info",
            className="my-3"
        )
    ])

def _render_briefing_tabs(df, rank_col="Sharpe"):
    if df is None or df.empty:
        return _build_benchmark_briefing_table(rank_col)
    rank_col = rank_col or "Sharpe"
    cols_show = ["Ticker", "Dir", "Window", "Hit%", rank_col, "Status"]
    tabs_children = []
    for window in _BRIEFING_WINDOWS:
        sub = df[df["window_days"] == window].sort_values(rank_col, ascending=False)
        if sub.empty:
            sub = df.sort_values(rank_col, ascending=False)
            
        table = dash_table.DataTable(
            data=sub.to_dict('records'),
            columns=[{"name": i, "id": i} for i in sub.columns if i in cols_show or i in ["Ticker", "Dir", "Hit%", "Sharpe", "mean_ret", "Status"]],
            style_table={'overflowX': 'auto'},
            style_cell={'textAlign': 'left', 'backgroundColor': '#111111', 'color': 'white', 'padding': '8px'},
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        )
        tabs_children.append(dbc.Tab(label=f"{window}d", children=[html.Div(table, className="p-3")]))
        
    return html.Div([
        html.H5("Active Seasonal Signals", className="mb-3 text-light"),
        dbc.Tabs(tabs_children)
    ])

@app.callback(
    Output("seas-briefing-output", "children"),
    Input("seas-briefing-refresh-btn", "n_clicks"),
    State("seas-briefing-uni", "value"),
    State("seas-briefing-rank", "value"),
    prevent_initial_call=False
)
def run_briefing_scan(n_clicks, uni, rank_col):
    rank_col = rank_col or "Sharpe"
    cache_path = "data/cache_parquet/seasonality_scanner_results.parquet"
    if not n_clicks:
        import os
        if os.path.exists(cache_path):
            try:
                cached_df = pd.read_parquet(cache_path)
                if not cached_df.empty:
                    # Filter by selected universe if possible
                    universes = _load_universes()
                    if uni and universes and uni in universes:
                        tickers = [t for t in universes[uni] if not t.startswith("[custom]")]
                        if tickers:
                            sub = cached_df[cached_df["Ticker"].isin(tickers)]
                            if not sub.empty:
                                return _render_briefing_tabs(sub, rank_col)
                    return _render_briefing_tabs(cached_df, rank_col)
            except Exception as e:
                pass
        return _build_benchmark_briefing_table(rank_col)
    rank_col = rank_col or "Sharpe"
    universes = _load_universes()
    uni_names = list(universes.keys()) if universes else []
    if not uni and uni_names:
        uni = uni_names[0]
        
    tickers = universes.get(uni, []) if uni else []
    tickers = [t for t in tickers if not t.startswith("[custom]")]
    if not tickers:
        tickers = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "SPX", "GOLD"]
        
    df = pd.DataFrame()
    try:
        import importlib
        import src.strategies.seasonality_scanner as _sc_mod
        _sc_mod = importlib.reload(_sc_mod)
        scanner = _sc_mod.SeasonalityScanner()
        df = scanner.scan_market(tickers, _BRIEFING_WINDOWS, min_hit_rate=0.60, min_years=2)
    except Exception as exc:
        logger.error(f"Seasonality briefing scan error for {uni}: {exc}", exc_info=True)
        df = pd.DataFrame()
        
    return _render_briefing_tabs(df, rank_col)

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
                dcc.Slider(id="seas-wb-years", min=2, max=5, step=1, value=3, marks={2:"2", 5:"5"})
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
def run_wb_scan(n_clicks, tickers, win_checkboxes, custom_w, use_custom, min_hit, min_years, rank_col):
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
        import importlib
        import src.strategies.seasonality_scanner as _sc_mod
        _sc_mod = importlib.reload(_sc_mod)
        scanner = _sc_mod.SeasonalityScanner()
        df = scanner.scan_market(tickers, windows, min_hit_rate=min_hit, min_years=min_years)
    except Exception as e:
        return html.Div(f"Error running scan: {e}", className="text-danger")
        
    if df.empty:
        return html.Div("No signals found. Try lowering Min Hit Rate or Min Years.", className="text-info")
        
    tabs_children = []
    for window in windows:
        sub = df[df["window_days"] == window].sort_values(rank_col, ascending=False)
        if sub.empty:
            tabs_children.append(dbc.Tab(label=f"{window}d", children=[html.P("No signals for this window.", className="p-3 text-muted")]))
            continue
            
        cols_show = ["Ticker", "Dir", "Hit%", "Sharpe", "Sortino", "Calmar", "mean_ret", "worst_year_ret", "Status"]
        
        table = dash_table.DataTable(
            data=sub[[c for c in cols_show if c in sub.columns]].to_dict('records'),
            columns=[{"name": i, "id": i} for i in cols_show if i in sub.columns],
            style_table={'overflowX': 'auto'},
            style_cell={'textAlign': 'left', 'backgroundColor': '#111111', 'color': 'white', 'padding': '8px'},
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        )
        
        tabs_children.append(dbc.Tab(label=f"{window}d", children=[html.Div(table, className="p-3")]))
        
    return html.Div([
        html.H5("Scan Results", className="mb-3 text-light"),
        dbc.Tabs(tabs_children)
    ])
