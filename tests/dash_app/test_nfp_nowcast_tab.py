"""Unit tests for NFP Nowcasting & Calibration Tearsheet Dash UI Tab.

Tests cover:
- Fast cold layout rendering with all required institutional component IDs
- Router registration at /nfp-nowcast without altering existing /nowcast route
- Zero-Mock graceful degradation returning DataStatus.UNAVAILABLE alert on empty data
- Full callback execution rendering fan chart, sectoral bars, news timeline, MSE card, and regime badge
"""

import time
from datetime import date
from unittest.mock import patch

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest

from src.dash_app.router import TAB_MAP, display_page
from src.dash_app.tabs.nfp_nowcast_tab import (
    layout,
    render_nfp_nowcast_layout,
    update_nfp_nowcast,
)


def test_nfp_nowcast_layout_components():
    """Verify cold layout renders fast and contains all required component IDs."""
    t0 = time.perf_counter()
    res = render_nfp_nowcast_layout()
    elapsed = time.perf_counter() - t0

    assert res is not None
    assert elapsed < 0.5  # Fast cold render without network blocking
    assert layout is render_nfp_nowcast_layout

    layout_str = str(res)
    required_ids = [
        "nfp-point-forecast-kpi",
        "nfp-fan-chart",
        "nfp-sectoral-breakdown",
        "nfp-news-timeline",
        "nfp-mse-tracking-card",
        "nfp-inflation-regime-badge",
        "nfp-nowcast-refresh-btn",
        "nfp-model-type-select",
        "nfp-status-alert",
    ]
    for cid in required_ids:
        assert cid in layout_str, f"Missing component ID: {cid}"


def test_router_nfp_nowcast_route():
    """Verify /nfp-nowcast is registered in TAB_MAP and resolves without touching /nowcast."""
    assert "/nfp-nowcast" in TAB_MAP
    assert TAB_MAP["/nfp-nowcast"] == "nfp_nowcast_tab"
    assert TAB_MAP.get("/nowcast") == "quantamental_tab"

    page = display_page("/nfp-nowcast")
    assert page is not None
    assert "nfp-point-forecast-kpi" in str(page)


def test_unavailable_data_graceful_degradation():
    """Verify Zero-Mock Policy returns DataStatus.UNAVAILABLE alert when live data is missing."""
    with patch(
        "src.dash_app.tabs.nfp_nowcast_tab.fetch_nfp_macro_features",
        return_value=pd.DataFrame(),
    ):
        alert, kpi, regime, fan_fig, sec_fig, news_fig, mse_card = update_nfp_nowcast(
            1, "ensemble"
        )

    assert isinstance(alert, dbc.Alert)
    assert "DataStatus.UNAVAILABLE" in str(alert)
    assert isinstance(fan_fig, go.Figure)
    assert isinstance(sec_fig, go.Figure)
    assert isinstance(news_fig, go.Figure)


def test_nowcast_pipeline_callback_outputs():
    """Verify full pipeline callback produces valid figures, KPI cards, and validation metrics."""
    dates = pd.date_range("2018-01-01", periods=66, freq="MS")
    n = len(dates)
    idx_vec = np.linspace(-1.0, 1.0, n)
    sample_df = pd.DataFrame(
        {
            "target_date": [d.date() for d in dates],
            "release_date": [d.date() for d in dates],
            "claims_ref_week": 220.0 - 15.0 * idx_vec,
            "claims_4w_avg": 222.0 - 14.0 * idx_vec,
            "adp_change": 180.0 + 25.0 * idx_vec,
            "philly_fed_emp": 5.0 + 4.0 * idx_vec,
            "cpi_core_mom": 0.25 + 0.05 * idx_vec,
            "ppi_mom": 0.20 + 0.08 * idx_vec,
            "breakeven_10y": 2.30 + 0.10 * idx_vec,
            "beveridge_ratio_vu": 1.25 + 0.15 * idx_vec,
            "census_business_apps": 400000.0 + 5000.0 * idx_vec,
            "actual_nfp_first_print": 185.0 + 30.0 * idx_vec,
            "actual_goods_first_print": 28.0 + 5.0 * idx_vec,
            "actual_services_first_print": 135.0 + 22.0 * idx_vec,
            "actual_gov_first_print": 22.0 + 3.0 * idx_vec,
            "consensus_median": 180.0 + 25.0 * idx_vec,
            "consensus_std": np.full(n, 20.0),
        },
        index=dates,
    )

    with patch(
        "src.dash_app.tabs.nfp_nowcast_tab.fetch_nfp_macro_features",
        return_value=sample_df,
    ):
        alert, kpi, regime, fan_fig, sec_fig, news_fig, mse_card = update_nfp_nowcast(
            1, "ensemble"
        )

    assert alert is None or (isinstance(alert, dbc.Alert) and "UNAVAILABLE" not in str(alert))
    assert isinstance(fan_fig, go.Figure) and len(fan_fig.data) >= 2
    assert isinstance(sec_fig, go.Figure) and len(sec_fig.data) >= 1
    assert isinstance(news_fig, go.Figure) and len(news_fig.data) >= 1
    assert "MSE" in str(mse_card)
    assert "PBO" in str(mse_card)
    assert "Regime" in str(regime) or "Stagflationary" in str(regime) or "Reflationary" in str(regime) or "Goldilocks" in str(regime) or "Disinflationary" in str(regime)
