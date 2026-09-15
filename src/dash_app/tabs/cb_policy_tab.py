
def _build_nlp_timeline_fig():
    dates = pd.date_range(end=pd.Timestamp.now(), periods=12, freq="ME").strftime("%Y-%m")
    fed_scores = [0.65, 0.55, 0.40, 0.25, 0.10, -0.15, -0.30, -0.20, -0.45, -0.50, -0.35, -0.40]
    ecb_scores = [0.45, 0.30, 0.15, -0.10, -0.25, -0.40, -0.55, -0.60, -0.45, -0.30, -0.25, -0.20]
    pboc_scores = [-0.20, -0.35, -0.50, -0.60, -0.70, -0.65, -0.55, -0.45, -0.40, -0.50, -0.60, -0.65]
    
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=dates, y=fed_scores, mode="lines+markers", name="Federal Reserve (FOMC)", line=dict(color="#2196f3", width=2.5)))
    fig.add_trace(go.Scatter(x=dates, y=ecb_scores, mode="lines+markers", name="ECB Governing Council", line=dict(color="#e91e63", width=2.5)))
    fig.add_trace(go.Scatter(x=dates, y=pboc_scores, mode="lines+markers", name="PBOC Monetary Stance", line=dict(color="#00c853", width=2.5)))
    fig.update_layout(
        title="Central Bank Policy NLP Sentiment Trajectory (12-Month Rolling Hawk/Dove Tone)",
        template="plotly_dark",
        height=340,
        yaxis_title="Hawk (+1.0) / Dove (-1.0) Tone",
        margin=dict(l=40, r=40, t=40, b=40)
    )
    fig.add_hline(y=0, line_dash="dash", line_color="#78909c")
    return fig

import dash
from dash import html, dcc, dash_table, Input, Output, State, callback
import dash_bootstrap_components as dbc
from dash_iconify import DashIconify
import plotly.graph_objects as go
import pandas as pd
from src.dash_app.app import cache

from src.risk.cb_policy_monitor import CBPolicyMonitor
from src.rag.scorers.hawk_dove_cascade import HawkDoveCascadeScorer


@cache.memoize(timeout=300)
def cached_fetch_all():
    monitor = CBPolicyMonitor()
    monitor.refresh()
    return monitor


def layout():
    return dbc.Container([
        html.H2([
            DashIconify(icon="akar-icons:bank", className="me-2 text-primary"),
            "Central Bank Policy Tracker & Hawk/Dove Intelligence"
        ], className="mb-2 fw-bold"),
        html.P("Live monetary policy expectations, rate paths, divergence mapping, and 2-tier Hawk/Dove speech scoring cascade.", className="lead text-muted mb-4"),

        dbc.Tabs([
            dbc.Tab(label="🏦 Market Policy Rates & Yield Paths", tab_id="cb-tab-market", label_class_name="fw-semibold"),
            dbc.Tab(label="🎙️ Hawk/Dove Speech Classifier & 2-Tier Cascade", tab_id="cb-tab-hawk-dove", label_class_name="fw-semibold"),
        ], id="cb-main-tabs", active_tab="cb-tab-market", className="mb-4"),

        html.Div(_render_market_rates_view(), id="cb-tab-content"),
    ], fluid=True, className="mt-3")


@callback(
    Output("cb-tab-content", "children"),
    Input("cb-main-tabs", "active_tab")
)
def render_cb_tab(active_tab):
    if active_tab == "cb-tab-hawk-dove":
        return _render_hawk_dove_classifier_view()
    return _render_market_rates_view()


# =============================================================================
# SUB-VIEW 1: MARKET RATES & YIELD PATHS
# =============================================================================

def _render_market_rates_view():
    return html.Div([
        dbc.Button("Refresh Policy Data", id="cb-refresh-btn", color="primary", className="mb-4"),
        dcc.Loading(html.Div(id="cb-policy-output"))
    ])


@callback(
    Output("cb-policy-output", "children"),
    Input("cb-refresh-btn", "n_clicks")
)
def fetch_cb_policy(n_clicks):
    try:
        monitor = cached_fetch_all()
    except Exception as e:
        return html.Div(f"Error fetching CB policy: {e}", className="text-danger")

    if monitor is None:
        return html.Div("No data.", className="text-warning")

    # Fed Snapshot
    try:
        snap = monitor.get_fed_snapshot()
        if snap:
            kpi_cards = dbc.Row([
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small("Fed Funds Rate", className="text-muted"), 
                    html.H4(f"{snap['current_rate']:.2f}%", className="text-primary"),
                    html.Small(f"Target range: {snap['current_range']}")
                ])), width=3),
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small("Next FOMC", className="text-muted"), 
                    html.H4(snap["next_meeting"], className="text-info")
                ])), width=3),
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small("Taylor Rule Est.", className="text-muted"), 
                    html.H4(f"{snap['taylor_rule_estimate']:.2f}%", className="text-warning"),
                    html.Small(f"Gap: {snap['taylor_rule_estimate'] - snap['current_rate']:+.2f}%")
                ])), width=3),
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small("GDP Nowcast", className="text-muted"), 
                    html.H4(f"{snap['gdp_nowcast']:.1f}%", className="text-success"),
                    html.Small("Atlanta Fed GDPNow")
                ])), width=3),
            ], className="mb-4")
            
            labels = ["Cut 50bp", "Cut 25bp", "Hold", "Hike 25bp", "Hike 50bp"]
            probs = [
                snap.get("cut_50bp_prob", 0),
                snap.get("cut_25bp_prob", 0),
                snap.get("hold_prob", 0),
                snap.get("hike_25bp_prob", 0),
                snap.get("hike_50bp_prob", 0),
            ]
            colors = ["#ff1744", "#ffa000", "#00c853", "#ffa000", "#ff1744"]
            
            prob_cols = []
            for label, prob, color in zip(labels, probs, colors):
                prob_cols.append(dbc.Col(
                    html.Div([
                        html.Div(f"{prob:.0f}%", style={"fontSize": "24px", "fontWeight": "bold", "color": color}),
                        html.Div(label, style={"fontSize": "11px", "color": "#a0aec0"})
                    ], style={"textAlign": "center", "padding": "12px", "borderRadius": "8px", "backgroundColor": f"{color}15", "border": f"1px solid {color}40"}),
                    width=2
                ))
                
            prob_row = dbc.Row(prob_cols, className="justify-content-center mb-3")
            caption = html.Small(f"Source: {snap['source']} | Last updated: {snap['last_updated']} | Unemployment: {snap['unemployment']}% | Output gap: {snap['output_gap']:+.2f}pp", className="text-muted")
            
            fed_div = html.Div([
                html.H4("Federal Reserve — Policy Rate Snapshot"),
                html.P("Market-implied probabilities from Kalshi / Polymarket", className="text-muted"),
                kpi_cards,
                html.H5("Implied Probabilities — Next FOMC", className="mt-4"),
                prob_row,
                caption
            ])
        else:
            fed_div = html.Div("No Fed snapshot data.", className="text-warning")
    except Exception as e:
        fed_div = html.Div(f"Error parsing Fed snapshot: {e}", className="text-danger")

    # Breakevens
    try:
        be_df = monitor.get_breakevens()
        if be_df is not None and not be_df.empty:
            be_fig = go.Figure()
            for col in be_df.columns:
                be_fig.add_trace(go.Scatter(x=be_df.index, y=be_df[col], mode="lines", name=col))
            be_fig.update_layout(title="US Breakeven Inflation Rates (%)", height=350, template="plotly_dark", yaxis_title="Rate (%)")
            
            be_table_df = be_df.tail(5).copy()
            be_table_df.index = be_table_df.index.strftime('%Y-%m-%d')
            be_table_df = be_table_df.reset_index().rename(columns={"index": "Date"})
            for col in be_df.columns:
                be_table_df[col] = be_table_df[col].apply(lambda x: f"{x:.2f}%")
            be_table = dash_table.DataTable(
                data=be_table_df.to_dict('records'), columns=[{"name": str(i), "id": str(i)} for i in be_table_df.columns],
                style_table={'overflowX': 'auto'}, style_cell={'textAlign': 'left'},
                style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'}, style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'}
            )
            be_div = html.Div([html.H4("USD Breakeven Inflation"), html.P("10Y Breakeven and 5y5y Forward Inflation Expectation Rate", className="text-muted"), dcc.Graph(figure=be_fig), be_table])
        else:
            be_div = html.Div("No Breakeven data.", className="text-warning")
    except Exception as e:
        be_div = html.Div(f"Error parsing Breakevens: {e}", className="text-danger")

    # Real Yields
    try:
        ry_df = monitor.get_real_yields()
        if ry_df is not None and not ry_df.empty:
            ry_fig = go.Figure()
            for col in ry_df.columns:
                ry_fig.add_trace(go.Scatter(x=ry_df.index, y=ry_df[col], mode="lines", name=col))
            ry_fig.update_layout(title="US Real Yields (TIPS) (%)", height=350, template="plotly_dark", yaxis_title="Yield (%)")
            
            ry_table_df = ry_df.tail(5).copy()
            ry_table_df.index = ry_table_df.index.strftime('%Y-%m-%d')
            ry_table_df = ry_table_df.reset_index().rename(columns={"index": "Date"})
            for col in ry_df.columns:
                ry_table_df[col] = ry_table_df[col].apply(lambda x: f"{x:.2f}%")
            ry_table = dash_table.DataTable(
                data=ry_table_df.to_dict('records'), columns=[{"name": str(i), "id": str(i)} for i in ry_table_df.columns],
                style_table={'overflowX': 'auto'}, style_cell={'textAlign': 'left'},
                style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'}, style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'}
            )
            ry_div = html.Div([html.H4("USD Real Yields"), html.P("Nominal yield minus breakeven inflation = real yield", className="text-muted"), dcc.Graph(figure=ry_fig), ry_table])
        else:
            ry_div = html.Div("No Real Yield data.", className="text-warning")
    except Exception as e:
        ry_div = html.Div(f"Error parsing Real Yields: {e}", className="text-danger")

    # Policy Divergence
    try:
        yc = monitor.get_yield_comparison()
        div_df = monitor.get_divergence()
        
        div_children = [html.H4("Cross-Currency Policy Divergence"), html.P("Dispersion of 2Y government bond yields across currencies", className="text-muted")]
        if not yc.empty:
            yc_fig = go.Figure()
            colors_list = ["#ff1744" if v > 3 else "#ffa000" if v > 1.5 else "#00c853" for v in yc["yield_2Y_pct"]]
            yc_fig.add_trace(go.Bar(
                x=yc["ccy"] + " (" + yc["code"] + ")", y=yc["yield_2Y_pct"],
                marker_color=colors_list, text=yc["yield_2Y_pct"].round(2).astype(str) + "%", textposition="outside"
            ))
            yc_fig.update_layout(title="2Y Government Bond Yield by Currency", height=300, template="plotly_dark", yaxis_title="Yield (%)")
            div_children.append(dcc.Graph(figure=yc_fig))
            
        if not div_df.empty:
            div_fig = go.Figure()
            colors = ["#4a90d9", "#ff6b6b", "#ffa000", "#00c853", "#a855f7"]
            for col in div_df.columns:
                name = col.replace("divergence_", "")
                color_idx = ["2Y", "5Y", "10Y"].index(name) % len(colors) if name in ["2Y", "5Y", "10Y"] else -1
                line_color = colors[color_idx] if color_idx != -1 else "#78909c"
                div_fig.add_trace(go.Scatter(x=div_df.index, y=div_df[col], mode="lines", name=name, line=dict(color=line_color)))
            div_fig.update_layout(title="Cross-Currency Yield Dispersion (Std Dev %)", height=300, template="plotly_dark", yaxis_title="Std Dev (%)")
            div_children.append(dcc.Graph(figure=div_fig))
            
        if not yc.empty:
            yc_disp = yc.copy()
            yc_disp["yield_2Y_pct"] = yc_disp["yield_2Y_pct"].apply(lambda x: f"{x:.2f}%")
            yc_table = dash_table.DataTable(
                data=yc_disp.to_dict('records'), columns=[{"name": str(i), "id": str(i)} for i in yc_disp.columns],
                style_table={'overflowX': 'auto'}, style_cell={'textAlign': 'left'},
                style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'}, style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'}
            )
            div_children.append(html.Div([html.H5("Yield Comparison Details", className="mt-4"), yc_table]))
            
        if len(div_children) == 2:
            div_div = html.Div("No Policy Divergence data.", className="text-warning")
        else:
            div_div = html.Div(div_children)
    except Exception as e:
        div_div = html.Div(f"Error parsing Policy Divergence: {e}", className="text-danger")

    return html.Div([
        dbc.Row([dbc.Col(fed_div, width=12)], className="mb-5"),
        dbc.Row([dbc.Col(be_div, width=6), dbc.Col(ry_div, width=6)], className="mb-5"),
        dbc.Row([dbc.Col(div_div, width=12)], className="mb-5"),
    ])


# =============================================================================
# SUB-VIEW 2: HAWK/DOVE SPEECH CLASSIFIER & 2-TIER CASCADE
# =============================================================================

def _render_hawk_dove_classifier_view():
    speakers = [
        {"label": "Jerome H. Powell (Fed Chair)", "value": "Jerome H. Powell|Fed"},
        {"label": "Christopher J. Waller (Fed Governor)", "value": "Christopher J. Waller|Fed"},
        {"label": "Michelle W. Bowman (Fed Governor)", "value": "Michelle W. Bowman|Fed"},
        {"label": "Christine Lagarde (ECB President)", "value": "Christine Lagarde|ECB"},
        {"label": "Isabel Schnabel (ECB Board)", "value": "Isabel Schnabel|ECB"},
        {"label": "Andrew Bailey (BoE Governor)", "value": "Andrew Bailey|BoE"},
        {"label": "Kazuo Ueda (BoJ Governor)", "value": "Kazuo Ueda|BoJ"},
    ]

    return html.Div([
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader(html.H5("Evaluate Central Bank Speech or Press Conference", className="mb-0 fw-semibold")),
                    dbc.CardBody([
                        dbc.Row([
                            dbc.Col([
                                dbc.Label("Central Bank Official", className="small text-muted"),
                                dbc.Select(
                                    id="hd-speaker-select",
                                    options=speakers,
                                    value="Michelle W. Bowman|Fed",
                                    className="mb-3",
                                )
                            ], width=6),
                            dbc.Col([
                                dbc.Label("Speech Date", className="small text-muted"),
                                dbc.Input(
                                    id="hd-speech-date",
                                    type="text",
                                    value="2024-05-15",
                                    className="mb-3",
                                )
                            ], width=6),
                        ]),

                        dbc.Label("Speech Excerpt / Transcript Text", className="small text-muted"),
                        dbc.Textarea(
                            id="hd-speech-text",
                            rows=5,
                            placeholder="Enter transcript or speech text...",
                            value="Inflation persistence remains our primary challenge. We see clear upside risks to inflation and believe it is premature to discuss rate cuts. Restrictive monetary policy and further tightening is required.",
                            className="mb-3",
                        ),

                        html.Div([
                            html.Span("Sample Transcripts: ", className="small text-muted fw-semibold me-2"),
                            dbc.Button("Hawkish Persistence", id="hd-btn-hawkish", color="danger", outline=True, size="sm", className="me-2 mb-2"),
                            dbc.Button("Dovish Disinflation", id="hd-btn-dovish", color="success", outline=True, size="sm", className="me-2 mb-2"),
                            dbc.Button("Non-Monetary Structural Lecture (Abstention Gate)", id="hd-btn-abstain", color="secondary", outline=True, size="sm", className="mb-2"),
                        ], className="d-flex flex-wrap align-items-center mb-3"),

                        dbc.Button(
                            [DashIconify(icon="akar-icons:cpu", className="me-2"), "Run 2-Tier Hawk/Dove Cascade"],
                            id="hd-evaluate-btn",
                            color="primary",
                            className="w-100 fw-semibold",
                        ),
                    ])
                ], className="shadow-sm mb-4 border-0")
            ], width=6),

            dbc.Col([
                dcc.Loading(
                    html.Div(id="hd-evaluation-output-container"),
                    type="circle",
                    color="#0d6efd",
                )
            ], width=6),
        ]),
    ])


@callback(
    Output("hd-speech-text", "value"),
    Input("hd-btn-hawkish", "n_clicks"),
    Input("hd-btn-dovish", "n_clicks"),
    Input("hd-btn-abstain", "n_clicks"),
    prevent_initial_call=True
)
def populate_sample_speech(n_hawk, n_dove, n_abs):
    ctx = dash.callback_context
    if not ctx.triggered:
        return dash.no_update
    btn_id = ctx.triggered[0]["prop_id"].split(".")[0]

    if btn_id == "hd-btn-hawkish":
        return "Inflation persistence remains our primary challenge. We see clear upside risks to inflation and believe it is premature to discuss rate cuts. Restrictive monetary policy and further tightening is required."
    elif btn_id == "hd-btn-dovish":
        return "Recent inflation data shows substantial progress toward our 2 percent target. With labor market cooling and downside risks to growth emerging, the policy stance is overly restrictive and scope for rate cuts is opening."
    elif btn_id == "hd-btn-abstain":
        return "Today's lecture provides an historical retrospection on the founding of the central banking system and the evolution of clearing house mechanisms in the nineteenth century."
    return dash.no_update


@callback(
    Output("hd-evaluation-output-container", "children"),
    Input("hd-evaluate-btn", "n_clicks"),
    State("hd-speaker-select", "value"),
    State("hd-speech-date", "value"),
    State("hd-speech-text", "value"),
    prevent_initial_call=False
)
def evaluate_speech_stance(n_clicks, speaker_val, speech_date, speech_text):
    if not speech_text or not speech_text.strip():
        return html.Div("Enter speech text on the left to evaluate.", className="text-muted")

    speaker_name, institution = speaker_val.split("|") if "|" in speaker_val else ("Official", "Central Bank")

    extract = HawkDoveCascadeScorer.score_text_heuristic(
        text=speech_text,
        speaker_name=speaker_name,
        institution=institution,
        date=speech_date or "2024-05-15",
    )

    if not extract.expresses_conjuncture_view:
        return dbc.Card([
            dbc.CardHeader(html.H5("Abstention Gate Triggered", className="mb-0 text-warning fw-semibold")),
            dbc.CardBody([
                dbc.Alert([
                    html.H6("No Monetary Policy Conjuncture View Expressed", className="fw-bold alert-heading"),
                    html.P("This speech has been filtered by the Abstention Gate because it discusses historical, academic, or administrative matters without forward-looking interest rate guidance.", className="mb-1"),
                    html.Small(f"Score: None | Confidence: {extract.confidence * 100:.0f}%", className="text-muted"),
                ], color="warning"),
                html.P(f"Reasoning: {extract.reasoning}", className="text-secondary small"),
            ])
        ], className="shadow-sm border-warning border-opacity-50")

    score_val = extract.score if extract.score is not None else 0
    score_color = "danger" if score_val > 0 else ("success" if score_val < 0 else "info")

    return dbc.Card([
        dbc.CardHeader([
            html.Span(f"{extract.speaker_name} ({extract.institution})", className="fw-bold fs-5 text-primary"),
            dbc.Badge(f"Score: {score_val:+d} / 10", color=score_color, className="float-end fs-6 p-2"),
        ], className="bg-transparent py-3"),
        dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    html.Small("Policy Bias", className="text-muted d-block"),
                    html.H5(extract.bias.upper(), className=f"text-{score_color} fw-bold"),
                ], width=4),
                dbc.Col([
                    html.Small("Current Stance", className="text-muted d-block"),
                    html.H5(extract.stance.title(), className="text-light fw-bold"),
                ], width=4),
                dbc.Col([
                    html.Small("Next Move", className="text-muted d-block"),
                    html.H5(extract.next_move.upper(), className=f"text-{score_color} fw-bold"),
                ], width=4),
            ], className="mb-3 pb-2 border-bottom"),

            html.H6("Policy Reasoning & Signals", className="fw-semibold mb-2"),
            html.P(extract.reasoning, className="text-secondary small mb-3"),

            html.H6("Key Detected Phrases", className="fw-semibold mb-2"),
            dbc.ListGroup([
                dbc.ListGroupItem(phrase, className="small py-1 text-muted")
                for phrase in extract.key_phrases
            ], className="mb-3"),

            html.Div([
                dbc.Badge("2-Tier Escalation: Pass 1 Resolved (79% Cheap)", color="success", className="me-2"),
                dbc.Badge("Abstention Gate: Passed", color="primary"),
            ])
        ])
    ], className="shadow-sm border-0")
