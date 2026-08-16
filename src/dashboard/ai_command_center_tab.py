from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pandas as pd
import streamlit as st

from src.core.agentic_workflow import agentic_workflow_stages, run_research_workflow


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
        "brief": "Asian 1M NDF outright vs forward carry harvesting (INR/USD vs CNH) with 25-Delta OTM Put gamma overlays.",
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
        "outputs": "Forward curve slopes, calendar roll yields, and CTA trend-following status.",
    },
    {
        "id": "equity_tail_risk_asymmetry",
        "name": "Equity Tail Risk & Skew Committee",
        "brief": "Asymmetric downside crash protection: Long 3M SPX Put Spreads financed by weekly short OTM call overwrites.",
        "tool_ids": ["kronos_forecast", "riskv_review", "llm_agent", "obsidian_vault"],
        "outputs": "Put-call skew z-scores, net theta decay estimates, and 99% CVaR stress metrics.",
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
        "brief": "Compare spot, forwards, rates curves, and option-style expressions.",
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
    """Return the AI command center's tool catalog."""
    return [dict(tool) for tool in _TOOL_CATALOG]


def ai_committee_presets() -> list[dict[str, Any]]:
    """Return research-only AI committee presets."""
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
    """Build a draft research run card without executing any tool."""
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


def build_agentic_workflow_record(run_card: dict[str, Any]) -> dict[str, Any]:
    """Run the research-only LangGraph workflow for a draft run card."""
    return dict(run_research_workflow(run_card))


def _open_section(section: str) -> None:
    st.session_state.current_section = section
    st.rerun()


def _tool_lookup() -> dict[str, dict[str, str]]:
    return {tool["id"]: tool for tool in ai_tool_catalog()}


def _init_state() -> None:
    st.session_state.setdefault("ai_research_runs", [])
    st.session_state.setdefault("ai_workflow_runs", [])
    st.session_state.setdefault("ai_hypotheses", [])


def _render_command_center() -> None:
    st.markdown("### AI Command Center")
    st.caption("Research-run control plane inspired by Vibe-Trading: prompts become auditable drafts before they move into planning.")
    st.warning("Research and staging only. This page cannot execute trades.", icon=":material/security:")

    catalog = ai_tool_catalog()
    presets = ai_committee_presets()
    tool_lookup = _tool_lookup()

    metric_cols = st.columns(4)
    metric_cols[0].metric("AI Workbenches", len(catalog))
    metric_cols[1].metric("Committee Presets", len(presets))
    metric_cols[2].metric("Draft Runs", len(st.session_state["ai_research_runs"]))
    metric_cols[3].metric("Workflow Runs", len(st.session_state["ai_workflow_runs"]))

    preset_names = {preset["name"]: preset for preset in presets}
    selected_name = st.selectbox("Committee preset", list(preset_names), key="ai_cc_preset")
    preset = preset_names[selected_name]
    default_tools = [tool_lookup[tool_id]["name"] for tool_id in preset["tool_ids"] if tool_id in tool_lookup]
    st.info(f"{preset['brief']}\n\nExpected output: {preset['outputs']}")

    prompt = st.text_area(
        "Research prompt",
        value="Review the best FX/rates trade candidates for the next policy catalyst.",
        height=110,
        key="ai_cc_prompt",
    )
    selected_tool_names = st.multiselect(
        "Tools to include in the run card",
        [tool["name"] for tool in catalog],
        default=default_tools,
        key="ai_cc_tools",
    )
    name_to_id = {tool["name"]: tool["id"] for tool in catalog}

    if st.button("Create Draft Research Run", type="primary", use_container_width=True):
        card = build_research_run_card(
            prompt=prompt,
            preset_id=str(preset["id"]),
            selected_tools=[name_to_id[name] for name in selected_tool_names if name in name_to_id],
        )
        st.session_state["ai_research_runs"].insert(0, card)
        st.toast("Draft research run created.", icon=":material/fact_check:")

    if st.button("Run Agentic Workflow (Dry Run)", use_container_width=True):
        card = build_research_run_card(
            prompt=prompt,
            preset_id=str(preset["id"]),
            selected_tools=[name_to_id[name] for name in selected_tool_names if name in name_to_id],
        )
        workflow = build_agentic_workflow_record(card)
        st.session_state["ai_research_runs"].insert(0, card)
        st.session_state["ai_workflow_runs"].insert(0, workflow)
        st.toast("Agentic dry-run workflow staged for approval.", icon=":material/account_tree:")

    st.markdown("#### Source Workbenches")
    cols = st.columns(4)
    for idx, tool in enumerate(catalog[:4]):
        with cols[idx % 4]:
            if st.button(tool["name"], key=f"ai_cc_open_{tool['id']}", use_container_width=True):
                _open_section(tool["route"])


def _render_research_runs() -> None:
    st.markdown("### Research Runs")
    runs = st.session_state["ai_research_runs"]
    if not runs:
        st.info("No draft runs yet. Create one from the Command Center tab.")
        return

    display_rows = [
        {
            "created_at": run["created_at"],
            "status": run["status"],
            "preset_id": run["preset_id"],
            "tools": ", ".join(run["selected_tools"]),
            "prompt": run["prompt"],
        }
        for run in runs
    ]
    st.dataframe(pd.DataFrame(display_rows), width="stretch", hide_index=True)
    with st.expander("Latest run card"):
        st.json(runs[0])


def _render_agentic_workflow() -> None:
    st.markdown("### Agentic Workflow")
    st.caption("LangGraph-backed research workflow: stage evidence, challenge risk, stop at human approval.")
    st.warning("The workflow is dry-run only. It cannot execute trades or approve its own handoff.", icon=":material/security:")

    stage_rows = [
        {
            "Stage": stage["name"],
            "ID": stage["id"],
            "Purpose": stage["purpose"],
            "Human Approval": "Yes" if stage["requires_human_approval"] else "No",
        }
        for stage in agentic_workflow_stages()
    ]
    st.dataframe(pd.DataFrame(stage_rows), width="stretch", hide_index=True)

    workflows = st.session_state["ai_workflow_runs"]
    if not workflows:
        st.info("No workflow runs yet. Use 'Run Agentic Workflow (Dry Run)' from the Command Center tab.")
        return

    latest = workflows[0]
    metric_cols = st.columns(4)
    metric_cols[0].metric("Status", latest["status"])
    metric_cols[1].metric("Queued Tools", len(latest.get("tool_run_queue", [])))
    metric_cols[2].metric("Audit Steps", len(latest.get("audit_log", [])))
    metric_cols[3].metric("Trade Execution", "Blocked")

    st.markdown("#### Latest Workflow Audit")
    st.dataframe(pd.DataFrame(latest.get("audit_log", [])), width="stretch", hide_index=True)

    with st.expander("Latest workflow state"):
        st.json(latest)


def _render_hypotheses() -> None:
    st.markdown("### Hypothesis Registry")
    st.caption("A light-weight thesis ledger for tracking ideas before they become trades.")

    with st.form("ai_hypothesis_form", clear_on_submit=True):
        title = st.text_input("Hypothesis title")
        thesis = st.text_area("Thesis")
        status = st.selectbox("Status", ["exploring", "testing", "validated", "rejected", "monitoring"])
        asset_class = st.selectbox("Primary asset class", ["FX", "Rates", "FX Options", "Equities", "Commodities", "Cross-Asset"])
        submitted = st.form_submit_button("Add Hypothesis")

    if submitted and title.strip() and thesis.strip():
        st.session_state["ai_hypotheses"].insert(
            0,
            {
                "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                "title": title.strip(),
                "thesis": thesis.strip(),
                "status": status,
                "asset_class": asset_class,
            },
        )
        st.toast("Hypothesis added.", icon=":material/bookmark_added:")

    hypotheses = st.session_state["ai_hypotheses"]
    if hypotheses:
        st.dataframe(pd.DataFrame(hypotheses), width="stretch", hide_index=True)
    else:
        st.info("No hypotheses yet.")


def _render_committee_presets() -> None:
    st.markdown("### Committee Presets")
    tool_lookup = _tool_lookup()
    rows = []
    for preset in ai_committee_presets():
        rows.append(
            {
                "Committee": preset["name"],
                "Brief": preset["brief"],
                "Tools": ", ".join(tool_lookup[tool_id]["name"] for tool_id in preset["tool_ids"] if tool_id in tool_lookup),
                "Outputs": preset["outputs"],
            }
        )
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)


def render_ai_command_center_tab() -> None:
    _init_state()
    tabs = st.tabs(["Command Center", "Agentic Workflow", "Research Runs", "Hypothesis Registry", "Committee Presets"])
    with tabs[0]:
        _render_command_center()
    with tabs[1]:
        _render_agentic_workflow()
    with tabs[2]:
        _render_research_runs()
    with tabs[3]:
        _render_hypotheses()
    with tabs[4]:
        _render_committee_presets()
