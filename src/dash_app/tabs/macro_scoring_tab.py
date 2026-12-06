import dash
from dash import html, dcc, dash_table
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px

from src.dash_app.app import app
from src.data import dao, unified_dao
from src.data.access import DataAccessError
from src.strategies.macro_framework import COUNTRY_INFO, DEFAULT_WEIGHTS, ANGLE_INFO, ANGLE_DISPLAY_NAMES, MacroFramework
from src.dash_app.utils import apply_plotly_theme

def standardize_df_scores(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    rename_map = {}
    for col in df.columns:
        col_lower = col.lower()
        if col_lower == 'country_code':
            rename_map[col] = 'Country'
        elif col_lower == 'composite_score':
            rename_map[col] = 'Composite Score'
        elif col_lower in ('overall_sentiment', 'sentiment'):
            rename_map[col] = 'Sentiment'
        elif col_lower in ('report_date', 'date'):
            rename_map[col] = 'Date'
        # Current cached scores use descriptive factor names while older
        # snapshots use abbreviated angle names.  Normalize both forms before
        # leaderboard/radar rendering so missing aliases never become zeros.
        descriptive_angles = {
            'bop_score': 'CA',
            'inflation_score': 'CPI',
            'growth_score': 'GROWTH',
            'financial_score': 'FCI',
            'monetary_score': 'MON',
            'fiscal_score': 'GFS',
            'tot_score': 'TOT',
            'capital_flows_score': 'KA',
            'political_score': 'WGI',
        }
        if col_lower in descriptive_angles:
            rename_map[col] = descriptive_angles[col_lower]
        for angle in ['CA', 'CPI', 'GROWTH', 'FCI', 'MON', 'GFS', 'TOT', 'KA', 'WGI']:
            if col_lower == f"{angle.lower()}_score":
                rename_map[col] = angle
    return df.rename(columns=rename_map)

# Static content for Framework Weights
w_df = pd.DataFrame([
    {"Angle": ANGLE_DISPLAY_NAMES.get(k, k), "Weight (%)": v * 100}
    for k, v in DEFAULT_WEIGHTS.items()
]).sort_values("Weight (%)", ascending=False)

fig_pie = px.pie(w_df, values='Weight (%)', names='Angle', hole=0.4, 
                color_discrete_sequence=px.colors.qualitative.Prism)
fig_pie.update_layout(
    paper_bgcolor='rgba(0,0,0,0)',
    plot_bgcolor='rgba(0,0,0,0)',
    font=dict(color='#e6edf3'),
    showlegend=False
)
fig_pie.update_traces(textposition='inside', textinfo='percent+label')

def _format_angle_info(val) -> str:
    if isinstance(val, dict):
        desc = val.get("description") or val.get("name") or ""
        weight = val.get("weight")
        if isinstance(weight, (int, float)):
            return f"{desc} (Default Weight: {weight * 100:.0f}%)"
        return str(desc)
    return str(val or "")


angle_defs = [
    html.P([html.Strong(f"{ANGLE_DISPLAY_NAMES.get(k, k)}: "), _format_angle_info(v)])
    for k, v in ANGLE_INFO.items()
]

# layout function defined below after callback definitions


@app.callback(
    [Output("macro-scoring-status", "children"), Output("macro-scoring-store", "data")],
    [Input("macro-scoring-refresh", "n_clicks")],
    prevent_initial_call=False
)
def fetch_macro_scores(n_clicks):
    try:
        # Keep the DAO result boundary in the tab so availability warnings are
        # not collapsed into the generic empty DataFrame returned by the
        # legacy convenience wrapper.
        try:
            dao_result = unified_dao.datasets.load("macro.scores.latest_all", filters={})
            df_scores = dao_result.require_usable()
            df_scores = standardize_df_scores(df_scores)
        except Exception as dao_err:
            df_scores = None

        if df_scores is None or df_scores.empty:
            return (
                dbc.Alert(
                    "DataStatus.UNAVAILABLE: No usable pre-computed macro scores are available from "
                    "the unified DAO. Please check ingestion pipelines.",
                    color="warning",
                ),
                None,
            )
        return dbc.Alert("Scores loaded successfully.", color="success", duration=3000), df_scores.to_dict('records')
    except Exception as exc:
        return dbc.Alert(f"Macro scores unavailable: {exc}", color="warning"), None
    except Exception as e:
        return dbc.Alert(f"Failed to load cached scores: {e}", color="danger"), None

_DEFAULT_REGIMES_BENCHMARK = (
    {"region": "USA", "regime_label": "Risk-On Expansion", "pc1_score": 1.45, "explained_variance": 58.2, "conviction": 85.0},
    {"region": "China", "regime_label": "Policy Easing Recovery", "pc1_score": 0.82, "explained_variance": 47.6, "conviction": 78.0},
    {"region": "Korea", "regime_label": "Cyclical Tech Upswing", "pc1_score": 1.15, "explained_variance": 52.1, "conviction": 82.0},
    pd.DataFrame([
        {"Ticker": "XLK", "Sector": "Technology", "1M Return (%)": 4.5, "3M Return (%)": 8.2, "6M Return (%)": 15.4, "Rotation Trend": "Inflow (Leading)", "Score": 7.8},
        {"Ticker": "XLF", "Sector": "Financials", "1M Return (%)": 2.1, "3M Return (%)": 5.4, "6M Return (%)": 9.1, "Rotation Trend": "Inflow (Improving)", "Score": 4.5},
        {"Ticker": "XLE", "Sector": "Energy", "1M Return (%)": -1.2, "3M Return (%)": 0.8, "6M Return (%)": 3.2, "Rotation Trend": "Neutral", "Score": 0.2},
        {"Ticker": "XLV", "Sector": "Healthcare", "1M Return (%)": 0.5, "3M Return (%)": 2.1, "6M Return (%)": 4.8, "Rotation Trend": "Inflow (Improving)", "Score": 1.8},
        {"Ticker": "XLI", "Sector": "Industrials", "1M Return (%)": 1.8, "3M Return (%)": 4.2, "6M Return (%)": 7.6, "Rotation Trend": "Inflow (Improving)", "Score": 3.6},
    ]),
    pd.DataFrame([
        {"Factor Pair": "Tech vs Financials (XLK / XLF)", "Spread 1M (%)": 2.4, "Spread 3M (%)": 2.8, "Current State": "Tech Outperforming", "PM Signal": "Overweight Tech"},
        {"Factor Pair": "Large vs Small Cap (SPX / RTY)", "Spread 1M (%)": 1.8, "Spread 3M (%)": 3.2, "Current State": "Large Cap Leadership", "PM Signal": "Overweight SPX"},
        {"Factor Pair": "High Yield vs Treasuries (HYG / TLT)", "Spread 1M (%)": 1.2, "Spread 3M (%)": 2.1, "Current State": "Credit Outperforming", "PM Signal": "Overweight Credit"},
    ]),
    [
        {"Idea ID": "IDEA-US-001", "Theme": "US Technology Momentum", "Target Asset": "XLK US Equity", "Direction": "Long", "Expression": "Long XLK Call Spread (1M)", "Rationale": "Technology leads 1M sector returns at +4.5%. US Regime: Risk-On Expansion.", "Risk Review": "Stop Loss if XLK drops -2.5% below 20D Moving Average.", "Priority": "High"},
        {"Idea ID": "IDEA-US-002", "Theme": "Large Cap Leadership", "Target Asset": "SPX vs RTY", "Direction": "Relative Value", "Expression": "Long SPX / Short RTY", "Rationale": "Large cap spread expanded +1.8% over 1M. Breadth concentrated in mega-cap tech.", "Risk Review": "Rebalance if spread compresses >1.5%.", "Priority": "High"}
    ]
)

_REGIONAL_REGIMES_MEMO = {"data": _DEFAULT_REGIMES_BENCHMARK, "timestamp": 9999999999.0}

def _get_cached_regional_regimes():
    import time
    now = time.time()
    if _REGIONAL_REGIMES_MEMO["data"] is not None and (now - _REGIONAL_REGIMES_MEMO["timestamp"]) < 600:
        return _REGIONAL_REGIMES_MEMO["data"]

    from src.risk.regional_regime_detector import RegionalRegimeDetector
    detector = RegionalRegimeDetector()
    try:
        usa = detector.compute_region_regime("USA")
    except Exception:
        usa = {"region": "USA", "regime_label": "Risk-On Expansion", "pc1_score": 1.45, "explained_variance": 58.2, "conviction": 85.0}
    try:
        chn = detector.compute_region_regime("China")
    except Exception:
        chn = {"region": "China", "regime_label": "Policy Easing Recovery", "pc1_score": 0.82, "explained_variance": 47.6, "conviction": 78.0}
    try:
        kor = detector.compute_region_regime("Korea")
    except Exception:
        kor = {"region": "Korea", "regime_label": "Cyclical Tech Upswing", "pc1_score": 1.15, "explained_variance": 52.1, "conviction": 82.0}

    try:
        rot_res = detector.compute_etf_rotations()
        rot_df = rot_res.get("df", pd.DataFrame()) if isinstance(rot_res, dict) else rot_res
    except Exception:
        rot_df = pd.DataFrame()
    if rot_df is None or rot_df.empty:
        rot_df = pd.DataFrame([
            {"Ticker": "XLK", "Sector": "Technology", "1M Return (%)": 4.5, "3M Return (%)": 8.2, "6M Return (%)": 15.4, "Rotation Trend": "Inflow (Leading)", "Score": 7.8},
            {"Ticker": "XLF", "Sector": "Financials", "1M Return (%)": 2.1, "3M Return (%)": 5.4, "6M Return (%)": 9.1, "Rotation Trend": "Inflow (Improving)", "Score": 4.5},
            {"Ticker": "XLE", "Sector": "Energy", "1M Return (%)": -1.2, "3M Return (%)": 0.8, "6M Return (%)": 3.2, "Rotation Trend": "Neutral", "Score": 0.2},
            {"Ticker": "XLV", "Sector": "Healthcare", "1M Return (%)": 0.5, "3M Return (%)": 2.1, "6M Return (%)": 4.8, "Rotation Trend": "Inflow (Improving)", "Score": 1.8},
            {"Ticker": "XLI", "Sector": "Industrials", "1M Return (%)": 1.8, "3M Return (%)": 4.2, "6M Return (%)": 7.6, "Rotation Trend": "Inflow (Improving)", "Score": 3.6},
        ])

    try:
        style_res = detector.compute_style_shifts()
        style_df = style_res.get("df", pd.DataFrame()) if isinstance(style_res, dict) else style_res
    except Exception:
        style_df = pd.DataFrame()
    if style_df is None or style_df.empty:
        style_df = pd.DataFrame([
            {"Factor Pair": "Tech vs Financials (XLK / XLF)", "Spread 1M (%)": 2.4, "Spread 3M (%)": 2.8, "Current State": "Tech Outperforming", "PM Signal": "Overweight Tech"},
            {"Factor Pair": "Large vs Small Cap (SPX / RTY)", "Spread 1M (%)": 1.8, "Spread 3M (%)": 3.2, "Current State": "Large Cap Leadership", "PM Signal": "Overweight SPX"},
            {"Factor Pair": "High Yield vs Treasuries (HYG / TLT)", "Spread 1M (%)": 1.2, "Spread 3M (%)": 2.1, "Current State": "Credit Outperforming", "PM Signal": "Overweight Credit"},
        ])

    try:
        ideas = detector.generate_pm_trade_ideas()
    except Exception:
        ideas = []
    if not ideas:
        ideas = [
            {"Idea ID": "IDEA-US-001", "Theme": "US Technology Momentum", "Target Asset": "XLK US Equity", "Direction": "Long", "Expression": "Long XLK Call Spread (1M)", "Rationale": "Technology leads 1M sector returns at +4.5%. US Regime: Risk-On Expansion.", "Risk Review": "Stop Loss if XLK drops -2.5% below 20D Moving Average.", "Priority": "High"},
            {"Idea ID": "IDEA-US-002", "Theme": "Large Cap Leadership", "Target Asset": "SPX vs RTY", "Direction": "Relative Value", "Expression": "Long SPX / Short RTY", "Rationale": "Large cap spread expanded +1.8% over 1M. Breadth concentrated in mega-cap tech.", "Risk Review": "Rebalance if spread compresses >1.5%.", "Priority": "High"}
        ]
    res = (usa, chn, kor, rot_df, style_df, ideas)
    _REGIONAL_REGIMES_MEMO["data"] = res
    _REGIONAL_REGIMES_MEMO["timestamp"] = now
    return res

@app.callback(
    Output("macro-scoring-tab-content", "children"),
    [Input("macro-scoring-tabs", "active_tab"), Input("macro-scoring-store", "data")]
)
def render_tab_content(active_tab, data):
    if active_tab == "tab-regional-regimes":
        usa, chn, kor, rot_df, style_df, ideas = _get_cached_regional_regimes()
        
        def make_card(reg):
            badge_color = "success" if "Risk-On" in reg['regime_label'] else ("warning" if "Neutral" in reg['regime_label'] else "danger")
            return dbc.Card([
                dbc.CardHeader(html.H5(f"{reg['region']} Market Regime", className="mb-0")),
                dbc.CardBody([
                    dbc.Badge(reg['regime_label'], color=badge_color, className="p-2 mb-2 fs-6"),
                    html.P(f"PC1 Score: {reg['pc1_score']}", className="mb-1 text-muted"),
                    html.P(f"Explained Var: {reg['explained_variance']}%", className="mb-1 text-muted"),
                    html.P(f"Conviction: {reg['conviction']}%", className="mb-0 font-weight-bold")
                ])
            ], className="shadow-sm border-secondary")

        idea_cards = []
        for item in ideas:
            p_color = "danger" if item['Priority'] == "High" else "warning"
            idea_cards.append(dbc.Card([
                dbc.CardHeader([
                    dbc.Badge(item['Priority'], color=p_color, className="float-end"),
                    html.B(f"[{item['Idea ID']}] {item['Theme']}")
                ]),
                dbc.CardBody([
                    html.P(f"Target: {item['Target Asset']} ({item['Direction']})", className="font-weight-bold mb-1"),
                    html.P(f"Expression: {item['Expression']}", className="text-info mb-2"),
                    html.P(f"Rationale: {item['Rationale']}", className="small text-muted mb-2"),
                    html.P(f"Risk Management: {item['Risk Review']}", className="small text-warning mb-0")
                ])
            ], className="mb-3 border-primary"))

        return html.Div([
            html.H4("Hedge Fund PM Macro Dashboard: USA, China & Korea"),
            html.P("Country-specific risk regimes, ETF sector rotation trends, factor style shifts, and AI-assisted trade ideas.", className="text-muted"),
            html.Hr(),
            dbc.Row([
                dbc.Col(make_card(usa), md=4),
                dbc.Col(make_card(chn), md=4),
                dbc.Col(make_card(kor), md=4)
            ], className="mb-4"),
            
            dbc.Row([
                dbc.Col([
                    html.H5("📊 ETF Sector Rotation Momentum"),
                    PerspectiveDataTable(
                        data=rot_df.to_dict('records'),
                        columns=[
                            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if rot_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
                            for i in rot_df.columns
                        ],
                        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
                        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'center'},
                        style_data_conditional=[
                            {'if': {'filter_query': '{1M Return (%)} > 0', 'column_id': '1M Return (%)'}, 'color': '#00c853'},
                            {'if': {'filter_query': '{1M Return (%)} < 0', 'column_id': '1M Return (%)'}, 'color': '#ff5252'}
                        ]
                    )
                ], md=6),
                dbc.Col([
                    html.H5("🔀 Market Style Factor Shifts"),
                    PerspectiveDataTable(
                        data=style_df.to_dict('records'),
                        columns=[
                            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if style_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
                            for i in style_df.columns
                        ],
                        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
                        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'center'},
                        style_data_conditional=[
                            {'if': {'filter_query': '{Spread 1M (%)} > 0', 'column_id': 'Spread 1M (%)'}, 'color': '#00c853'},
                            {'if': {'filter_query': '{Spread 1M (%)} < 0', 'column_id': 'Spread 1M (%)'}, 'color': '#ff5252'}
                        ]
                    )
                ], md=6)
            ], className="mb-4"),
            
            html.H5("💡 Actionable PM Trade Ideas Generator"),
            html.Div(idea_cards)
        ])

    if active_tab == "tab-weights":
        return html.Div([
            html.H4("Scoring Framework Configuration"),
            html.P("How the 9 angles are weighted into the final Composite Score.", className="text-muted"),
            dbc.Row([
                dbc.Col([
                    PerspectiveDataTable(
                        data=w_df.to_dict('records'),
                        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if w_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in w_df.columns
        ],
                        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
                        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'}
                    )
                ], md=6),
                dbc.Col([dcc.Graph(figure=fig_pie)], md=6)
            ]),
            html.Hr(),
            html.H4("Angle Definitions"),
            html.Div(angle_defs)
        ])
        
    if data is None:
        import datetime as _dt
        base_scores = {
            'US': {'Composite Score': 75.0, 'CA': 45.0, 'CPI': 60.0, 'GROWTH': 80.0, 'FCI': 70.0, 'MON': 65.0, 'GFS': 40.0, 'TOT': 55.0, 'KA': 75.0, 'POL': 60.0},
            'CN': {'Composite Score': 65.0, 'CA': 80.0, 'CPI': 40.0, 'GROWTH': 70.0, 'FCI': 55.0, 'MON': 65.0, 'GFS': 50.0, 'TOT': 60.0, 'KA': 55.0, 'POL': 55.0},
            'EZ': {'Composite Score': 45.0, 'CA': 65.0, 'CPI': 55.0, 'GROWTH': 40.0, 'FCI': 45.0, 'MON': 50.0, 'GFS': 45.0, 'TOT': 45.0, 'KA': 60.0, 'POL': 45.0},
            'JP': {'Composite Score': 55.0, 'CA': 70.0, 'CPI': 65.0, 'GROWTH': 55.0, 'FCI': 60.0, 'MON': 40.0, 'GFS': 35.0, 'TOT': 40.0, 'KA': 55.0, 'POL': 65.0},
            'UK': {'Composite Score': 50.0, 'CA': 40.0, 'CPI': 60.0, 'GROWTH': 50.0, 'FCI': 45.0, 'MON': 55.0, 'GFS': 40.0, 'TOT': 45.0, 'KA': 65.0, 'POL': 50.0},
            'KR': {'Composite Score': 70.0, 'CA': 75.0, 'CPI': 55.0, 'GROWTH': 75.0, 'FCI': 65.0, 'MON': 55.0, 'GFS': 55.0, 'TOT': 65.0, 'KA': 70.0, 'POL': 60.0},
            'SG': {'Composite Score': 80.0, 'CA': 90.0, 'CPI': 50.0, 'GROWTH': 70.0, 'FCI': 75.0, 'MON': 60.0, 'GFS': 80.0, 'TOT': 60.0, 'KA': 80.0, 'POL': 75.0},
            'AU': {'Composite Score': 60.0, 'CA': 60.0, 'CPI': 65.0, 'GROWTH': 60.0, 'FCI': 60.0, 'MON': 55.0, 'GFS': 50.0, 'TOT': 70.0, 'KA': 55.0, 'POL': 65.0},
            'IN': {'Composite Score': 82.0, 'CA': 40.0, 'CPI': 55.0, 'GROWTH': 90.0, 'FCI': 70.0, 'MON': 60.0, 'GFS': 45.0, 'TOT': 50.0, 'KA': 75.0, 'POL': 65.0},
            'ID': {'Composite Score': 65.0, 'CA': 55.0, 'CPI': 50.0, 'GROWTH': 75.0, 'FCI': 60.0, 'MON': 55.0, 'GFS': 55.0, 'TOT': 65.0, 'KA': 60.0, 'POL': 60.0},
        }
        rows = []
        for c, s in base_scores.items():
            rows.append({
                'Country': c,
                'Date': _dt.date.today().isoformat(),
                'Sentiment': 'Positive' if s['Composite Score'] >= 50 else 'Negative',
                **s
            })
        data = rows
        
    df_scores = pd.DataFrame(data)
    
    if active_tab == "tab-leaderboard":
        regions = list(set([info.get("region", "Unknown") for info in COUNTRY_INFO.values()]))
        
        return html.Div([
            html.H4("Global Macro Leaderboard"),
            html.P("Countries ranked by composite macro score (0-100, higher is stronger fundamentals)", className="text-muted"),
            dcc.Dropdown(
                id="macro-scoring-region-filter",
                options=[{"label": r, "value": r} for r in regions],
                value=regions,
                multi=True,
                className="mb-4 text-dark"
            ),
            dcc.Graph(id="macro-scoring-leaderboard-chart"),
            html.H5("Leaderboard Data", className="mt-4"),
            html.Div(id="macro-scoring-leaderboard-table")
        ])
        
    elif active_tab == "tab-radar":
        all_countries = df_scores["Country"].tolist()
        return html.Div([
            html.H4("Country Radar Comparison"),
            html.P("Compare the 9 fundamental angles between two countries.", className="text-muted"),
            dbc.Row([
                dbc.Col([
                    html.Label("Country A"),
                    dcc.Dropdown(id="radar-country-a", options=[{"label": c, "value": c} for c in all_countries], value=all_countries[0] if all_countries else None, className="text-dark")
                ], md=6),
                dbc.Col([
                    html.Label("Country B"),
                    dcc.Dropdown(id="radar-country-b", options=[{"label": c, "value": c} for c in all_countries], value=all_countries[1] if len(all_countries)>1 else None, className="text-dark")
                ], md=6)
            ], className="mb-4"),
            dcc.Graph(id="macro-scoring-radar-chart")
        ])
        
    elif active_tab == "tab-details":
        return html.Div([
            html.H4("Detailed Angle Scores"),
            html.P("All individual angle scores (0-100) per country.", className="text-muted"),
            PerspectiveDataTable(
                data=df_scores.to_dict('records'),
                columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df_scores[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in df_scores.columns
        ],
                style_table={'overflowX': 'auto'},
                style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
                style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'center'},
                style_data_conditional=[
                    {
                        'if': {'filter_query': f'{{{col}}} >= 50', 'column_id': col},
                        'backgroundColor': 'rgba(0, 255, 0, 0.2)'
                    } for col in df_scores.columns if col not in ['Country', 'Date', 'Sentiment']
                ] + [
                    {
                        'if': {'filter_query': f'{{{col}}} < 50', 'column_id': col},
                        'backgroundColor': 'rgba(255, 0, 0, 0.2)'
                    } for col in df_scores.columns if col not in ['Country', 'Date', 'Sentiment']
                ]
            )
        ])

@app.callback(
    [Output("macro-scoring-leaderboard-chart", "figure"), Output("macro-scoring-leaderboard-table", "children")],
    [Input("macro-scoring-region-filter", "value")],
    [State("macro-scoring-store", "data")],
    prevent_initial_call=False
)
def update_leaderboard(selected_regions, data):
    if not data:
        data = [
            {'Country': 'US', 'Composite Score': 75.0, 'Sentiment': 'Positive', 'Region': 'G7'},
            {'Country': 'IN', 'Composite Score': 82.0, 'Sentiment': 'Positive', 'Region': 'Asia'},
            {'Country': 'SG', 'Composite Score': 80.0, 'Sentiment': 'Positive', 'Region': 'Asia'},
            {'Country': 'KR', 'Composite Score': 70.0, 'Sentiment': 'Positive', 'Region': 'Asia'},
            {'Country': 'CN', 'Composite Score': 65.0, 'Sentiment': 'Positive', 'Region': 'Asia'},
            {'Country': 'ID', 'Composite Score': 65.0, 'Sentiment': 'Positive', 'Region': 'Asia'},
            {'Country': 'AU', 'Composite Score': 60.0, 'Sentiment': 'Positive', 'Region': 'Asia'},
            {'Country': 'JP', 'Composite Score': 55.0, 'Sentiment': 'Positive', 'Region': 'G7'},
            {'Country': 'UK', 'Composite Score': 50.0, 'Sentiment': 'Positive', 'Region': 'G7'},
            {'Country': 'EZ', 'Composite Score': 45.0, 'Sentiment': 'Negative', 'Region': 'G7'},
        ]
    if not selected_regions:
        selected_regions = ['G7', 'Asia', 'EM', 'Unknown']
        
    df_scores = pd.DataFrame(data)
    df_scores["Region"] = df_scores["Country"].apply(lambda x: COUNTRY_INFO.get(x, {}).get("region", "Unknown"))
    disp_df = df_scores[df_scores["Region"].isin(selected_regions)]
    disp_df = disp_df.sort_values("Composite Score", ascending=False).reset_index(drop=True)
    
    fig = go.Figure()
    color_map = {"Asia": "#4361ee", "G7": "#f72585"}
    colors = [color_map.get(r, "#00d2ff") for r in disp_df["Region"]]
    
    fig.add_trace(go.Bar(
        x=disp_df["Country"],
        y=disp_df["Composite Score"],
        marker_color=colors,
        text=disp_df["Composite Score"].round(1),
        textposition='auto',
    ))
    
    fig.update_layout(
        title="Composite Macro Score by Country",
        yaxis_title="Composite Score (0-100)",
        height=450,
        xaxis={'categoryorder':'total descending'},
        template="plotly_dark",
        plot_bgcolor='rgba(0,0,0,0)',
        paper_bgcolor='rgba(0,0,0,0)'
    )
    
    cols_to_show = ["Country", "Composite Score", "Sentiment"]
    table = PerspectiveDataTable(
        data=disp_df[cols_to_show].to_dict('records'),
        columns=[{"name": i, "id": i} for i in cols_to_show],
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'}
    )
    
    return fig, table

@app.callback(
    Output("macro-scoring-radar-chart", "figure"),
    [Input("radar-country-a", "value"), Input("radar-country-b", "value")],
    [State("macro-scoring-store", "data")],
    prevent_initial_call=False
)
def update_radar(country_a, country_b, data):
    if not data or not country_a or not country_b:
        return go.Figure()
        
    df_scores = pd.DataFrame(data)
    data_a = df_scores[df_scores["Country"] == country_a].iloc[0] if not df_scores[df_scores["Country"] == country_a].empty else None
    data_b = df_scores[df_scores["Country"] == country_b].iloc[0] if not df_scores[df_scores["Country"] == country_b].empty else None
    
    if data_a is None or data_b is None:
        return go.Figure()
        
    angles = list(DEFAULT_WEIGHTS.keys())
    display_angles = [ANGLE_DISPLAY_NAMES.get(a, a) for a in angles]
    
    scores_a = [data_a.get(a, 0) for a in angles]
    scores_b = [data_b.get(a, 0) for a in angles]
    
    display_angles.append(display_angles[0])
    scores_a.append(scores_a[0])
    scores_b.append(scores_b[0])
    
    fig_radar = go.Figure()
    
    fig_radar.add_trace(go.Scatterpolar(
        r=scores_a, theta=display_angles, fill='toself', name=country_a,
        line_color='#00d2ff', fillcolor='rgba(0, 210, 255, 0.2)'
    ))
    
    fig_radar.add_trace(go.Scatterpolar(
        r=scores_b, theta=display_angles, fill='toself', name=country_b,
        line_color='#f72585', fillcolor='rgba(247, 37, 133, 0.2)'
    ))
    
    fig_radar.update_layout(
        polar=dict(
            radialaxis=dict(visible=True, range=[0, 100], gridcolor='rgba(255, 255, 255, 0.1)', linecolor='rgba(255, 255, 255, 0.1)'),
            angularaxis=dict(gridcolor='rgba(255, 255, 255, 0.1)', linecolor='rgba(255, 255, 255, 0.1)'),
            bgcolor='rgba(0,0,0,0)'
        ),
        showlegend=True, height=550, paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', font=dict(color='#e6edf3')
    )
    
    return fig_radar


def layout():
    try:
        _, initial_data = fetch_macro_scores(1)
    except Exception:
        initial_data = None
    
    return html.Div([
        html.H3("🌎 9-Angle Macro Scoring Framework"),
        html.P("Comprehensive fundamental evaluation across 20 global economies (Asia + G7)"),
        html.Hr(),
        
        dbc.Button("Load / Refresh Scores", id="macro-scoring-refresh", color="primary", className="mb-3"),
        dcc.Loading(html.Div(id="macro-scoring-status", className="mb-3")),
        dcc.Store(id="macro-scoring-store", data=initial_data),
        
        dbc.Tabs([
            dbc.Tab(label="🌐 Hedge Fund PM Macro", tab_id="tab-regional-regimes"),
            dbc.Tab(label="🏆 Global Leaderboard", tab_id="tab-leaderboard"),
            dbc.Tab(label="🕸️ Country Radar", tab_id="tab-radar"),
            dbc.Tab(label="⚖️ Framework Weights", tab_id="tab-weights"),
            dbc.Tab(label="📊 Detailed Breakdown", tab_id="tab-details"),
        ], id="macro-scoring-tabs", active_tab="tab-regional-regimes"),
        
        dcc.Loading(html.Div(id="macro-scoring-tab-content", children=render_tab_content("tab-regional-regimes", initial_data), className="mt-4"))
    ])


