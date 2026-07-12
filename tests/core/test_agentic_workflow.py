from src.core.agentic_workflow import (
    agentic_workflow_stages,
    compile_agentic_research_workflow,
    run_research_workflow,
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
