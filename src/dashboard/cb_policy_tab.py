"""
cb_policy_tab.py — Central Bank Policy Divergence Dashboard Tab

Displays:
1. Fed Policy Rate Snapshot (current rate, implied probabilities from web)
2. Breakeven Inflation Trends (USGGBE series from daily_prices)
3. Real Yield Analysis (nominal - breakeven = real yield)
4. Cross-Currency Policy Divergence (2Y yield spread between currencies)
"""
from __future__ import annotations

import logging
from datetime import date

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from src.risk.cb_policy_monitor import CBPolicyMonitor

logger = logging.getLogger(__name__)

SIGNAL_GREEN = "#00c853"
SIGNAL_RED = "#ff1744"
SIGNAL_AMBER = "#ffa000"
SIGNAL_GREY = "#78909c"
CHART_COLORS = ["#4a90d9", "#ff6b6b", "#ffa000", "#00c853", "#a855f7"]


@st.cache_data(ttl=600)
def _fetch_all() -> CBPolicyMonitor:
    """Fetch all CB policy data with caching."""
    monitor = CBPolicyMonitor()
    monitor.refresh()
    return monitor


def _render_fed_snapshot(monitor: CBPolicyMonitor) -> None:
    """Render the Fed policy rate snapshot with probabilities."""
    snap = monitor.get_fed_snapshot()
    if not snap:
        return

    st.markdown("### Federal Reserve — Policy Rate Snapshot")
    st.markdown("*Market-implied probabilities from Kalshi / Polymarket*")

    # Top row: rate + next meeting
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric(
            "Fed Funds Rate",
            f"{snap['current_rate']:.2f}%",
            delta=None,
            help=f"Target range: {snap['current_range']}",
        )
    with col2:
        st.metric("Next FOMC", snap["next_meeting"])
    with col3:
        st.metric("Taylor Rule Est.", f"{snap['taylor_rule_estimate']:.2f}%",
                  delta=f"Gap: {snap['taylor_rule_estimate'] - snap['current_rate']:+.2f}%")
    with col4:
        st.metric("GDP Nowcast", f"{snap['gdp_nowcast']:.1f}%",
                  help="Atlanta Fed GDPNow Q2 2026")

    # Probability meter
    st.markdown("#### Implied Probabilities — June 2026 FOMC")
    prob_cols = st.columns(5)
    labels = ["Cut 50bp", "Cut 25bp", "Hold", "Hike 25bp", "Hike 50bp"]
    probs = [
        snap.get("cut_50bp_prob", 0),
        snap.get("cut_25bp_prob", 0),
        snap.get("hold_prob", 0),
        snap.get("hike_25bp_prob", 0),
        snap.get("hike_50bp_prob", 0),
    ]
    colors = ["#ff1744", "#ffa000", "#00c853", "#ffa000", "#ff1744"]

    for col, label, prob, color in zip(prob_cols, labels, probs, colors):
        with col:
            st.markdown(
                f"""
                <div style="text-align:center; padding:12px; border-radius:8px;
                            background:{color}15; border:1px solid {color}40">
                    <div style="font-size:24px; font-weight:700; color:{color}">
                        {prob:.0f}%
                    </div>
                    <div style="font-size:11px; color:#a0aec0">{label}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    st.caption(
        f"Source: {snap['source']} | Last updated: {snap['last_updated']} | "
        f"Unemployment: {snap['unemployment']}% | Output gap: {snap['output_gap']:+.2f}pp"
    )


def _render_breakeven_chart(monitor: CBPolicyMonitor) -> None:
    """Render breakeven inflation trends chart."""
    be = monitor.get_breakeven()
    if be.empty:
        st.info("No breakeven inflation data available.")
        return

    st.markdown("### Breakeven Inflation Trends")
    st.markdown("*Market-implied inflation expectations by tenor*")

    fig = go.Figure()
    for i, col in enumerate(be.columns):
        fig.add_trace(go.Scatter(
            x=be.index, y=be[col], mode="lines",
            name=f"{col} Breakeven",
            line=dict(width=2, color=CHART_COLORS[i % len(CHART_COLORS)]),
        ))

    # Add latest values as annotations
    for i, col in enumerate(be.columns):
        last_val = float(be[col].iloc[-1])
        last_date = be.index[-1]
        fig.add_annotation(
            x=last_date, y=last_val,
            text=f"{col}: {last_val:.2f}%",
            showarrow=True, arrowhead=2, arrowsize=1,
            ax=40, ay=-20 * i,
            font=dict(size=10, color=CHART_COLORS[i % len(CHART_COLORS)]),
        )

    fig.update_layout(
        title="US Breakeven Inflation Rate (%)",
        height=350, template="plotly_dark",
        yaxis_title="Breakeven Rate (%)",
        hovermode="x unified",
        margin=dict(l=40, r=40, t=40, b=40),
    )
    fig.add_hline(y=2.0, line_dash="dot", line_color=SIGNAL_GREEN,
                  annotation_text="Fed Target")
    st.plotly_chart(fig, use_container_width=True)

    # Latest table
    st.dataframe(
        be.tail(5).style.format("{:.2f}%"),
        column_config={c: f"{c} BE" for c in be.columns},
        width="stretch",
    )


def _render_real_yields(monitor: CBPolicyMonitor) -> None:
    """Render USD real yield chart."""
    ry = monitor.get_real_yields()
    if ry.empty:
        st.info("No real yield data available.")
        return

    st.markdown("### USD Real Yields")
    st.markdown("*Nominal yield minus breakeven inflation = real yield*")

    fig = go.Figure()
    for i, col in enumerate(ry.columns):
        if col in ry.columns:
            fig.add_trace(go.Scatter(
                x=ry.index, y=ry[col], mode="lines",
                name=f"{col} Real",
                line=dict(width=2, color=CHART_COLORS[i % len(CHART_COLORS)]),
            ))

    fig.update_layout(
        title="US Real Yields by Tenor (%)",
        height=350, template="plotly_dark",
        yaxis_title="Real Yield (%)",
        hovermode="x unified",
        margin=dict(l=40, r=40, t=40, b=40),
    )
    fig.add_hline(y=0, line_dash="solid", line_color=SIGNAL_GREY)
    st.plotly_chart(fig, use_container_width=True)

    # Latest table
    st.dataframe(
        ry.tail(5).style.format("{:.2f}%"), use_container_width=True,
    )


def _render_policy_divergence(monitor: CBPolicyMonitor) -> None:
    """Render cross-currency policy divergence."""
    yc = monitor.get_yield_comparison()
    div = monitor.get_divergence()

    st.markdown("### Cross-Currency Policy Divergence")
    st.markdown("*Dispersion of 2Y government bond yields across currencies*")

    if not yc.empty:
        st.markdown("#### Latest Yield Comparison by Currency")
        fig = go.Figure()
        colors_list = [SIGNAL_RED if v > 3 else SIGNAL_AMBER if v > 1.5 else SIGNAL_GREEN
                       for v in yc["yield_2Y_pct"]]
        fig.add_trace(go.Bar(
            x=yc["ccy"] + " (" + yc["code"] + ")",
            y=yc["yield_2Y_pct"],
            marker_color=colors_list,
            text=yc["yield_2Y_pct"].round(2).astype(str) + "%",
            textposition="outside",
        ))
        fig.update_layout(
            title="2Y Government Bond Yield by Currency",
            height=300, template="plotly_dark",
            yaxis_title="Yield (%)",
            margin=dict(l=40, r=40, t=40, b=40),
        )
        st.plotly_chart(fig, use_container_width=True)

    if not div.empty:
        st.markdown("#### Policy Divergence Index (Cross-Currency Std Dev)")
        fig2 = go.Figure()
        for col in div.columns:
            fig2.add_trace(go.Scatter(
                x=div.index, y=div[col], mode="lines",
                name=col.replace("divergence_", ""),
                line=dict(width=2, color=CHART_COLORS[["2Y", "5Y", "10Y"].index(
                    col.replace("divergence_", "")) % len(CHART_COLORS)]
                         if col.replace("divergence_", "") in ["2Y", "5Y", "10Y"]
                         else SIGNAL_GREY),
            ))
        fig2.update_layout(
            title="Cross-Currency Yield Dispersion (Std Dev %)",
            height=300, template="plotly_dark",
            yaxis_title="Std Dev (%)",
            hovermode="x unified",
            margin=dict(l=40, r=40, t=40, b=40),
        )
        st.plotly_chart(fig2, use_container_width=True)

    if not yc.empty:
        st.markdown("#### Yield Comparison Details")
        st.dataframe(
            yc.style.format({"yield_2Y_pct": "{:.2f}%"}),
            column_config={
                "ccy": "Currency",
                "yield_2Y_pct": "2Y Yield",
                "label": "Central Bank",
                "code": "Policy Code",
            },
            hide_index=True,
            width="stretch",
        )


def _render_ois_curve(monitor: CBPolicyMonitor) -> None:
    """Render OIS swap curve if available."""
    ois = monitor.get_ois_curve()
    if ois.empty:
        st.info(
            "USD OIS swap curve data is only available up to 2023-06-30. "
            "For recent implied rate path, see breakeven and real yield charts above."
        )
        return

    st.markdown("### USD OIS Swap Curve")
    st.markdown("*Market-implied path for SONIA/SOFR rates*")

    ois_pct = ois * 100 if ois.max().max() < 1 else ois
    fig = go.Figure()
    for col in ois_pct.columns:
        fig.add_trace(go.Scatter(
            x=ois_pct.index, y=ois_pct[col], mode="lines",
            name=col, line=dict(width=2),
        ))
    fig.update_layout(
        title="USD OIS Swap Rates (%)",
        height=350, template="plotly_dark",
        yaxis_title="Rate (%)",
        hovermode="x unified",
    )
    st.plotly_chart(fig, use_container_width=True)


def render_cb_policy_tab() -> None:
    """Render the Central Bank Policy Divergence dashboard tab."""
    st.markdown("### Central Bank Policy Divergence")
    st.markdown(
        "*Fed rate expectations, breakeven inflation, real yields, "
        "and cross-currency policy divergence*"
    )
    st.markdown("---")

    refresh = st.button("Refresh Data", type="primary",
                        key="cb_policy_refresh")

    monitor: CBPolicyMonitor = st.session_state.get("cb_policy_monitor")
    if refresh or monitor is None:
        with st.spinner("Loading CB policy data from SQL..."):
            try:
                monitor = _fetch_all()
                st.session_state["cb_policy_monitor"] = monitor
                st.success("Data refreshed!")
            except Exception as e:
                st.error(f"Failed: {e}")
                logger.exception("CB policy fetch failed")
                return

    # ── Sections ────────────────────────────────────────────────────────────
    _render_fed_snapshot(monitor)
    st.markdown("---")

    col_left, col_right = st.columns(2)
    with col_left:
        _render_breakeven_chart(monitor)
    with col_right:
        _render_real_yields(monitor)

    st.markdown("---")
    _render_policy_divergence(monitor)

    st.markdown("---")
    _render_ois_curve(monitor)

    st.caption(
        "Data sources: `ir_curves` (govt yields), `daily_prices` (breakeven rates, "
        "Treasury yields), `ir_swaps` (OIS, to 2023). "
        "Fed probabilities from Kalshi/Polymarket prediction markets "
        "(aggregated via oddpool.com). Last manual sync: 2026-06-14."
    )


