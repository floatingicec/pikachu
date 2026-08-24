"""Planning entry point that turns scanner output into reviewable trade ideas."""

from __future__ import annotations

from typing import Any

CANDIDATE_COLUMNS = [
    "Candidate",
    "Asset Class",
    "Source",
    "Expression",
    "Priority",
    "Evidence",
]

st = None


def _engine():
    from src.dashboard.engines.trade_idea_funnel_engine import TradeIdeaFunnelEngine

    return TradeIdeaFunnelEngine


def _get_streamlit():
    global st
    if st is None:
        import streamlit as _st

        st = _st
    return st


def build_fx_carry_candidates(carry: Any) -> Any:
    return _engine().build_fx_carry_candidates(carry)


def build_rates_rv_idea_candidates(ideas: Any) -> Any:
    return _engine().build_rates_rv_idea_candidates(ideas)


def candidate_to_scenario_prefill(candidate: dict[str, Any]) -> dict[str, str]:
    return _engine().candidate_to_scenario_prefill(candidate)


def _load_candidates() -> Any:
    return _engine().load_candidates()


def _stage_candidate(candidate: dict[str, Any]) -> None:
    """Pre-fill the existing Scenario Planner idea form from a selected candidate."""
    st_mod = _get_streamlit()
    for key, value in _engine().candidate_to_scenario_prefill(candidate).items():
        st_mod.session_state[key] = value
    st_mod.session_state.current_section = "scenario"
    st_mod.rerun()


def _open_section(section: str) -> None:
    """Navigate while retaining the selected candidate in session state."""
    st_mod = _get_streamlit()
    st_mod.session_state.current_section = section
    st_mod.rerun()


def render_trade_idea_funnel_tab() -> None:
    """Render the analysis-to-planning handoff for trade candidates."""
    st_mod = _get_streamlit()
    from src.dashboard.widgets.regime_badge import render_regime_badge

    st_mod.markdown("### Trade Idea Funnel")
    st_mod.caption("Move research evidence into structured, risk-reviewed trade ideas.")
    render_regime_badge()
    st_mod.info("Research and staging only. This page cannot execute a trade.")

    col1, col2 = st_mod.columns([3, 1])
    with col1:
        st_mod.markdown("#### Candidate Queue")
    with col2:
        if st_mod.button("Generate New Ideas", type="primary", use_container_width=True):
            with st_mod.spinner("Running all strategy engines..."):
                _engine().generate_and_save_all_ideas()
                st_mod.rerun()

    candidates = _engine().load_candidates()
    if candidates.empty:
        st_mod.info("No candidates are available in the database. Click 'Generate New Ideas' to scan.")
    else:
        review_candidates = _engine().enrich_candidates_for_review(candidates)
        st_mod.dataframe(review_candidates, use_container_width=True, hide_index=True)
        selected_name = st_mod.selectbox("Select candidate", candidates["Candidate"].tolist())
        selected = candidates.loc[candidates["Candidate"] == selected_name].iloc[0].to_dict()
        st_mod.session_state["trade_funnel_candidate"] = selected

        action_col, expression_col, risk_col = st_mod.columns(3)
        with action_col:
            if st_mod.button("Stage in Scenario Planner", type="primary", use_container_width=True):
                _stage_candidate(selected)
        with expression_col:
            if st_mod.button("Compare Expressions", use_container_width=True):
                _open_section("trade_expression")
        with risk_col:
            if st_mod.button("Review RiskV", use_container_width=True):
                _open_section("riskv")

        if st_mod.button("Validate in Backtester", use_container_width=True):
            for key, value in _engine().candidate_to_backtest_prefill(selected).items():
                st_mod.session_state[key] = value
            _open_section("backtest")

        if st_mod.button("Track as Live Signal", use_container_width=True):
            for key, value in _engine().candidate_to_signal_prefill(selected).items():
                st_mod.session_state[key] = value
            _open_section("signal_radar")

        if st_mod.button("🤖 Analyze with AI Committee", use_container_width=True):
            st_mod.session_state["ai_cc_prompt"] = f"Review candidate trade: {selected.get('Candidate', '')} ({selected.get('Asset Class', '')}). Source: {selected.get('Source', '')}. Evidence: {selected.get('Evidence', '')}"
            _open_section("ai_command_center")

    st_mod.markdown("#### Source Workbenches")
    source_col, vol_col, rates_col = st_mod.columns(3)
    with source_col:
        if st_mod.button("FX Carry Scanner", use_container_width=True):
            _open_section("trade_scanner")
    with vol_col:
        if st_mod.button("FX Volatility", use_container_width=True):
            _open_section("fxvol")
    with rates_col:
        if st_mod.button("Rates Analytics", use_container_width=True):
            _open_section("rates")
