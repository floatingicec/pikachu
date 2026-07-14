"""Planning entry point that turns scanner output into reviewable trade ideas."""

from __future__ import annotations

from typing import Any
import logging

import pandas as pd
import streamlit as st


CANDIDATE_COLUMNS = [
    "Candidate",
    "Asset Class",
    "Source",
    "Expression",
    "Priority",
    "Evidence",
]


def build_fx_carry_candidates(carry: pd.DataFrame) -> pd.DataFrame:
    """Normalize FX carry scanner rows for the common planning queue."""
    if carry.empty:
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    required = {"pair", "carry_bps", "carry_zscore", "fwd_zscore", "basis_zscore"}
    if not required.issubset(carry.columns):
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    candidates: list[dict[str, str]] = []
    for row in carry.itertuples(index=False):
        pair = str(row.pair)
        carry_bps = float(row.carry_bps)
        carry_z = float(row.carry_zscore)
        forward_z = float(row.fwd_zscore)
        basis_z = float(row.basis_zscore)
        direction = "LONG" if carry_bps >= 0 else "SHORT"
        priority = "High" if abs(carry_z) >= 2.0 and forward_z > -1.0 else "Watch"
        candidates.append(
            {
                "Candidate": f"{pair} {direction}",
                "Asset Class": "FX",
                "Source": "FX Carry",
                "Expression": "Forward",
                "Priority": priority,
                "Evidence": (
                    f"Carry {carry_bps:+.0f} bps | Carry Z {carry_z:+.1f} | "
                    f"Forward Z {forward_z:+.1f} | Basis Z {basis_z:+.1f}"
                ),
            }
        )

    result = pd.DataFrame(candidates, columns=CANDIDATE_COLUMNS)
    return result.sort_values("Priority", key=lambda s: s.eq("High"), ascending=False).reset_index(drop=True)


def build_rates_rv_idea_candidates(ideas: pd.DataFrame) -> pd.DataFrame:
    """Convert RatesRVEngine.generate_trade_ideas() output to CANDIDATE_COLUMNS format."""
    if ideas.empty:
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    required = {"Currency", "Tenor", "Strategy", "Direction", "Conviction", "Rationale"}
    if not required.issubset(ideas.columns):
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    rows: list[dict[str, str]] = []
    for row in ideas.itertuples(index=False):
        conviction = int(row.Conviction)
        rows.append({
            "Candidate": f"{row.Currency} {row.Tenor} {row.Direction}",
            "Asset Class": "Rates",
            "Source": "Rates RV Engine",
            "Expression": row.Strategy,
            "Priority": "High" if conviction >= 4 else "Watch",
            "Evidence": str(row.Rationale),
        })
    return pd.DataFrame(rows, columns=CANDIDATE_COLUMNS)


def _load_candidates() -> pd.DataFrame:
    """Load source outputs without coupling the funnel to their UI."""
    import datetime
    from src.dashboard.trade_scanner_tab import load_latest_carry
    from src.risk.rates_rv_engine import RatesRVEngine

    frames = [build_fx_carry_candidates(load_latest_carry())]

    # Rates RV session-state candidates (populated by rates_rv_scanner_tab)
    rates_session = st.session_state.get("rates_rv_candidates")
    if isinstance(rates_session, pd.DataFrame) and not rates_session.empty:
        frames.append(rates_session.reindex(columns=CANDIDATE_COLUMNS))

    # Rates RV engine ideas - proactive scan for common curves
    try:
        engine = RatesRVEngine()
        for currency, curve_key in [("USD", "USD-IRS"), ("EUR", "EUR-IRS"), ("HKD", "HKD-OIS")]:
            try:
                ideas = engine.generate_trade_ideas(
                    currency, curve_key, datetime.date.today(), lookback_days=65
                )
                frames.append(build_rates_rv_idea_candidates(ideas))
            except Exception as e:
                logging.getLogger(__name__).warning("Failed to generate ideas for %s: %s", currency, e)
    except (ImportError, RuntimeError) as e:
        logging.getLogger(__name__).warning("RatesRVEngine unavailable: %s", e)

    return (
        pd.concat(frames, ignore_index=True)
        .drop_duplicates(subset=["Candidate", "Source"])
    )


def candidate_to_scenario_prefill(candidate: dict[str, Any]) -> dict[str, str]:
    """Translate asset-specific actions into the Scenario Planner's directions."""
    name = str(candidate["Candidate"])
    instrument, action = name.rsplit(" ", maxsplit=1)
    direction = {
        "LONG": "LONG",
        "SHORT": "SHORT",
        "RECEIVE": "LONG",
        "PAY": "SHORT",
        "STEEPENER": "LONG",
        "FLATTENER": "SHORT",
    }.get(action, "LONG")
    return {
        "idea_name": name,
        "idea_ticker": instrument,
        "idea_direction": direction,
        "idea_thesis": str(candidate.get("Evidence", "")),
    }


def _stage_candidate(candidate: dict[str, Any]) -> None:
    """Pre-fill the existing Scenario Planner idea form from a selected candidate."""
    for key, value in candidate_to_scenario_prefill(candidate).items():
        st.session_state[key] = value
    st.session_state.current_section = "scenario"
    st.rerun()


def _open_section(section: str) -> None:
    """Navigate while retaining the selected candidate in session state."""
    st.session_state.current_section = section
    st.rerun()


def render_trade_idea_funnel_tab() -> None:
    """Render the analysis-to-planning handoff for trade candidates."""
    from src.dashboard.widgets.regime_badge import render_regime_badge

    st.markdown("### Trade Idea Funnel")
    st.caption("Move research evidence into structured, risk-reviewed trade ideas.")
    render_regime_badge()
    st.info("Research and staging only. This page cannot execute a trade.")

    candidates = _load_candidates()
    st.markdown("#### Candidate Queue")
    if candidates.empty:
        st.info("No FX carry or Rates RV candidates are available. Refresh data, then return here.")
    else:
        st.dataframe(candidates, use_container_width=True, hide_index=True)
        selected_name = st.selectbox("Select candidate", candidates["Candidate"].tolist())
        selected = candidates.loc[candidates["Candidate"] == selected_name].iloc[0].to_dict()
        st.session_state["trade_funnel_candidate"] = selected

        action_col, expression_col, risk_col = st.columns(3)
        with action_col:
            if st.button("Stage in Scenario Planner", type="primary", use_container_width=True):
                _stage_candidate(selected)
        with expression_col:
            if st.button("Compare Expressions", use_container_width=True):
                _open_section("trade_expression")
        with risk_col:
            if st.button("Review RiskV", use_container_width=True):
                _open_section("riskv")

    st.markdown("#### Source Workbenches")
    source_col, vol_col, rates_col = st.columns(3)
    with source_col:
        if st.button("FX Carry Scanner", use_container_width=True):
            _open_section("trade_scanner")
    with vol_col:
        if st.button("FX Volatility", use_container_width=True):
            _open_section("fxvol")
    with rates_col:
        if st.button("Rates Analytics", use_container_width=True):
            _open_section("rates")
