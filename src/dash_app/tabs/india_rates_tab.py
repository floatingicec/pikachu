from src.pricing.rates.inr_liquidity_engine import INRLiquidityEngine
"""India Rates & Interbank Liquidity Dashboard Tab.

RBI policy corridor, money market fixings, net LAF liquidity,
and NDOIS derivatives transmission analytics.
"""

from typing import Any, Dict, List, Optional
import dash_bootstrap_components as dbc
from dash import dash_table, dcc, html
from src.dash_app.components.perspective_grid import PerspectiveDataTable
import pandas as pd
import plotly.graph_objects as go

from src.pricing.rates.interbank_liquidity_engine import InterbankLiquidityEngine


def _build_kpi_cards(ind: Dict[str, Any]) -> dbc.Row:
    """Build the top 4 KPI cards for India rates liquidity."""
    wacr_val = f"{ind['wacr_current']:.3f}%" if ind.get("wacr_current") is not None else "N/A"
    wacr_spread = (
        f"{ind['wacr_spread_to_repo_bps']:+.1f} bps vs. Repo ({ind['repo_rate']}%)"
        if ind.get("wacr_spread_to_repo_bps") is not None and ind.get("repo_rate") is not None
        else "N/A vs. Repo"
    )

    treps_val = f"{ind['treps_current']:.3f}%" if ind.get("treps_current") is not None else "N/A"
    treps_spread = (
        f"TREPS - WACR Spread: {ind['treps_wacr_spread_bps']:+.1f} bps (Collateral Premium)"
        if ind.get("treps_wacr_spread_bps") is not None
        else "Collateral Premium: N/A"
    )

    net_liq_val = (
        f"{ind['net_liquidity_lakh_cr']:+.2f} L Cr"
        if ind.get("net_liquidity_lakh_cr") is not None
        else "N/A"
    )
    regime = ind.get("regime", "UNKNOWN")
    regime_color = ind.get("regime_color", "secondary")

    mibor_val = f"{ind['mibor_current']:.3f}%" if ind.get("mibor_current") is not None else "N/A"

    return dbc.Row(
        className="g-3 mb-3",
        children=[
            dbc.Col(
                dbc.Card(
                    className="p-3 border-0 shadow-sm text-center",
                    children=[
                        html.Small("WACR (Operating Target)", className="text-muted d-block"),
                        html.H3(wacr_val, className="fw-bold my-1 text-primary"),
                        html.Small(wacr_spread, className="text-muted"),
                    ],
                ),
                width=12,
                md=3,
            ),
            dbc.Col(
                dbc.Card(
                    className="p-3 border-0 shadow-sm text-center",
                    children=[
                        html.Small("TREPS (Triparty Repo)", className="text-muted d-block"),
                        html.H3(treps_val, className="fw-bold my-1 text-success"),
                        html.Small(treps_spread, className="text-muted"),
                    ],
                ),
                width=12,
                md=3,
            ),
            dbc.Col(
                dbc.Card(
                    className="p-3 border-0 shadow-sm text-center",
                    children=[
                        html.Small("RBI Net System Liquidity", className="text-muted d-block"),
                        html.H3(net_liq_val, className=f"fw-bold my-1 text-{regime_color}"),
                        dbc.Badge(regime, color=regime_color, className="px-2 py-1"),
                    ],
                ),
                width=12,
                md=3,
            ),
            dbc.Col(
                dbc.Card(
                    className="p-3 border-0 shadow-sm text-center",
                    children=[
                        html.Small("Overnight MIBOR (FBIL)", className="text-muted d-block"),
                        html.H3(mibor_val, className="fw-bold my-1 text-dark"),
                        html.Small("CCIL NDS-CALL Traded Benchmark", className="text-muted"),
                    ],
                ),
                width=12,
                md=3,
            ),
        ],
    )


def _build_corridor_figure(df_inr: pd.DataFrame) -> go.Figure:
    """Build RBI Monetary Policy Corridor & Fixings line chart."""
    fig = go.Figure()
    if not df_inr.empty and "date" in df_inr.columns:
        if "msf_ceiling" in df_inr.columns:
            fig.add_trace(
                go.Scatter(
                    x=df_inr["date"],
                    y=df_inr["msf_ceiling"],
                    mode="lines",
                    name="MSF Ceiling",
                    line=dict(color="#dc3545", dash="dash", width=1.5),
                )
            )
        if "sdf_floor" in df_inr.columns:
            fig.add_trace(
                go.Scatter(
                    x=df_inr["date"],
                    y=df_inr["sdf_floor"],
                    mode="lines",
                    name="SDF Floor",
                    line=dict(color="#198754", dash="dash", width=1.5),
                    fill="tonexty",
                    fillcolor="rgba(13, 110, 253, 0.05)",
                )
            )
        if "repo_rate" in df_inr.columns:
            fig.add_trace(
                go.Scatter(
                    x=df_inr["date"],
                    y=df_inr["repo_rate"],
                    mode="lines",
                    name="RBI Policy Repo",
                    line=dict(color="#ffc107", dash="dot", width=2),
                )
            )
        if "wacr" in df_inr.columns:
            fig.add_trace(
                go.Scatter(
                    x=df_inr["date"],
                    y=df_inr["wacr"],
                    mode="lines+markers",
                    name="WACR (Call Money)",
                    line=dict(color="#0d6efd", width=2.5),
                    marker=dict(size=4),
                )
            )
        if "treps" in df_inr.columns:
            fig.add_trace(
                go.Scatter(
                    x=df_inr["date"],
                    y=df_inr["treps"],
                    mode="lines",
                    name="TREPS (Secured Repo)",
                    line=dict(color="#20c997", width=1.8),
                )
            )

    fig.update_layout(
        title="RBI LAF Policy Corridor vs. Market Cash Fixings (WACR, TREPS)",
        template="plotly_white",
        height=380,
        margin=dict(l=40, r=20, t=50, b=40),
        legend=dict(orientation="h", y=1.12, x=0),
        yaxis_title="Rate (% p.a.)",
        xaxis_title="Date",
    )
    return fig


def _build_liquidity_figure(df_inr: pd.DataFrame) -> go.Figure:
    """Build Net System Liquidity bar chart."""
    fig = go.Figure()
    if not df_inr.empty and "date" in df_inr.columns and "net_liquidity_lakh_cr" in df_inr.columns:
        colors = ["#dc3545" if (v or 0) < 0 else "#198754" for v in df_inr["net_liquidity_lakh_cr"]]
        fig.add_trace(
            go.Bar(
                x=df_inr["date"],
                y=df_inr["net_liquidity_lakh_cr"],
                name="Net Liquidity Injected (+) / Absorbed (-)",
                marker_color=colors,
            )
        )
    fig.update_layout(
        title="RBI Net System Liquidity Position (₹ Lakh Crore)",
        template="plotly_white",
        height=380,
        margin=dict(l=40, r=20, t=50, b=40),
        yaxis_title="₹ Lakh Crore (+Deficit/-Surplus)",
        xaxis_title="Date",
    )
    return fig


def _build_curve_figure(curve_data: List[Dict[str, Any]]) -> go.Figure:
    """Build INR OIS curve figure."""
    fig = go.Figure()
    if curve_data:
        df_curve = pd.DataFrame(curve_data)
        fig.add_trace(
            go.Scatter(
                x=df_curve["tenor"],
                y=df_curve["rate_pct"],
                mode="lines+markers",
                name="INR MIBOR OIS / NDOIS Curve",
                line=dict(color="#6f42c1", width=2.5),
                marker=dict(size=7),
            )
        )
    fig.update_layout(
        title="INR MIBOR OIS Term Structure (1M - 10Y)",
        template="plotly_white",
        height=380,
        margin=dict(l=40, r=20, t=50, b=40),
        yaxis_title="Rate (% p.a.)",
        xaxis_title="Tenor",
    )
    return fig


def _build_imm_table(ind: Dict[str, Any]) -> dbc.Card:
    """Build IMM 1s2s Forward Mispricing Table."""
    opps = ind.get("imm_opportunities", [])
    opp_cols = [
        {"name": "Contract Tenor", "id": "contract"},
        {"name": "Actual 1s2s (bps)", "id": "actual_1s2s_bps"},
        {"name": "Model Fair Value (bps)", "id": "model_1s2s_bps"},
        {"name": "Liquidity Mispricing (bps)", "id": "mispricing_bps"},
        {"name": "Tactical RV Signal", "id": "signal"},
    ]
    model_fv_str = (
        f"{ind['model_1s2s_fair_value_bps']} bps"
        if ind.get("model_1s2s_fair_value_bps") is not None
        else "N/A"
    )
    yield_5y_str = (
        f"{ind['inr_5y_yield']:.3f}%"
        if ind.get("inr_5y_yield") is not None
        else "N/A"
    )

    return dbc.Card(
        className="p-3 border-0 shadow-sm mb-3",
        children=[
            html.Div(
                className="d-flex justify-content-between align-items-center mb-2",
                children=[
                    html.H6(
                        "🎯 INR NDOIS 1s2s Forward Spread Mispricing vs. 5Y Yield",
                        className="fw-bold mb-0",
                    ),
                    html.Small(
                        f"Model Specification: 1s2s = 15.6 * INR_5Y ({yield_5y_str}) - 129.27 = {model_fv_str}",
                        className="text-muted",
                    ),
                ],
            ),
            PerspectiveDataTable(
                columns=opp_cols,
                data=opps,
                style_as_list_view=True,
                style_header={"backgroundColor": "#f8f9fa", "fontWeight": "bold", "color": "#495057"},
                style_cell={"padding": "8px 12px", "fontSize": "13px"},
                style_data_conditional=[
                    {
                        "if": {"filter_query": "{mispricing_bps} > 5.0"},
                        "color": "#dc3545",
                        "fontWeight": "bold",
                    },
                    {
                        "if": {"filter_query": "{mispricing_bps} < -5.0"},
                        "color": "#198754",
                        "fontWeight": "bold",
                    },
                ],
            ),
        ],
    )




def _get_s_curve_scatter(valid: pd.DataFrame, spread_col: str) -> go.Scatter:
    """Return scatter trace for daily observations."""
    return go.Scatter(
        x=valid["net_liquidity_lakh_cr"],
        y=valid[spread_col],
        mode="markers",
        name="Daily Obs",
        marker=dict(color="#1f77b4", size=7, opacity=0.7),
        hovertemplate="Net LAF: %{x:.2f} L Cr<br>Spread: %{y:.1f} bps<extra></extra>",
    )


def _get_s_curve_fit_trace(valid: pd.DataFrame, model: Optional[Dict[str, Any]]) -> Optional[go.Scatter]:
    """Calculate and return piecewise fit curve trace if model available."""
    if not (model and "alpha_bps" in model):
        return None
    import numpy as np
    min_x, max_x = valid["net_liquidity_lakh_cr"].min(), valid["net_liquidity_lakh_cr"].max()
    x_fit = np.linspace(min_x, max_x, 100)
    y_fit = (
        model["alpha_bps"]
        + model["beta_deficit_bps_per_lakh_cr"] * np.minimum(x_fit, 0.0)
        + model["beta_surplus_bps_per_lakh_cr"] * np.maximum(x_fit, 0.0)
    )
    r2 = model.get("r_squared", 0.0)
    return go.Scatter(
        x=x_fit,
        y=y_fit,
        mode="lines",
        name=f"Patra S-Curve (R²={r2:.2f})",
        line=dict(color="#e377c2", width=2.5),
    )


def _build_s_curve_figure(df_inr: pd.DataFrame, elasticity_model: Dict[str, Any] = None) -> go.Figure:
    """Build Patra-DEPR Liquidity S-Curve."""
    fig = go.Figure()
    empty_layout = dict(
        title="<b>Patra-DEPR Liquidity Elasticity (WACR - Repo vs. Net LAF)</b>",
        template="plotly_white",
        annotations=[dict(text="No Data Available", xref="paper", yref="paper", showarrow=False, font=dict(size=14))],
    )
    if df_inr.empty or "net_liquidity_lakh_cr" not in df_inr.columns:
        fig.update_layout(**empty_layout)
        return fig

    spread_col = "wacr_spread_to_repo_bps" if "wacr_spread_to_repo_bps" in df_inr.columns else None
    if spread_col is None and "wacr" in df_inr.columns and "repo_rate" in df_inr.columns:
        df_inr = df_inr.copy()
        df_inr["wacr_spread_to_repo_bps"] = (df_inr["wacr"] - df_inr["repo_rate"]) * 100.0
        spread_col = "wacr_spread_to_repo_bps"

    if spread_col is None:
        fig.update_layout(**empty_layout)
        return fig

    valid = df_inr.dropna(subset=["net_liquidity_lakh_cr", spread_col]).copy()
    if valid.empty:
        fig.update_layout(**empty_layout)
        return fig

    fig.add_trace(_get_s_curve_scatter(valid, spread_col))
    model = elasticity_model
    if model is None and "wacr" in valid.columns and "repo_rate" in valid.columns:
        records = valid[["net_liquidity_lakh_cr", "wacr", "repo_rate"]].to_dict(orient="records")
        model = INRLiquidityEngine().fit_liquidity_elasticity_model(records)

    fit_trace = _get_s_curve_fit_trace(valid, model)
    if fit_trace:
        fig.add_trace(fit_trace)

    fig.add_vline(x=0, line_dash="dot", line_color="gray", annotation_text="Deficit | Surplus")
    fig.add_hline(y=0, line_dash="dash", line_color="black")
    fig.update_layout(
        title="<b>Patra-DEPR Liquidity Elasticity (WACR - Repo vs. Net LAF)</b>",
        xaxis_title="Net System Liquidity (₹ Lakh Crore)",
        yaxis_title="WACR - Repo Spread (bps)",
        template="plotly_white",
        height=320,
        margin=dict(l=40, r=20, t=40, b=30),
    )
    return fig


def _build_treps_discount_figure(df_inr: pd.DataFrame) -> go.Figure:
    """Build TREPS vs. SDF Floor Discount chart."""
    fig = go.Figure()
    if df_inr.empty or "date" not in df_inr.columns:
        fig.update_layout(
            title="<b>TREPS vs. SDF Floor & Collateral Risk Premium</b>",
            annotations=[dict(text="No Data Available", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)],
            template="plotly_white",
        )
        return fig
    treps_col = "treps" if "treps" in df_inr.columns else ("treps_rate" if "treps_rate" in df_inr.columns else None)
    if not treps_col or "sdf_floor" not in df_inr.columns:
        fig.update_layout(
            title="<b>TREPS vs. SDF Floor & Collateral Risk Premium</b>",
            annotations=[dict(text="No Data Available", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)],
            template="plotly_white",
        )
        return fig

    valid = df_inr.dropna(subset=["date", treps_col, "sdf_floor"]).copy()
    if valid.empty:
        fig.update_layout(
            title="<b>TREPS vs. SDF Floor & Collateral Risk Premium</b>",
            annotations=[dict(text="No Data Available", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)],
            template="plotly_white",
        )
        return fig

    valid["treps_sdf_spread_bps"] = (valid[treps_col] - valid["sdf_floor"]) * 100.0
    fig.add_trace(
        go.Scatter(
            x=valid["date"],
            y=valid["treps_sdf_spread_bps"],
            mode="lines",
            name="TREPS - SDF (bps)",
            line=dict(color="#2ca02c", width=2),
            hovertemplate="%{x}<br>Spread: %{y:.1f} bps<extra></extra>",
        )
    )
    wacr_col = "wacr" if "wacr" in valid.columns else ("wacr_rate" if "wacr_rate" in valid.columns else None)
    if wacr_col:
        valid["collateral_premium_bps"] = (valid[wacr_col] - valid[treps_col]) * 100.0
        fig.add_trace(
            go.Scatter(
                x=valid["date"],
                y=valid["collateral_premium_bps"],
                mode="lines",
                name="Collateral Prem (WACR - TREPS)",
                line=dict(color="#ff7f0e", width=1.5, dash="dot"),
            )
        )

    fig.add_hline(y=0, line_dash="dash", line_color="red", annotation_text="SDF Floor")
    fig.update_layout(
        title="<b>TREPS vs. SDF Floor & Collateral Risk Premium</b>",
        xaxis_title="Date",
        yaxis_title="Spread (bps)",
        template="plotly_white",
        height=320,
        margin=dict(l=40, r=20, t=40, b=30),
    )
    return fig


def _build_research_reference_card() -> dbc.Card:
    """Build institutional research and academic reference card."""
    citations = [
        ("Michael Debabrata Patra, Harendra Behera, & Joice John (RBI 2022)", "Monetary Policy Transmission in India: Recent Trends and Asymmetric Liquidity Dynamics."),
        ("Viral V. Acharya, Rahul Chauhan, Raghuram Rajan, & Sascha Steffen (NBER 2023)", "Liquidity Dependence and the Waxing and Waning of Central Bank Balance Sheets."),
        ("Reserve Bank of India (Report of the Internal Working Group, 2019/2020)", "Review of the Liquidity Management Framework: Standing Deposit Facility (SDF) & Asymmetric Transmission."),
    ]
    items = [
        html.Li([
            html.Strong(f"{author}: "),
            html.Span(desc, className="text-muted small"),
        ], className="mb-2")
        for author, desc in citations
    ]
    return dbc.Card(
        className="p-3 border-0 shadow-sm mt-3",
        children=[
            html.H6("Institutional Research & Academic Foundations", className="fw-bold mb-2 text-dark"),
            html.Ul(items, className="mb-0 ps-3"),
        ],
    )


def _build_analytics_section(df_inr: pd.DataFrame) -> html.Div:
    """Build the bottom advanced analytics row."""
    fig_s = _build_s_curve_figure(df_inr)
    fig_t = _build_treps_discount_figure(df_inr)
    ref_card = _build_research_reference_card()
    return html.Div([
        dbc.Row(
            className="g-3 mb-3",
            children=[
                dbc.Col(dbc.Card(className="p-3 border-0 shadow-sm", children=dcc.Graph(figure=fig_s)), width=12, lg=6),
                dbc.Col(dbc.Card(className="p-3 border-0 shadow-sm", children=dcc.Graph(figure=fig_t)), width=12, lg=6),
            ],
        ),
        dbc.Row(children=[dbc.Col(ref_card, width=12)]),
    ])


def _build_dashboard_content(ind: Dict[str, Any], df_inr: pd.DataFrame) -> html.Div:
    """Assemble populated dashboard layout components."""
    kpis = _build_kpi_cards(ind)
    fig_corridor = _build_corridor_figure(df_inr)
    fig_liq = _build_liquidity_figure(df_inr)
    fig_curve = _build_curve_figure(ind.get("ois_curve", []))
    imm_card = _build_imm_table(ind)
    analytics_sec = _build_analytics_section(df_inr)

    return html.Div(
        [
            kpis,
            dbc.Row(
                className="g-3 mb-3",
                children=[
                    dbc.Col(dbc.Card(className="p-3 border-0 shadow-sm", children=dcc.Graph(figure=fig_corridor)), width=12, lg=7),
                    dbc.Col(dbc.Card(className="p-3 border-0 shadow-sm", children=dcc.Graph(figure=fig_liq)), width=12, lg=5),
                ],
            ),
            dbc.Row(
                className="g-3 mb-3",
                children=[
                    dbc.Col(dbc.Card(className="p-3 border-0 shadow-sm", children=dcc.Graph(figure=fig_curve)), width=12, lg=5),
                    dbc.Col(imm_card, width=12, lg=7),
                ],
            ),
            analytics_sec,
        ]
    )


def render_india_liquidity_dashboard(lookback_days: int = 90) -> html.Div:
    """Render the India Interbank Liquidity & Policy Rates dashboard."""
    ind = InterbankLiquidityEngine.get_india_liquidity_summary(lookback_days=lookback_days)

    if ind.get("status") == "unavailable":
        return html.Div(
            [
                dbc.Alert(
                    [
                        html.H5("⚠️ DataStatus.UNAVAILABLE — India Rates Data Unpopulated", className="alert-heading"),
                        html.P(
                            "India rates, money market fixings (WACR, TREPS, MIBOR), or RBI policy corridor data "
                            "are currently not populated in the Unified DAO store. In accordance with Institutional "
                            "Zero-Mock compliance, synthetic fallback rates are strictly withheld."
                        ),
                        html.Hr(),
                        html.P(
                            "Please ensure market data ingestion for INDIA_RATES_TICKERS has been executed.",
                            className="mb-0 small",
                        ),
                    ],
                    color="warning",
                    className="shadow-sm",
                )
            ]
        )

    df_inr = pd.DataFrame(ind.get("inr_history", []))
    return _build_dashboard_content(ind, df_inr)


def layout() -> html.Div:
    """Return top-level container for India Rates & Liquidity tab."""
    return html.Div(
        className="p-3",
        children=[
            dbc.Row(
                className="mb-3 align-items-center",
                children=[
                    dbc.Col(
                        [
                            html.H4("🇮🇳 India Interbank Liquidity & Policy Rates", className="fw-bold mb-1"),
                            html.P(
                                "RBI Monetary Policy Corridor, Money Market Fixings (WACR / TREPS / MIBOR), "
                                "LAF System Liquidity & NDOIS Derivatives Transmission",
                                className="text-muted small mb-0",
                            ),
                        ],
                        width=12,
                        md=8,
                    ),
                    dbc.Col(
                        dbc.RadioItems(
                            id="india-rates-lookback-selector",
                            className="btn-group",
                            inputClassName="btn-check",
                            labelClassName="btn btn-outline-primary btn-sm",
                            labelCheckedClassName="active",
                            options=[
                                {"label": "30D", "value": 30},
                                {"label": "90D", "value": 90},
                                {"label": "180D", "value": 180},
                                {"label": "1Y", "value": 365},
                            ],
                            value=90,
                        ),
                        width=12,
                        md=4,
                        className="text-md-end mt-2 mt-md-0",
                    ),
                ],
            ),
            dcc.Loading(
                id="india-rates-loading",
                type="default",
                children=html.Div(id="india-rates-content-container", children=render_india_liquidity_dashboard(90)),
            ),
        ],
    )


def register_callbacks(app: Any) -> None:
    """Register interactive callbacks for India Rates tab."""
    from dash import Input, Output

    @app.callback(
        Output("india-rates-content-container", "children"),
        Input("india-rates-lookback-selector", "value"),
        prevent_initial_call=True,
    )
    def update_india_rates_view(lookback_days: int) -> html.Div:
        return render_india_liquidity_dashboard(lookback_days=lookback_days or 90)
