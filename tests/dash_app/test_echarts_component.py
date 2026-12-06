# -*- coding: utf-8 -*-
"""Unit tests for the vendored Apache ECharts v5.6 component stack & pilots."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import numpy as np

from src.dash_app.components.echarts_chart import (
    build_echarts_gauge,
    build_echarts_multi_line,
    build_echarts_signed_bar,
    create_echarts_chart,
)

ROOT = Path(__file__).resolve().parents[2]


def test_vendored_echarts_bundle_and_bridge_assets_exist():
    bundle = ROOT / "assets" / "03_echarts.min.js"
    bridge = ROOT / "assets" / "echarts_bridge.js"
    css = ROOT / "assets" / "echarts_theme.css"

    assert bundle.is_file() and bundle.stat().st_size > 500_000

    js_text = bridge.read_text(encoding="utf-8")
    assert "innerHTML" not in js_text.replace("never uses innerHTML", "")
    assert "window.PikachuECharts" in js_text
    assert "$token:" in js_text
    assert "$alpha:" in js_text
    assert "$font:" in js_text
    assert "data-mantine-color-scheme" in js_text
    assert "getDataURL" in js_text

    css_text = css.read_text(encoding="utf-8")
    assert "var(--bg-card)" in css_text
    assert ".stitch-ec-gauge-card" in css_text


def test_create_echarts_chart_sanitizes_nan_inf_and_preserves_tokens():
    comp = create_echarts_chart(
        {
            "series": [{"type": "line", "data": [1.5, float("nan"), np.float64(2.5), float("inf")]}],
            "backgroundColor": "$token:bg-card",
        },
        id="unit-ec-test",
        title="Unit ECharts",
    )
    payload = json.loads(getattr(comp, "data-ec-payload"))
    assert payload["id"] == "unit-ec-test"
    assert payload["option"]["series"][0]["data"] == [1.5, None, 2.5, None]
    assert payload["option"]["backgroundColor"] == "$token:bg-card"


def test_echarts_builders_gauge_multiline_and_signed_bar():
    g = build_echarts_gauge(4.28, id="g1", label="10Y NOMINAL", min_val=0.0, max_val=8.0)
    gp = json.loads(getattr(g, "data-ec-payload"))
    assert gp["option"]["series"][0]["type"] == "gauge"
    assert gp["option"]["series"][0]["detail"]["formatter"] == "4.28%"

    ml = build_echarts_multi_line(
        [f"2026-01-{i:02d}" for i in range(1, 26)],
        [{"name": "Nom", "data": [4.0 + i * 0.01 for i in range(25)], "area_alpha": 0.15}],
        id="ml1",
        enable_zoom=True,
    )
    mlp = json.loads(getattr(ml, "data-ec-payload"))
    assert "dataZoom" in mlp["option"]
    assert mlp["option"]["series"][0]["areaStyle"]["color"] == "$alpha:accent-cyan:0.15"

    sb = build_echarts_signed_bar(["ID", "US"], [-103.0, 52.0], id="sb1", invert_colors=True)
    sbp = json.loads(getattr(sb, "data-ec-payload"))
    items = sbp["option"]["series"][0]["data"]
    assert items[0]["itemStyle"]["color"] == "$token:accent-green"
    assert items[1]["itemStyle"]["color"] == "$token:accent-red"


def test_macro_monitor_and_rates_pilots_plus_tv_sma_priceformat():
    mm_src = (ROOT / "src" / "dash_app" / "tabs" / "macro_monitor_tab.py").read_text(encoding="utf-8")
    ast.parse(mm_src)
    assert "macro-gauge-nom10y" in mm_src
    assert "macro-real-yield-ec-chart" in mm_src
    assert "PerspectiveDataTable" in mm_src

    rt_src = (ROOT / "src" / "dash_app" / "tabs" / "rates_tab.py").read_text(encoding="utf-8")
    ast.parse(rt_src)
    assert "build_echarts_signed_bar" in rt_src
    assert "taylor-gap-ec-chart" in rt_src

    tv_js = (ROOT / "assets" / "tv_chart_bridge.js").read_text(encoding="utf-8")
    assert tv_js.count("priceFormat:") >= 3
