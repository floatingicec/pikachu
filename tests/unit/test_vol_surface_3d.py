"""Unit & live smoke tests for interactive 3D Volatility Surfaces on /fxvol and /equity."""

from __future__ import annotations

import json
import subprocess
import sys

import dash
from dash import dcc
import numpy as np
import plotly.graph_objects as go
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.dash_app.tabs import equity_tab, fxvol_tab
from src.risk.equity_vol_surface import EquityVolSurface


def _walk_components(node):
    yield node
    children = getattr(node, "children", None)
    if children is None:
        return
    if isinstance(children, (list, tuple)):
        for ch in children:
            yield from _walk_components(ch)
    else:
        yield from _walk_components(children)


def _find_surface_traces(fig: go.Figure) -> list[go.Surface]:
    return [t for t in fig.data if isinstance(t, go.Surface)]


@pytest.mark.parametrize("pair", ["EURUSD", "USDJPY", "USDCNH"])
def test_fxvol_3d_svi_surface_figure_and_strict_json(pair: str):
    """_build_3d_vol_surface must return a real 3D go.Surface with >=4 tenors x >=5 deltas and finite positive IVs."""
    fig = fxvol_tab._build_3d_vol_surface(pair)
    assert isinstance(fig, go.Figure)
    surfaces = _find_surface_traces(fig)
    assert len(surfaces) == 1, f"{pair}: expected 1 go.Surface trace, got {len(surfaces)}"

    z = np.asarray(surfaces[0].z, dtype=float)
    assert z.ndim == 2
    assert z.shape[0] >= 4, f"{pair}: expected >= 4 tenors, got {z.shape[0]}"
    assert z.shape[1] >= 5, f"{pair}: expected >= 5 delta strikes, got {z.shape[1]}"
    assert np.isfinite(z).all()
    assert (z > 0.0).all()

    payload = json.dumps(fig.to_plotly_json(), allow_nan=False)
    assert '"type": "surface"' in payload


def test_fxvol_tab_vol_mon_includes_3d_surface_and_preserves_svi_badge():
    """tab-vol-mon must mount fxv-3d-surface-graph, tenor scale toggle, 2D skew & SVI badge."""
    view = fxvol_tab.render_tab_content("tab-vol-mon", ["EURUSD", "USDJPY"], 370)
    nodes = list(_walk_components(view))
    graphs = [n for n in nodes if isinstance(n, dcc.Graph)]
    surface_graphs = [g for g in graphs if getattr(g, "id", None) == "fxv-3d-surface-graph"]
    assert len(surface_graphs) == 1
    assert len(_find_surface_traces(surface_graphs[0].figure)) == 1
    assert "Arbitrage-Free SVI (Breeden-Litzenberger Verified)" in str(view)

    scale_controls = [n for n in nodes if getattr(n, "id", None) == "fxv-3d-tenor-scale"]
    assert len(scale_controls) == 1
    assert scale_controls[0].value == "sqrt_t"

    # Dynamic pair update callback refreshes 3D surface cleanly (1-arg backward compat + 2-arg scale)
    fig_3d, fig_2d, _greeks = fxvol_tab.update_vol_mon_benchmark("USDJPY")
    assert len(_find_surface_traces(fig_3d)) == 1
    assert len(fig_2d.data) >= 4

    fig_lin, _, _ = fxvol_tab.update_vol_mon_benchmark("USDJPY", "linear_t")
    assert "Linear T" in str(fig_lin.layout.scene.yaxis.title.text)


def test_fxvol_3d_surface_numeric_tenor_spacing_modes():
    """FX 3D surface must use numeric sqrt(T)/linear T tenor spacing with ticktext labels instead of categorical strings."""
    fig_sqrt = fxvol_tab._build_3d_vol_surface("EURUSD", tenor_scale="sqrt_t")
    surf_sqrt = _find_surface_traces(fig_sqrt)[0]
    y_sqrt = np.asarray(surf_sqrt.y, dtype=float)
    yaxis_sqrt = fig_sqrt.layout.scene.yaxis
    ticktext = list(yaxis_sqrt.ticktext)
    tickvals = np.asarray(yaxis_sqrt.tickvals, dtype=float)

    assert np.issubdtype(y_sqrt.dtype, np.floating)
    assert np.all(np.diff(y_sqrt) > 0), "sqrt_t y-coordinates must be strictly increasing"
    assert yaxis_sqrt.tickmode == "array"
    assert np.allclose(tickvals, y_sqrt)
    assert len(ticktext) == len(y_sqrt)
    assert surf_sqrt.customdata is not None
    assert len(surf_sqrt.customdata) == len(ticktext)
    assert ticktext[0] in str(surf_sqrt.customdata[0][0])

    # Verify 1W->1M vs 1M->3M are NOT treated as equal categorical distances
    diffs_sqrt = np.diff(y_sqrt)
    assert not np.allclose(diffs_sqrt, diffs_sqrt[0]), f"Expected non-uniform sqrt(T) spacing, got {diffs_sqrt}"
    if {"1W", "1M", "3M"}.issubset(set(ticktext)):
        i_1w, i_1m, i_3m = ticktext.index("1W"), ticktext.index("1M"), ticktext.index("3M")
        d_1w_1m = y_sqrt[i_1m] - y_sqrt[i_1w]
        d_1m_3m = y_sqrt[i_3m] - y_sqrt[i_1m]
        assert d_1m_3m > d_1w_1m * 1.25, f"Expected 1M->3M ({d_1m_3m:.4f}) > 1W->1M ({d_1w_1m:.4f}) in sqrt(T)"

    # Linear T mode: exact proportional year spacing (6M->1Y >> 1M->3M >> 1W->1M)
    fig_lin = fxvol_tab._build_3d_vol_surface("EURUSD", tenor_scale="linear_t")
    surf_lin = _find_surface_traces(fig_lin)[0]
    y_lin = np.asarray(surf_lin.y, dtype=float)
    assert np.all(np.diff(y_lin) > 0)
    assert np.allclose(np.sqrt(y_lin), y_sqrt, atol=1e-4)
    if {"1W", "1M", "3M", "6M", "1Y"}.issubset(set(ticktext)):
        i_1w, i_1m, i_3m, i_6m, i_1y = (ticktext.index(k) for k in ("1W", "1M", "3M", "6M", "1Y"))
        assert (y_lin[i_1y] - y_lin[i_6m]) > (y_lin[i_3m] - y_lin[i_1m]) > (y_lin[i_1m] - y_lin[i_1w])

    # Uniform fallback mode: equal unit steps
    fig_uni = fxvol_tab._build_3d_vol_surface("EURUSD", tenor_scale="uniform")
    y_uni = np.asarray(_find_surface_traces(fig_uni)[0].y, dtype=float)
    assert np.allclose(np.diff(y_uni), 1.0)
    for fig in (fig_sqrt, fig_lin, fig_uni):
        json.dumps(fig.to_plotly_json(), allow_nan=False)


def test_equity_3d_surface_numeric_tenor_spacing_modes():
    """Equity 3D surface must mount eq-vol-tenor-scale and use non-uniform numeric sqrt(T)/linear T tenor axes."""
    layout_view = equity_tab._create_vol_surface_layout()
    scale_controls = [n for n in _walk_components(layout_view) if getattr(n, "id", None) == "eq-vol-tenor-scale"]
    assert len(scale_controls) == 1
    assert scale_controls[0].value == "sqrt_t"

    def _extract_surface_fig(scale: str) -> go.Figure:
        res = equity_tab.compute_vol(None, "SPX Index", scale)
        graphs = [n for n in _walk_components(res) if isinstance(n, dcc.Graph)]
        surf_graphs = [g for g in graphs if isinstance(g.figure, go.Figure) and _find_surface_traces(g.figure)]
        assert len(surf_graphs) == 1
        json.dumps(res, cls=PlotlyJSONEncoder, allow_nan=False)
        return surf_graphs[0].figure

    fig_sqrt = _extract_surface_fig("sqrt_t")
    surf_sqrt = _find_surface_traces(fig_sqrt)[0]
    y_sqrt = np.asarray(surf_sqrt.y, dtype=float)
    yaxis_sqrt = fig_sqrt.layout.scene.yaxis
    assert yaxis_sqrt.tickmode == "array"
    assert np.allclose(np.asarray(yaxis_sqrt.tickvals, dtype=float), y_sqrt)
    assert np.all(np.diff(y_sqrt) > 0)
    diffs_sqrt = np.diff(y_sqrt)
    assert not np.allclose(diffs_sqrt, diffs_sqrt[0]), f"Expected non-uniform equity sqrt(T) spacing, got {diffs_sqrt}"

    fig_lin = _extract_surface_fig("linear_t")
    y_lin = np.asarray(_find_surface_traces(fig_lin)[0].y, dtype=float)
    assert np.allclose(np.sqrt(y_lin), y_sqrt, atol=1e-4)

    fig_uni = _extract_surface_fig("uniform")
    y_uni = np.asarray(_find_surface_traces(fig_uni)[0].y, dtype=float)
    assert np.allclose(np.diff(y_uni), 1.0)


@pytest.mark.parametrize("ticker", ["SPX Index", "NDX Index"])
def test_equity_vol_surface_real_grid_and_fail_closed(ticker: str):
    """EquityVolSurface returns real >=4x5 positive finite grid for SPX/NDX and fails closed on unknown tickers."""
    evs = EquityVolSurface()
    surf = evs.get_vol_surface(ticker)
    assert not surf.empty
    assert surf.shape[0] >= 4 and surf.shape[1] >= 5
    vals = surf.to_numpy(dtype=float)
    assert np.isfinite(vals).all() and (vals > 0.0).all()
    assert surf.attrs.get("data_status") != "UNAVAILABLE"


def test_equity_vol_surface_unknown_ticker_fails_closed_without_nameerror():
    """Unknown/offline ticker must return empty DataFrame with UNAVAILABLE status (no NameError, no fake linear skew)."""
    evs = EquityVolSurface()
    bad = evs.get_vol_surface("ZZZZZZ Index")
    assert bad.empty
    assert bad.attrs.get("data_status") == "UNAVAILABLE"


@pytest.mark.parametrize("ticker", ["SPX Index", "NDX Index"])
def test_equity_vol_tab_autoloads_3d_surface_on_none_clicks(ticker: str):
    """/equity Vol Surface callback must auto-run with n_clicks=None and render a real go.Surface."""
    res = equity_tab.compute_vol(None, ticker)
    assert res is not dash.no_update

    graphs = [n for n in _walk_components(res) if isinstance(n, dcc.Graph)]
    surface_graphs = [
        g for g in graphs if isinstance(g.figure, go.Figure) and len(_find_surface_traces(g.figure)) >= 1
    ]
    assert len(surface_graphs) == 1, f"{ticker}: expected 1 dcc.Graph with go.Surface, got {len(surface_graphs)}"
    z = np.asarray(_find_surface_traces(surface_graphs[0].figure)[0].z, dtype=float)
    assert z.ndim == 2 and z.shape[0] >= 4 and z.shape[1] >= 5
    assert np.isfinite(z).all() and (z > 0.0).all()

    payload = json.dumps(res, cls=PlotlyJSONEncoder, allow_nan=False)
    assert '"type": "surface"' in payload


def test_live_equity_vrp_and_surfaces_smoke():
    """Live end-to-end check in a clean process verifying SPX/NDX 3D surface + VRP + FX 3D surface."""
    code = r"""
import json, numpy as np
import plotly.graph_objects as go
from plotly.utils import PlotlyJSONEncoder
from dash import dcc
from src.risk.equity_vol_surface import EquityVolSurface
from src.dash_app.tabs import equity_tab, fxvol_tab

evs = EquityVolSurface()
summary = {}
for tkr in ("SPX Index", "NDX Index"):
    s = evs.get_vol_surface(tkr)
    v = evs.get_vrp(tkr)
    assert not s.empty and s.shape[0] >= 4 and s.shape[1] >= 5
    assert not v.empty and {"Implied Vol (1M)", "Realized Vol (1M)", "VRP"}.issubset(v.columns)
    ui = equity_tab.compute_vol(None, tkr)
    js = json.dumps(ui, cls=PlotlyJSONEncoder, allow_nan=False)
    assert '"type": "surface"' in js and 'eq-vrp-graph' in js
    vals = s.to_numpy(dtype=float)
    summary[tkr] = {
        "shape": list(s.shape),
        "iv_min": round(float(vals.min()), 2),
        "iv_max": round(float(vals.max()), 2),
        "vrp_rows": len(v),
        "latest_vrp": round(float(v["VRP"].dropna().iloc[-1]), 2),
    }

for pair in ("EURUSD", "USDJPY", "USDCNH"):
    f3 = fxvol_tab._build_3d_vol_surface(pair)
    surfs = [t for t in f3.data if isinstance(t, go.Surface)]
    assert len(surfs) == 1
    z = np.asarray(surfs[0].z, dtype=float)
    json.dumps(f3.to_plotly_json(), allow_nan=False)
    summary[pair] = {"shape": list(z.shape), "iv_min": round(float(z.min()), 2), "iv_max": round(float(z.max()), 2)}

print("LIVE_3D_VOL_OK=" + json.dumps(summary))
"""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert proc.returncode == 0, f"Live 3D vol smoke failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "LIVE_3D_VOL_OK=" in proc.stdout
