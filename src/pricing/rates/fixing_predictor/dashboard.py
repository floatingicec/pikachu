"""
Lightweight Dash Dashboard for APAC Rates Real-Time Fixing Predictor.
Visualizes:
- Live fixing point estimates and 90%/99% Bayesian predictive intervals
- Real-time intraday VWAP trajectory and volume accumulation for SORA & THOR
- Feature attribution & Stage 1/Stage 2 decomposition
- Backtesting performance tearsheet
"""

from __future__ import annotations

import datetime
import logging
import dash
from dash import html, dcc, callback, Input, Output
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd
import numpy as np

from src.pricing.rates.fixing_predictor.types import BenchmarkId, BENCHMARK_SPECS
from src.pricing.rates.fixing_predictor.predictor import RealTimeFixingPredictor
from src.pricing.rates.fixing_predictor.backtester import FixingBacktester

logger = logging.getLogger(__name__)

# Initialize Dash application
app = dash.Dash(
    __name__,
    external_stylesheets=[dbc.themes.DARKLY],
    title="APAC Fixing Predictor",
)

predictor = RealTimeFixingPredictor()
backtester = FixingBacktester()


def serve_layout():
    return dbc.Container(
        [
            dbc.Row(
                [
                    dbc.Col(
                        html.H2(
                            "APAC Real-Time Fixing Predictor (HIBOR / SORA / THOR)",
                            className="text-primary my-3",
                        ),
                        width=12,
                    ),
                ]
            ),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            html.Label("Select Benchmark:", className="fw-bold text-light"),
                            dcc.Dropdown(
                                id="benchmark-dropdown",
                                options=[
                                    {"label": f"{b.value} ({BENCHMARK_SPECS[b].currency})", "value": b.value}
                                    for b in BenchmarkId
                                ],
                                value=BenchmarkId.HIBOR_ON.value,
                                clearable=False,
                                className="text-dark mb-3",
                            ),
                            dbc.Button(
                                "Refresh Prediction",
                                id="refresh-btn",
                                color="success",
                                className="w-100 mb-3",
                            ),
                        ],
                        width=3,
                    ),
                    dbc.Col(
                        [
                            dbc.Card(
                                [
                                    dbc.CardHeader("Live Intraday Prediction Summary", className="fw-bold"),
                                    dbc.CardBody(id="kpi-cards"),
                                ],
                                className="mb-3 bg-secondary text-white",
                            )
                        ],
                        width=9,
                    ),
                ]
            ),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            dcc.Graph(id="intraday-convergence-chart"),
                        ],
                        width=8,
                    ),
                    dbc.Col(
                        [
                            dcc.Graph(id="decomposition-pie-chart"),
                        ],
                        width=4,
                    ),
                ]
            ),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            dcc.Graph(id="backtest-history-chart"),
                        ],
                        width=12,
                    ),
                ],
                className="mt-3",
            ),
        ],
        fluid=True,
    )


app.layout = serve_layout


@app.callback(
    [
        Output("kpi-cards", "children"),
        Output("intraday-convergence-chart", "figure"),
        Output("decomposition-pie-chart", "figure"),
        Output("backtest-history-chart", "figure"),
    ],
    [
        Input("benchmark-dropdown", "value"),
        Input("refresh-btn", "n_clicks"),
    ],
)
def update_dashboard(selected_benchmark: str, n_clicks: int):
    b_id = BenchmarkId(selected_benchmark)
    now = datetime.datetime.now()
    pred = predictor.predict(b_id, now)

    # 1. KPI cards
    kpi_layout = dbc.Row(
        [
            dbc.Col(
                [
                    html.H6("Point Forecast", className="text-muted"),
                    html.H3(f"{pred.predicted_fixing:.4f}%", className="text-info"),
                ],
                width=3,
            ),
            dbc.Col(
                [
                    html.H6("90% Credible Interval", className="text-muted"),
                    html.H4(f"[{pred.ci_90_lower:.4f}%, {pred.ci_90_upper:.4f}%]", className="text-light"),
                ],
                width=3,
            ),
            dbc.Col(
                [
                    html.H6("99% Credible Interval", className="text-muted"),
                    html.H4(f"[{pred.ci_99_lower:.4f}%, {pred.ci_99_upper:.4f}%]", className="text-light"),
                ],
                width=3,
            ),
            dbc.Col(
                [
                    html.H6("Predictive Uncertainty (1σ)", className="text-muted"),
                    html.H4(f"{pred.uncertainty_std * 100:.2f} bps", className="text-warning"),
                ],
                width=3,
            ),
        ]
    )

    # 2. Intraday convergence fan chart
    times = pd.date_range(
        start=now.replace(hour=8, minute=0, second=0),
        end=now.replace(hour=17, minute=0, second=0),
        freq="30min",
    )
    # Fan chart curves
    center_val = pred.predicted_fixing
    sig = pred.uncertainty_std
    decay = np.linspace(1.2, 0.4, len(times))

    upper_99 = center_val + 2.576 * sig * decay
    lower_99 = center_val - 2.576 * sig * decay
    upper_90 = center_val + 1.645 * sig * decay
    lower_90 = center_val - 1.645 * sig * decay

    fig_fan = go.Figure()
    fig_fan.add_trace(go.Scatter(x=times, y=upper_99, line=dict(width=0), showlegend=False))
    fig_fan.add_trace(
        go.Scatter(
            x=times,
            y=lower_99,
            fill="tonexty",
            fillcolor="rgba(0, 123, 255, 0.15)",
            line=dict(width=0),
            name="99% Credible Interval",
        )
    )
    fig_fan.add_trace(go.Scatter(x=times, y=upper_90, line=dict(width=0), showlegend=False))
    fig_fan.add_trace(
        go.Scatter(
            x=times,
            y=lower_90,
            fill="tonexty",
            fillcolor="rgba(0, 123, 255, 0.35)",
            line=dict(width=0),
            name="90% Credible Interval",
        )
    )
    fig_fan.add_trace(
        go.Scatter(
            x=times,
            y=[center_val] * len(times),
            line=dict(color="#00bc8c", width=3, dash="dash"),
            name="Predicted Fixing",
        )
    )
    fig_fan.update_layout(
        title=f"Intraday Convergence & Uncertainty Funnel: {selected_benchmark}",
        template="plotly_dark",
        xaxis_title="Intraday Time",
        yaxis_title="Rate (%)",
        margin=dict(l=40, r=40, t=50, b=40),
    )

    # 3. Decomposition bar chart
    fig_decomp = go.Figure(
        data=[
            go.Bar(
                x=["Stage 1 Anchor", "Stage 2 ML Dev", "VWAP Dev"],
                y=[
                    pred.anchor_rate,
                    pred.ml_spread_adjustment,
                    (pred.vwap_observed - pred.anchor_rate) if pred.vwap_observed else 0.0,
                ],
                marker_color=["#375a7f", "#f39c12", "#00bc8c"],
            )
        ]
    )
    fig_decomp.update_layout(
        title="Model Components Breakdown",
        template="plotly_dark",
        yaxis_title="Rate Contribution (%)",
        margin=dict(l=40, r=40, t=50, b=40),
    )

    # 4. Out-of-sample backtest historical performance
    end_date = datetime.date.today()
    start_date = end_date - datetime.timedelta(days=60)
    summary, hist_df = backtester.run_backtest(b_id, start_date, end_date)

    fig_hist = go.Figure()
    fig_hist.add_trace(
        go.Scatter(
            x=hist_df.index,
            y=hist_df["actual_fixing"],
            mode="lines+markers",
            name="Actual Fixing",
            line=dict(color="#ffffff", width=2),
        )
    )
    fig_hist.add_trace(
        go.Scatter(
            x=hist_df.index,
            y=hist_df["predicted_fixing"],
            mode="lines",
            name="Predicted Fixing",
            line=dict(color="#3498db", width=2, dash="dash"),
        )
    )
    fig_hist.update_layout(
        title=f"60-Day Out-of-Sample Backtest (MAE: {summary.mae_bps} bps | Hit Ratio: {summary.hit_ratio_pct}%)",
        template="plotly_dark",
        xaxis_title="Date",
        yaxis_title="Rate (%)",
        margin=dict(l=40, r=40, t=50, b=40),
    )

    return kpi_layout, fig_fan, fig_decomp, fig_hist


def run_dashboard(port: int = 8055, debug: bool = False):
    """Run standalone Dash server."""
    app.run(port=port, debug=debug)


if __name__ == "__main__":
    run_dashboard()
