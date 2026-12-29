# -*- coding: utf-8 -*-
"""Regression tests for inflation target-band scoring, TW enrichment, and APAC quadrant tab."""

from __future__ import annotations

import ast
import datetime as dt
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import dash
import pandas as pd
from plotly.utils import PlotlyJSONEncoder

from src.data.access.types import DataResult, DataStatus

REPO_ROOT = Path(__file__).resolve().parents[2]


def _dump(node) -> str:
    return json.dumps(node, cls=PlotlyJSONEncoder, ensure_ascii=False)


def _walk_no_update(node, path="root"):
    assert node is not dash.no_update, f"dash.no_update leaked into children at {path}"
    if isinstance(node, (list, tuple)):
        for i, item in enumerate(node):
            _walk_no_update(item, f"{path}[{i}]")
    elif hasattr(node, "children"):
        _walk_no_update(node.children, f"{path}.{type(node).__name__}")


def test_inflation_target_band_scoring_and_null_directionality_preserved():
    from src.strategies.macro_scoring import (
        MacroScoringEngine,
        compute_metric_score,
        score_inflation_target_deviation,
    )

    # Preserve existing contract for directionality=None inside compute_metric_score
    s_none, sent_none = compute_metric_score(pd.Series([1.0, 2.0, 5.0]), directionality=None)
    assert s_none == 50.0 and sent_none == "neutral"

    # Goldilocks on-target scores strictly beat overheating & near-deflation
    assert score_inflation_target_deviation(2.0, "SG") > score_inflation_target_deviation(6.17, "IN")
    assert score_inflation_target_deviation(2.5, "ID") > score_inflation_target_deviation(5.40, "PH")
    assert score_inflation_target_deviation(2.0, "JP") > score_inflation_target_deviation(0.60, "CN")
    assert score_inflation_target_deviation(2.0, "JP") > score_inflation_target_deviation(-0.13, "TH")

    panel = {
        "SG": pd.DataFrame([{"country_code": "SG", "angle": "CPI", "indicator_code": "CPI_Y", "value": 1.9}]),
        "IN": pd.DataFrame([{"country_code": "IN", "angle": "CPI", "indicator_code": "CPI_Y", "value": 6.17}]),
        "CN": pd.DataFrame([{"country_code": "CN", "angle": "CPI", "indicator_code": "CPI_Y", "value": 0.60}]),
        "PH": pd.DataFrame([{"country_code": "PH", "angle": "CPI", "indicator_code": "CPI_Y", "value": 5.40}]),
    }
    scores = MacroScoringEngine().compute_scores(panel, countries=list(panel))
    cpi_vals = {cc: scores[cc].scores["CPI"].score for cc in panel}
    assert len(set(round(v, 2) for v in cpi_vals.values())) == 4
    assert all(v != 50.0 for v in cpi_vals.values())


def test_enrich_raw_data_fills_taiwan_and_refreshes_stale_cpi():
    from src.strategies.macro_runner import enrich_raw_data_from_taylor_inputs

    raw = {
        "CN": pd.DataFrame([
            {"country_code": "CN", "report_date": dt.date(2025, 12, 31), "angle": "CPI", "indicator_code": "CPI_Y", "metric_name": "CPI", "metric_value": 0.06, "source": "WorldBank"},
            {"country_code": "CN", "report_date": dt.date(2025, 12, 31), "angle": "GROWTH", "indicator_code": "NGDP_R_K", "metric_name": "GDP", "metric_value": 4.96, "source": "WorldBank"},
        ]),
    }
    taylor = pd.DataFrame([
        {"country_code": "CN", "report_date": dt.date(2026, 12, 29), "inflation": 0.60, "output_gap": -0.09, "policy_rate": 1.39},
        {"country_code": "TW", "report_date": dt.date(2026, 12, 29), "inflation": 2.53, "output_gap": 3.00, "policy_rate": 1.73},
    ])
    out = enrich_raw_data_from_taylor_inputs(raw, taylor_df=taylor)
    assert "TW" in out
    assert set(out["TW"]["indicator_code"]) == {"CPI_Y", "OUTPUT_GAP"}
    cn_cpi = out["CN"][out["CN"]["angle"] == "CPI"]
    assert float(cn_cpi.sort_values("report_date")["value"].iloc[-1]) == 0.60
    # CN already has GROWTH rows, so OUTPUT_GAP should NOT be duplicated
    assert "OUTPUT_GAP" not in set(out["CN"]["indicator_code"])

    # Empty taylor_df returns untouched copy without inventing rows
    out_empty = enrich_raw_data_from_taylor_inputs(raw, taylor_df=pd.DataFrame())
    assert "TW" not in out_empty


def test_apac_growth_inflation_tab_renders_filters_and_fails_closed():
    from src.dash_app.tabs import macro_scoring_tab as ms

    layout_json = _dump(ms.layout())
    assert "tab-apac-growth-inflation" in layout_json

    fake_taylor = pd.DataFrame([
        {"country_code": "CN", "report_date": "2026-12-29", "inflation": 0.60, "output_gap": -0.09, "policy_rate": 1.39},
        {"country_code": "IN", "report_date": "2026-12-29", "inflation": 6.17, "output_gap": 0.75, "policy_rate": 6.00},
        {"country_code": "SG", "report_date": "2026-12-28", "inflation": 1.90, "output_gap": 1.81, "policy_rate": 1.97},
        {"country_code": "TW", "report_date": "2026-12-29", "inflation": 2.53, "output_gap": 3.00, "policy_rate": 1.73},
        {"country_code": "US", "report_date": "2026-12-29", "inflation": 3.80, "output_gap": 0.40, "policy_rate": 4.13},
    ])
    fake_scores = pd.DataFrame([
        {"country_code": "CN", "report_date": "2026-12-30", "growth_score": 68.1, "inflation_score": 39.3, "composite_score": 62.9},
        {"country_code": "IN", "report_date": "2026-12-30", "growth_score": 94.5, "inflation_score": 46.6, "composite_score": 61.1},
        {"country_code": "SG", "report_date": "2026-12-30", "growth_score": 78.0, "inflation_score": 87.3, "composite_score": 73.5},
        {"country_code": "TW", "report_date": "2026-12-30", "growth_score": 67.7, "inflation_score": 75.9, "composite_score": 71.8},
        {"country_code": "US", "report_date": "2026-12-30", "growth_score": 41.8, "inflation_score": 42.0, "composite_score": 35.6},
    ])

    def _mock_load(ds_id, filters=None):
        df = fake_taylor if ds_id == "macro.taylor.inputs.latest_all" else fake_scores
        return DataResult(data=df, status=DataStatus.VALID, source="test", retrieved_at=dt.datetime.now(dt.timezone.utc))

    mock_dao = MagicMock()
    mock_dao.datasets.load.side_effect = _mock_load
    with patch.object(ms, "dao", mock_dao):
        tab_tree = ms.render_tab_content("tab-apac-growth-inflation", None)
        _walk_no_update(tab_tree, "tab-apac-growth-inflation")
        s = _dump(tab_tree)
        assert "apac-gi-quadrant-fig" in s
        assert "apac-gi-cpi-fig" in s
        assert "apac-gi-grid" in s
        assert "TW" in s and "US" not in s  # default APAC excludes US

        em_out = ms.update_apac_growth_inflation("EM_ASIA", "growth_score", None)
        _walk_no_update(em_out, "em_out")
        em_s = _dump(em_out)
        assert "Growth Score" in em_s
        assert "CN" in em_s and "IN" in em_s and "SG" not in em_s

        gl_out = ms.update_apac_growth_inflation("GLOBAL", "output_gap", None)
        assert "US" in _dump(gl_out)

    mock_fail = MagicMock()
    mock_fail.datasets.load.side_effect = RuntimeError("db offline")
    with patch.object(ms, "dao", mock_fail):
        unavail = ms.update_apac_growth_inflation("APAC", "output_gap", None)
        assert "DataStatus.UNAVAILABLE" in _dump(unavail)


def test_new_macro_functions_ast_max_50_lines():
    checks = [
        ("src/strategies/macro_scoring.py", ("score_inflation_target_deviation", "_score_peer_group")),
        ("src/strategies/macro_runner.py", ("_taylor_row_enrichment_records", "enrich_raw_data_from_taylor_inputs", "recompute_scores_from_db")),
        (
            "src/dash_app/tabs/macro_scoring_tab.py",
            (
                "_classify_growth_inflation_quadrant",
                "_load_apac_scores_lookup",
                "_load_apac_growth_inflation_frame",
                "_filter_apac_scope",
                "_build_apac_quadrant_fig",
                "_build_apac_cpi_real_rate_fig",
                "_build_apac_kpi_row",
                "_render_apac_growth_inflation_output",
                "_render_apac_growth_inflation_tab",
                "update_apac_growth_inflation",
            ),
        ),
    ]
    for rel, names in checks:
        path = REPO_ROOT / rel
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        found = {
            n.name: (n.end_lineno or n.lineno) - n.lineno + 1
            for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef) and n.name in names
        }
        missing = [nm for nm in names if nm not in found]
        assert not missing, f"Missing in {rel}: {missing}"
        over = [f"{nm}={ln}" for nm, ln in found.items() if ln > 50]
        assert not over, f"Over 50 lines in {rel}: {over}"
