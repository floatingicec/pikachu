import dash
from dash import html, dcc, dash_table, callback_context
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd
from datetime import date

from src.dash_app.app import app
from src.dashboard.curve_browser_tab import (
    _load_curve_keys, _load_curve_dates, _load_curve_snapshot, _tenor_sort_key, _tenor_to_years
)
from src.dashboard.curve_cache_manager import load_registry

layout = html.Div([
    html.H3("📈 Curve Hub (Data Hub)"),
    html.P("Browse interest rate curve snapshots from Pricer V5 data and Bloomberg YCSW tickers", className="text-muted"),
    html.Hr(),
    
    dbc.Row([
        dbc.Col([
            html.Label("Region"),
            dcc.Dropdown(id="curve-region", className="text-dark")
        ], md=2),
        dbc.Col([
            html.Label("Currency"),
            dcc.Dropdown(id="curve-currency", className="text-dark")
        ], md=2),
        dbc.Col([
            html.Label("Curve Type"),
            dcc.Dropdown(id="curve-type", multi=True, className="text-dark")
        ], md=3),
        dbc.Col([
            html.Label("Search"),
            dbc.Input(id="curve-search", placeholder="e.g. USOSFR...", type="text")
        ], md=3),
        dbc.Col([
            dbc.Checkbox(id="curve-live-only", label="BBG Only", value=False, className="mt-4")
        ], md=2)
    ], className="mb-4"),
    
    html.Div(id="curve-hub-filters-status", className="text-muted mb-3"),
    
    dbc.Row([
        dbc.Col([
            html.Label("Select Curve"),
            dcc.Dropdown(id="curve-select", className="text-dark")
        ], md=8),
        dbc.Col([
            html.Label("As of Date"),
            dcc.Dropdown(id="curve-date", className="text-dark")
        ], md=4)
    ], className="mb-4"),
    
    html.Div(id="curve-content")
])

@app.callback(
    [Output("curve-region", "options"), Output("curve-region", "value"),
     Output("curve-currency", "options"), Output("curve-currency", "value"),
     Output("curve-type", "options")],
    Input("curve-hub-filters-status", "id") # Trigger on load
)
def populate_filter_dropdowns(_):
    curves = _load_curve_keys() # [(ck, ccy, ctype, bbg, snaps), ...]
    if not curves: return [], None, [], None, []
    
    registry = load_registry().get("curves", {})
    records = []
    for ck, ccy, ctype, bbg, snaps in curves:
        entry = registry.get(ck, {})
        records.append({
            "curve_key": ck, "currency": ccy, "curve_type": ctype, "bbg_ticker": bbg, "snapshots": snaps,
            "region": entry.get("region", "Other"), "name": entry.get("name", ck),
        })
        
    regions = ["All"] + sorted(list({r["region"] for r in records}))
    currencies = ["All"] + sorted(list({r["currency"] for r in records if r["currency"]}))
    types = sorted(list({r["curve_type"] for r in records if r["curve_type"]}))
    
    return [{"label": r, "value": r} for r in regions], "All", [{"label": c, "value": c} for c in currencies], "All", [{"label": t, "value": t} for t in types]

@app.callback(
    [Output("curve-select", "options"), Output("curve-select", "value"), Output("curve-hub-filters-status", "children")],
    [Input("curve-region", "value"), Input("curve-currency", "value"), Input("curve-type", "value"), Input("curve-search", "value"), Input("curve-live-only", "value")]
)
def filter_curves(region, currency, types, search, live_only):
    curves = _load_curve_keys()
    if not curves: return [], None, "No curves found."
    
    registry = load_registry().get("curves", {})
    records = []
    for ck, ccy, ctype, bbg, snaps in curves:
        entry = registry.get(ck, {})
        records.append({
            "curve_key": ck, "currency": ccy, "curve_type": ctype, "bbg_ticker": bbg, "snapshots": snaps,
            "region": entry.get("region", "Other"), "name": entry.get("name", ck),
        })
        
    res = records
    if region and region != "All": res = [r for r in res if r["region"] == region]
    if currency and currency != "All": res = [r for r in res if r["currency"] == currency]
    if types: res = [r for r in res if r["curve_type"] in types]
    if search:
        s = search.lower()
        res = [r for r in res if s in r.get("name", "").lower() or s in (r.get("bbg_ticker") or "").lower() or s in r.get("curve_key", "").lower()]
    if live_only:
        res = [r for r in res if r.get("bbg_ticker")]
        
    options = []
    for r in res:
        label = f"{r['curve_key']} ({r['currency']} {r['curve_type']})"
        if r.get("bbg_ticker"): label += f" [{r['bbg_ticker']}]"
        label += f" — {r['snapshots']} snapshots"
        options.append({"label": label, "value": r['curve_key']})
        
    default_val = options[0]["value"] if options else None
    return options, default_val, f"Showing {len(res)} of {len(records)} curves"

@app.callback(
    [Output("curve-date", "options"), Output("curve-date", "value")],
    Input("curve-select", "value")
)
def update_dates(curve_key):
    if not curve_key: return [], None
    dates = _load_curve_dates(curve_key)
    options = [{"label": d.isoformat(), "value": d.isoformat()} for d in dates]
    return options, options[0]["value"] if options else None

@app.callback(
    Output("curve-content", "children"),
    [Input("curve-select", "value"), Input("curve-date", "value")]
)
def render_curve_snapshot(curve_key, date_str):
    if not curve_key or not date_str: return html.Div()
    
    dt = date.fromisoformat(date_str)
    snap = _load_curve_snapshot(curve_key, dt)
    if not snap: return dbc.Alert("No data for this combination.", color="warning")
    
    meta_row = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Source", className="card-subtitle"), html.H4(snap.get('source', '-'))]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Currency", className="card-subtitle"), html.H4(snap.get('currency', '-'))]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Curve Type", className="card-subtitle"), html.H4(snap.get('curve_type', '-'))]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("BBG Ticker", className="card-subtitle"), html.H4(snap.get('bbg_ticker', '-') or 'N/A')])))
    ], className="mb-4")
    
    tenors = snap.get('tenor_rates', {})
    if not tenors: return html.Div([meta_row, dbc.Alert("Empty tenor_rates for this snapshot.", color="info")])
    
    sorted_tenors = sorted(tenors.keys(), key=_tenor_sort_key)
    df = pd.DataFrame({'Tenor': sorted_tenors, 'Rate': [tenors[t] for t in sorted_tenors]})
    
    table = dash_table.DataTable(
        data=df.to_dict('records'), columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in df.columns
        ],
        style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'}
    )
    
    numeric_x = [_tenor_to_years(t) for t in sorted_tenors]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=numeric_x, y=df['Rate'], mode='lines+markers', name=f'{curve_key} @ {date_str}', customdata=sorted_tenors, hovertemplate="<b>%{customdata}</b><br>Rate: %{y:.4f}<extra></extra>"))
    fig.update_layout(title=f'{curve_key} — {date_str}', xaxis_title='Tenor (Years to Maturity)', yaxis_title='Rate / Discount Factor', height=450, hovermode='closest', xaxis=dict(tickvals=numeric_x, ticktext=sorted_tenors, tickangle=-45), template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
    
    return html.Div([
        meta_row,
        dbc.Row([
            dbc.Col([html.H5("Tenor Rates"), table], md=3),
            dbc.Col([html.H5("Curve Shape"), dcc.Graph(figure=fig)], md=9)
        ])
    ])
