from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph


class AgenticWorkflowState(TypedDict, total=False):
    run_card: dict[str, Any]
    status: str
    research_only: bool
    can_execute_trade: bool
    research_plan: list[dict[str, str]]
    tool_run_queue: list[dict[str, str]]
    tool_results: list[dict[str, Any]]
    synthesis: dict[str, Any]
    risk_challenge: dict[str, Any]
    approval: dict[str, Any]
    handoff: dict[str, Any]
    audit_log: list[dict[str, str]]


_WORKFLOW_STAGES: tuple[dict[str, Any], ...] = (
    {
        "id": "intake",
        "name": "Intake",
        "purpose": "Capture prompt, preset, tool choices, and research-only guardrail.",
        "requires_human_approval": False,
    },
    {
        "id": "research_plan",
        "name": "Research Plan",
        "purpose": "Translate the prompt into an ordered evidence-gathering plan.",
        "requires_human_approval": False,
    },
    {
        "id": "tool_run_queue",
        "name": "Tool Run Queue",
        "purpose": "Stage selected tools in dry-run mode before any live execution.",
        "requires_human_approval": False,
    },
    {
        "id": "synthesis",
        "name": "Synthesis",
        "purpose": "Summarize expected evidence and convert it into a research conclusion.",
        "requires_human_approval": False,
    },
    {
        "id": "risk_challenge",
        "name": "Risk Challenge",
        "purpose": "Challenge the idea before it can move into planning.",
        "requires_human_approval": False,
    },
    {
        "id": "human_approval",
        "name": "Human Approval",
        "purpose": "Stop the workflow until the PM explicitly approves a handoff.",
        "requires_human_approval": True,
    },
    {
        "id": "handoff",
        "name": "Handoff",
        "purpose": "Prepare non-executing handoff targets for planning and risk review.",
        "requires_human_approval": False,
    },
)


def agentic_workflow_stages() -> list[dict[str, Any]]:
    """Return the ordered agentic workflow stage definitions."""
    return [dict(stage) for stage in _WORKFLOW_STAGES]


def _append_audit(state: AgenticWorkflowState, stage: str, message: str) -> AgenticWorkflowState:
    audit_log = list(state.get("audit_log", []))
    audit_log.append({"stage": stage, "message": message})
    return {**state, "audit_log": audit_log}


def _selected_tools(state: AgenticWorkflowState) -> list[str]:
    run_card = state.get("run_card", {})
    return list(run_card.get("selected_tools", []))


def _handoff_targets(state: AgenticWorkflowState) -> list[str]:
    run_card = state.get("run_card", {})
    return list(run_card.get("handoffs", ["Trade Idea Funnel", "Scenario Planner", "RiskV"]))


def _intake_node(state: AgenticWorkflowState) -> AgenticWorkflowState:
    run_card = state.get("run_card", {})
    next_state: AgenticWorkflowState = {
        **state,
        "status": "intake_complete",
        "research_only": bool(run_card.get("research_only", True)),
        "can_execute_trade": False,
        "tool_results": list(state.get("tool_results", [])),
    }
    return _append_audit(next_state, "intake", "Captured research prompt and enforced no-execution guardrail.")


def _research_plan_node(state: AgenticWorkflowState) -> AgenticWorkflowState:
    selected_tools = _selected_tools(state)
    plan = [
        {
            "step": "frame_hypothesis",
            "owner": "llm_agent",
            "description": "Clarify market thesis, catalyst, timeframe, and invalidation conditions.",
        },
        {
            "step": "collect_evidence",
            "owner": ", ".join(selected_tools) if selected_tools else "tool_registry",
            "description": "Gather market, macro, RV, forecast, and risk evidence from selected tools.",
        },
        {
            "step": "challenge_trade",
            "owner": "riskv_review",
            "description": "Stress the idea for sizing, drawdown, crowdedness, and missing evidence.",
        },
    ]
    next_state = {**state, "status": "research_plan_ready", "research_plan": plan}
    return _append_audit(next_state, "research_plan", "Built ordered research plan from selected AI tools.")


def _tool_run_queue_node(state: AgenticWorkflowState) -> AgenticWorkflowState:
    queue = [
        {
            "tool_id": tool_id,
            "execution_mode": "dry_run",
            "status": "queued",
        }
        for tool_id in _selected_tools(state)
    ]
    next_state = {**state, "status": "tools_queued", "tool_run_queue": queue, "tool_results": []}
    return _append_audit(next_state, "tool_run_queue", "Queued selected tools in dry-run mode.")


def _synthesis_node(state: AgenticWorkflowState) -> AgenticWorkflowState:
    run_card = state.get("run_card", {})
    synthesis = {
        "summary": "Draft research workflow staged. Live tool evidence has not been executed.",
        "prompt": run_card.get("prompt", ""),
        "evidence_status": "pending_tool_execution",
        "recommendation_status": "not_investable_until_reviewed",
    }
    next_state = {**state, "status": "synthesis_ready", "synthesis": synthesis}
    return _append_audit(next_state, "synthesis", "Created preliminary synthesis shell without claiming live evidence.")


def _risk_challenge_node(state: AgenticWorkflowState) -> AgenticWorkflowState:
    risk_challenge = {
        "required_checks": [
            "data freshness",
            "scenario loss",
            "position crowding",
            "liquidity and stop discipline",
            "macro catalyst timing",
        ],
        "blocking_issue": "Human approval and live evidence review are required before planning handoff.",
    }
    next_state = {**state, "status": "risk_challenged", "risk_challenge": risk_challenge}
    return _append_audit(next_state, "risk_challenge", "Added mandatory risk challenge before approval.")


def _human_approval_node(state: AgenticWorkflowState) -> AgenticWorkflowState:
    approval = {
        "required": True,
        "approved": False,
        "approver": "",
        "decision": "pending",
        "note": "Workflow stops here until the PM approves a planning handoff.",
    }
    next_state = {**state, "status": "awaiting_human_approval", "approval": approval}
    return _append_audit(next_state, "human_approval", "Stopped workflow at PM approval gate.")


def _handoff_node(state: AgenticWorkflowState) -> AgenticWorkflowState:
    handoff = {
        "targets": _handoff_targets(state),
        "enabled": False,
        "reason": "Approval is pending; no trade execution is permitted.",
    }
    next_state = {
        **state,
        "status": "awaiting_human_approval",
        "can_execute_trade": False,
        "handoff": handoff,
    }
    return _append_audit(next_state, "handoff", "Prepared planning handoff targets but kept them disabled.")


def compile_agentic_research_workflow():
    """Compile the LangGraph workflow used by the AI Command Center."""
    workflow = StateGraph(AgenticWorkflowState)
    workflow.add_node("intake", _intake_node)
    workflow.add_node("research_plan", _research_plan_node)
    workflow.add_node("tool_run_queue", _tool_run_queue_node)
    workflow.add_node("synthesis", _synthesis_node)
    workflow.add_node("risk_challenge", _risk_challenge_node)
    workflow.add_node("human_approval", _human_approval_node)
    workflow.add_node("handoff", _handoff_node)

    workflow.add_edge(START, "intake")
    workflow.add_edge("intake", "research_plan")
    workflow.add_edge("research_plan", "tool_run_queue")
    workflow.add_edge("tool_run_queue", "synthesis")
    workflow.add_edge("synthesis", "risk_challenge")
    workflow.add_edge("risk_challenge", "human_approval")
    workflow.add_edge("human_approval", "handoff")
    workflow.add_edge("handoff", END)
    return workflow.compile()


def run_research_workflow(run_card: dict[str, Any]) -> AgenticWorkflowState:
    """Run a research-only agentic workflow and return the final auditable state."""
    initial_state: AgenticWorkflowState = {
        "run_card": dict(run_card),
        "status": "draft",
        "research_only": True,
        "can_execute_trade": False,
        "tool_results": [],
        "audit_log": [],
    }
    return compile_agentic_research_workflow().invoke(initial_state)


def approve_workflow_run(state: AgenticWorkflowState, approver: str = 'PM', note: str = '') -> AgenticWorkflowState:
    """Transition a workflow state from awaiting_human_approval to approved."""
    approved_state = dict(state)
    approval = {
        'required': True,
        'approved': True,
        'approver': approver or 'PM',
        'decision': 'approved',
        'note': note or 'Approved for planning handoff and risk review.',
    }
    handoff = {
        'targets': _handoff_targets(approved_state),
        'enabled': True,
        'reason': 'PM approval granted; ready for staging in downstream planning workbenches.',
    }
    approved_state['status'] = 'approved'
    approved_state['approval'] = approval
    approved_state['handoff'] = handoff
    return _append_audit(approved_state, 'human_approval', f'Workflow approved by {approver}: {note or "Ready for planning."}')


def reject_workflow_run(state: AgenticWorkflowState, reviewer: str = 'PM', reason: str = '') -> AgenticWorkflowState:
    """Transition a workflow state to rejected."""
    rejected_state = dict(state)
    approval = {
        'required': True,
        'approved': False,
        'approver': reviewer or 'PM',
        'decision': 'rejected',
        'note': reason or 'Rejected during PM review.',
    }
    handoff = {
        'targets': _handoff_targets(rejected_state),
        'enabled': False,
        'reason': f'Rejected by {reviewer}: {reason or "Did not pass review."}',
    }
    rejected_state['status'] = 'rejected'
    rejected_state['approval'] = approval
    rejected_state['handoff'] = handoff
    return _append_audit(rejected_state, 'human_approval', f'Workflow rejected by {reviewer}: {reason or "Did not pass review."}')


def workflow_to_scenario_prefill(state: AgenticWorkflowState) -> dict[str, str]:
    """Extract prefill parameters for Scenario Planner from a workflow run."""
    run_card = state.get('run_card', {})
    prompt = run_card.get('prompt', '')
    preset_id = run_card.get('preset_id', '')
    return {
        'scenario_idea_title': prompt[:80] if prompt else f'AI Strategy: {preset_id}',
        'scenario_idea_thesis': prompt,
        'scenario_idea_source': f'AI Command Center ({preset_id})',
    }


def workflow_to_backtest_prefill(state: AgenticWorkflowState) -> dict[str, Any]:
    """Extract prefill parameters for Strategy Backtester from a workflow run."""
    run_card = state.get('run_card', {})
    prompt = run_card.get('prompt', '').lower()
    selected_tools = run_card.get('selected_tools', [])

    if 'cnh' in prompt or 'usdcnh' in prompt:
        return {'bt_symbol': 'USDCNH Curncy', 'bt_strategy': 'vol_risk', 'bt_mode': 'vectorized'}
    if 'aud' in prompt or 'audusd' in prompt:
        return {'bt_symbol': 'AUDUSD Curncy', 'bt_strategy': 'dnt_barrier', 'bt_mode': 'vectorized'}
    if 'rates_rv_scanner' in selected_tools or 'rates' in prompt:
        return {'bt_symbol': 'USGG10YR Index', 'bt_strategy': 'global_rates_pca', 'bt_mode': 'vectorized'}
    return {'bt_symbol': 'EURUSD Curncy', 'bt_strategy': 'momentum', 'bt_mode': 'vectorized'}
