import dash
from dash import html, dcc, dash_table, callback_context
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd
import numpy as np
from datetime import datetime

from src.dash_app.app import app
from src.backtest.event_study_engine import EventStudyEngine
from src.dash_app.utils import apply_plotly_theme

_US_PRESIDENTIAL_ELECTION_DATES: tuple[str, ...] = (
    "2024-11-05", "2020-11-03", "2016-11-08", "2012-11-06", "2008-11-04",
)
_US_MIDTERM_ELECTION_DATES: tuple[str, ...] = (
    "2022-11-08", "2018-11-06", "2014-11-04", "2010-11-02", "2006-11-07", "2002-11-05",
)
_US_ALL_ELECTION_DATES: tuple[str, ...] = tuple(
    sorted(_US_PRESIDENTIAL_ELECTION_DATES + _US_MIDTERM_ELECTION_DATES, reverse=True)
)


def _resolve_trigger_dates(ev_type: str, custom_dates: str | None, today_str: str) -> list[str]:
    """Resolve event-study trigger anchor dates for built-in presets or custom input."""
    if ev_type == "Central Bank Rate Changes":
        from src.data.sync_freshness import get_synced_fomc_dates
        return [str(d) for d in (get_synced_fomc_dates() or []) if str(d)[:10] <= today_str]
    if ev_type == "US Elections (Presidential & Midterm)":
        return [d for d in _US_ALL_ELECTION_DATES if d <= today_str]
    if ev_type == "US Presidential Elections":
        return [d for d in _US_PRESIDENTIAL_ELECTION_DATES if d <= today_str]
    if ev_type == "US Midterm Elections":
        return [d for d in _US_MIDTERM_ELECTION_DATES if d <= today_str]
    if ev_type == "Macro Surprise Peak (>1.5)":
        return [
            d for d in (
                "2023-01-27", "2023-07-14", "2024-01-19", "2024-05-10",
                "2024-10-18", "2025-04-11", "2025-11-07", "2026-04-17", "2026-09-18",
            ) if d <= today_str
        ]
    return [d.strip() for d in (custom_dates or "").split(",") if d.strip() and d.strip()[:10] <= today_str]


def layout():
    initial_content = _build_default_event_study_view()
    return html.Div([
        dbc.Row([
            dbc.Col([
                html.Label("Asset Class"),
                dcc.Dropdown(id="ev-asset-class", options=[
                    {"label": "FX", "value": "FX"},
                    {"label": "Commodities", "value": "Commodities"},
                    {"label": "Equities", "value": "Equities"},
                    {"label": "Rates", "value": "Rates"}
                ], value="FX", className="text-dark mb-3"),
                
                html.Label("Ticker"),
                dcc.Dropdown(id="ev-ticker", options=[{"label": "USDJPY", "value": "USDJPY"}], value="USDJPY", className="text-dark mb-3")
            ], md=4),
            dbc.Col([
                html.Label("Direction"),
                dcc.RadioItems(id="ev-dir", options=[
                    {"label": " Long", "value": "Long"},
                    {"label": " Short", "value": "Short"}
                ], value="Long", className="mb-3", inputStyle={"margin-right": "5px"}),
                
                html.Label("Holding Horizon (Months)"),
                dcc.Slider(id="ev-horizon", min=1, max=6, step=1, value=3, marks={i: str(i) for i in range(1, 7)})
            ], md=4),
            dbc.Col([
                html.Label("Trigger Event Type"),
                dcc.Dropdown(id="ev-type", options=[
                    {"label": "Central Bank Rate Changes", "value": "Central Bank Rate Changes"},
                    {"label": "US Elections (Presidential & Midterm)", "value": "US Elections (Presidential & Midterm)"},
                    {"label": "US Presidential Elections", "value": "US Presidential Elections"},
                    {"label": "US Midterm Elections", "value": "US Midterm Elections"},
                    {"label": "Macro Surprise Peak (>1.5)", "value": "Macro Surprise Peak (>1.5)"},
                    {"label": "Custom Event Dates", "value": "Custom Event Dates"}
                ], value="Central Bank Rate Changes", className="text-dark mb-3"),
                
                html.Div(id="ev-custom-input-container"),
                
                html.Label("Daily Roll pricing Cut", className="mt-2"),
                dcc.Dropdown(id="ev-cut", options=[
                    {"label": "9am_london", "value": "9am_london"},
                    {"label": "4pm_london", "value": "4pm_london"},
                    {"label": "5pm_ny", "value": "5pm_ny"}
                ], value="5pm_ny", className="text-dark mb-3"),

                html.Label("Roll treatment"),
                dcc.Dropdown(id="ev-roll-mode", options=[
                    {"label": "Spot only (no roll)", "value": "none"},
                    {"label": "Canonical market roll (annualized bps)", "value": "canonical_annualized_bps"},
                    {"label": "Manual annualized roll (bps/year)", "value": "manual_annualized_bps"},
                    {"label": "Manual daily roll (bps/calendar day)", "value": "manual_daily_bps"}
                ], value="none", clearable=False, className="text-dark mb-2"),
                html.Label("Manual roll value (bps)"),
                dbc.Input(
                    id="ev-roll-value",
                    type="number",
                    value=None,
                    step=0.1,
                    placeholder="Required only for manual modes",
                    className="mb-1",
                ),
                html.Small(
                    "Roll uses actual calendar-day gaps; requested market roll must be complete.",
                    className="text-muted",
                )
            ], md=4)
        ]),
        
        dbc.Button("🚀 Run Vector Backtest", id="ev-run-btn", color="primary", className="w-100 my-4"),
        
        html.Div(id="ev-results-container", children=initial_content)
    ])

@app.callback(
    [Output("ev-ticker", "options"), Output("ev-ticker", "value")],
    Input("ev-asset-class", "value")
)
def update_tickers(asset_class):
    if asset_class == "FX":
        opts = ["DXY", "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "NZDUSD", "USDSGD", "USDKRW"]
        return [{"label": t, "value": t} for t in opts], "USDJPY"
    elif asset_class == "Commodities":
        opts = ["GOLD", "SILVER", "COPPER", "ALUMINUM", "CO2"]
        return [{"label": t, "value": t} for t in opts], "GOLD"
    elif asset_class == "Rates":
        opts = ["USGG10YR", "USGG2YR", "GT10"]
        return [{"label": t, "value": t} for t in opts], "USGG10YR"
    else:
        opts = ["SPX", "NDX", "NASDAQ", "HSI", "KOSPI"]
        return [{"label": t, "value": t} for t in opts], "SPX"

@app.callback(
    Output("ev-custom-input-container", "children"),
    Input("ev-type", "value")
)
def update_custom_input(event_type):
    return html.Div(
        [
            html.Label("Custom Dates (YYYY-MM-DD, comma separated)"),
            dbc.Textarea(
                id="ev-custom-dates",
                value="2024-09-18, 2025-09-17, 2026-03-18, 2026-09-16",
                className="mb-2",
            ),
        ],
        style={"display": "block" if event_type == "Custom Event Dates" else "none"},
    )


@app.callback(
    Output("ev-roll-value", "disabled"),
    Input("ev-roll-mode", "value"),
)
def toggle_event_manual_roll_value(mode):
    return mode not in {"manual_annualized_bps", "manual_daily_bps"}

def _build_default_event_study_view():
    from datetime import date as _date
    from src.data.sync_freshness import get_synced_fomc_dates
    today_str = _date.today().isoformat()
    trigger_dates = [str(d) for d in (get_synced_fomc_dates() or []) if str(d)[:10] <= today_str]
    dates = trigger_dates[-8:] if trigger_dates else ["2025-12-17", "2026-01-28", "2026-03-18", "2026-05-06", "2026-06-17", "2026-07-29", "2026-09-16", "2026-11-04"]
    try:
        engine = EventStudyEngine()
        res = engine.run_event_study(
            asset_class="FX",
            ticker="USDJPY",
            trigger_dates=dates,
            direction="long",
            holding_months=3,
            roll_time_cut="5pm_ny",
            roll_mode="canonical_annualized_bps",
            simulation_date=_date.today(),
        )
        if res and res.get("success", False) and "results_df" in res:
            return _render_event_study_dom(res, "5pm_ny")
    except Exception:
        pass
    return dbc.Alert(
        "Configure asset class, ticker, trigger dates, and roll treatment above, then click 'Run Vector Backtest'.",
        color="info",
        className="my-3",
    )


def _render_event_study_dom(res, cut="16:30"):
    summary = res["summary"]
    results_df = res["results_df"]
    avg_path = res["avg_path"]
    avg_spot_path = res.get("avg_spot_path", [0.0] * len(avg_path))
    avg_roll_path = res.get("avg_roll_path", [0.0] * len(avg_path))
    std_path = res["std_path"]
    drawdown_path = res["drawdown_path"]
    worst_dd_path = res.get("worst_drawdown_path")
    data_warnings = [
        dbc.Alert(message, color="warning")
        for message in res.get("warnings", [])
    ]
    roll_status = dbc.Alert(
        f"P&L vector status: {res.get('roll_status', 'UNKNOWN')}. "
        f"Roll source: {res.get('roll_source', 'unknown')}. Pricing cut: {res.get('roll_time_cut', cut)}.",
        color="info",
    )
    
    # Build layout
    stat_rows = dbc.Row([
        dbc.Col([html.H6("Total Trades", className="text-muted"), html.H4(f"{summary.get('Total Trades', 0)}")]),
        dbc.Col([html.H6("Win Rate", className="text-muted"), html.H4(f"{summary.get('Hit Rate (%)', 0)}%")]),
        dbc.Col([html.H6("Avg P&L", className="text-muted"), html.H4(f"{summary.get('Average Return (bps)', 0)} bps")]),
        dbc.Col([html.H6("Sharpe", className="text-muted"), html.H4(f"{summary.get('Sharpe Ratio', 0)}")]),
        dbc.Col([html.H6("VaR (95%)", className="text-muted"), html.H4(f"{summary.get('Historical VaR (95%, bps)', 0)} bps")])
    ], className="mb-4")
    
    x_days = list(range(len(avg_path)))
    
    # Mean Path chart
    fig1 = go.Figure()
    y_upper = [avg_path[i] + std_path[i] for i in range(len(avg_path))]
    y_lower = [avg_path[i] - std_path[i] for i in range(len(avg_path))]
    fig1.add_trace(go.Scatter(x=x_days + x_days[::-1], y=y_upper + y_lower[::-1], fill='toself', fillcolor='rgba(0, 210, 255, 0.1)', line=dict(color='rgba(255,255,255,0)'), hoverinfo="skip", name='1 Std Dev'))
    fig1.add_trace(go.Scatter(x=x_days, y=avg_path, mode='lines', line=dict(color='#00d2ff', width=3), name='Mean Return Path'))
    fig1.add_trace(go.Scatter(x=x_days, y=avg_spot_path, mode='lines', line=dict(color='#00ff88', width=1.5, dash='dash'), name='Mean Spot Attribution'))
    fig1.add_trace(go.Scatter(x=x_days, y=avg_roll_path, mode='lines', line=dict(color='#ffd166', width=1.5, dash='dot'), name='Mean Roll Attribution'))
    fig1.update_layout(template="plotly_dark", plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)", xaxis_title="Trading Days", yaxis_title="Total Return (bps)", height=350, margin=dict(l=0, r=0, t=30, b=0))
    
    # Drawdown chart (per-trade realized underwater drawdowns)
    fig2 = go.Figure()
    fig2.add_trace(go.Scatter(x=x_days, y=drawdown_path, fill='tozeroy', fillcolor='rgba(255, 50, 50, 0.15)', line=dict(color='#ff3232', width=2.5), name='Mean Trade Drawdown'))
    if worst_dd_path:
        fig2.add_trace(go.Scatter(x=x_days, y=worst_dd_path, mode='lines', line=dict(color='#ff922b', width=1.5, dash='dash'), name='Worst-Trade Drawdown (MAE)'))
    fig2.update_layout(template="plotly_dark", plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)", xaxis_title="Trading Days", yaxis_title="Trade Underwater Drawdown (bps)", height=350, margin=dict(l=0, r=0, t=30, b=0))
    
    # DataTable for logs
    display_df = results_df.drop(columns=["P&L Path"]) if "P&L Path" in results_df.columns else results_df
    for col in display_df.select_dtypes(include=['float']).columns:
        display_df[col] = display_df[col].round(4)
        
    table = PerspectiveDataTable(
        data=display_df.to_dict('records'), 
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if display_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in display_df.columns
        ],
        style_header={'backgroundColor': '#222222', 'color': 'white'},
        style_cell={'backgroundColor': '#111111', 'color': 'white'},
        page_size=15
    )
    
    return html.Div([
        *data_warnings,
        roll_status,
        html.H4("📊 Performance & Risk Metrics"),
        stat_rows,
        html.Hr(),
        html.H4("📈 Return Profile"),
        dbc.Tabs([
            dbc.Tab(dcc.Graph(figure=fig1), label="Mean Return Path", tab_id="tab-mean-path"),
            dbc.Tab(dcc.Graph(figure=fig2), label="Underwater Drawdowns", tab_id="tab-drawdown")
        ], id="ev-return-tabs", active_tab="tab-mean-path"),
        html.Hr(),
        html.H4("📋 Simulated Trades Blotter"),
        table
    ])


@app.callback(
    Output("ev-results-container", "children"),
    Input("ev-run-btn", "n_clicks"),
    [State("ev-asset-class", "value"), State("ev-ticker", "value"),
     State("ev-dir", "value"), State("ev-horizon", "value"),
     State("ev-type", "value"), State("ev-cut", "value"),
     State("ev-roll-mode", "value"), State("ev-roll-value", "value"),
     State("ev-custom-dates", "value", allow_optional=True)],
    prevent_initial_call=True
)
def run_event_study(n_clicks, asset_class, ticker, direction, horizon, ev_type, cut, roll_mode, roll_value, custom_dates):
    if not n_clicks:
        return dash.no_update

    from datetime import date as _date
    today = _date.today()
    today_str = today.isoformat()
    trigger_dates = _resolve_trigger_dates(ev_type, custom_dates, today_str)
        
    try:
        res = None
        try:
            engine = EventStudyEngine()
            res = engine.run_event_study(
                asset_class=asset_class or "Equities",
                ticker=ticker or "SPX",
                trigger_dates=trigger_dates,
                direction=(direction or "long").lower(),
                holding_months=horizon or 3,
                roll_time_cut=cut or "16:30",
                roll_mode=roll_mode or "none",
                roll_value_bps=roll_value or 0.0,
                simulation_date=today,
            )
        except Exception:
            res = None
        
        if not res or not res.get("success", False) or "results_df" not in res:
            detail_msg = res.get("msg") if isinstance(res, dict) and res.get("msg") else (
                "DataStatus.UNAVAILABLE: Historical market data or trigger events unavailable for the selected parameters. "
                "Please verify database connectivity and parameter bounds."
            )
            return dbc.Alert(
                detail_msg,
                color="warning",
                className="my-3"
            )
            
        return _render_event_study_dom(res, cut)
    except Exception as e:
        return dbc.Alert(f"Event-study execution failed: {e}", color="danger")

