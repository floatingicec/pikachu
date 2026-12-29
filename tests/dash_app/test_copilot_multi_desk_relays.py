# -*- coding: utf-8 -*-
"""
TDD tests for Phase 2 multi-desk Copilot UI command relays:
- DESK_COMMAND_SPECS registry & normalization helpers in copilot_commands.py
- 7 configure_*_page tools in copilot_ui_tools.py (typed schemas, zero kwargs)
- Action-bus routing & status badge rendering in copilot_widget.py
- AST line-count guard (every newly added function <= 50 lines)
"""

from __future__ import annotations

import ast
import pathlib
from typing import Any, Dict, List

import dash
import pytest
from langchain_core.utils.function_calling import convert_to_openai_tool

WORKTREE_ROOT = pathlib.Path(__file__).resolve().parents[2]

EXPECTED_DESKS = (
    "/backtest",
    "/rates",
    "/rates-rv",
    "/curve-hub",
    "/cb-policy",
    "/fxvol",
    "/fx-carry",
    "/portfolio",
)

NEW_TOOL_NAMES = (
    "configure_rates_page",
    "configure_rates_rv_page",
    "configure_curve_hub_page",
    "configure_cb_policy_page",
    "configure_fxvol_page",
    "configure_fx_carry_page",
    "configure_portfolio_page",
)


def test_desk_command_specs_covers_all_eight_flagship_desks():
    """DESK_COMMAND_SPECS must register all 8 flagship desks with label, subtabs, and param_keys."""
    from src.core.copilot_commands import DESK_COMMAND_SPECS

    for route in EXPECTED_DESKS:
        assert route in DESK_COMMAND_SPECS, f"Missing desk spec for {route}"
        spec = DESK_COMMAND_SPECS[route]
        assert isinstance(spec.get("label"), str) and spec["label"].strip()
        assert "subtabs" in spec and isinstance(spec["subtabs"], (tuple, list))
        assert "param_keys" in spec and isinstance(spec["param_keys"], (tuple, list))


def test_build_desk_page_command_validation_and_normalization():
    """build_desk_page_command validates routes and normalizes FX, currency, curve, and subtab params."""
    from src.core.copilot_commands import CopilotPageCommand, build_desk_page_command

    with pytest.raises(ValueError, match="Unsupported"):
        build_desk_page_command("/does-not-exist", params={"foo": "bar"})

    cmd_curve = build_desk_page_command(
        "/curve-hub",
        params={"curve_key": "usd sofr", "view_mode": "FORWARD", "rogue_key": 123},
        subtab="ch-tab-explorer",
    )
    assert isinstance(cmd_curve, CopilotPageCommand)
    assert cmd_curve.target_route == "/curve-hub"
    assert cmd_curve.subtab == "curve-hub-tab-explorer"
    assert cmd_curve.params == {"curve_key": "USD_SOFR", "view_mode": "forward"}
    assert "rogue_key" not in cmd_curve.params

    cmd_fx = build_desk_page_command(
        "/fxvol",
        params={"pair": "USD/JPY Curncy", "tenor": "3m"},
        subtab="tab-vol-mon",
    )
    assert cmd_fx.params["pair"] == "USDJPY"
    assert cmd_fx.params["tenor"] == "3M"
    assert cmd_fx.subtab == "tab-vol-mon"

    cmd_rates_rv = build_desk_page_command(
        "/rates-rv",
        params={"currency": "jpy", "model": "PCA_3F", "xccy_pair": "usd/krw"},
    )
    assert cmd_rates_rv.params == {"currency": "JPY", "model": "pca_3f", "xccy_pair": "USDKRW"}

    with pytest.raises(ValueError, match="subtab"):
        build_desk_page_command("/cb-policy", subtab="cb-tab-invalid")


def test_consume_copilot_page_command_matches_route_only():
    """consume_copilot_page_command returns structured dict only for matching expected_route."""
    from src.core.copilot_commands import build_desk_page_command, consume_copilot_page_command

    cmd = build_desk_page_command(
        "/fx-carry",
        params={"pair": "EUR/USD", "lookback_days": 126},
        subtab="fx-carry-lab-tab",
        action="configure",
        auto_run=False,
    ).model_dump()

    consumed = consume_copilot_page_command(cmd, "/fx-carry")
    assert consumed is not None
    assert set(consumed.keys()) == {"command_id", "subtab", "action", "params", "auto_run"}
    assert consumed["command_id"] == cmd["command_id"]
    assert consumed["subtab"] == "fx-carry-lab-tab"
    assert consumed["action"] == "configure"
    assert consumed["params"] == {"pair": "EURUSD", "lookback_days": 126}
    assert consumed["auto_run"] is False

    assert consume_copilot_page_command(cmd, "/rates") is None
    assert consume_copilot_page_command(cmd, "/fxvol") is None
    assert consume_copilot_page_command(None, "/fx-carry") is None
    assert consume_copilot_page_command("not-a-dict", "/fx-carry") is None
    assert consume_copilot_page_command([], "/fx-carry") is None
    assert consume_copilot_page_command({"params": {}}, "/fx-carry") is None


@pytest.mark.parametrize(
    "tool_name,args,expected_route,expected_subtab,expected_subset",
    [
        (
            "configure_rates_page",
            {"currency": "eur", "subtab": "tab-pca-rv"},
            "/rates",
            "tab-pca-rv",
            {"currency": "EUR"},
        ),
        (
            "configure_rates_rv_page",
            {"currency": "usd", "model": "PCA_3F", "xccy_pair": "USD/KRW"},
            "/rates-rv",
            None,
            {"currency": "USD", "model": "pca_3f", "xccy_pair": "USDKRW"},
        ),
        (
            "configure_curve_hub_page",
            {"curve_key": "eur estr", "subtab": "ch-tab-spreads", "view_mode": "ZERO"},
            "/curve-hub",
            "curve-hub-tab-spreads",
            {"curve_key": "EUR_ESTR", "view_mode": "zero"},
        ),
        (
            "configure_cb_policy_page",
            {"country": "jp", "subtab": "cb-tab-taylor"},
            "/cb-policy",
            "cb-tab-taylor",
            {"country": "JP"},
        ),
        (
            "configure_fxvol_page",
            {"pair": "USD/JPY", "tenor": "6m", "subtab": "tab-vol-carry"},
            "/fxvol",
            "tab-vol-carry",
            {"pair": "USDJPY", "tenor": "6M"},
        ),
        (
            "configure_fx_carry_page",
            {"pair": "AUD/JPY", "lookback_days": 180, "subtab": "fx-carry-overview-tab"},
            "/fx-carry",
            "fx-carry-overview-tab",
            {"pair": "AUDJPY", "lookback_days": 180},
        ),
        (
            "configure_portfolio_page",
            {"portfolio_name": "Core Macro", "optimizer": "HRP", "subtab": "tab-opt"},
            "/portfolio",
            "tab-opt",
            {"portfolio_name": "Core Macro", "optimizer": "hrp"},
        ),
    ],
)
def test_all_seven_configure_tools_emit_navigate_and_page_command(
    tool_name: str,
    args: Dict[str, Any],
    expected_route: str,
    expected_subtab: Any,
    expected_subset: Dict[str, Any],
):
    """Each configure_*_page tool emits valid navigate + page_command UIActions matching CopilotPageCommand."""
    from src.core import copilot_ui_tools
    from src.core.copilot_commands import CopilotPageCommand

    tool_obj = getattr(copilot_ui_tools, tool_name)
    raw = tool_obj.invoke(args)
    actions = copilot_ui_tools.extract_ui_actions_from_tool_results([raw])
    types = [a.action_type for a in actions]
    assert "navigate" in types
    assert "page_command" in types

    nav = next(a for a in actions if a.action_type == "navigate")
    cmd_act = next(a for a in actions if a.action_type == "page_command")
    assert nav.payload["route"] == expected_route

    parsed = CopilotPageCommand.model_validate(cmd_act.payload)
    assert parsed.target_route == expected_route
    assert parsed.subtab == expected_subtab
    for key, val in expected_subset.items():
        assert parsed.params[key] == val


def test_build_copilot_tools_exposes_typed_multi_desk_schemas_without_kwargs():
    """build_copilot_tools(include_mcp=False) exposes all 7 new tools with zero 'kwargs'."""
    from src.core.copilot_graph import COPILOT_SYSTEM_PROMPT, build_copilot_tools

    tools = {t.name: t for t in build_copilot_tools(include_mcp=False)}
    for name in NEW_TOOL_NAMES:
        assert name in tools, f"Missing tool {name} in build_copilot_tools()"
        assert name in COPILOT_SYSTEM_PROMPT, f"{name} not documented in COPILOT_SYSTEM_PROMPT"
        schema = convert_to_openai_tool(tools[name])["function"]["parameters"]
        props = schema.get("properties", {})
        assert props, f"{name} has empty schema properties"
        assert "kwargs" not in props, f"{name} leaked untyped kwargs: {props}"


def test_action_bus_dispatcher_routes_all_desks_and_renders_status_badge():
    """Action-bus dispatcher routes all DESK_COMMAND_SPECS routes, renders badge, and preserves SiliconFlow badge."""
    from src.core.copilot_commands import DESK_COMMAND_SPECS, build_desk_page_command
    from src.core.llm_profiles import SILICONFLOW_DEFAULT_MODEL
    from src.dash_app.components import copilot_widget

    for route, spec in DESK_COMMAND_SPECS.items():
        sample_params: Dict[str, Any] = {}
        if "currency" in spec["param_keys"]:
            sample_params["currency"] = "USD"
        elif "country" in spec["param_keys"]:
            sample_params["country"] = "US"
        elif "curve_key" in spec["param_keys"]:
            sample_params["curve_key"] = "USD_SOFR"
        elif "pair" in spec["param_keys"]:
            sample_params["pair"] = "USDJPY"
        elif "optimizer" in spec["param_keys"]:
            sample_params["optimizer"] = "erc"
        elif "fx_pairs" in spec["param_keys"]:
            sample_params["fx_pairs"] = ["USDJPY"]

        cmd = build_desk_page_command(route, params=sample_params).model_dump()
        bus_payload: List[Dict[str, Any]] = [
            {"action_type": "page_command", "payload": cmd},
        ]
        new_path, new_notif, new_ticker, out_cmd = copilot_widget.dispatch_action_bus(
            bus_payload, current_pathname="/", current_ticker="EURUSD"
        )
        assert new_path == route
        assert new_ticker is dash.no_update
        assert out_cmd == cmd
        assert new_notif is not dash.no_update
        notif_str = str(new_notif)
        assert spec["label"] in notif_str
        for k, v in sample_params.items():
            assert str(k) in notif_str
            assert str(v) in notif_str or str(v).strip("[]'") in notif_str

    # Unregistered route must not be forwarded to copilot-page-command
    bogus = [{"action_type": "page_command", "payload": {"command_id": "x1", "target_route": "/not-a-desk"}}]
    assert copilot_widget.extract_page_command_from_action_bus(bogus) is dash.no_update

    # Preserve dynamic SiliconFlow profile badge
    badges = str(copilot_widget._render_copilot_profile_badges())
    assert f"SILICONFLOW / {SILICONFLOW_DEFAULT_MODEL}" in badges


def test_new_helper_functions_are_concise_under_50_lines():
    """Every newly added function in copilot_commands.py and copilot_ui_tools.py must be <= 50 lines."""
    checks = {
        WORKTREE_ROOT / "src" / "core" / "copilot_commands.py": (
            "_normalize_subtab",
            "_normalize_desk_params",
            "build_desk_page_command",
            "consume_copilot_page_command",
        ),
        WORKTREE_ROOT / "src" / "core" / "copilot_ui_tools.py": (
            "_emit_desk_relay",
            "configure_rates_page",
            "configure_rates_rv_page",
            "configure_curve_hub_page",
            "configure_cb_policy_page",
            "configure_fxvol_page",
            "configure_fx_carry_page",
            "configure_portfolio_page",
        ),
    }
    for path, func_names in checks.items():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        funcs = {
            node.name: node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for name in func_names:
            assert name in funcs, f"Missing function {name} in {path.name}"
            node = funcs[name]
            length = (node.end_lineno or node.lineno) - node.lineno + 1
            assert length <= 50, f"{path.name}:{name} is {length} lines (limit 50)"
