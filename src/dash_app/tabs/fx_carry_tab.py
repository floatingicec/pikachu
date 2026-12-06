import dash
from dash import html, dcc
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from src.dash_app.app import app, cache
from src.dash_app.components.ag_grid import create_ag_grid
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
                title="Carry Trade Cumulative Total Return & Drawdown (Lagged Long Top-3 / Short Bottom-3)",
                yaxis_title="Cumulative Return / Drawdown (%)",
                height=400,
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                margin=dict(l=40, r=20, t=55, b=40),
            )

    return bar_fig, ts_fig, dd_fig

def layout():
    init_status, init_kpis, bar_fig, ts_fig, dd_fig, table_el = update_fx_carry(0, True)
    return html.Div([
        html.H3("FX Carry Model"),
        html.P("CIP-implied 3M forward carry (bps p.a.), carry-to-vol efficiency, and lagged Long Top-3 / Short Bottom-3 realized drawdown", className="text-muted"),
        html.Hr(),
        dbc.Button("Refresh Data", id="fx-carry-refresh", color="primary", className="mb-3"),
        dcc.Store(id="fx-carry-load-trigger", data=True),
        html.Div(id="fx-carry-status-msg", children=init_status, className="mb-3"),
        
        html.H4("Key Metrics (Annualized Carry bps & Carry/Vol Ratio)"),
        html.Div(id="fx-carry-kpi-container", children=init_kpis, className="row mb-4"),
        html.Hr(),
        
        html.Div([
            html.Div([dcc.Graph(id="fx-carry-zscore-bar", figure=bar_fig)], className="col-md-6"),
            html.Div([dcc.Graph(id="fx-carry-zscore-ts", figure=ts_fig)], className="col-md-6"),
        ], className="row mb-4"),
        
        html.Hr(),
        dcc.Graph(id="fx-carry-drawdown-chart", figure=dd_fig, className="mb-4"),
        
        html.Hr(),
        html.H4("FX Carry & 3M Forward Ladder / History"),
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
            go.Figure(),
            go.Figure(),
            go.Figure(),
            html.Div(),
        )
    
    if df.empty:
        return dbc.Alert("No data available in daily_prices or fx_carry_analysis.", color="warning"), [], go.Figure(), go.Figure(), go.Figure(), html.Div()
    
    pts_as_of = str(df["pts_as_of"].max()) if "pts_as_of" in df.columns and df["pts_as_of"].notna().any() else str(df["analysis_date"].max().date())
    pnl = FXCarryEngine.compute_basket_pnl(df)
    dd_df = FXCarryEngine.compute_drawdowns(pnl) if not pnl.empty else pd.DataFrame()
    max_dd = float(dd_df["drawdown"].min()) if not dd_df.empty else 0.0
    status_msg = dbc.Alert(
        f"Loaded {len(df):,} rows across {df['pair'].nunique()} pairs | Spot As-Of: {df['analysis_date'].max().date()} | "
        f"3M Swap Pts As-Of: {pts_as_of} | Lagged Top-3/Bot-3 Max DD: {max_dd:.2f}%",
        color="success",
    )
    
    # 1. KPI Cards
    latest = df.loc[df.groupby("pair")["analysis_date"].idxmax()].copy()
    latest = latest.set_index("pair")
    
    for pair in FXCarryEngine.PAIRS:
        if pair not in latest.index:
            continue
        if "vol_adj_carry_ratio" in latest.columns and pd.notna(latest.loc[pair, "vol_adj_carry_ratio"]):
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
        carry_str = f"{carry:+.1f} bps" if pd.notna(carry) else "—"
        carry_cls = "text-success" if pd.notna(carry) and float(carry) >= 0 else "text-danger"
        spot_v = row.get("spot_close")
        pts_v = row.get("pts_3m")
        sub_parts = []
        if pd.notna(vol_adj):
            sub_parts.append(f"Carry/Vol: {vol_adj:+.2f}")
        if pd.notna(spot_v) and pd.notna(pts_v):
            sub_parts.append(f"Spot: {spot_v:.4g} | 3M: {pts_v:+.2f}p")
        delta_str = " | ".join(sub_parts)
        
        card = html.Div(
            dbc.Card([
                dbc.CardBody([
                    html.H5(pair, className="card-title"),
                    html.H3(carry_str, className=f"card-text {carry_cls}"),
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
            title="Carry Trade Cumulative Total Return & Drawdown (Lagged Long Top-3 / Short Bottom-3)",
            yaxis_title="Cumulative Return / Drawdown (%)",
            height=400,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            margin=dict(l=40, r=20, t=55, b=40),
            plot_bgcolor='rgba(0,0,0,0)',
            paper_bgcolor='rgba(0,0,0,0)'
        )

    # 5. Latest Ladder + Recent History Data Table
    display = df.sort_values(["analysis_date", "pair"], ascending=[False, True]).copy()
    display["analysis_date"] = pd.to_datetime(display["analysis_date"]).dt.strftime("%Y-%m-%d")
    table = create_ag_grid(
        display.head(100),
        title="FX Carry Ladder & Recent History",
        height=440,
        page_size=15,
        floating_filter=True,
        quick_filter=True,
        pin_left=("analysis_date", "pair") if {"analysis_date", "pair"}.issubset(display.columns) else (),
        pnl_cols=tuple(c for c in display.columns if any(k in str(c).lower() for k in ("carry", "pnl", "ret", "z_score", "spread", "sharpe"))),
        csv_filename="fx_carry_ladder.csv",
    )
    
    return status_msg, kpi_cards, bar_fig, ts_fig, dd_fig, table
