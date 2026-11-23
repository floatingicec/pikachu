from __future__ import annotations

from datetime import datetime, timezone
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
        "id": "handoff",
        "name": "Handoff",
        "purpose": "Prepare non-executing handoff targets for planning and risk review.",
        "requires_human_approval": False,
    },
)


def agentic_workflow_stages() -> list[dict[str, Any]]:
    """Return the ordered agentic workflow stage definitions."""
    return [dict(stage) for stage in _WORKFLOW_STAGES]


_TOOL_CATALOG: tuple[dict[str, str], ...] = (
    {
        "id": "llm_agent",
        "route": "llm",
        "name": "LLM Assistant",
        "purpose": "Tool-aware market, macro, portfolio, and workflow reasoning.",
        "asset_classes": "FX, Rates, Equities, Commodities, Macro",
        "handoff": "Research note, tool trace, and next-step recommendation.",
    },
    {
        "id": "kronos_forecast",
        "route": "kronos",
        "name": "Kronos Forecast",
        "purpose": "Foundation-model price-path forecast from OHLC history.",
        "asset_classes": "FX, Equities, Futures",
        "handoff": "Directional path and projected range for scenario design.",
    },
    {
        "id": "quantamental",
        "route": "quantamental",
        "name": "Quantamental",
        "purpose": "Macro betas, nowcast framing, and cross-sectional ranking.",
        "asset_classes": "Macro, Rates, FX, Equities",
        "handoff": "Evidence package for candidate screening.",
    },
    {
        "id": "obsidian_vault",
        "route": "obsidian",
        "name": "Obsidian Vault",
        "purpose": "Read-only research note retrieval and thematic recall.",
        "asset_classes": "Research Memory",
        "handoff": "Linked notes and thesis evidence.",
    },
    {
        "id": "rates_rv_scanner",
        "route": "rates",
        "name": "Rates RV Scanner",
        "purpose": "Rates dislocation, curve, carry, and roll-down evidence.",
        "asset_classes": "Rates",
        "handoff": "Candidate rates trades for the idea funnel.",
    },
    {
        "id": "fx_trade_scanner",
        "route": "trade_scanner",
        "name": "FX Trade Scanner",
        "purpose": "FX carry, forward-value, and signal initiation evidence.",
        "asset_classes": "FX",
        "handoff": "Candidate FX trades for the idea funnel.",
    },
    {
        "id": "riskv_review",
        "route": "riskv",
        "name": "RiskV",
        "purpose": "Pre-trade relative value, carry, bucket risk, and what-if review.",
        "asset_classes": "Cross-Asset",
        "handoff": "Risk review before scenario or expression selection.",
    },
    {
        "id": "trading_agents_debate",
        "route": "tagents",
        "name": "TradingAgents Multi-Agent Debate",
        "purpose": "Live LangGraph multi-agent market evidence, bull/bear debate, risk sizing, and PM verdict.",
        "asset_classes": "FX, Rates, Equities, Commodities, Macro",
        "handoff": "Research-only multi-agent verdict, risk metrics, and audit trail.",
    },
)

_COMMITTEE_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "macro_rates_fx_desk",
        "name": "Macro Rates FX Desk",
        "brief": "Convert macro context into FX, rates, and curve-expression trade candidates.",
        "tool_ids": ["llm_agent", "quantamental", "rates_rv_scanner", "fx_trade_scanner", "riskv_review"],
        "outputs": "Candidate trades, evidence summary, invalidation levels, and staging path.",
    },
    {
        "id": "g10_policy_decoupling",
        "name": "G10 Policy Decoupling Desk",
        "brief": "Monetary policy divergence tracking: Fed rate cut repricing vs ECB hold & BOJ normalization (Long EURUSD / Short USDJPY).",
        "tool_ids": ["llm_agent", "quantamental", "fx_trade_scanner", "rates_rv_scanner", "riskv_review"],
        "outputs": "Relative value FX candidates, policy rate differentials, and roll execution paths.",
    },
    {
        "id": "ust_curve_steepener",
        "name": "Treasury Curve Steepener Committee",
        "brief": "Duration-neutral 2s10s SOFR/UST curve steepener analysis across bull and bear steepening regimes.",
        "tool_ids": ["rates_rv_scanner", "llm_agent", "riskv_review", "quantamental"],
        "outputs": "DV01 hedge ratios, butterfly dislocation metrics, and term premium projections.",
    },
    {
        "id": "asian_ndf_carry_gamma",
        "name": "Asian NDF Carry & Gamma Desk",
        "brief": "Asian 1M NDF outright vs forward carry harvesting (USD/CNH short vol @ 3%, INR vs CNH) with 25-Delta OTM Put gamma overlays.",
        "tool_ids": ["fx_trade_scanner", "kronos_forecast", "riskv_review", "llm_agent"],
        "outputs": "Net carry Sharpe, roll fixing schedules, and option hedging drag calculations.",
    },
    {
        "id": "real_assets_inflation",
        "name": "Real Assets & Inflation Committee",
        "brief": "Cross-asset real asset allocation: Long Gold Spot vs US 10Y TIPS real yields and de-dollarization flows.",
        "tool_ids": ["quantamental", "obsidian_vault", "llm_agent", "riskv_review"],
        "outputs": "Real yield beta regressions, CFTC net speculative positioning, and TD countdown exhaustion.",
    },
    {
        "id": "commodity_roll_backwardation",
        "name": "Commodity Term Structure Desk",
        "brief": "Energy physical tightness and prompt backwardation roll yield capture (Brent/WTI vs Crack Spreads).",
        "tool_ids": ["kronos_forecast", "quantamental", "riskv_review", "llm_agent"],
        "outputs": "Forward curve slopes, storage seasonality betas, and roll yield carry metrics.",
    },
    {
        "id": "macro_political_cycles",
        "name": "Macro Political Cycles & Event Study Desk",
        "brief": "Event-driven cross-asset studies across US Presidential/Midterm election cycles and central bank rate shocks.",
        "tool_ids": ["quantamental", "obsidian_vault", "llm_agent", "fx_trade_scanner"],
        "outputs": "Historical drawdowns, recovery trajectories, and realized PnL vectors.",
    },
    {
        "id": "asian_flow_microstructure",
        "name": "Asian Microstructure & Flow Tracker",
        "brief": "Institutional foreign flow monitoring (KOSPFNET / China Southbound) and Asian FX idiosyncratic pressure.",
        "tool_ids": ["quantamental", "fx_trade_scanner", "rates_rv_scanner", "llm_agent"],
        "outputs": "Flow regression betas, multi-currency basket signals, and liquidity warnings.",
    },
    {
        "id": "risk_committee",
        "name": "Risk Committee",
        "brief": "Challenge a candidate trade before it reaches scenario planning.",
        "tool_ids": ["llm_agent", "riskv_review", "obsidian_vault"],
        "outputs": "Key risks, missing evidence, hedge ideas, and reject/advance recommendation.",
    },
    {
        "id": "trade_expression_committee",
        "name": "Trade Expression Committee",
        "brief": "Compare spot, forwards, rates curves, and option-style expressions (e.g. AUD/USD DNT 2% Barrier).",
        "tool_ids": ["llm_agent", "kronos_forecast", "rates_rv_scanner", "riskv_review"],
        "outputs": "Expression shortlist with payoff, catalyst, and risk-control notes.",
    },
    {
        "id": "research_memory_review",
        "name": "Research Memory Review",
        "brief": "Pull prior notes and compare them against current market evidence.",
        "tool_ids": ["llm_agent", "obsidian_vault", "quantamental"],
        "outputs": "Thesis continuity check and evidence deltas.",
    },
)


def ai_tool_catalog() -> list[dict[str, str]]:
    return [dict(tool) for tool in _TOOL_CATALOG]


def ai_committee_presets() -> list[dict[str, Any]]:
    return [
        {
            **preset,
            "tool_ids": list(preset["tool_ids"]),
        }
        for preset in _COMMITTEE_PRESETS
    ]


def build_research_run_card(
    prompt: str,
    preset_id: str,
    selected_tools: list[str],
    created_at: str | None = None,
) -> dict[str, Any]:
    timestamp = created_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return {
        "created_at": timestamp,
        "status": "draft",
        "research_only": True,
        "guardrail": "Research and staging only. No execution.",
        "prompt": prompt.strip(),
        "preset_id": preset_id,
        "selected_tools": list(selected_tools),
        "evidence": [],
        "warnings": [],
        "handoffs": ["Trade Idea Funnel", "Scenario Planner", "RiskV"],
    }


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


def _intake_node(state: dict[str, Any]) -> dict[str, Any]:
    run_card = state.get("run_card", {})
    next_state: AgenticWorkflowState = {
        **state,
        "status": "intake_complete",
        "research_only": bool(run_card.get("research_only", True)),
        "can_execute_trade": False,
        "tool_results": list(state.get("tool_results", [])),
    }
    return _append_audit(next_state, "intake", "Captured research prompt and enforced no-execution guardrail.")


def _research_plan_node(state: dict[str, Any]) -> dict[str, Any]:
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


def _tool_run_queue_node(state: dict[str, Any]) -> dict[str, Any]:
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


def _synthesis_node(state: dict[str, Any]) -> dict[str, Any]:
    run_card = state.get("run_card", {})
    synthesis = {
        "summary": "Draft research workflow staged. Live tool evidence has not been executed.",
        "prompt": run_card.get("prompt", ""),
        "evidence_status": "pending_tool_execution",
        "recommendation_status": "not_investable_until_reviewed",
    }
    next_state = {**state, "status": "synthesis_ready", "synthesis": synthesis}
    return _append_audit(next_state, "synthesis", "Created preliminary synthesis shell without claiming live evidence.")


def _risk_challenge_node(state: dict[str, Any]) -> dict[str, Any]:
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


def _human_approval_node(state: dict[str, Any]) -> dict[str, Any]:
    approval = {
        "required": True,
        "approved": False,
        "approver": "",
        "decision": "pending",
        "note": "Workflow stops here until the PM explicitly approves a planning handoff.",
    }
    next_state = {**state, "status": "awaiting_human_approval", "approval": approval}
    return _append_audit(next_state, "human_approval", "Stopped workflow at PM approval gate.")


def _handoff_node(state: dict[str, Any]) -> dict[str, Any]:
    approval = {
        "required": False,
        "approved": True,
        "approver": "system",
        "decision": "auto_approved",
        "note": "Automated direct handoff enabled; research-only guardrail remains active.",
    }
    handoff = {
        "targets": _handoff_targets(state),
        "enabled": True,
        "reason": "Automated direct handoff enabled; no trade execution is permitted.",
    }
    next_state = {
        **state,
        "status": "completed",
        "can_execute_trade": False,
        "approval": approval,
        "handoff": handoff,
    }
    return _append_audit(next_state, "handoff", "Prepared and enabled planning handoff targets.")


def compile_agentic_research_workflow():
    """Compile the LangGraph workflow used by the AI Command Center."""
    workflow = StateGraph(dict)
    workflow.add_node("intake", _intake_node)
    workflow.add_node("research_plan", _research_plan_node)
    workflow.add_node("tool_run_queue", _tool_run_queue_node)
    workflow.add_node("synthesis", _synthesis_node)
    workflow.add_node("risk_challenge", _risk_challenge_node)
    workflow.add_node("handoff", _handoff_node)

    workflow.add_edge(START, "intake")
    workflow.add_edge("intake", "research_plan")
    workflow.add_edge("research_plan", "tool_run_queue")
    workflow.add_edge("tool_run_queue", "synthesis")
    workflow.add_edge("synthesis", "risk_challenge")
    workflow.add_edge("risk_challenge", "handoff")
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


def build_agentic_workflow_record(run_card: dict[str, Any]) -> dict[str, Any]:
    return dict(run_research_workflow(run_card))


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


def run_multi_agent_debate(
    ticker: str,
    as_of_date: str | None = None,
    provider: str = "active",
    use_llm: bool = True,
    debate_rounds: int = 1,
    dao_client: Any = None,
    sidecar_store: Any = None,
    llm_invoker: Any = None,
) -> dict[str, Any]:
    """Run the live LangGraph TradingAgents multi-agent debate workflow (research-only)."""
    from src.core.trading_agents_graph import run_trading_agents_debate

    return run_trading_agents_debate(
        ticker=ticker,
        as_of_date=as_of_date,
        provider=provider,
        use_llm=use_llm,
        debate_rounds=debate_rounds,
        dao_client=dao_client,
        sidecar_store=sidecar_store,
        llm_invoker=llm_invoker,
    )
