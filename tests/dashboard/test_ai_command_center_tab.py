from src.dash_app.tabs.ai_command_center_tab import (
    ai_committee_presets,
    ai_tool_catalog,
    build_agentic_workflow_record,
    build_research_run_card,
)


def test_ai_tool_catalog_covers_existing_ai_workbenches():
    routes = {tool["route"] for tool in ai_tool_catalog()}

    assert {"quantamental", "llm", "kronos", "obsidian"}.issubset(routes)


def test_committee_presets_reference_valid_tools():
    valid_tool_ids = {tool["id"] for tool in ai_tool_catalog()}
    presets = {preset["id"]: preset for preset in ai_committee_presets()}

    assert {"macro_rates_fx_desk", "risk_committee"}.issubset(presets)
    for preset in presets.values():
        assert preset["tool_ids"]
        assert set(preset["tool_ids"]).issubset(valid_tool_ids)


def test_build_research_run_card_is_research_only_and_auditable():
    card = build_research_run_card(
        prompt="Review USD rates steepener versus USDJPY upside",
        preset_id="macro_rates_fx_desk",
        selected_tools=["llm_agent", "kronos_forecast"],
        created_at="2026-07-12T05:00:00Z",
    )

    assert card["status"] == "draft"
    assert card["research_only"] is True
    assert card["prompt"] == "Review USD rates steepener versus USDJPY upside"
    assert card["preset_id"] == "macro_rates_fx_desk"
    assert card["selected_tools"] == ["llm_agent", "kronos_forecast"]
    assert card["created_at"] == "2026-07-12T05:00:00Z"
    assert card["guardrail"] == "Research and staging only. No execution."
    assert card["handoffs"] == ["Trade Idea Funnel", "Scenario Planner", "RiskV"]


def test_build_agentic_workflow_record_stops_at_human_approval():
    card = build_research_run_card(
        prompt="Review USD rates steepener versus USDJPY upside",
        preset_id="macro_rates_fx_desk",
        selected_tools=["llm_agent", "rates_rv_scanner", "riskv_review"],
        created_at="2026-07-12T05:00:00Z",
    )

    workflow = build_agentic_workflow_record(card)

    assert workflow["status"] == "completed"
    assert workflow["can_execute_trade"] is False
    assert workflow["approval"]["required"] is False
    assert workflow["approval"]["approved"] is True
    assert workflow["handoff"]["enabled"] is True
    assert [item["tool_id"] for item in workflow["tool_run_queue"]] == [
        "llm_agent",
        "rates_rv_scanner",
        "riskv_review",
    ]
