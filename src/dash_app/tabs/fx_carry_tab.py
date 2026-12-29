import dash
from dash import html, dcc
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from src.dash_app.app import app, cache
from src.dash_app.components.ag_grid import create_ag_grid
from src.dash_app.components.factor_basket_lab_view import (
    build_factor_basket_lab_layout,
    register_factor_basket_lab_callbacks,
)
from src.dash_app.components.tv_chart import build_line_records, create_tv_chart
from src.analytics.engines.fx_carry_engine import FXCarryEngine
from src.core.copilot_commands import DESK_COMMAND_SPECS, consume_copilot_page_command
from src.dash_app.utils import apply_plotly_theme
from src.data.access.types import DataUnavailableError

@cache.memoize(timeout=300)
def cached_fetch_fx_carry_data():
    try:
        from src.data.access.materialized_views import (
            VIEW_FX_CARRY,
            df_to_payload,
            get_default_materialized_store,
            payload_to_df,
        )
        store = get_default_materialized_store()
        if store is not None:
            rec = store.load_latest_view(VIEW_FX_CARRY)
            if rec is not None and isinstance(rec.payload, dict):
                df_cached = payload_to_df(rec.payload.get("frame"))
                if not df_cached.empty:
                    if "analysis_date" in df_cached.columns:
                        df_cached["analysis_date"] = pd.to_datetime(df_cached["analysis_date"], errors="coerce")
                    return df_cached
    except Exception:
        store = None
    df = FXCarryEngine.fetch_fx_carry_data()
    try:
        if store is not None and isinstance(df, pd.DataFrame) and not df.empty:
            store.save_view(VIEW_FX_CARRY, {"frame": df_to_payload(df)}, ttl_seconds=43_200)
    except Exception:
        pass
    return df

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
    init_status = dbc.Alert("Loading live FX carry & 3M forward ladder from Unified DAO...", color="secondary", className="py-2 small")
    init_kpis = []
    bar_fig = go.Figure()
    ts_fig = go.Figure()
    dd_fig = html.Div()
    table_el = html.Div()

    overview_view = html.Div([
        dbc.Button("Refresh Data", id="fx-carry-refresh", color="primary", className="mb-3 mt-3"),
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
        html.Div(id="fx-carry-drawdown-container", children=dd_fig, className="mb-4"),

        html.Hr(),
        html.H4("FX Carry & 3M Forward Ladder / History"),
        html.Div(id="fx-carry-table-container", children=table_el),
    ])

    lab_view = html.Div(
        build_factor_basket_lab_layout("fx-fbl", default_asset_class="FX"),
        className="pt-3",
    )

    return html.Div([
        html.H3("FX Carry Model & Factor Basket Lab"),
        html.P("CIP-implied 3M forward carry (bps p.a.), carry-to-vol efficiency, lagged carry drawdown, and multi-asset Citi ToT / Carry factor research lab", className="text-muted"),
        html.Hr(),
        html.Div(id="fx-carry-copilot-focus-banner", className="mb-2"),
        dbc.Tabs(
            [
                dbc.Tab(label="💱 Overview & Live Carry", tab_id="fx-carry-overview-tab", children=[overview_view]),
                dbc.Tab(label="🧪 Factor & Carry Basket Lab", tab_id="fx-carry-lab-tab", children=[lab_view]),
            ],
            id="fx-carry-main-tabs",
            active_tab="fx-carry-overview-tab",
        ),
    ])


register_factor_basket_lab_callbacks(app, "fx-fbl")


@app.callback(
    Output("fx-carry-main-tabs", "active_tab"),
    Output("fx-carry-copilot-focus-banner", "children"),
    [Input("copilot-page-command", "data"), Input("url", "pathname")],
    prevent_initial_call=True,
)
def apply_fx_carry_copilot_command(cmd, pathname):
    """Apply typed Copilot focus command (subtab, pair, lookback_days) on /fx-carry."""
    norm_path = str(pathname or "").strip().lower().rstrip("/") or "/"
    if norm_path != "/fx-carry":
        return dash.no_update, dash.no_update
    parsed = consume_copilot_page_command(cmd, "/fx-carry")
    if parsed is None:
        return dash.no_update, dash.no_update
    subtab = parsed.get("subtab")
    tab_val = subtab if subtab in DESK_COMMAND_SPECS["/fx-carry"]["subtabs"] else dash.no_update
    params = parsed.get("params") or {}
    parts = []
    if params.get("pair"):
        parts.append(f"Pair {params['pair']}")
    if params.get("lookback_days") is not None:
        parts.append(f"Lookback {params['lookback_days']}D")
    banner = (
        dbc.Alert(
            f"Copilot Focus: {' · '.join(parts)}",
            color="dark",
            className="py-1 px-3 mb-0 small border border-info",
        )
        if parts
        else dash.no_update
    )
    return tab_val, banner

@app.callback(
    [
        Output("fx-carry-status-msg", "children"),
        Output("fx-carry-kpi-container", "children"),
        Output("fx-carry-zscore-bar", "figure"),
        Output("fx-carry-zscore-ts", "figure"),
        Output("fx-carry-drawdown-container", "children"),
        Output("fx-carry-table-container", "children")
    ],
    [Input("fx-carry-refresh", "n_clicks"),
     Input("fx-carry-load-trigger", "data")]
)
def update_fx_carry(n_clicks, load_trigger):
    if n_clicks:
        try:
            cache.delete_memoized(cached_fetch_fx_carry_data)
            from src.data.access.materialized_views import VIEW_FX_CARRY, get_default_materialized_store
            store = get_default_materialized_store()
            if store is not None:
                store.invalidate_view(VIEW_FX_CARRY)
        except Exception:
            pass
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
            html.Div(),
            html.Div(),
        )
    
    if df.empty:
        return dbc.Alert("No data available in daily_prices or fx_carry_analysis.", color="warning"), [], go.Figure(), go.Figure(), html.Div(), html.Div()
    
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

    # 4. Cumulative Total Return & Underwater Drawdown (TradingView Canvas)
    dd_node = dbc.Alert("Basket P&L history unavailable for drawdown chart.", color="secondary")
    if not pnl.empty and not dd_df.empty:
        dd_dates = pd.to_datetime(dd_df.index).strftime("%Y-%m-%d").tolist()
        cum_vals = [round(float(v), 3) if pd.notna(v) else None for v in dd_df["cumulative_pnl"]]
        draw_vals = [round(float(v), 3) if pd.notna(v) else 0.0 for v in dd_df["drawdown"]]
        hist_rows = [
            {"time": t, "value": dv, "color": "rgba(239, 68, 68, 0.50)" if dv < 0 else "rgba(148, 163, 184, 0.14)"}
            for t, dv in zip(dd_dates, draw_vals)
        ]
        bar_meta = {t: {"dd": round(dv, 2)} for t, dv in zip(dd_dates, draw_vals)}
        peak_val = float(dd_df["cumulative_pnl"].max()) if dd_df["cumulative_pnl"].notna().any() else 0.0
        dd_price_lines = [
            {"price": 0.0, "color": "#64748b", "title": "ZERO", "lineWidth": 1, "lineStyle": 2},
        ]
        if peak_val > 0.05:
            dd_price_lines.append({"price": peak_val, "color": "#22c55e", "title": "PEAK", "lineWidth": 1, "lineStyle": 2})
        dd_node = create_tv_chart(
            id="fx-carry-tv-chart",
            title="Carry Basket Cumulative Total Return (%) & Underwater Drawdown",
            subtitle="Lagged Long Top-3 / Short Bottom-3",
            badge_text="TRADINGVIEW CANVAS",
            height=410,
            area_data=build_line_records(dd_dates, cum_vals),
            default_mode="area",
            histogram={"name": "Drawdown %", "data": hist_rows, "topMargin": 0.74, "bottomMargin": 0.0, "priceScaleId": "fx_dd"},
            price_lines=dd_price_lines,
            bar_meta=bar_meta,
            precision=2,
            min_move=0.01,
            show_sma_toggle=True,
            default_sma=False,
            default_range="1Y" if len(dd_dates) > 260 else "ALL",
            png_filename="fx_carry_cumulative_return_dd.png",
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
    
    return status_msg, kpi_cards, bar_fig, ts_fig, dd_node, table
