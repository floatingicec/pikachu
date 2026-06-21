"""
macro_surprise_tab.py — Macro Surprise Momentum Dashboard Tab

Displays a composite macro momentum index computed from SQL data:
1. Chinese Macro Momentum — MoM z-scores from macro_data table
2. US Breakeven Inflation Momentum — 1M change in breakeven rates
3. US Yield Curve Momentum — 2s10s slope momentum
4. FX Macro Sentiment — DXY & ASIADOLR momentum
5. Composite Surprise Score — equal-weight aggregate
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.risk.macro_surprise_monitor import (
    MacroSurpriseMonitor,
    fetch_chinese_macro_momentum,
    fetch_breakeven_momentum,
    fetch_yield_curve_momentum,
    fetch_fx_sentiment_momentum,
    compute_composite_score,
)

logger = logging.getLogger(__name__)

# ── Colour palette for signals ──────────────────────────────────────────────
SIGNAL_COLORS = {
    "Strong Positive": "#00c853",
    "Positive": "#8bc34a",
    "Neutral": "#78909c",
    "Negative": "#ffa000",
    "Strong Negative": "#ff1744",
}

_COMPOSITE_THRESHOLDS = [
    (-float("inf"), -1.5, "Strong Negative", "#ff1744"),
    (-1.5, -0.5, "Negative", "#ffa000"),
    (-0.5, 0.5, "Neutral", "#78909c"),
    (0.5, 1.5, "Positive", "#8bc34a"),
    (1.5, float("inf"), "Strong Positive", "#00c853"),
]


def _classify_composite(z: float) -> tuple:
    """Return (label, color) for a composite z-score."""
    for lo, hi, label, color in _COMPOSITE_THRESHOLDS:
        if lo < z <= hi:
            return label, color
    return "Neutral", "#78909c"


@st.cache_data(ttl=600)
def _fetch_all_data() -> tuple:
    """Fetch all macro momentum data with caching."""
    cn = fetch_chinese_macro_momentum()
    be = fetch_breakeven_momentum()
    yc = fetch_yield_curve_momentum()
    fx = fetch_fx_sentiment_momentum()
    composite = compute_composite_score(cn_df=cn, be_df=be, yc_df=yc, fx_df=fx)

    # Combine all detailed signals
    details = pd.concat(
        [d for d in [cn, be, yc, fx] if not d.empty],
        ignore_index=True,
    )
    return composite, details, cn, be, yc, fx


def _render_gauge(composite: pd.DataFrame) -> None:
    """Render composite surprise score as a big KPI metric."""
    comp_row = composite[composite["component"] == "Composite Surprise Score"]
    if comp_row.empty:
        return

    z = float(comp_row["avg_z_score"].iloc[0])
    label, color = _classify_composite(z)
    coherence = float(comp_row["coherence"].iloc[0]) if "coherence" in comp_row.columns else 0.0

    # Coherence qualifier
    if coherence >= 0.75:
        coherence_label = "HIGH CONVICTION"
        coherence_color = "#00c853"
    elif coherence >= 0.50:
        coherence_label = "MODERATE CONVICTION"
        coherence_color = "#ffa000"
    else:
        coherence_label = "LOW CONVICTION — PILLARS DIVERGING"
        coherence_color = "#ff1744"

    col1, col2, col3, col4 = st.columns([1, 2, 1, 1])
    with col2:
        st.markdown(
            f"""
            <div style="text-align:center; padding:24px; border-radius:12px;
                        background:{color}20; border:2px solid {color}">
                <div style="font-size:14px; color:#a0aec0; letter-spacing:1px">
                    COMPOSITE SURPRISE SCORE
                </div>
                <div style="font-size:56px; font-weight:800; color:{color};
                            line-height:1.2">
                    {z:+.2f}
                </div>
                <div style="font-size:18px; font-weight:600; color:{color};
                            margin-top:4px">
                    {label}
                </div>
                <div style="font-size:13px; color:{coherence_color}; font-weight:600;
                            margin-top:8px; letter-spacing:0.5px">
                    🎯 {coherence_label} ({coherence*100:.0f}% pillars agree on direction)
                </div>
                <div style="font-size:12px; color:#a0aec0; margin-top:8px">
                    {date.today().strftime("%d %b %Y")} &middot;
                    Time-decay weighted (60-day half-life) composite of 4 macro pillars
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def _render_component_table(composite: pd.DataFrame) -> None:
    """Render component breakdown as a styled table."""
    comps = composite[composite["component"] != "Composite Surprise Score"].copy()
    if comps.empty:
        st.info("No component data available.")
        return

    comps["color"] = comps["avg_z_score"].apply(
        lambda z: _classify_composite(z)[1]
    )

    rows_html = ""
    for _, row in comps.iterrows():
        label, _ = _classify_composite(row["avg_z_score"])
        c = row["color"]
        rows_html += f"""
        <tr>
            <td style="padding:8px 12px; font-weight:600">{row['component']}</td>
            <td style="padding:8px 12px; color:{c}; font-weight:700;
                       text-align:center">{row['avg_z_score']:+.2f}</td>
            <td style="padding:8px 12px; text-align:center">
                <span style="background:{c}22; color:{c}; padding:2px 10px;
                             border-radius:10px; font-size:12px; font-weight:600">
                    {label}
                </span>
            </td>
            <td style="padding:8px 12px; text-align:center">{row['count']}</td>
        </tr>
        """

    st.markdown("### Component Breakdown")
    st.markdown(
        f"""
        <table style="width:100%; border-collapse:collapse;
                      background:#1b1c23; border-radius:8px">
            <thead>
                <tr style="border-bottom:1px solid #2d3748">
                    <th style="padding:10px 12px; text-align:left; color:#a0aec0">Component</th>
                    <th style="padding:10px 12px; text-align:center; color:#a0aec0">Z-Score</th>
                    <th style="padding:10px 12px; text-align:center; color:#a0aec0">Signal</th>
                    <th style="padding:10px 12px; text-align:center; color:#a0aec0">Sub-Components</th>
                </tr>
            </thead>
            <tbody>
                {rows_html}
            </tbody>
        </table>
        """,
        unsafe_allow_html=True,
    )


def _render_detailed_signals(details: pd.DataFrame) -> None:
    """Render expandable detailed signal breakdown."""
    if details.empty:
        return

    with st.expander("Detailed Signal Breakdown", expanded=False):
        # Color the z-score column
        def _color_z(val):
            if val is None:
                return ""
            if val > 1.5: return "color: #00c853; font-weight: 700"
            if val > 0.5: return "color: #8bc34a"
            if val < -1.5: return "color: #ff1744; font-weight: 700"
            if val < -0.5: return "color: #ffa000"
            return "color: #78909c"

        styled = details.style.applymap(
            _color_z, subset=["z_score"]
        ).format({
            "current_value": "{:.2f}",
            "prior_value": "{:.2f}",
            "monthly_change": "{:+.2f}",
            "z_score": "{:+.2f}",
        })

        st.dataframe(
            styled,
            column_config={
                "component": "Category",
                "sub_component": "Indicator",
                "current_value": "Current",
                "prior_value": "Prior",
                "monthly_change": "1M Chg",
                "z_score": "Z-Score",
                "signal": "Signal",
            },
            hide_index=True,
            width="stretch",
            height=400,
        )

    # Bar chart of z-scores
    fig = go.Figure()
    colors = [
        _classify_composite(v)[1] if pd.notna(v) else "#78909c"
        for v in details["z_score"]
    ]
    fig.add_trace(go.Bar(
        x=details["sub_component"],
        y=details["z_score"],
        marker_color=colors,
        text=details["z_score"].round(2).astype(str),
        textposition="outside",
    ))
    fig.update_layout(
        title="Sub-Component Z-Scores by Indicator",
        height=350,
        template="plotly_dark",
        yaxis_title="Z-Score",
        xaxis_tickangle=-45,
        margin=dict(l=40, r=40, t=40, b=80),
    )
    fig.add_hline(y=1.5, line_dash="dot", line_color="#00c853",
                  annotation_text="Strong +")
    fig.add_hline(y=-1.5, line_dash="dot", line_color="#ff1744",
                  annotation_text="Strong -")
    fig.add_hline(y=0, line_dash="solid", line_color="#78909c")
    st.plotly_chart(fig, width='stretch')


def render_macro_surprise_tab() -> None:
    """Render the Macro Surprise Momentum dashboard tab."""
    st.markdown("### Macro Surprise Momentum")
    st.markdown(
        "*Composite macroeconomic momentum index from Chinese macro data, "
        "US breakeven inflation, yield curve, and FX sentiment*"
    )
    st.markdown("---")

    # Controls
    col_refresh, col_info = st.columns([1, 3])
    with col_refresh:
        refresh_key = st.button("Refresh Data", type="primary",
                                key="macro_surprise_refresh")

    composite: pd.DataFrame = st.session_state.get("macro_surprise_composite")
    details: pd.DataFrame = st.session_state.get("macro_surprise_details")

    if refresh_key or composite is None or composite.empty:
        with st.spinner("Computing macro momentum indices from SQL..."):
            try:
                composite, details, cn, be, yc, fx = _fetch_all_data()
                st.session_state["macro_surprise_composite"] = composite
                st.session_state["macro_surprise_details"] = details
                st.success("Data refreshed successfully!")
            except Exception as e:
                st.error(f"Failed to compute macro momentum: {e}")
                logger.exception("Macro surprise fetch failed")
                return

    if composite is None or composite.empty:
        st.warning("No macro data available. Run data population scripts first.")
        return

    # ── Gauge ────────────────────────────────────────────────────────────────
    _render_gauge(composite)

    st.markdown("---")

    # ── Component breakdown ──────────────────────────────────────────────────
    _render_component_table(composite)

    st.markdown("---")

    # ── Detailed signals ─────────────────────────────────────────────────────
    if details is not None and not details.empty:
        _render_detailed_signals(details)

    # ── Data quality note ────────────────────────────────────────────────────
    st.caption(
        "Data sources: `macro_data` (Chinese indicators), `daily_prices` "
        "(breakeven rates, yields, FX indices). "
        "Z-scores computed against trailing history. "
        "Chinese macro updates monthly; breakeven/FX data updates daily."
    )
