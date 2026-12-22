import math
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


def _records_json_safe(df: pd.DataFrame) -> list[dict]:
    """Convert DataFrame rows to strict JSON-safe dicts (NaN/Inf -> None, never 0)."""
    if df is None or df.empty:
        return []
    cols = list(df.columns)
    records: list[dict] = []
    for row in df.itertuples(index=False, name=None):
        rec: dict = {}
        for c, v in zip(cols, row):
            if v is None:
                rec[c] = None
            elif isinstance(v, float):
                rec[c] = v if math.isfinite(v) else None
            elif isinstance(v, (pd.Timestamp,)):
                rec[c] = None if pd.isna(v) else v.isoformat()
            else:
                try:
                    rec[c] = None if pd.isna(v) else (v.item() if hasattr(v, "item") else v)
                except (TypeError, ValueError):
                    rec[c] = v
            if isinstance(rec[c], float) and not math.isfinite(rec[c]):
                rec[c] = None
        records.append(rec)
    return records


def _extract_dao_warning(dao_result, err: Exception | None) -> str:
    """Format availability warning text from a DAO DataResult or exception."""
    warnings = getattr(dao_result, "warnings", None) or ()
    msgs = [getattr(w, "message", str(w)) for w in warnings if getattr(w, "message", str(w))]
    if msgs:
        return "; ".join(msgs)
    if err is not None and str(err):
        return str(err)
    return "No usable pre-computed macro scores are available from the unified DAO."


@app.callback(
    [Output("macro-scoring-status", "children"), Output("macro-scoring-store", "data")],
    [Input("macro-scoring-refresh", "n_clicks")],
    prevent_initial_call=False
)
def fetch_macro_scores(n_clicks):
    dao_result = None
    dao_err = None
    try:
        dao_result = dao.datasets.load("macro.scores.latest_all", filters={})
        df_scores = standardize_df_scores(dao_result.require_usable())
    except Exception as exc:
        dao_err = exc
        df_scores = None

    if df_scores is None or df_scores.empty:
        detail = _extract_dao_warning(dao_result, dao_err)
        return (
            dbc.Alert(f"DataStatus.UNAVAILABLE: {detail}", color="warning"),
            None,
        )
    return (
        dbc.Alert("Scores loaded successfully.", color="success", duration=3000),
        _records_json_safe(df_scores),
    )


_REGIONAL_REGIMES_MEMO = {"data": None, "timestamp": 0.0}


def _unavailable_region(region: str, reason: str = "") -> dict:
    """Return a structured fail-closed region status dictionary."""
    return {
        "region": region,
        "regime_label": "Data Unavailable",
        "status": "UNAVAILABLE",
        "pc1_score": None,
        "explained_variance": None,
        "conviction": None,
        "has_sufficient_data": False,
        "warning": reason or f"Live regime data unavailable for {region}.",
    }


def _safe_region_regime(detector, region: str) -> dict:
    """Invoke detector.compute_region_regime failing closed on errors or empty data."""
    try:
        res = detector.compute_region_regime(region)
    except Exception as exc:
        return _unavailable_region(region, str(exc))
    if not isinstance(res, dict):
        return _unavailable_region(region)
    label = str(res.get("regime_label", ""))
    if not res.get("has_sufficient_data", True) or "Insufficient" in label or "Unavailable" in label:
        out = dict(res)
        out["status"] = "UNAVAILABLE"
        return out
    return res


def _safe_detector_frame(fn) -> pd.DataFrame:
    """Invoke a detector method returning a dict/DataFrame and fail closed to empty."""
    try:
        raw = fn()
        frame = raw.get("df", pd.DataFrame()) if isinstance(raw, dict) else raw
        return frame if isinstance(frame, pd.DataFrame) else pd.DataFrame()
    except Exception:
        return pd.DataFrame()


def _get_cached_regional_regimes():
    import time
    now = time.time()
    if _REGIONAL_REGIMES_MEMO["data"] is not None and (now - _REGIONAL_REGIMES_MEMO["timestamp"]) < 600:
        return _REGIONAL_REGIMES_MEMO["data"]

    from src.risk.regional_regime_detector import RegionalRegimeDetector
    detector = RegionalRegimeDetector()
    if hasattr(detector, "prefetch_all"):
        try:
            detector.prefetch_all()
        except Exception:
            pass
    usa = _safe_region_regime(detector, "USA")
    chn = _safe_region_regime(detector, "China")
    kor = _safe_region_regime(detector, "Korea")
    rot_df = _safe_detector_frame(detector.compute_etf_rotations)
    style_df = _safe_detector_frame(detector.compute_style_shifts)
    try:
        raw_ideas = detector.generate_pm_trade_ideas()
        ideas = list(raw_ideas) if raw_ideas else []
    except Exception:
        ideas = []

    res = (usa, chn, kor, rot_df, style_df, ideas)
    if any(r.get("status") != "UNAVAILABLE" for r in (usa, chn, kor)):
        _REGIONAL_REGIMES_MEMO["data"] = res
        _REGIONAL_REGIMES_MEMO["timestamp"] = now
    return res


def _make_regime_card(reg: dict):
    """Render a regional regime summary card safely handling unavailable states."""
    label = str(reg.get("regime_label") or "Data Unavailable")
    is_unavail = (
        reg.get("status") == "UNAVAILABLE"
        or "Unavailable" in label
        or "Insufficient" in label
    )
    if is_unavail:
        badge_color = "secondary"
    elif "Risk-On" in label:
        badge_color = "success"
    elif "Neutral" in label:
        badge_color = "warning"
    else:
        badge_color = "danger"
    pc1 = "N/A" if reg.get("pc1_score") is None else f"{reg['pc1_score']}"
    evar = "N/A" if reg.get("explained_variance") is None else f"{reg['explained_variance']}%"
    conv = "N/A" if reg.get("conviction") is None else f"{reg['conviction']}%"
    return dbc.Card([
        dbc.CardHeader(html.H5(f"{reg.get('region', 'Unknown')} Market Regime", className="mb-0")),
        dbc.CardBody([
            dbc.Badge(label, color=badge_color, className="p-2 mb-2 fs-6"),
            html.P(f"PC1 Score: {pc1}", className="mb-1 text-muted"),
            html.P(f"Explained Var: {evar}", className="mb-1 text-muted"),
            html.P(f"Conviction: {conv}", className="mb-0 font-weight-bold"),
        ]),
    ], className="shadow-sm border-secondary")


def _make_idea_cards(ideas: list) -> list:
    """Render PM trade idea cards or an unavailability alert when empty."""
    if not ideas:
        return [dbc.Alert("DataStatus.UNAVAILABLE: No live PM trade ideas available.", color="warning")]
    cards = []
    for item in ideas:
        p_color = "danger" if item.get("Priority") == "High" else "warning"
        cards.append(dbc.Card([
            dbc.CardHeader([
                dbc.Badge(item.get("Priority", "Medium"), color=p_color, className="float-end"),
                html.B(f"[{item.get('Idea ID', '')}] {item.get('Theme', '')}"),
            ]),
            dbc.CardBody([
                html.P(f"Target: {item.get('Target Asset', '')} ({item.get('Direction', '')})", className="font-weight-bold mb-1"),
                html.P(f"Expression: {item.get('Expression', '')}", className="text-info mb-2"),
                html.P(f"Rationale: {item.get('Rationale', '')}", className="small text-muted mb-2"),
                html.P(f"Risk Management: {item.get('Risk Review', '')}", className="small text-warning mb-0"),
            ]),
        ], className="mb-3 border-primary"))
    return cards


def _build_numeric_table(df: pd.DataFrame, highlight_col: str, empty_msg: str):
    """Build a PerspectiveDataTable with signed return coloring, or an alert if empty."""
    if df is None or df.empty:
        return dbc.Alert(f"DataStatus.UNAVAILABLE: {empty_msg}", color="warning")
    cols = [
        {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}}
        if df[i].dtype in ["float64", "float32"] else {"name": i, "id": i}
        for i in df.columns
    ]
    return PerspectiveDataTable(
        data=_records_json_safe(df),
        columns=cols,
        style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
        style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "center"},
        style_data_conditional=[
            {"if": {"filter_query": f"{{{highlight_col}}} > 0", "column_id": highlight_col}, "color": "#00c853"},
            {"if": {"filter_query": f"{{{highlight_col}}} < 0", "column_id": highlight_col}, "color": "#ff5252"},
        ],
    )


def _render_regional_regimes_tab():
    """Render the regional regimes, ETF rotation, style shift, and trade idea subtab."""
    usa, chn, kor, rot_df, style_df, ideas = _get_cached_regional_regimes()
    rot_panel = _build_numeric_table(rot_df, "1M Return (%)", "ETF sector rotation data unavailable.")
    style_panel = _build_numeric_table(style_df, "Spread 1M (%)", "Market style factor shift data unavailable.")
    return html.Div([
        html.H4("Hedge Fund PM Macro Dashboard: USA, China & Korea"),
        html.P("Country-specific risk regimes, ETF sector rotation trends, factor style shifts, and AI-assisted trade ideas.", className="text-muted"),
        html.Hr(),
        dbc.Row([
            dbc.Col(_make_regime_card(usa), md=4),
            dbc.Col(_make_regime_card(chn), md=4),
            dbc.Col(_make_regime_card(kor), md=4),
        ], className="mb-4"),
        dbc.Row([
            dbc.Col([html.H5("📊 ETF Sector Rotation Momentum"), rot_panel], md=6),
            dbc.Col([html.H5("🔀 Market Style Factor Shifts"), style_panel], md=6),
        ], className="mb-4"),
        html.H5("💡 Actionable PM Trade Ideas Generator"),
        html.Div(_make_idea_cards(ideas)),
    ])


def _render_weights_tab():
    """Render the static framework weights and angle definitions subtab."""
    cols = [
        {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}}
        if w_df[i].dtype in ["float64", "float32"] else {"name": i, "id": i}
        for i in w_df.columns
    ]
    return html.Div([
        html.H4("Scoring Framework Configuration"),
        html.P("How the 9 angles are weighted into the final Composite Score.", className="text-muted"),
        dbc.Row([
            dbc.Col([
                PerspectiveDataTable(
                    data=w_df.to_dict("records"),
                    columns=cols,
                    style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
                    style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left"},
                )
            ], md=6),
            dbc.Col([dcc.Graph(figure=fig_pie)], md=6),
        ]),
        html.Hr(),
        html.H4("Angle Definitions"),
        html.Div(angle_defs),
    ])


def _render_details_tab(df_scores: pd.DataFrame):
    """Render per-country 9-angle score matrix table."""
    numeric_cols = [c for c in df_scores.columns if c not in ["Country", "Date", "Sentiment"]]
    cols = [
        {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}}
        if df_scores[i].dtype in ["float64", "float32"] else {"name": i, "id": i}
        for i in df_scores.columns
    ]
    cond = [
        {"if": {"filter_query": f"{{{col}}} >= 50", "column_id": col}, "backgroundColor": "rgba(0, 255, 0, 0.2)"}
        for col in numeric_cols
    ] + [
        {"if": {"filter_query": f"{{{col}}} < 50", "column_id": col}, "backgroundColor": "rgba(255, 0, 0, 0.2)"}
        for col in numeric_cols
    ]
    return html.Div([
        html.H4("Detailed Angle Scores"),
        html.P("All individual angle scores (0-100) per country.", className="text-muted"),
        PerspectiveDataTable(
            data=_records_json_safe(df_scores),
            columns=cols,
            style_table={"overflowX": "auto"},
            style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
            style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "center"},
            style_data_conditional=cond,
        ),
    ])


@app.callback(
    Output("macro-scoring-tab-content", "children"),
    [Input("macro-scoring-tabs", "active_tab"), Input("macro-scoring-store", "data")]
)
def render_tab_content(active_tab, data):
    if active_tab == "tab-regional-regimes":
        return _render_regional_regimes_tab()
    if active_tab == "tab-weights":
        return _render_weights_tab()
    if not data:
        return dbc.Alert(
            "DataStatus.UNAVAILABLE: Macro scoring data is unavailable. "
            "No fallback scores were substituted.",
            color="warning",
        )

    df_scores = pd.DataFrame(data)
    if df_scores.empty:
        return dbc.Alert(
            "DataStatus.UNAVAILABLE: Macro scoring table is empty.",
            color="warning",
        )
    if active_tab == "tab-leaderboard":
        regions = sorted({info.get("region", "Unknown") for info in COUNTRY_INFO.values()})
        return html.Div([
            html.H4("Global Macro Leaderboard"),
            html.P("Countries ranked by composite macro score (0-100, higher is stronger fundamentals)", className="text-muted"),
            dcc.Dropdown(
                id="macro-scoring-region-filter",
                options=[{"label": r, "value": r} for r in regions],
                value=regions,
                multi=True,
                className="mb-4 text-dark",
            ),
            dcc.Graph(id="macro-scoring-leaderboard-chart"),
            html.H5("Leaderboard Data", className="mt-4"),
            html.Div(id="macro-scoring-leaderboard-table"),
        ])
    if active_tab == "tab-radar":
        all_countries = df_scores["Country"].tolist()
        return html.Div([
            html.H4("Country Radar Comparison"),
            html.P("Compare the 9 fundamental angles between two countries.", className="text-muted"),
            dbc.Row([
                dbc.Col([html.Label("Country A"), dcc.Dropdown(id="radar-country-a", options=[{"label": c, "value": c} for c in all_countries], value=all_countries[0] if all_countries else None, className="text-dark")], md=6),
                dbc.Col([html.Label("Country B"), dcc.Dropdown(id="radar-country-b", options=[{"label": c, "value": c} for c in all_countries], value=all_countries[1] if len(all_countries) > 1 else None, className="text-dark")], md=6),
            ], className="mb-4"),
            dcc.Graph(id="macro-scoring-radar-chart"),
        ])
    if active_tab == "tab-details":
        return _render_details_tab(df_scores)
    return html.Div()


@app.callback(
    [Output("macro-scoring-leaderboard-chart", "figure"), Output("macro-scoring-leaderboard-table", "children")],
    [Input("macro-scoring-region-filter", "value")],
    [State("macro-scoring-store", "data")],
    prevent_initial_call=False
)
def update_leaderboard(selected_regions, data):
    if not data:
        empty_alert = dbc.Alert(
            "DataStatus.UNAVAILABLE: No macro scores available for leaderboard.",
            color="warning",
        )
        return go.Figure(), empty_alert
    if not selected_regions:
        selected_regions = ["G7", "Asia", "EM", "Unknown"]

    df_scores = pd.DataFrame(data)
    if df_scores.empty or "Country" not in df_scores.columns or "Composite Score" not in df_scores.columns:
        return go.Figure(), dbc.Alert("DataStatus.UNAVAILABLE: Macro score columns missing.", color="warning")

    df_scores["Region"] = df_scores["Country"].apply(lambda x: COUNTRY_INFO.get(x, {}).get("region", "Unknown"))
    disp_df = df_scores[df_scores["Region"].isin(selected_regions)]
    disp_df = disp_df.sort_values("Composite Score", ascending=False).reset_index(drop=True)

    fig = go.Figure()
    color_map = {"Asia": "#4361ee", "G7": "#f72585"}
    colors = [color_map.get(r, "#00d2ff") for r in disp_df["Region"]]
    if not disp_df.empty:
        fig.add_trace(go.Bar(
            x=disp_df["Country"],
            y=disp_df["Composite Score"],
            marker_color=colors,
            text=disp_df["Composite Score"].round(1),
            textposition="auto",
        ))
    as_of_str = ""
    if "Date" in disp_df.columns:
        valid_dates = disp_df["Date"].dropna().astype(str)
        if not valid_dates.empty:
            as_of_str = str(valid_dates.max())[:10]
    chart_title = (
        f"Composite Macro Score by Country (As-Of {as_of_str})"
        if as_of_str
        else "Composite Macro Score by Country"
    )
    fig.update_layout(
        title=chart_title,
        yaxis_title="Composite Score (0-100)",
        height=450,
        xaxis={"categoryorder": "total descending"},
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )
    cols_to_show = [c for c in ("Country", "Date", "Composite Score", "Sentiment") if c in disp_df.columns]
    table_df = disp_df[cols_to_show].copy()
    if "Date" in table_df.columns:
        table_df["Date"] = table_df["Date"].astype(str).str.slice(0, 10)
        table_df = table_df.rename(columns={"Date": "As-Of"})
    table = PerspectiveDataTable(
        data=_records_json_safe(table_df),
        columns=[{"name": i, "id": i} for i in table_df.columns],
        style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
        style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left"},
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
    
    def _clean_score(row_s, key):
        val = row_s.get(key)
        try:
            fval = float(val)
            return fval if math.isfinite(fval) else None
        except (TypeError, ValueError):
            return None

    scores_a = [_clean_score(data_a, a) for a in angles]
    scores_b = [_clean_score(data_b, a) for a in angles]
    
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
    return html.Div([
        html.H3("🌎 9-Angle Macro Scoring Framework"),
        html.P("Comprehensive fundamental evaluation across 19 global economies (Asia + G7)"),
        html.Hr(),

        dbc.Button("Load / Refresh Scores", id="macro-scoring-refresh", color="primary", className="mb-3"),
        dcc.Loading(html.Div(id="macro-scoring-status", className="mb-3")),
        dcc.Store(id="macro-scoring-store", data=None),

        dbc.Tabs([
            dbc.Tab(label="🌐 Hedge Fund PM Macro", tab_id="tab-regional-regimes"),
            dbc.Tab(label="🏆 Global Leaderboard", tab_id="tab-leaderboard"),
            dbc.Tab(label="🕸️ Country Radar", tab_id="tab-radar"),
            dbc.Tab(label="⚖️ Framework Weights", tab_id="tab-weights"),
            dbc.Tab(label="📊 Detailed Breakdown", tab_id="tab-details"),
        ], id="macro-scoring-tabs", active_tab="tab-regional-regimes"),

        dcc.Loading(html.Div(id="macro-scoring-tab-content", className="mt-4"))
    ])


