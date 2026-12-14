"""Unit & live smoke tests for FX Microstructure engine and Dash UI tab."""

from __future__ import annotations

import json
import math
from types import SimpleNamespace

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest
from dash import dcc

from src.analytics.engines.fx_microstructure_engine import (
    compute_microstructure_analytics,
    estimate_intraday_volume,
    load_intraday_microstructure_data,
)
from src.dash_app.tabs import fxvol_tab


def _walk_components(node):
    """Yield every node in a Dash component tree (including raw objects)."""
    yield node
    children = getattr(node, "children", None)
    if children is None:
        return
    if isinstance(children, (list, tuple)):
        for child in children:
            yield from _walk_components(child)
    else:
        yield from _walk_components(children)


def _assert_valid_microstructure_tree(tree, *, expect_estimated: bool | None = None):
    nodes = list(_walk_components(tree))
    raw_figures = [n for n in nodes if isinstance(n, go.Figure)]
    graphs = [n for n in nodes if isinstance(n, dcc.Graph)]

    assert len(raw_figures) == 0, f"Found {len(raw_figures)} raw go.Figure objects in Dash tree"
    assert len(graphs) == 3, f"Expected 3 dcc.Graph components, got {len(graphs)}"

    for g in graphs:
        assert isinstance(g.figure, go.Figure)
        # Strict JSON serialization check: no NaN / Infinity allowed in Plotly payloads
        payload = json.dumps(g.figure.to_plotly_json(), allow_nan=False)
        assert len(payload) > 50

    text_blob = str(tree)
    for kpi in ("CURRENT SPOT", "24H VWAP", "1W VWAP", "POINT OF CONTROL (POC)", "PEAK ACTIVITY TIME"):
        assert kpi in text_blob, f"Missing KPI card: {kpi}"

    if expect_estimated is True:
        assert "Estimated Volume" in text_blob
    elif expect_estimated is False:
        assert "Reported Volume" in text_blob


def _make_intraday_ohlc_bars(
    *,
    periods: int = 400,
    base_price: float = 1.0850,
    reported_volume: float = 0.0,
    end: str = "2026-12-11 22:00:00",
) -> pd.DataFrame:
    idx = pd.date_range(end=end, periods=periods, freq="15min")
    rng = np.random.default_rng(42)
    # Create realistic London/NY intraday activity wave + price path
    hour_wave = 1.0 + 0.8 * np.sin((idx.hour.values - 6) * np.pi / 12.0) ** 2
    returns = rng.normal(0.0, 0.00035, size=periods) * hour_wave
    close = base_price * np.exp(np.cumsum(returns))
    open_px = np.concatenate(([base_price], close[:-1]))
    spread = np.abs(rng.normal(0.0004, 0.00015, size=periods)) * hour_wave
    high = np.maximum(open_px, close) + spread
    low = np.minimum(open_px, close) - spread
    vol = np.full(periods, reported_volume, dtype=float)
    if reported_volume > 0:
        vol = reported_volume * hour_wave
    return pd.DataFrame(
        {
            "trade_time": idx,
            "open_price": open_px,
            "high_price": high,
            "low_price": low,
            "close_price": close,
            "volume": vol,
        }
    )


def _make_stub_dao(frame_by_symbol: dict[str, pd.DataFrame]):
    class _Datasets:
        def load(self, dataset_name: str, filters: dict | None = None):
            assert dataset_name == "market.intraday.recent"
            sym = (filters or {}).get("symbol", "")
            df = frame_by_symbol.get(sym, pd.DataFrame())
            return SimpleNamespace(data=df, require_usable=lambda: df)

    return SimpleNamespace(datasets=_Datasets())


def test_otc_zero_volume_ohlc_estimated_volume_and_dash_render(monkeypatch):
    bars = _make_intraday_ohlc_bars(periods=480, base_price=1.0900, reported_volume=0.0)
    stub_dao = _make_stub_dao({"EURUSD Curncy": bars})

    df_loaded, meta = load_intraday_microstructure_data(
        "EURUSD",
        lookback_days=30,
        data_access=stub_dao,
        now=pd.Timestamp("2026-12-12 20:00:00"),  # Saturday weekend query
    )
    assert not df_loaded.empty
    assert meta["is_stale_or_weekend"] is True

    est_vol, vol_meta = estimate_intraday_volume(df_loaded)
    assert vol_meta["volume_mode"] == "estimated_ohlc"
    assert (est_vol > 0).any()
    assert np.isfinite(est_vol.values).all()

    analytics = compute_microstructure_analytics(df_loaded, lookback_days=30, meta=meta)
    assert analytics["volume_mode"] == "estimated_ohlc"
    assert math.isfinite(analytics["current_spot"])
    assert math.isfinite(analytics["vwap_24h"])
    assert math.isfinite(analytics["vwap_1w"])
    assert math.isfinite(analytics["poc_price"])
    assert analytics["peak_liquidity_window"]

    monkeypatch.setattr(
        fxvol_tab,
        "_load_intraday_microstructure",
        lambda pair, lb, **kw: (df_loaded, meta["source_name"]),
    )
    df_loaded.attrs["microstructure_meta"] = meta
    tree = fxvol_tab.compute_microstructure(1, "EURUSD", 30)
    _assert_valid_microstructure_tree(tree, expect_estimated=True)


def test_reported_intraday_volume_preserves_reported_mode(monkeypatch):
    bars = _make_intraday_ohlc_bars(periods=480, base_price=154.50, reported_volume=250.0)
    stub_dao = _make_stub_dao({"USDJPY Curncy": bars})

    df_loaded, meta = load_intraday_microstructure_data(
        "USDJPY",
        lookback_days=30,
        data_access=stub_dao,
        now=pd.Timestamp("2026-12-11 22:30:00"),
    )
    analytics = compute_microstructure_analytics(df_loaded, lookback_days=30, meta=meta)
    assert analytics["volume_mode"] == "reported"
    assert math.isfinite(analytics["vwap_24h"])
    assert math.isfinite(analytics["poc_price"])

    df_loaded.attrs["microstructure_meta"] = meta
    monkeypatch.setattr(
        fxvol_tab,
        "_load_intraday_microstructure",
        lambda pair, lb, **kw: (df_loaded, meta["source_name"]),
    )
    tree = fxvol_tab.compute_microstructure(1, "USDJPY", 30)
    _assert_valid_microstructure_tree(tree, expect_estimated=False)


def test_empty_intraday_bars_fail_closed_zero_mock(monkeypatch):
    stub_dao = _make_stub_dao({})
    with pytest.raises(RuntimeError):
        load_intraday_microstructure_data("EURUSD", lookback_days=30, data_access=stub_dao)

    def _raise_missing(pair, lb, **kw):
        raise RuntimeError(f"No canonical intraday observations for {pair}")

    monkeypatch.setattr(fxvol_tab, "_load_intraday_microstructure", _raise_missing)
    res = fxvol_tab.compute_microstructure(1, "EURUSD", 30)
    assert isinstance(res, dbc.Alert)
    assert res.color == "danger"
    assert "No modeled intraday prices or volumes were substituted" in str(res.children)


def test_live_mariadb_microstructure_smoke():
    """Live end-to-end smoke check on EURUSD & USDJPY in a clean process (unmocked DB)."""
    import subprocess
    import sys

    code = r"""
import json, math
import plotly.graph_objects as go
from dash import dcc
from src.dash_app.tabs import fxvol_tab
from src.analytics.engines.fx_microstructure_engine import compute_microstructure_analytics

def walk(node):
    yield node
    ch = getattr(node, "children", None)
    if ch is None:
        return
    for item in (ch if isinstance(ch, (list, tuple)) else [ch]):
        yield from walk(item)

results = {}
for pair in ("EURUSD", "USDJPY"):
    df, src = fxvol_tab._load_intraday_microstructure(pair, 30)
    assert not df.empty and src
    a = compute_microstructure_analytics(df, 30, meta=df.attrs.get("microstructure_meta"))
    assert a["volume_mode"] in {"reported", "estimated_ohlc"}
    assert a["bar_count"] > 100
    for k in ("current_spot", "vwap_24h", "vwap_1w", "poc_price"):
        assert math.isfinite(a[k]) and a[k] > 0, f"{pair} invalid {k}={a[k]}"
    tree = fxvol_tab.compute_microstructure(1, pair, 30)
    nodes = list(walk(tree))
    raw_figs = [n for n in nodes if isinstance(n, go.Figure)]
    graphs = [n for n in nodes if isinstance(n, dcc.Graph)]
    assert len(raw_figs) == 0, f"{pair} raw go.Figure={len(raw_figs)}"
    assert len(graphs) == 3, f"{pair} dcc.Graph={len(graphs)}"
    for g in graphs:
        json.dumps(g.figure.to_plotly_json(), allow_nan=False)
    results[pair] = {
        "volume_mode": a["volume_mode"],
        "bar_count": a["bar_count"],
        "current_spot": a["current_spot"],
        "vwap_24h": a["vwap_24h"],
        "vwap_1w": a["vwap_1w"],
        "poc_price": a["poc_price"],
        "peak_window": a["peak_liquidity_window"],
    }
print("LIVE_SMOKE_OK=" + json.dumps(results))
"""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"Live smoke failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "LIVE_SMOKE_OK=" in proc.stdout
