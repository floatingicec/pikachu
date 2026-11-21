import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
from src.dash_app.components.perspective_grid import PerspectiveDataTable
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from src.analytics.engines.rates_rv_scanner_engine import (
    RatesRVScannerEngine,
    build_rates_history_snapshot,
    build_rates_rv_candidates,
)
from src.dash_app.app import cache

def _parse_tenor_to_days(t):
    try:
        from src.analytics.curves.tenor_utils import _tenor_to_years
        years = _tenor_to_years(str(t))
        if years > 0:
            return years * 365.0
    except:
        pass
    
    # Fallback
    t = str(t).upper()
    if 'Y' in t:
        parts = t.split('Y')
        if len(parts) > 1 and parts[1]: 
            try: return float(parts[-2]) * 365
            except: pass
        try: return float(parts[0]) * 365
        except: pass
    elif 'M' in t:
        parts = t.split('M')
        if len(parts) > 1 and parts[1]:
            try: return float(parts[-2]) * 30
            except: pass
        try: return float(parts[0]) * 30
        except: pass
    return 0

@cache.memoize(timeout=300)
def cached_load_rates_rv_scan(currency, curve_key, lookback, forward_months, weighting_scheme="Duration-Weighted", repo_rate_bps=5.30):
    return RatesRVScannerEngine.load_rates_rv_scan(currency, curve_key, lookback, forward_months, weighting_scheme, repo_rate_bps)

def layout():
    return dbc.Container([
        html.H2("🔍 RiskV Pre-Trade Analytics & Rates RV Scanner", className="mb-4 text-primary"),
        html.P("Cross-sectional RV scanner identifying anomalies across global fixed income using PCA residuals, z-scores, and carry.", className="lead text-muted"),
        
        dbc.Row([
            dbc.Col([
                html.Label("Currency"),
                dcc.Dropdown(id="rrv-currency", options=[{"label": k, "value": k} for k in ["USD", "EUR", "HKD", "CNH", "SGD", "KRW"]], value="USD")
            ], width=3),
            dbc.Col([
                html.Label("Curve Key"),
                dbc.Input(id="rrv-curve-key", value="USD-IRS")
            ], width=3),
            dbc.Col([
                html.Label("Lookback (Days)"),
                dcc.Slider(id="rrv-lookback", min=21, max=252, step=21, value=65, marks={21:"21d", 65:"65d", 252:"252d"})
            ], width=3),
            dbc.Col([
                html.Label("Carry Horizon"),
                dcc.Dropdown(id="rrv-forward-months", options=[{"label": f"{m}M", "value": m} for m in [1, 3, 6]], value=3)
            ], width=3),
        ], className="mb-3"),

        dbc.Row([
            dbc.Col([
                html.Label("Weighting Scheme"),
                dcc.Dropdown(
                    id="rrv-weighting-scheme",
                    options=[
                        {"label": "Duration-Weighted", "value": "Duration-Weighted"},
                        {"label": "50/50 Unweighted", "value": "50/50 Unweighted"}
                    ],
                    value="Duration-Weighted",
                    clearable=False
                )
            ], width=3),
            dbc.Col([
                html.Label("Repo Rate (bp)"),
                dbc.Input(id="rrv-repo-rate", type="number", value=5.30, step=0.05)
            ], width=3),
        ], className="mb-4"),
        
        dbc.Button("▶ Run RV Scan", id="rrv-scan-btn", color="primary", className="mb-4"),
        
        dcc.Loading([
            html.Div(id="rrv-output-container", children=compute_rates_rv(1, "USD", "USD-IRS", 65, 3, "Duration-Weighted", 5.30))
        ])
    ], fluid=True, className="mt-4")

@callback(
    Output("rrv-curve-key", "value"),
    Input("rrv-currency", "value"),
    prevent_initial_call=True
)
def sync_curve_key_with_currency(currency):
    curve_key_map = {
        "USD": "USD-IRS",
        "EUR": "EUR-ESTR",
        "HKD": "HKD-HIBOR",
        "CNH": "CNH-SHIBOR",
        "SGD": "SGD-SORA",
        "KRW": "KRW-MSB"
    }
    return curve_key_map.get(currency, f"{currency}-IRS")

@callback(
    Output("rrv-output-container", "children"),
    Input("rrv-scan-btn", "n_clicks"),
    State("rrv-currency", "value"),
    State("rrv-curve-key", "value"),
    State("rrv-lookback", "value"),
    State("rrv-forward-months", "value"),
    State("rrv-weighting-scheme", "value"),
    State("rrv-repo-rate", "value"),
    prevent_initial_call=False
)
def compute_rates_rv(n_clicks, currency, curve_key, lookback, forward_months, weighting_scheme="Duration-Weighted", repo_rate=5.30):
    repo_rate_val = float(repo_rate) if repo_rate is not None else 5.30
    weighting_scheme_val = str(weighting_scheme) if weighting_scheme else "Duration-Weighted"
    try:
        res = cached_load_rates_rv_scan(currency, curve_key, lookback, forward_months, weighting_scheme_val, repo_rate_val)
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
        return (
            dbc.Alert(
                f"DataStatus.UNAVAILABLE: Yield curve data for {currency} ({curve_key}) is unpopulated in Unified DAO. "
                "Please trigger rates ingestion pipeline.",
                color="warning",
                className="my-3"
            ),
            go.Figure().update_layout(template="plotly_dark", title=f"Dislocations ({currency}) - No Data"),
            go.Figure().update_layout(template="plotly_dark", title=f"Forward Matrix ({currency}) - No Data")
        )

    import datetime as dt
    # Format dataframe for display
    display_df = snapshot.copy()
    
    # Insert End Date
    today = dt.date.today()
    display_df.insert(1, "End Date", display_df["Tenor"].apply(lambda x: (today + dt.timedelta(days=_parse_tenor_to_days(x))).strftime('%Y-%m-%d')))
    
    for c in display_df.columns:
        if "bp" in c or "Z-Score" in c or "Live" in c:
            display_df[c] = display_df[c].round(4)
            
    table = PerspectiveDataTable(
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
            html.H5("Carry and Roll-down"),
            PerspectiveDataTable(
                data=carry_df.to_dict('records'),
                columns=[{"name": i, "id": i} for i in carry_df.columns],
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
            PerspectiveDataTable(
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
            PerspectiveDataTable(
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

    return html.Div([
        metrics,
        plot_div,
        html.Br(),
        html.H5("Outright & Curve RV Snapshot"),
        table,
        fly_section,
        carry_roll_table if carry_roll_table else html.Div(),
        candidates_section
    ])
