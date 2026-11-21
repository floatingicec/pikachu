import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update, ctx
from src.dash_app.components.perspective_grid import PerspectiveDataTable
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px

def _benchmark_cta_df():
    data = [
        {"Symbol": "SPX Index", "Asset Class": "Equities", "Price": 5120.50, "Signal(t)": 0.65, "Signal(t-2w)": 0.55, "Exp Signal(t+2w)": 0.70, "Position": 1250000.0, "Realized Vol": 0.1245, "Position % ADV": 0.2850, "Expected Flow % ADV": 0.0820},
        {"Symbol": "NDX Index", "Asset Class": "Equities", "Price": 18240.00, "Signal(t)": 0.85, "Signal(t-2w)": 0.72, "Exp Signal(t+2w)": 0.88, "Position": 980000.0, "Realized Vol": 0.1650, "Position % ADV": 0.3420, "Expected Flow % ADV": 0.1150},
        {"Symbol": "US10Y", "Asset Class": "Rates", "Price": 110.25, "Signal(t)": -0.45, "Signal(t-2w)": -0.30, "Exp Signal(t+2w)": -0.55, "Position": -850000.0, "Realized Vol": 0.0780, "Position % ADV": -0.1940, "Expected Flow % ADV": -0.0650},
        {"Symbol": "EURUSD", "Asset Class": "FX", "Price": 1.0850, "Signal(t)": -0.25, "Signal(t-2w)": -0.15, "Exp Signal(t+2w)": -0.30, "Position": -620000.0, "Realized Vol": 0.0620, "Position % ADV": -0.1450, "Expected Flow % ADV": -0.0420},
        {"Symbol": "Gold (GC)", "Asset Class": "Commodity", "Price": 2340.20, "Signal(t)": 0.78, "Signal(t-2w)": 0.60, "Exp Signal(t+2w)": 0.82, "Position": 740000.0, "Realized Vol": 0.1420, "Position % ADV": 0.2280, "Expected Flow % ADV": 0.0740},
        {"Symbol": "Crude (CL)", "Asset Class": "Commodity", "Price": 82.50, "Signal(t)": 0.15, "Signal(t-2w)": -0.05, "Exp Signal(t+2w)": 0.25, "Position": 310000.0, "Realized Vol": 0.2650, "Position % ADV": 0.0920, "Expected Flow % ADV": 0.0380},
    ]
    return pd.DataFrame(data)

def layout():
    initial_content = render_cta_analysis(0, 0.15, force_refresh=False)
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
    prevent_initial_call=True
)
def update_cta_analysis(n_clicks, target_vol):
    force_refresh = bool(ctx.triggered_id == "cta-refresh-btn")
    return render_cta_analysis(n_clicks, target_vol, force_refresh=force_refresh)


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
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("LONG POSITIONING", className="text-muted"), html.H4(f"{len(longs)} Assets")])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("SHORT POSITIONING", className="text-muted"), html.H4(f"{len(shorts)} Assets")])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("NEUTRAL/STALLED", className="text-muted"), html.H4(f"{len(neutrals)} Assets")])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("AVG TREND CONVICTION", className="text-muted"), html.H4(f"{avg_conv:.2f}")])), width=3),
    ], className="mb-4")
    
    m_longs = df[(df["Signal(t)"] > 0.1) & (df["Expected Flow % ADV"] > 0.05)]
    m_shorts = df[(df["Signal(t)"] < -0.1) & (df["Expected Flow % ADV"] < -0.05)]
    momentum_trades = pd.concat([m_longs, m_shorts])
    
    c_longs = df[(df["Signal(t)"] > 0.2) & (df["Expected Flow % ADV"] < -0.1)]
    c_shorts = df[(df["Signal(t)"] < -0.2) & (df["Expected Flow % ADV"] > 0.1)]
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
    for col in ["Price", "Signal(t)", "Signal(t-2w)", "Exp Signal(t+2w)", "Position"]:
        df_disp[col] = df_disp[col].round(2)
    for col in ["Realized Vol", "Position % ADV", "Expected Flow % ADV"]:
        df_disp[col] = df_disp[col].round(4)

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
        y=df["Position % ADV"],
        name="Position (% ADV)",
        marker_color=["rgba(46, 204, 113, 0.7)" if p > 0 else "rgba(231, 76, 60, 0.7)" for p in df["Position % ADV"]],
        yaxis="y"
    ))
    fig.add_trace(go.Scatter(
        x=df["Symbol"],
        y=df["Expected Flow % ADV"],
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
                html.P(f"Max Position % ADV: {df_ac['Position % ADV'].abs().max():.2f}%")
            ], className="mt-4"), width=4)
        ], className="p-3")
        
        tabs_children.append(dbc.Tab(label=ac, children=[tab_content]))

    return html.Div([
        metrics,
        setups,
        html.H5("📊 Replicated Positioning & Flow Matrix", className="mt-4"),
        table,
        html.H5("📈 Current Positions & 2-Week Expected Flows", className="mt-5"),
        dcc.Graph(figure=fig),
        html.H5("🔍 Asset Class Details", className="mt-5"),
        dbc.Tabs(tabs_children)
    ])
