import dash
from dash import html, dcc, dash_table
import dash_bootstrap_components as dbc
from dash.dependencies import Input, Output, State
from datetime import date
import pandas as pd

from src.dash_app.app import app
from src.dashboard.curve_cache_manager import get_monitor_data, toggle_preload, preload_curves

layout = html.Div([
    html.P("Curve Cache Monitor", className="pika-section", style={"fontSize": "1.5rem", "fontWeight": "bold", "color": "cyan", "marginTop": "20px"}),
    html.P("Monitor preloaded curve data. Toggle checkboxes to enable/disable automatic daily refresh for each curve.", className="text-muted"),
    
    dbc.Row([
        dbc.Col([
            dbc.Button("🔄 Fetch Now (Preloaded)", id="monitor-fetch-btn", color="primary")
        ], width=3)
    ], className="mb-4 mt-3"),
    html.Div(id="monitor-fetch-status"),
    dcc.Store(id="monitor-fetch-trigger"),
    dcc.Store(id="monitor-load-trigger", data=True),
    
    html.Div(id="monitor-summary", className="mb-3", style={"fontSize": "1.1rem"}),
    
    html.H4("Curve Status", className="mt-4 mb-3"),
    dash_table.DataTable(
        id="monitor-datatable",
        columns=[
            {"name": "Curve", "id": "curve_key", "editable": False},
            {"name": "CCY", "id": "currency", "editable": False},
            {"name": "Type", "id": "type", "editable": False},
            
            {"name": "Days Cached", "id": "days_cached", "editable": False},
            {"name": "Latest Snapshot", "id": "max_date_str", "editable": False},
            {"name": "Status", "id": "status", "editable": False},
        ],
        data=[],
        
        style_header={'backgroundColor': '#1A1B1E', 'color': '#C1C2C5', 'fontWeight': 'bold', 'border': '1px solid #2C2E33'}, 
        style_cell={'backgroundColor': '#25262B', 'color': '#C1C2C5', 'textAlign': 'left', 'border': '1px solid #2C2E33', 'padding': '10px'},
        style_data_conditional=[{'if': {'row_index': 'odd'}, 'backgroundColor': '#1A1B1E'}],
        page_size=20,
        filter_action="native",
        sort_action="native",
        row_selectable="multi",
        
    )
])

@app.callback(
    [Output("monitor-summary", "children"), Output("monitor-datatable", "data"), Output("monitor-datatable", "selected_row_ids")],
    [Input("monitor-load-trigger", "data"), Input("monitor-fetch-status", "children")]
)
def load_monitor_data(load_trigger, _fetch_status):
        
    df = get_monitor_data()
    if df.empty:
        return "No curves found.", html.Div()
        
    total = len(df)
    preloaded = int(df["preload"].sum())
    with_bbg = int(df["has_bbg_ticker"].sum())
    up_to_date = int(df["up_to_date"].sum())
    
    summary = dcc.Markdown(f"**{total}** curves tracked · **{preloaded}** preloaded · **{with_bbg}** have Bloomberg tickers · **{up_to_date}** up to date with today's data")
    
    display_df = df[["curve_key", "currency", "type", "preload", "days_cached", "max_date", "staleness_days", "up_to_date"]].copy()
    display_df["max_date_str"] = display_df["max_date"].apply(
        lambda d: d.isoformat() if pd.notna(d) and isinstance(d, date) else "—"
    )
    display_df["status"] = display_df.apply(
        lambda r: "✅" if r["up_to_date"] else (f"⏳ {r['staleness_days']}d stale" if r["staleness_days"] > 0 else "⬜ Never fetched"),
        axis=1
    )
    
    table_data = display_df[["curve_key", "currency", "type", "preload", "days_cached", "max_date_str", "status"]].to_dict("records")
    for row in table_data:
        row["id"] = row["curve_key"]
    
    selected_ids = display_df[display_df["preload"] == True]["curve_key"].tolist()
    return summary, table_data, selected_ids

@app.callback(
    [Output("monitor-fetch-status", "children", allow_duplicate=True),
     Output("monitor-fetch-trigger", "data")],
    Input("monitor-fetch-btn", "n_clicks"),
    prevent_initial_call=True
)
def trigger_fetch(n_clicks):
    if not n_clicks:
        return dash.no_update, dash.no_update
    msg = dbc.Alert([
        dbc.Spinner(size="sm", color="info", spinnerClassName="me-2"), 
        html.Span("Contacting Bloomberg to fetch today's curves... Please wait.")
    ], color="info")
    return msg, n_clicks

@app.callback(
    Output("monitor-fetch-status", "children"),
    Input("monitor-fetch-trigger", "data"),
    prevent_initial_call=True
)
def execute_fetch(trigger_data):
    if not trigger_data:
        return dash.no_update, dash.no_update
    fetched = preload_curves(parallel=True)
    if fetched:
        msg = dbc.Alert(f"✅ Fetched and stored {len(fetched)} curves: {', '.join(fetched)}", color="success")
    else:
        msg = dbc.Alert("All preloaded curves are already up to date.", color="secondary")
        
    return msg

@app.callback(
    Output("monitor-summary", "className"), # Dummy output
    Input("monitor-datatable", "selected_row_ids"),
    State("monitor-datatable", "data"),
    prevent_initial_call=True
)
def handle_table_edits(selected_ids, data):
    if data is None or selected_ids is None:
        return dash.no_update
        
    # Get all curve keys in the data
    all_keys = [r["curve_key"] for r in data]
    
    # Identify preloaded status
    for row in data:
        key = row["curve_key"]
        is_selected = key in selected_ids
        was_preloaded = bool(row.get("preload", False))
        
        # Only toggle if it actually changed
        if is_selected != was_preloaded:
            toggle_preload(key, is_selected)
            row["preload"] = is_selected  # update state locally to prevent re-toggling
            
    return "mb-3"
