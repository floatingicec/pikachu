"""Regression tests ensuring all 7 Macro & Policy tabs auto-run on open with fast layout()."""

from __future__ import annotations

import ast
import importlib
import json
from pathlib import Path
import time

import dash
from plotly.utils import PlotlyJSONEncoder
import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]

MACRO_POLICY_TABS = (
    "macro_monitor_tab",
    "macro_surprise_tab",
    "nfp_nowcast_tab",
    "cb_policy_tab",
    "macro_scoring_tab",
    "cross_asset_tab",
    "macro_alert_tab",
)

# Primary analysis callbacks that MUST NOT have prevent_initial_call=True
PRIMARY_ANALYSIS_CALLBACKS = {
    "src/dash_app/tabs/macro_monitor_tab.py": ("decompose_drivers",),
    "src/dash_app/components/lead_lag_view.py": ("_run_screener",),
    "src/dash_app/tabs/macro_surprise_tab.py": ("update_macro_surprise",),
    "src/dash_app/tabs/nfp_nowcast_tab.py": ("update_nfp_nowcast",),
    "src/dash_app/tabs/cb_policy_tab.py": ("render_cb_tab", "evaluate_speech_stance"),
    "src/dash_app/tabs/macro_scoring_tab.py": (
        "fetch_macro_scores",
        "render_tab_content",
        "update_leaderboard",
        "update_radar",
    ),
    "src/dash_app/tabs/cross_asset_tab.py": (
        "render_cross_asset_tab",
        "compute_regime",
        "compute_cip",
        "compute_funding_stress",
        "compute_marfa",
        "compute_bnp",
        "refresh_johansen_screener",
        "compute_rv_pair",
    ),
    "src/dash_app/tabs/macro_alert_tab.py": ("update_macro_alert",),
}


def _dump_strict_json(obj) -> str:
    return json.dumps(obj, cls=PlotlyJSONEncoder, allow_nan=False)


def _assert_not_no_update(res, label: str) -> None:
    if isinstance(res, tuple):
        for idx, item in enumerate(res):
            assert item is not dash.no_update, f"{label}[{idx}] returned dash.no_update on initial call"
    else:
        assert res is not dash.no_update, f"{label} returned dash.no_update on initial call"


def test_primary_macro_policy_callbacks_allow_initial_call():
    """AST guard: none of the primary Macro & Policy analysis callbacks block initial load."""
    for rel_path, fn_names in PRIMARY_ANALYSIS_CALLBACKS.items():
        src = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
        tree = ast.parse(src, filename=rel_path)
        found: dict[str, ast.FunctionDef] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in fn_names:
                found[node.name] = node
        for fn_name in fn_names:
            assert fn_name in found, f"Missing callback function {fn_name} in {rel_path}"
            node = found[fn_name]
            cb_decs = [d for d in node.decorator_list if "callback" in ast.unparse(d)]
            assert cb_decs, f"{rel_path}:{fn_name} missing @callback decorator"
            for dec in cb_decs:
                if isinstance(dec, ast.Call):
                    for kw in dec.keywords:
                        if kw.arg == "prevent_initial_call":
                            assert not (isinstance(kw.value, ast.Constant) and kw.value.value is True), (
                                f"{rel_path}:{fn_name} still has prevent_initial_call=True"
                            )


@pytest.mark.parametrize("tab_name", MACRO_POLICY_TABS)
def test_macro_policy_tab_layouts_execute_fast_and_serialize(tab_name: str):
    """All 7 Macro & Policy tabs must build layout() quickly (< 1.5s) and pass strict JSON."""
    mod = importlib.import_module(f"src.dash_app.tabs.{tab_name}")
    t0 = time.perf_counter()
    lay = mod.layout() if callable(mod.layout) else mod.layout
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 1500.0, f"{tab_name}.layout() took {elapsed_ms:.1f} ms (>= 1500 ms)"
    payload = _dump_strict_json(lay)
    assert len(payload) > 50
    assert "click 'Refresh'" not in payload


def test_macro_policy_primary_callbacks_autoload_on_none_clicks():
    """Calling primary analysis callbacks with n_clicks=None must render output (never no_update)."""
    from src.dash_app.tabs import (
        cb_policy_tab,
        cross_asset_tab,
        macro_alert_tab,
        macro_monitor_tab,
        macro_scoring_tab,
        macro_surprise_tab,
        nfp_nowcast_tab,
    )

    # 1. /macro-monitor — Factor Attribution auto-runs with n_clicks=None
    attr_res = macro_monitor_tab.decompose_drivers(None, "USDKRW Curncy", 60)
    _assert_not_no_update(attr_res, "macro_monitor.decompose_drivers")
    _dump_strict_json(attr_res)

    # 2. /macro-surprise — Auto-runs with n_clicks=None
    surp_res = macro_surprise_tab.update_macro_surprise(None, "ALL", "ALL")
    _assert_not_no_update(surp_res, "macro_surprise.update_macro_surprise")
    _dump_strict_json(surp_res)

    # 3. /nfp-nowcast — Auto-runs with n_clicks=None
    nfp_res = nfp_nowcast_tab.update_nfp_nowcast(None, "ensemble", "post_covid", None, None)
    _assert_not_no_update(nfp_res, "nfp_nowcast.update_nfp_nowcast")
    _dump_strict_json(nfp_res)

    # 4. /cb-policy — Both sub-tabs render on initial open
    for sub in ("cb-tab-market", "cb-tab-hawk-dove"):
        cb_res = cb_policy_tab.render_cb_tab(sub)
        _assert_not_no_update(cb_res, f"cb_policy.{sub}")
        _dump_strict_json(cb_res)

    # 5. /macro-scoring — Initial fetch + regional regimes tab render with n_clicks=None
    ms_status, ms_data = macro_scoring_tab.fetch_macro_scores(None)
    _assert_not_no_update((ms_status, ms_data), "macro_scoring.fetch_macro_scores")
    _dump_strict_json(ms_status)
    ms_tab = macro_scoring_tab.render_tab_content("tab-regional-regimes", ms_data)
    _assert_not_no_update(ms_tab, "macro_scoring.render_tab_content")
    _dump_strict_json(ms_tab)

    # 6. /cross-asset — Tab router + ALL 7 analysis callbacks auto-run on n_clicks=None
    for tab_id in (
        "cross-asset-risk-regime-tab",
        "cross-asset-relative-value-tab",
        "cross-asset-cip-basis-tab",
        "cross-asset-funding-stress-tab",
        "cross-asset-fx-marfa-tab",
        "cross-asset-bnp-signals-tab",
    ):
        sub_layout = cross_asset_tab.render_cross_asset_tab(tab_id)
        _assert_not_no_update(sub_layout, f"cross_asset.render_cross_asset_tab({tab_id})")
        _dump_strict_json(sub_layout)

    ca_calls = [
        ("compute_regime", lambda: cross_asset_tab.compute_regime(None)),
        ("compute_cip", lambda: cross_asset_tab.compute_cip(None)),
        ("compute_funding_stress", lambda: cross_asset_tab.compute_funding_stress(None)),
        ("compute_marfa", lambda: cross_asset_tab.compute_marfa(None, 252, 3)),
        ("compute_bnp", lambda: cross_asset_tab.compute_bnp(None)),
        ("refresh_johansen_screener", lambda: cross_asset_tab.refresh_johansen_screener(None)),
        ("compute_rv_pair", lambda: cross_asset_tab.compute_rv_pair(None, "EURUSD Curncy", "GBPUSD Curncy", 500)),
    ]
    for name, fn in ca_calls:
        out = fn()
        _assert_not_no_update(out, f"cross_asset.{name}")
        _dump_strict_json(out)

    # 7. /macro-alert — Auto-runs with n_clicks=None
    ma_res = macro_alert_tab.update_macro_alert(None)
    _assert_not_no_update(ma_res, "macro_alert.update_macro_alert")
    _dump_strict_json(ma_res)
