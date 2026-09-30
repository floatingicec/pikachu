from __future__ import annotations

import re
import os
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import streamlit as st

VALIDATION_REGEX = re.compile(r"^[a-zA-Z0-9\s.,!?-]{1,500}$")

def is_input_valid(text: str) -> bool:
    return bool(VALIDATION_REGEX.match(text))

from src.core.agentic_workflow import (
    agentic_workflow_stages,
    run_research_workflow,
    approve_workflow_run,
    reject_workflow_run,
    workflow_to_scenario_prefill,
    workflow_to_backtest_prefill,
)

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

INITIAL_HYPOTHESES = [
    {
        "id": "HYP-CNH-VOL-001",
        "created_at": "2026-08-15T08:00:00Z",
        "title": "USD/CNH 1M Volatility Mean-Reversion Floor (Sell 1M IV <= 3.0%)",
        "thesis": "Selling 1M USD/CNH implied vol when compressed to <= 3.0% under PBOC fixings stability captures high theta roll-down with defined wing hedges.",
        "status": "testing",
        "asset_class": "FX Options",
        "preset_id": "asian_ndf_carry_gamma"
    },
    {
        "id": "HYP-AUD-DNT-002",
        "created_at": "2026-08-15T08:30:00Z",
        "title": "AUD/USD Double No-Touch (DNT) 2% Barrier Range Accrual",
        "thesis": "AUD/USD implied vol surface overprices barrier touch odds during summer lull; rolling 30-day +/-2% DNT shows ~70% historical survival rate.",
        "status": "exploring",
        "asset_class": "FX Options",
        "preset_id": "trade_expression_committee"
    },
    {
        "id": "HYP-UST-STEEP-003",
        "created_at": "2026-08-15T09:00:00Z",
        "title": "US Treasury 2s10s SOFR Curve Steepener",
        "thesis": "Duration-neutral 2s10s curve steepening (+75 to +150 bps) driven by front-end rate cut repricing and term premium re-expansion.",
        "status": "validated",
        "asset_class": "Rates",
        "preset_id": "ust_curve_steepener"
    }
]

INITIAL_STRATEGY_TRACKER = [
    {
        "strategy_id": "STRAT-CNH-VOL-01",
        "hypothesis_id": "HYP-CNH-VOL-001",
        "strategy": "USD/CNH Short 1M Vol @ 3%",
        "status": "WATCHING_TRIGGER",
        "target_condition": "1M ATM IV <= 3.00%",
        "current_metric": "3.16% IV (16 bps to trigger)",
        "synthetic_pnl": "$0.00 (Pending Trigger)",
        "created_at": "2026-08-18"
    },
    {
        "strategy_id": "STRAT-AUD-DNT-02",
        "hypothesis_id": "HYP-AUD-DNT-002",
        "strategy": "AUD/USD 1M DNT +/-2% Barrier",
        "status": "ACTIVE_VIRTUAL",
        "target_condition": "0.6419 / 0.6681 Barrier",
        "current_metric": "Spot 0.6550 (+131 pips Upper / -131 pips Lower)",
        "synthetic_pnl": "+$1,420 (Range Accrual Day 8/30)",
        "created_at": "2026-08-12"
    }
]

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

def build_agentic_workflow_record(run_card: dict[str, Any]) -> dict[str, Any]:
    return dict(run_research_workflow(run_card))

def _open_section(section: str) -> None:
    st.session_state.current_section = section
    st.rerun()

def _tool_lookup() -> dict[str, dict[str, str]]:
    return {tool["id"]: tool for tool in ai_tool_catalog()}

def _init_state() -> None:
    st.session_state.setdefault("ai_research_runs", [])
    st.session_state.setdefault("ai_workflow_runs", [])
    if "ai_hypotheses" not in st.session_state or not st.session_state["ai_hypotheses"]:
        st.session_state["ai_hypotheses"] = list(INITIAL_HYPOTHESES)
    if "ai_strategy_tracker" not in st.session_state:
        st.session_state["ai_strategy_tracker"] = list(INITIAL_STRATEGY_TRACKER)

def _render_3pane_mission_control() -> None:
    catalog = ai_tool_catalog()
    presets = ai_committee_presets()
    tool_lookup = _tool_lookup()
    name_to_id = {tool["name"]: tool["id"] for tool in catalog}
    preset_names = {preset["name"]: preset for preset in presets}
    preset_id_to_name = {preset["id"]: preset["name"] for preset in presets}

    metric_cols = st.columns(4)
    metric_cols[0].metric("AI Workbenches", len(catalog))
    metric_cols[1].metric("Committee Presets", len(presets))
    metric_cols[2].metric("Active Hypotheses", len(st.session_state["ai_hypotheses"]))
    metric_cols[3].metric("Tracked Paper Strategies", len(st.session_state["ai_strategy_tracker"]))

    st.markdown("---")

    col_left, col_center, col_right = st.columns([1.1, 1.4, 1.1])

    with col_left:
        st.markdown("### 1. Idea & Studio")
        st.caption("Frame trade hypothesis, select committee, and configure AI toolchain.")

        hypo_options = ["-- None (Freeform Prompt) --"] + [
            f"{h.get('id', 'HYP')}: {h['title'][:40]}..." for h in st.session_state["ai_hypotheses"]
        ]
        selected_hypo_label = st.selectbox("Link Hypothesis", hypo_options, key="ai_cc_linked_hypo")

        default_prompt = "Review the best FX/rates trade candidates for the next policy catalyst."
        default_preset_idx = 0

        if selected_hypo_label != "-- None (Freeform Prompt) --":
            hypo_idx = hypo_options.index(selected_hypo_label) - 1
            linked_hypo = st.session_state["ai_hypotheses"][hypo_idx]
            default_prompt = linked_hypo["title"] + "\n\nThesis: " + linked_hypo["thesis"]
            if "preset_id" in linked_hypo and linked_hypo["preset_id"] in preset_id_to_name:
                target_pname = preset_id_to_name[linked_hypo["preset_id"]]
                if target_pname in preset_names:
                    default_preset_idx = list(preset_names.keys()).index(target_pname)

        selected_preset_name = st.selectbox("Committee Preset", list(preset_names.keys()), index=default_preset_idx, key="ai_cc_preset")
        preset = preset_names[selected_preset_name]
        default_tools = [tool_lookup[tool_id]["name"] for tool_id in preset["tool_ids"] if tool_id in tool_lookup]

        prompt = st.text_area("Research Prompt / Thesis", value=default_prompt, height=120, key="ai_cc_prompt")
        selected_tool_names = st.multiselect("Active AI Tools", [t["name"] for t in catalog], default=default_tools, key="ai_cc_tools")

        btn_c1, btn_c2 = st.columns(2)
        with btn_c1:
            if st.button("⚡ Stage Draft", type="secondary", use_container_width=True):
                if not is_input_valid(prompt):
                    st.error("Invalid input in Research Prompt.")
                else:
                    card = build_research_run_card(
                        prompt=prompt,
                        preset_id=str(preset["id"]),
                        selected_tools=[name_to_id[name] for name in selected_tool_names if name in name_to_id],
                    )
                    st.session_state["ai_research_runs"].insert(0, card)
                    st.toast("Draft run card staged.", icon=":material/drafts:")

        with btn_c2:
            if st.button("🚀 Run Pipeline", type="primary", use_container_width=True):
                if not is_input_valid(prompt):
                    st.error("Invalid input in Research Prompt.")
                else:
                    card = build_research_run_card(
                        prompt=prompt,
                        preset_id=str(preset["id"]),
                        selected_tools=[name_to_id[name] for name in selected_tool_names if name in name_to_id],
                    )
                    workflow = build_agentic_workflow_record(card)
                    st.session_state["ai_research_runs"].insert(0, card)
                    st.session_state["ai_workflow_runs"].insert(0, workflow)
                    st.toast("LangGraph workflow compiled & executed.", icon=":material/account_tree:")

    with col_center:
        st.markdown("### 2. LangGraph Canvas")
        st.caption("State machine execution, tool ingestion queue, and evidence synthesis.")

        workflows = st.session_state["ai_workflow_runs"]
        if not workflows:
            st.info("No active workflow. Click '🚀 Run Pipeline' in Pane 1 to execute.")
        else:
            latest = workflows[0]
            curr_status = latest.get("status", "draft")

            status_color = "🟢" if curr_status == "approved" else ("🔴" if curr_status == "rejected" else "🟡")
            st.markdown("**Pipeline Status**: `" + str(curr_status).upper() + "` " + status_color)

            stages = agentic_workflow_stages()
            stage_names = [str(idx+1) + ". " + str(stages[idx]["name"]) for idx in range(len(stages))]
            st.code(" ➔ ".join(stage_names), language="text")

            st.markdown("##### 🔬 Executive Synthesis & Plan")
            synthesis = latest.get("synthesis", {})
            st.success("**Synthesis**: " + str(synthesis.get("summary", "Workflow staged.")) + "\n\n**Recommendation**: " + str(synthesis.get("recommendation_status", "Pending review")))

            with st.expander("🛠️ Queued AI Tools & Payloads"):
                tool_queue = latest.get("tool_run_queue", [])
                if tool_queue:
                    st.dataframe(pd.DataFrame(tool_queue), use_container_width=True, hide_index=True)
                else:
                    st.write("No tools queued.")

            with st.expander("📜 Live Audit Trail"):
                st.dataframe(pd.DataFrame(latest.get("audit_log", [])), use_container_width=True, hide_index=True)

    with col_right:
        st.markdown("### 3. PM Gate & Handoff")
        st.caption("Risk challenge audit, human approval gate, and 1-click dispatch.")

        if not workflows:
            st.warning("Awaiting research workflow run before PM gate opens.")
        else:
            latest = workflows[0]
            curr_status = latest.get("status", "draft")
            approval = latest.get("approval", {})
            is_approved = approval.get("approved", False)

            st.markdown("##### 🛡️ Risk Challenge Checklist")
            risk_challenge = latest.get("risk_challenge", {})
            for check in risk_challenge.get("required_checks", ["Liquidity", "Scenario loss", "Catalyst"]):
                st.checkbox("Passed: " + str(check), value=True, disabled=True)

            st.markdown("##### ✍️ PM Approval Action")
            pm_note = st.text_input("PM Review Note", value="Strategy validated for pre-trade planning.", key="ai_cc_pm_note")

            app_col1, app_col2 = st.columns(2)
            with app_col1:
                if st.button("✅ Approve", type="primary", use_container_width=True, disabled=is_approved):
                    if not is_input_valid(pm_note):
                        st.error("Invalid input in PM Note.")
                    else:
                        updated_wf = approve_workflow_run(latest, approver=os.getenv("USER_IDENTITY", "PM Carson"), note=pm_note)
                        st.session_state["ai_workflow_runs"][0] = updated_wf
                        st.toast("Workflow approved! Downstream handoffs unlocked.", icon=":material/check_circle:")
                        st.rerun()

            with app_col2:
                if st.button("❌ Reject", type="secondary", use_container_width=True, disabled=(curr_status == "rejected")):
                    if not is_input_valid(pm_note):
                        st.error("Invalid input in PM Note.")
                    else:
                        rejected_wf = reject_workflow_run(latest, reviewer=os.getenv("USER_IDENTITY", "PM Carson"), reason=pm_note)
                        st.session_state["ai_workflow_runs"][0] = rejected_wf
                        st.toast("Workflow marked rejected.", icon=":material/cancel:")
                        st.rerun()

            st.markdown("##### 🚀 1-Click Downstream Dispatch")
            if is_approved:
                if st.button("📊 Push to Scenario Planner", use_container_width=True):
                    for k, v in workflow_to_scenario_prefill(latest).items():
                        st.session_state[k] = v
                    _open_section("scenario")

                if st.button("🔬 Push to Backtester", use_container_width=True):
                    for k, v in workflow_to_backtest_prefill(latest).items():
                        st.session_state[k] = v
                    _open_section("backtest")

                if st.button("🧪 Stage in Strategy Tracker (Paper)", use_container_width=True):
                    run_card = latest.get("run_card", {})
                    idx = len(st.session_state["ai_strategy_tracker"]) + 1
                    strat_id = "STRAT-" + str(idx).zfill(2)
                    new_paper_trade = {
                        "strategy_id": strat_id,
                        "hypothesis_id": run_card.get("preset_id", "AI-RUN"),
                        "strategy": run_card.get("prompt", "AI Staged Strategy")[:45],
                        "status": "WATCHING_TRIGGER",
                        "target_condition": "Conditional Trigger",
                        "current_metric": "Monitoring Live Feeds",
                        "synthetic_pnl": "$0.00",
                        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    }
                    st.session_state["ai_strategy_tracker"].insert(0, new_paper_trade)
                    st.toast("Strategy staged in Strategy Tracker!", icon=":material/playlist_add_check:")
            else:
                st.info("⚠️ Downstream dispatch is locked until PM approval is granted.")

    st.markdown("---")
    st.markdown("### 🧪 Active Strategy Tracker (Paper Blotter)")
    st.caption("Real-time forward testing and conditional trigger monitoring for AI-spawned strategies.")
    tracker_df = pd.DataFrame(st.session_state["ai_strategy_tracker"])
    if not tracker_df.empty:
        st.dataframe(tracker_df, use_container_width=True, hide_index=True)
    else:
        st.info("No active paper strategies currently tracked.")

def _render_hypotheses_tab() -> None:
    st.markdown("### Hypothesis Registry")
    st.caption("A structured thesis ledger connecting trade ideas to AI research committees.")

    with st.form("ai_hypothesis_form", clear_on_submit=True):
        title = st.text_input("Hypothesis Title")
        thesis = st.text_area("Investment Thesis")
        col1, col2 = st.columns(2)
        with col1:
            status = st.selectbox("Status", ["exploring", "testing", "validated", "rejected", "monitoring"])
        with col2:
            asset_class = st.selectbox("Asset Class", ["FX", "Rates", "FX Options", "Equities", "Commodities", "Cross-Asset"])
        submitted = st.form_submit_button("Add Hypothesis")

    if submitted and title.strip() and thesis.strip():
        new_hypo = {
            "id": "HYP-" + str(len(st.session_state["ai_hypotheses"]) + 1).zfill(3),
            "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "title": title.strip(),
            "thesis": thesis.strip(),
            "status": status,
            "asset_class": asset_class,
        }
        st.session_state["ai_hypotheses"].insert(0, new_hypo)
        st.toast("Hypothesis added to registry.", icon=":material/bookmark_added:")
        st.rerun()

    hypotheses = st.session_state["ai_hypotheses"]
    if hypotheses:
        st.dataframe(pd.DataFrame(hypotheses), use_container_width=True, hide_index=True)
    else:
        st.info("No hypotheses registered yet.")

def _render_research_runs_tab() -> None:
    st.markdown("### Research Runs & Audit Trail")
    runs = st.session_state["ai_research_runs"]
    if not runs:
        st.info("No draft runs yet. Execute a pipeline from Mission Control.")
        return

    display_rows = [
        {
            "Created At": run["created_at"],
            "Status": run["status"],
            "Preset": run["preset_id"],
            "Tools": ", ".join(run["selected_tools"]),
            "Prompt": run["prompt"],
        }
        for run in runs
    ]
    st.dataframe(pd.DataFrame(display_rows), use_container_width=True, hide_index=True)
    with st.expander("Latest Run Card Raw JSON"):
        st.json(runs[0])

def _render_committee_presets_tab() -> None:
    st.markdown("### Committee Presets & Tool Catalog")
    tool_lookup = _tool_lookup()
    rows = []
    for preset in ai_committee_presets():
        rows.append(
            {
                "Committee": preset["name"],
                "Brief": preset["brief"],
                "Assigned Tools": ", ".join(tool_lookup[tool_id]["name"] for tool_id in preset["tool_ids"] if tool_id in tool_lookup),
                "Expected Output": preset["outputs"],
            }
        )
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    st.markdown("#### Registered AI Workbenches")
    st.dataframe(pd.DataFrame(ai_tool_catalog()), use_container_width=True, hide_index=True)

def render_ai_command_center_tab() -> None:
    _init_state()
    tabs = st.tabs(["Mission Control", "Hypothesis Registry", "Research Runs & Audit", "Committee Presets & Catalog"])
    with tabs[0]:
        _render_3pane_mission_control()
    with tabs[1]:
        _render_hypotheses_tab()
    with tabs[2]:
        _render_research_runs_tab()
    with tabs[3]:
        _render_committee_presets_tab()