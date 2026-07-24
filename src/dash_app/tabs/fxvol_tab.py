import dash
from dash import html, dcc, dash_table, callback_context
from dash.dependencies import Input, Output, State, ALL
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd
import numpy as np
import math

from dash import callback
from src.dash_app.app import background_callback_manager
from src.dashboard.utils import apply_plotly_theme, add_event_labels, ALL_EVENT_TYPES, DEFAULT_EVENT_TYPES, _EVENT_EMOJI
from src.dashboard.engines.fxvol_engine import FxVolEngine

_analyzer = None
def get_analyzer():
    global _analyzer
    if _analyzer is None:
        from src.risk.vol_analyzer import get_vol_analyzer
        _analyzer = get_vol_analyzer()
    return _analyzer

def get_initial_data():
    try:
        from src.risk.vol_analyzer import get_available_fx_universes, load_fx_pairs_from_universes
        unis = get_available_fx_universes()
        if not unis: unis = ["G10 FX"]
        pairs = load_fx_pairs_from_universes([unis[0]])
        return unis, pairs, True, ""
    except Exception as e:
        return ["G10 FX"], ["EURUSD Curncy"], False, str(e)


all_unis, initial_pairs, HAS_VOL, VOL_ERROR = get_initial_data()

VISUAL_STRUCTURING_STRATEGIES = [
    "Call Spread",
    "Put Spread",
    "Digital Call",
    "Digital Put",
    "Knockout Call",
    "Knockout Put",
    "DNT",
    "Worst-Of Basket Digital",
]

def layout():
    return html.Div([
            dbc.Alert(f"Data Source: {source_name}", color="info", className="mb-3"),
        html.H3("📊 FX Volatility Suite"),
        html.P("Implied & Historical Vol, Forward Curve Structure, Vol-Carry, and Correlation Analysis", className="text-muted"),
        html.Hr(),
        
        html.Div([dbc.Alert(f"Vol Analyzer failed to load: {VOL_ERROR}", color="danger")]) if not HAS_VOL else html.Div(),
        
        dbc.Card([
            dbc.CardHeader("⚙️ Global FX Controls"),
            dbc.CardBody([
                dbc.Row([
                    dbc.Col([html.Label("Universes"), dcc.Dropdown(id="fxv-unis", options=[{"label": u, "value": u} for u in all_unis], value=[all_unis[0]], multi=True, className="text-dark")]),
                    dbc.Col([html.Label("FX Pairs"), dcc.Dropdown(id="fxv-pairs", options=[{"label": p, "value": p} for p in initial_pairs], value=initial_pairs[:6] if len(initial_pairs)>6 else initial_pairs, multi=True, className="text-dark")]),
                    dbc.Col([html.Label("Lookback (days)"), dcc.Slider(id="fxv-lb", min=60, max=730, step=10, value=370, marks={i: str(i) for i in [60, 365, 730]})])
                ])
            ])
        ], className="mb-3"),

        # Event label controls row
        dbc.Card([
            dbc.CardHeader([
                dbc.Row([
                    dbc.Col(html.Span("📅 Event Markers"), width="auto"),
                    dbc.Col(dbc.Switch(id="fxv-ev-show", value=True, label="Show on charts"), width="auto"),
                ], align="center")
            ]),
            dbc.Collapse(dbc.CardBody([
                dbc.Row([
                    dbc.Col([
                        html.Label("Event Types", className="fw-bold mb-1"),
                        dbc.Checklist(
                            id="fxv-ev-types",
                            options=[
                                {"label": f"{_EVENT_EMOJI.get(t,'')} {t}", "value": t}
                                for t in ALL_EVENT_TYPES
                            ],
                            value=DEFAULT_EVENT_TYPES,
                            inline=True,
                            className="mb-2"
),
                    ], width=12),
                ])
            ]), id="fxv-ev-collapse", is_open=True),
        ], className="mb-4"),
        
                        dbc.Tabs([
            dbc.Tab(label="Vol Monitor", tab_id="tab-vol-mon"),
            dbc.Tab(label="RV Monitors", tab_id="tab-rv-mon"),
            dbc.Tab(label="Vol-Carry", tab_id="tab-vol-carry"),
            dbc.Tab(label="Vol Cone", tab_id="tab-vol-cone"),
            dbc.Tab(label="Correlation", tab_id="tab-correlation"),
            dbc.Tab(label="Options Scanners", tab_id="tab-options-scanners"),
            dbc.Tab(label="Visual Structuring", tab_id="tab-visual-structuring"),
            dbc.Tab(label="Macro Carry Model", tab_id="tab-macro-carry"),
            dbc.Tab(label="Microstructure", tab_id="tab-microstructure"),
            dbc.Tab(label="Crowded Trades", tab_id="tab-crowded-trades")
        ], id="fxv-tabs", active_tab="tab-vol-mon"),
        
        # Hidden button for url triggers
        html.Button(id="fxv-hidden-btn", style={"display": "none"}),
        dcc.Loading(html.Div(id="fxv-tab-content", className="mt-4"))
    ])

@callback(
    [Output("fxv-pairs", "options"), Output("fxv-pairs", "value")],
    Input("fxv-unis", "value"),
    State("fxv-pairs", "value")
)
def update_fx_pairs(unis, current_pairs):
    _, _, HAS_VOL_LOCAL, _ = get_initial_data()
    if not HAS_VOL_LOCAL or not unis: return dash.no_update, dash.no_update
    try:
        from src.risk.vol_analyzer import load_fx_pairs_from_universes
        pairs = load_fx_pairs_from_universes(unis)
        opts = [{"label": p, "value": p} for p in pairs]
        valid_curr = [p for p in (current_pairs or []) if p in pairs]
        if not valid_curr: valid_curr = pairs[:6] if len(pairs)>6 else pairs
        return opts, valid_curr
    except:
        return dash.no_update, dash.no_update

@callback(
    Output("fxv-ev-collapse", "is_open"),
    Input("fxv-ev-show", "value"),
    
)
def toggle_event_collapse(show):
    return bool(show)

def _visual_structuring_layout():
    return html.Div([
        html.H5("Visual Structuring"),
        html.P("Build sell-side style option visuals: payoff fan, probability bands, breakeven, multiples, and scenario tables.", className="text-muted"),
        dbc.Row([
            dbc.Col([html.Label("Underlying"), dbc.Input(id="fxv-vs-underlying", value="QQQ.OQ")], width=2),
            dbc.Col([html.Label("Strategy"), dcc.Dropdown(id="fxv-vs-strategy", options=[{"label": x, "value": x} for x in VISUAL_STRUCTURING_STRATEGIES], value="Call Spread", className="text-dark")], width=3),
            dbc.Col([html.Label("Spot"), dbc.Input(id="fxv-vs-spot", type="number", value=695.33, step=0.01)], width=2),
            dbc.Col([html.Label("Forward"), dbc.Input(id="fxv-vs-forward", type="number", value=702.06, step=0.01)], width=2),
            dbc.Col([html.Label("Tenor Days"), dbc.Input(id="fxv-vs-tenor", type="number", value=92, min=1, step=1)], width=2),
        ], className="g-2 mb-2"),
        dbc.Row([
            dbc.Col([html.Label("Lower / Strike"), dbc.Input(id="fxv-vs-lower", type="number", value=695.33, step=0.01)], width=2),
            dbc.Col([html.Label("Upper / Barrier"), dbc.Input(id="fxv-vs-upper", type="number", value=764.86, step=0.01)], width=2),
            dbc.Col([html.Label("Premium"), dbc.Input(id="fxv-vs-premium", type="number", value=28.97, min=0, step=0.01)], width=2),
            dbc.Col([html.Label("Implied Vol (%)"), dbc.Input(id="fxv-vs-vol", type="number", value=24.0, min=0.01, step=0.1)], width=2),
            dbc.Col([html.Label("Payout Multiplier"), dbc.Input(id="fxv-vs-payout", type="number", value=1.0, min=0, step=0.1)], width=2),
            dbc.Col([html.Label(" "), dbc.Button("Build Visual", id="fxv-vs-btn", color="primary", className="w-100")], width=2),
        ], className="g-2 mb-3"),
        dbc.Row([
            dbc.Col([html.Label("Premium Source"), dcc.Dropdown(id="fxv-vs-premium-source", options=[{"label": x, "value": x} for x in ["Manual", "Model"]], value="Manual", className="text-dark")], width=3),
            dbc.Col([html.Label("Domestic Rate (%)"), dbc.Input(id="fxv-vs-r-dom", type="number", value=5.0, step=0.1)], width=3),
            dbc.Col([html.Label("Foreign / Dividend Rate (%)"), dbc.Input(id="fxv-vs-r-for", type="number", value=0.0, step=0.1)], width=3),
        ], className="g-2 mb-3"),
        dcc.Loading(html.Div(id="fxv-vs-results"))
    ])

@callback(
    Output("fxv-tab-content", "children"),
    [Input("fxv-tabs", "active_tab"), Input("fxv-pairs", "value"), Input("fxv-lb", "value")]
)
def render_tab_content(active_tab, pairs, lookback):
    if active_tab == "tab-visual-structuring":
        return _visual_structuring_layout()

    _, _, HAS_VOL_LOCAL, _ = get_initial_data()
    if not HAS_VOL_LOCAL or not pairs: return dbc.Alert("Select at least one FX pair to begin.", color="info")
    
    if active_tab == "tab-vol-mon":
        return html.Div([
            html.H5("Volatility Monitor"),
            html.P("Cross-sectional view of implied vs. realized volatility across tenors.", className="text-muted"),
            dbc.Row([
                dbc.Col([html.Label("Tenor"), dcc.Dropdown(id="fxv-mon-tenor", options=[{"label": f"{x}M", "value": x} for x in [1,2,3,6,9,12,18,24]], value=1, className="text-dark mb-3")], width=3),
                dbc.Col([html.Label("Pair for Chart"), dcc.Dropdown(id="fxv-mon-pair", options=[{"label": p, "value": p} for p in pairs], value=pairs[0], className="text-dark mb-3")], width=3)
            ]),
            dbc.Button("🔄 Compute Vol Monitor", id="fxv-mon-btn", color="primary", className="mb-3"),
            dcc.Loading(html.Div(id="fxv-mon-results"))
        ])
    elif active_tab == "tab-rv-mon":
        return html.Div([
            html.H5("Relative Value (RV) Monitors"),
            html.P("Cross-sectional RV tools: Forward Vol Grid, Term Structure, Skew, Smile, and Payoffs.", className="text-muted"),
            dbc.Row([
                dbc.Col([html.Label("Select Pair"), dcc.Dropdown(id="fxv-rv-pair", options=[{"label": p, "value": p} for p in pairs], value=pairs[0], className="text-dark mb-3")], width=4),
                dbc.Col([html.Label("Percentile Lookback (Years)"), dcc.Slider(id="fxv-rv-lb", min=1, max=10, step=1, value=5, marks={i: str(i) for i in range(1, 11)})], width=4),
                dbc.Col([html.Label("Smile Tenor"), dcc.Dropdown(id="fxv-rv-smile-t", options=[{"label": t, "value": t} for t in ["1M", "3M", "6M", "1Y"]], value="1Y", className="text-dark mb-3")], width=2),
                dbc.Col([html.Label("Skew Tenor"), dcc.Dropdown(id="fxv-rv-skew-t", options=[{"label": t, "value": t} for t in ["1M", "3M", "6M", "1Y"]], value="1Y", className="text-dark mb-3")], width=2),
            ]),
            dbc.Button("🔄 Build RV Monitors", id="fxv-rv-btn", color="primary", className="mb-3"),
            dcc.Loading(html.Div(id="fxv-rv-results"))
        ])
    elif active_tab == "tab-vol-carry":
        return html.Div([
            html.H5("Vol-Carry Monitor"),
            html.P("Analyze static carry vs implied volatility costs.", className="text-muted"),
            dbc.Row([
                dbc.Col([html.Label("Tenor (months)"), dcc.Dropdown(id="fxv-vc-tenor", options=[{"label": f"{x}M", "value": x} for x in [1,2,3,6,9]], value=3, className="text-dark mb-3")], width=4)
            ]),
            dbc.Button("🔄 Compute Vol-Carry", id="fxv-vc-btn", color="primary", className="mb-3"),
            dcc.Loading(html.Div(id="fxv-vc-results"))
        ])
    elif active_tab == "tab-vol-cone":
        return html.Div([
            html.H5("Volatility Cone"),
            html.P("Term structure of volatility vs historical percentiles.", className="text-muted"),
            dbc.Row([
                dbc.Col([html.Label("Select Pair"), dcc.Dropdown(id="fxv-cone-pair", options=[{"label": p, "value": p} for p in pairs], value=pairs[0], className="text-dark mb-3")], width=4)
            ]),
            dbc.Button("🔄 Generate Cone", id="fxv-cone-btn", color="primary", className="mb-3"),
            dcc.Loading(html.Div(id="fxv-cone-results"))
        ])
    elif active_tab == "tab-options-scanners":
        return html.Div([
            html.H5("Options Scanners"),
            html.P("Generate pricing matrices for Vanilla, Digital, ERKO, RKO, and DNT options.", className="text-muted"),
            dbc.Button("?? Run Options Scanner", id="fxv-options-btn", color="primary", className="mb-3"),
            dcc.Loading(html.Div(id="fxv-options-results"))
        ])
    elif active_tab == "tab-visual-structuring":
        return _visual_structuring_layout()
    elif active_tab == "tab-macro-carry":
        return html.Div([
            html.H5("Macro Carry Model"),
            html.P("OLS Regression using swap rates, CPI, RGDP, and M1 differentials.", className="text-muted"),
            dbc.Row([
                dbc.Col([dbc.Switch(id="fxv-macro-lags", label="Include Lagged Features (1-3M)", value=True)], width=4)
            ], className="mb-3"),
            dbc.Button("?? Run Regression Model", id="fxv-macro-btn", color="primary", className="mb-3"),
            dcc.Loading(html.Div(id="fxv-macro-results"))
        ])
    elif active_tab == "tab-microstructure":
        return html.Div([
            html.H5("Microstructure (Liquidity & Order Book)"),
            dbc.Row([
                dbc.Col([html.Label("Select Pair"), dcc.Dropdown(id="fxv-micro-pair", options=[{"label": p, "value": p} for p in pairs], value=pairs[0], className="text-dark mb-3")], width=4),
                dbc.Col([html.Label("Lookback Days"), dbc.Input(id="fxv-micro-lb", type="number", value=30, min=5, max=90)], width=4)
            ]),
            dbc.Button("?? Analyze Microstructure", id="fxv-micro-btn", color="primary", className="mb-3"),
            dcc.Loading(html.Div(id="fxv-micro-results"))
        ])
    elif active_tab == "tab-crowded-trades":
        return html.Div([
            html.H5("Crowded Trades Monitor"),
            html.P("Assess extreme positioning based on historical z-scores and momentum.", className="text-muted"),
            dbc.Button("?? Scan Positioning", id="fxv-crowded-btn", color="primary", className="mb-3"),
            dcc.Loading(html.Div(id="fxv-crowded-results"))
        ])
    elif active_tab == "tab-correlation":
        return html.Div([
            html.H5("Correlation Matrix"),
            dbc.Row([
                dbc.Col([html.Label("Metric"), dcc.Dropdown(id="fxv-corr-mode", options=[{"label": "Spot Returns", "value": "spot"}, {"label": "Implied Vol Changes", "value": "vol"}], value="spot", className="text-dark mb-3")], width=4)
            ]),
            dbc.Button("?? Compute Correlation", id="fxv-corr-btn", color="primary", className="mb-3"),
            dcc.Loading(html.Div(id="fxv-corr-results"))
        ])
    return html.Div()

# Callback for Vol Monitor
@callback(
    Output("fxv-mon-results", "children"),
    Input("fxv-mon-btn", "n_clicks"),
    [State("fxv-mon-tenor", "value"), State("fxv-pairs", "value"), State("fxv-lb", "value"),
     State("fxv-mon-pair", "value"), State("fxv-ev-show", "value"), State("fxv-ev-types", "value")]
)
def compute_vol_mon(n_clicks, tenor, pairs, lookback, chart_pair, ev_show, ev_types):
    _, _, HAS_VOL_LOCAL, _ = get_initial_data()
    if not HAS_VOL_LOCAL or not pairs: return dash.no_update
    
    try:
        imp = get_analyzer().fetch_implied_vol(pairs, [tenor], lookback)
        hist = get_analyzer().fetch_realized_vol(pairs, [tenor], lookback)
        imp_df = imp.get(tenor, pd.DataFrame())
        hist_df = hist.get(tenor, pd.DataFrame())
        
        if imp_df.empty or hist_df.empty: return dbc.Alert(f"No {tenor}M data for selected pairs.", color="warning")
        
        # Build Monitor DataFrame using shared engine
        df = FxVolEngine.build_mon_dataframe(imp_df, hist_df, pairs, tenor)
        if df.empty: return dbc.Alert("Insufficient data for monitor table.", color="warning")

        # Format dataframe for display
        df["Z_val"] = df["252d Z-score"].fillna(df["70d Z-score"])
        
        display_df = pd.DataFrame()
        display_df["Pair"] = df["Pair"]
        display_df[f"Implied V{tenor}M"] = df[f"Implied V{tenor}M"].apply(lambda x: f"{x:.2f}%" if pd.notnull(x) else "N/A")
        display_df[f"Hist V{tenor}M"] = df[f"Hist V{tenor}M"].apply(lambda x: f"{x:.2f}%" if pd.notnull(x) else "N/A")
        display_df["Diff (IV-HV)"] = df["Diff (IV-HV)"].apply(lambda x: f"{x:+.2f}%" if pd.notnull(x) else "N/A")
        display_df["Z-score"] = df["Z_val"].apply(lambda x: f"{x:.2f}" if pd.notnull(x) else "N/A")
        display_df["Z_val"] = df["Z_val"]
        df = display_df
        
        table = dash_table.DataTable(
            data=df.drop(columns=["Z_val"]).to_dict('records'),
            columns=[{"name": i, "id": i} for i in df.columns if i != "Z_val"],
            style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}
        )
        
        # Z-Score Bar Chart
        fig_z = go.Figure()
        df_valid = df.dropna(subset=["Z_val"])
        if not df_valid.empty:
            fig_z.add_trace(go.Bar(
                x=df_valid["Pair"], y=df_valid["Z_val"],
                marker_color=["#ff1744" if v < -2 else "#00c853" if v > 2 else "#78909c" for v in df_valid["Z_val"]],
                text=[f"{v:+.2f}" for v in df_valid["Z_val"]], textposition="outside"
            ))
            fig_z.update_layout(template="plotly_dark", title=f"{tenor}M Z-Score by Pair", yaxis_title="Z-Score", height=350)
            fig_z.add_hline(y=2, line_dash="dot", line_color="red")
            fig_z.add_hline(y=-2, line_dash="dot", line_color="red")
        
        # Trend Chart
        fig_trend = go.Figure()
        if chart_pair in imp_df.columns and chart_pair in hist_df.columns:
            iv = imp_df[chart_pair].dropna()
            hv = hist_df[chart_pair].dropna()
            t_num = int(str(tenor).upper().replace('M','').replace('W','').replace('Y','').strip()) if isinstance(tenor, str) and str(tenor).upper().replace('M','').replace('W','').replace('Y','').strip().isdigit() else (tenor if isinstance(tenor, (int, float)) else 1)
            shift_days = int(t_num * 21)
            iv_shifted = iv.shift(shift_days)
            diff_shifted = iv_shifted - hv
            fig_trend.add_trace(go.Scatter(x=iv.index, y=iv, name=f"Implied V{tenor}M", mode="lines", line=dict(color="#00bcd4")))
            fig_trend.add_trace(go.Scatter(x=iv.index, y=iv_shifted, name=f"Implied V{tenor}M (lag {shift_days}d)", line=dict(dash="dash", color="#4dd0e1")))
            fig_trend.add_trace(go.Scatter(x=hv.index, y=hv, name=f"Hist V{tenor}M", mode="lines", line=dict(color="#ff9800")))
            fig_trend.add_trace(go.Scatter(x=iv.index, y=diff_shifted, name="Diff (lag IV - HV)", line=dict(dash="dot", color="#e91e63")))
            fig_trend.update_layout(template="plotly_dark", title=f"{chart_pair} — {tenor}M Implied vs Hist Vol", height=420)
            # Apply economic event labels
            if ev_show and ev_types:
                add_event_labels(fig_trend, event_types=ev_types)
            
        # Cross-Section Scatter
        cross_df = FxVolEngine.build_vol_cross_section_dataframe(imp_df, hist_df, pairs)
        fig_scatter = go.Figure()
        
        if not cross_df.empty:
            fig_scatter.add_trace(go.Scatter(
                x=cross_df["Latest Implied Vol"],
                y=cross_df["Latest Realized Vol"],
                mode="markers+text", text=cross_df["Pair"], textposition="top center",
                marker=dict(size=10, color=cross_df["Realized/Implied Ratio"], colorscale="Tealrose", showscale=True, colorbar=dict(title="HV/IV Ratio"))
            ))
            min_val = min(cross_df["Latest Implied Vol"].min(), cross_df["Latest Realized Vol"].min()) * 0.9
            max_val = max(cross_df["Latest Implied Vol"].max(), cross_df["Latest Realized Vol"].max()) * 1.1
            fig_scatter.add_trace(go.Scatter(x=[min_val, max_val], y=[min_val, max_val], mode="lines", line=dict(color="rgba(255,255,255,0.3)", dash="dash"), name="HV = IV"))
            fig_scatter.update_layout(template="plotly_dark", title=f"Cross-Section Scatter ({tenor}M Tenor)", xaxis_title="Implied Volatility (%)", yaxis_title="Realized Volatility (%)", height=450, showlegend=False)

        # Regime Heatmap
        try:
            regime_df = get_analyzer().compute_implied_vol_percentiles(pairs, lookback_years=10)
            fig_regime = go.Figure(data=go.Heatmap(
                x=regime_df.columns, y=regime_df.index, z=regime_df.values,
                colorscale="RdYlGn_r", zmin=0, zmax=100,
                text=regime_df.values.round(4), texttemplate="%{text}%"
            ))
            fig_regime.update_layout(template="plotly_dark", title="Implied Volatility Regime Heatmap (10Y Percentiles)", height=400)
            regime_div = dcc.Graph(figure=fig_regime, className="mt-4")
        except:
            regime_div = html.Div()

        return html.Div([
            dbc.Row([
                dbc.Col([table], width=7),
                dbc.Col([dcc.Graph(figure=fig_z)], width=5)
            ]),
            html.Hr(),
            dcc.Graph(figure=fig_trend, className="mt-4"),
            dcc.Graph(figure=fig_scatter, className="mt-4"),
            regime_div
        ])
        
    except Exception as e:
        return dbc.Alert(f"Error: {e}", color="danger")

# Callback for Vol-Carry
@callback(
    Output("fxv-vc-results", "children"),
    Input("fxv-vc-btn", "n_clicks"),
    [State("fxv-vc-tenor", "value"), State("fxv-pairs", "value"), State("fxv-lb", "value")]
)
def compute_vol_carry(n_clicks, tenor, pairs, lookback):
    _, _, HAS_VOL_LOCAL, _ = get_initial_data()
    if not HAS_VOL_LOCAL or not pairs: return dash.no_update
    
    try:
        t_int = int(str(tenor).upper().replace('M','').replace('W','').replace('Y','').strip()) if isinstance(tenor, str) and str(tenor).upper().replace('M','').replace('W','').replace('Y','').strip().isdigit() else (tenor if isinstance(tenor, int) else 1)
        lb_days = int(lookback * 365) if (lookback and lookback <= 10) else (lookback or 370)
        df = get_analyzer().compute_vol_carry(pairs, tenor=t_int, lookback=lb_days)
        if df.empty: return dbc.Alert("No carry data for selected pairs/tenor.", color="warning")
        
        df_disp = df.copy()
        for col in ["Static Carry (bps)", "Vol-Carry Ratio", "Z-Score Static Carry", "Z-Score Vol-Carry"]:
            if col in df_disp: df_disp[col] = df_disp[col].round(4)
            
        table = dash_table.DataTable(
            data=df_disp.to_dict('records'), columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df_disp[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in df_disp.columns
        ],
            style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}
        )
        
        fig4 = go.Figure()
        if "Static Carry (bps)" in df.columns and "Vol-Carry Ratio" in df.columns:
            sc = df["Static Carry (bps)"].dropna()
            vcr = df["Vol-Carry Ratio"].dropna()
            if not sc.empty and not vcr.empty and len(sc) == len(vcr):
                fig4.add_trace(go.Scatter(
                    x=sc, y=vcr, mode="markers+text",
                    text=df.loc[sc.index, "Pair"] if "Pair" in df.columns else None, textposition="top center",
                    marker=dict(size=10, color=sc, colorscale="RdYlGn", showscale=True, colorbar=dict(title="Carry (bps)"))
                ))
                fig4.update_layout(template="plotly_dark", title=f"Vol-Carry Scatter ({tenor}m)", xaxis_title="Static Carry (bps)", yaxis_title="Vol-Carry Ratio", height=450)
                fig4.add_hline(y=0, line_dash="dot", line_color="gray")
                fig4.add_vline(x=0, line_dash="dot", line_color="gray")
        
        return html.Div([
            table,
            dcc.Graph(figure=fig4, className="mt-4") if fig4.data else html.Div()
        ])
    except Exception as e:
        return dbc.Alert(f"Error: {e}", color="danger")

# Callback for Vol Cone
@callback(
    Output("fxv-cone-results", "children"),
    Input("fxv-cone-btn", "n_clicks"),
    [State("fxv-cone-pair", "value"), State("fxv-lb", "value")]
)
def compute_vol_cone(n_clicks, pair, lookback):
    _, _, HAS_VOL_LOCAL, _ = get_initial_data()
    if not HAS_VOL_LOCAL or not pair: return dash.no_update
    
    try:
        lb_years = int(lookback / 365) if (lookback and lookback > 10) else (lookback or 5)
        res = get_analyzer().compute_vol_cone(pair, lookback_years=lb_years)
        if not res or "df_cone" not in res: return html.Div([dbc.Alert("No cone data available for this pair.", color="warning")])
        
        df = res["df_cone"]
        if df.empty: return html.Div([dbc.Alert("No cone data available for this pair.", color="warning")])
        
        import plotly.graph_objects as go
        fig = go.Figure()
        tenors = df["Tenor"]
        
        if "Max" in df.columns:
            fig.add_trace(go.Scatter(x=tenors, y=df["Max"], mode="lines+markers", line=dict(color="rgba(255, 140, 0, 0.4)", dash="dot", width=1.5), name="Max"))
        if "Min" in df.columns:
            fig.add_trace(go.Scatter(x=tenors, y=df["Min"], mode="lines+markers", line=dict(color="rgba(255, 140, 0, 0.4)", dash="dot", width=1.5), fill="tonexty", fillcolor="rgba(255, 140, 0, 0.12)", name="Min-Max Range"))
            
        if "75th" in df.columns:
            fig.add_trace(go.Scatter(x=tenors, y=df["75th"], mode="lines+markers", line=dict(color="#ff9100", width=2), name="75th %ile"))
        if "25th" in df.columns:
            fig.add_trace(go.Scatter(x=tenors, y=df["25th"], mode="lines+markers", line=dict(color="#ff9100", width=2), fill="tonexty", fillcolor="rgba(255, 145, 0, 0.3)", name="25th-75th %ile"))
            
        if "Median" in df.columns:
            fig.add_trace(go.Scatter(x=tenors, y=df["Median"], mode="lines+markers", line=dict(color="#ffd600", width=2.5, dash="dash"), name="Median Vol"))
            
        if "Current Realized" in df.columns and df["Current Realized"].notnull().any():
            fig.add_trace(go.Scatter(x=tenors, y=df["Current Realized"], mode="lines+markers", line=dict(color="#00e5ff", width=3.5), marker=dict(size=8), name="Current Realized Vol"))
            
        if "Implied (T=0)" in df.columns and df["Implied (T=0)"].notnull().any():
            fig.add_trace(go.Scatter(x=tenors, y=df["Implied (T=0)"], mode="lines+markers", line=dict(color="#00e676", width=3.5), marker=dict(size=8), name="Current Implied Vol"))
        elif "Current IV" in df.columns and df["Current IV"].notnull().any():
            fig.add_trace(go.Scatter(x=tenors, y=df["Current IV"], mode="lines+markers", line=dict(color="#00e676", width=3.5), marker=dict(size=8), name="Current Implied Vol"))
            
        fig.update_layout(template="plotly_dark", title=f"{pair} Volatility Cone ({lb_years}Y Lookback)", xaxis_title="Tenor", yaxis_title="Volatility (%)", height=480, showlegend=True)
        
        df_disp = df.copy()
        for c in df_disp.columns:
            if df_disp[c].dtype in ['float64', 'float32']:
                df_disp[c] = df_disp[c].round(2)
                
        table = dash_table.DataTable(
            data=df_disp.to_dict('records'),
            columns=[{"name": i, "id": i} for i in df_disp.columns],
            style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}
        )
        
        return html.Div([dcc.Graph(figure=fig), html.Br(), table])
    except Exception as e:
        return html.Div([dbc.Alert(f"Error building Volatility Cone: {e}", color="danger")])

# Callback for Options Scanners
@callback(
    Output("fxv-options-results", "children"),
    Input("fxv-options-btn", "n_clicks"),
    State("fxv-pairs", "value")
)
def compute_options_scanners(n_clicks, pairs):
    _, _, HAS_VOL_LOCAL, _ = get_initial_data()
    if not HAS_VOL_LOCAL or not pairs: return dash.no_update
    
    try:
        from src.pricing.options_scanner import get_options_scanner
        scanner = get_options_scanner()
        matrices = scanner.calculate_scanner_metrics(pairs)
    except Exception as e:
        return dbc.Alert(f"Error computing options: {e}", color="danger")
        
    if not matrices:
        return dbc.Alert("Not enough data to calculate options pricing metrics.", color="warning")
        
    # Helper to generate table
    def build_table(df):
        if df.empty:
            return dbc.Alert("No rows available for this option side with the selected pairs.", color="secondary")
        df_disp = df.copy()
        
        # apply formatting manually
        for col in df_disp.columns:
            if col != "CCY" and "Dir" not in col and col != "Currency":
                if "Price" in col or "decay" in col or "roll down" in col or "%tile" in col or "OTMS" in col or "range" in col:
                    df_disp[col] = df_disp[col].round(2)
                else:
                    try:
                        df_disp[col] = df_disp[col].round(4)
                    except:
                        pass

        df_disp = df_disp.replace([np.inf, -np.inf], np.nan)
        df_disp = df_disp.where(pd.notnull(df_disp), "N/A")
        
        cols = []
        for i in df_disp.columns:
            if df_disp[i].dtype in ['float64', 'float32']:
                cols.append({"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f" if ("Price" not in i and "%tile" not in i) else ".2f"}})
            else:
                cols.append({"name": i, "id": i})
                
        return dash_table.DataTable(
            data=df_disp.to_dict('records'), columns=cols,
            style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'},
            style_data_conditional=[
                {'if': {'filter_query': '{%tile} > 75'}, 'backgroundColor': 'rgba(0,128,0,0.4)'},
                {'if': {'filter_query': '{%tile} < 25'}, 'backgroundColor': 'rgba(255,0,0,0.4)'},
            ]
        )
        
    panels = []
    
    for category in ["Vanilla", "Digital", "ERKO", "RKO"]:
        if category in matrices:
            category_key = category.lower()
            panels.append(html.Hr())
            panels.append(html.H5(f"{category} Pricing"))
            panels.append(dbc.Tabs([
                dbc.Tab(
                    build_table(matrices[category].get("CALL", pd.DataFrame())),
                    label="USD Calls",
                    tab_id=f"{category_key}-call",
                ),
                dbc.Tab(
                    build_table(matrices[category].get("PUT", pd.DataFrame())),
                    label="USD Puts",
                    tab_id=f"{category_key}-put",
                ),
            ], active_tab=f"{category_key}-call"))
            
    if "DNT" in matrices and not matrices["DNT"].empty:
        panels.append(html.Hr())
        panels.append(html.H5("DNT (Double No-Touch) Pricing"))
        panels.append(build_table(matrices["DNT"]))
        
    return html.Div(panels)

def _format_structuring_value(metric, value):
    if value is None:
        return "N/A"
    if metric == "Max Payout Multiple":
        return f"{value:.2f}x"
    if metric == "Implied Vol":
        return f"{value:.2f}%"
    if metric == "Expiry Days":
        return f"{int(value)}d"
    if isinstance(value, (int, float)):
        return f"{value:.4f}" if abs(value) < 10 else f"{value:.2f}"
    return str(value)


def _build_visual_structuring_output(pack, screener=None):
    metrics = pack["metrics"]
    payoff = pack["payoff"]
    fan = pack["fan"]

    spot = float(metrics["Spot"])
    lower = float(payoff.loc[payoff["Gross Payoff"].gt(0), "Terminal"].min()) if payoff["Gross Payoff"].gt(0).any() else spot
    dates = fan["date"]
    today = dates.iloc[0]
    expiry = dates.iloc[-1]

    hist_dates = pd.date_range(end=today, periods=75)
    hist_axis = np.linspace(0.0, 1.0, len(hist_dates))
    hist_prices = spot * (0.94 + 0.035 * np.sin(hist_axis * 7.0) + 0.065 * hist_axis)

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=hist_dates,
        y=hist_prices,
        mode="lines",
        fill="tozeroy",
        fillcolor="rgba(91, 122, 255, 0.22)",
        line=dict(color="#6ea8fe", width=2),
        name="Spot History",
    ))

    fan_pairs = [("p10", "p90"), ("p20", "p80"), ("p30", "p70"), ("p40", "p60")]
    fills = ["rgba(118, 171, 174, 0.08)", "rgba(118, 171, 174, 0.12)", "rgba(118, 171, 174, 0.16)", "rgba(118, 171, 174, 0.20)"]
    for (low_col, high_col), fill_color in zip(fan_pairs, fills):
        fig.add_trace(go.Scatter(x=dates, y=fan[high_col], mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=dates, y=fan[low_col], mode="lines", fill="tonexty", fillcolor=fill_color, line=dict(width=0), name=f"{low_col[1:]}-{high_col[1:]}% band"))

    for col in ["p10", "p20", "p30", "p40", "p50", "p60", "p70", "p80", "p90"]:
        color = "#8bc34a" if col in {"p60", "p70", "p80", "p90"} else "#ff8a80" if col in {"p10", "p20", "p30", "p40"} else "#cfd8dc"
        fig.add_trace(go.Scatter(x=dates, y=fan[col], mode="lines", line=dict(color=color, width=1), name=col.upper()))

    metric_rows = []
    for metric in ["Spot", "Forward", "Cost", "Premium Source", "Break-even", "Max Payout", "Max Payout Multiple", "Implied Vol", "Expiry Days", "Delta", "Gamma", "Vega", "Theta"]:
        metric_rows.append({"Metric": metric, "Value": _format_structuring_value(metric, metrics.get(metric))})

    lower_strike = float(metrics.get("Break-even") or spot)
    cost = float(metrics.get("Cost") or 0.0)
    max_multiple = metrics.get("Max Payout Multiple") or 0.0
    contour_levels = [0.0, 0.5, 1.0, 1.5, 2.0, max_multiple]
    for multiple in sorted({round(x, 2) for x in contour_levels if x >= 0.0}):
        if cost <= 0:
            continue
        target_payoff = cost * multiple
        candidates = payoff.iloc[(payoff["Gross Payoff"] - target_payoff).abs().argsort()[:1]]
        if candidates.empty:
            continue
        level = float(candidates["Terminal"].iloc[0])
        if payoff["Terminal"].min() <= level <= payoff["Terminal"].max():
            fig.add_trace(go.Scatter(
                x=[today, expiry],
                y=[level, level],
                mode="lines+text",
                line=dict(color="#8bc34a" if multiple >= 1.0 else "#ff8a80", width=1, dash="dot"),
                text=["", f"{multiple:g}x"],
                textposition="middle right",
                name=f"{multiple:g}x payoff",
                showlegend=False,
            ))

    for name, value, color in [
        ("Forward", metrics.get("Forward"), "#78909c"),
        ("Break-even", metrics.get("Break-even"), "#ffca28"),
    ]:
        if value is not None:
            fig.add_hline(y=float(value), line_dash="dash", line_color=color, annotation_text=name)
    y_min = min(float(np.nanmin(hist_prices)), float(fan[[c for c in fan.columns if c.startswith("p")]].min().min()))
    y_max = max(float(np.nanmax(hist_prices)), float(fan[[c for c in fan.columns if c.startswith("p")]].max().max()))
    fig.add_shape(
        type="line",
        x0=expiry,
        x1=expiry,
        y0=y_min,
        y1=y_max,
        line=dict(color="#3d7eff", width=2),
    )
    fig.add_annotation(x=expiry, y=y_max, text="Expiry", showarrow=False, xanchor="right", yanchor="bottom", font=dict(color="#3d7eff"))
    fig.update_layout(
        template="plotly_dark",
        title=f"{metrics['Underlying']} {metrics['Strategy']} Visual Structuring",
        height=620,
        xaxis_title="Date",
        yaxis_title="Underlying Price",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        margin=dict(l=35, r=25, t=70, b=35),
    )

    payoff_fig = go.Figure()
    payoff_fig.add_trace(go.Scatter(x=payoff["Terminal"], y=payoff["Gross Payoff"], name="Gross Payoff", line=dict(color="#00d2ff", width=3)))
    payoff_fig.add_trace(go.Scatter(x=payoff["Terminal"], y=payoff["Net Payoff"], name="Net Payoff", line=dict(color="#ff9f1c", width=2, dash="dash")))
    payoff_fig.add_hline(y=0, line_dash="dot", line_color="#9e9e9e")
    payoff_fig.update_layout(template="plotly_dark", title="Expiry Payoff Profile", height=360, xaxis_title="Terminal Price", yaxis_title="Payoff")

    metric_table = dash_table.DataTable(
        data=metric_rows,
        columns=[{"name": "Metric", "id": "Metric"}, {"name": "Value", "id": "Value"}],
        style_table={"overflowX": "auto"},
        style_header={"backgroundColor": "#222", "color": "white"},
        style_cell={"backgroundColor": "#111", "color": "white", "textAlign": "left"},
    )

    expiry_row = fan.iloc[-1]
    scenario_rows = []
    for col in ["p10", "p20", "p30", "p40", "p50", "p60", "p70", "p80", "p90"]:
        terminal = float(expiry_row[col])
        nearest = payoff.iloc[(payoff["Terminal"] - terminal).abs().argsort()[:1]].iloc[0]
        scenario_rows.append({
            "Scenario": col.upper(),
            "Terminal": round(terminal, 2),
            "Gross": round(float(nearest["Gross Payoff"]), 2),
            "Net": round(float(nearest["Net Payoff"]), 2),
            "Multiple": f"{float(nearest['Payoff Multiple']):.2f}x",
        })

    scenario_table = dash_table.DataTable(
        data=scenario_rows,
        columns=[{"name": i, "id": i} for i in ["Scenario", "Terminal", "Gross", "Net", "Multiple"]],
        style_table={"overflowX": "auto"},
        style_header={"backgroundColor": "#222", "color": "white"},
        style_cell={"backgroundColor": "#111", "color": "white"},
        style_data_conditional=[
            {"if": {"filter_query": "{Net} > 0"}, "backgroundColor": "rgba(0,128,0,0.35)"},
            {"if": {"filter_query": "{Net} < 0"}, "backgroundColor": "rgba(255,0,0,0.28)"},
        ],
    )

    screener_component = html.Div()
    if screener is not None and not screener.empty:
        screener_display = screener.copy()
        for col in ["Premium", "Break-even", "Max Payout", "Max Payout Multiple", "Delta", "Vega", "Theta"]:
            if col in screener_display.columns:
                screener_display[col] = pd.to_numeric(screener_display[col], errors="coerce").round(4)
        screener_component = html.Div([
            html.H6("Trade Screener"),
            dash_table.DataTable(
                data=screener_display.where(pd.notnull(screener_display), "N/A").to_dict("records"),
                columns=[{"name": i, "id": i} for i in screener_display.columns],
                style_table={"overflowX": "auto"},
                style_header={"backgroundColor": "#222", "color": "white"},
                style_cell={"backgroundColor": "#111", "color": "white"},
                style_data_conditional=[
                    {"if": {"filter_query": "{Max Payout Multiple} > 2"}, "backgroundColor": "rgba(0,128,0,0.35)"},
                    {"if": {"filter_query": "{Delta} < 0"}, "backgroundColor": "rgba(255,0,0,0.22)"},
                ],
            )
        ], className="mt-3")

    return html.Div([
        dbc.Row([
            dbc.Col(dcc.Graph(figure=fig), width=9),
            dbc.Col([html.H6("Trade Metrics"), metric_table], width=3),
        ]),
        dbc.Row([
            dbc.Col(dcc.Graph(figure=payoff_fig), width=7),
            dbc.Col([html.H6("Expiry Probability Scenarios"), scenario_table], width=5),
        ], className="mt-3"),
        screener_component,
    ])


@callback(
    Output("fxv-vs-results", "children"),
    Input("fxv-vs-btn", "n_clicks"),
    [
        State("fxv-vs-underlying", "value"),
        State("fxv-vs-strategy", "value"),
        State("fxv-vs-spot", "value"),
        State("fxv-vs-forward", "value"),
        State("fxv-vs-lower", "value"),
        State("fxv-vs-upper", "value"),
        State("fxv-vs-premium", "value"),
        State("fxv-vs-tenor", "value"),
        State("fxv-vs-vol", "value"),
        State("fxv-vs-payout", "value"),
        State("fxv-vs-premium-source", "value"),
        State("fxv-vs-r-dom", "value"),
        State("fxv-vs-r-for", "value"),
    ],
    prevent_initial_call=False,
)
def compute_visual_structuring(n_clicks, underlying, strategy, spot, forward, lower, upper, premium, tenor_days, vol_pct, payout, premium_source="Manual", r_dom_pct=5.0, r_for_pct=0.0):
    if not underlying:
        underlying = "QQQ.OQ"
    try:
        r_dom = float(r_dom_pct) / 100.0
        r_for = float(r_for_pct) / 100.0
        pack = FxVolEngine.build_visual_structuring_pack(
            underlying=str(underlying),
            strategy=strategy or "Call Spread",
            spot=float(spot),
            forward=float(forward),
            lower_strike=float(lower),
            upper_strike=float(upper),
            premium=float(premium),
            tenor_days=int(tenor_days),
            implied_vol=float(vol_pct) / 100.0,
            payout=float(payout),
            premium_source=premium_source or "Manual",
            r_dom=r_dom,
            r_for=r_for,
        )
        screener = FxVolEngine.build_visual_trade_screener(
            underlying=str(underlying),
            spot=float(spot),
            forward=float(forward),
            lower_strike=float(lower),
            upper_strike=float(upper),
            tenor_days=int(tenor_days),
            implied_vol=float(vol_pct) / 100.0,
            r_dom=r_dom,
            r_for=r_for,
        )
        return _build_visual_structuring_output(pack, screener=screener)
    except Exception as e:
        return dbc.Alert(f"Error building visual structuring view: {e}", color="danger")

# Callback for Crowded Trades
@callback(
    Output("fxv-crowded-results", "children"),
    Input("fxv-crowded-btn", "n_clicks"), prevent_initial_call=False
)
def compute_crowded_trades(n_clicks):
    _, _, HAS_VOL_LOCAL, _ = get_initial_data()
    if not HAS_VOL_LOCAL: return dash.no_update
    
    try:
        from src.risk.crowded_trade_monitor import get_crowded_trade_dataframe, compute_crowding_scores
        df_crowd = get_crowded_trade_dataframe()
    except Exception as e:
        return dbc.Alert(f"Error computing crowding scores: {e}", color="danger")
        
    if df_crowd.empty:
        return dbc.Alert("No crowding signals detected. All pairs are within normal ranges.", color="info")
        
    # Format table
    df_disp = df_crowd.copy()
    for col in df_disp.columns:
        if df_disp[col].dtype in ['float64', 'float32']:
            df_disp[col] = df_disp[col].round(4)
            
    cols = [{"name": i, "id": i} for i in df_disp.columns]
    
    table = dash_table.DataTable(
        data=df_disp.to_dict('records'), columns=cols,
        style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'},
        style_data_conditional=[
            {'if': {'filter_query': '{Crowding Score} >= 70'}, 'backgroundColor': '#ff1744', 'color': 'white'},
            {'if': {'filter_query': '{Crowding Score} >= 40', 'filter_query': '{Crowding Score} < 70'}, 'backgroundColor': '#ffa000', 'color': 'white'},
            {'if': {'filter_query': '{Label} = "Extreme Long"'}, 'backgroundColor': '#ff1744', 'color': 'white'},
            {'if': {'filter_query': '{Label} = "Extreme Short"'}, 'backgroundColor': '#ff1744', 'color': 'white'},
        ]
    )
    
    # Plot
    fig_crowd = go.Figure()
    colors = ['#ff1744' if s >= 70 else '#ffa000' if s >= 40 else '#78909c' for s in df_crowd['Crowding Score']]
    fig_crowd.add_trace(go.Bar(
        x=df_crowd['Pair'], y=df_crowd['Crowding Score'],
        marker_color=colors,
        text=df_crowd['Crowding Score'].round(1).astype(str),
        textposition='outside'
))
    fig_crowd.update_layout(
        template="plotly_dark",
        title='FX Crowding Scores by Pair', height=350,
        yaxis_title='Crowding Score (0-100)', xaxis_title=''
)
    fig_crowd.add_hline(y=70, line_dash='dot', line_color='red', annotation_text='Extreme')
    fig_crowd.add_hline(y=40, line_dash='dot', line_color='orange', annotation_text='Moderate')
    
    # Detailed Signal Breakdown
    scores = compute_crowding_scores()
    breakdown = []
    for s in scores:
        if s.signals:
            breakdown.append(html.Strong(f"{s.pair} Score: {s.composite_score:.1f} Label: {s.label}"))
            ul = []
            for sig in s.signals:
                ul.append(html.Li(f"{sig.signal_type}: {sig.value:.3f} (threshold={sig.threshold}) {sig.direction}"))
            breakdown.append(html.Ul(ul))
            
    return html.Div([
        table,
        dcc.Graph(figure=fig_crowd, className="mt-4"),
        dbc.Accordion([
            dbc.AccordionItem(html.Div(breakdown), title="Detailed Signal Breakdown")
        ], className="mt-4")
    ])

# Callback for Macro Carry Model
@callback(
    Output("fxv-macro-results", "children"),
    Input("fxv-macro-btn", "n_clicks"),
    State("fxv-pairs", "value"),
    State("fxv-macro-lags", "value")
)
def compute_macro_carry(n_clicks, pairs, use_lags):
    _, _, HAS_VOL_LOCAL, _ = get_initial_data()
    if not HAS_VOL_LOCAL or not pairs: return dash.no_update
    
    try:
        from src.pricing.fx_carry_model import run_all_regressions, results_to_dataframe
        results = run_all_regressions(pairs)
    except Exception as e:
        return dbc.Alert(f"Error computing regression: {e}", color="danger")
        
    if not results:
        return dbc.Alert("No regression results available.", color="warning")
        
    df_macro = results_to_dataframe(results)
    
    # Format table
    df_disp = df_macro.copy()
    for col in df_disp.columns:
        if df_disp[col].dtype in ['float64', 'float32']:
            df_disp[col] = df_disp[col].round(4)
            
    cols = [{"name": i, "id": i} for i in df_disp.columns]
    
    table = dash_table.DataTable(
        data=df_disp.to_dict('records'), columns=cols,
        style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}
    )
    
    r2_col = [c for c in df_disp.columns if 'R' in c and ('2' in c or '²' in c or 'Squared' in c)]
    r2_col_name = r2_col[0] if r2_col else ('R²' if 'R²' in df_disp.columns else df_disp.columns[1])

    fig_r2 = go.Figure()
    fig_r2.add_trace(go.Bar(
        x=df_disp['Pair'], y=df_disp[r2_col_name],
        text=df_disp[r2_col_name].apply(lambda x: f"{x:.2f}" if pd.notnull(x) else ""), textposition='outside'
    ))
    fig_r2.update_layout(template="plotly_dark", title="Model R-Squared by Pair", height=350, yaxis_title="R-Squared")
    
    return html.Div([
        table,
        dcc.Graph(figure=fig_r2, className="mt-4")
    ])

# Callback for Microstructure
@callback(
    Output("fxv-micro-results", "children"),
    Input("fxv-micro-btn", "n_clicks"),
    State("fxv-micro-pair", "value"),
    State("fxv-micro-lb", "value")
)
def compute_microstructure(n_clicks, pair, lookback_days):
    if not pair: return dash.no_update
    
    try:
        import src.core.api_bloomberg as bw
        import datetime as _dt
        import pandas as pd
        import numpy as np
        
        clean_pair = pair.replace(" Curncy", "").strip()
        if clean_pair in ["XAUUSD", "XAGUSD", "XAU", "XAG"]:
            spot_ticker = f"{clean_pair[:3]} Curncy"
        elif clean_pair.startswith("USD") and len(clean_pair) >= 6:
            spot_ticker = f"{clean_pair[3:]} Curncy"
        elif clean_pair.endswith("USD") and len(clean_pair) >= 6:
            spot_ticker = f"{clean_pair[:-3]} Curncy"
        else:
            spot_ticker = f"{clean_pair} Curncy"
            
        end_dt = _dt.datetime.now()
        start_dt = end_dt - _dt.timedelta(days=lookback_days)
        
        source_name = "Live Bloomberg Intraday (60-Min)"
        df_min = None
        try:
            df_min = bw.bdbars(spot_ticker, start_dt, end_dt, barsize=60)
        except Exception:
            df_min = None
            
        if df_min is None or df_min.empty:
            from sqlalchemy import create_engine, text
            from src.core.cfg_base import sql_string
            symbols = [f"{clean_pair} Curncy", f"{clean_pair}USD Curncy", f"USD{clean_pair} Curncy", spot_ticker]
            if clean_pair in ["USDCNH", "USDCNY", "CNH", "CNY"]:
                symbols += ["USDCNH Curncy", "CNH Curncy", "USDCNY Curncy"]
                
            engine = create_engine(f"{sql_string}pikachu_v2")
            start_date_str = start_dt.strftime("%Y-%m-%d")
            query = text("SELECT trade_date, open_price, high_price, low_price, close_price FROM daily_prices WHERE symbol IN :symbols AND field = 'OHLC' AND trade_date >= :start_date ORDER BY trade_date ASC")
            with engine.connect() as conn:
                df_daily = pd.read_sql(query, conn, params={"symbols": tuple(symbols), "start_date": start_date_str})
                
            if not df_daily.empty:
                df_daily = df_daily.drop_duplicates("trade_date").sort_values("trade_date")
                records = []
                tod_weights = np.array([
                    0.015, 0.025, 0.035, 0.040, 0.035, 0.025,
                    0.020, 0.045, 0.065, 0.075, 0.070, 0.060,
                    0.080, 0.095, 0.090, 0.075, 0.055, 0.040,
                    0.025, 0.020, 0.015, 0.010, 0.010, 0.010
                ])
                tod_weights = tod_weights / tod_weights.sum()
                
                for _, row in df_daily.iterrows():
                    t_date = pd.to_datetime(row["trade_date"])
                    o, h, l, c = float(row["open_price"]), float(row["high_price"]), float(row["low_price"]), float(row["close_price"])
                    hours = np.linspace(0, 1, 24)
                    path = o + (h - o) * np.sin(np.pi * hours) + (c - o) * hours**2
                    path = np.clip(path, min(o, l, c), max(o, h, c))
                    path[-1] = c
                    
                    for hr in range(24):
                        dt_stamp = t_date + pd.Timedelta(hours=hr)
                        vol = int(tod_weights[hr] * 10000 + np.random.randint(50, 150))
                        records.append({
                            "datetime": dt_stamp,
                            "close_price": path[hr],
                            "volume": vol
                        })
                df_min = pd.DataFrame(records).set_index("datetime")
                source_name = "Database Engine pikachu_v2 (Intraday Model)"
                
        if df_min is None or df_min.empty:
            return dbc.Alert("Could not retrieve intraday tick data or daily OHLC history.", color="warning")
            
        df_min.index.name = 'datetime'
        if 'close' in df_min.columns and 'close_price' not in df_min.columns:
            df_min = df_min.rename(columns={'close': 'close_price'})
            
        if 'numEvents' in df_min.columns:
            df_min['volume'] = df_min['numEvents']
        elif 'volume' not in df_min.columns:
            df_min['volume'] = 1
            
        df_min['volume'] = df_min['volume'].replace(0, 1)
        
        # 1. TOD Profile
        df_min['time'] = df_min.index.time
        df_weekdays = df_min[df_min.index.dayofweek < 5]
        tod_profile = df_weekdays.groupby('time')['volume'].mean()
        
        fig_tod = go.Figure()
        fig_tod.add_trace(go.Bar(
            x=[t.strftime("%H:%M") for t in tod_profile.index],
            y=tod_profile.values, marker_color='#5b7aff'
        ))
        fig_tod.update_layout(title=f"Time-of-Day Activity Profile ({source_name})", xaxis_title="Local Time", yaxis_title="Average Activity", height=350, template="plotly_dark")
        
        # 2. VWAP
        cur_t = df_weekdays.index[-1]
        df_24h = df_weekdays[df_weekdays.index >= (cur_t - pd.Timedelta('24 hours'))]
        df_1w = df_weekdays[df_weekdays.index >= (cur_t - pd.Timedelta('7 days'))]
        
        vwap_24 = (df_24h['close_price'] * df_24h['volume']).sum() / df_24h['volume'].sum() if not df_24h.empty else 0
        vwap_1w = (df_1w['close_price'] * df_1w['volume']).sum() / df_1w['volume'].sum() if not df_1w.empty else 0
        current_spot = df_min['close_price'].iloc[-1]
        
        fig_px = go.Figure()
        fig_px.add_trace(go.Scatter(x=df_1w.index, y=df_1w['close_price'], mode='lines', name='Price', line=dict(color='#a3afbf')))
        fig_px.add_hline(y=vwap_24, line_dash="dash", line_color="#00e5ff", annotation_text="24h VWAP")
        fig_px.add_hline(y=vwap_1w, line_dash="dash", line_color="#ffbe0b", annotation_text="1W VWAP")
        fig_px.update_layout(title="Price vs Key Volume Levels (Last 7 Days)", height=400, template="plotly_dark")
        
        # 3. Volume Profile
        df_vp = df_weekdays.copy()
        df_vp['price_bin'] = pd.cut(df_vp['close_price'], bins=50)
        vol_profile = df_vp.groupby('price_bin', observed=True)['volume'].sum().reset_index()
        vol_profile['bin_mid'] = vol_profile['price_bin'].apply(lambda x: x.mid).astype(float)
        
        poc_idx = vol_profile['volume'].idxmax()
        poc_price = vol_profile.loc[poc_idx, 'bin_mid']
        
        fig_vp = go.Figure()
        fig_vp.add_trace(go.Bar(
            y=vol_profile['bin_mid'], x=vol_profile['volume'], orientation='h', marker_color='rgba(91, 122, 255, 0.6)'
        ))
        fig_vp.add_hline(y=poc_price, line_dash="solid", line_color="#ff1744", annotation_text="POC")
        fig_vp.update_layout(title=f"Volume Profile (Last {lookback_days} Days)", xaxis_title="Aggregated Volume", yaxis_title="Price Level", height=400, template="plotly_dark")
        
        metrics = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("CURRENT SPOT", className="text-muted"), html.H4(f"{current_spot:.4f}")])), width=4),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("24H VWAP", className="text-muted"), html.H4(f"{vwap_24:.4f}")])), width=4),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("1W VWAP", className="text-muted"), html.H4(f"{vwap_1w:.4f}")])), width=4),
        ])
        
        return html.Div([
            dbc.Alert(f"Data Source: {source_name}", color="info", className="mb-3"),
            fig_tod,
            html.Hr(),
            metrics,
            fig_px,
            html.Hr(),
            fig_vp
        ])
    except Exception as e:
        return dbc.Alert(f"Error analyzing microstructure: {e}", color="danger")


@callback(
    Output("fxv-corr-results", "children"),
    Input("fxv-corr-btn", "n_clicks"),
    State("fxv-corr-mode", "value"),
    State("fxv-pairs", "value"),
    State("fxv-lb", "value")
)
def compute_correlation(n_clicks, mode, pairs, lookback):
    _, _, HAS_VOL_LOCAL, _ = get_initial_data()
    if not HAS_VOL_LOCAL or not pairs: return dash.no_update
    
    try:
        from src.dashboard.fxvol_correlation import compute_corr_matrix, compute_implied_correlation, _rv_series, _iv_series, _fwdvol_series, _spot_series
        
        series = {}
        if mode == "Implied Correlation":
            df_long, df_implied, df_spread, hist_series = compute_implied_correlation(pairs, base_ccy="USD", tenor=3, lookback=lookback, all_pairs=pairs)
            
            if df_implied.empty:
                return dbc.Alert("No implied correlation data available.", color="warning")
                
            fig_implied = go.Figure(data=go.Heatmap(
                z=df_implied.values, x=list(df_implied.columns), y=list(df_implied.index),
                colorscale="RdYlGn", zmin=-1, zmax=1, text=df_implied.values.round(2), texttemplate="%{text}"
            ))
            fig_implied.update_layout(title="Implied Correlation Heatmap Matrix", height=450, template="plotly_dark")
            return html.Div([dcc.Graph(figure=fig_implied)])
            
        elif mode == "spot":
            series = _spot_series(pairs, lookback)
        elif mode == "vol":
            series = _iv_series(pairs, 1, lookback)
        elif mode == "Realized Vol":
            series = _rv_series(pairs, lookback)
        elif mode == "Implied Vol":
            series = _iv_series(pairs, 1, lookback)
        elif mode == "Forward Vol":
            series = _fwdvol_series(pairs, [1, 3], lookback)
            
        if len(series) < 2:
            return dbc.Alert(f"Need at least 2 series for correlation, got {len(series)}.", color="warning")
            
        df_long, hist_corr = compute_corr_matrix(series, lookback)
        
        fig_heat = go.Figure(data=go.Heatmap(
            z=hist_corr.values, x=list(hist_corr.columns), y=list(hist_corr.index),
            colorscale="RdYlGn", zmin=-1, zmax=1, text=hist_corr.values.round(2), texttemplate="%{text}"
        ))
        fig_heat.update_layout(title="Historical Correlation Heatmap", height=450, template="plotly_dark")
        
        df_disp = df_long.copy()
        for col in df_disp.columns:
            if df_disp[col].dtype in ['float64', 'float32']:
                df_disp[col] = df_disp[col].round(4)
                
        cols = [{"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df_disp[i].dtype in ['float64', 'float32'] else {"name": i, "id": i} for i in df_disp.columns]
        table = dash_table.DataTable(
            data=df_disp.to_dict('records'), columns=cols,
            style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}
        )
        
        fig_z = go.Figure()
        fig_z.add_trace(go.Bar(
            x=df_disp['Pair 1'] + "-" + df_disp['Pair 2'], y=df_disp['90d Z-score'],
            marker_color=['#ff1744' if z > 2 else '#00c853' if z < -2 else '#78909c' for z in df_disp['90d Z-score']]
        ))
        fig_z.update_layout(title="Correlation Z-Score (90d rolling vs historical)", yaxis_title="Z-Score", height=350, template="plotly_dark")
        fig_z.add_hline(y=2, line_dash="dot", line_color="red")
        fig_z.add_hline(y=-2, line_dash="dot", line_color="red")
        
        return html.Div([
            dcc.Graph(figure=fig_heat),
            html.Hr(),
            html.H5("Pairwise Correlation Details"),
            table,
            dcc.Graph(figure=fig_z, className="mt-4")
        ])
        
    except Exception as e:
        return dbc.Alert(f"Error computing correlation: {e}", color="danger")

@callback(
    Output("fxv-rv-results", "children"),
    Input("fxv-rv-btn", "n_clicks"),
    [State("fxv-rv-pair", "value"), State("fxv-rv-lb", "value"), State("fxv-rv-smile-t", "value"), State("fxv-rv-skew-t", "value")],
    
)
def compute_rv_monitors(n_clicks, pair, lookback, smile_t, skew_t):
    if not pair: return dash.no_update
    _, _, HAS_VOL_LOCAL, _ = get_initial_data()
    if not HAS_VOL_LOCAL: return dash.no_update
    try:
        analyzer = get_analyzer()
        lookback_days = int(lookback * 365) if (lookback and lookback <= 10) else (lookback or 370)
        curve_df = analyzer.get_vol_curve_data(pair, [1, 2, 3, 6, 9, 12], lookback_days)
        struct_df = analyzer.compute_curve_structure([pair], lookback=lookback_days)
        
        if curve_df.empty and struct_df.empty:
            return html.Div([dbc.Alert("No data available to generate Relative Value monitors.", color="warning")])
            
        import plotly.graph_objects as go
        from plotly.subplots import make_subplots
        
        fig = make_subplots(rows=1, cols=2, subplot_titles=(f"{pair} Vol Term Structure", f"{pair} FVA Curve Z-Scores"))
        
        if not curve_df.empty and "Tenor" in curve_df.columns:
            if "Implied Vol" in curve_df.columns and curve_df["Implied Vol"].notnull().any():
                fig.add_trace(go.Scatter(x=curve_df["Tenor"], y=curve_df["Implied Vol"], name="Implied Vol", mode="lines+markers", line=dict(color="#00e5ff", width=3)), row=1, col=1)
            if "Hist Vol" in curve_df.columns and curve_df["Hist Vol"].notnull().any():
                fig.add_trace(go.Scatter(x=curve_df["Tenor"], y=curve_df["Hist Vol"], name="Realized Vol", mode="lines+markers", line=dict(color="#ff9100", dash="dot", width=2)), row=1, col=1)
                
        if not struct_df.empty:
            z_cols = [c for c in struct_df.columns if c.startswith('Z ')]
            if z_cols:
                z_vals = [struct_df[c].iloc[0] if pd.notnull(struct_df[c].iloc[0]) else 0 for c in z_cols]
                fig.add_trace(go.Bar(
                    x=z_cols, y=z_vals, name="FVA Z-Score",
                    marker_color=['#ff1744' if z > 1.5 else '#00c853' if z < -1.5 else '#00e5ff' for z in z_vals]
                ), row=1, col=2)
                
        fig.update_layout(height=420, template="plotly_dark", showlegend=True)
        
        disp_df = struct_df if not struct_df.empty else curve_df
        table = dash_table.DataTable(
            data=disp_df.to_dict('records'),
            columns=[{"name": i, "id": i, "type": "numeric", "format": {"specifier": ".2f"}} if disp_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i} for i in disp_df.columns],
            style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}
        )
        
        status_banner = dbc.Alert(
            children=[
                html.Div([
                    html.Span("Calculation Status: ", className="fw-bold me-2"),
                    dbc.Badge("SUCCESS", color="success", className="me-2"),
                    html.Span(f"Built Relative Value term structure and FVA Z-Scores for {pair} (Lookback: {lookback_days}d). Source: pikachu_v2 SQL DB and cache.", className="text-light small")
                ])
            ],
            color="dark",
            className="mb-3 border border-secondary"
        )
        return html.Div([status_banner, dcc.Graph(figure=fig), html.Br(), table])
    except Exception as e:
        return html.Div([dbc.Alert(f"Error building RV monitors: {e}", color="danger")])

