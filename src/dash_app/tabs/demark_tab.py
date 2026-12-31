import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.dash_app.components.tv_chart import build_ohlc_records, create_tv_chart
import dash_bootstrap_components as dbc
import pandas as pd
import numpy as np
import plotly.graph_objects as go

def layout():
    from src.analytics.engines.demark_engine import DeMarkEngine
    
    return dbc.Container([
        dbc.Row([
            dbc.Col([
                html.Label("Select FX Pair", className="small fw-semibold mb-1 d-block"),
                dbc.Select(id="demark-pair-select", options=[{"label": p, "value": p} for p in DeMarkEngine.PAIRS], value=DeMarkEngine.PAIRS[0])
            ], md=3, xs=6),
            dbc.Col([
                html.Label("Timeframe", className="small fw-semibold mb-1 d-block"),
                dbc.Select(id="demark-timeframe", options=[{"label": tf, "value": tf} for tf in ["Daily", "Weekly"]], value="Daily")
            ], md=2, xs=6),
            dbc.Col([
                html.Label("Chart Engine", className="small fw-semibold mb-1 d-block"),
                dbc.RadioItems(
                    id="demark-chart-engine",
                    className="btn-group stitch-engine-toggle",
                    inputClassName="btn-check",
                    labelClassName="btn btn-outline-secondary btn-sm",
                    labelCheckedClassName="active",
                    options=[
                        {"label": "TradingView (Canvas)", "value": "tv"},
                        {"label": "Plotly (Legacy)", "value": "plotly"},
                    ],
                    value="tv",
                    persistence=True,
                    persistence_type="local",
                ),
            ], md=4, xs=8),
            dbc.Col([
                html.Label("Action", className="small fw-semibold mb-1 d-block"),
                dbc.Button("Refresh Data", id="demark-refresh-btn", color="primary", size="sm", className="w-100 text-nowrap")
            ], md=3, xs=4),
        ], className="align-items-end g-2 mb-3"),
        
        dcc.Loading([
            html.Div(
                id="demark-output-container",
                children=dbc.Alert(
                    f"Loading TD Sequential analysis for {DeMarkEngine.PAIRS[0]} (Daily)...",
                    color="secondary",
                    className="py-2 small",
                ),
            )
        ])
    ], fluid=True, className="mt-3")


def _build_demark_tv_chart(pair, df, setup, countdown, buy, sell, summary, timeframe):
    ohlc_rows, open_inferred = build_ohlc_records(
        df,
        date_col="trade_date",
        open_col="open_price",
        high_col="high_price",
        low_col="low_price",
        close_col="close_price",
    )

    date_strs = pd.to_datetime(df["trade_date"]).dt.strftime("%Y-%m-%d").tolist()
    hist_data = []
    markers = []
    bar_meta = {}

    for i, t_str in enumerate(date_strs):
        s_val = int(setup[i])
        cd_val = int(countdown[i])
        b_val = int(buy[i])
        sl_val = int(sell[i])

        sig_label = "BUY" if b_val == 1 else ("SELL" if sl_val == -1 else "—")
        bar_meta[t_str] = {"setup": s_val, "countdown": cd_val, "signal": sig_label}

        if s_val > 0:
            hist_data.append({"time": t_str, "value": s_val, "color": "rgba(34, 197, 94, 0.45)"})
        elif s_val < 0:
            hist_data.append({"time": t_str, "value": s_val, "color": "rgba(239, 68, 68, 0.45)"})
        else:
            hist_data.append({"time": t_str, "value": 0, "color": "rgba(148, 163, 184, 0.16)"})

        prev_s = int(setup[i - 1]) if i > 0 else 0
        if b_val == 1:
            markers.append({
                "time": t_str,
                "position": "belowBar",
                "color": "#22c55e",
                "shape": "arrowUp",
                "text": "BUY",
                "size": 2,
            })
        elif sl_val == -1:
            markers.append({
                "time": t_str,
                "position": "aboveBar",
                "color": "#ef4444",
                "shape": "arrowDown",
                "text": "SELL",
                "size": 2,
            })
        elif abs(cd_val) >= 13:
            markers.append({
                "time": t_str,
                "position": "aboveBar" if cd_val > 0 else "belowBar",
                "color": "#f59e0b",
                "shape": "circle",
                "text": f"CD{cd_val:+d}",
                "size": 1,
            })
        elif abs(s_val) == 9 and abs(prev_s) != 9:
            markers.append({
                "time": t_str,
                "position": "aboveBar" if s_val > 0 else "belowBar",
                "color": "#22c55e" if s_val > 0 else "#ef4444",
                "shape": "circle",
                "text": "9" if s_val > 0 else "-9",
                "size": 1,
            })

    price_lines = []
    td_stop = summary.get("td_stop_loss")
    if td_stop is not None:
        try:
            stop_f = float(td_stop)
            if np.isfinite(stop_f) and stop_f > 0:
                price_lines.append({
                    "price": stop_f,
                    "color": "#f59e0b",
                    "title": "TD STOP",
                    "lineWidth": 1,
                    "lineStyle": 2,
                })
        except (TypeError, ValueError):
            pass

    return create_tv_chart(
        id="demark-tv-chart",
        title=f"{pair} ({timeframe}) — TD Sequential Price, Setup & Countdown",
        badge_text="TRADINGVIEW CANVAS",
        height=490,
        ohlc=ohlc_rows,
        default_mode="candles",
        open_inferred=open_inferred,
        histogram={
            "name": "TD Setup",
            "data": hist_data,
            "topMargin": 0.78,
            "bottomMargin": 0.0,
            "priceScaleId": "td_setup",
        },
        markers=markers,
        price_lines=price_lines,
        bar_meta=bar_meta,
        show_sma_toggle=True,
        default_sma=True,
        default_range="6M" if timeframe == "Daily" and len(ohlc_rows) > 130 else "ALL",
        png_filename=f"demark_{str(pair).replace(' ', '_')}_{timeframe.lower()}.png",
    )


def _render_demark_view(pair="EURUSD", df=None, timeframe="Daily", chart_engine="tv"):
    from src.analytics.engines.demark_engine import DeMarkEngine
    if df is None:
        try:
            df = DeMarkEngine.fetch_data(pair, timeframe=timeframe)
        except Exception:
            df = pd.DataFrame()

    if df is None or df.empty or len(df) < 13:
        return dbc.Alert(
            f"DataStatus.UNAVAILABLE: DeMark Sequential data unavailable for {pair} ({timeframe}). Market data unpopulated under Zero-Mock policy.",
            color="warning"
        )

    try:
        result = DeMarkEngine.run_demark_analysis(df)
        if result is None:
            return dbc.Alert(
                f"DataStatus.UNAVAILABLE: DeMark analysis failed to compute signals for {pair} ({timeframe}).",
                color="warning"
            )
        setup, countdown, buy, sell, summary = result
    except Exception as exc:
        return dbc.Alert(
            f"DataStatus.UNAVAILABLE: DeMark calculation error for {pair} ({timeframe}): {exc}",
            color="danger"
        )

    latest_setup = int(summary["current_td_setup"])
    latest_countdown = int(summary.get("current_td_countdown", int(countdown[-1]) if len(countdown) else 0))
    is_perfected = bool(summary.get("setup_perfected", False))
    perf_text = "Perfected" if is_perfected else ("Unperfected" if abs(latest_setup) == 9 else "In Progress")
    perf_color = "var(--accent-green)" if is_perfected else ("var(--accent-amber)" if abs(latest_setup) == 9 else "var(--text-muted)")

    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("LATEST SETUP", className="text-muted d-block"), html.H3(f"{latest_setup:+d}" if latest_setup else "0", className="mb-0")]), className="h-100"), md=2, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("LATEST COUNTDOWN", className="text-muted d-block"), html.H3(f"{latest_countdown:+d}" if latest_countdown else "0", className="mb-0")]), className="h-100"), md=2, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("SETUP PERFECTION", className="text-muted d-block"), html.H5(perf_text, className="mb-0", style={"color": perf_color})]), className="h-100"), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("BUY SIGNAL", className="text-muted d-block"), html.H4("Active" if summary["buy_signal_active"] else "Inactive", className="mb-0", style={"color": "var(--accent-green)" if summary["buy_signal_active"] else "var(--text-primary)"})]), className="h-100"), md=2, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("SELL SIGNAL", className="text-muted d-block"), html.H4("Active" if summary["sell_signal_active"] else "Inactive", className="mb-0", style={"color": "var(--accent-red)" if summary["sell_signal_active"] else "var(--text-primary)"})]), className="h-100"), md=3, xs=6),
    ], className="g-2 mb-3 align-items-stretch")

    # Chart (TradingView Canvas default, Plotly legacy toggle)
    if (chart_engine or "tv") == "tv":
        chart_node = _build_demark_tv_chart(pair, df, setup, countdown, buy, sell, summary, timeframe)
    else:
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=df["trade_date"], y=df["close_price"], mode="lines", name="Close", line=dict(color="#4361ee", width=2)))
        
        setup_scale = df["close_price"].std() * 0.08
        setup_bar_y = np.where(setup > 0, setup * setup_scale, 0)
        setup_bar_y_neg = np.where(setup < 0, setup * setup_scale, 0)
        
        fig.add_trace(go.Bar(x=df["trade_date"], y=setup_bar_y, name="TD Sell Setup (+1..+9)", marker_color="#ff5252", opacity=0.45, yaxis="y2"))
        fig.add_trace(go.Bar(x=df["trade_date"], y=setup_bar_y_neg, name="TD Buy Setup (-1..-9)", marker_color="#00c853", opacity=0.45, yaxis="y2"))
        
        cd13_mask = np.abs(countdown) >= 13
        if cd13_mask.any():
            fig.add_trace(go.Scatter(
                x=df["trade_date"][cd13_mask], y=df["close_price"][cd13_mask],
                mode="markers+text", name="CD-13",
                marker=dict(symbol="star", size=14, color="#ffbe0b", line=dict(color="#000", width=1)),
                text=[str(v) for v in countdown[cd13_mask]], textposition="top center", textfont=dict(size=9, color="#ffbe0b"),
            ))
            
        buy_mask = buy == 1
        if buy_mask.any():
            fig.add_trace(go.Scatter(x=df["trade_date"][buy_mask], y=df["close_price"][buy_mask], mode="markers", name="Buy Signal", marker=dict(symbol="triangle-up", size=12, color="#00c853")))
            
        sell_mask = sell == -1
        if sell_mask.any():
            fig.add_trace(go.Scatter(x=df["trade_date"][sell_mask], y=df["close_price"][sell_mask], mode="markers", name="Sell Signal", marker=dict(symbol="triangle-down", size=12, color="#ff1744")))
            
        fig.update_layout(
            title="TD Sequential — Price, Setup & Countdown", height=500, template="plotly_dark",
            yaxis=dict(title="Price"),
            yaxis2=dict(title="Setup Strength", overlaying="y", side="right", showgrid=False, visible=False),
            hovermode="x unified", legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            margin=dict(l=40, r=20, t=40, b=40),
        )
        chart_node = dcc.Graph(id="demark-plotly-chart", figure=fig)

    # Table
    signal_df = df[["trade_date", "close_price", "high_price", "low_price"]].copy()
    signal_df["Setup"] = setup
    signal_df["Countdown"] = countdown
    signal_df["Signal"] = "—"
    signal_df.loc[buy == 1, "Signal"] = "BUY"
    signal_df.loc[sell == -1, "Signal"] = "SELL"
    
    signal_df = signal_df.tail(40).iloc[::-1].reset_index(drop=True)
    signal_df["trade_date"] = signal_df["trade_date"].dt.strftime("%Y-%m-%d")
    for col in ["close_price", "high_price", "low_price"]:
        signal_df[col] = signal_df[col].round(5)
        
    table = PerspectiveDataTable(
        data=signal_df.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if signal_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in signal_df.columns
        ],
        style_table={'overflowX': 'auto', 'maxHeight': '400px', 'overflowY': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        style_data_conditional=[
            {'if': {'filter_query': '{Signal} = "BUY"', 'column_id': 'Signal'}, 'color': '#00c853', 'fontWeight': 'bold'},
            {'if': {'filter_query': '{Signal} = "SELL"', 'column_id': 'Signal'}, 'color': '#ff1744', 'fontWeight': 'bold'},
        ]
    )

    # Summary
    desc = summary.get("signal_description", "Neutral")
    if summary.get("buy_signal_active"):
        interp = dbc.Alert(dcc.Markdown(f"**{desc}** — Completed TD Buy Setup (-9, {perf_text}) indicates **downside exhaustion** and a potential **bullish reversal (BUY)**. Monitor TD stop below recent low minus True Range."), color="success", className="mt-3")
    elif summary.get("sell_signal_active"):
        interp = dbc.Alert(dcc.Markdown(f"**{desc}** — Completed TD Sell Setup (+9, {perf_text}) indicates **upside exhaustion** and a potential **bearish reversal (SELL)**. Monitor TD stop above recent high plus True Range."), color="danger", className="mt-3")
    elif latest_setup == 9:
        interp = dbc.Alert(dcc.Markdown(f"**TD Sell Setup +9 ({perf_text}) — Bearish Exhaustion / Sell Watch** — Nine consecutive closes above the close 4 bars earlier signal upside exhaustion (potential SELL / reversal). Countdown progression toward +13 reinforces exhaustion."), color="warning", className="mt-3")
    elif latest_setup == -9:
        interp = dbc.Alert(dcc.Markdown(f"**TD Buy Setup -9 ({perf_text}) — Bullish Exhaustion / Buy Watch** — Nine consecutive closes below the close 4 bars earlier signal downside exhaustion (potential BUY / reversal). Countdown progression toward -13 reinforces exhaustion."), color="info", className="mt-3")
    else:
        interp = dbc.Alert(dcc.Markdown(f"**Status:** {desc} (Setup `{latest_setup:+d}`, Countdown `{latest_countdown:+d}/13`, Perfection: `{perf_text}`)."), color="secondary", className="mt-3")

    # Cross-Asset TD9 / TD13 Scanner
    scanner_children = []
    try:
        scan_df = DeMarkEngine.scan_multi_asset(timeframe=timeframe)
        if scan_df is not None and not scan_df.empty:
            disp_cols = [c for c in ["Pair", "Date", "Latest Close", "TD Setup", "TD Countdown", "Perfected", "Active Signal", "TD Stop Loss"] if c in scan_df.columns]
            scan_view = scan_df[disp_cols].copy()
            scanner_table = PerspectiveDataTable(
                id="demark-scanner-table",
                data=scan_view.to_dict("records"),
                columns=[
                    {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if scan_view[i].dtype in ["float64", "float32"] else {"name": i, "id": i}
                    for i in scan_view.columns
                ],
                style_table={"overflowX": "auto", "maxHeight": "360px", "overflowY": "auto"},
                style_cell={"textAlign": "left", "padding": "6px"},
                style_header={"backgroundColor": "rgb(30, 30, 30)", "color": "white", "fontWeight": "bold"},
                style_data={"backgroundColor": "rgb(50, 50, 50)", "color": "white"},
                style_data_conditional=[
                    {"if": {"filter_query": '{Active Signal} = "BUY"'}, "color": "#00c853", "fontWeight": "bold"},
                    {"if": {"filter_query": '{Active Signal} = "SELL"'}, "color": "#ff1744", "fontWeight": "bold"},
                    {"if": {"filter_query": '{Active Signal} = "WATCH 9"'}, "color": "#ffbe0b", "fontWeight": "bold"},
                ],
            )
            scanner_children = [html.Hr(), html.H5(f"Cross-Asset TD9 / TD13 Scanner ({timeframe})"), scanner_table]
    except Exception:
        scanner_children = []

    return html.Div([
        html.P(f"Loaded {len(df)} rows for {pair} ({df['trade_date'].min().strftime('%Y-%m-%d')} → {df['trade_date'].max().strftime('%Y-%m-%d')})", className="text-success mb-4"),
        metrics,
        chart_node,
        html.Hr(),
        dbc.Row([
            dbc.Col([html.H5("Signal Table (Last 40 Days)"), table], width=8),
            dbc.Col([html.H5("Interpretation"), interp], width=4)
        ]),
        *scanner_children,
    ])


@callback(
    Output("demark-output-container", "children"),
    Input("demark-pair-select", "value"),
    Input("demark-timeframe", "value"),
    Input("demark-chart-engine", "value"),
    Input("demark-refresh-btn", "n_clicks"),
    prevent_initial_call=False
)
def compute_demark(pair, timeframe, chart_engine="tv", n_clicks=0):
    from src.analytics.engines.demark_engine import DeMarkEngine
    pair = pair or DeMarkEngine.PAIRS[0]
    timeframe = timeframe or "Daily"
    from src.analytics.engines.demark_engine import DeMarkEngine
    pair = pair or (DeMarkEngine.PAIRS[0] if hasattr(DeMarkEngine, 'PAIRS') and DeMarkEngine.PAIRS else "EURUSD")
    timeframe = timeframe or "Daily"
    df = pd.DataFrame()
    try:
        df = DeMarkEngine.fetch_data(pair, timeframe=timeframe)
    except Exception:
        df = pd.DataFrame()
    return _render_demark_view(pair, df, timeframe=timeframe, chart_engine=chart_engine or "tv")
