# -*- coding: utf-8 -*-
"""Unit tests for the shared TradingView Lightweight Charts component & pilots."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.dash_app.components.tv_chart import (
    build_line_records,
    build_ohlc_records,
    create_tv_chart,
    infer_price_precision,
)

ROOT = Path(__file__).resolve().parents[2]


def test_vendored_lightweight_charts_bundle_and_bridge_assets_exist():
    bundle = ROOT / "assets" / "02_lightweight-charts.standalone.production.js"
    bridge = ROOT / "assets" / "tv_chart_bridge.js"
    css = ROOT / "assets" / "tv_chart_theme.css"

    assert bundle.is_file() and bundle.stat().st_size > 100_000
    assert "Lightweight Charts" in bundle.read_text(encoding="utf-8", errors="ignore")[:300]

    js_text = bridge.read_text(encoding="utf-8")
    assert "innerHTML" not in js_text.replace("zero innerHTML", "")
    assert "window.PikachuTvCharts" in js_text
    assert "data-mantine-color-scheme" in js_text
    assert "takeScreenshot" in js_text

    css_text = css.read_text(encoding="utf-8")
    assert "var(--bg-card)" in css_text
    assert "var(--accent-gold)" in css_text
    assert ".stitch-tv-legend" in css_text


def test_build_ohlc_records_infers_clamped_open_dedupes_and_sorts():
    df = pd.DataFrame({
        "trade_date": ["2026-01-03", "2026-01-01", "2026-01-02", "2026-01-02"],
        "close_price": [1.09, 1.05, 1.07, 1.08],
        "high_price": [1.10, 1.06, 1.08, 1.09],
        "low_price": [1.085, 1.04, 1.06, 1.06],
    })
    rows, open_inferred = build_ohlc_records(df)
    assert open_inferred is True
    assert [r["time"] for r in rows] == ["2026-01-01", "2026-01-02", "2026-01-03"]
    # Duplicate 2026-01-02 keeps latest value
    assert rows[1]["close"] == 1.08
    # Inferred open is clamped strictly inside [low, high]
    for r in rows:
        assert r["low"] <= r["open"] <= r["high"]
        assert r["low"] <= r["close"] <= r["high"]


def test_create_tv_chart_serializes_strict_json_without_nan_and_sorts_markers():
    line = build_line_records(
        ["2026-01-02", "2026-01-01", "2026-01-03"],
        [100.5, np.nan, float("inf")],
    )
    assert line == [{"time": "2026-01-02", "value": 100.5}]

    comp = create_tv_chart(
        id="unit-tv-test",
        title="EURUSD Pilot",
        ohlc=[
            {"time": "2026-01-02", "open": 1.08, "high": 1.09, "low": 1.075, "close": 1.088},
            {"time": "2026-01-01", "open": 1.07, "high": 1.082, "low": 1.068, "close": 1.08},
        ],
        markers=[
            {"time": "2026-01-02", "text": "BUY", "position": "belowBar", "shape": "arrowUp", "color": "#22c55e"},
            {"time": "2026-01-01", "text": "9", "position": "aboveBar", "shape": "circle", "color": "#22c55e"},
        ],
        price_lines=[
            {"price": 1.072, "title": "TD STOP"},
            {"price": float("nan"), "title": "INVALID"},
        ],
        bar_meta={"2026-01-02": {"setup": 9, "countdown": 13, "signal": "BUY"}},
    )
    raw = getattr(comp, "data-tv-payload")
    payload = json.loads(raw)
    assert payload["id"] == "unit-tv-test"
    assert payload["precision"] == 4
    assert [r["time"] for r in payload["ohlc"]] == ["2026-01-01", "2026-01-02"]
    assert [m["time"] for m in payload["markers"]] == ["2026-01-01", "2026-01-02"]
    assert len(payload["priceLines"]) == 1
    assert payload["priceLines"][0]["price"] == 1.072


def test_infer_price_precision_tiers():
    assert infer_price_precision([1.082, 1.085]) == (4, 0.0001)
    assert infer_price_precision([7.24, 7.26]) == (3, 0.001)
    assert infer_price_precision([152.3, 5980.0]) == (2, 0.01)


def test_demark_and_equity_pilots_wire_tv_chart_and_preserve_syntax():
    dm_src = (ROOT / "src" / "dash_app" / "tabs" / "demark_tab.py").read_text(encoding="utf-8")
    ast.parse(dm_src)
    assert 'id="demark-chart-engine"' in dm_src
    assert 'create_tv_chart' in dm_src
    assert 'PerspectiveDataTable' in dm_src
    # No hardcoded white text leak on Inactive KPI cards
    assert 'else "white"' not in dm_src

    eq_src = (ROOT / "src" / "dash_app" / "tabs" / "equity_tab.py").read_text(encoding="utf-8")
    ast.parse(eq_src)
    assert "id='eq-daily-tv-chart'" in eq_src
    assert "create_tv_chart" in eq_src


def test_step2_tv_rollout_tabs_wire_cta_fx_carry_and_backtest():
    cta_src = (ROOT / "src" / "dash_app" / "tabs" / "cta_analysis_tab.py").read_text(encoding="utf-8")
    ast.parse(cta_src)
    assert 'id="cta-tv-chart"' in cta_src
    assert 'id="cta-tv-symbol"' in cta_src
    assert "PerspectiveDataTable" in cta_src

    fxc_src = (ROOT / "src" / "dash_app" / "tabs" / "fx_carry_tab.py").read_text(encoding="utf-8")
    ast.parse(fxc_src)
    assert 'id="fx-carry-tv-chart"' in fxc_src
    assert 'Output("fx-carry-drawdown-container", "children")' in fxc_src

    bt_src = (ROOT / "src" / "dash_app" / "tabs" / "backtest_tab.py").read_text(encoding="utf-8")
    ast.parse(bt_src)
    assert "id='bt-equity-tv-chart'" in bt_src
    assert "_build_backtest_equity_tv_chart" in bt_src
    assert "tab_id='bt-viz-tv'" in bt_src
    assert "tab_id='bt-viz-plotly'" in bt_src

    # Verify _build_backtest_equity_tv_chart handles a real dummy result with trades
    from types import SimpleNamespace
    from src.dash_app.tabs.backtest_tab import _build_backtest_equity_tv_chart

    idx = pd.date_range("2026-01-01", periods=10, freq="B")
    eq = pd.Series([100000, 101200, 100500, 102000, 103100, 102400, 104000, 103800, 105200, 106000], index=idx)
    trades = pd.DataFrame([
        {"Entry Date": idx[1].strftime("%Y-%m-%d"), "Direction": "LONG"},
        {"Entry Date": idx[5].strftime("%Y-%m-%d"), "Direction": "SHORT"},
    ])
    comp = _build_backtest_equity_tv_chart(SimpleNamespace(equity_curve=eq, trades=trades), "USDKRW", "momentum", 100000.0)
    assert comp is not None
    payload = json.loads(getattr(comp, "data-tv-payload"))
    assert len(payload["area"]) == 10
    assert len(payload["histogram"]["data"]) == 10
    assert len(payload["markers"]) == 2
    assert len(payload["priceLines"]) == 2
    assert "dd" in payload["barMeta"][idx[2].strftime("%Y-%m-%d")]
    assert payload["barMeta"][idx[2].strftime("%Y-%m-%d")]["dd"] < 0

