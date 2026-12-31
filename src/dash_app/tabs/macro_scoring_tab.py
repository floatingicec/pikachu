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
from src.dash_app.components.ag_grid import create_ag_grid
from src.dash_app.components.rates_desk_chrome import render_rates_provenance_bar
from src.data import dao, unified_dao
from src.data.access import DataAccessError
from src.data.access.types import DataStatus
from src.strategies.macro_framework import COUNTRY_INFO, DEFAULT_WEIGHTS, ANGLE_INFO, ANGLE_DISPLAY_NAMES, MacroFramework
from src.strategies.macro_scoring import INFLATION_TARGET_BANDS
from src.dash_app.utils import apply_plotly_theme

APAC_DM = frozenset({"AU", "JP", "KR", "NZ", "SG", "TW"})
APAC_EM = frozenset({"CN", "ID", "IN", "MY", "PH", "TH", "VN"})
APAC_ALL = APAC_DM | APAC_EM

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


def _format_angle_coverage(df_scores: pd.DataFrame) -> pd.Series:
    """Format non-null 9-angle coverage counts per economy (e.g. '5/9 (56%)')."""
    angle_cols = [a for a in DEFAULT_WEIGHTS.keys() if a in df_scores.columns]
    total = max(len(DEFAULT_WEIGHTS), 1)
    if not angle_cols:
        return pd.Series([f"0/{total} (0%)"] * len(df_scores), index=df_scores.index)
    counts = df_scores[angle_cols].apply(pd.to_numeric, errors="coerce").notna().sum(axis=1)
    return counts.apply(lambda n: f"{int(n)}/{total} ({int(round(100.0 * int(n) / total))}%)")


def _render_details_tab(df_scores: pd.DataFrame):
    """Render per-country 9-angle score matrix table with explicit Angle Coverage."""
    view_df = df_scores.copy()
    view_df["Angle Coverage"] = _format_angle_coverage(view_df)
    if "Composite Score" in view_df.columns:
        cols_order = list(view_df.columns)
        cols_order.remove("Angle Coverage")
        idx = cols_order.index("Composite Score") + 1
        cols_order.insert(idx, "Angle Coverage")
        view_df = view_df[cols_order]
    numeric_cols = [c for c in view_df.columns if c not in ["Country", "Date", "Sentiment", "Angle Coverage"]]
    cols = [
        {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}}
        if view_df[i].dtype in ["float64", "float32"] else {"name": i, "id": i}
        for i in view_df.columns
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
        html.P("All individual angle scores (0-100) and angle coverage per country.", className="text-muted"),
        PerspectiveDataTable(
            data=_records_json_safe(view_df),
            columns=cols,
            style_table={"overflowX": "auto"},
            style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
            style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "center"},
            style_data_conditional=cond,
        ),
    ])


def _classify_growth_inflation_quadrant(growth_x: float, cpi: float, x_mid: float, y_mid: float) -> str:
    """Classify an economy into one of 4 growth/inflation quadrants."""
    if growth_x >= x_mid and cpi >= y_mid:
        return "Reflation / Overheating"
    if growth_x >= x_mid and cpi < y_mid:
        return "Goldilocks / Expansion"
    if growth_x < x_mid and cpi >= y_mid:
        return "Stagflation / Sticky CPI"
    return "Disinflation / Slowdown"


def _load_apac_scores_lookup(scores_data=None) -> pd.DataFrame:
    """Return standardized macro scores frame from store data or DB-only DAO fallback."""
    if scores_data:
        return standardize_df_scores(pd.DataFrame(scores_data))
    try:
        res = dao.datasets.load("macro.scores.latest_all", filters={})
        return standardize_df_scores(res.require_usable())
    except Exception:
        return pd.DataFrame()


def _load_apac_growth_inflation_frame(
    scores_data=None,
) -> tuple[pd.DataFrame, DataStatus, str, list[str]]:
    """Build merged APAC + Global growth/inflation matrix from Taylor DAO and macro scores."""
    try:
        t_res = dao.datasets.load("macro.taylor.inputs.latest_all", filters={})
        t_df = t_res.require_usable()
    except Exception as exc:
        return pd.DataFrame(), DataStatus.UNAVAILABLE, "", [f"macro.taylor.inputs.latest_all ({exc})"]
    if t_df is None or t_df.empty or "country_code" not in t_df.columns:
        return pd.DataFrame(), DataStatus.UNAVAILABLE, "", ["macro.taylor.inputs.latest_all"]
    s_df = _load_apac_scores_lookup(scores_data)
    s_map = s_df.set_index("Country") if (not s_df.empty and "Country" in s_df.columns) else pd.DataFrame()
    missing: list[str] = [] if not s_map.empty else ["macro.scores.latest_all"]
    rows = []
    for r in t_df.itertuples(index=False):
        cc = str(getattr(r, "country_code", "") or "").upper()
        cpi = float(pd.to_numeric(getattr(r, "inflation", None), errors="coerce"))
        gap = float(pd.to_numeric(getattr(r, "output_gap", None), errors="coerce"))
        pol = float(pd.to_numeric(getattr(r, "policy_rate", None), errors="coerce"))
        tgt = float(INFLATION_TARGET_BANDS.get(cc, (2.0, 1.5))[0])
        subreg = "DM APAC" if cc in APAC_DM else ("EM Asia" if cc in APAC_EM else "G7 / Other")
        s_row = s_map.loc[cc] if (not s_map.empty and cc in s_map.index) else None
        if isinstance(s_row, pd.DataFrame):
            s_row = s_row.iloc[0]
        rows.append({
            "Country": cc,
            "Name": COUNTRY_INFO.get(cc, {}).get("name", cc),
            "Subregion": subreg,
            "CPI YoY (%)": round(cpi, 2) if math.isfinite(cpi) else None,
            "CB Target (%)": round(tgt, 2),
            "CPI vs Target (pp)": round(cpi - tgt, 2) if math.isfinite(cpi) else None,
            "Output Gap (%)": round(gap, 2) if math.isfinite(gap) else None,
            "Policy Rate (%)": round(pol, 2) if math.isfinite(pol) else None,
            "Real Rate (%)": round(pol - cpi, 2) if (math.isfinite(pol) and math.isfinite(cpi)) else None,
            "Growth Score": round(float(s_row["GROWTH"]), 1) if (s_row is not None and pd.notna(s_row.get("GROWTH"))) else None,
            "Inflation Score": round(float(s_row["CPI"]), 1) if (s_row is not None and pd.notna(s_row.get("CPI"))) else None,
            "Composite Score": round(float(s_row["Composite Score"]), 1) if (s_row is not None and pd.notna(s_row.get("Composite Score"))) else None,
            "As-Of": str(getattr(r, "report_date", ""))[:10],
        })
    out = pd.DataFrame(rows).sort_values("Country").reset_index(drop=True)
    as_of = str(out["As-Of"].dropna().max()) if not out.empty else ""
    status = DataStatus.DEGRADED if missing else DataStatus.VALID
    return out, status, as_of, missing


def _filter_apac_scope(df: pd.DataFrame, scope: str) -> pd.DataFrame:
    """Filter growth/inflation DataFrame by selected regional scope."""
    if df.empty or scope == "GLOBAL":
        return df.copy()
    if scope == "EM_ASIA":
        return df[df["Country"].isin(APAC_EM)].copy()
    if scope == "DM_APAC":
        return df[df["Country"].isin(APAC_DM)].copy()
    return df[df["Country"].isin(APAC_ALL)].copy()


def _build_apac_quadrant_fig(df: pd.DataFrame, x_mode: str = "output_gap") -> go.Figure:
    """Render dark 4-quadrant Growth vs Inflation scatter colored by Real Policy Rate."""
    is_score = x_mode == "growth_score"
    x_col = "Growth Score" if is_score else "Output Gap (%)"
    x_mid = 50.0 if is_score else 0.0
    y_mid = 2.5
    plot_df = df.dropna(subset=[x_col, "CPI YoY (%)"]).copy()
    fig = go.Figure()
    if not plot_df.empty:
        quads = [
            _classify_growth_inflation_quadrant(float(x), float(y), x_mid, y_mid)
            for x, y in zip(plot_df[x_col], plot_df["CPI YoY (%)"])
        ]
        hover = [
            f"<b>{r['Country']} — {r['Name']}</b> ({r['Subregion']})<br>"
            f"{x_col}: {r[x_col]:+.2f}<br>CPI YoY: {r['CPI YoY (%)']:.2f}% (Target {r['CB Target (%)']:.1f}%)<br>"
            f"Policy: {r['Policy Rate (%)']:.2f}% | Real Rate: {r['Real Rate (%)']:+.2f}%<br>Regime: {q}<extra></extra>"
            for (_, r), q in zip(plot_df.iterrows(), quads)
        ]
        fig.add_trace(go.Scatter(
            x=plot_df[x_col], y=plot_df["CPI YoY (%)"], mode="markers+text",
            text=plot_df["Country"], textposition="top center", textfont=dict(color="#f8fafc", size=11),
            marker=dict(
                size=14, color=plot_df["Real Rate (%)"].fillna(0.0), colorscale="RdYlGn",
                showscale=True, colorbar=dict(title="Real Rate %"), line=dict(width=1, color="#0f172a"),
            ),
            hovertext=hover, hoverinfo="text", name="Economies",
        ))
    fig.add_vline(x=x_mid, line_dash="dash", line_color="rgba(148,163,184,0.6)")
    fig.add_hline(y=y_mid, line_dash="dash", line_color="rgba(148,163,184,0.6)")
    for ax, ay, label, col in (
        (0.98, 0.96, "REFLATION / OVERHEATING", "#f97316"),
        (0.98, 0.04, "GOLDILOCKS / EXPANSION", "#22c55e"),
        (0.02, 0.96, "STAGFLATION / STICKY CPI", "#ef4444"),
        (0.02, 0.04, "DISINFLATION / SLOWDOWN", "#38bdf8"),
    ):
        fig.add_annotation(
            x=ax, y=ay, xref="paper", yref="paper", text=label, showarrow=False,
            xanchor="right" if ax > 0.5 else "left", font=dict(size=10, color=col),
        )
    fig.update_layout(
        title=f"Growth vs. Inflation Quadrant ({x_col} vs. CPI YoY %)",
        xaxis_title=x_col, yaxis_title="CPI Inflation YoY (%)", height=440,
        template="plotly_dark", margin=dict(l=45, r=20, t=50, b=45),
    )
    apply_plotly_theme(fig)
    return fig


def _build_apac_cpi_real_rate_fig(df: pd.DataFrame) -> go.Figure:
    """Render grouped CPI vs Real Policy Rate bars with CB Target diamond markers."""
    plot_df = df.dropna(subset=["CPI YoY (%)"]).sort_values("CPI YoY (%)", ascending=False).copy()
    fig = go.Figure()
    if not plot_df.empty:
        fig.add_trace(go.Bar(
            x=plot_df["Country"], y=plot_df["CPI YoY (%)"], name="CPI YoY (%)", marker_color="#f97316",
        ))
        fig.add_trace(go.Bar(
            x=plot_df["Country"], y=plot_df["Real Rate (%)"], name="Real Policy Rate (%)", marker_color="#38bdf8",
        ))
        fig.add_trace(go.Scatter(
            x=plot_df["Country"], y=plot_df["CB Target (%)"], mode="markers",
            name="CB Target (%)", marker=dict(symbol="diamond", size=10, color="#facc15"),
        ))
    apply_plotly_theme(fig)
    fig.update_layout(
        title=dict(text="CPI YoY vs. CB Target & Real Policy Rate (%)", x=0.01, y=0.97, yanchor="top"),
        barmode="group",
        xaxis_title="Economy", yaxis_title="% p.a.", height=440,
        template="plotly_dark", legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0.0),
        margin=dict(l=45, r=20, t=88, b=45),
    )
    return fig


def _build_apac_kpi_row(df: pd.DataFrame) -> dbc.Row:
    """Build 4 concise KPI cards summarizing extreme CPI, growth, and real rate readings."""
    def _card(title: str, frame: pd.DataFrame, col: str, ascending: bool, color: str):
        sub = frame.dropna(subset=[col])
        if sub.empty:
            val_txt, sub_txt = "N/A", "--"
        else:
            row = sub.sort_values(col, ascending=ascending).iloc[0]
            val_txt = f"{row['Country']} {float(row[col]):+.2f}%" if col != "CPI YoY (%)" else f"{row['Country']} {float(row[col]):.2f}%"
            sub_txt = str(row["Name"])
        return dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(title, className="text-muted d-block"),
            html.H5(val_txt, className=f"fw-bold mb-0 text-{color}"),
            html.Small(sub_txt, className="text-muted"),
        ]), className="bg-dark border-secondary h-100"), md=3)
    return dbc.Row([
        _card("Highest CPI Inflation", df, "CPI YoY (%)", False, "danger"),
        _card("Lowest CPI / Disinflation", df, "CPI YoY (%)", True, "info"),
        _card("Strongest Growth (Output Gap)", df, "Output Gap (%)", False, "success"),
        _card("Highest Real Policy Rate", df, "Real Rate (%)", False, "warning"),
    ], className="g-2 mb-3")


def _render_apac_growth_inflation_output(scope: str, x_mode: str, scores_data=None):
    """Render full APAC Growth & Inflation quadrant dashboard view."""
    full_df, status, as_of, missing = _load_apac_growth_inflation_frame(scores_data)
    prov_bar = render_rates_provenance_bar(
        status=status, as_of_date=as_of or None,
        source="Unified DAO (macro.taylor.inputs.latest_all + macro.scores.latest_all)",
        snapshot_id=f"APAC-GI-{scope}", missing_feeds=missing or None,
    )
    if status == DataStatus.UNAVAILABLE or full_df.empty:
        return html.Div([
            prov_bar,
            dbc.Alert("DataStatus.UNAVAILABLE: Taylor macro inputs unavailable in Unified DAO.", color="warning"),
        ])
    disp_df = _filter_apac_scope(full_df, scope or "APAC")
    if disp_df.empty:
        return html.Div([prov_bar, dbc.Alert("No economies match the selected region filter.", color="info")])
    grid = create_ag_grid(
        disp_df, id="apac-gi-grid", title=f"Growth & Inflation Matrix ({len(disp_df)} economies)",
        height=410, page_size=20, floating_filter=True, quick_filter=True,
        csv_filename="apac_growth_inflation.csv",
    )
    return html.Div([
        prov_bar,
        _build_apac_kpi_row(disp_df),
        dbc.Row([
            dbc.Col(dcc.Graph(id="apac-gi-quadrant-fig", figure=_build_apac_quadrant_fig(disp_df, x_mode or "output_gap")), lg=6),
            dbc.Col(dcc.Graph(id="apac-gi-cpi-fig", figure=_build_apac_cpi_real_rate_fig(disp_df)), lg=6),
        ], className="g-3 mb-3"),
        grid,
    ])


def _render_apac_growth_inflation_tab(scores_data=None):
    """Build controls shell and initial live content for the APAC Growth & Inflation tab."""
    controls = dbc.Row([
        dbc.Col([
            html.Label("Region Scope", className="small text-muted"),
            dcc.Dropdown(
                id="apac-gi-scope",
                options=[
                    {"label": "APAC All (13)", "value": "APAC"},
                    {"label": "EM Asia (7)", "value": "EM_ASIA"},
                    {"label": "DM APAC (6)", "value": "DM_APAC"},
                    {"label": "Global (19+)", "value": "GLOBAL"},
                ],
                value="APAC", clearable=False, className="text-dark",
            ),
        ], md=4),
        dbc.Col([
            html.Label("Growth Axis (X)", className="small text-muted"),
            dbc.RadioItems(
                id="apac-gi-xmode",
                options=[
                    {"label": "Output Gap (%)", "value": "output_gap"},
                    {"label": "Macro Growth Score (0–100)", "value": "growth_score"},
                ],
                value="output_gap", inline=True, className="mt-1",
            ),
        ], md=5),
    ], className="g-2 mb-3")
    return html.Div([
        html.H4("APAC Growth vs. Inflation Quadrant"),
        html.P("Live CPI inflation vs. central bank target bands, output gap / growth scores, and real policy rates.", className="text-muted small mb-3"),
        controls,
        dcc.Loading(html.Div(
            id="apac-gi-output",
            children=_render_apac_growth_inflation_output("APAC", "output_gap", scores_data),
        )),
    ])


@app.callback(
    Output("apac-gi-output", "children"),
    [Input("apac-gi-scope", "value"), Input("apac-gi-xmode", "value")],
    [State("macro-scoring-store", "data")],
    prevent_initial_call=True,
)
def update_apac_growth_inflation(scope, x_mode, data):
    """Refresh APAC Growth & Inflation quadrant when scope or X-axis toggles change."""
    return _render_apac_growth_inflation_output(scope or "APAC", x_mode or "output_gap", data)


@app.callback(
    Output("macro-scoring-tab-content", "children"),
    [Input("macro-scoring-tabs", "active_tab"), Input("macro-scoring-store", "data")]
)
def render_tab_content(active_tab, data):
    if active_tab == "tab-regional-regimes":
        return _render_regional_regimes_tab()
    if active_tab == "tab-weights":
        return _render_weights_tab()
    if active_tab == "tab-apac-growth-inflation":
        return _render_apac_growth_inflation_tab(data)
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
        return go.Figure(), dbc.Alert("DataStatus.UNAVAILABLE: No macro scores available for leaderboard.", color="warning")
    selected_regions = selected_regions or ["G7", "Asia", "EM", "Unknown"]
    df_scores = pd.DataFrame(data)
    if df_scores.empty or not {"Country", "Composite Score"}.issubset(df_scores.columns):
        return go.Figure(), dbc.Alert("DataStatus.UNAVAILABLE: Macro score columns missing.", color="warning")
    df_scores["Region"] = df_scores["Country"].apply(lambda x: COUNTRY_INFO.get(x, {}).get("region", "Unknown"))
    disp_df = df_scores[df_scores["Region"].isin(selected_regions)].sort_values("Composite Score", ascending=False).reset_index(drop=True)
    disp_df["Angle Coverage"] = _format_angle_coverage(disp_df)
    color_map = {"Asia": "#4361ee", "G7": "#f72585"}
    fig = go.Figure()
    if not disp_df.empty:
        fig.add_trace(go.Bar(
            x=disp_df["Country"], y=disp_df["Composite Score"],
            marker_color=[color_map.get(r, "#00d2ff") for r in disp_df["Region"]],
            text=disp_df["Composite Score"].round(1), textposition="auto",
            customdata=disp_df["Angle Coverage"],
            hovertemplate="<b>%{x}</b><br>Score: %{y:.1f}<br>Coverage: %{customdata}<extra></extra>",
        ))
    as_of_str = str(disp_df["Date"].dropna().astype(str).max())[:10] if ("Date" in disp_df.columns and not disp_df["Date"].dropna().empty) else ""
    fig.update_layout(
        title=f"Composite Macro Score by Country (As-Of {as_of_str})" if as_of_str else "Composite Macro Score by Country",
        yaxis_title="Composite Score (0-100)", height=450, xaxis={"categoryorder": "total descending"},
        template="plotly_dark", plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
    )
    cols_to_show = [c for c in ("Country", "Date", "Composite Score", "Angle Coverage", "Sentiment") if c in disp_df.columns]
    table_df = disp_df[cols_to_show].copy()
    if "Date" in table_df.columns:
        table_df["Date"] = table_df["Date"].astype(str).str.slice(0, 10)
        table_df = table_df.rename(columns={"Date": "As-Of"})
    table = PerspectiveDataTable(
        data=_records_json_safe(table_df), columns=[{"name": i, "id": i} for i in table_df.columns],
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
            dbc.Tab(label="🌏 APAC Growth & Inflation", tab_id="tab-apac-growth-inflation"),
            dbc.Tab(label="🏆 Global Leaderboard", tab_id="tab-leaderboard"),
            dbc.Tab(label="🕸️ Country Radar", tab_id="tab-radar"),
            dbc.Tab(label="⚖️ Framework Weights", tab_id="tab-weights"),
            dbc.Tab(label="📊 Detailed Breakdown", tab_id="tab-details"),
        ], id="macro-scoring-tabs", active_tab="tab-regional-regimes"),

        dcc.Loading(html.Div(id="macro-scoring-tab-content", className="mt-4"))
    ])


