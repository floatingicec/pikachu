import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
from src.dash_app.components.perspective_grid import PerspectiveDataTable
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from datetime import date

from src.analytics.engines.relative_value_engine import RelativeValueEngine
from src.dash_app.app import app
from src.dash_app.components.factor_basket_lab_view import (
    build_factor_basket_lab_layout,
    register_factor_basket_lab_callbacks,
)
from src.dash_app.components.win_rate_odds_view import (
    build_win_rate_odds_layout,
    register_win_rate_odds_callbacks,
)

_RV_PRESETS = {
    "gold_real10y": ("XAU Curncy", "US10Y_REAL", True),
    "eur_gbp": ("EURUSD Curncy", "GBPUSD Curncy", False),
    "eur_jpy": ("EURUSD Curncy", "USDJPY Curncy", False),
    "cl_hg": ("CL1 Comdty", "HG1 Comdty", False),
}


def _create_rv_pair_layout():
    return html.Div([
        html.H5("Stat Arb & Relative Value Pair Trading"),
        html.P("Computes causal Engle-Granger Cointegration, Rolling Hedge Ratios, Spread Z-Scores, Real-Yield Overlays, and Multi-Pair Johansen VECM Screening.", className="text-muted"),
        
        dbc.Row([
            dbc.Col([
                html.Label("Macro RV Preset"),
                dcc.Dropdown(
                    id="rv-preset",
                    options=[
                        {"label": "Gold vs 10Y US Real Yield (Inverted)", "value": "gold_real10y"},
                        {"label": "EURUSD vs GBPUSD", "value": "eur_gbp"},
                        {"label": "EURUSD vs USDJPY", "value": "eur_jpy"},
                        {"label": "WTI Crude vs Copper", "value": "cl_hg"},
                    ],
                    placeholder="Choose a Macro RV Preset...",
                    clearable=True,
                    className="text-dark mb-2",
                ),
            ], md=4, xs=12),
            dbc.Col([
                dbc.Switch(id="rv-invert-rhs", label="Invert Right Axis (Real-Yield Overlay)", value=False, className="mt-4"),
            ], md=4, xs=12),
        ], className="mb-2"),

        dbc.Row([
            dbc.Col([
                html.Label("Asset 1 (Y)"),
                dcc.Input(id="rv-asset1", value="EURUSD Curncy", type="text", className="form-control mb-3")
            ], md=3, xs=12),
            dbc.Col([
                html.Label("Asset 2 (X) — alias e.g. US10Y_REAL"),
                dcc.Input(id="rv-asset2", value="GBPUSD Curncy", type="text", className="form-control mb-3")
            ], md=3, xs=12),
            dbc.Col([
                html.Label("Lookback (Days)"),
                dcc.Input(id="rv-lookback", value=500, type="number", className="form-control mb-3")
            ], md=2, xs=6)
        ]),
        
        dbc.Button("Compute Relative Value", id="compute-rv-btn", color="primary", className="mb-3"),
        
        dcc.Loading([
            html.Div(id="rv-output-container")
        ]),
        html.Hr(className="my-4"),
        html.H5("Multi-Pair Johansen VECM Cointegration Screener (252D)"),
        dbc.Button("Run Johansen VECM Screener", id="run-johansen-btn", color="secondary", size="sm", className="mb-3"),
        dcc.Loading([
            html.Div(id="rv-johansen-output")
        ]),
    ])


def _render_johansen_screener():
    try:
        eng = RelativeValueEngine()
        jdf = eng.screen_johansen_vecm(lookback_days=252)
    except Exception as exc:
        return dbc.Alert(f"Johansen VECM screener error: {exc}", color="warning")
    if jdf is None or jdf.empty:
        return dbc.Alert("No multi-pair history available for Johansen VECM screening.", color="warning")
    return PerspectiveDataTable(
        id="rv-johansen-table",
        data=jdf.to_dict("records"),
        columns=[
            {"name": c, "id": c, "type": "numeric", "format": {"specifier": ".4f"}}
            if jdf[c].dtype in ["float64", "float32"] else {"name": c, "id": c}
            for c in jdf.columns
        ],
        style_table={"overflowX": "auto"},
        style_cell={"textAlign": "left", "padding": "6px"},
        style_header={"backgroundColor": "rgb(30, 30, 30)", "color": "white", "fontWeight": "bold"},
        style_data={"backgroundColor": "rgb(50, 50, 50)", "color": "white"},
        style_data_conditional=[
            {"if": {"filter_query": '{Johansen Coint} = "YES"', "column_id": "Johansen Coint"}, "color": "#00c853", "fontWeight": "bold"},
            {"if": {"filter_query": '{Signal} contains "Long"'}, "color": "#00c853", "fontWeight": "bold"},
            {"if": {"filter_query": '{Signal} contains "Short"'}, "color": "#ff5252", "fontWeight": "bold"},
        ],
    )

def _create_risk_regime_layout():
    return html.Div([
        html.H5("PCA Risk Regime Classifier"),
        html.P("Rolling 63-day PCA on SPX, RTY, TLT, HYG, VIX, MOVE, CL1, HG1, EURUSD, DXY. "
               "Risk-On = PC1 positive + >=60% assets aligned. "
               "Risk-Off = PC1 negative + >=60% aligned. "
               "Divergent = mixed signals or PC2 explains >40% variance.", className="text-muted"),
        
        dbc.Button("Compute Regime", id="compute-regime-btn", color="primary", className="mb-3"),
        
        dcc.Loading([
            html.Div(id="regime-output-container")
        ])
    ])

def _create_cip_basis_layout():
    return html.Div([
        html.H5("Cross-Currency Basis (CIP Deviation)"),
        html.P("CIP basis = forward-implied rate - USD swap rate. "
               "Negative = USD funding premium (dollar shortage). "
               "Positive = foreign currency funding premium.", className="text-muted"),
        
        dbc.Button("Compute CIP Basis", id="compute-cip-btn", color="primary", className="mb-3"),
        
        dcc.Loading([
            html.Div(id="cip-output-container")
        ])
    ])

def _create_funding_stress_layout():
    return html.Div([
        html.H5("Funding & Liquidity Stress Monitor"),
        html.P("Composite funding stress index from FX carry z-scores, "
               "cross-sectional dispersion, and CIP basis deviations.", className="text-muted"),
        
        dbc.Button("Load Funding Stress", id="load-funding-stress-btn", color="primary", className="mb-3"),
        
        dcc.Loading([
            html.Div(id="funding-stress-output-container")
        ])
    ])

def _create_fx_marfa_layout():
    return html.Div([
        html.H5("FX MarFA PCA Screener"),
        html.P("BNP-inspired fair-value residual screen: PCA explains common FX factors, residual z-scores flag rich/cheap currencies.", className="text-muted"),
        
        dbc.Row([
            dbc.Col([
                html.Label("PCA Lookback"),
                dcc.Slider(id="marfa-lookback", min=126, max=500, step=21, value=252, marks={126:"126d", 252:"252d", 500:"500d"})
            ], width=6),
            dbc.Col([
                html.Label("Components"),
                dcc.Slider(id="marfa-components", min=1, max=5, step=1, value=3, marks={i:str(i) for i in range(1,6)})
            ], width=6)
        ], className="mb-4"),
        
        dbc.Button("Run Screener", id="run-marfa-btn", color="primary", className="mb-3"),
        
        dcc.Loading([
            html.Div(id="marfa-output-container")
        ])
    ])

def _create_bnp_signals_layout():
    return html.Div([
        html.H5("BNP Signals & Backtests"),
        html.P("Combined Phase 2 signal layer: Gold LPPLS regimes, FX MarFA residuals, and commodity dislocation pair strategies.", className="text-muted"),
        
        dbc.Button("Compute Signals", id="compute-bnp-btn", color="primary", className="mb-3"),
        
        dcc.Loading([
            html.Div(id="bnp-output-container")
        ])
    ])

def _create_factor_lab_layout():
    return build_factor_basket_lab_layout("ca-fbl", default_asset_class="Credit / Cross-Asset")


def layout():
    return dbc.Container([
        html.H3("Cross-Asset Correlation, Risk Regime & CIP Analytics", className="mb-3"),
        dbc.Tabs(
            [
                dbc.Tab(label="Risk Regime", tab_id="cross-asset-risk-regime-tab"),
                dbc.Tab(label="Relative Value Pairs", tab_id="cross-asset-relative-value-tab"),
                dbc.Tab(label="CIP Basis Monitor", tab_id="cross-asset-cip-basis-tab"),
                dbc.Tab(label="Funding Stress", tab_id="cross-asset-funding-stress-tab"),
                dbc.Tab(label="FX MarFA PCA", tab_id="cross-asset-fx-marfa-tab"),
                dbc.Tab(label="BNP Signals", tab_id="cross-asset-bnp-signals-tab"),
                dbc.Tab(label="Factor Basket Lab", tab_id="cross-asset-factor-lab-tab"),
                dbc.Tab(label="🎯 Win-Rate vs. Odds (CICC)", tab_id="cross-asset-winrate-odds-tab"),
            ],
            id="cross-asset-tabs",
            active_tab="cross-asset-risk-regime-tab",
        ),
        html.Div(id="cross-asset-tab-content", className="p-3 border border-top-0 rounded-bottom"),
    ], fluid=True, className="mt-4")


register_factor_basket_lab_callbacks(app, "ca-fbl")
register_win_rate_odds_callbacks(app)


@callback(
    Output("cross-asset-tab-content", "children"),
    Input("cross-asset-tabs", "active_tab"),
    prevent_initial_call=False,
)
def render_cross_asset_tab(active_tab):
    """Mount the active sub-tab layout so its analysis auto-runs immediately on visit."""
    tab_builders = {
        "cross-asset-risk-regime-tab": _create_risk_regime_layout,
        "cross-asset-relative-value-tab": _create_rv_pair_layout,
        "cross-asset-cip-basis-tab": _create_cip_basis_layout,
        "cross-asset-funding-stress-tab": _create_funding_stress_layout,
        "cross-asset-fx-marfa-tab": _create_fx_marfa_layout,
        "cross-asset-bnp-signals-tab": _create_bnp_signals_layout,
        "cross-asset-factor-lab-tab": _create_factor_lab_layout,
        "cross-asset-winrate-odds-tab": build_win_rate_odds_layout,
    }
    builder = tab_builders.get(active_tab, _create_risk_regime_layout)
    return builder()


# --- Callbacks ---

@callback(
    Output("regime-output-container", "children"),
    Input("compute-regime-btn", "n_clicks"),
    prevent_initial_call=False
)
def compute_regime(n_clicks):
    try:
        from src.risk.regime_detector import RegimeDetector
        detector = RegimeDetector()
        detector.refresh()
        regime = detector.get_regime()
        loadings_df = detector.get_pca_loadings()
        corr_matrix = detector.get_correlation_matrix()
    except Exception as e:
        return html.Div(f"Error computing regime: {e}", className="text-danger")

    if not regime or not regime.get("regime_label"):
        return html.Div("Regime data not available — insufficient price history.", className="text-warning")

    regime_label = regime["regime_label"]
    strength = regime.get("regime_strength", 0.0)
    pc1_var = regime.get("pc1_explained_var", 0.0)
    as_of = str(regime.get("date", ""))[:10]

    if regime_label == "Risk-On":
        rcolor, rlabel = "#00c853", "🟢 Risk-On"
    elif regime_label == "Risk-Off":
        rcolor, rlabel = "#ff1744", "🔴 Risk-Off"
    else:
        rcolor, rlabel = "#ffa000", "🟡 Divergent"

    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(f"CURRENT REGIME ({as_of})", className="text-muted"),
            html.H4(rlabel, style={"color": rcolor})
        ])), md=4, xs=12),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("REGIME STRENGTH", className="text-muted"),
            html.H4(f"{strength:.2f}")
        ])), md=4, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("PC1 EXPLAINED VAR", className="text-muted"),
            html.H4(f"{pc1_var:.1%}")
        ])), md=4, xs=6),
    ], className="g-2 mb-4")

    history = regime.get("history", pd.DataFrame())
    if isinstance(history, list):
        history = pd.DataFrame(history)

    fig = go.Figure()
    if not history.empty:
        colors_map = {"Risk-On": "#00c853", "Risk-Off": "#ff1744", "Divergent": "#ffa000"}
        hist = history.copy()
        hist["color"] = hist["regime_label"].map(colors_map)
        regime_vals = {"Risk-On": 1, "Divergent": 0, "Risk-Off": -1}
        hist["regime_val"] = hist["regime_label"].map(regime_vals)

        x_vals = hist.index if isinstance(hist.index, pd.DatetimeIndex) else hist.get("date", hist.index)
        
        fig.add_trace(go.Scatter(
            x=x_vals,
            y=hist["regime_val"],
            mode="lines+markers",
            marker=dict(color=hist["color"], size=6),
            line=dict(color="#78909c", width=1),
            text=hist["regime_label"],
            name="Regime",
        ))
        fig.update_layout(
            title="Macro Regime Classification History (Anchored PC1, 5D Smoothed)",
            template="plotly_dark",
            yaxis=dict(tickvals=[1, 0, -1], ticktext=["Risk-On", "Divergent", "Risk-Off"]),
            height=340,
            margin=dict(l=70, r=20, t=45, b=40),
        )
    else:
        fig.add_annotation(
            text="No historical cross-asset regime data available for selected universe",
            x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False,
            font=dict(color="#ffb74d", size=14)
        )
        fig.update_layout(title="Macro Regime Classification History", template="plotly_dark", height=340)

    extras = []
    corr_col = html.Div()
    if isinstance(corr_matrix, pd.DataFrame) and not corr_matrix.empty:
        short_labels = [c.replace(" US Equity", "").replace(" Index", "").replace(" Curncy", "").replace(" Comdty", "") for c in corr_matrix.columns]
        corr_fig = go.Figure(
            data=go.Heatmap(
                z=corr_matrix.values,
                x=short_labels,
                y=short_labels,
                colorscale="RdBu",
                zmin=-1.0,
                zmax=1.0,
                text=np.round(corr_matrix.values, 2),
                texttemplate="%{text:.2f}",
                textfont={"size": 9},
            )
        )
        corr_fig.update_layout(
            title="63-Day Cross-Asset Return Correlation Matrix",
            template="plotly_dark",
            height=380,
            margin=dict(l=70, r=20, t=45, b=60),
        )
        corr_col = dbc.Col(dcc.Graph(id="cross-asset-corr-heatmap", figure=corr_fig), lg=7, xs=12)

    loadings_col = html.Div()
    if isinstance(loadings_df, pd.DataFrame) and not loadings_df.empty:
        load_table = PerspectiveDataTable(
            id="cross-asset-pca-loadings-table",
            data=loadings_df.to_dict("records"),
            columns=[{"name": c, "id": c} for c in loadings_df.columns],
            style_table={"overflowX": "auto"},
            style_cell={"textAlign": "left", "padding": "6px", "fontSize": "12px"},
            style_header={"backgroundColor": "rgb(30, 30, 30)", "color": "white", "fontWeight": "bold"},
            style_data={"backgroundColor": "rgb(50, 50, 50)", "color": "white"},
            style_data_conditional=[
                {"if": {"filter_query": '{PC1 Loading} > 0', "column_id": "PC1 Loading"}, "color": "#00c853", "fontWeight": "bold"},
                {"if": {"filter_query": '{PC1 Loading} < 0', "column_id": "PC1 Loading"}, "color": "#ff5252", "fontWeight": "bold"},
            ],
        )
        loadings_col = dbc.Col([html.H6("Latest PCA Factor Loadings (Anchored PC1)"), load_table], lg=5, xs=12)

    if not corr_matrix.empty or not loadings_df.empty:
        extras.append(dbc.Row([corr_col, loadings_col], className="mt-4 g-3"))

    return html.Div([metrics, dcc.Graph(figure=fig), *extras])


@callback(
    Output("cip-output-container", "children"),
    Input("compute-cip-btn", "n_clicks"),
    prevent_initial_call=False,
)
def compute_cip(n_clicks):
    try:
        from src.risk.cip_basis_monitor import get_latest_cip_summary
        df = get_latest_cip_summary()
    except Exception as e:
        return html.Div(f"Error computing CIP basis: {e}", className="text-danger")

    if df.empty:
        return html.Div([
            html.H6("Data Unavailable", className="text-warning mb-2"),
            html.P("Insufficient forward, deposit, or OIS rates to compute Cross-Currency Basis.", className="mb-1"),
            html.P("This typically means upstream IR/FX pricing curves have not been populated for today.", className="text-muted small mb-0")
        ], className="p-3 bg-dark border rounded border-warning")

    display_cols = [c for c in ['Pair', 'Tenor', 'Date', 'CIP Basis (bps)', 'Fwd Implied Rate', 'Foreign Rate', 'USD Rate', 'Spot', 'OIS Cut'] if c in df.columns]
    display_df = df[display_cols].copy()

    latest_3m = df[df['Tenor'] == '3M'].copy()
    kpis = html.Div()
    if not latest_3m.empty:
        tightest = latest_3m.sort_values('CIP Basis (bps)').iloc[0]
        widest = latest_3m.sort_values('CIP Basis (bps)', ascending=False).iloc[0]
        kpis = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("PAIRS COVERED", className="text-muted"), html.H4(int(df['Pair'].nunique()))])), md=4, xs=12),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("TIGHTEST 3M USD BASIS", className="text-muted"), html.H5(f"{tightest['Pair']} {tightest['CIP Basis (bps)']:+.1f} bps", style={"color": "#ff5252"})])), md=4, xs=6),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("MOST POSITIVE 3M BASIS", className="text-muted"), html.H5(f"{widest['Pair']} {widest['CIP Basis (bps)']:+.1f} bps", style={"color": "#00c853"})])), md=4, xs=6),
        ], className="g-2 mb-3")

    table = PerspectiveDataTable(
        data=display_df.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if display_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in display_df.columns
        ],
        style_table={'overflowX': 'auto', 'maxHeight': '380px', 'overflowY': 'auto'},
        style_cell={'textAlign': 'left', 'padding': '6px'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        style_data_conditional=[
            {'if': {'filter_query': '{CIP Basis (bps)} < -20', 'column_id': 'CIP Basis (bps)'}, 'backgroundColor': '#ff1744', 'color': 'white'},
            {'if': {'filter_query': '{CIP Basis (bps)} >= -20 && {CIP Basis (bps)} < -10', 'column_id': 'CIP Basis (bps)'}, 'backgroundColor': '#ffa000', 'color': 'black'},
            {'if': {'filter_query': '{CIP Basis (bps)} > 20', 'column_id': 'CIP Basis (bps)'}, 'backgroundColor': '#00c853', 'color': 'white'},
            {'if': {'filter_query': '{CIP Basis (bps)} > 10 && {CIP Basis (bps)} <= 20', 'column_id': 'CIP Basis (bps)'}, 'backgroundColor': '#b2ff59', 'color': 'black'},
        ]
    )
    
    fig = go.Figure()
    for t in ['1M', '3M', '6M', '12M']:
        sub_t = df[df['Tenor'] == t]
        if not sub_t.empty:
            fig.add_trace(go.Bar(
                x=sub_t['Pair'],
                y=sub_t['CIP Basis (bps)'],
                name=t,
                text=sub_t['CIP Basis (bps)'].round(1).astype(str) + 'bp',
                textposition='outside',
            ))
    fig.update_layout(
        title='Cross-Currency CIP Basis Term Structure (1M / 3M / 6M / 12M)',
        barmode='group',
        height=380,
        template='plotly_dark',
        yaxis_title='CIP Basis (bps)',
    )
    fig.add_hline(y=0, line_dash='solid', line_color='grey')
    fig.add_hline(y=-15, line_dash='dot', line_color='orange')
    fig.add_hline(y=15, line_dash='dot', line_color='orange')

    return html.Div([
        html.H6(f"CIP basis computed across {df['Pair'].nunique()} pairs ({df['Tenor'].nunique()} tenors)", className="text-success mb-2"),
        kpis,
        dcc.Graph(figure=fig, className="mb-3"),
        table,
    ])


@callback(
    Output("funding-stress-output-container", "children"),
    Input("load-funding-stress-btn", "n_clicks"),
    prevent_initial_call=False,
)
def compute_funding_stress(n_clicks):
    try:
        from src.risk.funding_stress_composite import FundingStressMonitor
        monitor = FundingStressMonitor()
        monitor.refresh()
        latest = monitor.get_latest()
    except Exception as e:
        return html.Div(f"Error loading funding stress: {e}", className="text-danger")

    if not latest.get("available", False):
        return html.Div("No funding stress data available.", className="text-warning")

    score = latest["composite_score"]
    label = latest["stress_label"]
    color = latest["stress_color"]
    bias = latest["carry_bias"]
    
    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("COMPOSITE STRESS", className="text-muted"),
            html.H3(f"{score:.2f}", style={"color": color}),
            html.H6(label, style={"color": color})
        ])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("AVG |CARRY Z|", className="text-muted"),
            html.H3(f"{latest['avg_abs_carry_z']:.2f}")
        ])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("CARRY DISPERSION", className="text-muted"),
            html.H3(f"{latest['std_carry_z']:.2f}")
        ])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("CARRY BIAS", className="text-muted"),
            html.H3(bias),
            html.Small(f"{latest['n_long_usd']}L / {latest['n_short_usd']}S", className="text-muted")
        ])), width=3),
    ], className="mb-4")

    composite = monitor.get_composite()
    fig1 = go.Figure()
    if not composite.empty:
        fig1.add_trace(go.Scatter(
            x=composite.index, y=composite["composite_score"],
            mode="lines", name="Composite Stress",
            line=dict(color="#4a90d9", width=2),
            fill="tozeroy", fillcolor="rgba(74,144,217,0.15)",
        ))
        fig1.add_hrect(y0=0, y1=0.5, line_width=0, fillcolor="rgba(0,200,83,0.05)", annotation_text="Low", annotation_position="top right")
        fig1.add_hrect(y0=0.5, y1=1.0, line_width=0, fillcolor="rgba(139,195,74,0.05)", annotation_text="Moderate")
        fig1.add_hrect(y0=1.0, y1=1.5, line_width=0, fillcolor="rgba(255,160,0,0.05)", annotation_text="Elevated")
        fig1.add_hrect(y0=1.5, y1=2.0, line_width=0, fillcolor="rgba(255,107,53,0.05)", annotation_text="High")
        fig1.add_hrect(y0=2.0, y1=3.0, line_width=0, fillcolor="rgba(255,23,68,0.05)", annotation_text="Extreme")
        fig1.update_layout(title="Composite Stress Index", height=300, template="plotly_dark", yaxis=dict(range=[0, 3]), margin=dict(l=40, r=40, t=30, b=30))

    pairs_df = monitor.get_pairs()
    fig2 = go.Figure()
    if not pairs_df.empty:
        pair_colors = pairs_df["carry_zscore"].apply(lambda z: "#00c853" if z > 1.0 else ("#ff1744" if z < -1.0 else ("#ffa000" if abs(z) > 0.5 else "#78909c")))
        fig2.add_trace(go.Bar(
            x=pairs_df["pair"], y=pairs_df["carry_zscore"],
            marker_color=pair_colors,
            text=pairs_df["carry_zscore"].round(2).astype(str),
            textposition="outside",
        ))
        fig2.update_layout(title="Latest Carry Z-Score by Pair", height=300, template="plotly_dark", margin=dict(l=40, r=40, t=30, b=30))
        fig2.add_hline(y=1.5, line_dash="dot", line_color="#00c853")
        fig2.add_hline(y=-1.5, line_dash="dot", line_color="#ff1744")
        fig2.add_hline(y=0, line_dash="solid", line_color="#78909c")

    return html.Div([
        metrics,
        dbc.Row([
            dbc.Col(dcc.Graph(figure=fig1), width=8),
            dbc.Col(dcc.Graph(figure=fig2), width=4),
        ])
    ])


@callback(
    Output("marfa-output-container", "children"),
    Input("run-marfa-btn", "n_clicks"),
    State("marfa-lookback", "value"),
    State("marfa-components", "value"),
    prevent_initial_call=False,
)
def compute_marfa(n_clicks, lookback=252, components=3):
    lookback = int(lookback or 252)
    components = int(components or 3)
    try:
        from src.risk.fx_marfa_pca_screener import get_fx_marfa_screener
        result = get_fx_marfa_screener(lookback=lookback, n_components=components)
    except Exception as e:
        return html.Div(f"Error computing MarFA PCA: {e}", className="text-danger")

    summary = result.get("summary", {})
    ranking = result.get("ranking", pd.DataFrame())
    if not summary.get("available", False) or ranking.empty:
        return html.Div("FX MarFA PCA needs covered FX price history in daily_prices.", className="text-warning")

    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("ASSETS"), html.H4(int(summary.get("n_assets", 0)))])), width=4),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("PC VARIANCE"), html.H4(f"{summary.get('pc_explained_variance', 0.0):.0%}")])), width=4),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("COMPONENTS"), html.H4(int(summary.get("n_components", components)))])), width=4),
    ], className="mb-4")

    display = ranking.copy()
    display["residual_zscore"] = display["residual_zscore"].round(2)
    display["abs_zscore"] = display["abs_zscore"].round(2)
    
    table = PerspectiveDataTable(
        data=display.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if display[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in display.columns
        ],
        style_table={'overflowX': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
    )
    
    top = ranking.head(15)
    colors = ["#ff1744" if z > 1.5 else "#00c853" if z < -1.5 else "#78909c" for z in top["residual_zscore"]]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=top["ticker"], y=top["residual_zscore"], marker_color=colors, text=top["residual_zscore"].round(2), textposition="outside"))
    fig.add_hline(y=1.5, line_dash="dot", line_color="#ff1744")
    fig.add_hline(y=-1.5, line_dash="dot", line_color="#00c853")
    fig.update_layout(title="Top FX PCA Residual Z-Scores", height=420, template="plotly_dark", yaxis_title="Residual Z-Score")

    return html.Div([metrics, dcc.Graph(figure=fig), html.Br(), table])


@callback(
    Output("bnp-output-container", "children"),
    Input("compute-bnp-btn", "n_clicks"),
    prevent_initial_call=False,
)
def compute_bnp(n_clicks):
    try:
        from src.risk.bnp_signal_layer import get_bnp_signal_dashboard
        data = get_bnp_signal_dashboard()
    except Exception as e:
        return html.Div(f"Error computing BNP signals: {e}", className="text-danger")
    signals = data.get("signals", pd.DataFrame())
    backtests = data.get("backtests", {})
    if signals.empty:
        return dbc.Alert("BNP signal inputs are unavailable or insufficient.", color="warning")
    table = PerspectiveDataTable(
        data=signals.round(4).to_dict("records"),
        columns=[{"name": column.replace("_", " ").title(), "id": column} for column in signals.columns],
        style_table={"overflowX": "auto"},
        style_cell={"backgroundColor": "#1a1b1e", "color": "#f8f9fa", "textAlign": "left"},
        style_header={"backgroundColor": "#25262b", "fontWeight": "bold"},
    )
    summaries = []
    for name, result in backtests.items():
        stats = result.get("stats", {}) if isinstance(result, dict) else {}
        # Backtest engines return a single-row DataFrame.  Convert it before
        # formatting so that a pandas Series never reaches an f-string.
        if isinstance(stats, pd.DataFrame):
            stats = stats.iloc[0].to_dict() if not stats.empty else {}
        elif isinstance(stats, pd.Series):
            stats = stats.to_dict()

        def _stat_text(key, fmt):
            value = stats.get(key) if isinstance(stats, dict) else None
            try:
                value = float(value)
            except (TypeError, ValueError):
                return "N/A"
            return format(value, fmt) if pd.notna(value) else "N/A"

        summaries.append(
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small(name),
                html.H6(f"Sharpe {_stat_text('sharpe', '.2f')}"),
                html.Small(f"Return {_stat_text('annual_return', '.1%')}"),
            ])), md=4)
        )
    return html.Div([html.H6("Live BNP Signals"), table, html.Hr(), dbc.Row(summaries)])

@callback(
    Output("rv-johansen-output", "children"),
    Input("run-johansen-btn", "n_clicks"),
    prevent_initial_call=False,
)
def refresh_johansen_screener(n_clicks):
    return _render_johansen_screener()


@callback(
    [Output("rv-asset1", "value"), Output("rv-asset2", "value"), Output("rv-invert-rhs", "value")],
    Input("rv-preset", "value"),
    prevent_initial_call=True,
)
def apply_rv_preset(preset_key):
    """Populate Asset 1, Asset 2, and axis inversion when selecting a Macro RV preset."""
    if not preset_key or preset_key not in _RV_PRESETS:
        return no_update, no_update, no_update
    return _RV_PRESETS[preset_key]


@callback(
    Output("rv-output-container", "children"),
    [Input("compute-rv-btn", "n_clicks"), Input("rv-preset", "value")],
    [State("rv-asset1", "value"), State("rv-asset2", "value"), State("rv-lookback", "value"), State("rv-invert-rhs", "value")],
    prevent_initial_call=False,
)
def compute_rv_pair(n_clicks, preset_key=None, asset1="EURUSD Curncy", asset2="GBPUSD Curncy", lookback=500, invert_rhs=False):
    try:
        ctx = dash.callback_context
        trig = ctx.triggered[0]["prop_id"].split(".")[0] if (ctx and ctx.triggered) else ""
    except Exception:
        trig = ""
    if trig == "rv-preset" and preset_key in _RV_PRESETS:
        asset1, asset2, invert_rhs = _RV_PRESETS[preset_key]
    asset1 = str(asset1 or "").strip()
    asset2 = str(asset2 or "").strip()
    if not asset1 or not asset2:
        return dbc.Alert("Please enter both Asset 1 and Asset 2 tickers (e.g. XAU Curncy and US10Y_REAL).", color="warning")
    from src.analytics.engines.relative_value_engine import resolve_rv_symbol
    eff_invert = bool(invert_rhs) or (resolve_rv_symbol(asset2) == "US10Y_REAL")
    lookback = int(lookback or 500)
    try:
        engine = RelativeValueEngine()
        if not engine.statsmodels_available:
            return dbc.Alert("Statsmodels is required for RV analysis, but it's missing from the environment.", color="danger")
        
        res = engine.analyze_pair(asset1, asset2, lookback_days=lookback, invert_rhs=eff_invert)
        if not res.get("success"):
            return dbc.Alert(f"Failed to compute ({asset1} vs {asset2}): {res.get('error', 'Unknown error')}", color="warning")
            
        m = res['metrics']
        
        stats_row = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("COINTEGRATION"), html.H4(m['coint'])])), xs=6, sm=4, lg=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("HEDGE RATIO"), html.H4(m['hedge_ratio'])])), xs=6, sm=4, lg=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("ADF P-VALUE"), html.H4(m['adf_pval'])])), xs=6, sm=4, lg=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("CAUSAL Z-SCORE"), html.H4(m['zscore'])])), xs=6, sm=4, lg=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("HALF-LIFE (D)"), html.H4(m['half_life'])])), xs=6, sm=4, lg=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("TRADE DIR"), html.H5(m['trade_dir'], className="text-success")])), xs=6, sm=4, lg=2),
        ], className="g-2 mb-4")

        overlay_children = [dcc.Graph(id="rv-overlay-graph", figure=res['fig_overlay'], className="mb-4")] if (eff_invert and res.get('fig_overlay') is not None) else []
        
        return html.Div([
            stats_row,
            *overlay_children,
            dcc.Graph(figure=res['fig_spread'], className="mb-4"),
            dbc.Row([
                dbc.Col(dcc.Graph(figure=res['fig_hr']), md=6, xs=12),
                dbc.Col(dcc.Graph(figure=res['fig_corr']), md=6, xs=12)
            ])
        ])
    except Exception as e:
        return dbc.Alert(f"Error analyzing pair ({asset1} vs {asset2}): {e}", color="danger")
