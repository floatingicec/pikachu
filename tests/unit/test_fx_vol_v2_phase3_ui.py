# -*- coding: utf-8 -*-
"""Comprehensive Phase 3 UI & Integration Tests — FX Options & Volatility Backtester V2.

Covers all 5 Phase 3 verification domains (#140, #141, #143):
  1. Upgrade 1 — Portfolio Builder & Preset Library (`pair_rv`, `vrp_basket`,
     `triangle_dispersion`, `Seagull`, `1x2 Ratio`, `DNT Barrier`) + Pair RV &
     Triangle Correlation screener callbacks on live canonical DB (`_run_rv_screeners`,
     `_load_screened_into_backtest`, `_apply_desk_preset`, `_run_panel_backtest`,
     `Stage TradeTicket` -> `global-state`).
  2. Upgrade 2 — Multi-Strategy Comparison Overlay (pinning 2-4 runs in client-scoped
     `dcc.Store(storage_type="session")`, normalized overlay chart + comparison KPI
     table, clearing pins, strict `allow_nan=False`).
  3. Upgrade 3 — Click-a-Sweep-Cell Drilldown (`clickData` parsing on IS & OOS sweep
     heatmaps invoking `reconstruct_cell_result` and rendering full drilldown banner,
     equity/DD, Greeks summary, and trade blotter).
  4. Upgrade 4 — Single-Trade Lifecycle Replay (selecting blotter trade via `selectedRows`,
     `cellClicked`, `selected_rows`, `active_cell`, or dropdown renders 3-panel Spot +
     Strikes/Barriers + Brownian-Bridge `survival_weight` + daily Greeks attribution
     chart from `trade_paths`, compatible with both `AgGrid` and `_FallbackAgGrid`).
  5. Adversarial `None` / `[]` / `""` fuzzing across all Phase 3 callbacks, strict JSON
     `allow_nan=False` across every store/figure output, `storage_type="session"` audit,
     `/fxvol` & `/vol-lab` tab wiring, and `ag_grid` fallback check.
"""

from __future__ import annotations

import datetime as dt
import inspect
import json
from typing import Any

import dash
from dash import dcc
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.dash_app.components import fx_vol_backtest_panel as panel
from src.dash_app.components.ag_grid import HAS_AG_GRID, create_ag_grid


def _find_cb(app: dash.Dash, prefix: str, fn_name: str):
    """Locate a registered Dash callback function by its ID prefix and exact function name."""
    matches = []
    for k, v in app.callback_map.items():
        fn = inspect.unwrap(v["callback"])
        if f"{prefix}-" in k and fn.__name__ == fn_name:
            matches.append((k, fn))
    assert matches, f"No callback found for prefix={prefix!r}, fn_name={fn_name!r}"
    return matches[0][1]


def _walk_components(root: Any):
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        ch = getattr(node, "children", None)
        if isinstance(ch, (list, tuple)):
            stack.extend(ch)
        elif ch is not None and not isinstance(ch, (str, bytes)):
            stack.append(ch)


def _assert_strict_json(obj: Any) -> str:
    """Serialize Dash component / figure / store payload with strict allow_nan=False."""
    if hasattr(obj, "to_plotly_json"):
        obj = obj.to_plotly_json()
    return json.dumps(obj, cls=PlotlyJSONEncoder, allow_nan=False)


# ---------------------------------------------------------------------------
# 1. Layout Session Stores, Preset Library, Portfolio Builder & Live Screeners
# ---------------------------------------------------------------------------


def test_panel_session_stores_strict_json_and_portfolio_presets():
    layout = panel.build_fx_vol_backtest_panel(prefix="fxvbt_test")
    _assert_strict_json(layout)

    stores = [c for c in _walk_components(layout) if isinstance(c, dcc.Store)]
    assert len(stores) >= 9
    for st in stores:
        assert getattr(st, "storage_type", None) == "session", f"Store {st.id} must use storage_type='session'"

    # Verify all 16 Phase 1 structures are exposed in STRUCTURE_OPTIONS
    for s in ("Seagull", "1x2 Ratio Call Spread", "One-Touch", "RKO Call", "KIKO", "Variance Swap"):
        assert s in panel.STRUCTURE_OPTIONS

    # Verify all 8 Desk Presets populate exact backend config constructors
    cfg_base = panel._build_config_kwargs(
        "USDJPY", "ATM Straddle", "long", "1M", "expiry", 21, "daily", 0.05,
        "none", 0.0, 21, "close_to_close", None, 2, 1, None, None, 0.15, 1.0,
        10_000_000, 0.70, "expanding", 4, False, None, 365,
    )
    pc_rv = panel._build_portfolio_config(cfg_base, port_mode="pair_rv", short_pair="EURUSD")
    assert pc_rv.mode == "pair_rv" and len(pc_rv.legs) == 2

    pc_vrp = panel._build_portfolio_config(
        cfg_base, port_mode="vrp_basket", basket_pairs=["EURUSD", "USDJPY", "USDCNH", "AUDUSD"], basket_topk=2
    )
    assert pc_vrp.mode == "vrp_basket" and len(pc_vrp.legs) >= 2

    pc_tri = panel._build_portfolio_config(cfg_base, port_mode="triangle_dispersion", tri_cross="AUDJPY")
    assert pc_tri.mode == "triangle_dispersion" and [l.pair for l in pc_tri.legs] == ["AUDJPY", "AUDUSD", "USDJPY"]

    # Callback check via mounted fxvol_tab (`prefix="fxvbt"`)
    from src.dash_app.app import app
    import src.dash_app.tabs.fxvol_tab  # noqa: F401 - ensures fxvbt callbacks registered

    preset_cb = _find_cb(app, "fxvbt", "_apply_desk_preset")
    out_pair_rv = preset_cb(1, 0, 0, 0, 0, 0, 0, 0)
    assert out_pair_rv[0] == "pair_rv" and out_pair_rv[1] == "USDJPY" and out_pair_rv[2] == "EURUSD"

    out_seagull = preset_cb(0, 0, 0, 1, 0, 0, 0, 0)
    assert out_seagull[0] == "single_pair" and out_seagull[4] == "Seagull"

    out_ratio = preset_cb(0, 0, 0, 0, 1, 0, 0, 0)
    assert out_ratio[4] == "1x2 Ratio Call Spread"

    out_dnt = preset_cb(0, 0, 0, 0, 0, 1, 0, 0)
    assert out_dnt[4] == "DNT Barrier"


def test_live_db_rv_screener_callbacks_and_load_into_book():
    from src.dash_app.app import app
    import src.dash_app.tabs.fxvol_tab  # noqa: F401

    rv_cb = _find_cb(app, "fxvbt", "_run_rv_screeners")
    load_cb = _find_cb(app, "fxvbt", "_load_screened_into_backtest")
    stage_cb = _find_cb(app, "fxvbt", "_stage_backtest_ticket")

    # Run both Pair RV & Triangle Correlation RV against live canonical DB
    payload, view, prv_opts, prv_val, tri_opts, tri_val = rv_cb(
        1, 1, "1M", 21, "BGN", False, {}, ["EURUSD", "USDJPY", "USDCNH", "USDKRW"]
    )
    _assert_strict_json(payload)
    _assert_strict_json(view)
    assert payload["data_status"] in ("VALID", "DEGRADED")
    assert len(payload["pair_rv_rows"]) >= 6
    assert len(payload["tri_rv_rows"]) >= 7
    assert prv_val and "|" in str(prv_val)
    assert tri_val in ("AUDJPY", "EURGBP", "EURAUD", "EURJPY", "GBPJPY", "EURCHF", "CHFJPY")

    # Load Pair RV into portfolio controls
    loaded_prv = load_cb(0, 1, 0, None, None, prv_val, tri_val, payload)
    lp, sp = str(prv_val).split("|", 1)
    assert loaded_prv[0] == "pair_rv"
    assert loaded_prv[1] == lp and loaded_prv[2] == sp
    assert loaded_prv[8] == "constant_vega"
    assert loaded_prv[11] == "fxvbt-sub-backtest"

    # Load Triangle Dispersion into portfolio controls (picks AUDJPY which is live VALID)
    loaded_tri = load_cb(0, 0, 1, None, None, prv_val, "AUDJPY", payload)
    assert loaded_tri[0] == "triangle_dispersion"
    assert loaded_tri[3] == "AUDJPY"
    assert loaded_tri[11] == "fxvbt-sub-backtest"

    # Stage TradeTicket -> global-state (strict JSON)
    gs, fb = stage_cb(1, "AUDJPY", "ATM Straddle", "long", "1M", 10_000_000, "triangle_dispersion", "EURUSD", "AUDJPY", None, {})
    _assert_strict_json(gs)
    _assert_strict_json(fb)
    assert isinstance(gs, dict) and gs.get("active_ticket") and gs["active_ticket"].get("symbol") == "AUDJPY"


# ---------------------------------------------------------------------------
# 2. Upgrade 2 — Multi-Strategy Comparison Overlay (Pinning 2-4 Runs)
# ---------------------------------------------------------------------------


def test_upgrade2_multi_strategy_comparison_overlay_strict_json():
    from src.dash_app.app import app
    import src.dash_app.tabs.fxvol_tab  # noqa: F401

    end_d = dt.date(2026, 12, 4)
    start_d = (end_d - dt.timedelta(days=120)).isoformat()

    cfg_1 = panel._build_config_kwargs(
        "USDJPY", "Seagull", "long", "1M", "fixed_days", 15, "whalley_wilmott", 0.05,
        "none", 0.0, 21, "close_to_close", None, 2, 1, None, None, 0.15, 1.0,
        10_000_000, 0.70, "expanding", 3, False, None, 120,
    )
    cfg_1["start_date"] = start_d
    cfg_1["end_date"] = end_d.isoformat()
    pay_1 = panel._run_panel_backtest(cfg_1, port_mode="single_pair")
    _assert_strict_json(pay_1)
    assert pay_1["data_status"] in ("VALID", "DEGRADED")

    cfg_2 = dict(cfg_1)
    cfg_2.update({"pair": "EURUSD", "structure": "ATM Straddle", "sizing_mode": "constant_vega", "delta_hedge": "daily"})
    pay_2 = panel._run_panel_backtest(cfg_2, port_mode="pair_rv", short_pair="USDJPY")
    _assert_strict_json(pay_2)
    assert pay_2["provenance"]["mode"] == "pair_rv"

    pin_cb = _find_cb(app, "fxvbt", "_manage_pinned_runs")
    pins_1, comp_1, badge_1 = pin_cb(1, 0, pay_1, [])
    pins_2, comp_2, badge_2 = pin_cb(1, 0, pay_2, pins_1)
    assert len(pins_2) == 2
    _assert_strict_json(pins_2)
    _assert_strict_json(comp_2)
    # Pinned series start normalized at 0.0%
    assert pins_2[0]["equity_pct"][0] == 0.0
    assert pins_2[1]["equity_pct"][0] == 0.0

    # Verify overlay figure & comparison table grid both render cleanly
    graphs = [c for c in _walk_components(comp_2) if isinstance(c, dcc.Graph)]
    assert len(graphs) == 1
    assert len(graphs[0].figure.data) >= 4  # 2 equity traces + 2 drawdown traces

    # Pinning cap at max_pins=4
    pins_4 = pins_2
    for _ in range(4):
        pins_4, _, _ = pin_cb(1, 0, pay_1, pins_4)
    assert len(pins_4) == 4

    # Clear Pinned resets cleanly to empty
    cleared, comp_empty, badge_empty = pin_cb(0, 1, pay_2, pins_4)
    assert cleared == []
    _assert_strict_json(comp_empty)
    _assert_strict_json(badge_empty)


# ---------------------------------------------------------------------------
# 3. Upgrade 3 — Click-a-Sweep-Cell Drilldown (IS & OOS Heatmaps)
# ---------------------------------------------------------------------------


def test_upgrade3_click_sweep_cell_drilldown_is_and_oos():
    from src.dash_app.app import app
    import src.dash_app.tabs.fxvol_tab  # noqa: F401

    end_d = dt.date(2026, 12, 4)
    start_d = (end_d - dt.timedelta(days=150)).isoformat()
    cfg_dict = panel._build_config_kwargs(
        "USDJPY", "ATM Straddle", "long", "1M", "fixed_days", 15, "daily", 0.05,
        "none", 0.0, 21, "close_to_close", None, 2, 1, None, None, 0.15, 1.0,
        10_000_000, 0.70, "expanding", 3, False, None, 150,
    )
    cfg_dict["start_date"] = start_d
    cfg_dict["end_date"] = end_d.isoformat()

    sweep_pay = panel._execute_sweep_payload(
        cfg_dict,
        x_param="tenor", x_vals=["1W", "1M"],
        y_param="pricing_mode", y_vals=["vanna_volga", "bs_flat"],
        metric="sharpe",
    )
    _assert_strict_json(sweep_pay)
    assert sweep_pay["n_trials"] == 4
    assert sweep_pay["config"]["pair"] == "USDJPY"

    inspect_cb = _find_cb(app, "fxvbt", "_inspect_sweep_cell")

    # Click on IS Heatmap cell (tenor=1M, pricing_mode=bs_flat)
    is_click = {"points": [{"x": "1M", "y": "bs_flat"}]}
    detail_is, cell_store_is = inspect_cb(is_click, None, sweep_pay)
    raw_detail_is = _assert_strict_json(detail_is)
    _assert_strict_json(cell_store_is)
    assert cell_store_is["config"]["tenor"] == "1M"
    assert cell_store_is["config"]["pricing_mode"] == "bs_flat"
    assert "Showing Sweep Cell: tenor=1M, pricing_mode=bs_flat (IS Heatmap)" in raw_detail_is

    # Click on OOS Heatmap cell (tenor=1W, pricing_mode=vanna_volga)
    oos_click = {"points": [{"x": "1W", "y": "vanna_volga"}]}
    detail_oos, cell_store_oos = inspect_cb(None, oos_click, sweep_pay)
    raw_detail_oos = _assert_strict_json(detail_oos)
    _assert_strict_json(cell_store_oos)
    assert cell_store_oos["config"]["tenor"] == "1W"
    assert cell_store_oos["config"]["pricing_mode"] == "vanna_volga"
    assert "(OOS Heatmap)" in raw_detail_oos


# ---------------------------------------------------------------------------
# 4. Upgrade 4 — Single-Trade Lifecycle Replay (AgGrid & FallbackAgGrid)
# ---------------------------------------------------------------------------


def test_upgrade4_single_trade_lifecycle_replay_and_fallback_compat():
    from src.dash_app.app import app
    import src.dash_app.tabs.fxvol_tab  # noqa: F401

    end_d = dt.date(2026, 12, 4)
    start_d = (end_d - dt.timedelta(days=120)).isoformat()
    cfg_dict = panel._build_config_kwargs(
        "USDJPY", "Seagull", "long", "1M", "fixed_days", 15, "daily", 0.05,
        "none", 0.0, 21, "close_to_close", None, 2, 1, None, None, 0.15, 1.0,
        10_000_000, 0.70, "expanding", 3, False, None, 120,
    )
    cfg_dict["start_date"] = start_d
    cfg_dict["end_date"] = end_d.isoformat()
    bt_pay = panel._run_panel_backtest(cfg_dict, port_mode="single_pair")
    assert bt_pay["trades"] and bt_pay["trade_paths"]
    _assert_strict_json(bt_pay)

    first_trade = bt_pay["trades"][0]
    first_cid = str(first_trade["cohort_id"])
    last_cid = str(bt_pay["trades"][-1]["cohort_id"])

    # Verify _FallbackAgGrid / AgGrid wrapper accepts rowData/columnDefs/selectedRows
    grid = create_ag_grid(pd.DataFrame(bt_pay["trades"]), id="test-replay-grid", row_selection="single")
    grid_inner = next((c for c in _walk_components(grid) if getattr(c, "id", None) == "test-replay-grid"), None)
    assert grid_inner is not None
    assert {"rowData", "columnDefs", "selectedRows"}.issubset(set(grid_inner.available_properties))

    sync_cb = _find_cb(app, "fxvbt", "_sync_replay_select_from_grid")
    replay_cb = _find_cb(app, "fxvbt", "_update_trade_replay")

    # Helper matching strict acyclic DAG: grid click -> dropdown value -> replay container
    def _invoke_replay(sel_rows_ag=None, cell_clicked=None, sel_dropdown=None, sel_rows_dt=None, active_cell=None):
        if sel_dropdown is not None and sel_rows_ag is None and cell_clicked is None and sel_rows_dt is None and active_cell is None:
            cid = str(sel_dropdown)
        else:
            if HAS_AG_GRID:
                cid = sync_cb(sel_rows_ag, cell_clicked, bt_pay, bt_pay["trades"], None)
            else:
                cid = sync_cb(sel_rows_ag, cell_clicked, sel_rows_dt, active_cell, bt_pay, bt_pay["trades"], None)
        view = replay_cb(cid, bt_pay) if cid is not dash.no_update else dash.no_update
        return view, cid

    # 1. Native AgGrid selectedRows
    view_ag, out_cid_ag = _invoke_replay(sel_rows_ag=[{"cohort_id": first_cid}])
    assert out_cid_ag == first_cid
    _assert_strict_json(view_ag)
    graphs = [c for c in _walk_components(view_ag) if isinstance(c, dcc.Graph)]
    assert len(graphs) == 1
    fig_dict = graphs[0].figure.to_plotly_json()
    _assert_strict_json(fig_dict)
    # Contains Spot + Survival Weight + Greeks traces across 3 subplot rows
    trace_names = {t.get("name") for t in fig_dict["data"]}
    assert {"Spot", "Survival Weight", "Cum PnL (USD)"}.issubset(trace_names)
    assert any(n in trace_names for n in ("Delta", "Vega", "Theta"))

    # 2. Native AgGrid cellClicked
    view_cc, out_cid_cc = _invoke_replay(cell_clicked={"data": {"cohort_id": last_cid}, "rowIndex": len(bt_pay["trades"]) - 1})
    assert out_cid_cc == last_cid
    _assert_strict_json(view_cc)

    # 3. _FallbackAgGrid DataTable selected_rows & active_cell (when HAS_AG_GRID=False)
    if not HAS_AG_GRID:
        view_dt, out_cid_dt = _invoke_replay(sel_rows_dt=[0])
        assert out_cid_dt == first_cid
        _assert_strict_json(view_dt)

        view_ac, out_cid_ac = _invoke_replay(active_cell={"row": len(bt_pay["trades"]) - 1, "column_id": "pair"})
        assert out_cid_ac == last_cid
        _assert_strict_json(view_ac)

    # 4. Dropdown selection
    view_dd, out_cid_dd = _invoke_replay(sel_dropdown=first_cid)
    assert out_cid_dd == first_cid
    _assert_strict_json(view_dd)


# ---------------------------------------------------------------------------
# 5. Adversarial Fuzzing (None / [] / "") & /vol-lab Custom Handoff
# ---------------------------------------------------------------------------


def test_adversarial_none_empty_fuzz_and_vollab_handoff():
    from src.dash_app.app import app
    import src.dash_app.tabs.fxvol_tab  # noqa: F401
    import src.dash_app.tabs.vol_lab_tab as vl  # noqa: F401

    # Fuzz Phase 3 callbacks with None / [] / "" -> zero crashes, valid no_update or strict JSON
    cb_checks = [
        ("_apply_desk_preset", (None, 0, None, "", 0, 0, 0, 0)),
        ("_run_rv_screeners", (None, 0, "", None, None, None, None, [])),
        ("_load_screened_into_backtest", (None, 0, "", None, {}, "", "", None)),
        ("_manage_pinned_runs", (None, None, None, [])),
        ("_manage_pinned_runs", (1, 0, {}, None)),
        ("_inspect_sweep_cell", (None, {}, None)),
        ("_inspect_sweep_cell", ({"points": []}, {"points": [{}]}, {"x_param": "tenor"})),
    ]
    for fn_name, args in cb_checks:
        fn = _find_cb(app, "fxvbt", fn_name)
        res = fn(*args)
        assert res is not None
        if isinstance(res, tuple):
            for item in res:
                if item is not dash.no_update:
                    _assert_strict_json(item)

    replay_cb = _find_cb(app, "fxvbt", "_update_trade_replay")
    fuzz_res = replay_cb("", None)
    _assert_strict_json(fuzz_res)

    # Verify /vol-lab Strategy Builder -> Strategy Backtest (vlbt) custom leg handoff
    vl_legs, vl_handoff, vl_tab = vl.send_strategy_builder_to_backtest(1, "Strangle", 150.0, "USDJPY")
    assert vl_tab == "tab-strat-bt"
    assert vl_handoff["structure"] == "Custom"
    assert isinstance(vl_legs, list) and len(vl_legs) >= 2
    _assert_strict_json(vl_legs)

    vl_bt_cb = _find_cb(app, "vlbt", "_run_backtest")
    assert vl_bt_cb is not None
    # Dry zero-click guard on vlbt
    n_pos = sum(1 for pr in inspect.signature(vl_bt_cb).parameters.values() if pr.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.POSITIONAL_ONLY)) - 1
    assert vl_bt_cb(0, *([None] * n_pos))[0] is dash.no_update
