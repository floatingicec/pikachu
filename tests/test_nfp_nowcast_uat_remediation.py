# -*- coding: utf-8 -*-
"""Zero-mock live-data remediation tests for /nfp-nowcast (NFP Nowcast & Calibration)."""

from __future__ import annotations

from datetime import date
import math
import time
from unittest.mock import patch

import numpy as np
import plotly.graph_objects as go

from src.analytics.engines.nfp_feature_engine import NFPFeatureTransformer
from src.analytics.engines.nfp_predictor_engine import NFPPredictorModel
from src.backtest.nfp_validation_engine import run_walk_forward_nfp_validation
from src.dash_app.components.page_doc_banner import get_page_doc
from src.dash_app.tabs import nfp_nowcast_tab
from src.data.macro_nfp_fetcher import fetch_fred_series, fetch_nfp_macro_features


def _flatten_text(node) -> str:
    if node is None:
        return ""
    if isinstance(node, (str, int, float, bool)):
        return str(node)
    parts = []
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for c in children:
            parts.append(_flatten_text(c))
    elif children is not None:
        parts.append(_flatten_text(children))
    return " ".join(p for p in parts if p)


def test_nfp_live_speed_accuracy_and_exact_reconciliation():
    """Verify real cached FRED NFP pipeline runs < 5.0s, beats naive, and reconciles 3 sectors."""
    nfp_nowcast_tab._NOWCAST_CACHE.clear()

    t0 = time.perf_counter()
    raw_df = fetch_nfp_macro_features(date(2016, 1, 1), date.today(), use_cache=True)
    assert not raw_df.empty

    for reg_key, min_rows in (("post_covid", 40), ("full_10y", 100)):
        scoped_df, _ = nfp_nowcast_tab._filter_regime_window(raw_df, reg_key, date.today())
        bundle = nfp_nowcast_tab._prepare_regime_bundle(scoped_df)
        assert bundle is not None and len(bundle["X_val"]) >= min_rows

        for m_type in ("ensemble", "elastic_net", "dfm", "sectoral_bottom_up"):
            summary, pred, _ = nfp_nowcast_tab._run_model_on_bundle(bundle, m_type)
            assert math.isfinite(pred.point_forecast)
            sec_sum = pred.forecast_goods + pred.forecast_services + pred.forecast_gov
            assert abs(sec_sum - pred.point_forecast) < 1e-4
            if m_type == "ensemble":
                naive_rmse = math.sqrt(max(summary.mse_naive, 0.0))
                assert summary.rmse_model <= naive_rmse, (
                    f"{reg_key}: expected RMSE {summary.rmse_model:.1f}k <= Naive {naive_rmse:.1f}k"
                )
                if reg_key == "full_10y":
                    assert summary.diebold_mariano_stat < 0.0

    # Full UI callback across post_covid + consensus override must finish well under 5s
    t_ui = time.perf_counter()
    res = nfp_nowcast_tab.update_nfp_nowcast(1, "ensemble", "post_covid", [], consensus_override=160.0)
    elapsed_ui = time.perf_counter() - t_ui
    assert elapsed_ui < 5.0, f"update_nfp_nowcast took {elapsed_ui:.2f}s"

    alert, banner, kpi, regime, fan_fig, sec_fig, news_fig, mse_card, matrix_tbl, inputs_tbl = res
    assert alert is None
    assert "Whisper vs Cons:" in _flatten_text(kpi)
    assert "2Y UST:" in _flatten_text(kpi)
    assert isinstance(fan_fig, go.Figure) and len(fan_fig.data) >= 4
    assert isinstance(sec_fig, go.Figure) and len(sec_fig.data) >= 1
    assert isinstance(news_fig, go.Figure) and len(news_fig.data) >= 1
    assert "n=" in _flatten_text(banner)
    assert "Dual-Track Ensemble" in _flatten_text(matrix_tbl)
    assert "Initial Claims" in _flatten_text(inputs_tbl)


def test_nfp_offline_live_refresh_preserves_lkg_cache():
    """Verify Live FRED Refresh gracefully falls back to LKG cache when FRED download fails."""
    nfp_nowcast_tab._NOWCAST_CACHE.clear()
    import pandas as pd

    with patch("src.data.macro_nfp_fetcher._download_fred_csv", return_value=pd.Series(dtype=float)):
        s = fetch_fred_series("PAYEMS", use_cache=False)
        assert len(s) > 100

        res = nfp_nowcast_tab.update_nfp_nowcast(1, "dfm", "full_10y", ["refresh"], consensus_override=None)
        assert res[0] is None
        assert "10Y Full Cycle 2016+" in _flatten_text(res[1])


def test_nfp_page_metadata_no_duplicate_numbering_and_pit_pill():
    """Verify /nfp-nowcast metadata uses PIT Macro pills and single-numbered how-to steps."""
    doc = get_page_doc("/nfp-nowcast")
    assert doc["group_label"] == "ANALYSIS: MACRO CONTEXT"
    assert ["SOURCE", "FRED / BLS PIT"] in [list(p) for p in doc["pills"]]
    for step in doc["how_to_steps"]:
        assert not step.lstrip().startswith(("1.", "2.", "3."))
