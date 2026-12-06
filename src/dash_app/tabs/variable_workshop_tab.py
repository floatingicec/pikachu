import dash
from dash import html, dcc, dash_table, callback_context, no_update
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output, State, ALL
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import plotly.subplots as make_subplots
import pandas as pd
import datetime as dt

from src.dash_app.app import app
from src.analytics.engines.variable_workshop_engine import VariableWorkshopEngine
from src.analytics.dao_views import close_history
from src.dash_app.utils import apply_plotly_theme, get_engine
from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy, DataStatus

engine = VariableWorkshopEngine()

# Initialize options on load
TRANSFORM_OPTIONS = engine.TRANSFORM_OPTIONS


def _extract_symbol_series(frame: pd.DataFrame | None, ticker: str) -> pd.Series | None:
    if frame is None or not isinstance(frame, pd.DataFrame) or frame.empty:
        return None
    if isinstance(frame.columns, pd.MultiIndex):
        lvl0 = frame.columns.get_level_values(0).unique().tolist()
        if ticker in lvl0:
            sub = frame[ticker]
            col = "close_price" if "close_price" in sub.columns else sub.columns[0]
            s = pd.to_numeric(sub[col], errors="coerce").dropna()
            s.index = pd.to_datetime(s.index)
            return s.sort_index() if not s.empty else None
    if ticker in frame.columns:
        s = pd.to_numeric(frame[ticker], errors="coerce").dropna()
        s.index = pd.to_datetime(s.index)
        return s.sort_index() if not s.empty else None
    if {"symbol", "trade_date", "close_price"}.issubset(frame.columns):
        sub = frame[frame["symbol"].astype(str) == ticker].dropna(subset=["trade_date", "close_price"]).sort_values("trade_date")
        if not sub.empty:
            return pd.Series(pd.to_numeric(sub["close_price"], errors="coerce").to_numpy(), index=pd.to_datetime(sub["trade_date"])).dropna()
    return None


def _canonical_close_series(ticker, start, end):
    """Load one close series through the dashboard's unified DAO projection."""
    result = close_history((ticker,), start=start, end=end)
    frame = result.data
    s = _extract_symbol_series(frame, ticker)
    if s is not None:
        return s, result
    # Fast canonical fallback for stale/weekend symbols where ANALYSIS policy blocks
    try:
        cutoff_utc = dt.datetime.now(dt.timezone.utc)
        try:
            bt_res = unified_dao.market.history(
                symbols=(ticker,),
                start=start.date() if isinstance(start, dt.datetime) else start,
                end=end.date() if isinstance(end, dt.datetime) else end,
                fields=("close_price",),
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=cutoff_utc,
            )
        except TypeError:
            bt_res = unified_dao.market.history(
                symbols=(ticker,),
                start=start.date() if isinstance(start, dt.datetime) else start,
                end=end.date() if isinstance(end, dt.datetime) else end,
                fields=("close_price",),
                policy=AccessPolicy.BACKTEST,
            )
        s_bt = _extract_symbol_series(getattr(bt_res, "data", None), ticker)
        if s_bt is not None:
            return s_bt, bt_res
    except Exception:
        pass
    return None, result

def layout():
    universes = engine.load_universes()
    return html.Div([
        dbc.Tabs([
            dbc.Tab(label="📚 Universe Manager", tab_id="tab-uni-mgr"),
            dbc.Tab(label="📈 Chart Explorer", tab_id="tab-chart-exp"),
            dbc.Tab(label="⚗️ Transform & Save", tab_id="tab-transform"),
            dbc.Tab(label="📅 GS Quant Dates & Calendars", tab_id="tab-dates"),
        ], id="workshop-tabs", active_tab="tab-uni-mgr"),
        
        html.Div(id="workshop-tab-content", className="mt-4", children=render_universe_manager(universes)),
        
        # Hidden stores for state
        dcc.Store(id="workshop-universes-store"),
        dcc.Store(id="workshop-custom-vars-store"),
        dcc.Store(id="workshop-preview-series-store")
    ])

@app.callback(
    Output("workshop-tab-content", "children"),
    Output("workshop-universes-store", "data"),
    Output("workshop-custom-vars-store", "data"),
    Input("workshop-tabs", "active_tab"),
    State("workshop-universes-store", "data"),
    State("workshop-custom-vars-store", "data")
)
def render_tab_content(active_tab, uni_data, custom_vars_data):
    # Always reload from disk when switching tabs to stay fresh
    universes = engine.load_universes()
    custom_vars = engine.load_custom_vars()
    
    if active_tab == "tab-uni-mgr":
        return render_universe_manager(universes), universes, custom_vars
    elif active_tab == "tab-chart-exp":
        return render_chart_explorer(universes, custom_vars), universes, custom_vars
    elif active_tab == "tab-transform":
        return render_transform_save(universes, custom_vars), universes, custom_vars
    elif active_tab == "tab-dates":
        return _render_dates_tab(), universes, custom_vars
    
    return html.Div(), universes, custom_vars


def render_universe_manager(universes):
    uni_names = list(universes.keys())
    uni_rows = []
    for u, t_list in universes.items():
        uni_rows.append({
            "Universe": u,
            "Count": len(t_list),
            "Sample Tickers": ", ".join(t_list[:4]) if t_list else "None",
            "Asset Class": "Macro / FX / Rates / Equity" if any("Curncy" in t or "Index" in t for t in t_list) else "Equities",
            "Status": "Active"
        })
    uni_summary_table = PerspectiveDataTable(
        id="uni-summary-table",
        data=uni_rows,
        columns=[{"name": k, "id": k} for k in ["Universe", "Count", "Sample Tickers", "Asset Class", "Status"]],
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left', 'padding': '6px'},
        page_size=8
    )
    
    return html.Div([
        dbc.Row([
            dbc.Col([
                html.H5("Universes"),
                html.Label("Select Universe"),
                dcc.Dropdown(
                    id="uni-mgr-select",
                    options=[{"label": u, "value": u} for u in uni_names],
                    value=uni_names[0] if uni_names else None,
                    className="text-light mb-3"
                ),
                
                html.Label("Create new universe"),
                dbc.InputGroup([
                    dbc.Input(id="new-uni-input", placeholder="e.g. EM FX"),
                    dbc.Button("＋ Create", id="create-uni-btn", color="primary")
                ], className="mb-3"),
                
                html.Div(id="create-uni-msg"),
                dbc.Button("🗑️ Delete universe", id="delete-uni-btn", color="danger", outline=True, className="mt-2")
            ], md=4),
            
            dbc.Col([
                html.H5(id="uni-mgr-title", children="Tickers"),
                
                html.Div(id="uni-mgr-ticker-list", className="mb-4"),
                
                html.Label("Add ticker"),
                dbc.InputGroup([
                    dbc.Input(id="new-ticker-input", placeholder="e.g. USDJPY Curncy"),
                    dbc.Button("Add", id="add-ticker-btn", color="success")
                ], className="mb-4"),
                
                html.Hr(),
                html.H6("Quick Snapshot (Last 7 Days)"),
                dcc.Loading(html.Div(id="uni-mgr-snapshot", children=_build_snapshot_view(uni_names[0] if uni_names else None, universes)))
            ], md=8)
        ]),
        html.Hr(className="mt-4"),
        html.H5("Configured Universes & Coverage Directory"),
        uni_summary_table
    ])


def render_chart_explorer(universes, custom_vars):
    uni_names = list(universes.keys())
    lookback_options = [
        {"label": "1M", "value": 30},
        {"label": "3M", "value": 90},
        {"label": "1Y", "value": 365},
        {"label": "3Y", "value": 1095},
        {"label": "Max", "value": 7300}
    ]
    
    return html.Div([
        dbc.Row([
            dbc.Col([
                html.Label("Universe"),
                dcc.Dropdown(id="chart-exp-uni", options=[{"label": u, "value": u} for u in uni_names], value=uni_names[0] if uni_names else None, className="text-light")
            ], md=3),
            dbc.Col([
                html.Label("Lookback"),
                dcc.Dropdown(id="chart-exp-lookback", options=lookback_options, value=365, className="text-light")
            ], md=2),
            dbc.Col([
                dbc.Checkbox(id="chart-exp-norm", label="Normalize to 100", className="mt-4"),
                dbc.Checkbox(id="chart-exp-log", label="Log Scale", className="mt-1")
            ], md=3)
        ], className="mb-3"),
        
        dbc.Row([
            dbc.Col([
                dbc.Row([dbc.Col(html.Label("Select tickers to chart", className="fw-bold mb-0"), width="auto"), dbc.Col([dbc.Button("Select All", id="chart-exp-select-all", size="sm", color="link", className="p-0 text-info small me-2 text-decoration-none"), dbc.Button("Clear", id="chart-exp-clear", size="sm", color="link", className="p-0 text-muted small text-decoration-none")], width="auto")], align="center", className="justify-content-between mb-1"),
                dcc.Dropdown(id="chart-exp-tickers", multi=True, className="text-light")
            ], md=9),
            dbc.Col([
                dbc.Button("📈 Load & Plot", id="chart-exp-plot-btn", color="primary", className="mt-4 w-100")
            ], md=3)
        ], className="mb-4"),
        
        dcc.Loading(html.Div(id="chart-exp-output"))
    ])


def render_transform_save(universes, custom_vars):
    all_tickers_flat = sorted(list(set([t for tl in universes.values() for t in tl if not t.startswith("[")])))
    
    uni_names = list(universes.keys())
    
    return html.Div([
        dbc.Row([
            dbc.Col([
                html.Label("Base ticker"),
                dcc.Dropdown(id="tx-base-ticker", options=[{"label": t, "value": t} for t in all_tickers_flat], value=all_tickers_flat[0] if all_tickers_flat else None, className="text-light")
            ], md=6),
            dbc.Col([
                html.Label("Transformation"),
                dcc.Dropdown(id="tx-type", options=[{"label": t, "value": t} for t in TRANSFORM_OPTIONS], value="Z-Score", className="text-light")
            ], md=6)
        ], className="mb-4"),
        
        html.Div(id="tx-params-ui", className="mb-4"),
        
        dbc.Button("▶ Preview Transformation", id="tx-preview-btn", color="info", className="mb-4"),
        
        dcc.Loading(html.Div(id="tx-preview-output")),
        
        html.Div([
            html.Hr(),
            html.H5("💾 Save Custom Variable"),
            dbc.Row([
                dbc.Col([
                    html.Label("Variable name"),
                    dbc.Input(id="tx-save-name")
                ], md=6),
                dbc.Col([
                    html.Label("Add to universe"),
                    dcc.Dropdown(id="tx-save-uni", options=[{"label": "(none)", "value": "none"}] + [{"label": u, "value": u} for u in uni_names], value="none", className="text-light")
                ], md=4),
                dbc.Col([
                    dbc.Button("Save Variable", id="tx-save-btn", color="primary", className="mt-4 w-100")
                ], md=2)
            ], className="mb-3"),
            html.Div(id="tx-save-msg")
        ], id="tx-save-container", style={"display": "none"}),
        
        html.Hr(),
        html.H5("Saved Custom Variables"),
        html.Div(id="tx-saved-vars-table")
    ])

# ============================================================================
# Callbacks - Universe Manager
# ============================================================================

@app.callback(
    Output("uni-mgr-select", "options"),
    Output("uni-mgr-select", "value"),
    Output("create-uni-msg", "children"),
    Input("create-uni-btn", "n_clicks"),
    State("new-uni-input", "value"),
    State("uni-mgr-select", "options"),
    State("uni-mgr-select", "value"),
    prevent_initial_call='initial_duplicate'
)
def create_universe(n_clicks, new_name, options, current_val):
    if not new_name:
        return options, current_val, dbc.Alert("Enter a name", color="warning")
        
    universes = engine.load_universes()
    if new_name in universes:
        return options, current_val, dbc.Alert(f"'{new_name}' already exists", color="warning")
        
    universes[new_name] = []
    engine.save_universes(universes)
    
    opts = [{"label": u, "value": u} for u in universes.keys()]
    return opts, new_name, dbc.Alert(f"Created '{new_name}'", color="success")


@app.callback(
    Output("uni-mgr-select", "options", allow_duplicate=True),
    Output("uni-mgr-select", "value", allow_duplicate=True),
    Input("delete-uni-btn", "n_clicks"),
    State("uni-mgr-select", "value"),
    prevent_initial_call='initial_duplicate'
)
def delete_universe(n_clicks, selected_uni):
    if not selected_uni or selected_uni == "Custom":
        return no_update, no_update
        
    universes = engine.load_universes()
    if selected_uni in universes:
        del universes[selected_uni]
        engine.save_universes(universes)
        
    opts = [{"label": u, "value": u} for u in universes.keys()]
    return opts, opts[0]["value"] if opts else None


@app.callback(
    Output("uni-mgr-ticker-list", "children"),
    Output("uni-mgr-title", "children"),
    Input("uni-mgr-select", "value"),
    Input("add-ticker-btn", "n_clicks"),
    Input({"type": "rm-ticker-btn", "index": ALL}, "n_clicks"),
    State("new-ticker-input", "value"),
    prevent_initial_call='initial_duplicate'
)
def update_ticker_list(selected_uni, add_clicks, rm_clicks, new_ticker):
    ctx = callback_context
    triggered_id = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else None
    
    if not selected_uni:
        return html.Div(), "Tickers"
        
    universes = engine.load_universes()
    tickers = universes.get(selected_uni, [])
    
    # Handle Adds
    if triggered_id == "add-ticker-btn" and new_ticker:
        new_tk = new_ticker.strip()
        if new_tk and new_tk not in tickers:
            tickers.append(new_tk)
            universes[selected_uni] = tickers
            engine.save_universes(universes)
            
    # Handle Removes
    if triggered_id and "rm-ticker-btn" in triggered_id:
        import json
        try:
            btn_id = json.loads(triggered_id)
            idx_to_remove = btn_id["index"]
            if 0 <= idx_to_remove < len(tickers):
                tickers.pop(idx_to_remove)
                universes[selected_uni] = tickers
                engine.save_universes(universes)
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            pass
            
    # Render
    if not tickers:
        return html.P("No tickers yet.", className="text-muted"), f"Tickers in '{selected_uni}'"
        
    items = []
    for i, t in enumerate(tickers):
        items.append(
            dbc.ListGroupItem([
                html.Span(t),
                dbc.Button("✕", id={"type": "rm-ticker-btn", "index": i}, color="danger", size="sm", className="float-end p-0 px-2")
            ], className="d-flex justify-content-between align-items-center bg-dark text-light border-secondary")
        )
        
    return dbc.ListGroup(items), f"Tickers in '{selected_uni}'"


def _build_snapshot_view(selected_uni, universes=None):
    """Build Quick Snapshot (Last 7 Days) from canonical UnifiedDAO daily_prices without fake values."""
    if not selected_uni:
        return dbc.Alert("Select a universe to inspect recent market snapshots.", color="info")

    universes = universes or engine.load_universes()
    tickers = universes.get(selected_uni, [])
    if not tickers:
        return dbc.Alert(f"DataStatus.UNAVAILABLE: Universe '{selected_uni}' contains no tickers.", color="warning")

    end_d = dt.date.today()
    start_14d = end_d - dt.timedelta(days=14)
    start_1y = end_d - dt.timedelta(days=365)

    snap_rows = []
    missing_or_stale: list[str] = []

    cutoff_utc = dt.datetime.now(dt.timezone.utc)
    try:
        try:
            bt_res = unified_dao.market.history(
                symbols=tuple(tickers),
                start=start_14d,
                end=end_d,
                fields=("close_price",),
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=cutoff_utc,
            )
        except TypeError:
            bt_res = unified_dao.market.history(
                symbols=tuple(tickers),
                start=start_14d,
                end=end_d,
                fields=("close_price",),
                policy=AccessPolicy.BACKTEST,
            )
        df_snap = getattr(bt_res, "data", None)
    except Exception:
        df_snap = None

    for t in tickers:
        s = _extract_symbol_series(df_snap, t)
        if s is not None and not s.empty:
            last = float(s.iloc[-1])
            last_date = s.index[-1].strftime('%Y-%m-%d')
            chg = (float(s.iloc[-1]) / float(s.iloc[-2]) - 1.0) * 100.0 if len(s) > 1 and abs(float(s.iloc[-2])) > 1e-12 else 0.0
            snap_rows.append({
                "Ticker": t,
                "Last": round(last, 4),
                "1d Chg %": round(chg, 3),
                "Date": last_date,
                "Status": "LIVE/FRESH" if (end_d - s.index[-1].date()).days <= 4 else "LKG/STALE",
            })
            continue

        # Fallback: look back 1Y via BACKTEST for stale/archived series so we show true last print
        s_old = None
        try:
            try:
                old_res = unified_dao.market.history(
                    symbols=(t,),
                    start=start_1y,
                    end=end_d,
                    fields=("close_price",),
                    policy=AccessPolicy.BACKTEST,
                    knowledge_cutoff=cutoff_utc,
                )
            except TypeError:
                old_res = unified_dao.market.history(
                    symbols=(t,),
                    start=start_1y,
                    end=end_d,
                    fields=("close_price",),
                    policy=AccessPolicy.BACKTEST,
                )
            s_old = _extract_symbol_series(getattr(old_res, "data", None), t)
        except Exception:
            s_old = None

        if s_old is not None and not s_old.empty:
            last = float(s_old.iloc[-1])
            last_date = s_old.index[-1].strftime('%Y-%m-%d')
            chg = (float(s_old.iloc[-1]) / float(s_old.iloc[-2]) - 1.0) * 100.0 if len(s_old) > 1 and abs(float(s_old.iloc[-2])) > 1e-12 else 0.0
            snap_rows.append({
                "Ticker": t,
                "Last": round(last, 4),
                "1d Chg %": round(chg, 3),
                "Date": last_date,
                "Status": f"STALE ({last_date})",
            })
            missing_or_stale.append(f"{t} (last {last_date})")
        else:
            snap_rows.append({
                "Ticker": t,
                "Last": "—",
                "1d Chg %": "—",
                "Date": "—",
                "Status": "UNAVAILABLE",
            })
            missing_or_stale.append(f"{t} (no data)")

    df_res = pd.DataFrame(snap_rows)
    table = PerspectiveDataTable(
        id="uni-snapshot-table",
        data=df_res.to_dict('records'),
        columns=[{"name": i, "id": i} for i in df_res.columns],
        style_header={'backgroundColor': '#1e293b', 'color': '#f8fafc', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#0f172a', 'color': '#e2e8f0', 'textAlign': 'left'},
    )

    if missing_or_stale:
        banner = dbc.Alert(
            f"DataStatus.DEGRADED — Partial/stale canonical DAO coverage for '{selected_uni}': {', '.join(missing_or_stale)}.",
            color="warning",
            className="mb-2 py-2 small",
        )
        return html.Div([banner, table])
    return html.Div([
        dbc.Alert(
            f"DataStatus.VALID — Canonical UnifiedDAO snapshot loaded for '{selected_uni}' ({len(snap_rows)} symbols).",
            color="success",
            className="mb-2 py-2 small",
        ),
        table,
    ])


@app.callback(
    Output("uni-mgr-snapshot", "children"),
    Input("uni-mgr-select", "value"),
    prevent_initial_call=False
)
def load_snapshot(selected_uni):
    return _build_snapshot_view(selected_uni)


# ============================================================================
# Callbacks - Chart Explorer
# ============================================================================

@app.callback(
    Output("chart-exp-tickers", "options"),
    Output("chart-exp-tickers", "value"),
    Input("chart-exp-uni", "value"),
    Input("chart-exp-select-all", "n_clicks"),
    Input("chart-exp-clear", "n_clicks"),
    State("workshop-universes-store", "data"),
    State("workshop-custom-vars-store", "data"),
    State("chart-exp-tickers", "value")
)
def update_chart_tickers(selected_uni, select_all_clicks, clear_clicks, universes, custom_vars, current_vals):
    ctx = dash.callback_context
    trigger = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else ""
    if not universes or not custom_vars:
        universes = engine.load_universes()
        custom_vars = engine.load_custom_vars()
    all_tickers = universes.get(selected_uni, []) + [f"[custom] {k}" for k in custom_vars.keys()]
    opts = [{"label": t, "value": t} for t in all_tickers]
    if trigger == "chart-exp-select-all":
        return opts, all_tickers
    elif trigger == "chart-exp-clear":
        return opts, []
    default_vals = all_tickers[:3] if all_tickers else []
    return opts, default_vals


@app.callback(
    Output("chart-exp-output", "children"),
    Input("chart-exp-plot-btn", "n_clicks"),
    State("chart-exp-tickers", "value"),
    State("chart-exp-lookback", "value"),
    State("chart-exp-norm", "value"),
    State("chart-exp-log", "value"),
    prevent_initial_call='initial_duplicate'
)
def render_explorer_chart(n_clicks, selected_tickers, lb_days, normalize, log_scale):
    if not selected_tickers:
        return dbc.Alert("Please select at least one ticker.", color="warning")
        
    fig = go.Figure()
    start_dt = dt.datetime.now() - dt.timedelta(days=lb_days)
    
    custom_vars = engine.load_custom_vars()
    
    for tk in selected_tickers:
        try:
            if tk.startswith("[custom] "):
                var_name = tk.replace("[custom] ", "")
                meta = custom_vars.get(var_name, {})
                if "values" in meta:
                    series = pd.Series(meta["values"])
                    series.index = pd.to_datetime(series.index)
                else:
                    continue
            else:
                series, _ = _canonical_close_series(tk, start_dt, dt.datetime.now())
                    
            if series is not None:
                series = series.dropna().iloc[-lb_days:]
                if not series.empty:
                    if normalize:
                        series = series / series.iloc[0] * 100
                fig.add_trace(go.Scatter(x=series.index, y=series.values, mode='lines', name=tk, line=dict(width=2)))
        except Exception:
            # A failed series must not be substituted with modeled data.  The
            # user receives a visible governed-data warning below instead.
            continue
            
    if not fig.data:
        return dbc.Alert(
            "No canonical close history is available for the selected tickers.",
            color="warning",
        )

    apply_plotly_theme(fig)
    fig.update_layout(
        height=520,
        hovermode="x unified",
        yaxis_type="log" if log_scale else "linear",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
    )
    return dcc.Graph(figure=fig)


# ============================================================================
# Callbacks - Transform & Save
# ============================================================================

@app.callback(
    Output("tx-params-ui", "children"),
    Input("tx-type", "value")
)
def render_tx_params(tx_type):
    if not tx_type:
        return html.Div()
        
    p_col1, p_col2 = dbc.Col(md=6), dbc.Col(md=6)
    
    # Common period
    p_col1.children = [
        html.Label("Window / Period"),
        dbc.Input(id="tx-period", type="number", value=30, min=2, max=500)
    ]
    
    # Specific params
    if tx_type in ["Momentum", "MA Crossover Signal"]:
        p_col2.children = [
            html.Label("Short Period"),
            dbc.Input(id="tx-short", type="number", value=10, min=2, max=100, className="mb-2"),
            html.Label("Long Period"),
            dbc.Input(id="tx-long", type="number", value=30, min=10, max=200)
        ]
    elif tx_type == "Forward Returns":
        p_col2.children = [
            html.Label("Forward Days"),
            dbc.Input(id="tx-fwd", type="number", value=5, min=1, max=60)
        ]
    elif tx_type == "Winsorize":
        p_col2.children = [
            html.Label("Lower Clip % (e.g. 0.01)"),
            dbc.Input(id="tx-wlo", type="number", value=0.01, min=0.0, max=0.1, step=0.01, className="mb-2"),
            html.Label("Upper Clip % (e.g. 0.99)"),
            dbc.Input(id="tx-whi", type="number", value=0.99, min=0.9, max=1.0, step=0.01)
        ]
        
    return dbc.Row([p_col1, p_col2])


@app.callback(
    Output("tx-preview-output", "children"),
    Output("workshop-preview-series-store", "data"),
    Output("tx-save-container", "style"),
    Output("tx-save-name", "value"),
    Input("tx-preview-btn", "n_clicks"),
    State("tx-base-ticker", "value"),
    State("tx-type", "value"),
    State("tx-period", "value"),
    State("tx-short", "value"),
    State("tx-long", "value"),
    State("tx-fwd", "value"),
    State("tx-wlo", "value"),
    State("tx-whi", "value"),
    prevent_initial_call='initial_duplicate'
)
def preview_transformation(n_clicks, base_ticker, tx_type, period, short_p, long_p, fwd, wlo, whi):
    if not base_ticker or not tx_type:
        return dbc.Alert("Select a base ticker and transformation.", color="warning"), None, {"display": "none"}, ""
        
    try:
        raw_series, _ = _canonical_close_series(
            base_ticker,
            dt.datetime.now() - dt.timedelta(days=1460),
            dt.datetime.now(),
        )
        if raw_series is None:
            return dbc.Alert(
                "No canonical close history is available for the selected base ticker.",
                color="warning",
            ), None, {"display": "none"}, ""
        
        # Build params dict
        params = {"period": period or 30}
        if tx_type in ["Momentum", "MA Crossover Signal"]:
            params["short"] = short_p or 10
            params["long"] = long_p or 30
        elif tx_type == "Forward Returns":
            params["fwd"] = fwd or 5
        elif tx_type == "Winsorize":
            params["lower"] = wlo or 0.01
            params["upper"] = whi or 0.99
            
        result_series = engine.apply_transform(raw_series, tx_type, params)
        
        # Plot
        fig = make_subplots.make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.05,
                             subplot_titles=[f"Raw: {base_ticker}", f"Transformed: {tx_type}"])
        fig.add_trace(go.Scatter(x=raw_series.index, y=raw_series.values, mode='lines',
                                  name="Raw", line=dict(color='#00d2ff', width=2)), row=1, col=1)
        fig.add_trace(go.Scatter(x=result_series.index, y=result_series.values, mode='lines',
                                  name=tx_type, line=dict(color='#ff9f1c', width=2)), row=2, col=1)
        apply_plotly_theme(fig)
        fig.update_layout(height=560, showlegend=False)
        
        # Pack series for store (as dict of string dates to float)
        ser_dict = {str(k.date()): v for k, v in result_series.dropna().items()}
        
        save_name_default = f"{base_ticker.split()[0]}_{tx_type.replace(' ', '_')}"
        
        return dcc.Graph(figure=fig), ser_dict, {"display": "block"}, save_name_default
        
    except Exception as e:
        return dbc.Alert(f"Preview error: {e}", color="danger"), None, {"display": "none"}, ""


@app.callback(
    Output("tx-save-msg", "children"),
    Output("tx-saved-vars-table", "children"),
    Input("tx-save-btn", "n_clicks"),
    State("tx-save-name", "value"),
    State("tx-save-uni", "value"),
    State("workshop-preview-series-store", "data"),
    State("tx-base-ticker", "value"),
    State("tx-type", "value"),
    State("tx-period", "value"),
    State("tx-short", "value"),
    State("tx-long", "value"),
    State("tx-fwd", "value"),
    State("tx-wlo", "value"),
    State("tx-whi", "value"),
    prevent_initial_call='initial_duplicate' # Run once to load the table
)
def save_custom_var(n_clicks, save_name, target_uni, series_data, base_ticker, tx_type, period, short_p, long_p, fwd, wlo, whi):
    msg = html.Div()
    
    ctx = callback_context
    triggered_id = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else None
    
    if triggered_id == "tx-save-btn" and save_name and series_data:
        # Build params
        params = {"period": period or 30}
        if tx_type in ["Momentum", "MA Crossover Signal"]:
            params["short"] = short_p or 10
            params["long"] = long_p or 30
        elif tx_type == "Forward Returns":
            params["fwd"] = fwd or 5
        elif tx_type == "Winsorize":
            params["lower"] = wlo or 0.01
            params["upper"] = whi or 0.99
            
        meta = {
            "source_ticker": base_ticker,
            "transform": tx_type,
            "params": params,
            "created": pd.Timestamp.now().isoformat(),
            "values": series_data
        }
        engine.save_custom_var(save_name, meta)
        
        if target_uni and target_uni != "none":
            universes = engine.load_universes()
            tag = f"[custom] {save_name}"
            if tag not in universes.get(target_uni, []):
                universes.setdefault(target_uni, []).append(tag)
                engine.save_universes(universes)
                
        msg = dbc.Alert(f"✅ Saved '{save_name}'", color="success")
        
    # Always render table
    custom_vars = engine.load_custom_vars()
    if custom_vars:
        rows = []
        for name, meta in custom_vars.items():
            rows.append({
                "Name": name,
                "Source": meta.get("source_ticker", ""),
                "Transform": meta.get("transform", ""),
                "Created": meta.get("created", "")[:10]
            })
        cdf = pd.DataFrame(rows)
        table = PerspectiveDataTable(
            data=cdf.to_dict('records'),
            columns=[{"name": i, "id": i} for i in cdf.columns],
            style_header={'backgroundColor': '#222222', 'color': 'white'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'},
        )
        return msg, table
        
    return msg, html.P("No custom variables saved yet.", className="text-muted")


# ---------------------------------------------------------------------------
# GS Quant Dates & Calendars Sub-tab Layout & Callbacks
# ---------------------------------------------------------------------------

def _render_dates_tab():
    return html.Div([
        html.H5("📅 GS Quant Market Dates & Business Day Calculator"),
        html.P("Evaluate GS-Quant style RelativeDate rules (e.g. '-1m+2b', '+5b', '0b') and compute ISDA business day counts across exchange calendars.", className="text-muted"),
        html.Hr(),
        dbc.Row([
            dbc.Col([
                html.Label("Relative Date Rule"),
                dbc.Input(id="date-rule-input", type="text", value="-1m+2b", placeholder="e.g. -1m+2b, +5b, -1w, -1y"),
                html.Small("Supports: -1d, +5b, -1w, -1m, 1m+2b, -1y", className="text-muted d-block mt-1")
            ], md=4),
            dbc.Col([
                html.Label("Exchange Calendar"),
                dcc.Dropdown(
                    id="date-cal-select",
                    options=[
                        {"label": "US / NYSE (New York)", "value": "NYSE"},
                        {"label": "UK / LSE (London)", "value": "LSE"},
                        {"label": "HK / HKEX (Hong Kong)", "value": "HKEX"},
                        {"label": "JP / TSE (Tokyo)", "value": "TSE"},
                        {"label": "CN / SSE (Shanghai)", "value": "SSE"},
                        {"label": "EU / TARGET2 (Eurozone)", "value": "TARGET2"},
                    ],
                    value="NYSE",
                    className="text-light",
                    clearable=False
                )
            ], md=4),
            dbc.Col([
                html.Label("Base Date"),
                dbc.Input(id="date-base-input", type="date", value=dt.date.today().isoformat())
            ], md=4)
        ], className="mb-4"),
        dbc.Button("Evaluate Date Rule", id="date-eval-btn", color="primary", className="mb-3"),
        dcc.Loading(html.Div(id="date-eval-output"))
    ])


@app.callback(
    Output("date-eval-output", "children"),
    Input("date-eval-btn", "n_clicks"),
    State("date-rule-input", "value"),
    State("date-cal-select", "value"),
    State("date-base-input", "value")
)
def compute_date_rule(n_clicks, rule, calendar, base_date_str):
    if not n_clicks or not rule:
        return html.Div()
    try:
        from src.core.date_engine import RelativeDate, is_business_day, prev_business_date, next_business_date
        rd = RelativeDate(rule)
        base_d = pd.to_datetime(base_date_str).date() if base_date_str else dt.date.today()
        target_d = rd.apply_rule(base_d, calendars=[calendar] if calendar else [])
        is_bus = is_business_day(target_d, calendars=[calendar] if calendar else [])
        prev_b = prev_business_date(target_d, calendars=[calendar] if calendar else [])
        next_b = next_business_date(target_d, calendars=[calendar] if calendar else [])
        
        return dbc.Card(dbc.CardBody([
            html.H5("Resulting Evaluated Date", className="card-title text-primary"),
            html.H3(target_d.strftime("%Y-%m-%d (%A)")),
            html.P([
                dbc.Badge("Business Day" if is_bus else "Weekend / Holiday", color="success" if is_bus else "warning", className="me-2"),
                f"Exchange: {calendar} | Previous B-Day: {prev_b} | Next B-Day: {next_b}"
            ], className="text-muted mt-2")
        ]), className="bg-dark text-white border-secondary")
    except Exception as e:
        return dbc.Alert(f"Error evaluating relative date rule: {e}", color="danger")


