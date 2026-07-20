"""
regime_badge.py — Compact inline macro regime composite badge for any dashboard tab.

Displays the current 7-pillar Macro Surprise Composite as a small colored badge:
  🟢 +0.82 HIGH (86% coherence)
  🟡 -0.31 LOW  (43% coherence)
  🔴 -1.74 HIGH (71% coherence)

Usage in any tab render function:
    from src.dashboard.widgets.regime_badge import render_regime_badge
    render_regime_badge()
"""
from __future__ import annotations

import streamlit as st
import pandas as pd
from datetime import date

from src.risk.macro_surprise_monitor import MacroSurpriseMonitor


@st.cache_data(ttl=600)
def _fetch_composite() -> pd.DataFrame:
    """Fetch composite from MacroSurpriseMonitor with 10min cache."""
    monitor = MacroSurpriseMonitor()
    return monitor.get_composite()


def render_regime_badge() -> None:
    """Render a compact inline regime composite badge at the top of any tab."""
    df = _fetch_composite()
    if df.empty:
        return

    comp = df[df["component"] == "Composite Surprise Score"]
    if comp.empty:
        return

    z = float(comp["avg_z_score"].iloc[0])
    coherence = float(comp["coherence"].iloc[0]) if "coherence" in comp.columns else 0.0

    if z > 0.5:
        emoji, color = "🟢", "#00c853"
        label = "Risk-On / Expansion"
    elif z < -0.5:
        emoji, color = "🔴", "#ff1744"
        label = "Risk-Off / Contraction"
    else:
        emoji, color = "🟡", "#ffa000"
        label = "Mixed / Neutral"

    if coherence >= 0.75:
        conviction = "HIGH"
    elif coherence >= 0.50:
        conviction = "MOD"
    else:
        conviction = "LOW"

    st.markdown(
        f"""
        <div style="display:flex; align-items:center; gap:12px;
                    background:{color}11; border:1px solid {color}44;
                    border-radius:8px; padding:6px 16px; margin-bottom:12px;
                    font-size:13px;">
            <span style="font-size:20px; line-height:1">{emoji}</span>
            <span style="font-weight:700; color:{color}">{z:+.2f}</span>
            <span style="color:#a0aec0; font-weight:600">{label}</span>
            <span style="color:#a0aec0">·</span>
            <span style="color:{color}">{conviction}</span>
            <span style="color:#a0aec0">·</span>
            <span style="color:#a0aec0">{coherence*100:.0f}% pillar coherence</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
