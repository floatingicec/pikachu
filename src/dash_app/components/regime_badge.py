# -*- coding: utf-8 -*-
"""regime_badge.py — Compact inline macro regime composite badge for Dash.

Displays the current 7-pillar Macro Surprise Composite as a Dash html.Div:
  🟢 +0.82 HIGH (86% coherence)
  🟡 -0.31 LOW  (43% coherence)
  🔴 -1.74 HIGH (71% coherence)
"""
from __future__ import annotations

import functools
import pandas as pd
from dash import html

from src.risk.macro_surprise_monitor import MacroSurpriseMonitor


@functools.lru_cache(maxsize=16)
def _fetch_composite() -> pd.DataFrame:
    """Fetch composite from MacroSurpriseMonitor with caching."""
    try:
        monitor = MacroSurpriseMonitor()
        return monitor.get_composite()
    except Exception:
        return pd.DataFrame()


def render_regime_badge() -> html.Div | None:
    """Render a compact inline regime composite badge as a Dash html.Div."""
    try:
        df = _fetch_composite()
        if df is None or df.empty:
            return None

        comp = df[df["component"] == "Composite Surprise Score"]
        if comp.empty:
            return None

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

        return html.Div(
            style={
                "display": "flex",
                "alignItems": "center",
                "gap": "12px",
                "backgroundColor": f"{color}11",
                "border": f"1px solid {color}44",
                "borderRadius": "8px",
                "padding": "6px 16px",
                "marginBottom": "12px",
                "fontSize": "13px",
            },
            children=[
                html.Span(emoji, style={"fontSize": "20px", "lineHeight": "1"}),
                html.Span(f"{z:+.2f}", style={"fontWeight": "700", "color": color}),
                html.Span(label, style={"color": "#a0aec0", "fontWeight": "600"}),
                html.Span("·", style={"color": "#a0aec0"}),
                html.Span(conviction, style={"color": color}),
                html.Span("·", style={"color": "#a0aec0"}),
                html.Span(f"{coherence * 100:.0f}% pillar coherence", style={"color": "#a0aec0"}),
            ],
        )
    except Exception:
        return None
