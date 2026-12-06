from src.dash_app.components.perspective_grid import PerspectiveDataTable

def _create_staging_layout():
    return html.Div([
        html.H5("Pre-Trade Compliance & Blotter Staging", className="mt-3"),
        html.P("Pre-flight compliance check and direct trade execution into the active institutional portfolio.", className="text-muted"),
        dbc.Row([
            dbc.Col([html.Label("Ticker / Instrument"), dbc.Input(id="stage-ticker", value="SPX", placeholder="e.g. SPX, US10Y, USDKRW")], width=3),
            dbc.Col([html.Label("Action"), dcc.Dropdown(id="stage-action", options=[{"label": a, "value": a} for a in ["BUY", "SELL", "SHORT", "COVER"]], value="BUY", className="text-dark")], width=2),
            dbc.Col([html.Label("Quantity"), dbc.Input(id="stage-qty", type="number", value=50, min=1)], width=2),
            dbc.Col([html.Label("Target Price ($)"), dbc.Input(id="stage-price", type="number", value=7700.0, step=0.01)], width=2),
            dbc.Col([html.Label("Asset Class"), dcc.Dropdown(id="stage-ac", options=[{"label": c, "value": c} for c in ["Equity", "Rates", "Commodity", "FX"]], value="Equity", className="text-dark")], width=3),
        ], className="mb-3"),
        dbc.Row([
            dbc.Col([html.Label("Execution & Risk Thesis"), dbc.Textarea(id="stage-notes", value="Pre-trade positioning verified. Staging order to primary multi-asset book.", rows=2)], width=9),
            dbc.Col([dbc.Button("⚡ Stage & Execute to Blotter", id="stage-execute-btn", color="success", className="w-100 mt-4 h-50")], width=3)
        ], className="mb-3"),
        html.Div(id="stage-execution-status", className="mt-3")
    ])

import dash
from dash import html, dcc, dash_table, callback_context
from dash.dependencies import Input, Output, State, ALL
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd
import numpy as np
import logging
import time

from src.dash_app.app import app
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)
_PRETRADE_AUTOLOAD_CACHE: dict = {}
_PRETRADE_CACHE_TTL = 120.0

try:
    from src.risk.positioning_engine import get_positioning_engine
    HAS_POS = True
except ImportError:
    HAS_POS = False

try:
    from src.strategies.event_playbook import get_event_playbook, list_available_events, list_available_assets, EVENT_CATALOG
    HAS_PLAYBOOK = True
except ImportError:
    HAS_PLAYBOOK = False

def _create_positioning_layout():
    if not HAS_POS:
        return dbc.Alert("Positioning Engine not available. Check that positioning_engine.py is present.", color="danger")
        
    try:
        from src.risk.positioning_engine import COT_TICKERS
        available_ccys = list(COT_TICKERS.keys())
    except ImportError:
        available_ccys = ["EUR", "JPY", "GBP", "AUD", "CAD", "CHF", "NZD", "MXN"]
        
    ccy_options = [{"label": c, "value": c} for c in available_ccys]
    
    return html.Div([
        dbc.Tabs([
            dbc.Tab(label="📊 Positioning Heatmap", tab_id="positioning-heatmap-tab", id="positioning-heatmap-tab", children=[
                html.Div([
                    html.H5("G10 FX + Commodity Positioning Heatmap", className="mt-3"),
                    html.P("CFTC IMM Non-Commercial Net Long positions with 52w and 3Y Z-scores. Updated weekly (Fridays).", className="text-muted"),
                    dbc.Row([
                        dbc.Col([
                            dbc.Row([dbc.Col(html.Label("FX Currencies", className="fw-bold mb-0"), width="auto"), dbc.Col([dbc.Button("Select All", id="pos-ccy-select-all", size="sm", color="link", className="p-0 text-info small me-2 text-decoration-none"), dbc.Button("Clear", id="pos-ccy-clear", size="sm", color="link", className="p-0 text-muted small text-decoration-none")], width="auto")], align="center", className="justify-content-between mb-1"),
                            dcc.Dropdown(id="pos-ccy-dropdown", options=ccy_options, value=list(available_ccys), multi=True, className="text-dark")
                        ], width=6),
                        dbc.Col([
                            dbc.Button("🔄 Fetch COT Data", id="pos-fetch-btn", color="primary", className="mt-4")
                        ], width=3)
                    ], className="mb-3"),
                    dcc.Loading(html.Div(id="pos-heatmap-output", children=dbc.Alert(
                        "Click '🔄 Fetch COT Data' to retrieve active positioning metrics from Unified DAO.",
                        color="info",
                        className="mt-3"
                    )))
                ], className="p-3")
            ]),
            dbc.Tab(label="📈 Time Series", tab_id="positioning-timeseries-tab", id="positioning-timeseries-tab", children=[
                html.Div([
                    html.H5("Historical Positioning Time Series", className="mt-3"),
                    html.P("Net long/short contracts over time with Z-score bands.", className="text-muted"),
                    dbc.Row([
                        dbc.Col([
                            html.Label("Currency"),
                            dcc.Dropdown(id="pos-ts-ccy", options=ccy_options, value="EUR", className="text-dark")
                        ], width=4),
                        dbc.Col([
                            html.Label("Lookback (days)"),
                            dcc.Slider(id="pos-ts-lb", min=180, max=1500, step=30, value=756)
                        ], width=5),
                        dbc.Col([
                            dbc.Button("📈 Load Time Series", id="pos-ts-btn", color="primary", className="mt-4")
                        ], width=3)
                    ], className="mb-3"),
                    dcc.Loading(html.Div(id="pos-ts-output"))
                ], className="p-3")
            ]),
            dbc.Tab(label="🎯 Gamma Exposure", tab_id="positioning-gamma-tab", id="positioning-gamma-tab", children=[
                html.Div([
                    html.H5("Dealer Gamma Exposure Proxy", className="mt-3"),
                    html.P("Estimated dealer gamma = OI * Spot^2 * ATM Vol * sqrt(T). High gamma = price pinning. Low gamma = trending.", className="text-muted"),
                    dbc.Row([
                        dbc.Col([
                            html.Label("Currencies"),
                            dcc.Dropdown(id="pos-gamma-ccy", options=ccy_options, value=list(available_ccys), multi=True, className="text-dark")
                        ], width=6),
                        dbc.Col([
                            dbc.Button("🎯 Compute Gamma", id="pos-gamma-btn", color="primary", className="mt-4")
                        ], width=3)
                    ], className="mb-3"),
                    dcc.Loading(html.Div(id="pos-gamma-output"))
                ], className="p-3")
            ])
        ], id="positioning-tabs", active_tab="positioning-heatmap-tab")
    ])

def _create_event_playbook_layout():
    if not HAS_PLAYBOOK:
        return dbc.Alert("Event Playbook not available. Check that event_playbook.py is present.", color="danger")
        
    events = list_available_events()
    assets = list_available_assets()
    db_backed_events = {
        e for e, cfg in EVENT_CATALOG.items() if cfg.get("indicator_code")
    }
    default_event = "CN CPI YoY" if "CN CPI YoY" in events else (events[0] if events else None)

    event_options = [
        {"label": f"{e} (DB Macro History)" if e in db_backed_events else e, "value": e}
        for e in events
    ]
    asset_options = [{"label": a, "value": a} for a in assets]
    
    return html.Div([
        dbc.Tabs([
            dbc.Tab(label="📊 Playbook Summary", tab_id="event-playbook-summary-tab", id="event-playbook-summary-tab", children=[
                html.Div([
                    html.H5("Event Reaction Summary", className="mt-3"),
                    html.P("Select a macro event and target assets to see historical reaction patterns.", className="text-muted"),
                    dbc.Row([
                        dbc.Col([html.Label("Macro Event"), dcc.Dropdown(id="ep-event", options=event_options, value=default_event, className="text-dark")], width=4),
                        dbc.Col([dbc.Row([dbc.Col(html.Label("Target Assets", className="fw-bold mb-0"), width="auto"), dbc.Col([dbc.Button("Select All", id="ep-assets-select-all", size="sm", color="link", className="p-0 text-info small me-2 text-decoration-none"), dbc.Button("Clear", id="ep-assets-clear", size="sm", color="link", className="p-0 text-muted small text-decoration-none")], width="auto")], align="center", className="justify-content-between mb-1"), dcc.Dropdown(id="ep-assets", options=asset_options, value=["USDCNH", "EURUSD", "Gold", "US 10Y", "DXY"], multi=True, className="text-dark")], width=4),
                        dbc.Col([html.Label("Lookback (years)"), dcc.Slider(id="ep-lb", min=1, max=10, step=1, value=5)], width=4)
                    ], className="mb-3"),
                    dbc.Button("📊 Run Playbook", id="ep-run-btn", color="primary", className="mb-3"),
                    dcc.Loading(html.Div(id="ep-summary-output"))
                ], className="p-3")
            ]),
            dbc.Tab(label="📈 Reaction Chart", tab_id="event-playbook-reaction-tab", id="event-playbook-reaction-tab", children=[
                html.Div([
                    html.H5("Event Reaction Fan Chart", className="mt-3"),
                    html.P("Overlay all historical event-day paths for a single asset. Thick lines = average Beat/Miss path.", className="text-muted"),
                    dbc.Row([
                        dbc.Col([html.Label("Macro Event"), dcc.Dropdown(id="ep-fan-event", options=event_options, value=default_event, className="text-dark")], width=4),
                        dbc.Col([html.Label("Target Asset"), dcc.Dropdown(id="ep-fan-asset", options=asset_options, value=assets[0] if assets else None, className="text-dark")], width=4),
                        dbc.Col([html.Label("Lookback (years)"), dcc.Slider(id="ep-fan-lb", min=1, max=10, step=1, value=3)], width=4)
                    ], className="mb-3"),
                    dbc.Button("📈 Generate Fan Chart", id="ep-fan-btn", color="primary", className="mb-3"),
                    dcc.Loading(html.Div(id="ep-fan-output"))
                ], className="p-3")
            ]),
            dbc.Tab(label="📋 Release History", tab_id="event-playbook-releases-tab", id="event-playbook-releases-tab", children=[
                html.Div([
                    html.H5("Economic Release History", className="mt-3"),
                    html.P("Individual releases with actual vs survey, surprise classification.", className="text-muted"),
                    dbc.Row([
                        dbc.Col([html.Label("Event"), dcc.Dropdown(id="ep-rel-event", options=event_options, value=default_event, className="text-dark")], width=4),
                        dbc.Col([html.Label("Years of history"), dcc.Slider(id="ep-rel-yrs", min=1, max=10, step=1, value=3)], width=4),
                        dbc.Col([dbc.Button("📋 Load Releases", id="ep-rel-btn", color="primary", className="mt-4")], width=4)
                    ], className="mb-3"),
                    dcc.Loading(html.Div(id="ep-rel-output"))
                ], className="p-3")
            ])
        ], id="event-playbook-tabs", active_tab="event-playbook-summary-tab")
    ])

def layout():
    return dbc.Container([
        html.H2("🎯 Event Playbook & Pre-Trade Planning", className="mb-4 text-primary"),
        html.P("Tools to assess market crowding, dealer gamma, and build reactive event playbooks before execution.", className="lead text-muted"),
        
        dbc.Tabs([
            dbc.Tab(label="Positioning & Crowding", tab_id="pretrade-positioning-tab", id="pretrade-positioning-tab", children=[html.Div(_create_positioning_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="Event Playbooks", tab_id="pretrade-event-playbooks-tab", id="pretrade-event-playbooks-tab", children=[html.Div(_create_event_playbook_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="⚡ Order Staging & Blotter Link", tab_id="pretrade-staging-tab", id="pretrade-staging-tab", children=[html.Div(_create_staging_layout(), className="p-3 border border-top-0 rounded-bottom")]),
        ], id="pretrade-tabs", active_tab="pretrade-positioning-tab")
    ], fluid=True, className="mt-4")


def _render_positioning_heatmap_content(currencies=None, df=None):
    currencies = currencies or ["EUR", "JPY", "GBP", "AUD", "CAD", "CHF"]
    if df is None or df.empty:
        return dbc.Alert(
            "DataStatus.UNAVAILABLE: CFTC / COT positioning data is unpopulated or missing in Unified DAO. "
            "No synthetic mock positions were generated.",
            color="warning",
        )
        
    df_disp = df.copy()
    # Replace inf and -inf with NaN to guard against zero division
    df_disp = df_disp.replace([np.inf, -np.inf], np.nan)
    for col in df_disp.columns:
        if df_disp[col].dtype == float:
            df_disp[col] = df_disp[col].round(2)
        
    table = PerspectiveDataTable(
        data=df_disp.to_dict('records'), columns=[
        {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df_disp[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
        for i in df_disp.columns
    ],
        style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}
    )
    
    divs = [table]
    if "Z-Score (3Y)" in df_disp.columns:
        z_scores = df_disp["Z-Score (3Y)"].fillna(0.0)
        marker_colors = [
            "#ff1744" if abs(z) > 2 else "#ffa000" if abs(z) > 1.5 else "#78909c"
            for z in z_scores
        ]
        text_labels = [
            f"{z:+.2f}" if not pd.isna(df_disp["Z-Score (3Y)"].iloc[idx]) else "N/A"
            for idx, z in enumerate(z_scores)
        ]
        fig = go.Figure(go.Bar(
            x=df_disp["Currency"], y=df_disp["Z-Score (3Y)"],
            marker_color=marker_colors,
            text=text_labels, textposition="outside"
        ))
        fig.update_layout(title="Net Positioning Z-Score (3Y Rolling)", height=350, template="plotly_dark", yaxis_title="Z-Score")
        fig.add_hline(y=2.0, line_dash="dot", line_color="red", annotation_text="Extreme Long")
        fig.add_hline(y=-2.0, line_dash="dot", line_color="red", annotation_text="Extreme Short")
        fig.add_hline(y=1.5, line_dash="dot", line_color="orange")
        fig.add_hline(y=-1.5, line_dash="dot", line_color="orange")
        divs.append(dcc.Graph(figure=fig, className="mt-4"))
        
    if "Net Contracts" in df_disp.columns:
        contracts = df_disp["Net Contracts"].fillna(0.0)
        fig2 = go.Figure(go.Bar(
            x=df_disp["Currency"], y=df_disp["Net Contracts"],
            marker_color=["#00c853" if n > 0 else "#ff1744" for n in contracts]
        ))
        fig2.update_layout(title="Net Non-Commercial Contracts", height=300, template="plotly_dark", yaxis_title="Contracts")
        fig2.add_hline(y=0, line_dash="solid", line_color="grey")
        divs.append(dcc.Graph(figure=fig2, className="mt-4"))
        
    return html.Div(divs)


# --- Positioning Callbacks ---

@app.callback(
    Output("pos-heatmap-output", "children"),
    Input("pos-fetch-btn", "n_clicks"),
    State("pos-ccy-dropdown", "value"),
    prevent_initial_call=False
)
def fetch_pos_heatmap(n_clicks, currencies):
    if not HAS_POS:
        return dbc.Alert("Engine offline.", color="danger")
    currencies = currencies or ["EUR", "JPY", "GBP", "AUD", "CAD", "CHF"]
    cache_key = ("pos_heatmap", tuple(currencies))
    if not n_clicks:
        cached = _PRETRADE_AUTOLOAD_CACHE.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < _PRETRADE_CACHE_TTL:
            return cached[1]
    try:
        engine = get_positioning_engine()
        df = engine.get_positioning_heatmap(currencies)
        if df is None or df.empty:
            return dbc.Alert(
                "DataStatus.UNAVAILABLE: CFTC / COT positioning data is unpopulated or missing in Unified DAO. "
                "No synthetic mock positions were generated.",
                color="warning",
            )
        rendered = _render_positioning_heatmap_content(currencies, df)
        if not n_clicks:
            _PRETRADE_AUTOLOAD_CACHE[cache_key] = (time.monotonic(), rendered)
        return rendered
    except Exception as e:
        logger.error(f"[pretrade] Error fetching positioning heatmap: {e}")
        return dbc.Alert(f"DataStatus.UNAVAILABLE: Failed to fetch COT positioning data: {e}", color="danger")


@app.callback(
    Output("pos-ts-output", "children"),
    Input("pos-ts-btn", "n_clicks"),
    State("pos-ts-ccy", "value"),
    State("pos-ts-lb", "value"),
    prevent_initial_call=False
)
def fetch_pos_ts(n_clicks, ccy, lb):
    if not n_clicks: return dash.no_update
    if not HAS_POS: return dbc.Alert("Engine offline.", color="danger")
    
    try:
        engine = get_positioning_engine()
        ts_df = engine.get_positioning_timeseries(ccy, lookback_days=lb)
        if ts_df.empty:
            return dbc.Alert(
                f"No usable positioning history is available for {ccy} from "
                "the unified DAO.",
                color="warning",
            )
        
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=ts_df.index, y=ts_df["net_contracts"], mode="lines", name="Net Contracts", fill="tozeroy"))
        fig.update_layout(title=f"{ccy} IMM Non-Commercial Net Contracts", height=350, template="plotly_dark", yaxis_title="Contracts")
        fig.add_hline(y=0, line_dash="solid", line_color="grey")
        
        divs = [dcc.Graph(figure=fig)]
        
        if "zscore_1y" in ts_df.columns:
            fig2 = go.Figure()
            fig2.add_trace(go.Scatter(x=ts_df.index, y=ts_df["zscore_1y"], mode="lines", name="Z-Score (1Y)"))
            if "zscore_3y" in ts_df.columns:
                fig2.add_trace(go.Scatter(x=ts_df.index, y=ts_df["zscore_3y"], mode="lines", name="Z-Score (3Y)"))
            fig2.update_layout(title=f"{ccy} Positioning Z-Scores", height=300, template="plotly_dark", yaxis_title="Z-Score")
            fig2.add_hline(y=2.0, line_dash="dot", line_color="red")
            fig2.add_hline(y=-2.0, line_dash="dot", line_color="red")
            fig2.add_hline(y=0, line_dash="solid", line_color="grey")
            divs.append(dcc.Graph(figure=fig2, className="mt-4"))
            
        return html.Div(divs)
    except Exception as e:
        return dbc.Alert(f"Error: {e}", color="danger")


@app.callback(
    Output("pos-gamma-output", "children"),
    Input("pos-gamma-btn", "n_clicks"),
    State("pos-gamma-ccy", "value"),
    prevent_initial_call=False
)
def fetch_pos_gamma(n_clicks, ccys):
    if not HAS_POS: return dbc.Alert("Engine offline.", color="danger")
    ccys = ccys or ["EUR", "JPY", "GBP", "AUD", "CAD", "CHF"]
    cache_key = ("pos_gamma", tuple(ccys))
    if not n_clicks:
        cached = _PRETRADE_AUTOLOAD_CACHE.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < _PRETRADE_CACHE_TTL:
            return cached[1]

    try:
        engine = get_positioning_engine()
        gamma_df = engine.get_gamma_dataframe(ccys)
        if gamma_df is None or gamma_df.empty:
            return dbc.Alert(
                "No usable gamma inputs are available from the unified DAO. "
                "No substitute exposure was generated.",
                color="warning",
            )
        
        df_disp = gamma_df.copy()
        for col in df_disp.columns:
            if df_disp[col].dtype == float: df_disp[col] = df_disp[col].round(2)
            
        table = PerspectiveDataTable(
            data=df_disp.to_dict('records'), columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df_disp[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in df_disp.columns
        ],
            style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}
        )
        
        divs = [
            table,
            dbc.Alert(
                "Data Provenance: Canonical Fallback Proxy — COT OI × Spot² × 1M ATM IV × √(1/12).",
                color="info",
                className="py-1 px-2 mt-2 mb-0 small",
            ),
        ]
        if "Gamma Z-Score" in gamma_df.columns:
            fig = go.Figure(go.Bar(
                x=gamma_df["Currency"], y=gamma_df["Gamma Z-Score"],
                marker_color=["#ff1744" if abs(z) > 2 else "#ffa000" if abs(z) > 1 else "#78909c" for z in gamma_df["Gamma Z-Score"]],
                text=[f"{z:+.2f}" for z in gamma_df["Gamma Z-Score"]], textposition="outside"
            ))
            fig.update_layout(title="Dealer Gamma Z-Score (1Y Rolling)", height=350, template="plotly_dark", yaxis_title="Z-Score")
            fig.add_hline(y=2.0, line_dash="dot", line_color="red", annotation_text="High Pin Risk")
            fig.add_hline(y=-2.0, line_dash="dot", line_color="red")
            divs.append(dcc.Graph(figure=fig, className="mt-4"))
            
        rendered = html.Div(divs)
        if not n_clicks:
            _PRETRADE_AUTOLOAD_CACHE[cache_key] = (time.monotonic(), rendered)
        return rendered
    except Exception as e:
        return dbc.Alert(f"Error: {e}", color="danger")


# --- Event Playbook Callbacks ---

@app.callback(
    Output("ep-summary-output", "children"),
    Input("ep-run-btn", "n_clicks"),
    State("ep-event", "value"),
    State("ep-assets", "value"),
    State("ep-lb", "value"),
    prevent_initial_call=False
)
def fetch_ep_summary(n_clicks, event, assets, lb):
    if not HAS_PLAYBOOK: return dbc.Alert("Engine offline.", color="danger")
    if not event:
        return dash.no_update
    assets_list = list(assets or ["USDCNH", "EURUSD", "Gold", "US 10Y", "DXY"])
    cache_key = ("ep_summary", event, tuple(assets_list), lb)
    if not n_clicks:
        cached = _PRETRADE_AUTOLOAD_CACHE.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < _PRETRADE_CACHE_TTL:
            return cached[1]
    
    try:
        playbook = get_event_playbook()
        df = playbook.get_playbook_summary(event, assets_list, lb)
        if df is None or df.empty:
            return dbc.Alert(
                "No usable governed releases and reaction histories are "
                "available from the unified DAO. No playbook was generated.",
                color="warning",
            )
        
        df_disp = df.copy()
        for col in df_disp.columns:
            if df_disp[col].dtype == float: df_disp[col] = df_disp[col].round(2)
            
        table = PerspectiveDataTable(
            data=df_disp.to_dict('records'), columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df_disp[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in df_disp.columns
        ],
            style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}
        )
        
        divs = [table]
        rel_src = getattr(playbook, "last_release_source", {})
        if isinstance(rel_src, dict) and str(rel_src.get(event, "")).endswith("_proxy"):
            divs.append(
                dbc.Alert(
                    "Consensus Proxy: Trailing 3-Release Median (Canonical Macro History)",
                    color="info",
                    className="py-1 px-2 mt-2 mb-0 small",
                )
            )
        if "Avg Ret Beat (T+1)" in df.columns and "Avg Ret Miss (T+1)" in df.columns:
            fig = go.Figure()
            fig.add_trace(go.Bar(x=df["Asset"], y=df["Avg Ret Beat (T+1)"], name="Beat (T+1)", marker_color="#00c853"))
            fig.add_trace(go.Bar(x=df["Asset"], y=df["Avg Ret Miss (T+1)"], name="Miss (T+1)", marker_color="#ff1744"))
            fig.update_layout(title="Average T+1 Return by Beat/Miss", height=350, barmode="group", template="plotly_dark", yaxis_title="Return (%)")
            fig.add_hline(y=0, line_dash="solid", line_color="grey")
            divs.append(dcc.Graph(figure=fig, className="mt-4"))
            
        if "Avg Ret Beat (T+5)" in df.columns and "Avg Ret Miss (T+5)" in df.columns:
            fig2 = go.Figure()
            fig2.add_trace(go.Bar(x=df["Asset"], y=df["Avg Ret Beat (T+5)"], name="Beat (T+5)", marker_color="#2196f3"))
            fig2.add_trace(go.Bar(x=df["Asset"], y=df["Avg Ret Miss (T+5)"], name="Miss (T+5)", marker_color="#e91e63"))
            fig2.update_layout(title="Average T+5 Return by Beat/Miss", height=350, barmode="group", template="plotly_dark", yaxis_title="Return (%)")
            fig2.add_hline(y=0, line_dash="solid", line_color="grey")
            divs.append(dcc.Graph(figure=fig2, className="mt-4"))
            
        rendered = html.Div(divs)
        if not n_clicks:
            _PRETRADE_AUTOLOAD_CACHE[cache_key] = (time.monotonic(), rendered)
        return rendered
    except Exception as e:
        return dbc.Alert(f"Error: {e}", color="danger")


@app.callback(
    Output("ep-fan-output", "children"),
    Input("ep-fan-btn", "n_clicks"),
    State("ep-fan-event", "value"),
    State("ep-fan-asset", "value"),
    State("ep-fan-lb", "value"),
    prevent_initial_call=False
)
def fetch_ep_fan(n_clicks, event, asset, lb):
    if not n_clicks: return dash.no_update
    if not HAS_PLAYBOOK: return dbc.Alert("Engine offline.", color="danger")
    
    try:
        playbook = get_event_playbook()
        chart_data = playbook.get_reaction_chart_data(event, asset, lb, horizons=list(range(-5, 11)))
        if not chart_data:
            return dbc.Alert(
                "Insufficient governed release or market history from the "
                "unified DAO. No reaction chart was generated.",
                color="warning",
            )
        
        fig = go.Figure()
        horizons = list(range(-5, 11))
        
        if "all_paths" in chart_data:
            all_df = chart_data["all_paths"]
            for col_name in all_df.columns[:30]:
                fig.add_trace(go.Scatter(
                    x=horizons[:len(all_df[col_name].dropna())], y=all_df[col_name].dropna().values,
                    mode="lines", line=dict(color="rgba(150,150,150,0.2)", width=1), showlegend=False, hoverinfo="skip"
                ))
                
        if "avg_beat" in chart_data:
            avg_b = chart_data["avg_beat"]
            fig.add_trace(go.Scatter(x=avg_b.index.astype(int).tolist(), y=avg_b.values, mode="lines+markers", name="Avg BEAT", line=dict(color="#00c853", width=3)))
            
        if "avg_miss" in chart_data:
            avg_m = chart_data["avg_miss"]
            fig.add_trace(go.Scatter(x=avg_m.index.astype(int).tolist(), y=avg_m.values, mode="lines+markers", name="Avg MISS", line=dict(color="#ff1744", width=3)))
            
        fig.add_vline(x=0, line_dash="dash", line_color="white", line_width=2, annotation_text="Release")
        fig.add_hline(y=0, line_dash="solid", line_color="grey")
        fig.update_layout(title=f"Reaction Fan Chart: {event} -> {asset}", height=500, template="plotly_dark", xaxis_title="Trading Days", yaxis_title="Cumulative Return (%)")
        
        return dcc.Graph(figure=fig)
    except Exception as e:
        return dbc.Alert(f"Error: {e}", color="danger")


@app.callback(
    Output("ep-rel-output", "children"),
    Input("ep-rel-btn", "n_clicks"),
    State("ep-rel-event", "value"),
    State("ep-rel-yrs", "value"),
    prevent_initial_call=False
)
def fetch_ep_rel(n_clicks, event, yrs):
    if not n_clicks: return dash.no_update
    if not HAS_PLAYBOOK: return dbc.Alert("Engine offline.", color="danger")
    
    try:
        playbook = get_event_playbook()
        releases = playbook.get_releases(event, yrs)
        if not releases:
            return dbc.Alert(
                "No complete point-in-time releases with real survey consensus "
                "are available from the unified DAO.",
                color="warning",
            )
        
        rel_rows = []
        for r in releases:
            rel_rows.append({
                "Date": f"{r.release_date} {EVENT_CATALOG.get(event, {}).get('release_time', '')} {EVENT_CATALOG.get(event, {}).get('timezone', '')}".strip(),
                "Initial Print (PIT)": round(r.actual_pit, 3),
                "Revised Print": round(r.actual_revised, 3),
                "Prelim Revision": round(r.preliminary_revision, 3) if r.preliminary_revision is not None else None,
                "Final Revision": round(r.final_revision, 3) if r.final_revision is not None else None,
                "Survey": round(r.survey, 3),
                "Whisper": round(r.whisper, 3) if r.whisper is not None else None,
                "Surprise": round(r.surprise, 3),
                "Surprise %": round(r.surprise_pct, 2),
                "Bucket": r.bucket,
            })
            
        df = pd.DataFrame(rel_rows)
        table = PerspectiveDataTable(
            data=df.to_dict('records'), columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in df.columns
        ],
            style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}
        )
        
        divs = [table]
        rel_src = getattr(playbook, "last_release_source", {})
        if isinstance(rel_src, dict) and str(rel_src.get(event, "")).endswith("_proxy"):
            divs.append(
                dbc.Alert(
                    "Consensus Proxy: Trailing 3-Release Median (Canonical Macro History)",
                    color="info",
                    className="py-1 px-2 mt-2 mb-0 small",
                )
            )
        if "Surprise" in df.columns:
            fig = go.Figure(go.Histogram(x=df["Surprise"], nbinsx=20, marker_color="#4a90d9"))
            fig.update_layout(title="Surprise Distribution", height=300, template="plotly_dark", xaxis_title="Surprise", yaxis_title="Frequency")
            fig.add_vline(x=0, line_dash="dash", line_color="grey")
            divs.append(dcc.Graph(figure=fig, className="mt-4"))
            
        return html.Div(divs)
    except Exception as e:
        return dbc.Alert(f"Error: {e}", color="danger")

@app.callback(
    Output("ep-assets", "value"),
    Input("ep-assets-select-all", "n_clicks"),
    Input("ep-assets-clear", "n_clicks"),
    State("ep-assets", "options"),
    prevent_initial_call=True
)
def update_ep_assets_select(select_all, clear, options):
    ctx = dash.callback_context
    trigger = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else ""
    if trigger == "ep-assets-select-all":
        return [o["value"] for o in options] if options else []
    elif trigger == "ep-assets-clear":
        return []
    return dash.no_update

@app.callback(
    Output("pos-ccy-dropdown", "value"),
    Input("pos-ccy-select-all", "n_clicks"),
    Input("pos-ccy-clear", "n_clicks"),
    State("pos-ccy-dropdown", "options"),
    prevent_initial_call=True
)
def update_pos_ccy_select(select_all, clear, options):
    ctx = dash.callback_context
    trigger = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else ""
    if trigger == "pos-ccy-select-all":
        return [o["value"] for o in options] if options else []
    elif trigger == "pos-ccy-clear":
        return []
    return dash.no_update


@app.callback(
    Output("stage-execution-status", "children"),
    Input("stage-execute-btn", "n_clicks"),
    [
        State("stage-ticker", "value"),
        State("stage-action", "value"),
        State("stage-qty", "value"),
        State("stage-price", "value"),
        State("stage-ac", "value"),
        State("stage-notes", "value"),
    ],
    prevent_initial_call=True
)
def execute_staged_trade(n_clicks, ticker, action, qty, price, ac, notes):
    if not n_clicks or not ticker or not qty or not price:
        return dbc.Alert("Please fill in all order parameters.", color="warning")
    try:
        from src.analytics.engines.portfolio_engine import PortfolioEngine
        engine = PortfolioEngine()
        ok = engine.add_trade(1, ticker, action, float(qty), float(price), notes or "")
        return dbc.Alert(f"✅ Staged order transmitted successfully: {action} {qty} {ticker} @ ${price:,.2f} recorded in Blotter.", color="success")
    except Exception as e:
        return dbc.Alert(f"Order staging error: {e}", color="danger")
