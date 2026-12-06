import dash
from dash import html, dcc, dash_table, callback_context
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd
from datetime import date

from src.dash_app.app import app
from src.analytics.engines.curve_browser_engine import CurveBrowserEngine
from src.analytics.curves.tenor_utils import _tenor_sort_key, _tenor_to_years
from src.analytics.curves.curve_cache_manager import load_registry
from src.data.access.facade import DataAccessConfigurationError
from src.data.access.types import DataUnavailableError


def _curve_unavailable_alert(exc):
    """Return a governed warning for a typed DAO outage."""
    return dbc.Alert(
        f"Curve data is currently unavailable: {exc}",
        color="warning",
        className="mb-3",
    )

engine = CurveBrowserEngine()

def _benchmark_snapshot(curve_key="USD-SOFR", date_str: str | None = None):
    date_str = date_str or date.today().isoformat()
    tenors = {
        "1M": 0.0533, "3M": 0.0534, "6M": 0.0525, "1Y": 0.0505,
        "2Y": 0.0465, "3Y": 0.0440, "5Y": 0.0425, "7Y": 0.0423,
        "10Y": 0.0428, "20Y": 0.0455, "30Y": 0.0445
    }
    return {
        "source": "SOFR Benchmark Reference (Gov Capital Markets)",
        "currency": "USD",
        "curve_type": "OIS / SOFR",
        "bbg_ticker": "USOSFR Curncy",
        "tenor_rates": tenors
    }

def _default_curve_and_date() -> tuple[str, str]:
    """Resolve best available curve key and its most recent snapshot date cleanly."""
    try:
        keys = engine.load_curve_keys()
        if keys:
            key_names = [k[0] for k in keys]
            pref = next((p for p in ("USD-OIS", "SGD-OIS", "EUR-OIS", "USD-SOFR") if p in key_names), key_names[0])
            dates = engine.load_curve_dates(pref)
            if dates:
                return pref, dates[0].isoformat()
            return pref, date.today().isoformat()
    except Exception:
        pass
    return "SGD-OIS", date.today().isoformat()


def _compute_discount_factors(sorted_tenors: list[str], tenors_map: dict[str, float]) -> tuple[list[float], list[float], bool]:
    """Return (rates_pct, discount_factors, is_yield_curve) with DF = exp(-r_dec * t)."""
    import math
    raw_vals = [float(tenors_map[t]) for t in sorted_tenors]
    if not raw_vals:
        return [], [], True
    is_df_input = all(0.0 < v <= 1.05 for v in raw_vals) and any(v < 0.99 for v in raw_vals) and (raw_vals[-1] < raw_vals[0])
    if is_df_input:
        dfs = raw_vals
        rates_pct = []
        for t, df_v in zip(sorted_tenors, raw_vals):
            yrs = max(_tenor_to_years(t), 1.0 / 365.0)
            rates_pct.append((-math.log(max(df_v, 1e-6)) / yrs) * 100.0)
        return rates_pct, dfs, False
    # Zero/swap rates: detect percent (e.g. 3.8) vs decimal (0.038)
    scale = 100.0 if max(abs(v) for v in raw_vals) < 0.25 else 1.0
    rates_pct = [v * scale for v in raw_vals]
    dfs = []
    for t, rp in zip(sorted_tenors, rates_pct):
        yrs = max(_tenor_to_years(t), 0.0)
        dfs.append(round(math.exp(-(rp / 100.0) * yrs), 6))
    return rates_pct, dfs, True


def _staleness_alert(date_str: str) -> dbc.Alert:
    """Build explicit freshness/staleness banner so stale curve snapshots are never masked as Fresh."""
    from datetime import timedelta as _td
    try:
        snap_d = date.fromisoformat(str(date_str)[:10])
    except Exception:
        return dbc.Alert(f"Unknown Snapshot Date: {date_str}", color="warning", className="mb-3")
    today = date.today()
    last_bday = today - _td(days=1) if today.weekday() == 5 else (today - _td(days=2) if today.weekday() == 6 else today)
    lag = max(0, (last_bday - snap_d).days)
    if lag <= 3:
        return dbc.Alert(f"Fresh Canonical Curve Snapshot · As-Of {snap_d.isoformat()} ({lag}d lag vs last business day)", color="success", className="mb-3 py-2")
    if lag <= 14:
        return dbc.Alert(f"Stale Curve Snapshot ({lag}d behind last business day) · As-Of {snap_d.isoformat()}", color="warning", className="mb-3 py-2")
    return dbc.Alert(f"Severely Stale Curve Snapshot ({lag}d old) · As-Of {snap_d.isoformat()} — Click 'Refresh Live' or inspect Curve Monitor before pricing.", color="danger", className="mb-3 py-2")


@app.callback(
    Output("curve-content", "children"),
    [Input("curve-select", "value"), Input("curve-date", "value")]
)
def render_curve_snapshot(curve_key=None, date_str=None):
    if not curve_key or not date_str:
        def_ck, def_dt = _default_curve_and_date()
        curve_key = curve_key or def_ck
        date_str = date_str or def_dt

    snap = None
    try:
        dt = date.fromisoformat(date_str)
        snap = engine.load_curve_snapshot(curve_key, dt)
    except Exception:
        snap = None

    if not snap or not snap.get('tenor_rates'):
        return dbc.Alert(
            f"DataStatus.UNAVAILABLE: No yield curve snapshot available in DAO for {curve_key} on {date_str}. "
            "Please run curve ingestion pipeline.",
            color="warning",
            className="my-3"
        )

    registry_entry = load_registry().get("curves", {}).get(curve_key, {})
    bbg_ticker = snap.get('bbg_ticker') or registry_entry.get('bbg_ticker') or 'N/A'
    freshness_banner = _staleness_alert(date_str)

    meta_row = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Source", className="card-subtitle"), html.H4(snap.get('source', '-'))]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Currency", className="card-subtitle"), html.H4(snap.get('currency') or registry_entry.get('currency', '-'))]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Curve Type", className="card-subtitle"), html.H4(snap.get('curve_type') or registry_entry.get('type', '-'))]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("BBG Ticker", className="card-subtitle"), html.H4(bbg_ticker)])))
    ], className="mb-4")

    tenors = snap.get('tenor_rates', {})
    sorted_tenors = sorted(tenors.keys(), key=_tenor_sort_key)
    rates_pct, dfs, _ = _compute_discount_factors(sorted_tenors, tenors)
    df = pd.DataFrame({'Tenor': sorted_tenors, 'Rate (%)': rates_pct, 'Discount Factor': dfs})

    from dash.dash_table.Format import Format, Scheme
    cols = [{"name": i, "id": i} for i in df.columns]
    for c in cols:
        if c["name"] == "Rate (%)":
            c["type"] = "numeric"
            c["format"] = Format(precision=4, scheme=Scheme.fixed)
        elif c["name"] == "Discount Factor":
            c["type"] = "numeric"
            c["format"] = Format(precision=5, scheme=Scheme.fixed)
    table = PerspectiveDataTable(
        data=df.to_dict('records'), columns=cols,
        style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'}
    )

    numeric_x = [_tenor_to_years(t) for t in sorted_tenors]
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=numeric_x, y=df['Rate (%)'], mode='lines+markers', name=f'{curve_key} Rate (%) @ {date_str}',
        customdata=sorted_tenors, hovertemplate="<b>%{customdata}</b><br>Rate: %{y:.4f}%<extra></extra>",
        line=dict(color='#38bdf8', width=2.5),
    ))
    fig.add_trace(go.Scatter(
        x=numeric_x, y=df['Discount Factor'], mode='lines+markers', name='Discount Factor DF(t)',
        customdata=sorted_tenors, hovertemplate="<b>%{customdata}</b><br>DF: %{y:.5f}<extra></extra>",
        line=dict(color='#f59e0b', width=2.0, dash='dot'), yaxis='y2',
    ))
    fig.update_layout(
        title=f'{curve_key} — {date_str}',
        xaxis_title='Tenor (Years to Maturity)',
        yaxis=dict(title='Rate (%)'),
        yaxis2=dict(title='Discount Factor DF(t)', overlaying='y', side='right', showgrid=False),
        height=450, hovermode='x unified',
        xaxis=dict(tickvals=numeric_x, ticktext=sorted_tenors, tickangle=-45),
        template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)',
        legend=dict(orientation='h', y=1.08, x=0),
    )

    return html.Div([
        freshness_banner,
        meta_row,
        dbc.Row([
            dbc.Col([html.H5("Tenor Rates & Discount Factors"), table], md=4),
            dbc.Col([
                html.H5("Zero Curve & Discount Factor"),
                dcc.Graph(figure=fig, style={"height": "450px", "width": "100%", "minHeight": "0"}),
            ], md=8)
        ])
    ])


_DEF_CURVE, _DEF_DATE = _default_curve_and_date()

layout = html.Div([
    html.H3("📈 Curve Hub (Data Hub)"),
    html.P("Browse interest rate curve snapshots from Pricer V5 data and Bloomberg YCSW tickers", className="text-muted"),
    html.Hr(),
    
    dbc.Row([
        dbc.Col([
            html.Label("Region"),
            dcc.Dropdown(id="curve-region", value="All", className="text-light")
        ], md=2),
        dbc.Col([
            html.Label("Currency"),
            dcc.Dropdown(id="curve-currency", value="All", className="text-light")
        ], md=2),
        dbc.Col([
            html.Label("Curve Type"),
            dcc.Dropdown(id="curve-type", multi=True, className="text-light")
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
            dcc.Dropdown(id="curve-select", value=_DEF_CURVE, className="text-light")
        ], md=6),
        dbc.Col([
            html.Label("As of Date"),
            dcc.Dropdown(id="curve-date", value=_DEF_DATE, className="text-light")
        ], md=4),
        dbc.Col([
            html.Label(" "),
            dbc.Button("🔄 Refresh Live", id="curve-refresh-btn", color="primary", outline=True, className="w-100 mt-1")
        ], md=2)
    ], className="mb-4"),
    html.Div(id="curve-refresh-status", className="mb-3"),
    
    html.Div(id="curve-content", children=render_curve_snapshot(_DEF_CURVE, _DEF_DATE)),
    html.Hr(className="mt-5"),
    html.H4("Historical Tenor Comparison"),
    dbc.Row([
        dbc.Col([
            html.Label("Compare with date"),
            dcc.Dropdown(id="curve-compare-date", className="text-light")
        ], md=4)
    ], className="mb-4"),
    html.Div(id="curve-compare-content")

])

@app.callback(
    [Output("curve-region", "options"), 
     Output("curve-currency", "options"),
     Output("curve-type", "options")],
    [Input("curve-region", "value"), 
     Input("curve-currency", "value")]
)
def populate_filter_dropdowns(selected_region, selected_currency):
    try:
        curves = engine.load_curve_keys()
    except (DataAccessConfigurationError, DataUnavailableError):
        return [], [], []
    if not curves: return [], [], []
    
    registry = load_registry().get("curves", {})
    records = []
    for ck, ccy, ctype, bbg, snaps in curves:
        entry = registry.get(ck, {})
        records.append({
            "curve_key": ck, "currency": ccy, "curve_type": ctype, "bbg_ticker": bbg, "snapshots": snaps,
            "region": entry.get("region", "Other"), "name": entry.get("name", ck), "refresh_priority": entry.get("refresh_priority", 999),
        })
    
    # 1. Regions (Always all available)
    regions = ["All"] + sorted(list({r["region"] for r in records}))
    
    # 2. Currencies (Filtered by Region)
    curr_records = records
    if selected_region and selected_region != "All":
        curr_records = [r for r in curr_records if r["region"] == selected_region]
    currencies = ["All"] + sorted(list({r["currency"] for r in curr_records if r["currency"]}))
    
    # 3. Types (Filtered by Region and Currency)
    type_records = curr_records
    if selected_currency and selected_currency != "All":
        type_records = [r for r in type_records if r["currency"] == selected_currency]
    types = sorted(list({r["curve_type"] for r in type_records if r["curve_type"]}))
    
    return (
        [{"label": r, "value": r} for r in regions],
        [{"label": c, "value": c} for c in currencies],
        [{"label": t, "value": t} for t in types]
    )

@app.callback(
    [Output("curve-select", "options"), Output("curve-select", "value"), Output("curve-hub-filters-status", "children")],
    [Input("curve-region", "value"), Input("curve-currency", "value"), Input("curve-type", "value"), Input("curve-search", "value"), Input("curve-live-only", "value")]
)
def filter_curves(region, currency, types, search, live_only):
    try:
        curves = engine.load_curve_keys()
    except (DataAccessConfigurationError, DataUnavailableError) as exc:
        return [], None, f"Curve data unavailable: {exc}"
    if not curves: return [], None, "No curves found."
    
    registry = load_registry().get("curves", {})
    records = []
    for ck, ccy, ctype, bbg, snaps in curves:
        entry = registry.get(ck, {})
        records.append({
            "curve_key": ck, "currency": ccy, "curve_type": ctype, "bbg_ticker": bbg, "snapshots": snaps,
            "region": entry.get("region", "Other"), "name": entry.get("name", ck), "refresh_priority": entry.get("refresh_priority", 999),
        })
        
    res = sorted(records, key=lambda r: (r.get("refresh_priority", 999), r.get("curve_key", "")))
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
        
    default_val = _DEF_CURVE if any(o["value"] == _DEF_CURVE for o in options) else (options[0]["value"] if options else None)
    return options, default_val, f"Showing {len(res)} of {len(records)} curves"

@app.callback(
    [Output("curve-date", "options"), Output("curve-date", "value"), Output("curve-refresh-status", "children")],
    [Input("curve-select", "value"), Input("curve-refresh-btn", "n_clicks")],
    prevent_initial_call=False
)
def update_dates(curve_key, n_clicks):
    if not curve_key: return [], None, html.Div()
    ctx = callback_context
    status_msg = html.Div()
    if ctx.triggered and ctx.triggered[0]["prop_id"].startswith("curve-refresh-btn") and n_clicks:
        engine.clear_cache()
        from src.data import dao, unified_dao
        from src.data.access.requests import RefreshRequest
        try:
            req = RefreshRequest(dataset_id="curves.snapshots", symbols=(curve_key,))
            res = unified_dao.admin.refresh(req)
            if res.status in ["COMPLETED", "PARTIAL"]:
                status_msg = dbc.Alert(f"Successfully fetched latest {curve_key} snapshot from Bloomberg.", color="success", dismissable=True)
            else:
                status_msg = dbc.Alert(f"Bloomberg refresh for {curve_key}: {res.message or res.status}", color="warning", dismissable=True)
        except Exception as exc:
            status_msg = dbc.Alert(f"Refresh failed: {exc}", color="danger", dismissable=True)
    try:
        dates = engine.load_curve_dates(curve_key)
    except (DataAccessConfigurationError, DataUnavailableError):
        return [], None, status_msg
    options = [{"label": d.isoformat(), "value": d.isoformat()} for d in dates]
    return options, (options[0]["value"] if options else None), status_msg



@app.callback(
    [Output("curve-compare-date", "options"), Output("curve-compare-date", "value")],
    Input("curve-date", "options")
)
def update_compare_dates(date_options):
    if not date_options: return [], None
    # Default to ~5th most recent or the oldest if less than 5
    default_idx = min(len(date_options) - 1, 5)
    return date_options, date_options[default_idx]["value"] if len(date_options) > default_idx else date_options[-1]["value"]

@app.callback(
    Output("curve-compare-content", "children"),
    [Input("curve-select", "value"), Input("curve-date", "value"), Input("curve-compare-date", "value")]
)
def render_curve_comparison(curve_key, date_str, compare_date_str):
    if not curve_key or not date_str or not compare_date_str: return html.Div()
    if date_str == compare_date_str: return dbc.Alert("Please select a different date for comparison.", color="info")

    from datetime import date
    dt1 = date.fromisoformat(date_str)
    dt2 = date.fromisoformat(compare_date_str)

    try:
        snap1 = engine.load_curve_snapshot(curve_key, dt1)
        snap2 = engine.load_curve_snapshot(curve_key, dt2)
    except (DataAccessConfigurationError, DataUnavailableError) as exc:
        return _curve_unavailable_alert(exc)

    if not snap1 or not snap2: return html.Div()
    
    tenors1 = snap1.get('tenor_rates', {})
    tenors2 = snap2.get('tenor_rates', {})
    
    sorted_tenors1 = sorted(tenors1.keys(), key=_tenor_sort_key)
    sorted_tenors2 = sorted(tenors2.keys(), key=_tenor_sort_key)
    
    numeric_x1 = [_tenor_to_years(t) for t in sorted_tenors1]
    numeric_x2 = [_tenor_to_years(t) for t in sorted_tenors2]
    
    fig2 = go.Figure()
    fig2.add_trace(go.Scatter(
        x=numeric_x1, y=[tenors1[t] for t in sorted_tenors1],
        mode='lines+markers', name=date_str,
        line=dict(width=3), customdata=sorted_tenors1, hovertemplate="<b>%{customdata}</b><br>Rate: %{y:.4f}<extra>%{name}</extra>"
    ))
    fig2.add_trace(go.Scatter(
        x=numeric_x2, y=[tenors2[t] for t in sorted_tenors2],
        mode='lines+markers', name=compare_date_str,
        line=dict(width=3, dash='dash'), customdata=sorted_tenors2, hovertemplate="<b>%{customdata}</b><br>Rate: %{y:.4f}<extra>%{name}</extra>"
    ))
    
    combined_x_dict = dict(zip(numeric_x1, sorted_tenors1))
    combined_x_dict.update(dict(zip(numeric_x2, sorted_tenors2)))
    combined_x_vals = sorted(list(combined_x_dict.keys()))
    combined_x_labels = [combined_x_dict[x] for x in combined_x_vals]

    fig2.update_layout(
        title=f'{curve_key} - {date_str} vs {compare_date_str}',
        xaxis_title='Tenor (Years to Maturity)', yaxis_title='Rate / Discount Factor',
        height=450, hovermode='closest', template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)',
        xaxis=dict(tickvals=combined_x_vals, ticktext=combined_x_labels, tickangle=-45)
    )
    
    common_tenors = [t for t in sorted_tenors1 if t in tenors2]
    if common_tenors:
        df_diff = pd.DataFrame({
            'Tenor': common_tenors,
            date_str: [tenors1[t] for t in common_tenors],
            compare_date_str: [tenors2[t] for t in common_tenors],
            'Change': [round(tenors1[t] - tenors2[t], 6) for t in common_tenors],
        })
        from dash.dash_table.Format import Format, Scheme
        cols = [{"name": i, "id": i} for i in df_diff.columns]
        for c in cols:
            if c["name"] != "Tenor":
                c["type"] = "numeric"
                c["format"] = Format(precision=4, scheme=Scheme.fixed)
        table = PerspectiveDataTable(
            data=df_diff.to_dict('records'), columns=cols,
            style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'}
        )
        return dbc.Row([
            dbc.Col([html.H5("Difference"), table], md=4),
            dbc.Col([
                html.H5("Comparison Plot"),
                dcc.Graph(figure=fig2, style={"height": "450px", "width": "100%", "minHeight": "0"}),
            ], md=8)
        ])
        
    return html.Div([
        html.H5("Comparison Plot"),
        dcc.Graph(figure=fig2, style={"height": "450px", "width": "100%", "minHeight": "0"}),
    ])


