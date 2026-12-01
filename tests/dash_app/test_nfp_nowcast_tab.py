"""Unit tests for NFP Nowcasting & Calibration Tearsheet Dash UI Tab.

Tests cover:
- Fast cold layout rendering with all required institutional component IDs
- Router registration at /nfp-nowcast without altering existing /nowcast route
- Zero-Mock graceful degradation returning DataStatus.UNAVAILABLE alert on empty data
- Full callback execution rendering fan chart, sectoral bars, news timeline, MSE card, and regime badge
- Fix Round 1: all-None consensus_median handling, partial sectoral NaNs, genuine AHE wages & Beveridge V/U,
  and Real Wage N/A display when wage data is unavailable
"""

import re
import time
from unittest.mock import patch

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest

from src.analytics.engines.macro_inflation_nfp_bridge import InflationLaborLinkage
from src.analytics.engines.nfp_feature_engine import NFPFeatureTransformer
from src.dash_app.router import TAB_MAP, display_page
from src.dash_app.tabs.nfp_nowcast_tab import (
    _build_regime_badge_content,
    _compute_inflation_linkage,
    _extract_sector_targets,
    layout,
    render_nfp_nowcast_layout,
    update_nfp_nowcast,
)


def _sample_macro_frame(n_months: int = 66, all_none_consensus: bool = False) -> pd.DataFrame:
    """Create deterministic sample macro DataFrame for UI pipeline tests."""
    dates = pd.date_range("2018-01-01", periods=n_months, freq="MS")
    idx_vec = np.linspace(-1.0, 1.0, n_months)
    cons_vals = [None] * n_months if all_none_consensus else (180.0 + 25.0 * idx_vec)
    return pd.DataFrame(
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
            "beveridge_ratio_vu": np.full(n_months, 1.35),
            "census_business_apps": 400000.0 + 5000.0 * idx_vec,
            "actual_nfp_first_print": 185.0 + 30.0 * idx_vec,
            "actual_goods_first_print": 28.0 + 5.0 * idx_vec,
            "actual_services_first_print": 135.0 + 22.0 * idx_vec,
            "actual_gov_first_print": 22.0 + 3.0 * idx_vec,
            "consensus_median": cons_vals,
            "consensus_std": [None] * n_months if all_none_consensus else np.full(n_months, 20.0),
        },
        index=dates,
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
    sample_df = _sample_macro_frame(all_none_consensus=False)
    sample_df["wages_mom"] = 0.45

    with patch(
        "src.dash_app.tabs.nfp_nowcast_tab.fetch_nfp_macro_features",
        return_value=sample_df,
    ):
        alert, kpi, regime, fan_fig, sec_fig, news_fig, mse_card = update_nfp_nowcast(
            1, "ensemble"
        )

    assert alert is None
    assert isinstance(fan_fig, go.Figure) and len(fan_fig.data) >= 2
    assert isinstance(sec_fig, go.Figure) and len(sec_fig.data) >= 1
    assert isinstance(news_fig, go.Figure) and len(news_fig.data) >= 1
    assert "MSE" in str(mse_card)
    assert "MAE" in str(mse_card)
    assert "Cons MSE" in str(mse_card)
    assert "PBO" in str(mse_card)
    assert "1.35" in str(regime)


def test_all_none_consensus_and_partial_sectoral_nans():
    """Verify real fetch_nfp_macro_features shape (consensus=None, partial sectoral NaNs) runs cleanly."""
    sample_df = _sample_macro_frame(all_none_consensus=True)
    # Introduce NaN in sectoral targets for last few months
    sample_df.iloc[-2:, sample_df.columns.get_loc("actual_goods_first_print")] = np.nan

    # Mock AHE wage growth series (CES0500000003)
    ahe_dates = pd.date_range("2018-01-01", periods=66, freq="MS")
    ahe_series = pd.Series(np.linspace(27.0, 35.0, 66), index=ahe_dates)

    with (
        patch("src.dash_app.tabs.nfp_nowcast_tab.fetch_nfp_macro_features", return_value=sample_df),
        patch("src.dash_app.tabs.nfp_nowcast_tab.fetch_fred_series", return_value=ahe_series),
    ):
        alert, kpi, regime, fan_fig, sec_fig, news_fig, mse_card = update_nfp_nowcast(
            1, "ensemble"
        )

    assert alert is None
    assert "No active consensus" in str(kpi)
    assert "Cons MSE" not in str(mse_card)
    assert "1.35" in str(regime)  # Beveridge V/U preserved
    assert "+0.00%" not in str(regime)  # Genuine real wage calculated from AHE, not CPI-CPI=0


def test_partial_none_consensus_handled_in_walk_forward():
    """Verify mixed None and numeric consensus_median runs cleanly and renders Cons MSE."""
    sample_df = _sample_macro_frame(all_none_consensus=False)
    sample_df["wages_mom"] = 0.45
    sample_df.iloc[:40, sample_df.columns.get_loc("consensus_median")] = None

    with patch(
        "src.dash_app.tabs.nfp_nowcast_tab.fetch_nfp_macro_features",
        return_value=sample_df,
    ):
        alert, kpi, regime, fan_fig, sec_fig, news_fig, mse_card = update_nfp_nowcast(
            1, "ensemble"
        )

    assert alert is None
    assert "Cons MSE" in str(mse_card)
    assert "Whisper vs Cons" in str(kpi)


def test_compute_inflation_linkage_pit_ahe_cutoff_no_lookahead():
    """Verify AHE CES0500000003 is cut at Month T-1 (prior_m) to prevent simultaneous NFP leakage."""
    sample_df = _sample_macro_frame(all_none_consensus=True)
    ahe_dates = pd.date_range("2018-01-01", periods=66, freq="MS")
    ahe_vals = np.full(66, 30.0)
    ahe_vals[-2] = 30.15  # Month T-1 MoM = +0.50% (cpi_core_mom[-1] = 0.30% -> real = +0.20%)
    ahe_vals[-1] = 60.30  # Month T spike (+100% MoM) released simultaneously -> must be excluded
    ahe_series = pd.Series(ahe_vals, index=ahe_dates)

    with patch("src.dash_app.tabs.nfp_nowcast_tab.fetch_fred_series", return_value=ahe_series):
        linkage = _compute_inflation_linkage(sample_df)

    assert np.isclose(linkage.real_wage_growth, 0.20, atol=1e-4)


def test_compute_inflation_linkage_unavailable_wages_and_nan_vu():
    """Verify missing wage data renders 'Real Wage: N/A' and NaN V/U renders 'Beveridge V/U: N/A'."""
    sample_df = _sample_macro_frame(all_none_consensus=True)

    with patch(
        "src.dash_app.tabs.nfp_nowcast_tab.fetch_fred_series",
        return_value=pd.Series(dtype=float),
    ):
        linkage = _compute_inflation_linkage(sample_df)
        badge = _build_regime_badge_content(linkage)

    assert np.isnan(linkage.real_wage_growth)
    assert "Real Wage: N/A" in str(badge)
    assert "+0.00%" not in str(badge)

    nan_vu_linkage = InflationLaborLinkage(
        real_wage_growth=float("nan"),
        wage_push_inflation_pressure=float("nan"),
        margin_compression_risk=float("nan"),
        breakeven_momentum_zscore=float("nan"),
        beveridge_ratio_vu=float("nan"),
        cleveland_fed_nowcast_cpi_mom=None,
        inflation_regime="Disinflationary",
        consensus_dispersion_iqr=0.0,
        whisper_skew=0.0,
    )
    nan_badge = _build_regime_badge_content(nan_vu_linkage)
    assert "Beveridge V/U: N/A" in str(nan_badge)
    assert "Real Wage: N/A" in str(nan_badge)


def test_extract_sector_targets_guards_empty_and_partial_nans():
    """Verify _extract_sector_targets returns None when any sector has NaNs or empty valid slice."""
    sample_df = _sample_macro_frame(n_months=20, all_none_consensus=True)
    parsed = NFPFeatureTransformer().parse_dataset(sample_df)
    valid_mask = parsed.target_total.notna()
    assert _extract_sector_targets(parsed, valid_mask) is not None

    empty_mask = pd.Series(False, index=sample_df.index)
    assert _extract_sector_targets(parsed, empty_mask) is None

    sample_df.iloc[-1, sample_df.columns.get_loc("actual_gov_first_print")] = np.nan
    parsed_nan = NFPFeatureTransformer().parse_dataset(sample_df)
    assert _extract_sector_targets(parsed_nan, parsed_nan.target_total.notna()) is None


def test_pipeline_forecasts_first_unreleased_month_and_pit_linkage():
    """Verify pipeline forecasts first unreleased month (Nov) rather than trailing Dec and aligns linkage."""
    sample_df = _sample_macro_frame(n_months=66, all_none_consensus=False)
    dates = pd.date_range("2021-07-01", periods=66, freq="MS")
    sample_df.index = dates
    sample_df["target_date"] = [d.date() for d in dates]
    sample_df["wages_mom"] = 0.45

    # Mark last two months (Nov & Dec 2026) as unreleased
    for col in [
        "actual_nfp_first_print",
        "actual_goods_first_print",
        "actual_services_first_print",
        "actual_gov_first_print",
    ]:
        sample_df.iloc[-2:, sample_df.columns.get_loc(col)] = np.nan

    sample_df.iloc[-2, sample_df.columns.get_loc("consensus_median")] = 195.0  # Nov consensus
    sample_df.iloc[-1, sample_df.columns.get_loc("consensus_median")] = 999.0  # Dec consensus

    captured_as_of = []
    orig_linkage = _compute_inflation_linkage

    def _spy_linkage(df, as_of_ts=None):
        captured_as_of.append(as_of_ts)
        return orig_linkage(df, as_of_ts=as_of_ts)

    with (
        patch("src.dash_app.tabs.nfp_nowcast_tab.fetch_nfp_macro_features", return_value=sample_df),
        patch("src.dash_app.tabs.nfp_nowcast_tab._compute_inflation_linkage", side_effect=_spy_linkage),
    ):
        alert, kpi, regime, fan_fig, sec_fig, news_fig, mse_card = update_nfp_nowcast(1, "ensemble")

    assert alert is None
    latest_trace = [t for t in fan_fig.data if t.name == "Latest Point Nowcast"][0]
    assert pd.Timestamp(latest_trace.x[0]) == pd.Timestamp("2026-11-01")
    assert captured_as_of == [pd.Timestamp("2026-11-01")]
    m = re.search(r"Whisper vs Cons:\s*([+-]?\d+(?:\.\d+)?)k", str(kpi))
    assert m is not None
    assert abs(float(m.group(1))) < 100.0  # Used Nov consensus (195k), not Dec consensus (999k)

    # Verify JOLTS / UNEMPLOY fallback uses prior_2m (2026-09-01) when as_of_ts = 2026-11-01
    sample_df["beveridge_ratio_vu"] = np.nan
    jolts_s = pd.Series([7500.0, 15000.0], index=pd.to_datetime(["2026-09-01", "2026-10-01"]))
    unemp_s = pd.Series([7000.0, 5000.0], index=pd.to_datetime(["2026-09-01", "2026-10-01"]))
    with patch(
        "src.dash_app.tabs.nfp_nowcast_tab.fetch_fred_series",
        side_effect=lambda sid: jolts_s if sid == "JTSJOL" else unemp_s,
    ):
        linkage = _compute_inflation_linkage(sample_df, as_of_ts=pd.Timestamp("2026-11-01"))
    assert linkage.beveridge_ratio_vu == pytest.approx(7500.0 / 7000.0)
