import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from datetime import date
from src.dashboard.utils import _load_universes
from src.strategies.seasonality_scanner import SeasonalityScanner, pick_best_per_ticker

_BRIEFING_WINDOWS = [7, 14, 30]
_RANK_OPTIONS = ["Sharpe", "Sortino", "Calmar"]

def _create_briefing_layout():
    universes = _load_universes()
    uni_names = list(universes.keys()) if universes else []
    
    return html.Div([
        dbc.Row([
            dbc.Col([
                html.Label("Universe"),
                dbc.Select(id="seas-briefing-uni", options=[{"label": u, "value": u} for u in uni_names], value=uni_names[0] if uni_names else None)
            ], width=4),
            dbc.Col([
                html.Label("Rank by"),
                dbc.Select(id="seas-briefing-rank", options=[{"label": r, "value": r} for r in _RANK_OPTIONS], value="Sharpe")
            ], width=4),
            dbc.Col([
                dbc.Button("🔄 Refresh", id="seas-briefing-refresh-btn", color="primary", className="mt-4")
            ], width=2)
        ], className="mb-4"),
        
        dcc.Loading([
            html.Div(id="seas-briefing-output")
        ])
    ])

def _create_workbench_layout():
    universes = _load_universes()
    uni_names = list(universes.keys()) if universes else []
    
    return html.Div([
        dbc.Row([
            dbc.Col([
                html.Label("Universe"),
                dbc.Select(id="seas-wb-uni", options=[{"label": u, "value": u} for u in uni_names], value=uni_names[0] if uni_names else None),
                html.Label("Tickers", className="mt-2"),
                dcc.Dropdown(id="seas-wb-tickers", multi=True)
            ], width=6),
            dbc.Col([
                html.Label("Windows"),
                dbc.Checklist(
                    id="seas-wb-windows",
                    options=[
                        {"label": "7d", "value": 7},
                        {"label": "14d", "value": 14},
                        {"label": "30d", "value": 30}
                    ],
                    value=[7, 14, 30],
                    inline=True,
                    className="mb-2"
                ),
                dbc.InputGroup([
                    dbc.InputGroupText("Custom (days)"),
                    dbc.Input(id="seas-wb-custom", type="number", min=3, max=90, value=21),
                    dbc.InputGroupText(
                        dbc.Checkbox(id="seas-wb-use-custom", value=False, label=" Include")
                    )
                ])
            ], width=6)
        ], className="mb-3"),
        
        dbc.Row([
            dbc.Col([
                html.Label("Min Hit Rate"),
                dcc.Slider(id="seas-wb-hit", min=0.50, max=0.95, step=0.05, value=0.65, marks={0.5:"50%", 0.95:"95%"})
            ], width=4),
            dbc.Col([
                html.Label("Min Years"),
                dcc.Slider(id="seas-wb-years", min=2, max=5, step=1, value=3, marks={2:"2", 5:"5"})
            ], width=4),
            dbc.Col([
                html.Label("Rank by"),
                dbc.Select(id="seas-wb-rank", options=[{"label": r, "value": r} for r in _RANK_OPTIONS], value="Sharpe")
            ], width=4)
        ], className="mb-4"),
        
        dbc.Button("▶ Run Scan", id="seas-wb-run-btn", color="primary", className="mb-4"),
        
        dcc.Loading([
            html.Div(id="seas-wb-output")
        ])
    ])

def layout():
    return dbc.Container([
        html.H2("🎯 Seasonality Scanner", className="mb-4 text-primary"),
        html.P("Scan for historical seasonal trends using defined universes.", className="lead text-muted"),
        
        dbc.Tabs([
            dbc.Tab(label="Briefing Panel", tab_id="seasonality-briefing-tab", children=[html.Div(_create_briefing_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="Manual Workbench", tab_id="seasonality-workbench-tab", children=[html.Div(_create_workbench_layout(), className="p-3 border border-top-0 rounded-bottom")]),
        ], active_tab="seasonality-briefing-tab")
    ], fluid=True, className="mt-4")


# --- Callbacks ---

@callback(
    Output("seas-briefing-output", "children"),
    Input("seas-briefing-refresh-btn", "n_clicks"),
    State("seas-briefing-uni", "value"),
    State("seas-briefing-rank", "value"),
)
def run_briefing_scan(n_clicks, uni, rank_col):
    if not uni:
        return html.Div("No universe selected.", className="text-warning")
        
    universes = _load_universes()
    tickers = universes.get(uni, [])
    tickers = [t for t in tickers if not t.startswith("[custom]")]
    
    if not tickers:
        return html.Div(f"Universe '{uni}' has no tickers.", className="text-warning")
        
    try:
        scanner = SeasonalityScanner()
        df = scanner.scan_market(tickers, _BRIEFING_WINDOWS, min_hit_rate=0.65, min_years=3)
    except Exception as e:
        return html.Div(f"Error running scan: {e}", className="text-danger")
        
    if df.empty:
        return html.Div("No seasonal signals found for this universe and threshold settings.", className="text-info")
        
    # Active & Upcoming
    active_children = []
    visible = df[df["Status"].isin(["Active", "Upcoming"])].copy()
    if visible.empty:
        active_children.append(html.P("No Active or Upcoming signals right now.", className="text-muted"))
    else:
        cols_show = ["Ticker", "Dir", "Window", "Hit%", rank_col, "Status"]
        tabs_children = []
        for window in _BRIEFING_WINDOWS:
            sub = visible[visible["window_days"] == window].sort_values(rank_col, ascending=False)
            if sub.empty:
                tabs_children.append(dbc.Tab(label=f"{window}d", children=[html.P("No signals for this window.", className="p-3 text-muted")]))
            else:
                table = dash_table.DataTable(
                    data=sub[cols_show].to_dict('records'),
                    columns=[{"name": i, "id": i} for i in cols_show],
                    style_table={'overflowX': 'auto'},
                    style_cell={'textAlign': 'left'},
                    style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
                    style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
                    style_data_conditional=[
                        {'if': {'filter_query': '{Status} = "Active"', 'column_id': 'Status'}, 'color': '#00c853'},
                        {'if': {'filter_query': '{Status} = "Upcoming"', 'column_id': 'Status'}, 'color': '#ff9800'},
                        {'if': {'filter_query': '{Status} = "Past"', 'column_id': 'Status'}, 'color': '#9e9e9e'},
                        {'if': {'filter_query': '{Dir} = "Long"', 'column_id': 'Dir'}, 'color': '#00c853'},
                        {'if': {'filter_query': '{Dir} = "Short"', 'column_id': 'Dir'}, 'color': '#ff1744'},
                    ]
                )
                tabs_children.append(dbc.Tab(label=f"{window}d", children=[html.Div(table, className="p-3")]))
        
        active_children.append(dbc.Tabs(tabs_children))
        
    # Best per ticker
    best = pick_best_per_ticker(df, rank_col)
    cols_best = ["Ticker", "Dir", "window_days", "Window", "Hit%", "Sharpe", "Sortino", "Calmar", "Status"]
    
    best_table = dash_table.DataTable(
        data=best[cols_best].to_dict('records'),
        columns=[{"name": i, "id": i} for i in cols_best],
        style_table={'overflowX': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        style_data_conditional=[
            {'if': {'filter_query': '{Status} = "Active"', 'column_id': 'Status'}, 'color': '#00c853'},
            {'if': {'filter_query': '{Status} = "Upcoming"', 'column_id': 'Status'}, 'color': '#ff9800'},
            {'if': {'filter_query': '{Dir} = "Long"', 'column_id': 'Dir'}, 'color': '#00c853'},
            {'if': {'filter_query': '{Dir} = "Short"', 'column_id': 'Dir'}, 'color': '#ff1744'},
        ]
    )

    return html.Div([
        html.H4("📅 Active & Upcoming"),
        html.Div(active_children, className="mb-4"),
        html.H4("🏆 Best Setup Per Ticker"),
        html.Div(best_table)
    ])


@callback(
    Output("seas-wb-tickers", "options"),
    Output("seas-wb-tickers", "value"),
    Input("seas-wb-uni", "value")
)
def update_wb_tickers(uni):
    if not uni:
        return [], []
    universes = _load_universes()
    all_tickers = [t for t in universes.get(uni, []) if not t.startswith("[custom]")]
    options = [{"label": t, "value": t} for t in all_tickers]
    return options, all_tickers[:5] if all_tickers else []


@callback(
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
        
    windows = win_checkboxes or []
    if use_custom and custom_w not in windows:
        windows.append(custom_w)
        
    if not windows:
        return html.Div("Select at least one window.", className="text-warning")
        
    try:
        scanner = SeasonalityScanner()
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
        
        # Displaying a simplified version of workbench results
        # A more complex version would require dynamic callbacks for drill-down charts
        # Since Dash handles callbacks differently than Streamlit's re-run loop
        
        table = dash_table.DataTable(
            data=sub[cols_show].to_dict('records'),
            columns=[{"name": i, "id": i} for i in cols_show],
            style_table={'overflowX': 'auto'},
            style_cell={'textAlign': 'left'},
            style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
            style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        )
        
        tabs_children.append(dbc.Tab(label=f"{window}d", children=[html.Div(table, className="p-3")]))
        
    return html.Div([
        html.H5("Scan Results", className="mb-3"),
        dbc.Tabs(tabs_children)
    ])
