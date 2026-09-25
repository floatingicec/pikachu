# -*- coding: utf-8 -*-
"""
copilot_widget.py — Omnipresent AI Copilot Floating Widget & Chat Interface
"""

from __future__ import annotations
from dash import html
import dash_mantine_components as dmc
from dash_iconify import DashIconify

def render_copilot_fab() -> html.Div:
    """Render the fixed-position Floating Action Button (FAB)."""
    return html.Div(
        id="copilot-fab-container",
        style={
            "position": "fixed",
            "bottom": "24px",
            "right": "24px",
            "zIndex": 50,  # Lower z-index to avoid sidebar occlusion
        },
        children=[
            dmc.Tooltip(
                label="Open AI Copilot",
                position="left",
                withArrow=True,
                children=[
                    dmc.ActionIcon(
                        id="copilot-fab-btn",
                        size=56,
                        radius="xl",
                        variant="gradient",
                        gradient={"from": "cyan", "to": "yellow", "deg": 45},
                        style={
                            "boxShadow": "0 4px 20px rgba(0, 230, 255, 0.4)",
                            "border": "2px solid rgba(255, 255, 255, 0.2)",
                            "cursor": "pointer",
                        },
                        children=[
                            DashIconify(icon="fluent-emoji:robot", width=32),
                        ],
                    ),
                ],
            ),
        ],
    )
