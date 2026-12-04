"""Unit tests for NFP Nowcasting & Calibration Tearsheet Dash UI Tab.

Tests cover:
- Fast cold layout rendering with all required institutional component IDs
- Router registration at /nfp-nowcast, SIDEBAR_GROUPS entry, and page doc banner metadata
- Zero-Mock graceful degradation returning DataStatus.UNAVAILABLE alert on empty data
- Full callback execution rendering release banner, fan chart, sectoral bars, news timeline,
  MSE card, regime badge, cross-model/regime matrix, and live PIT inputs telemetry table
- Regime switching ("post_covid" vs "full_10y"), live FRED refresh toggle, and PIT AHE/JOLTS cutoffs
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
from src.dash_app.components.page_doc_banner import render_page_doc_banner
from src.dash_app.layout import SIDEBAR_GROUPS
from src.dash_app.router import TAB_MAP, display_page
from src.dash_app.tabs.nfp_nowcast_tab import (
    _build_regime_badge_content,
    _compute_inflation_linkage,
    _extract_sector_targets,
    layout,
    render_nfp_nowcast_layout,
    update_nfp_nowcast,
)
from src.data.macro_nfp_fetcher import get_bls_survey_reference_week, get_nfp_release_date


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
        "nfp-regime-select",
        "nfp-force-refresh-check",
        "nfp-alfred-vintage-check",
        "nfp-shock-override",
        "nfp-release-banner",
        "nfp-model-matrix-table",
        "nfp-inputs-telemetry-table",
    ]
    for cid in required_ids:
        assert cid in layout_str, f"Missing component ID: {cid}"


def test_router_sidebar_and_doc_banner_nfp_nowcast():
    """Verify /nfp-nowcast is registered in TAB_MAP, SIDEBAR_GROUPS macro, and page_metadata."""
    assert "/nfp-nowcast" in TAB_MAP
    assert TAB_MAP["/nfp-nowcast"] == "nfp_nowcast_tab"
    assert TAB_MAP.get("/nowcast") == "quantamental_tab"

    macro_group = next(g for g in SIDEBAR_GROUPS if g["value"] == "macro")
    macro_hrefs = [href for _, href, _ in macro_group["links"]]
    assert "/nfp-nowcast" in macro_hrefs

    banner = render_page_doc_banner("/nfp-nowcast")
    assert banner is not None
    assert "NFP Nowcast & Calibration" in str(banner)

    page = display_page("/nfp-nowcast")
    assert page is not None
    assert "nfp-point-forecast-kpi" in str(page)


def test_unavailable_data_graceful_degradation():
    """Verify Zero-Mock Policy returns DataStatus.UNAVAILABLE alert when live data is missing."""
    with patch(
        "src.dash_app.tabs.nfp_nowcast_tab.fetch_nfp_macro_features",
        return_value=pd.DataFrame(),
    ):
        alert, banner, kpi, regime, fan_fig, sec_fig, news_fig, mse_card, matrix_tbl, inputs_tbl = update_nfp_nowcast(
            1, "ensemble"
        )

    assert isinstance(alert, dbc.Alert)
    assert "DataStatus.UNAVAILABLE" in str(alert)
    assert isinstance(fan_fig, go.Figure)
    assert isinstance(sec_fig, go.Figure)
    assert isinstance(news_fig, go.Figure)
    assert "Unavailable" in str(kpi) or "empty" in str(mse_card).lower()
    assert matrix_tbl is not None
    assert inputs_tbl is not None


def test_nowcast_pipeline_callback_outputs():
    """Verify full pipeline callback produces valid figures, KPI cards, banner, matrix, and inputs table."""
    sample_df = _sample_macro_frame(all_none_consensus=False)
    sample_df["wages_mom"] = 0.45

    with patch(
        "src.dash_app.tabs.nfp_nowcast_tab.fetch_nfp_macro_features",
        return_value=sample_df,
    ):
        alert, banner, kpi, regime, fan_fig, sec_fig, news_fig, mse_card, matrix_tbl, inputs_tbl = update_nfp_nowcast(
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

    matrix_str = str(matrix_tbl)
    for model_lbl in ("Dual-Track Ensemble", "ElasticNet Shrinkage", "Dynamic Factor (DFM)", "Bottom-Up 3-Sector"):
        assert model_lbl in matrix_str
    assert "Alt Regime Ensemble" in matrix_str

    inputs_str = str(inputs_tbl)
    for field_lbl in ("Initial Claims", "Philly Fed", "10Y Breakeven", "Core CPI", "Beveridge", "Real Wage"):
        assert field_lbl in inputs_str
    assert banner is not None


def test_regime_switching_post_covid_vs_full_10y_and_release_banner():
    """Verify post_covid vs full_10y yields distinct training sample sizes and accurate release banner."""
    sample_df = _sample_macro_frame(n_months=66, all_none_consensus=False)
    sample_df["wages_mom"] = 0.45
    # Mark final month (2023-06-01) as upcoming unreleased print with ADP pending
    sample_df.iloc[-1, sample_df.columns.get_loc("actual_nfp_first_print")] = np.nan
    sample_df.iloc[-1, sample_df.columns.get_loc("adp_change")] = np.nan

    with patch(
        "src.dash_app.tabs.nfp_nowcast_tab.fetch_nfp_macro_features",
        return_value=sample_df,
    ):
        out_post = update_nfp_nowcast(1, "ensemble", "post_covid", [])
        out_10y = update_nfp_nowcast(1, "ensemble", "full_10y", [])

    banner_post, matrix_post, inputs_post = out_post[1], out_post[8], out_post[9]
    banner_10y, matrix_10y = out_10y[1], out_10y[8]

    # 2018-01..2023-05 has 65 released months, 2021-01..2023-05 has 29 released months
    assert "n=29" in str(matrix_post)
    assert "Alt Regime Ensemble: 10Y Full Cycle 2016+ (n=65)" in str(matrix_post)
    assert "n=65" in str(matrix_10y)
    assert "Alt Regime Ensemble: Post-COVID 2021+ (n=29)" in str(matrix_10y)

    # Check exact BLS survey ref week, official release date, last print, and 6M avg in banner
    ref_sat = get_bls_survey_reference_week(2023, 6)
    rel_dt = get_nfp_release_date(2023, 6)
    released = sample_df["actual_nfp_first_print"].dropna()
    last_print = float(released.iloc[-1])
    avg_6m = float(released.tail(6).mean())

    banner_str = str(banner_post)
    assert ref_sat.isoformat() in banner_str
    assert f"{rel_dt.isoformat()} 08:30 ET" in banner_str
    assert f"{last_print:+.1f}k" in banner_str
    assert f"{avg_6m:+.1f}k" in banner_str
    assert "ADP Pending" in banner_str
    assert "Pending/N/A" in str(inputs_post)
    assert banner_10y is not None


def test_post_covid_fallback_on_pre_2021_frame_and_live_refresh_flag():
    """Verify post_covid falls back cleanly on pre-2021 frames and refresh toggle sets use_cache=False."""
    dates = pd.date_range("2016-01-01", periods=36, freq="MS")
    pre21_df = _sample_macro_frame(n_months=36, all_none_consensus=True)
    pre21_df.index = dates
    pre21_df["target_date"] = [d.date() for d in dates]

    with (
        patch("src.dash_app.tabs.nfp_nowcast_tab.fetch_nfp_macro_features", return_value=pre21_df) as mock_feat,
        patch("src.dash_app.tabs.nfp_nowcast_tab.fetch_fred_series", return_value=pd.Series(dtype=float)) as mock_fred,
    ):
        out = update_nfp_nowcast(1, "ensemble", "post_covid", ["refresh"])

    assert out[0] is None
    assert "n=36" in str(out[8])
    assert mock_feat.call_args.kwargs.get("use_cache") is False
    assert any(c.kwargs.get("use_cache") is False for c in mock_fred.call_args_list)


def test_all_none_consensus_and_partial_sectoral_nans():
    """Verify real fetch_nfp_macro_features shape (consensus=None, partial sectoral NaNs) runs cleanly."""
    sample_df = _sample_macro_frame(all_none_consensus=True)
    sample_df.iloc[-2:, sample_df.columns.get_loc("actual_goods_first_print")] = np.nan

    ahe_dates = pd.date_range("2018-01-01", periods=66, freq="MS")
    ahe_series = pd.Series(np.linspace(27.0, 35.0, 66), index=ahe_dates)

    with (
        patch("src.dash_app.tabs.nfp_nowcast_tab.fetch_nfp_macro_features", return_value=sample_df),
        patch("src.dash_app.tabs.nfp_nowcast_tab.fetch_fred_series", return_value=ahe_series),
    ):
        alert, _, kpi, regime, _, _, _, mse_card, _, _ = update_nfp_nowcast(1, "ensemble")

    assert alert is None
    assert "No active consensus" in str(kpi)
    assert "Cons MSE" not in str(mse_card)
    assert "1.35" in str(regime)
    assert "+0.00%" not in str(regime)


def test_partial_none_consensus_handled_in_walk_forward():
    """Verify mixed None and numeric consensus_median runs cleanly and renders Cons MSE."""
    sample_df = _sample_macro_frame(all_none_consensus=False)
    sample_df["wages_mom"] = 0.45
    sample_df.iloc[:40, sample_df.columns.get_loc("consensus_median")] = None

    with patch(
        "src.dash_app.tabs.nfp_nowcast_tab.fetch_nfp_macro_features",
        return_value=sample_df,
    ):
        alert, _, kpi, _, _, _, _, mse_card, _, _ = update_nfp_nowcast(1, "ensemble")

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

    for col in [
        "actual_nfp_first_print",
        "actual_goods_first_print",
        "actual_services_first_print",
        "actual_gov_first_print",
    ]:
        sample_df.iloc[-2:, sample_df.columns.get_loc(col)] = np.nan

    sample_df.iloc[-2, sample_df.columns.get_loc("consensus_median")] = 195.0
    sample_df.iloc[-1, sample_df.columns.get_loc("consensus_median")] = 999.0

    captured_as_of = []
    orig_linkage = _compute_inflation_linkage

    def _spy_linkage(df, as_of_ts=None, use_cache=True):
        captured_as_of.append(as_of_ts)
        return orig_linkage(df, as_of_ts=as_of_ts, use_cache=use_cache)

    with (
        patch("src.dash_app.tabs.nfp_nowcast_tab.fetch_nfp_macro_features", return_value=sample_df),
        patch("src.dash_app.tabs.nfp_nowcast_tab._compute_inflation_linkage", side_effect=_spy_linkage),
    ):
        alert, _, kpi, _, fan_fig, _, _, _, _, _ = update_nfp_nowcast(1, "ensemble")

    assert alert is None
    latest_trace = [t for t in fan_fig.data if t.name == "Latest Point Nowcast"][0]
    assert pd.Timestamp(latest_trace.x[0]) == pd.Timestamp("2026-11-01")
    assert captured_as_of == [pd.Timestamp("2026-11-01")]
    m = re.search(r"Whisper vs Cons:\s*([+-]?\d+(?:\.\d+)?)k", str(kpi))
    assert m is not None
    assert abs(float(m.group(1))) < 100.0

    sample_df["beveridge_ratio_vu"] = np.nan
    jolts_s = pd.Series([7500.0, 15000.0], index=pd.to_datetime(["2026-09-01", "2026-10-01"]))
    unemp_s = pd.Series([7000.0, 5000.0], index=pd.to_datetime(["2026-09-01", "2026-10-01"]))
    with patch(
        "src.dash_app.tabs.nfp_nowcast_tab.fetch_fred_series",
        side_effect=lambda sid: jolts_s if sid == "JTSJOL" else unemp_s,
    ):
        linkage = _compute_inflation_linkage(sample_df, as_of_ts=pd.Timestamp("2026-11-01"))
    assert linkage.beveridge_ratio_vu == pytest.approx(7500.0 / 7000.0)


def test_alfred_vintage_toggle_and_exogenous_shock_override():
    """Verify ALFRED first-print flag forwards to fetcher and shock override shifts nowcast 1-for-1."""
    sample_df = _sample_macro_frame(n_months=66, all_none_consensus=False)
    sample_df["wages_mom"] = 0.45

    with patch(
        "src.dash_app.tabs.nfp_nowcast_tab.fetch_nfp_macro_features",
        return_value=sample_df,
    ) as mock_feat:
        base_out = update_nfp_nowcast(1, "ensemble", "post_covid", [], None, [], None)
        shock_out = update_nfp_nowcast(1, "ensemble", "post_covid", [], None, ["alfred"], -40.0)

    assert mock_feat.call_args.kwargs.get("use_first_print_vintages") is True
    assert "ALFRED" in str(shock_out[1])

    m_base = re.search(r"([+-]?\d+(?:\.\d+)?)k", str(base_out[2]))
    m_shock = re.search(r"([+-]?\d+(?:\.\d+)?)k", str(shock_out[2]))
    assert m_base is not None and m_shock is not None
    assert float(m_shock.group(1)) == pytest.approx(float(m_base.group(1)) - 40.0, abs=0.2)
    assert "Strike / Weather / Gov Shock" in str(shock_out[6].to_dict())
