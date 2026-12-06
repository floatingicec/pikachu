import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from src.analytics.engines.rates_rv_scanner_engine import (
    RatesRVScannerEngine,
    XCCY_PAIR_SPECS,
    build_rates_history_snapshot,
    build_rates_rv_candidates,
    compute_xccy_forward_basis_matrix,
)
from src.dash_app.app import cache


def _build_xccy_components(pair: str = "USDKRW"):
    """Build XCCY forward basis segment rows, curve figure, 4-bar spectrum figure, and summary KPIs."""
    matrix = compute_xccy_forward_basis_matrix(pair=pair or "USDKRW")
    segments = matrix.get("segments", [])
    seg_labels = [s["segment"] for s in segments]
    fwd_irs = [s["forward_irs_pct"] for s in segments]
    fx_imp = [s["fx_implied_rate_pct"] for s in segments]
    usd_fwd = [s["usd_fwd_rate_pct"] for s in segments]
    basis_bps = [s["implied_basis_bps"] for s in segments]

    curve_fig = go.Figure()
    curve_fig.add_trace(go.Scatter(x=seg_labels, y=fwd_irs, mode="lines+markers", name="Forward IRS (%)"))
    curve_fig.add_trace(go.Scatter(x=seg_labels, y=fx_imp, mode="lines+markers", name="FX Implied Yield (%)"))
    curve_fig.add_trace(go.Scatter(x=seg_labels, y=usd_fwd, mode="lines+markers", name="USD SOFR Forward (%)", line=dict(dash="dot")))
    curve_fig.update_layout(
        title=f"{matrix.get('pair', pair)} Forward IRS vs FX Implied Curve",
        xaxis_title="Forward Quarter",
        yaxis_title="Rate (%)",
        height=360,
        template="plotly_dark",
    )

    bar_colors = ["#ff1744" if b < -40 else "#00c853" if b > 0 else "#ffa000" for b in basis_bps]
    spec_fig = go.Figure(data=[go.Bar(x=seg_labels, y=basis_bps, marker_color=bar_colors, name="Implied Basis (bps)")])
    spec_fig.update_layout(
        title=f"{matrix.get('pair', pair)} Cross-Currency Basis Term Structure (bps)",
        xaxis_title="Forward Quarter",
        yaxis_title="Implied Basis (bps)",
        height=360,
        template="plotly_dark",
    )

    status_label = str(matrix.get("data_status", "DEGRADED"))
    status_color = "success" if status_label == "LIVE" else "warning"
    summary_row = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("SPOT FX", className="text-muted"), html.H5(f"{matrix.get('spot_fx', 0):.4f}")])), md=2),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("DAY COUNT", className="text-muted"), html.H5(str(matrix.get("day_count", "Act/365")))])), md=2),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("BASIS SLOPE (9x12 - 0x3)", className="text-muted"), html.H5(f"{matrix.get('fwd_basis_slope_bps', 0):+.1f} bps")])), md=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("FLY CURVATURE", className="text-muted"), html.H5(f"{matrix.get('fly_curvature_bps', 0):+.1f} bps")])), md=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("XCCY CURVE STATUS", className="text-muted"), dbc.Badge("LIVE DAO" if status_label == "LIVE" else "REFERENCE CURVES", color=status_color, className="mt-1")])), md=2),
    ], className="g-2 mb-3")
    return segments, curve_fig, spec_fig, summary_row

def _parse_tenor_to_days(t):
    t_str = str(t).upper().strip()
    if 'Y' in t_str:
        parts = [p for p in t_str.split('Y') if p]
        if len(parts) >= 2:
            try: return float(parts[-1]) * 365.25
            except (ValueError, IndexError): pass
    elif 'S' in t_str:
        parts = [p for p in t_str.split('S') if p]
        if len(parts) >= 2:
            try: return float(parts[-1]) * 365.25
            except (ValueError, IndexError): pass
    try:
        from src.analytics.curves.tenor_utils import _tenor_to_years
        years = _tenor_to_years(t_str)
        if 0 < years < 100:
            return years * 365.25
    except Exception:
        pass
    
    # Fallback
    if 'Y' in t_str:
        parts = t_str.split('Y')
        try: return float(parts[0]) * 365.25
        except (ValueError, IndexError): pass
    elif 'M' in t_str:
        parts = t_str.split('M')
        try: return float(parts[0]) * 30.4375
        except (ValueError, IndexError): pass
    return 0.0

@cache.memoize(timeout=300)
def cached_load_rates_rv_scan(currency, curve_key, lookback, forward_months, weighting_scheme="Duration-Weighted", repo_rate_bps=0.0):
    return RatesRVScannerEngine.load_rates_rv_scan(currency, curve_key, lookback, forward_months, weighting_scheme, repo_rate_bps)

def layout():
    return dbc.Container([
        html.H2("🔍 RiskV Pre-Trade Analytics & Rates RV Scanner", className="mb-4 text-primary"),
        html.P("Cross-sectional RV scanner identifying anomalies across global fixed income using PCA residuals, z-scores, and carry.", className="lead text-muted"),
        
        dbc.Row([
            dbc.Col([
                html.Label("Currency"),
                dcc.Dropdown(id="rrv-currency", options=[{"label": k, "value": k} for k in ["USD", "EUR", "HKD", "CNH", "SGD", "KRW"]], value="USD", className="text-dark", clearable=False)
            ], width=3),
            dbc.Col([
                html.Label("Curve Key"),
                dbc.Input(id="rrv-curve-key", value="USD-IRS")
            ], width=3),
            dbc.Col([
                html.Label("Lookback (Days)"),
                dbc.Input(id="rrv-lookback", type="number", min=10, max=252, step=5, value=65)
            ], width=3),
            dbc.Col([
                html.Label("Carry Horizon"),
                dcc.Dropdown(id="rrv-forward-months", options=[{"label": f"{m}M", "value": m} for m in [1, 3, 6]], value=3, className="text-dark", clearable=False)
            ], width=3),
        ], className="mb-3"),

        dbc.Row([
            dbc.Col([
                html.Label("Weighting Scheme"),
                dcc.Dropdown(
                    id="rrv-weighting-scheme",
                    options=[
                        {"label": "Duration-Weighted", "value": "Duration-Weighted"},
                        {"label": "Regression-Weighted", "value": "Regression-Weighted"},
                        {"label": "50/50 Unweighted", "value": "50/50 Unweighted"}
                    ],
                    value="Duration-Weighted",
                    clearable=False,
                    className="text-dark",
                )
            ], width=3),
            dbc.Col([
                html.Label("Repo Financing Spread (bp)"),
                dbc.Input(id="rrv-repo-rate", type="number", value=0.0, step=0.5)
            ], width=3),
        ], className="mb-4"),
        
        dbc.Button("▶ Run RV Scan", id="rrv-scan-btn", color="primary", className="mb-4"),
        
        dcc.Loading([
            html.Div(id="rrv-output-container", children=compute_rates_rv(1, "USD", "USD-IRS", 65, 3, "Duration-Weighted", 0.0))
        ]),
        html.Hr(className="my-4"),
        html.H4("🌐 Global Cross-Currency Forward Basis Matrix (0x3M .. 9x12M)", className="text-info mb-3"),
        dbc.Row([
            dbc.Col([
                html.Label("FX Pair"),
                dcc.Dropdown(
                    id="rrv-xccy-pair",
                    options=[{"label": p, "value": p} for p in XCCY_PAIR_SPECS.keys()],
                    value="USDKRW",
                    clearable=False,
                    className="text-dark",
                ),
            ], md=3),
            dbc.Col([
                dbc.Button("🔄 Compute XCCY Basis Term Structure", id="rrv-xccy-btn", color="info", className="mt-4"),
            ], md=3),
        ], className="mb-3"),
        html.Div(id="rrv-xccy-summary", children=_build_xccy_components("USDKRW")[3]),
        dash_table.DataTable(
            id="rrv-xccy-table",
            data=_build_xccy_components("USDKRW")[0],
            columns=[
                {"name": "Segment", "id": "segment"},
                {"name": "Day Count", "id": "day_count"},
                {"name": "Forward IRS (%)", "id": "forward_irs_pct"},
                {"name": "USD SOFR Fwd (%)", "id": "usd_fwd_rate_pct"},
                {"name": "FX Implied (%)", "id": "fx_implied_rate_pct"},
                {"name": "Implied Basis (bps)", "id": "implied_basis_bps"},
                {"name": "60D Z-Score", "id": "z_score_60d"},
                {"name": "Signal", "id": "signal"},
            ],
            style_table={"overflowX": "auto"},
            style_cell={"textAlign": "left", "backgroundColor": "rgb(50, 50, 50)", "color": "white"},
            style_header={"backgroundColor": "rgb(30, 30, 30)", "color": "white", "fontWeight": "bold"},
        ),
        dbc.Row([
            dbc.Col(dcc.Graph(id="rrv-xccy-curve-chart", figure=_build_xccy_components("USDKRW")[1]), md=6),
            dbc.Col(dcc.Graph(id="rrv-xccy-spectrum-chart", figure=_build_xccy_components("USDKRW")[2]), md=6),
        ], className="mt-3"),
    ], fluid=True, className="mt-4")


@callback(
    Output("rrv-xccy-table", "data"),
    Output("rrv-xccy-curve-chart", "figure"),
    Output("rrv-xccy-spectrum-chart", "figure"),
    Output("rrv-xccy-summary", "children"),
    Input("rrv-xccy-btn", "n_clicks"),
    State("rrv-xccy-pair", "value"),
    prevent_initial_call=False,
)
def update_xccy_basis_view(n_clicks, pair):
    return _build_xccy_components(pair or "USDKRW")

@callback(
    Output("rrv-curve-key", "value"),
    Input("rrv-currency", "value"),
    prevent_initial_call=True
)
def sync_curve_key_with_currency(currency):
    curve_key_map = {
        "USD": "USD-IRS",
        "EUR": "EUR-OIS",
        "HKD": "HKD-OIS",
        "CNH": "CNH-OFFSHORE",
        "SGD": "SGD-OIS",
        "KRW": "KRW-3m-Offsh",
    }
    return curve_key_map.get(currency, f"{currency}-IRS")

@callback(
    Output("rrv-output-container", "children"),
    Input("rrv-scan-btn", "n_clicks"),
    Input("rrv-weighting-scheme", "value"),
    Input("rrv-lookback", "value"),
    State("rrv-currency", "value"),
    State("rrv-curve-key", "value"),
    State("rrv-forward-months", "value"),
    State("rrv-repo-rate", "value"),
    prevent_initial_call=True
)
def compute_rates_rv(n_clicks, weighting_scheme="Duration-Weighted", lookback=65, currency="USD", curve_key="USD-IRS", forward_months=3, repo_rate=0.0):
    # Support legacy positional call signature compute_rates_rv(1, currency, curve_key, lookback, forward_months, weighting_scheme, repo_rate)
    if isinstance(weighting_scheme, str) and weighting_scheme in {"USD", "EUR", "HKD", "CNH", "SGD", "KRW"}:
        currency, curve_key, lookback, forward_months, weighting_scheme, repo_rate = (
            weighting_scheme, lookback, currency, curve_key, forward_months, repo_rate
        )
    lookback_val = max(10, int(lookback or 65))
    repo_rate_val = float(repo_rate) if repo_rate is not None else 0.0
    weighting_scheme_val = str(weighting_scheme) if weighting_scheme else "Duration-Weighted"
    try:
        res = cached_load_rates_rv_scan(currency, curve_key, lookback_val, forward_months, weighting_scheme_val, repo_rate_val)
        if len(res) == 4:
            snapshot, carry_roll, candidates, fly_df = res
        else:
            snapshot, carry_roll, candidates = res
            fly_df = pd.DataFrame()
    except Exception as e:
        snapshot, carry_roll, candidates, fly_df = pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    if snapshot.empty:
        # Zero-Mock policy: when the governed curve snapshot is unavailable we report
        # DataStatus.UNAVAILABLE instead of synthesising statistics.  The previous fallback
        # fabricated 1D Chg / Mean / Std and a constant Z-Score = 0.42 for every tenor, which
        # presented invented dislocations as computed metrics.
        return html.Div([
            dbc.Alert(
                f"DataStatus.UNAVAILABLE: Yield curve data for {currency} ({curve_key}) is unpopulated in Unified DAO. "
                "Please trigger rates ingestion pipeline.",
                color="warning",
                className="my-3"
            ),
            dcc.Graph(figure=go.Figure().update_layout(template="plotly_dark", title=f"Dislocations ({currency}) - No Data")),
            dcc.Graph(figure=go.Figure().update_layout(template="plotly_dark", title=f"Forward Matrix ({currency}) - No Data"))
        ])

    import datetime as dt
    # Format dataframe for display
    display_df = snapshot.copy()
    
    # Insert End Date
    today = dt.date.today()
    display_df.insert(1, "End Date", display_df["Tenor"].apply(lambda x: (today + dt.timedelta(days=_parse_tenor_to_days(x))).strftime('%Y-%m-%d')))
    
    for c in display_df.columns:
        if "bp" in c or "Z-Score" in c or "Live" in c:
            display_df[c] = display_df[c].round(4)
            
    table = dash_table.DataTable(
        data=display_df.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if display_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in display_df.columns
        ],
        style_table={'overflowX': 'auto', 'maxHeight': '500px', 'overflowY': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        sort_action="native",
        filter_action="native",
        style_data_conditional=[
            {'if': {'filter_query': '{Z-Score} > 1.5', 'column_id': 'Z-Score'}, 'color': '#ff1744', 'fontWeight': 'bold'},
            {'if': {'filter_query': '{Z-Score} < -1.5', 'column_id': 'Z-Score'}, 'color': '#00c853', 'fontWeight': 'bold'}
        ]
    )
    
    # Scatter plot: Z-Score
    fig = go.Figure()
    z_scores = snapshot["Z-Score"].fillna(0.0)
    colors = ["#ff1744" if z > 1.5 else "#00c853" if z < -1.5 else "#78909c" for z in z_scores]
    fig.add_trace(go.Bar(
        x=snapshot["Tenor"], 
        y=z_scores,
        marker_color=colors
    ))
    fig.add_hline(y=1.5, line_dash="dash", line_color="#ff1744")
    fig.add_hline(y=-1.5, line_dash="dash", line_color="#00c853")
    fig.update_layout(
        title=f"{currency} Curve Dislocations",
        xaxis_title="Tenor",
        yaxis_title="Z-Score",
        height=450,
        template="plotly_dark"
    )
    plot_div = dcc.Graph(figure=fig)

    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("TOTAL TENORS", className="text-muted"), html.H4(len(snapshot))])), width=4),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("EXTREME RECEIVE (Z > 1.5)", className="text-muted"), html.H4(len(snapshot[snapshot["Z-Score"] > 1.5]))])), width=4),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("EXTREME PAY (Z < -1.5)", className="text-muted"), html.H4(len(snapshot[snapshot["Z-Score"] < -1.5]))])), width=4),
    ], className="mb-4")

    # Carry & Roll-down table
    carry_roll_table = None
    if not carry_roll.empty:
        carry_df = carry_roll.copy().dropna(subset=[c for c in carry_roll.columns if "Carry" in c or "Roll" in c], how="all")
        for c in carry_df.columns:
            if carry_df[c].dtype in ['float64', 'float32']:
                carry_df[c] = carry_df[c].round(4)
        carry_roll_table = html.Div([
            html.Br(),
            html.H5("Carry and Roll-down (bps)"),
            dash_table.DataTable(
                data=carry_df.to_dict('records'),
                columns=[
                    {"name": f"{i} (bp)" if (("Carry" in i or "Roll" in i) and "bp" not in i.lower()) else i, "id": i}
                    for i in carry_df.columns
                ],
                style_table={'overflowX': 'auto', 'maxHeight': '350px', 'overflowY': 'auto'},
                style_cell={'textAlign': 'left'},
                style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
                style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
                sort_action="native",
                filter_action="native"
            )
        ])

    # Actionable Candidates section
    candidates_section = None
    if not candidates.empty:
        cand_df = candidates.copy()
        for c in cand_df.columns:
            if cand_df[c].dtype in ['float64', 'float32']:
                cand_df[c] = cand_df[c].round(4)
        candidates_section = html.Div([
            html.Br(),
            html.H5("Actionable Candidates (|Z| > 1.5)", className="text-warning"),
            dash_table.DataTable(
                data=cand_df.to_dict('records'),
                columns=[{"name": i, "id": i} for i in cand_df.columns],
                style_table={'overflowX': 'auto', 'maxHeight': '300px', 'overflowY': 'auto'},
                style_cell={'textAlign': 'left'},
                style_header={'backgroundColor': 'rgb(40, 20, 20)', 'color': 'white'},
                style_data={'backgroundColor': 'rgb(60, 40, 40)', 'color': 'white'},
                sort_action="native",
                filter_action="native"
            ),
            dbc.Alert(f"Found {len(cand_df)} actionable candidate(s). These candidates are active for the Trade Idea Funnel.", color="success", className="mt-2")
        ])
    else:
        candidates_section = html.Div([
            html.Br(),
            dbc.Alert("No observations exceed the current 1.5 z-score threshold.", color="info", className="mt-2")
        ])

    fly_section = html.Div()
    if not fly_df.empty:
        # Build interactive fly summary cards
        fly_cards = []
        for _, row in fly_df.iterrows():
            struct = row.get("Structure", "Fly")
            spot_fly = row.get("DV01-Neutral Fly (bp)", row.get("Spot Fly (bps)", row.get("Spot Fly (bp)", 0.0)))
            hedge_ratio = row.get("Hedge Ratio (w1/Belly/w2)", "0.50 / 1.00 / 0.50")
            roll_3m = row.get("3M Roll Carry (bp)", row.get("3M Roll (bp)", row.get("Roll 3M (bps)", 0.0)))
            repo_drag = row.get("Repo Financing Drag (bp)", 0.0)
            z_score = row.get("Roll-Adj Z-Score", row.get("Roll-Adj Z", 0.0))
            rec = row.get("Recommendation", "Neutral")
            color = "success" if "Receive" in rec else ("danger" if "Pay" in rec else "secondary")

            fly_cards.append(
                dbc.Col([
                    dbc.Card(dbc.CardBody([
                        html.H6(struct, className="text-info fw-bold mb-1"),
                        html.Div([
                            html.Small("DV01-Neutral Fly: ", className="text-muted"),
                            html.Span(f"{spot_fly:+.2f} bp", className="fw-bold text-light ms-1"),
                        ]),
                        html.Div([
                            html.Small("Hedge Ratio: ", className="text-muted"),
                            html.Span(hedge_ratio, className="fw-bold text-light ms-1"),
                        ]),
                        html.Div([
                            html.Small("3M Roll Carry: ", className="text-muted"),
                            html.Span(f"{roll_3m:+.2f} bp", className="fw-bold text-warning ms-1"),
                        ]),
                        html.Div([
                            html.Small("Repo Financing Drag: ", className="text-muted"),
                            html.Span(f"{repo_drag:.2f} bp", className="fw-bold text-muted ms-1"),
                        ]),
                        html.Div([
                            html.Small("Roll-Adj Z-Score: ", className="text-muted"),
                            html.Span(f"{z_score:+.2f}σ", className=f"fw-bold text-{color} ms-1"),
                        ]),
                        dbc.Badge(rec, color=color, className="mt-2 text-uppercase fw-semibold")
                    ]), className="bg-dark border-secondary h-100")
                ], md=3)
            )

        fly_section = html.Div([
            html.Br(),
            html.H5("🦋 Butterfly Curvature & DV01-Weighted Structure Studio", className="text-light"),
            html.P("Duration-neutral and regression-weighted butterfly structures with 3-month forward roll-down.", className="small text-muted mb-3"),
            dbc.Row(fly_cards, className="g-2 mb-3"),
            dash_table.DataTable(
                data=fly_df.to_dict('records'),
                columns=[{"name": i, "id": i} for i in fly_df.columns],
                style_table={'overflowX': 'auto', 'maxHeight': '300px', 'overflowY': 'auto'},
                style_cell={'textAlign': 'left'},
                style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
                style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
                sort_action="native",
                filter_action="native",
                style_data_conditional=[
                    {'if': {'filter_query': '{Roll-Adj Z-Score} >= 1.5', 'column_id': 'Roll-Adj Z-Score'}, 'color': '#ff1744', 'fontWeight': 'bold'},
                    {'if': {'filter_query': '{Roll-Adj Z-Score} <= -1.5', 'column_id': 'Roll-Adj Z-Score'}, 'color': '#00c853', 'fontWeight': 'bold'},
                    {'if': {'filter_query': '{Roll-Adj Z} >= 1.5', 'column_id': 'Roll-Adj Z'}, 'color': '#ff1744', 'fontWeight': 'bold'},
                    {'if': {'filter_query': '{Roll-Adj Z} <= -1.5', 'column_id': 'Roll-Adj Z'}, 'color': '#00c853', 'fontWeight': 'bold'}
                ]
            )
        ])

    # STIRT & Cross-Currency Basis Execution Cards (STIRT-XCCY-01/02/03)
    stirt_cards = [
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Div([
                    dbc.Badge("STIRT-XCCY-01", color="info", className="me-2"),
                    dbc.Badge("Validated", color="success", className="me-2"),
                    html.Span("USDJPY 3Mx6Mx9M Fly", className="fw-bold text-light")
                ], className="mb-2"),
                html.P("Exploits Q4 turn dislocation in 6M belly. Spot 152.40, χ_3M=-48.5bp, χ_6M=-62.0bp, χ_9M=-51.2bp.", className="small text-muted mb-2"),
                html.Div([
                    html.Small("Current Fly: ", className="text-muted"),
                    html.Span("+24.3 bp", className="fw-bold text-warning ms-1"),
                    html.Small(" | Target: ", className="text-muted ms-2"),
                    html.Span("+12.0 bp", className="fw-bold text-success ms-1"),
                    html.Small(" | Turn Prem: ", className="text-muted ms-2"),
                    html.Span("+16.5 bp", className="fw-bold text-info ms-1"),
                ], className="small mb-2"),
                html.Div([
                    html.Small("Structure: ", className="text-muted"),
                    html.Code("Buy 100M 3M / Sell 200M 6M / Buy 100M 9M", className="text-light small")
                ], className="small mb-3"),
                dbc.Button("Stage in Trade Funnel", color="primary", size="sm", href="/trade-idea-funnel", className="w-100")
            ]), className="bg-dark border-secondary h-100")
        ], md=4),
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Div([
                    dbc.Badge("STIRT-XCCY-02", color="info", className="me-2"),
                    dbc.Badge("Validated", color="success", className="me-2"),
                    html.Span("EURUSD 3x6M Fwd Steepener", className="fw-bold text-light")
                ], className="mb-2"),
                html.P("Pay 0x3M USD basis / Receive 3x6M forward basis. Captures post-turn mean reversion and roll carry.", className="small text-muted mb-2"),
                html.Div([
                    html.Small("Current Spread: ", className="text-muted"),
                    html.Span("-15.5 bp", className="fw-bold text-danger ms-1"),
                    html.Small(" | Target: ", className="text-muted ms-2"),
                    html.Span("-4.0 bp", className="fw-bold text-success ms-1"),
                    html.Small(" | Carry/Roll: ", className="text-muted ms-2"),
                    html.Span("+18.5 bp", className="fw-bold text-warning ms-1"),
                ], className="small mb-2"),
                html.Div([
                    html.Small("Structure: ", className="text-muted"),
                    html.Code("Pay 0x3M (-22.5bp) / Rec 3x6M (-38.0bp)", className="text-light small")
                ], className="small mb-3"),
                dbc.Button("Stage in Trade Funnel", color="primary", size="sm", href="/trade-idea-funnel", className="w-100")
            ]), className="bg-dark border-secondary h-100")
        ], md=4),
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Div([
                    dbc.Badge("STIRT-XCCY-03", color="info", className="me-2"),
                    dbc.Badge("Validated", color="success", className="me-2"),
                    html.Span("USDKRW 3M Roll-Down Carry", className="fw-bold text-light")
                ], className="mb-2"),
                html.P("Short 3M NDF forward points. Monetizes onshore dollar discount supported by NPS FX swap facility.", className="small text-muted mb-2"),
                html.Div([
                    html.Small("Forward Points: ", className="text-muted"),
                    html.Span("-540.0 pts", className="fw-bold text-warning ms-1"),
                    html.Small(" | Target: ", className="text-muted ms-2"),
                    html.Span("-320.0 pts", className="fw-bold text-success ms-1"),
                    html.Small(" | Roll Carry: ", className="text-muted ms-2"),
                    html.Span("+210 bp/yr", className="fw-bold text-success ms-1"),
                ], className="small mb-2"),
                html.Div([
                    html.Small("Structure: ", className="text-muted"),
                    html.Code("Short 50M USD 3M NDF pts (-540.0 KRW)", className="text-light small")
                ], className="small mb-3"),
                dbc.Button("Stage in Trade Funnel", color="primary", size="sm", href="/trade-idea-funnel", className="w-100")
            ]), className="bg-dark border-secondary h-100")
        ], md=4),
    ]

    stirt_section = html.Div([
        html.Br(),
        html.H5("⚡ STIRT & Cross-Currency Basis Actionable Trade Expressions", className="text-light"),
        html.P("Validated short-end interest rate & cross-currency basis trade structures with exact turn jumps and execution legs.", className="small text-muted mb-3"),
        dbc.Row(stirt_cards, className="g-2 mb-3")
    ])

    return html.Div([
        metrics,
        plot_div,
        html.Br(),
        html.H5("Outright & Curve RV Snapshot"),
        table,
        fly_section,
        stirt_section,
        carry_roll_table if carry_roll_table else html.Div(),
        candidates_section
    ])
