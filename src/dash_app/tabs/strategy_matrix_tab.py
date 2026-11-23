"""Strategy Matrix (1W–3M) Dash Tab.

Exposes the unified Cross-Asset Multi-Horizon Strategy Matrix panel at /strategy-matrix.
"""

from __future__ import annotations

from dash import html

from src.dash_app.components.strategy_matrix_panel import render_strategy_matrix_panel


def layout() -> html.Div:
    """Return root layout for the Strategy Matrix tab."""
    return render_strategy_matrix_panel()
