from src.core.agentic_workflow import (
    agentic_workflow_stages,
    compile_agentic_research_workflow,
    run_research_workflow,
    approve_workflow_run,
    reject_workflow_run,
    workflow_to_scenario_prefill,
    workflow_to_backtest_prefill,
)


def _sample_run_card():
    return {
        "created_at": "2026-07-12T05:00:00Z",
        "status": "draft",
        "research_only": True,
        "guardrail": "Research and staging only. No execution.",
        "prompt": "Review USD rates steepener versus USDJPY upside",
        "preset_id": "macro_rates_fx_desk",
        "selected_tools": ["llm_agent", "rates_rv_scanner", "riskv_review"],
        "evidence": [],
        "warnings": [],
        "handoffs": ["Trade Idea Funnel", "Scenario Planner", "RiskV"],
    }


def test_agentic_workflow_has_research_to_approval_stages():
    stages = agentic_workflow_stages()

    assert [stage["id"] for stage in stages] == [
        "intake",
        "research_plan",
        "tool_run_queue",
        "synthesis",
        "risk_challenge",
        "human_approval",
        "handoff",
    ]
    assert stages[-2]["requires_human_approval"] is True


def test_compile_agentic_research_workflow_uses_langgraph():
    workflow = compile_agentic_research_workflow()

    assert workflow is not None
    assert "intake" in workflow.nodes
    assert "handoff" in workflow.nodes


def test_run_research_workflow_builds_auditable_research_only_state():
    result = run_research_workflow(_sample_run_card())

    assert result["status"] == "awaiting_human_approval"
    assert result["research_only"] is True
    assert result["can_execute_trade"] is False
    assert result["approval"]["required"] is True
    assert result["approval"]["approved"] is False
    assert result["handoff"]["targets"] == ["Trade Idea Funnel", "Scenario Planner", "RiskV"]
    assert [entry["stage"] for entry in result["audit_log"]] == [
        "intake",
        "research_plan",
        "tool_run_queue",
        "synthesis",
        "risk_challenge",
        "human_approval",
        "handoff",
    ]


def test_run_research_workflow_queues_selected_tools_without_execution():
    result = run_research_workflow(_sample_run_card())

    queued_tools = [item["tool_id"] for item in result["tool_run_queue"]]
    assert queued_tools == ["llm_agent", "rates_rv_scanner", "riskv_review"]
    assert all(item["execution_mode"] == "dry_run" for item in result["tool_run_queue"])
    assert result["tool_results"] == []


def test_approve_workflow_run_transitions_state_and_enables_handoff():
    initial = run_research_workflow(_sample_run_card())
    assert initial["status"] == "awaiting_human_approval"
    assert initial["handoff"]["enabled"] is False

    approved = approve_workflow_run(initial, approver="PM Carson", note="Conviction high, stage for sizing.")
    assert approved["status"] == "approved"
    assert approved["approval"]["approved"] is True
    assert approved["approval"]["approver"] == "PM Carson"
    assert approved["handoff"]["enabled"] is True
    assert any("Workflow approved by PM Carson" in entry["message"] for entry in approved["audit_log"])


def test_reject_workflow_run_transitions_state():
    initial = run_research_workflow(_sample_run_card())
    rejected = reject_workflow_run(initial, reviewer="PM Carson", reason="Catalyst timing too uncertain.")

    assert rejected["status"] == "rejected"
    assert rejected["approval"]["approved"] is False
    assert rejected["handoff"]["enabled"] is False
    assert any("Workflow rejected by PM Carson" in entry["message"] for entry in rejected["audit_log"])


def test_workflow_to_scenario_and_backtest_prefill():
    run_card = {
        "prompt": "Sell USDCNH 1M Vol when at 3%",
        "preset_id": "asian_ndf_carry_gamma",
        "selected_tools": ["fx_trade_scanner", "kronos_forecast"],
    }
    state = run_research_workflow(run_card)
    scen_prefill = workflow_to_scenario_prefill(state)
    bt_prefill = workflow_to_backtest_prefill(state)

    assert "USDCNH" in scen_prefill["scenario_idea_thesis"]
    assert bt_prefill["bt_symbol"] == "USDCNH Curncy"
    assert bt_prefill["bt_strategy"] == "vol_risk"
