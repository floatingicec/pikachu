import json

from src.dashboard.engines.trade_idea_funnel_engine import TradeIdeaFunnelEngine
from src.dash_app.tabs.backtest_tab import (
    apply_backtest_prefill,
    parse_backtest_prefill,
    render_backtest_prefill_context,
    render_params,
)
from src.dash_app.tabs.scenario_tab import (
    apply_scenario_prefill,
    parse_scenario_prefill,
    render_scenario_prefill_context,
)
from src.dash_app.tabs.signal_radar_tab import (
    apply_signal_prefill,
    parse_signal_prefill,
    render_signal_prefill_context,
)


def _search(payload):
    return f"?prefill={TradeIdeaFunnelEngine.encode_prefill_payload(payload)}"


def _walk(component):
    if isinstance(component, (list, tuple)):
        for child in component:
            yield from _walk(child)
        return
    if component is None:
        return
    yield component
    children = getattr(component, "children", None)
    if children is not None:
        yield from _walk(children)


def _text(component):
    parts = []
    for child in _walk(component):
        children = getattr(child, "children", None)
        if isinstance(children, str):
            parts.append(children)
    return " ".join(parts)


def test_parse_backtest_prefill_returns_control_values_from_url_payload():
    values = parse_backtest_prefill(
        _search(
            {
                "bt_symbol": "USDJPY Curncy",
                "bt_strategy": "momentum",
                "bt_mode": "vectorized",
                "bt_params": {"mom_period": 20},
                "bt_validation_note": "Validate carry candidate.",
            }
        )
    )

    assert values["symbol"] == "USDJPY Curncy"
    assert values["strategy"] == "momentum"
    assert values["mode"] == "vectorized"
    assert values["params"]["mom_period"] == 20
    assert "carry candidate" in values["note"]


def test_parse_signal_prefill_returns_form_values_from_url_payload():
    values = parse_signal_prefill(
        _search(
            {
                "sig_name": "USDJPY_LONG_FX_Carry",
                "sig_target": "USDJPY Curncy",
                "sig_engine": "TermStructureCarry",
                "sig_params": {"rolling_window": 60, "z_threshold": 2.0},
                "sig_desc": "Carry signal candidate.",
            }
        )
    )

    assert values["name"] == "USDJPY_LONG_FX_Carry"
    assert values["target"] == "USDJPY Curncy"
    assert values["engine"] == "TermStructureCarry"
    assert json.loads(values["params"])["z_threshold"] == 2.0
    assert values["description"] == "Carry signal candidate."


def test_parse_scenario_prefill_returns_manual_trade_values_from_url_payload():
    values = parse_scenario_prefill(
        _search(
            {
                "idea_name": "USDJPY LONG",
                "idea_ticker": "USDJPY",
                "idea_direction": "LONG",
                "idea_thesis": "Carry evidence.",
            }
        )
    )

    assert values["name"] == "USDJPY LONG"
    assert values["instrument"] == "USDJPY"
    assert values["direction"] == 1
    assert values["thesis"] == "Carry evidence."


def test_parse_target_prefills_return_empty_dicts_for_bad_payloads():
    assert parse_backtest_prefill("?prefill=bad") == {}
    assert parse_signal_prefill("?prefill=bad") == {}
    assert parse_scenario_prefill("?prefill=bad") == {}


def test_apply_backtest_prefill_returns_dropdown_values_for_url_payload():
    result = apply_backtest_prefill(
        _search({"bt_symbol": "USDJPY Curncy", "bt_strategy": "momentum", "bt_mode": "vectorized"})
    )

    assert result == ("USDJPY Curncy", "momentum", "vectorized")


def test_render_backtest_params_uses_prefill_parameter_defaults():
    rendered = render_params(
        "momentum",
        _search(
            {
                "bt_strategy": "momentum",
                "bt_params": {"mom_period": 20, "threshold": 0.002},
            }
        ),
    )

    values = {
        component.id["name"]: component.value
        for component in _walk(rendered)
        if isinstance(getattr(component, "id", None), dict)
    }

    assert values["mom_period"] == 20
    assert values["threshold"] == 0.2


def test_apply_signal_prefill_returns_form_values_for_url_payload():
    result = apply_signal_prefill(
        _search(
            {
                "sig_name": "USDJPY_LONG_FX_Carry",
                "sig_target": "USDJPY Curncy",
                "sig_engine": "TermStructureCarry",
                "sig_params": {"rolling_window": 60},
                "sig_desc": "Carry signal candidate.",
            }
        )
    )

    assert result[0] == "USDJPY_LONG_FX_Carry"
    assert result[1] == "USDJPY Curncy"
    assert result[2] == "TermStructureCarry"
    assert result[3] == "Carry signal candidate."
    assert json.loads(result[4])["rolling_window"] == 60
    assert result[5] == "create-signal"


def test_apply_scenario_prefill_returns_manual_trade_values_for_url_payload():
    result = apply_scenario_prefill(
        _search({"idea_name": "USDJPY LONG", "idea_ticker": "USDJPY", "idea_direction": "LONG"})
    )

    assert result == ("USDJPY LONG", "USDJPY", 1, "trade-ideas")


def test_backtest_prefill_context_surfaces_validation_note():
    rendered = render_backtest_prefill_context(
        _search(
            {
                "bt_symbol": "USDJPY Curncy",
                "bt_strategy": "momentum",
                "bt_validation_note": "Validate the carry candidate before sizing.",
            }
        )
    )

    text = _text(rendered)
    assert "Trade Idea Funnel" in text
    assert "USDJPY Curncy" in text
    assert "momentum" in text
    assert "carry candidate" in text


def test_signal_prefill_context_surfaces_signal_draft():
    rendered = render_signal_prefill_context(
        _search(
            {
                "sig_name": "USDJPY_LONG_FX_Carry",
                "sig_target": "USDJPY Curncy",
                "sig_engine": "TermStructureCarry",
                "sig_desc": "Carry signal candidate.",
            }
        )
    )

    text = _text(rendered)
    assert "Trade Idea Funnel" in text
    assert "USDJPY_LONG_FX_Carry" in text
    assert "TermStructureCarry" in text
    assert "Carry signal candidate" in text


def test_scenario_prefill_context_surfaces_trade_thesis():
    rendered = render_scenario_prefill_context(
        _search(
            {
                "idea_name": "USDJPY LONG",
                "idea_ticker": "USDJPY",
                "idea_direction": "LONG",
                "idea_thesis": "Carry evidence.",
            }
        )
    )

    text = _text(rendered)
    assert "Trade Idea Funnel" in text
    assert "USDJPY LONG" in text
    assert "LONG USDJPY" in text
    assert "Carry evidence" in text
