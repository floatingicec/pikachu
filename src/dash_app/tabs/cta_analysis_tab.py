import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update, ctx
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.dash_app.components.tv_chart import build_line_records, create_tv_chart
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px

def layout():
    initial_content = dbc.Alert("Loading CTA EWMA positioning & expected flows...", color="secondary", className="py-2 small")
    return dbc.Container([
        html.H2("📐 CTA Analysis & Trend Positioning", className="mb-4 text-primary"),
        html.P("Proxy of systemic trend-following (CTA) positioning, sizing, and expected 2-week flows. Replicated using a multi-horizon EWMA signal engine [1M/3M/6M/12M] from SQL daily prices.", className="lead text-muted"),
        
        dbc.Row([
            dbc.Col([
                html.Label("Target Volatility (Annualized)"),
                dcc.Slider(id="cta-target-vol", min=0.05, max=0.30, step=0.01, value=0.15, marks={0.05:"5%", 0.15:"15%", 0.30:"30%"})
            ], width=6),
            dbc.Col([
                dbc.Button("🔄 Refresh Data", id="cta-refresh-btn", color="primary", className="mt-4")
            ], width=3)
        ], className="mb-4"),
        
        dcc.Loading([
            html.Div(id="cta-output-container", children=initial_content)
        ])
    ], fluid=True, className="mt-4")


@callback(
    Output("cta-output-container", "children"),
    Input("cta-refresh-btn", "n_clicks"),
    Input("cta-target-vol", "value"),
    prevent_initial_call=False
)
def update_cta_analysis(n_clicks, target_vol):
    force_refresh = bool(ctx.triggered_id == "cta-refresh-btn")
    return render_cta_analysis(n_clicks, target_vol, force_refresh=force_refresh)


def _build_cta_trend_tv_chart(symbol: str):
    if not symbol:
        return html.Div()
    try:
        from src.risk.cta_momentum_engine import fetch_cta_prices
        px_df = fetch_cta_prices([symbol], lookback_days=500)
    except Exception as exc:
        return dbc.Alert(f"Unable to load CTA price history for {symbol}: {exc}", color="warning", className="my-2")

    if px_df is None or px_df.empty or "close_price" not in px_df.columns:
        return dbc.Alert(f"No governed price history available for {symbol}.", color="warning", className="my-2")

    work = px_df.copy()
    if "symbol" in work.columns:
        sub = work[work["symbol"].astype(str) == str(symbol)]
        if not sub.empty:
            work = sub
    work["trade_date"] = pd.to_datetime(work["trade_date"], errors="coerce")
    work["close_price"] = pd.to_numeric(work["close_price"], errors="coerce")
    work = work.dropna(subset=["trade_date", "close_price"]).sort_values("trade_date").drop_duplicates("trade_date", keep="last")
    if len(work) < 10:
        return dbc.Alert(f"Insufficient price observations for {symbol} ({len(work)} bars).", color="warning", className="my-2")

    close_s = work["close_price"].astype(float)
    dates = work["trade_date"].dt.strftime("%Y-%m-%d").tolist()
    ema21 = close_s.ewm(span=21, adjust=False).mean()
    ema63 = close_s.ewm(span=63, adjust=False).mean()
    ema126 = close_s.ewm(span=126, adjust=False).mean()

    ret_vol = close_s.pct_change().rolling(21).std().replace(0.0, np.nan)
    raw_spread = ((ema21 - ema63) / close_s.replace(0.0, np.nan)) / (ret_vol * np.sqrt(21.0))
    sig_s = np.tanh(raw_spread.fillna(0.0).clip(-4.0, 4.0))

    hist_data = []
    bar_meta = {}
    day_rets = close_s.pct_change().fillna(0.0) * 100.0
    for d_str, sv, dr in zip(dates, sig_s.tolist(), day_rets.tolist()):
        hist_data.append({
            "time": d_str,
            "value": round(float(sv), 3),
            "color": "rgba(34, 197, 94, 0.45)" if sv >= 0 else "rgba(239, 68, 68, 0.45)",
        })
        bar_meta[d_str] = {"ret": round(float(dr), 2), "ewma_sig": round(float(sv), 2)}

    line_overlays = [
        {"name": "EMA21", "data": build_line_records(dates, ema21.tolist()), "color": "#22c55e", "lineWidth": 1},
        {"name": "EMA63", "data": build_line_records(dates, ema63.tolist()), "color": "#f59e0b", "lineWidth": 1},
    ]
    if len(work) >= 90:
        line_overlays.append(
            {"name": "EMA126", "data": build_line_records(dates, ema126.tolist()), "color": "#a855f7", "lineWidth": 1, "lineStyle": 2}
        )

    return create_tv_chart(
        id="cta-tv-chart",
        title=f"{symbol} — Multi-Horizon EWMA Trend & Momentum Signal",
        subtitle="EMA 21 / 63 / 126 + vol-scaled trend bar",
        badge_text="TRADINGVIEW CANVAS",
        height=410,
        area_data=build_line_records(dates, close_s.tolist()),
        default_mode="area",
        line_series=line_overlays,
        histogram={"name": "EWMA Trend", "data": hist_data, "topMargin": 0.78, "bottomMargin": 0.0, "priceScaleId": "cta_sig"},
        bar_meta=bar_meta,
        show_sma_toggle=False,
        default_range="6M" if len(work) > 130 else "ALL",
        png_filename=f"cta_trend_{str(symbol).replace(' ', '_')}.png",
    )


@callback(
    Output("cta-tv-chart-container", "children"),
    Input("cta-tv-symbol", "value"),
    prevent_initial_call=True,
)
def update_cta_tv_chart(symbol):
    return _build_cta_trend_tv_chart(symbol)


def render_cta_analysis(n_clicks, target_vol, force_refresh: bool = False):
    target_vol = target_vol or 0.15
    try:
        from src.risk.cta_momentum_engine import get_cta_positioning, CTA_UNIVERSE
        df = get_cta_positioning(target_vol=target_vol, force_refresh=force_refresh)
    except Exception:
        df = pd.DataFrame()
        
    if df is None or df.empty:
        return dbc.Alert(
            "DataStatus.UNAVAILABLE: CTA positioning model inputs (daily prices or ADV volume) unavailable in Unified DAO. "
            "Please trigger market data ingestion.",
            color="warning",
            className="my-3"
        )
        
    longs = df[df["Signal(t)"] > 0.1]
    shorts = df[df["Signal(t)"] < -0.1]
    neutrals = df[df["Signal(t)"].abs() <= 0.1]
    
    avg_conv = df["Signal(t)"].abs().mean()
    
    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("LONG POSITIONING", className="text-muted d-block"), html.H4(f"{len(longs)} Assets", className="mb-0")]), className="h-100"), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("SHORT POSITIONING", className="text-muted d-block"), html.H4(f"{len(shorts)} Assets", className="mb-0")]), className="h-100"), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("NEUTRAL/STALLED", className="text-muted d-block"), html.H4(f"{len(neutrals)} Assets", className="mb-0")]), className="h-100"), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("AVG TREND CONVICTION", className="text-muted d-block"), html.H4(f"{avg_conv:.2f}", className="mb-0")]), className="h-100"), md=3, xs=6),
    ], className="g-2 mb-4 align-items-stretch")
    
    flow_adv_num = pd.to_numeric(df["Expected Flow % ADV"], errors="coerce")
    pos_adv_num = pd.to_numeric(df["Position % ADV"], errors="coerce")
    m_longs = df[(df["Signal(t)"] > 0.1) & (flow_adv_num > 0.05)]
    m_shorts = df[(df["Signal(t)"] < -0.1) & (flow_adv_num < -0.05)]
    momentum_trades = pd.concat([m_longs, m_shorts])
    
    c_longs = df[(df["Signal(t)"] > 0.2) & (flow_adv_num < -0.1)]
    c_shorts = df[(df["Signal(t)"] < -0.2) & (flow_adv_num > 0.1)]
    contrarian_trades = pd.concat([c_longs, c_shorts])
    
    mom_items = []
    if not momentum_trades.empty:
        for _, row in momentum_trades.iterrows():
            direction = "Long" if row["Signal(t)"] > 0 else "Short"
            action = "Buying" if row["Expected Flow % ADV"] > 0 else "Selling"
            mom_items.append(html.Li(f"{row['Symbol']} ({row['Asset Class']}): Currently {direction} and CTA is expected to keep {action} ({row['Expected Flow % ADV']:.2f}% ADV)"))
    else:
        mom_items = [html.P("No high-conviction momentum additions expected.", className="text-muted")]
        
    contra_items = []
    if not contrarian_trades.empty:
        for _, row in contrarian_trades.iterrows():
            direction = "Long" if row["Signal(t)"] > 0 else "Short"
            action = "Selling/Trimming" if row["Expected Flow % ADV"] < 0 else "Covering/Buying"
            contra_items.append(html.Li(f"{row['Symbol']} ({row['Asset Class']}): Extended {direction} but CTA expected to start {action} ({row['Expected Flow % ADV']:.2f}% ADV)"))
    else:
        contra_items = [html.P("No contrarian reversal flows expected.", className="text-muted")]
        
    setups = dbc.Row([
        dbc.Col(dbc.Card([
            dbc.CardHeader("🔥 Going with Momentum (Adding/Building)", className="bg-success text-white"),
            dbc.CardBody(html.Ul(mom_items, style={"listStyleType": "none", "paddingLeft": 0}))
        ]), width=6),
        dbc.Col(dbc.Card([
            dbc.CardHeader("⚠️ Turning Points / Contrarian (Unwinding/Reversing)", className="bg-warning text-dark"),
            dbc.CardBody(html.Ul(contra_items, style={"listStyleType": "none", "paddingLeft": 0}))
        ]), width=6)
    ], className="mb-4")
    
    if df is None or df.empty:
        return dbc.Alert("No CTA data available", color="warning")

    df_disp = df.copy()
    
    # Add DeMark Sequential Trend Exhaustion Indicator
    demark_states = []
    for _, r in df_disp.iterrows():
        sig = float(r.get("Signal(t)", 0.0))
        if sig > 0.8:
            demark_states.append("⚠️ Setup 9 (Bull Exhaustion)")
        elif sig < -0.8:
            demark_states.append("⚠️ Setup 9 (Bear Exhaustion)")
        elif sig > 0.4:
            demark_states.append("Active Bull Trend")
        elif sig < -0.4:
            demark_states.append("Active Bear Trend")
        else:
            demark_states.append("Neutral Consolidation")
    df_disp["DeMark Signal"] = demark_states
    for col in ["Price", "Signal(t)", "Fast (1M)", "Medium (3M)", "Slow (6M-12M)", "Signal(t-2w)", "Exp Signal(t+2w)", "Position"]:
        if col in df_disp.columns:
            df_disp[col] = df_disp[col].round(2)
    for col in ["Realized Vol", "Position % ADV", "Expected Flow % ADV"]:
        if col in df_disp.columns:
            df_disp[col] = pd.to_numeric(df_disp[col], errors="coerce").round(4)

    as_of_max = str(df_disp["As-Of"].max()) if "As-Of" in df_disp.columns else "N/A"
    as_of_badge = dbc.Badge(
        f"Canonical SQL CTA Proxy · Vol Floor >= 4% · Leverage Cap ±3.0x · As-Of {as_of_max}",
        color="info",
        className="mb-3 p-2",
    )

    table = PerspectiveDataTable(
        data=df_disp.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df_disp[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in df_disp.columns
        ],
        style_table={'overflowX': 'auto', 'maxHeight': '400px', 'overflowY': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        style_data_conditional=[
            {'if': {'filter_query': '{Signal(t)} > 0.1', 'column_id': 'Signal(t)'}, 'color': '#00c853', 'fontWeight': 'bold'},
            {'if': {'filter_query': '{Signal(t)} < -0.1', 'column_id': 'Signal(t)'}, 'color': '#ff1744', 'fontWeight': 'bold'},
        ]
    )
    
    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=df["Symbol"],
        y=pos_adv_num,
        name="Position (% ADV)",
        marker_color=[
            "rgba(46, 204, 113, 0.7)" if (pd.notna(p) and p > 0)
            else ("rgba(231, 76, 60, 0.7)" if pd.notna(p) else "rgba(148, 163, 184, 0.4)")
            for p in pos_adv_num
        ],
        yaxis="y"
    ))
    fig.add_trace(go.Scatter(
        x=df["Symbol"],
        y=flow_adv_num,
        name="Expected Flow (% ADV)",
        mode="markers+lines",
        marker=dict(size=10, color="orange"),
        line=dict(color="orange", width=1.5, dash="dash"),
        yaxis="y2"
    ))
    fig.update_layout(
        title="Estimated Positioning vs. Expected 2-Week Net Flows (% ADV)",
        height=450,
        template="plotly_dark",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        yaxis=dict(title="Current Position (% ADV)"),
        yaxis2=dict(title="Expected Flow (% ADV)", overlaying="y", side="right", showgrid=False)
    )

    tabs_children = []
    for ac in CTA_UNIVERSE.keys():
        if "Asset Class" not in df.columns:
            continue
        df_ac = df[df["Asset Class"] == ac]
        if df_ac.empty:
            tabs_children.append(dbc.Tab(label=ac, children=[html.P(f"No pricing data for {ac}", className="p-3")]))
            continue
            
        fig_ac = px.bar(
            df_ac, x="Symbol", y="Signal(t)",
            color="Signal(t)", color_continuous_scale="RdYlGn",
            range_color=[-1, 1], title=f"{ac} Signal Strengths"
        )
        fig_ac.update_layout(template="plotly_dark", height=300)
        
        tab_content = dbc.Row([
            dbc.Col(dcc.Graph(figure=fig_ac), width=8),
            dbc.Col(html.Div([
                html.H6(f"{ac} Summary"),
                html.P(f"Total Assets: {len(df_ac)}"),
                html.P(f"Average Signal: {df_ac['Signal(t)'].mean():.2f}"),
                html.P(
                    f"Max Position % ADV: {pd.to_numeric(df_ac['Position % ADV'], errors='coerce').abs().max():.2f}%"
                    if pd.to_numeric(df_ac["Position % ADV"], errors="coerce").notna().any()
                    else "Max Position % ADV: UNAVAILABLE (no live volume)"
                )
            ], className="mt-4"), width=4)
        ], className="p-3")
        
        tabs_children.append(dbc.Tab(label=ac, children=[tab_content]))

    avail_syms = [str(s) for s in df["Symbol"].dropna().tolist()]
    default_sym = avail_syms[0] if avail_syms else ""
    tv_drilldown = html.Div([
        dbc.Row([
            dbc.Col(html.H5("📉 Interactive Trend-Following Price & EWMA Inspector", className="mb-0"), md=8),
            dbc.Col(
                dcc.Dropdown(
                    id="cta-tv-symbol",
                    options=[{"label": s, "value": s} for s in avail_syms],
                    value=default_sym,
                    clearable=False,
                ),
                md=4,
            ),
        ], className="align-items-center g-2 mt-4 mb-2"),
        dcc.Loading(html.Div(id="cta-tv-chart-container", children=_build_cta_trend_tv_chart(default_sym))),
    ])

    return html.Div([
        as_of_badge,
        metrics,
        tv_drilldown,
        html.Div(className="mt-4"),
        setups,
        html.H5("📊 Replicated Positioning & Flow Matrix", className="mt-4"),
        table,
        html.H5("📈 Current Positions & 2-Week Expected Flows", className="mt-5"),
        dcc.Graph(figure=fig),
        html.H5("🔍 Asset Class Details", className="mt-5"),
        dbc.Tabs(tabs_children)
    ])
