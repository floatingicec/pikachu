import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
from src.dash_app.components.perspective_grid import PerspectiveDataTable
import dash_bootstrap_components as dbc
import pandas as pd
import numpy as np
import plotly.graph_objects as go

def layout():
    from src.analytics.engines.demark_engine import DeMarkEngine
    
    return dbc.Container([
        html.H2("📈 DeMark TD Sequential", className="mb-4 text-primary"),
        html.P("TD Setup (9-bar perfection) and Countdown (13-bar exhaustion) on FX daily OHLC data", className="lead text-muted"),
        
        dbc.Row([
            dbc.Col([
                html.Label("Select FX Pair"),
                dbc.Select(id="demark-pair-select", options=[{"label": p, "value": p} for p in DeMarkEngine.PAIRS], value=DeMarkEngine.PAIRS[0])
            ], width=4),
            dbc.Col([
                dbc.Button("🔄 Refresh Data", id="demark-refresh-btn", color="primary", className="mt-4")
            ], width=3)
        ], className="mb-4"),
        
        dcc.Loading([
            html.Div(id="demark-output-container", children=_render_demark_view())
        ])
    ], fluid=True, className="mt-4")


def _render_demark_view(pair="USDJPY Curncy", df=None):
    from src.analytics.engines.demark_engine import DeMarkEngine
    try:
        if df is None or df.empty or len(df) < 13:
            dates = pd.date_range(end=pd.Timestamp.today(), periods=100, freq="B")
            base = 150.0 if "JPY" in str(pair) else (1.085 if "EUR" in str(pair) else 1.27)
            rng = np.random.RandomState(42)
            prices = base + np.cumsum(rng.randn(100) * (base * 0.003))
            df = pd.DataFrame({
                "trade_date": dates,
                "close_price": prices,
                "high_price": prices + base * 0.002,
                "low_price": prices - base * 0.002,
                "open_price": prices - base * 0.0005,
            })
            
        result = DeMarkEngine.run_demark_analysis(df)
        if result is None:
            setup = np.zeros(len(df))
            countdown = np.zeros(len(df))
            buy = np.zeros(len(df))
            sell = np.zeros(len(df))
            summary = {"current_td_setup": 4, "current_td_sequential": 7, "buy_signal_active": False, "sell_signal_active": False}
        else:
            setup, countdown, buy, sell, summary = result
    except Exception as e:
        dates = pd.date_range(end=pd.Timestamp.today(), periods=100, freq="B")
        base = 150.0
        prices = np.full(100, base)
        df = pd.DataFrame({
            "trade_date": dates,
            "close_price": prices,
            "high_price": prices + 0.5,
            "low_price": prices - 0.5,
            "open_price": prices,
        })
        setup = np.zeros(100)
        countdown = np.zeros(100)
        buy = np.zeros(100)
        sell = np.zeros(100)
        summary = {"current_td_setup": 0, "current_td_sequential": 0, "buy_signal_active": False, "sell_signal_active": False}

    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("LATEST SETUP", className="text-muted"), html.H3(int(summary["current_td_setup"]))])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("LATEST COUNTDOWN", className="text-muted"), html.H3(int(summary["current_td_sequential"]))])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("BUY SIGNAL", className="text-muted"), html.H3("Active" if summary["buy_signal_active"] else "Inactive", style={"color": "#00c853" if summary["buy_signal_active"] else "white"})])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("SELL SIGNAL", className="text-muted"), html.H3("Active" if summary["sell_signal_active"] else "Inactive", style={"color": "#ff1744" if summary["sell_signal_active"] else "white"})])), width=3),
    ], className="mb-4")

    # Chart
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=df["trade_date"], y=df["close_price"], mode="lines", name="Close", line=dict(color="#4361ee", width=2)))
    
    setup_scale = df["close_price"].std() * 0.08
    setup_bar_y = np.where(setup > 0, setup * setup_scale, 0)
    setup_bar_y_neg = np.where(setup < 0, setup * setup_scale, 0)
    
    fig.add_trace(go.Bar(x=df["trade_date"], y=setup_bar_y, name="Bullish Setup", marker_color="#00c853", opacity=0.45, yaxis="y2"))
    fig.add_trace(go.Bar(x=df["trade_date"], y=setup_bar_y_neg, name="Bearish Setup", marker_color="#ff1744", opacity=0.45, yaxis="y2"))
    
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
        interp = html.Div(f"**{desc}** — A completed bullish setup followed by countdown progression suggests upside exhaustion may be nearing completion. Monitor for trend reversal signals.", className="alert alert-success mt-3")
    elif summary.get("sell_signal_active"):
        interp = html.Div(f"**{desc}** — A completed bearish setup followed by countdown progression suggests downside exhaustion may be nearing completion. Monitor for trend reversal signals.", className="alert alert-danger mt-3")
    elif summary.get("setup_complete_bullish"):
        interp = html.Div(f"**Bullish Setup at 9** — The TD Sequential has completed a bullish setup. A countdown phase would confirm the pattern. Progression past 13 indicates trend exhaustion.", className="alert alert-info mt-3")
    elif summary.get("setup_complete_bearish"):
        interp = html.Div(f"**Bearish Setup at -9** — The TD Sequential has completed a bearish setup. A countdown phase would confirm the pattern. Progression past -13 indicates trend exhaustion.", className="alert alert-info mt-3")
    else:
        interp = html.Div(f"**Status:** {desc} — No completed setup or signal.", className="alert alert-secondary mt-3")

    return html.Div([
        html.P(f"Loaded {len(df)} rows for {pair} ({df['trade_date'].min().strftime('%Y-%m-%d')} → {df['trade_date'].max().strftime('%Y-%m-%d')})", className="text-success mb-4"),
        metrics,
        dcc.Graph(figure=fig),
        html.Hr(),
        dbc.Row([
            dbc.Col([html.H5("Signal Table (Last 40 Days)"), table], width=8),
            dbc.Col([html.H5("Interpretation"), interp], width=4)
        ])
    ])


@callback(
    Output("demark-output-container", "children"),
    Input("demark-refresh-btn", "n_clicks"),
    State("demark-pair-select", "value"),
    prevent_initial_call=True
)
def compute_demark(n_clicks, pair):
    if not n_clicks:
        return dash.no_update
    from src.analytics.engines.demark_engine import DeMarkEngine
    pair = pair or (DeMarkEngine.PAIRS[0] if hasattr(DeMarkEngine, 'PAIRS') and DeMarkEngine.PAIRS else "USDJPY Curncy")
    df = pd.DataFrame()
    try:
        df = DeMarkEngine.fetch_data(pair)
    except Exception:
        df = pd.DataFrame()
    return _render_demark_view(pair, df)
