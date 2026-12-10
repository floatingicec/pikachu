# -*- coding: utf-8 -*-
"""TDD tests for AI Copilot backend tool schemas, zero-mock handlers, and /backtest page interaction."""

from __future__ import annotations

import datetime as dt
import json
from types import SimpleNamespace

import dash
from dash import dcc
import pandas as pd
import pytest
from langchain_core.utils.function_calling import convert_to_openai_tool

from src.backtest.matrix.types import (
    MatrixConfig,
    MatrixRunResult,
    StrategyDetail,
    StrategyWindowRow,
)


def _find_by_id(node, target_id):
    if getattr(node, "id", None) == target_id:
        return node
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for child in children:
            found = _find_by_id(child, target_id)
            if found is not None:
                return found
    elif children is not None:
        return _find_by_id(children, target_id)
    return None


def _sample_matrix_result(pair: str = "USDJPY", window: str = "3M") -> MatrixRunResult:
    cfg = MatrixConfig(
        start_date=dt.date(2022, 1, 1),
        end_date=dt.date(2026, 9, 28),
        asset_classes=("FX Spot",),
        fx_pairs=(pair,),
        rates_curves=(),
        windows=(window,),
        spot_tc_bps=2.0,
    )
    rows = [
        StrategyWindowRow(
            row_id=f"fx_{pair}_tsmom_{window}",
            asset_class="FX Spot",
            instrument=pair,
            strategy="TSMOM",
            window=window,
            direction="Dynamic",
            moneyness="Spot",
            strike_mode="N/A",
            hedge_mode="Unhedged",
            entry_mode="unconditional",
            sampling_mode="non_overlapping",
            native_total_pnl=-0.4,
            native_unit="%",
            carry_theta_share_pct=15.0,
            ann_return_pct=-0.41,
            ann_vol_pct=10.0,
            sharpe=-0.04,
            sortino=-0.06,
            calmar=-0.03,
            max_dd_pct=-12.5,
            dsr=0.45,
            hit_rate_pct=44.4,
            n_trades=18,
            data_status="VALID",
        ),
        StrategyWindowRow(
            row_id=f"fx_{pair}_long_carry_{window}",
            asset_class="FX Spot",
            instrument=pair,
            strategy="Long Spot+Carry",
            window=window,
            direction="Long",
            moneyness="Spot",
            strike_mode="N/A",
            hedge_mode="Unhedged",
            entry_mode="unconditional",
            sampling_mode="non_overlapping",
            native_total_pnl=36.5,
            native_unit="%",
            carry_theta_share_pct=26.4,
            ann_return_pct=9.28,
            ann_vol_pct=10.0,
            sharpe=0.93,
            sortino=1.41,
            calmar=0.72,
            max_dd_pct=-12.9,
            dsr=0.91,
            hit_rate_pct=68.4,
            n_trades=19,
            data_status="VALID",
        ),
        StrategyWindowRow(
            row_id=f"fx_{pair}_carry_dir_{window}",
            asset_class="FX Spot",
            instrument=pair,
            strategy="Carry Direction",
            window=window,
            direction="Dynamic",
            moneyness="Spot",
            strike_mode="N/A",
            hedge_mode="Unhedged",
            entry_mode="unconditional",
            sampling_mode="non_overlapping",
            native_total_pnl=18.2,
            native_unit="%",
            carry_theta_share_pct=62.9,
            ann_return_pct=5.10,
            ann_vol_pct=10.0,
            sharpe=0.51,
            sortino=0.80,
            calmar=0.44,
            max_dd_pct=-11.6,
            dsr=0.74,
            hit_rate_pct=60.0,
            n_trades=10,
            data_status="VALID",
        ),
    ]
    detail_long = StrategyDetail(
        row_id=f"fx_{pair}_long_carry_{window}",
        dates=["2022-01-03", "2022-04-04", "2022-07-04", "2022-10-03"],
        native_equity=[100.0, 105.0, 112.0, 118.0],
        vol_target_equity=[100.0, 104.2, 109.5, 114.8],
        drawdown_pct=[0.0, -1.2, 0.0, -0.5],
        daily_returns=[0.0, 0.042, 0.0508, 0.0484],
        regime_stats={"Low": {"sharpe": 1.1}, "Normal": {"sharpe": 0.9}, "Crisis": {"sharpe": 0.2}},
        trade_ledger=pd.DataFrame(
            [
                {
                    "entry_date": "2022-01-03",
                    "exit_date": "2022-04-04",
                    "spot_pnl": 3.8,
                    "carry_pnl": 1.4,
                    "tc_cost": -0.04,
                    "total_pnl": 5.16,
                }
            ]
        ),
    )
    return MatrixRunResult(
        config=cfg,
        rows=rows,
        details={detail_long.row_id: detail_long},
        warnings=[],
        n_trials=3,
        data_status="VALID",
    )


def test_backend_tool_schemas_preserve_real_parameters_not_kwargs():
    """Every backend tool wrapped for LangGraph must expose typed parameters, not a single kwargs dict."""
    from src.core.copilot_graph import _backend_tool_to_langchain, build_copilot_tools
    from src.core.llm_tools import ToolDefinition

    tools = {t.name: t for t in build_copilot_tools()}
    assert "run_backtest" in tools
    assert "load_series" in tools
    assert "query_db" in tools
    assert "configure_backtest_page" in tools

    for name in ("run_backtest", "load_series", "query_db", "get_fx_rate", "price_option"):
        schema = convert_to_openai_tool(tools[name])["function"]["parameters"]
        props = schema.get("properties", {})
        assert "kwargs" not in props, f"{name} still wrapped in untyped kwargs: {props}"

    bt_props = convert_to_openai_tool(tools["run_backtest"])["function"]["parameters"]["properties"]
    for key in ("strategy", "symbol", "horizon", "days", "start_date", "end_date", "slippage_bps"):
        assert key in bt_props, f"Missing {key} in run_backtest schema"

    captured = []
    td = ToolDefinition(
        name="sample_tool",
        description="Sample test tool",
        parameters={
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Ticker"},
                "days": {"type": "integer", "description": "Lookback days", "default": 90},
            },
            "required": ["ticker"],
        },
        handler=lambda args: (captured.append(args), "ok")[1],
    )
    wrapped = _backend_tool_to_langchain(td)
    assert wrapped.invoke({"ticker": "USDJPY Curncy", "days": 180}) == "ok"
    assert captured[-1] == {"ticker": "USDJPY Curncy", "days": 180}


def test_copilot_commands_normalizers_and_row_matching():
    """Command helpers normalize FX pairs, tenors, cache keys, and locate carry strategy rows."""
    from src.core.copilot_commands import (
        CopilotPageCommand,
        build_matrix_cache_key,
        match_matrix_row_index,
        normalize_backtest_horizon,
        normalize_bloomberg_symbol,
        normalize_fx_pair_code,
    )

    assert normalize_backtest_horizon("3 month") == "3M"
    assert normalize_backtest_horizon("3-months") == "3M"
    assert normalize_backtest_horizon("90d") == "3M"
    assert normalize_backtest_horizon("1w") == "1W"
    assert normalize_backtest_horizon("2W") == "2W"
    assert normalize_backtest_horizon("30d") == "1M"

    assert normalize_fx_pair_code("USD/JPY") == "USDJPY"
    assert normalize_fx_pair_code("USDJPY Curncy") == "USDJPY"
    assert normalize_bloomberg_symbol("usdjpy") == "USDJPY Curncy"
    assert normalize_bloomberg_symbol("SPX Index") == "SPX Index"

    cmd1 = CopilotPageCommand(target_route="/backtest", subtab="bt-tab-matrix", action="configure_matrix_backtest")
    cmd2 = CopilotPageCommand(target_route="/backtest", subtab="bt-tab-matrix", action="configure_matrix_backtest")
    assert cmd1.command_id != cmd2.command_id

    sample = _sample_matrix_result()
    row_dicts = [r.to_dict() for r in sample.rows]
    assert match_matrix_row_index(row_dicts, pair="USDJPY", window="3M", strategy_focus="Long Spot+Carry") == 1
    assert match_matrix_row_index(row_dicts, pair="USDJPY", window="3M", strategy_focus="carry_direction") == 2

    k1 = build_matrix_cache_key(sample.config)
    k2 = build_matrix_cache_key(sample.config)
    cfg_other = MatrixConfig(fx_pairs=("EURUSD",), windows=("3M",), asset_classes=("FX Spot",), spot_tc_bps=1.5)
    assert k1 == k2
    assert k1 != build_matrix_cache_key(cfg_other)


def test_valid_routes_synced_with_router_tab_map():
    """VALID_ROUTES must cover every router.TAB_MAP entry and exclude non-existent /cta-analysis."""
    from src.core.copilot_ui_tools import VALID_ROUTES
    from src.dash_app.router import TAB_MAP

    missing = set(TAB_MAP.keys()) - set(VALID_ROUTES.keys())
    assert not missing, f"Routes missing from VALID_ROUTES: {sorted(missing)}"
    assert "/cta-analysis" not in VALID_ROUTES
    assert "/cta" in VALID_ROUTES


def test_configure_backtest_page_emits_navigate_and_page_command_actions():
    """configure_backtest_page emits both navigate and typed page_command actions for Matrix and Single modes."""
    from src.core.copilot_ui_tools import (
        configure_backtest_page,
        extract_ui_actions_from_tool_results,
    )

    raw_matrix = configure_backtest_page.invoke(
        {
            "subtab": "matrix",
            "asset_classes": ["FX Spot"],
            "fx_pairs": ["USD/JPY"],
            "windows": ["3 month"],
            "start_date": "2022-01-01",
            "end_date": "2026-09-28",
            "signal_name": "carry",
            "strategy_focus": "Long Spot+Carry",
            "spot_tc_bps": 2.0,
            "auto_run": True,
        }
    )
    actions = extract_ui_actions_from_tool_results([raw_matrix])
    types = [a.action_type for a in actions]
    assert "navigate" in types
    assert "page_command" in types

    nav = next(a for a in actions if a.action_type == "navigate")
    cmd = next(a for a in actions if a.action_type == "page_command")
    assert nav.payload["route"] == "/backtest"
    assert cmd.payload["target_route"] == "/backtest"
    assert cmd.payload["subtab"] == "bt-tab-matrix"
    assert cmd.payload["auto_run"] is True
    assert cmd.payload["params"]["fx_pairs"] == ["USDJPY"]
    assert cmd.payload["params"]["windows"] == ["3M"]
    assert cmd.payload["params"]["spot_tc_bps"] == 2.0
    assert cmd.payload["params"]["strategy_focus"] == "Long Spot+Carry"

    raw_single = configure_backtest_page.invoke(
        {
            "subtab": "single",
            "symbol": "USDJPY",
            "strategy": "momentum",
            "mode": "event",
            "start_date": "2024-01-01",
            "end_date": "2026-01-01",
            "initial_capital": 500000.0,
            "commission_bps": 1.5,
            "roll_mode": "canonical_annualized_bps",
            "auto_run": False,
        }
    )
    s_actions = extract_ui_actions_from_tool_results([raw_single])
    s_cmd = next(a for a in s_actions if a.action_type == "page_command")
    assert s_cmd.payload["subtab"] == "bt-tab-single"
    assert s_cmd.payload["auto_run"] is False
    assert s_cmd.payload["params"]["symbol"] == "USDJPY Curncy"
    assert s_cmd.payload["params"]["roll_mode"] == "canonical_annualized_bps"
    assert s_cmd.payload["params"]["commission_bps"] == 1.5


def test_run_backtest_tool_routes_carry_to_matrix_and_fails_closed(monkeypatch):
    """_tool_run_backtest delegates carry to run_strategy_matrix and never fabricates fallback metrics."""
    from src.backtest.matrix import orchestrator as mtx_orch
    from src.core import llm_tools

    captured_cfg = {}

    def _fake_run(config, *, dao_client=None, use_cache=False, cache_key="default_snapshot"):
        captured_cfg["config"] = config
        captured_cfg["use_cache"] = use_cache
        captured_cfg["cache_key"] = cache_key
        return _sample_matrix_result(pair=config.fx_pairs[0], window=config.windows[0])

    monkeypatch.setattr(mtx_orch, "run_strategy_matrix", _fake_run)
    out = llm_tools._tool_run_backtest(
        {
            "strategy": "carry",
            "symbol": "USD/JPY",
            "horizon": "3 month",
            "start_date": "2022-01-01",
            "end_date": "2026-09-28",
            "slippage_bps": 2.0,
        }
    )
    assert captured_cfg["config"].asset_classes == ("FX Spot",)
    assert captured_cfg["config"].fx_pairs == ("USDJPY",)
    assert captured_cfg["config"].windows == ("3M",)
    assert captured_cfg["config"].spot_tc_bps == 2.0
    assert "Long Spot+Carry" in out
    assert "0.93" in out
    assert "26.4" in out

    # Unavailable carry run must fail closed (no 1.35 Sharpe or 4.2% synthetic fallback)
    def _empty_run(config, **kwargs):
        return MatrixRunResult(config=config, rows=[], details={}, warnings=["Missing JPY carry"], n_trials=0, data_status="UNAVAILABLE")

    monkeypatch.setattr(mtx_orch, "run_strategy_matrix", _empty_run)
    unavail = llm_tools._tool_run_backtest({"strategy": "carry", "symbol": "USDJPY", "horizon": "3M"})
    assert "UNAVAILABLE" in unavail
    assert "1.35" not in unavail


def test_run_backtest_single_strategy_reads_daily_pnl_columns_and_fails_closed(monkeypatch):
    """Single-strategy _tool_run_backtest uses canonical daily_*_pnl columns and fails closed on load error."""
    from src.backtest import data as bt_data_mod
    from src.backtest import engine as bt_engine_mod
    from src.backtest import strategy as bt_strat_mod
    from src.core import llm_tools

    class _FailData:
        def __init__(self, symbols, data_access=None):
            pass

        def load_from_dao(self, *args, **kwargs):
            raise RuntimeError("DAO offline")

    monkeypatch.setattr(bt_data_mod, "BacktestData", _FailData)
    fail_out = llm_tools._tool_run_backtest({"strategy": "momentum", "symbol": "USDJPY", "days": 90})
    assert "UNAVAILABLE" in fail_out
    assert "1.35" not in fail_out

    class _OkData:
        def __init__(self, symbols, data_access=None):
            self._data = {}

        def load_from_dao(self, *args, **kwargs):
            return self

    class _OkEngine:
        def __init__(self, **kwargs):
            pass

        def run(self, **kwargs):
            pv = pd.DataFrame(
                {
                    "daily_spot_pnl": [1000.0, 500.0],
                    "daily_carry_pnl": [200.0, 100.0],
                    "daily_roll_pnl": [50.0, 50.0],
                    "daily_transaction_cost": [-25.0, -25.0],
                }
            )
            perf = SimpleNamespace(
                total_return=0.0185,
                annualized_return=0.08,
                sharpe_ratio=1.12,
                sortino_ratio=1.55,
                calmar_ratio=0.90,
                max_drawdown=-0.03,
                win_rate=0.60,
                profit_factor=1.75,
            )
            return SimpleNamespace(performance_metrics=perf, pnl_vector=pv)

    monkeypatch.setattr(bt_data_mod, "BacktestData", _OkData)
    monkeypatch.setattr(bt_engine_mod, "BacktestEngine", _OkEngine)
    monkeypatch.setattr(bt_strat_mod, "create_strategy", lambda key: object())

    ok_out = llm_tools._tool_run_backtest({"strategy": "momentum", "symbol": "USDJPY", "days": 90, "initial_capital": 100000.0})
    assert "$+1,500.00" in ok_out
    assert "$+300.00" in ok_out
    assert "$+100.00" in ok_out
    assert "$-50.00" in ok_out


def test_plot_tools_and_other_backend_tools_zero_mock(monkeypatch):
    """Plot tools, event study, and paper trade tools must not emit fabricated numbers or silent fake success."""
    from src.backtest.matrix import orchestrator as mtx_orch
    from src.core import copilot_ui_tools, llm_tools

    def _empty_run(config, **kwargs):
        return MatrixRunResult(config=config, rows=[], details={}, warnings=["No history"], n_trials=0, data_status="UNAVAILABLE")

    monkeypatch.setattr(mtx_orch, "run_strategy_matrix", _empty_run)
    attr_raw = copilot_ui_tools.plot_backtest_attribution.invoke({"strategy": "carry", "symbol": "USDJPY", "days": 365})
    attr_actions = copilot_ui_tools.extract_ui_actions_from_tool_results([attr_raw])
    assert attr_actions and attr_actions[0].action_type == "alert"
    assert "UNAVAILABLE" in attr_raw.upper()

    eq_raw = copilot_ui_tools.plot_backtest_equity_curve.invoke({"strategy": "carry", "symbol": "USDJPY", "days": 365})
    eq_actions = copilot_ui_tools.extract_ui_actions_from_tool_results([eq_raw])
    assert eq_actions and eq_actions[0].action_type == "alert"
    assert "UNAVAILABLE" in eq_raw.upper()

    # Event study must never return hardcoded 2022 mock output
    ev_out = llm_tools._tool_run_event_study({"ticker": "USDJPY", "event_type": ""})
    assert "2022-06-15 (+3.4%)" not in ev_out
    assert "66.7%" not in ev_out

    # Paper trade must fail visibly when ledger call fails
    class _BrokenTrading:
        def initiate_trade(self, req):
            raise RuntimeError("ledger down")

    monkeypatch.setattr(llm_tools.unified_dao, "trading", _BrokenTrading(), raising=False)
    monkeypatch.setattr(llm_tools.dao, "trading", _BrokenTrading(), raising=False)
    pt_out = llm_tools._tool_initiate_paper_trade({"pair": "USDJPY", "direction": "LONG"})
    assert "Successfully Initiated" not in pt_out
    assert "error" in pt_out.lower() or "unavailable" in pt_out.lower()


def test_layout_widget_and_context_grounding():
    """Layout exposes memory command/context stores; widget renders multiple charts; context filters stale routes."""
    from src.core.copilot_context import CopilotContextResolver
    from src.dash_app import layout as app_layout
    from src.dash_app.components import copilot_widget

    tree = app_layout.get_layout()
    cmd_store = _find_by_id(tree, "copilot-page-command")
    ctx_store = _find_by_id(tree, "copilot-page-context")
    assert cmd_store is not None and cmd_store.storage_type == "memory"
    assert ctx_store is not None and ctx_store.storage_type == "memory"

    # Backward-compatible 3-tuple contract
    path, notif, ticker = copilot_widget.process_action_bus_payload(
        [{"action_type": "navigate", "payload": {"route": "/backtest"}}],
        current_pathname="/",
    )
    assert path == "/backtest"

    extracted = copilot_widget.extract_page_command_from_action_bus(
        [
            {"action_type": "navigate", "payload": {"route": "/backtest"}},
            {"action_type": "page_command", "payload": {"command_id": "c1", "target_route": "/backtest"}},
        ]
    )
    assert extracted == {"command_id": "c1", "target_route": "/backtest"}
    assert copilot_widget.extract_page_command_from_action_bus([]) is dash.no_update

    # Multiple charts rendered in one assistant bubble
    fig_a = {"data": [{"x": [1, 2], "y": [1, 2]}], "layout": {"title": "A"}}
    fig_b = {"data": [{"x": [1, 2], "y": [2, 3]}], "layout": {"title": "B"}}
    bubble = copilot_widget._render_chat_message(
        {"role": "assistant", "content": "Charts", "chart_figures": [fig_a, fig_b]},
        idx=0,
    )
    assert str(bubble).count("Graph(") == 2

    # Active page state included only when route matches pathname
    matching = CopilotContextResolver.resolve_context(
        pathname="/backtest",
        master_ticker="USDJPY",
        page_state={"route": "/backtest", "subtab": "bt-tab-matrix", "summary": "USDJPY 3M Carry Sharpe 0.93"},
    )
    prompt_match = CopilotContextResolver.format_system_context_prompt(matching)
    assert "USDJPY 3M Carry Sharpe 0.93" in prompt_match

    stale = CopilotContextResolver.resolve_context(
        pathname="/rates-rv",
        master_ticker="USDJPY",
        page_state={"route": "/backtest", "subtab": "bt-tab-matrix", "summary": "USDJPY 3M Carry Sharpe 0.93"},
    )
    prompt_stale = CopilotContextResolver.format_system_context_prompt(stale)
    assert "USDJPY 3M Carry Sharpe 0.93" not in prompt_stale


def test_backtest_tab_and_matrix_panel_consume_copilot_commands(monkeypatch):
    """Both /backtest Single and Cross-Asset Matrix consume typed copilot commands and deduplicate by command_id."""
    from src.dash_app.components import strategy_matrix_panel as smx_panel
    from src.dash_app.tabs import backtest_tab

    matrix_cmd = {
        "command_id": "cmd-mtx-1",
        "target_route": "/backtest",
        "subtab": "bt-tab-matrix",
        "action": "configure_matrix_backtest",
        "auto_run": True,
        "params": {
            "start_date": "2022-01-01",
            "end_date": "2026-09-28",
            "asset_classes": ["FX Spot"],
            "fx_pairs": ["USDJPY"],
            "windows": ["3M"],
            "signal_name": "carry",
            "strategy_focus": "Long Spot+Carry",
            "spot_tc_bps": 2.0,
        },
    }

    assert backtest_tab.apply_backtest_tab_command(matrix_cmd, "/backtest") == "bt-tab-matrix"
    assert backtest_tab.apply_backtest_tab_command(matrix_cmd, "/rates-rv") is dash.no_update

    monkeypatch.setattr(smx_panel, "run_strategy_matrix", lambda cfg, **kw: _sample_matrix_result("USDJPY", "3M"))
    monkeypatch.setattr(smx_panel, "load_matrix_snapshot", lambda key: None)

    panel = smx_panel.render_strategy_matrix_panel(initial_command=matrix_cmd)
    assert _find_by_id(panel, "smx-fx-pairs").value == ["USDJPY"]
    assert _find_by_id(panel, "smx-windows").value == ["3M"]
    assert _find_by_id(panel, "smx-asset-classes").value == ["FX Spot"]
    assert _find_by_id(panel, "smx-signal-name").value == "carry"
    assert _find_by_id(panel, "smx-results-table").selected_rows == [1]
    assert _find_by_id(panel, "smx-last-cmd-id").data == "cmd-mtx-1"

    # Re-applying the same command_id is a no-op
    dup = smx_panel.smx_apply_copilot_command(matrix_cmd, "cmd-mtx-1", None)
    assert all(x is dash.no_update for x in dup)

    # New command updates controls, runs matrix, selects row, and updates copilot-page-context
    matrix_cmd_2 = {**matrix_cmd, "command_id": "cmd-mtx-2"}
    applied = smx_panel.smx_apply_copilot_command(matrix_cmd_2, "cmd-mtx-1", None)
    # Last elements: last_cmd_id, page_context
    assert applied[-2] == "cmd-mtx-2"
    page_ctx = applied[-1]
    assert page_ctx["route"] == "/backtest"
    assert "USDJPY" in page_ctx["summary"]
    assert "3M" in page_ctx["summary"]

    # Single strategy command consumer
    single_cmd = {
        "command_id": "cmd-sgl-1",
        "target_route": "/backtest",
        "subtab": "bt-tab-single",
        "action": "configure_single_backtest",
        "auto_run": True,
        "params": {
            "symbol": "USDJPY Curncy",
            "start_date": "2024-01-01",
            "end_date": "2026-01-01",
            "strategy": "momentum",
            "mode": "event",
            "initial_capital": 500000.0,
            "commission_bps": 1.5,
            "roll_mode": "canonical_annualized_bps",
            "roll_value_bps": None,
        },
    }
    s_out = backtest_tab.apply_single_backtest_command(single_cmd, "/backtest", None, 2)
    sym, s_dt, e_dt, strat, mode, cap, comm, r_mode, r_val, run_clicks, last_id = s_out
    assert sym == "USDJPY Curncy"
    assert s_dt == "2024-01-01"
    assert e_dt == "2026-01-01"
    assert strat == "momentum"
    assert mode == "event"
    assert cap == 500000.0
    assert comm == 1.5
    assert r_mode == "canonical_annualized_bps"
    assert run_clicks == 3
    assert last_id == "cmd-sgl-1"

    # Duplicate command_id is ignored
    s_dup = backtest_tab.apply_single_backtest_command(single_cmd, "/backtest", "cmd-sgl-1", 3)
    assert all(x is dash.no_update for x in s_dup)
