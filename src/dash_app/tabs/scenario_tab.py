from src.dash_app.components.perspective_grid import PerspectiveDataTable
import numpy as np


def _empty_scenario_fig(title: str, subtitle: str = "Add scenarios & trades, then click 'Calculate Rankings'"):
    fig = go.Figure()
    fig.update_layout(
        title=title,
        template="plotly_dark",
        height=380,
        margin=dict(l=40, r=20, t=40, b=40),
        annotations=[
            dict(
                text=subtitle,
                xref="paper",
                yref="paper",
                x=0.5,
                y=0.5,
                showarrow=False,
                font=dict(size=13, color="#94a3b8"),
            )
        ],
    )
    return fig


def _default_pnl_heatmap():
    return _empty_scenario_fig("Scenario P&L Matrix ($k) — Awaiting Stress Run")


def _default_sharpe_bar():
    return _empty_scenario_fig("Multi-Scenario Sharpe Ranking — Awaiting Stress Run")


def project_covariance_psd(cov: np.ndarray, min_eig: float = 1e-6) -> np.ndarray:
    """Project a symmetric covariance matrix onto the positive semi-definite cone."""
    arr = np.asarray(cov, dtype=float)
    if arr.ndim != 2 or arr.shape[0] != arr.shape[1]:
        raise ValueError("Input must be a square 2D covariance matrix.")
    sym = 0.5 * (arr + arr.T)
    vals, vecs = np.linalg.eigh(sym)
    vals_clipped = np.maximum(vals, min_eig)
    return (vecs * vals_clipped) @ vecs.T

import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update, ALL
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
import copy

from src.dash_app.utils import apply_plotly_theme
from src.risk.scenario_engine import ScenarioShock, TradeIdea, PREDEFINED_SCENARIOS
from src.risk.scenario_optimizer import rank_trades
from src.analytics.engines.portfolio_engine import PortfolioEngine
from src.analytics.engines.trade_idea_funnel_engine import TradeIdeaFunnelEngine
from src.dash_app.components.cross_asset_book_lab import build_cross_asset_book_lab_layout

engine = PortfolioEngine()


def _normalize_scenario_instrument(ticker: str) -> str:
    clean = str(ticker).upper().replace(" CURNCY", "").replace(" ", "")
    if clean == "USDCNH":
        return "USD_CNH"
    if clean in {"USD10Y", "US10Y"}:
        return "US10Y_bps"
    return clean or str(ticker)


def parse_scenario_prefill(search):
    """Decode a Trade Idea Funnel scenario handoff into manual trade idea values."""
    payload = TradeIdeaFunnelEngine.decode_prefill_payload(search)
    if not payload:
        return {}

    direction = str(payload.get("idea_direction", "LONG")).upper()
    return {
        "name": str(payload.get("idea_name", "")),
        "instrument": _normalize_scenario_instrument(str(payload.get("idea_ticker", ""))),
        "direction": 1 if direction == "LONG" else -1,
        "thesis": str(payload.get("idea_thesis", "")),
    }


def render_scenario_prefill_context(search):
    values = parse_scenario_prefill(search)
    if not values:
        return html.Div()

    direction = "LONG" if values.get("direction") == 1 else "SHORT"
    summary = f"{values.get('name', 'Trade idea')} | {direction} {values.get('instrument', 'instrument')}"
    thesis = values.get("thesis", "")
    return dbc.Alert(
        [
            html.Strong("Trade Idea Funnel handoff: "),
            html.Span(summary),
            html.Div(thesis, className="small mt-1") if thesis else html.Div(),
        ],
        color="info",
        className="mb-3",
    )

def _create_scenario_builder_layout():
    presets = [{"label": p.name} for p in PREDEFINED_SCENARIOS]
    
    return html.Div([
        html.H5("📋 Pre-Loaded Tail Scenarios"),
        html.P("Click to instantly load a predefined tail risk scenario.", className="text-muted"),
        dbc.Row([
            dbc.Col(dbc.Button(p["label"], id={"type": "preset-scen-btn", "index": i}, color="outline-primary", className="w-100"), width=3)
            for i, p in enumerate(presets)
        ], className="mb-4"),
        
        html.Hr(),
        
        html.H5("Custom Scenario"),
        dbc.Row([
            dbc.Col([
                html.Label("Scenario Name"),
                dbc.Input(id="scen-name", type="text", placeholder="e.g. Rate Hike Surprise")
            ], width=4),
            dbc.Col([
                html.Label("Probability"),
                dcc.Slider(id="scen-prob", min=0.0, max=1.0, step=0.05, value=0.25, marks={0:"0%", 1:"100%"})
            ], width=4)
        ], className="mb-3"),
        
        html.H6("Asset Shocks (FX, Rates, Equity, Vol & Credit)"),
        dbc.Row([
            dbc.Col([
                html.Label("USD_CNH (%)"),
                dbc.Input(id="scen-shock-usdcnh", type="number", value=0.0, step=0.1)
            ], md=3),
            dbc.Col([
                html.Label("US10Y (bps)"),
                dbc.Input(id="scen-shock-us10y", type="number", value=0.0, step=1.0)
            ], md=3),
            dbc.Col([
                html.Label("SPX (%)"),
                dbc.Input(id="scen-shock-spx", type="number", value=0.0, step=1.0)
            ], md=3),
            dbc.Col([
                html.Label("XAU (%)"),
                dbc.Input(id="scen-shock-xau", type="number", value=0.0, step=1.0)
            ], md=3),
            dbc.Col([
                html.Label("EURUSD (%)"),
                dbc.Input(id="scen-shock-eurusd", type="number", value=0.0, step=0.1)
            ], md=3),
            dbc.Col([
                html.Label("USDJPY (%)"),
                dbc.Input(id="scen-shock-usdjpy", type="number", value=0.0, step=0.1)
            ], md=3),
            dbc.Col([
                html.Label("VIX Vol (pts)"),
                dbc.Input(id="scen-shock-vix", type="number", value=0.0, step=1.0)
            ], md=3),
            dbc.Col([
                html.Label("HY Credit OAS (bps)"),
                dbc.Input(id="scen-shock-credit", type="number", value=0.0, step=5.0)
            ], md=3),
        ], className="mb-3 g-2"),
        
        dbc.Row([
            dbc.Col([
                html.Label("Custom Shocks (JSON)"),
                dbc.Textarea(id="scen-shock-custom", placeholder='{"AAPL": -5.0, "EURUSD": 2.0}', rows=2)
            ], width=12)
        ], className="mb-4"),
        
        dbc.Button("Add Scenario", id="add-scen-btn", color="primary", className="mb-4"),
        
        html.H5("Active Scenarios"),
        html.Div(id="active-scenarios-container")
    ])

def _create_trade_ideas_layout():
    return html.Div([
        html.H5("Load Portfolio Trades"),
        dbc.Row([
            dbc.Col([
                html.Label("Select Portfolio"),
                dcc.Dropdown(
                    id="scen-portfolio-select", 
                    placeholder="Select Portfolio to Load", 
                    className="text-dark",
                    options=[],
                )
            ], width=6),
            dbc.Col([
                dbc.Button("Load Trades", id="load-portfolio-btn", color="secondary", className="mt-4")
            ], width=4)
        ], className="mb-4"),
        html.Hr(),
        
        html.H5("Add Manual Trade Idea"),
        html.Div(id="scenario-prefill-context"),
        dbc.Row([
            dbc.Col([
                html.Label("Trade Name"),
                dbc.Input(id="trade-name", type="text")
            ], width=4),
            dbc.Col([
                html.Label("Instrument"),
                dbc.Select(id="trade-instrument", options=[
                    {"label": i, "value": i} for i in [
                        "USD_CNH", "US2Y_bps", "US10Y_bps", "DFII10_bps",
                        "SPX", "XAU", "CL1", "EURUSD", "USDJPY",
                        "USDINR", "USDKRW", "VIX_pts", "HY_OAS_bps",
                    ]
                ], value="USD_CNH")
            ], width=4),
            dbc.Col([
                html.Label("Asset Class"),
                dbc.Select(id="trade-asset-class", options=[
                    {"label": c, "value": c} for c in ["fx", "rates", "equity", "commodity", "vol", "credit"]
                ], value="fx")
            ], width=4),
        ], className="mb-3"),
        
        dbc.Row([
            dbc.Col([
                html.Label("Direction"),
                dbc.RadioItems(id="trade-dir", options=[
                    {"label": "Long", "value": 1},
                    {"label": "Short", "value": -1}
                ], value=1, inline=True)
            ], width=3),
            dbc.Col([
                html.Label("Notional (USD)"),
                dbc.Input(id="trade-notional", type="number", value=1000000, step=100000)
            ], width=3),
            dbc.Col([
                html.Label("Sensitivity (e.g. 8.0 for 10Y dur, 1.9 for 2Y)"),
                dbc.Input(id="trade-sensitivity", type="number", value=1.0, step=0.1)
            ], width=3),
            dbc.Col([
                html.Label("Sensitivity Unit"),
                dbc.Select(id="trade-sensitivity-unit", options=[
                    {"label": "Duration / Beta (yrs or beta)", "value": "duration"},
                    {"label": "DV01 ($ per bp)", "value": "dv01"},
                    {"label": "Vega ($ per vol pt)", "value": "vega"},
                    {"label": "Spot Delta (1x notional)", "value": "spot"},
                ], value="duration")
            ], width=3),
        ], className="mb-3"),
        
        dbc.Button("Add Trade", id="add-trade-btn", color="primary", className="mb-4"),
        
        html.H5("Active Trades"),
        html.Div(id="active-trades-container")
    ])

def _create_results_layout():
    return html.Div([
        html.P("Trade Rankings across active scenarios", className="text-muted"),
        dbc.Button("Calculate Rankings", id="calc-rankings-btn", color="primary", className="mb-4"),
        
        dcc.Loading([
            html.Div(id="scen-results-metrics", className="mb-4"),
            html.H5("Ranked Trades"),
            html.Div(id="scen-results-table", className="mb-4"),
            dbc.Row([
                dbc.Col(dcc.Graph(id="scen-pnl-heatmap", figure=_default_pnl_heatmap()), width=6),
                dbc.Col(dcc.Graph(id="scen-sharpe-bar", figure=_default_sharpe_bar()), width=6),
            ])
        ])
    ])

def layout():
    return dbc.Container([
        html.H2("🔮 Scenario Planner & Trade Optimization", className="mb-4 text-primary"),
        dcc.Store(id='scenarios-store', data=[], storage_type="session"),
        dcc.Store(id='trades-store', data=[], storage_type="session"),
        
        dbc.Tabs(
            [
                dbc.Tab(label="Scenario Builder", tab_id="scenario-builder", children=[html.Div(_create_scenario_builder_layout(), className="p-3 border border-top-0 rounded-bottom")]),
                dbc.Tab(label="Trade Ideas", tab_id="trade-ideas", children=[html.Div(_create_trade_ideas_layout(), className="p-3 border border-top-0 rounded-bottom")]),
                dbc.Tab(label="Results", tab_id="results", children=[html.Div(_create_results_layout(), className="p-3 border border-top-0 rounded-bottom")]),
                dbc.Tab(label="🌐 3-Layer Cross-Asset Book Lab", tab_id="three-layer-book", children=[html.Div(build_cross_asset_book_lab_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            ],
            id="scenario-tabs",
            active_tab="scenario-builder",
        )
    ], fluid=True, className="mt-4")


# --- Callbacks ---

import json


@callback(
    Output("scen-portfolio-select", "options"),
    Input("scenario-tabs", "active_tab"),
)
def populate_scenario_portfolios(_active_tab):
    portfolios = engine.get_portfolios()
    if portfolios is None or portfolios.empty:
        return []
    return [
        {"label": row["name"], "value": row["portfolio_id"]}
        for _, row in portfolios.iterrows()
    ]


@callback(
    Output("scenario-prefill-context", "children"),
    Input("url", "search"),
)
def update_scenario_prefill_context(search):
    return render_scenario_prefill_context(search)


@callback(
    Output("trade-name", "value"),
    Output("trade-instrument", "value"),
    Output("trade-dir", "value"),
    Output("scenario-tabs", "active_tab"),
    Input("url", "search"),
)
def apply_scenario_prefill(search):
    values = parse_scenario_prefill(search)
    if not values:
        return no_update, no_update, no_update, no_update
    return (
        values.get("name") or no_update,
        values.get("instrument") or no_update,
        values.get("direction") or no_update,
        "trade-ideas",
    )


@callback(
    Output("scenarios-store", "data"),
    Input("add-scen-btn", "n_clicks"),
    Input({"type": "preset-scen-btn", "index": ALL}, "n_clicks"),
    Input({"type": "del-scen-btn", "index": ALL}, "n_clicks"),
    State("scenarios-store", "data"),
    State("scen-name", "value"),
    State("scen-prob", "value"),
    State("scen-shock-usdcnh", "value"),
    State("scen-shock-us10y", "value"),
    State("scen-shock-spx", "value"),
    State("scen-shock-xau", "value"),
    State("scen-shock-eurusd", "value"),
    State("scen-shock-usdjpy", "value"),
    State("scen-shock-vix", "value"),
    State("scen-shock-credit", "value"),
    State("scen-shock-custom", "value"),
    prevent_initial_call=False
)
def manage_scenarios(
    add_n,
    preset_ns,
    del_ns,
    store_data,
    name,
    prob,
    shock_usdcnh,
    shock_us10y,
    shock_spx,
    shock_xau,
    shock_eurusd,
    shock_usdjpy,
    shock_vix=0.0,
    shock_credit=0.0,
    shock_custom=None,
):
    ctx = dash.callback_context
    if not ctx.triggered:
        return no_update
        
    trigger_id = ctx.triggered[0]['prop_id'].split('.')[0]
    
    if trigger_id == "add-scen-btn" and name:
        custom_dict = {}
        if shock_custom:
            try:
                custom_dict = json.loads(shock_custom)
            except (json.JSONDecodeError, TypeError, ValueError):
                pass
                
        def _clamp(val, min_v, max_v):
            try:
                v = float(val) if val is not None else 0.0
                return max(min_v, min(max_v, v))
            except (ValueError, TypeError):
                return 0.0

        shocks_dict = {
            "USD_CNH": _clamp(shock_usdcnh, -50.0, 50.0),
            "US10Y_bps": _clamp(shock_us10y, -1000.0, 1000.0),
            "SPX": _clamp(shock_spx, -90.0, 200.0),
            "XAU": _clamp(shock_xau, -90.0, 200.0),
            "EURUSD": _clamp(shock_eurusd, -50.0, 50.0),
            "USDJPY": _clamp(shock_usdjpy, -50.0, 50.0),
            "VIX_pts": _clamp(shock_vix, -50.0, 100.0),
            "HY_OAS_bps": _clamp(shock_credit, -500.0, 2000.0),
        }
        shocks_dict.update(custom_dict)
        
        store_data.append({
            "name": name,
            "probability": prob,
            "shocks": shocks_dict
        })
    elif "preset-scen-btn" in trigger_id:
        try:
            trigger_dict = json.loads(trigger_id)
            idx = trigger_dict["index"]
            presets = [
                {"name": p.name, "probability": p.probability, "shocks": p.shocks}
                for p in PREDEFINED_SCENARIOS
            ]
            if preset_ns[idx] and preset_ns[idx] > 0:
                store_data.append(presets[idx])
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            pass
    elif "del-scen-btn" in trigger_id:
        try:
            trigger_dict = json.loads(trigger_id)
            idx = trigger_dict["index"]
            if idx < len(store_data):
                store_data.pop(idx)
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            pass
            
    return store_data

@callback(
    Output("active-scenarios-container", "children"),
    Input("scenarios-store", "data")
)
def render_active_scenarios(scenarios):
    if not scenarios:
        return html.P("No active scenarios.", className="text-muted")
        
    total_prob = sum(s["probability"] for s in scenarios)
    prob_warning = (
        f"⚠️ Total probability: {total_prob:.2f} (auto-scaled to 100% during optimization)"
        if abs(total_prob - 1.0) > 0.01
        else f"✅ Total probability: {total_prob:.2f} (normalized)"
    )
    
    items = []
    items.append(html.P(prob_warning, className="text-muted"))
    
    for i, s in enumerate(scenarios):
        items.append(
            dbc.Row([
                dbc.Col(html.Span([html.Strong(s["name"]), f" ({s['probability']:.1%}) — {s['shocks']}"])),
                dbc.Col(dbc.Button("Delete", id={"type": "del-scen-btn", "index": i}, color="danger", size="sm"), width=1)
            ], className="mb-2 align-items-center")
        )
        
    return html.Div(items)


@callback(
    Output("trades-store", "data"),
    Input("add-trade-btn", "n_clicks"),
    Input({"type": "del-trade-btn", "index": ALL}, "n_clicks"),
    Input("load-portfolio-btn", "n_clicks"),
    State("scen-portfolio-select", "value"),
    State("trades-store", "data"),
    State("trade-name", "value"),
    State("trade-instrument", "value"),
    State("trade-asset-class", "value"),
    State("trade-dir", "value"),
    State("trade-notional", "value"),
    State("trade-sensitivity", "value"),
    State("trade-sensitivity-unit", "value"),
    prevent_initial_call=False
)
def manage_trades(add_n, del_ns, load_n, portfolio_id, store_data, name, instrument, asset_class, direction, notional, sensitivity, sensitivity_unit="duration"):
    ctx = dash.callback_context
    if not ctx.triggered:
        return no_update
        
    trigger_id = ctx.triggered[0]['prop_id'].split('.')[0]
    
    if trigger_id == "add-trade-btn" and name:
        store_data.append({
            "name": name,
            "instrument": instrument,
            "asset_class": asset_class,
            "direction": direction,
            "notional": notional,
            "sensitivity": sensitivity,
            "sensitivity_unit": sensitivity_unit or "duration",
        })
    elif trigger_id == "load-portfolio-btn" and portfolio_id:
        mtm = engine.mark_to_market(portfolio_id)
        if not mtm.empty:
            for _, row in mtm.iterrows():
                mv = float(row.get("market_value", row["quantity"] * row["average_cost"]))
                store_data.append({
                    "name": row["ticker"],
                    "instrument": row["ticker"],
                    "asset_class": str(row["asset_class"]).lower() if pd.notna(row["asset_class"]) else "equity",
                    "direction": 1 if row["quantity"] >= 0 else -1,
                    "notional": abs(mv),
                    "sensitivity": float(row.get("beta", 1.0) if pd.notna(row.get("beta", 1.0)) else 1.0)
                })
    elif "del-trade-btn" in trigger_id:
        try:
            trigger_dict = json.loads(trigger_id)
            idx = trigger_dict["index"]
            if idx < len(store_data):
                store_data.pop(idx)
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            pass
            
    return store_data

@callback(
    Output("active-trades-container", "children"),
    Input("trades-store", "data")
)
def render_active_trades(trades):
    if not trades:
        return html.P("No active trades.", className="text-muted")
        
    items = []
    for i, t in enumerate(trades):
        dir_str = "Long" if t["direction"] == 1 else "Short"
        unit_str = t.get("sensitivity_unit", "duration")
        sens_str = t.get("sensitivity", 1.0)
        items.append(
            dbc.Row([
                dbc.Col(html.Span([html.Strong(t["name"]), f" — {dir_str} {t['instrument']} @ ${t['notional']:,.0f} ({sens_str} {unit_str})"])),
                dbc.Col(dbc.Button("Delete", id={"type": "del-trade-btn", "index": i}, color="danger", size="sm"), width=1)
            ], className="mb-2 align-items-center")
        )
        
    return html.Div(items)


@callback(
    Output("scen-results-metrics", "children"),
    Output("scen-results-table", "children"),
    Output("scen-pnl-heatmap", "figure"),
    Output("scen-sharpe-bar", "figure"),
    Input("calc-rankings-btn", "n_clicks"),
    State("scenarios-store", "data"),
    State("trades-store", "data"),
    prevent_initial_call=True
)
def run_scenario_optimizer(n_clicks, scenarios_data, trades_data):
    if not n_clicks:
        return no_update, no_update, no_update, no_update
    if not scenarios_data or not trades_data:
        warning_msg = dbc.Alert("Please add at least one scenario and one trade to run optimization.", color="warning", className="mb-3")
        empty_fig = go.Figure().update_layout(
            template="plotly_dark",
            height=400,
            annotations=[dict(text="No active trades or scenarios to analyze.", showarrow=False, xref="paper", yref="paper", x=0.5, y=0.5)]
        )
        return warning_msg, html.Div(), empty_fig, empty_fig
        
    try:
        # Reconstruct objects
        scenarios = [ScenarioShock(**s) for s in scenarios_data]
        trades = [TradeIdea(**t) for t in trades_data]
        
        total_prob = sum(s.probability for s in scenarios)
        seen_names: set[str] = set()
        normalized_scenarios = []
        for idx, s in enumerate(scenarios):
            s_copy = copy.copy(s)
            if total_prob > 1e-9:
                s_copy.probability /= total_prob
            else:
                s_copy.probability = 1.0 / len(scenarios) if scenarios else 0.0
            base_name = s_copy.name
            if base_name in seen_names:
                s_copy.name = f"{base_name} (#{idx + 1})"
            seen_names.add(s_copy.name)
            normalized_scenarios.append(s_copy)

        df_results = rank_trades(trades, normalized_scenarios)
        
        if df_results.empty:
            alert = dbc.Alert("Error ranking trades: no valid results generated.", color="danger", className="mb-3")
            empty_fig = go.Figure().update_layout(template="plotly_dark", height=400)
            return alert, html.Div(), empty_fig, empty_fig
            
        from src.risk.scenario_pricer import resolve_shock_key
        best_trade = df_results.iloc[0]
        total_book_epnl = float(df_results["E[P&L]"].sum())
        top_title = "Top Ranked Trade" if float(best_trade["E[P&L]"]) >= 0 else "Top Ranked (Min Loss)"
        book_color = "text-success" if total_book_epnl >= 0 else "text-danger"
        missing_instruments = sorted({
            t.instrument for t in trades
            if not any(resolve_shock_key(t.instrument, s.shocks) is not None for s in normalized_scenarios)
        })
        metrics_row = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.H6(top_title), html.H4(best_trade["Trade"]), html.Small(f"Sharpe: {best_trade['Scenario Sharpe']:.2f}")]), color="dark", outline=True), md=3),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Total Portfolio Stress E[P&L]"), html.H4(f"${total_book_epnl:,.0f}", className=book_color), html.Small(f"Across {len(df_results)} active trade(s)")]), color="dark", outline=True), md=3),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Top Trade E[P&L]"), html.H4(f"${best_trade['E[P&L]']:,.0f}")]), color="dark", outline=True), md=3),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Top Trade P&L Std"), html.H4(f"${best_trade['P&L Std']:,.0f}")]), color="dark", outline=True), md=3),
        ], className="mb-3 g-2")
        if missing_instruments:
            metrics = html.Div([
                dbc.Alert(
                    f"Missing direct shock factors for {', '.join(missing_instruments)} — failed closed to 0.0 sensitivity (no cross-asset fallback).",
                    color="warning",
                    className="mb-3 py-2 small",
                ),
                metrics_row,
            ])
        else:
            metrics = metrics_row
        
        heatmap_data = [
            list(res.pnl_by_scenario.values())
            for res in df_results["_result"]
        ]
        heatmap_y = list(df_results["Trade"])
        scen_names = [s.name for s in normalized_scenarios]

        display_df = df_results[["Trade", "E[P&L]", "P&L Std", "Scenario Sharpe", "Best Scenario"]].copy()
        portfolio_note = html.Div()
        if len(df_results) > 1:
            port_vec = np.sum(np.array(heatmap_data, dtype=float), axis=0)
            probs_arr = np.array([s.probability for s in normalized_scenarios], dtype=float)
            p_epnl = float(np.sum(probs_arr * port_vec))
            p_std = float(np.sqrt(max(0.0, float(np.sum(probs_arr * (port_vec - p_epnl) ** 2)))))
            p_sharpe = p_epnl / p_std if p_std > 0 else 0.0
            p_best = scen_names[int(np.argmax(port_vec))] if scen_names else "N/A"
            heatmap_data.append(port_vec.tolist())
            heatmap_y.append("PORTFOLIO TOTAL")
            portfolio_note = html.Div(
                [
                    html.Strong("PORTFOLIO TOTAL: ", className="text-info"),
                    f"E[P&L] ${p_epnl:,.0f} | Std ${p_std:,.0f} | Sharpe {p_sharpe:.2f} | Best: {p_best}",
                ],
                className="small text-light mt-2 px-2 py-1 border border-info rounded",
            )

        display_df["E[P&L]"] = display_df["E[P&L]"].apply(lambda x: f"${x:,.0f}" if pd.notna(x) else "$0")
        display_df["P&L Std"] = display_df["P&L Std"].apply(lambda x: f"${x:,.0f}" if pd.notna(x) else "$0")
        display_df["Scenario Sharpe"] = display_df["Scenario Sharpe"].apply(lambda x: f"{x:.2f}" if pd.notna(x) else "0.00")
        
        table = PerspectiveDataTable(
            data=display_df.to_dict('records'),
            columns=[{"name": str(i), "id": str(i)} for i in display_df.columns],
            style_table={'overflowX': 'auto'},
            style_cell={'textAlign': 'left'},
            style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
            style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        )
        metrics = html.Div([metrics, portfolio_note]) if len(df_results) > 1 else metrics

        fig_heat = go.Figure(data=go.Heatmap(
            z=heatmap_data,
            x=scen_names,
            y=heatmap_y,
            colorscale="RdYlGn",
            text=[[f"${v:,.0f}" for v in row] for row in heatmap_data],
            texttemplate="%{text}",
            textfont={"size": 10}
        ))
        apply_plotly_theme(fig_heat)
        fig_heat.update_layout(height=400, xaxis_title="Scenario", yaxis_title="Trade", title="P&L Heatmap (Trades x Scenarios)")
        
        fig_bar = go.Figure(data=go.Bar(
            x=df_results["Trade"],
            y=df_results["Scenario Sharpe"],
            marker_color=["green" if x > 0 else "red" for x in df_results["Scenario Sharpe"]]
        ))
        apply_plotly_theme(fig_bar)
        fig_bar.update_layout(height=400, xaxis_title="Trade", yaxis_title="Scenario Sharpe", title="Scenario Sharpe Ranking")
        
        return metrics, table, fig_heat, fig_bar
    except Exception as exc:
        err_alert = dbc.Alert(f"Numerical / execution error in scenario optimizer: {str(exc)}", color="danger", className="mb-3")
        empty_fig = go.Figure().update_layout(template="plotly_dark", height=400)
        return err_alert, html.Div(), empty_fig, empty_fig


def run_scenario_optimizer_wrapper(n_clicks, scenarios_data, trades_data):
    """Compatibility wrapper normalizing missing trade fields before delegating."""
    norm_trades = []
    for t in trades_data or []:
        t_dict = dict(t)
        if "asset_class" not in t_dict or not t_dict["asset_class"]:
            inst = str(t_dict.get("instrument", "")).upper()
            if any(k in inst for k in ("10Y", "2Y", "DFII", "BPS")):
                t_dict["asset_class"] = "rates"
            elif "VIX" in inst:
                t_dict["asset_class"] = "vol"
            elif "OAS" in inst or "HY" in inst:
                t_dict["asset_class"] = "credit"
            elif inst in {"USD_CNH", "EURUSD", "USDJPY", "USDINR", "USDKRW"}:
                t_dict["asset_class"] = "fx"
            elif inst in {"XAU", "CL1"}:
                t_dict["asset_class"] = "commodity"
            else:
                t_dict["asset_class"] = "equity"
        norm_trades.append(t_dict)
    return run_scenario_optimizer(n_clicks, scenarios_data, norm_trades)
