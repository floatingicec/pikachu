"""
Standalone Dash Dashboard Wrapper for APAC Rates Fixing Predictor.

Delegates layout, figure builders, and async optimization callbacks to
``src.dash_app.components.fixing_predictor_view``.
"""

from __future__ import annotations

import logging

import dash
import dash_bootstrap_components as dbc
from dash import html

from src.dash_app.components.fixing_predictor_view import (
    register_fixing_predictor_callbacks,
    render_fixing_predictor_tab,
)

logger = logging.getLogger(__name__)

app = dash.Dash(
    __name__,
    external_stylesheets=[dbc.themes.DARKLY],
    suppress_callback_exceptions=True,
    title="APAC Fixing Predictor",
)


def serve_layout() -> dbc.Container:
    """Build standalone Fixing Predictor dashboard layout."""
    return dbc.Container(
        [
            html.H3("APAC Real-Time Fixing Predictor (HIBOR / SORA / THOR)", className="text-info my-3"),
            render_fixing_predictor_tab(),
        ],
        fluid=True,
    )


app.layout = serve_layout
register_fixing_predictor_callbacks(app)


def run_dashboard(port: int = 8055, debug: bool = False) -> None:
    """Run standalone Dash server."""
    app.run(port=port, debug=debug)


if __name__ == "__main__":
    run_dashboard()
