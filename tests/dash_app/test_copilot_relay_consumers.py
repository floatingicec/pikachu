# -*- coding: utf-8 -*-
"""
End-to-end Phase 2b Copilot relay consumer tests for /fxvol, /fx-carry, and /portfolio:
- configure_*_page -> extract_page_command -> tab consumer callback
- Route isolation (ignores unrelated routes) and unmatched option safety
- Portfolio optimizer default_strategy mapping with backward-compatible 4-arg call
- Dash callback_map registration (allow_duplicate=True hygiene)
- AST check ensuring every newly added function is <= 50 lines
"""

from __future__ import annotations

import ast
import pathlib
from typing import Any, Dict, List, Optional

import dash
import pytest

from src.core import copilot_ui_tools
from src.core.copilot_commands import build_desk_page_command, extract_page_command
from src.dash_app.app import app
from src.dash_app.tabs import fx_carry_tab, fxvol_tab, portfolio_tab

WORKTREE_ROOT = pathlib.Path(__file__).resolve().parents[2]


def _invoke_and_extract_cmd(tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    tool_obj = getattr(copilot_ui_tools, tool_name)
    raw = tool_obj.invoke(args)
    actions = copilot_ui_tools.extract_ui_actions_from_tool_results([raw])
    cmd = extract_page_command([a.model_dump() for a in actions])
    assert cmd is not None, f"{tool_name} did not emit a page_command"
    return cmd


def _find_component(node: Any, target_id: str) -> Any:
    if getattr(node, "id", None) == target_id:
        return node
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for child in children:
            found = _find_component(child, target_id)
            if found is not None:
                return found
    elif children is not None:
        return _find_component(children, target_id)
    return None


@pytest.mark.parametrize(
    "raw_pair,opts,expected_pairs",
    [
        (
            "USD/JPY",
            [{"label": "EURUSD", "value": "EURUSD"}, {"label": "USDJPY", "value": "USDJPY"}],
            ["USDJPY"],
        ),
        (
            "USDJPY Curncy",
            [{"label": "USD/JPY", "value": "USD/JPY"}, {"label": "GBP/USD", "value": "GBP/USD"}],
            ["USD/JPY"],
        ),
        (
            "EUR/USD",
            [{"label": "EURUSD Curncy", "value": "EURUSD Curncy"}],
            ["EURUSD Curncy"],
        ),
        (
            "NZDJPY",
            [{"label": "EURUSD", "value": "EURUSD"}],
            ["NZDJPY"],
        ),
    ],
)
def test_fxvol_relay_end_to_end_matching_and_banner(
    raw_pair: str,
    opts: List[Dict[str, str]],
    expected_pairs: List[str],
):
    cmd = _invoke_and_extract_cmd(
        "configure_fxvol_page",
        {"pair": raw_pair, "tenor": "1m", "subtab": "tab-vol-carry"},
    )
    tab_val, pairs_val, banner = fxvol_tab.apply_fxvol_copilot_command(
        cmd, "/fxvol", ["EURUSD"], opts
    )
    assert tab_val == "tab-vol-carry"
    assert pairs_val == expected_pairs
    assert banner is not dash.no_update
    assert "Copilot Focus:" in str(banner)
    assert "Tenor 1M" in str(banner)

    # Route isolation: non-/fxvol pathname is ignored
    assert fxvol_tab.apply_fxvol_copilot_command(cmd, "/rates", ["EURUSD"], opts) == (
        dash.no_update,
        dash.no_update,
        dash.no_update,
    )
    # Command route mismatch is ignored even on /fxvol
    other_cmd = _invoke_and_extract_cmd("configure_fx_carry_page", {"pair": "USDJPY"})
    assert fxvol_tab.apply_fxvol_copilot_command(other_cmd, "/fxvol", ["EURUSD"], opts) == (
        dash.no_update,
        dash.no_update,
        dash.no_update,
    )


def test_fxvol_layout_contains_focus_banner_and_no_subtab_outputs():
    root = fxvol_tab.layout()
    assert _find_component(root, "fxv-copilot-focus-banner") is not None

    # Tenor only without pair or subtab leaves fxv-tabs and fxv-pairs unchanged
    cmd = build_desk_page_command("/fxvol", params={"tenor": "3m"}).model_dump()
    tab_val, pairs_val, banner = fxvol_tab.apply_fxvol_copilot_command(cmd, "/fxvol", ["EURUSD"], [])
    assert tab_val is dash.no_update
    assert pairs_val is dash.no_update
    assert "Tenor 3M" in str(banner)

    # Missing both pair and tenor yields no_update banner
    cmd_tab_only = build_desk_page_command("/fxvol", subtab="tab-rv-mon").model_dump()
    tab_val, pairs_val, banner = fxvol_tab.apply_fxvol_copilot_command(cmd_tab_only, "/fxvol", ["EURUSD"], [])
    assert tab_val == "tab-rv-mon"
    assert pairs_val is dash.no_update
    assert banner is dash.no_update


def test_fx_carry_relay_end_to_end_and_route_isolation():
    root = fx_carry_tab.layout()
    assert _find_component(root, "fx-carry-copilot-focus-banner") is not None

    cmd = _invoke_and_extract_cmd(
        "configure_fx_carry_page",
        {"pair": "USD/JPY", "lookback_days": 90, "subtab": "fx-carry-lab-tab"},
    )
    tab_val, banner = fx_carry_tab.apply_fx_carry_copilot_command(cmd, "/fx-carry")
    assert tab_val == "fx-carry-lab-tab"
    assert banner is not dash.no_update
    banner_str = str(banner)
    assert "Pair USDJPY" in banner_str
    assert "Lookback 90D" in banner_str

    # Subtab-only (empty params) leaves banner untouched
    cmd_tab = build_desk_page_command("/fx-carry", subtab="fx-carry-overview-tab").model_dump()
    assert fx_carry_tab.apply_fx_carry_copilot_command(cmd_tab, "/fx-carry") == (
        "fx-carry-overview-tab",
        dash.no_update,
    )

    # Non-/fx-carry route is ignored
    assert fx_carry_tab.apply_fx_carry_copilot_command(cmd, "/fxvol") == (
        dash.no_update,
        dash.no_update,
    )


def test_portfolio_relay_resolves_integer_id_and_ignores_unrelated_routes():
    port_opts = [
        {"label": "Global Macro Fund", "value": 1},
        {"label": "Asian Rates Sleeve", "value": 2},
    ]
    cmd = _invoke_and_extract_cmd(
        "configure_portfolio_page",
        {"portfolio_name": "Global Macro Fund", "optimizer": "hrp", "subtab": "tab-opt"},
    )
    tab_val, pid_val = portfolio_tab.apply_portfolio_copilot_command(cmd, "/portfolio", port_opts)
    assert tab_val == "tab-opt"
    assert pid_val == 1
    assert isinstance(pid_val, int)

    # Alias route (/risk-parity) also consumes /portfolio command
    tab_val, pid_val = portfolio_tab.apply_portfolio_copilot_command(cmd, "/risk-parity", port_opts)
    assert tab_val == "tab-opt"
    assert pid_val == 1

    # Substring label match & exact string value match
    assert portfolio_tab._resolve_portfolio_option_value("asian rates", port_opts) == 2
    assert portfolio_tab._resolve_portfolio_option_value("2", port_opts) == 2
    assert portfolio_tab._resolve_portfolio_option_value("Nonexistent Fund", port_opts) is None

    # Unmatched portfolio returns no_update for portfolio-select while keeping valid subtab
    cmd_miss = _invoke_and_extract_cmd(
        "configure_portfolio_page",
        {"portfolio_name": "Does Not Exist", "subtab": "tab-risk"},
    )
    assert portfolio_tab.apply_portfolio_copilot_command(cmd_miss, "/portfolio", port_opts) == (
        "tab-risk",
        dash.no_update,
    )

    # Non-portfolio route is ignored
    assert portfolio_tab.apply_portfolio_copilot_command(cmd, "/rates", port_opts) == (
        dash.no_update,
        dash.no_update,
    )


@pytest.mark.parametrize(
    "opt_input,expected_strategy",
    [
        ("erc", "ERC"),
        ("markowitz", "MARKOWITZ"),
        ("hrp", "HRP"),
        ("nco", "NCO"),
        ("cvar", "CVAR"),
        ("black_litterman", "BLACK_LITTERMAN"),
        (None, "ERC"),
    ],
)
def test_render_portfolio_content_maps_optimizer_and_keeps_4arg_compat(
    opt_input: Optional[str],
    expected_strategy: str,
):
    cmd = (
        _invoke_and_extract_cmd(
            "configure_portfolio_page",
            {"optimizer": opt_input, "subtab": "tab-opt"},
        )
        if opt_input is not None
        else None
    )
    view = portfolio_tab.render_portfolio_content("tab-opt", 1, 1, "/portfolio", copilot_cmd=cmd)
    dd = _find_component(view, "opt-strategy")
    assert dd is not None
    assert dd.value == expected_strategy

    # Verify strict 4-arg backward compatibility
    fallback = portfolio_tab.render_portfolio_content("tab-opt", 1, None, "/skfolio")
    assert _find_component(fallback, "opt-strategy").value == "HRP"


def test_dash_callback_map_registers_new_consumers_without_duplicates():
    """Verify all new relay callback outputs register cleanly in app.callback_map."""
    keys = list(app.callback_map.keys())
    assert any("fxv-copilot-focus-banner.children" in k for k in keys)
    assert any("fx-carry-copilot-focus-banner.children" in k for k in keys)
    assert any("fx-carry-main-tabs.active_tab" in k for k in keys)
    assert any("portfolio-tabs.active_tab" in k and "@" in k for k in keys)
    assert any("portfolio-select.value" in k and "@" in k for k in keys)
    assert any("fxv-tabs.active_tab" in k and "@" in k for k in keys)
    assert any("fxv-pairs.value" in k and "@" in k for k in keys)

    # Ensure callback_map accepts duplicate check via Dash's internal flag / allow_duplicate keys
    for target in (
        "fxv-copilot-focus-banner.children",
        "fx-carry-copilot-focus-banner.children",
        "fx-carry-main-tabs.active_tab",
    ):
        matches = [k for k in keys if target in k]
        assert len(matches) == 1, f"Expected single callback for {target}, got {matches}"


def test_new_relay_consumer_functions_under_50_lines():
    checks = {
        WORKTREE_ROOT / "src" / "dash_app" / "tabs" / "fxvol_tab.py": ("apply_fxvol_copilot_command",),
        WORKTREE_ROOT / "src" / "dash_app" / "tabs" / "fx_carry_tab.py": ("apply_fx_carry_copilot_command",),
        WORKTREE_ROOT / "src" / "dash_app" / "tabs" / "portfolio_tab.py": (
            "_resolve_portfolio_option_value",
            "apply_portfolio_copilot_command",
            "_render_optimizer_tab",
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
            assert name in funcs, f"Missing {name} in {path.name}"
            node = funcs[name]
            length = (node.end_lineno or node.lineno) - node.lineno + 1
            assert length <= 50, f"{path.name}:{name} is {length} lines (limit 50)"
