# -*- coding: utf-8 -*-
"""Comprehensive UAT & Regression Suite for Rates Analytics (/rates — all 11 sub-tabs)."""

from __future__ import annotations

import json
import time
from typing import Any, List

import plotly.utils
import pytest

from src.dash_app.tabs import rates_tab
from src.pricing.rates.live_curve_loader import clear_rate_curve_cache, fetch_live_rates_curves
from src.risk.taylor_rule_engine import TaylorRuleEngine


@pytest.fixture(autouse=True)
def mock_sql_engines():
    """Allow genuine read-only MariaDB queries in this live UAT suite (issue writes remain sandboxed)."""
    yield


def _walk_components(node: Any) -> List[Any]:
    out = []
    if node is None:
        return out
    if isinstance(node, (list, tuple)):
        for item in node:
            out.extend(_walk_components(item))
        return out
    out.append(node)
    children = getattr(node, "children", None)
    if children is not None:
        out.extend(_walk_components(children))
    return out


def _collect_graphs(node: Any) -> List[Any]:
    return [c for c in _walk_components(node) if type(c).__name__ == "Graph"]


def _strict_json(node: Any) -> str:
    return json.dumps(node, cls=plotly.utils.PlotlyJSONEncoder, allow_nan=False)


def test_rates_cold_layout_latency_and_strict_json():
    t0 = time.perf_counter()
    lay = rates_tab.layout()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert lay is not None
    assert elapsed_ms < 50.0, f"Cold rates_tab.layout() too slow: {elapsed_ms:.1f}ms"
    payload = _strict_json(lay)
    assert "rates-tabs" in payload


def test_live_curve_loader_includes_inr_and_warm_cache_fast():
    clear_rate_curve_cache()
    c1 = fetch_live_rates_curves(
        ["USD", "EUR", "SGD", "KRW", "INR", "JPY", "GBP", "CNH", "HKD", "THB"],
        include_live_bbg=False,
    )
    assert "INR" in c1, f"INR missing from live curves: {sorted(c1.keys())}"
    assert "USD" in c1 and "SGD" in c1 and "KRW" in c1
    assert 3.0 < c1["INR"]["5Y"] < 12.0

    # Second call must hit 300s TTL cache even though THB has no anchors
    t0 = time.perf_counter()
    c2 = fetch_live_rates_curves(
        ["USD", "EUR", "SGD", "KRW", "INR", "JPY", "GBP", "CNH", "HKD", "THB"],
        include_live_bbg=False,
    )
    warm_ms = (time.perf_counter() - t0) * 1000.0
    assert c2 == c1
    assert warm_ms < 50.0, f"Warm curve cache miss ({warm_ms:.1f}ms)"


@pytest.mark.parametrize(
    "tab_id,min_graphs",
    [
        ("tab-irs", 3),
        ("tab-swaptions", 2),
        ("tab-inflation", 1),
        ("tab-bond", 1),
        ("tab-cb", 2),
        ("tab-cycle", 2),
        ("tab-taylor", 1),
        ("tab-rolldown", 1),
        ("tab-pca-rv", 2),
        ("tab-em-factor", 2),
        ("tab-butterflies", 1),
        ("tab-fixing-predictor", 0),
    ],
)
def test_all_eleven_rates_subtabs_render_live_and_strict_json(tab_id, min_graphs):
    comp = rates_tab.render_rates_content(tab_id)
    assert comp is not None
    payload = _strict_json(comp)

    assert "DataStatus.UNAVAILABLE" not in payload, f"{tab_id} emitted DataStatus.UNAVAILABLE"
    assert "CycleRegimeSnapshot(" not in payload, f"{tab_id} leaked raw dataclass repr"
    assert "Macro Data Unavailable" not in payload, f"{tab_id} emitted stale macro alert"

    graphs = _collect_graphs(comp)
    populated = [g for g in graphs if getattr(g, "figure", None) is not None and len(getattr(g.figure, "data", ())) > 0]
    assert len(populated) >= min_graphs, (
        f"{tab_id}: expected >= {min_graphs} populated Plotly graphs, found {len(populated)}; preview={payload[:300]}"
    )


def test_warm_rolldown_and_butterfly_tab_switches_under_one_second():
    # Prime cache
    rates_tab.render_rates_content("tab-rolldown")

    t0 = time.perf_counter()
    rd = rates_tab.render_rates_content("tab-rolldown")
    t_rd = time.perf_counter() - t0

    t1 = time.perf_counter()
    bf = rates_tab.render_rates_content("tab-butterflies")
    t_bf = time.perf_counter() - t1

    assert rd is not None and bf is not None
    assert t_rd < 1.0, f"Warm tab-rolldown too slow: {t_rd:.2f}s"
    assert t_bf < 1.0, f"Warm tab-butterflies too slow: {t_bf:.2f}s"


@pytest.mark.parametrize("source", ["SOFR", "FED_FUNDS", "ESTR", "SONIA", "TONA"])
def test_cb_pricing_all_five_sources_live(source):
    out = rates_tab.update_cb_probs_table(source)
    payload = _strict_json(out)
    assert "DataStatus.UNAVAILABLE" not in payload
    assert "Meeting Date" in payload
    assert "cb-step-ois-fig" in payload


@pytest.mark.parametrize("ccy", ["USD", "EUR", "GBP", "JPY", "SGD", "KRW", "HKD", "CNH"])
def test_pca_rv_subtab_all_eight_currencies(ccy):
    out = rates_tab.update_pca_rv_view(ccy, 365)
    payload = _strict_json(out)
    assert "DataStatus.UNAVAILABLE" not in payload
    graphs = _collect_graphs(out)
    populated = [g for g in graphs if getattr(g, "figure", None) is not None and len(getattr(g.figure, "data", ())) > 0]
    assert len(populated) == 2


@pytest.mark.parametrize("variant", list(TaylorRuleEngine.VARIANTS.keys()))
def test_taylor_rule_all_variants_and_regions(variant):
    for region in ("ALL", "G7", "Asia", "EM"):
        out = rates_tab.update_taylor_output(1, variant, region, "US")
        payload = _strict_json(out)
        assert "Unknown variant" not in payload
        assert "Macro Data Unavailable" not in payload
        assert "taylor-gap-ec-chart" in payload

    # Non-US country deep dive renders variant comparison chart cleanly
    out_jp = rates_tab.update_taylor_output(1, variant, "ALL", "JP")
    graphs = _collect_graphs(out_jp)
    assert any(len(getattr(g.figure, "data", ())) > 0 for g in graphs)


@pytest.mark.parametrize("target_key", ["INR_5Y", "KRW_5Y", "KRW_3Y", "SGD_5Y", "HKD_5Y"])
def test_em_factor_model_all_five_benchmarks(target_key):
    out = rates_tab.update_em_factor_view(target_key)
    payload = _strict_json(out)
    assert "DataStatus.UNAVAILABLE" not in payload
    graphs = _collect_graphs(out)
    populated = [g for g in graphs if getattr(g, "figure", None) is not None and len(getattr(g.figure, "data", ())) > 0]
    assert len(populated) == 2


@pytest.mark.parametrize("ccy", ["USD", "EUR", "GBP", "JPY", "SGD", "KRW", "HKD", "CNH"])
def test_cycle_regime_history_all_currencies(ccy):
    out = rates_tab.update_cycle_history(ccy)
    payload = _strict_json(out)
    assert "DataStatus.UNAVAILABLE" not in payload
    graphs = _collect_graphs(out)
    assert len(graphs) == 1 and len(graphs[0].figure.data) >= 1
