"""
macro_alert_tab.py — Macro Alert & Trade Formulation Tab
"""
from __future__ import annotations

from datetime import date, datetime
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.risk.macro_alert_logic import check_alert_thresholds, get_regime_playbook
from src.risk.macro_surprise_monitor import MacroSurpriseMonitor


def render_radar_chart(pillar_data: dict[str, float]) -> go.Figure:
    """Render a Plotly radar chart for the 7 macro pillars."""
    categories = list(pillar_data.keys())
    values = list(pillar_data.values())
    if categories:
        categories.append(categories[0])
        values.append(values[0])

    fig = go.Figure(data=go.Scatterpolar(
        r=values,
        theta=categories,
        fill="toself",
        line=dict(color="#64b5f6", width=2),
        fillcolor="rgba(100, 181, 246, 0.2)"
    ))
    fig.update_layout(
        polar=dict(
            radialaxis=dict(
                visible=True,
                range=[-3, 3],
                gridcolor="#2d3748",
                tickfont=dict(color="#a0aec0")
            ),
            angularaxis=dict(
                gridcolor="#2d3748",
                tickfont=dict(color="#a0aec0")
            ),
            bgcolor="#1b1c23"
        ),
        showlegend=False,
        template="plotly_dark",
        margin=dict(l=50, r=50, t=20, b=20),
        height=320
    )
    return fig


def _get_macro_state() -> dict | None:
    """Fetch composite and calculate current regime & dominant pillar.

    Max length: 50 lines.
    """
    if "macro_surprise_monitor" not in st.session_state:
        st.session_state.macro_surprise_monitor = MacroSurpriseMonitor()
    monitor = st.session_state.macro_surprise_monitor

    now = datetime.now()
    if "macro_cache" not in st.session_state or \
       (now - st.session_state.macro_cache["ts"]).total_seconds() > 600:
        st.session_state.macro_cache = {
            "composite": monitor.get_composite(),
            "details": monitor.get_detailed(),
            "ts": now,
        }
    composite_df = st.session_state.macro_cache["composite"]

    if composite_df.empty:
        return None

    comp_row = composite_df[composite_df["component"] == "Composite Surprise Score"]
    if comp_row.empty:
        return None

    current_z = float(comp_row["avg_z_score"].iloc[0])
    avg_chg = float(comp_row["avg_monthly_change"].iloc[0])
    prev_z = round(current_z - avg_chg, 2)

    if current_z > 0.5:
        regime = "Expansionary / Risk-On"
    elif current_z < -0.5:
        regime = "Contractionary / Risk-Off"
    else:
        regime = "Neutral / Transitioning"

    pillar_rows = composite_df[composite_df["component"] != "Composite Surprise Score"]
    pillar_scores = {str(r["component"]): float(r["avg_z_score"]) for _, r in pillar_rows.iterrows()}

    # Find dominant pillar
    dominant_pillar = ""
    max_abs_z = -1.0
    for comp, score in pillar_scores.items():
        if abs(score) > max_abs_z:
            max_abs_z = abs(score)
            dominant_pillar = comp

    return {
        "current_composite_z": current_z,
        "prev_composite_z": prev_z,
        "current_regime": regime,
        "dominant_pillar": dominant_pillar,
        "pillar_scores": pillar_scores,
        "pillar_rows": pillar_rows,
    }


def _render_movers_and_playbook(state: dict) -> None:
    """Render the significant movers and playbook trade formulations.

    Max length: 50 lines.
    """
    col1, col2 = st.columns(2)
    with col1:
        st.markdown("### 7-Pillar Breakdown")
        fig = render_radar_chart(state["pillar_scores"])
        st.plotly_chart(fig, use_container_width=True)

    with col2:
        st.markdown("### Significant Movers (1M / 3M)")
        movers_list = []
        for _, row in state["pillar_rows"].iterrows():
            movers_list.append({
                "Pillar": row["component"],
                "Current Z": f"{row['avg_z_score']:+.2f}",
                "1M Chg (Z)": f"{row['avg_monthly_change']:+.2f}"
            })
        movers_df = pd.DataFrame(movers_list)
        movers_df["abs_chg"] = movers_df["1M Chg (Z)"].apply(pd.to_numeric, errors='coerce').abs()
        movers_df = movers_df.sort_values(by="abs_chg", ascending=False).drop(columns=["abs_chg"])
        st.dataframe(movers_df, hide_index=True, use_container_width=True)

    st.divider()
    st.markdown("### 💡 Actionable Trade Formulation")
    playbook_md = get_regime_playbook(state["current_regime"], state["dominant_pillar"])
    st.markdown(playbook_md)


def render_macro_alert_tab() -> None:
    """Render the Macro Alert & Trade Formulation dashboard tab.

    Max length: 50 lines.
    """
    st.header("Macro Alert & Trade Formulation")
    st.markdown(
        "*Real-time threshold breach monitoring and playbook suggestions "
        "based on the 7-pillar macro composite.*"
    )
    st.markdown("---")

    state = _get_macro_state()
    if state is None:
        st.warning("No macro composite data available. Run data population scripts first.")
        return

    st.subheader(f"Current Regime: {state['current_regime']}")

    alert = check_alert_thresholds(state["current_composite_z"], state["prev_composite_z"])
    if alert["is_alert"]:
        st.error(f"🚨 **ALERT**: {alert['message']}")
    else:
        st.success("✅ Macro composite is within normal bounds.")

    _render_movers_and_playbook(state)
