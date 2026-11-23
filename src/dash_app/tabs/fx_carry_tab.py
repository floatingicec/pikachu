import dash
from dash import html, dcc, dash_table
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from src.dash_app.app import app, cache
from src.analytics.engines.fx_carry_engine import FXCarryEngine
from src.dash_app.utils import apply_plotly_theme
from src.data.access.types import DataUnavailableError

@cache.memoize(timeout=300)
def cached_fetch_fx_carry_data():
    return FXCarryEngine.fetch_fx_carry_data()

def _build_initial_figures():
    try:
        df = cached_fetch_fx_carry_data()
    except Exception:
        df = pd.DataFrame()

    bar_fig = go.Figure()
    ts_fig = go.Figure()
    dd_fig = go.Figure()

    if not df.empty and "analysis_date" in df.columns:
        latest = df.loc[df.groupby("pair")["analysis_date"].idxmax()].copy()
        latest = latest.set_index("pair")
        bar_latest = latest.dropna(subset=["carry_zscore"]).sort_values("carry_zscore")
        if not bar_latest.empty:
            colors = ["#00c853" if v >= 0 else "#ff1744" for v in bar_latest["carry_zscore"]]
            bar_fig.add_trace(go.Bar(
                x=bar_latest.index,
                y=bar_latest["carry_zscore"],
                marker_color=colors,
                text=bar_latest["carry_zscore"].round(4),
                textposition="outside",
            ))
            apply_plotly_theme(bar_fig)
            bar_fig.update_layout(
                title="Latest Carry Z-Score by Pair",
                yaxis_title="Carry Z-Score",
                height=350,
                margin=dict(l=40, r=20, t=30, b=40),
            )
            bar_fig.add_hline(y=0, line_dash="solid", line_color="#78909c")

        cutoff = df["analysis_date"].max() - pd.DateOffset(years=1)
        recent = df[df["analysis_date"] >= cutoff].copy()
        if not recent.empty:
            colors = ["#4361ee", "#00d4ff", "#00f5d4", "#ff6b6b", "#ffbe0b",
                      "#a3afbf", "#f72585", "#4cc9f0", "#f8961e", "#90be6d", "#7209b7"]
            for idx, pair in enumerate(FXCarryEngine.PAIRS):
                pair_df = recent[recent["pair"] == pair].dropna(subset=["carry_zscore"])
                if pair_df.empty:
                    continue
                ts_fig.add_trace(go.Scatter(
                    x=pair_df["analysis_date"],
                    y=pair_df["carry_zscore"],
                    mode="lines",
                    name=pair,
                    line=dict(width=1.5, color=colors[idx % len(colors)]),
                ))
            apply_plotly_theme(ts_fig)
            ts_fig.update_layout(
                title="Carry Z-Score Time Series (Last 12 Months)",
                yaxis_title="Carry Z-Score",
                height=400,
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                margin=dict(l=40, r=20, t=30, b=40),
            )
            ts_fig.add_hline(y=0, line_dash="solid", line_color="#78909c")

        pnl = FXCarryEngine.compute_basket_pnl(df)
        if not pnl.empty:
            dd_df = FXCarryEngine.compute_drawdowns(pnl)
            dd_fig.add_trace(go.Scatter(
                x=dd_df.index,
                y=dd_df["cumulative_pnl"],
                mode="lines",
                name="Cumulative P&L",
                line=dict(color="#4361ee", width=2),
            ))
            dd_fig.add_trace(go.Scatter(
                x=dd_df.index,
                y=dd_df["drawdown"],
                mode="lines",
                name="Drawdown",
                line=dict(color="#ff1744", width=1),
                fill="tozeroy",
                fillcolor="rgba(255, 23, 68, 0.15)",
            ))
            apply_plotly_theme(dd_fig)
            dd_fig.update_layout(
                title="Carry Trade Drawdown (Long Top-3 / Short Bottom-3)",
                yaxis_title="Cumulative Z-Score P&L",
                height=400,
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                margin=dict(l=40, r=20, t=30, b=40),
            )

    return bar_fig, ts_fig, dd_fig

def layout():
    init_status, init_kpis, bar_fig, ts_fig, dd_fig, table_el = update_fx_carry(0, True)
    return html.Div([
        html.H3("FX Carry Model"),
        html.P("Carry analysis, z-score monitor, and carry trade drawdown tracking from the fx_carry_analysis table"),
        html.Hr(),
        dbc.Button("Refresh Data", id="fx-carry-refresh", color="primary", className="mb-3"),
        dcc.Store(id="fx-carry-load-trigger", data=True),
        html.Div(id="fx-carry-status-msg", children=init_status, className="mb-3"),
        
        html.H4("Key Metrics"),
        html.Div(id="fx-carry-kpi-container", children=init_kpis, className="row mb-4"),
        html.Hr(),
        
        html.Div([
            html.Div([dcc.Graph(id="fx-carry-zscore-bar", figure=bar_fig)], className="col-md-6"),
            html.Div([dcc.Graph(id="fx-carry-zscore-ts", figure=ts_fig)], className="col-md-6"),
        ], className="row mb-4"),
        
        html.Hr(),
        dcc.Graph(id="fx-carry-drawdown-chart", figure=dd_fig, className="mb-4"),
        
        html.Hr(),
        html.H4("Full Data Table"),
        html.Div(id="fx-carry-table-container", children=table_el)
    ])

@app.callback(
    [
        Output("fx-carry-status-msg", "children"),
        Output("fx-carry-kpi-container", "children"),
        Output("fx-carry-zscore-bar", "figure"),
        Output("fx-carry-zscore-ts", "figure"),
        Output("fx-carry-drawdown-chart", "figure"),
        Output("fx-carry-table-container", "children")
    ],
    [Input("fx-carry-refresh", "n_clicks"),
     Input("fx-carry-load-trigger", "data")]
)
def update_fx_carry(n_clicks, load_trigger):
    try:
        df = cached_fetch_fx_carry_data()
    except Exception as exc:
        message = (
            f"FX carry data is unavailable from the unified DAO ({exc})."
        )
        return (
            dbc.Alert(message, color="warning"),
            [],
            _init_bar,
            _init_ts,
            _init_dd,
            html.Div(),
        )
    
    if df.empty:
        return dbc.Alert("No data available in fx_carry_analysis table.", color="warning"), [], _init_bar, _init_ts, _init_dd, html.Div()
    
    status_msg = dbc.Alert(f"Loaded {len(df):,} rows across {df['pair'].nunique()} pairs (latest: {df['analysis_date'].max().date()})", color="success")
    
    # 1. KPI Cards
    latest = df.loc[df.groupby("pair")["analysis_date"].idxmax()].copy()
    latest = latest.set_index("pair")
    
    for pair in FXCarryEngine.PAIRS:
        if pair not in latest.index:
            continue
        pair_df = df[df["pair"] == pair]["carry_bps"].dropna()
        if len(pair_df) < 21:
            continue
        rolled_std = pair_df.diff().rolling(21).std().dropna()
        carry_vol = rolled_std.iloc[-1] if not rolled_std.empty else None
        latest.loc[pair, "vol_adj_carry_ratio"] = (
            latest.loc[pair, "carry_bps"] / carry_vol if carry_vol is not None and pd.notna(carry_vol) and carry_vol != 0 else None
        )
        
    kpi_cards = []
    for pair in FXCarryEngine.PAIRS:
        if pair not in latest.index:
            continue
        row = latest.loc[pair]
        carry = row.get("carry_bps")
        vol_adj = row.get("vol_adj_carry_ratio")
        carry_str = f"{carry:.1f}" if pd.notna(carry) else "—"
        delta_str = f"vol-adj: {vol_adj:.2f}" if pd.notna(vol_adj) else ""
        
        card = html.Div(
            dbc.Card([
                dbc.CardBody([
                    html.H5(pair, className="card-title"),
                    html.H3(carry_str, className="card-text text-primary"),
                    html.Small(delta_str, className="text-muted")
                ])
            ]),
            className="col-md-3 mb-3"
        )
        kpi_cards.append(card)

    # 2. Z-Score Bar Chart
    bar_latest = latest.dropna(subset=["carry_zscore"]).sort_values("carry_zscore")
    bar_fig = go.Figure()
    if not bar_latest.empty:
        colors = ["#00c853" if v >= 0 else "#ff1744" for v in bar_latest["carry_zscore"]]
        bar_fig.add_trace(go.Bar(
            x=bar_latest.index,
            y=bar_latest["carry_zscore"],
            marker_color=colors,
            text=bar_latest["carry_zscore"].round(4),
            textposition="outside",
        ))
        apply_plotly_theme(bar_fig)
        bar_fig.update_layout(
            title="Latest Carry Z-Score by Pair",
            yaxis_title="Carry Z-Score",
            height=350,
            margin=dict(l=40, r=20, t=30, b=40),
            plot_bgcolor='rgba(0,0,0,0)',
            paper_bgcolor='rgba(0,0,0,0)'
        )
        bar_fig.add_hline(y=0, line_dash="solid", line_color="#78909c")

    # 3. Z-Score Time Series
    ts_fig = go.Figure()
    cutoff = df["analysis_date"].max() - pd.DateOffset(years=1)
    recent = df[df["analysis_date"] >= cutoff].copy()
    if not recent.empty:
        colors = ["#4361ee", "#00d4ff", "#00f5d4", "#ff6b6b", "#ffbe0b",
                  "#a3afbf", "#f72585", "#4cc9f0", "#f8961e", "#90be6d", "#7209b7"]
        for idx, pair in enumerate(FXCarryEngine.PAIRS):
            pair_df = recent[recent["pair"] == pair].dropna(subset=["carry_zscore"])
            if pair_df.empty:
                continue
            ts_fig.add_trace(go.Scatter(
                x=pair_df["analysis_date"],
                y=pair_df["carry_zscore"],
                mode="lines",
                name=pair,
                line=dict(width=1.5, color=colors[idx % len(colors)]),
            ))
        apply_plotly_theme(ts_fig)
        ts_fig.update_layout(
            title="Carry Z-Score Time Series (Last 12 Months)",
            yaxis_title="Carry Z-Score",
            height=400,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            margin=dict(l=40, r=20, t=30, b=40),
            plot_bgcolor='rgba(0,0,0,0)',
            paper_bgcolor='rgba(0,0,0,0)'
        )
        ts_fig.add_hline(y=0, line_dash="solid", line_color="#78909c")

    # 4. Drawdown Chart
    dd_fig = go.Figure()
    pnl = FXCarryEngine.compute_basket_pnl(df)
    if not pnl.empty:
        dd_df = FXCarryEngine.compute_drawdowns(pnl)
        dd_fig.add_trace(go.Scatter(
            x=dd_df.index,
            y=dd_df["cumulative_pnl"],
            mode="lines",
            name="Cumulative P&L",
            line=dict(color="#4361ee", width=2),
        ))
        dd_fig.add_trace(go.Scatter(
            x=dd_df.index,
            y=dd_df["drawdown"],
            mode="lines",
            name="Drawdown",
            line=dict(color="#ff1744", width=1),
            fill="tozeroy",
            fillcolor="rgba(255, 23, 68, 0.15)",
        ))
        apply_plotly_theme(dd_fig)
        dd_fig.update_layout(
            title="Carry Trade Drawdown (Long Top-3 / Short Bottom-3)",
            yaxis_title="Cumulative Z-Score P&L",
            height=400,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            margin=dict(l=40, r=20, t=30, b=40),
            plot_bgcolor='rgba(0,0,0,0)',
            paper_bgcolor='rgba(0,0,0,0)'
        )

    # 5. Data Table
    display = df.sort_values(["analysis_date", "pair"], ascending=[False, True])
    display["analysis_date"] = display["analysis_date"].dt.strftime("%Y-%m-%d")
    table = dash_table.DataTable(
        data=display.head(100).to_dict("records"),
        columns=[{"name": col, "id": col} for col in display.columns],
        page_size=15,
        style_table={"overflowX": "auto"},
        style_header={"backgroundColor": "#2c3e50", "color": "white", "fontWeight": "bold"},
        style_cell={"textAlign": "center", "padding": "5px"},
        style_data_conditional=[
            {
                "if": {"row_index": "odd"},
                "backgroundColor": "#f8f9fa"
            }
        ]
    )
    
    return status_msg, kpi_cards, bar_fig, ts_fig, dd_fig, table
