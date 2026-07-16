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


def build_fx_vol_candidates(ideas: pd.DataFrame) -> pd.DataFrame:
    """Convert FXAnalyticsEngine.generate_trade_ideas() output to CANDIDATE_COLUMNS format."""
    if ideas.empty:
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    required = {"Pair", "Strategy", "Direction", "Conviction", "Rationale"}
    if not required.issubset(ideas.columns):
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    rows: list[dict[str, str]] = []
    for row in ideas.itertuples(index=False):
        conviction = int(row.Conviction)
        rows.append({
            "Candidate": f"{row.Pair} {row.Direction}",
            "Asset Class": "FX",
            "Source": "FX Vol Engine",
            "Expression": row.Strategy,
            "Priority": "High" if conviction >= 4 else "Watch",
            "Evidence": str(row.Rationale),
        })
    return pd.DataFrame(rows, columns=CANDIDATE_COLUMNS)


def build_asymmetry_candidates(ideas: list) -> pd.DataFrame:
    """Convert AsymmetryScanner.get_all_opportunities() output to CANDIDATE_COLUMNS format."""
    if not ideas:
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    rows: list[dict[str, str]] = []
    for opp in ideas:
        rows.append({
            "Candidate": f"{opp.instrument} {opp.direction}",
            "Asset Class": "Cross-Asset",
            "Source": f"Asymmetry ({opp.scanner})",
            "Expression": "Asymmetry Trade",
            "Priority": "High" if opp.confidence == "High" else "Watch",
            "Evidence": opp.rationale,
        })
    return pd.DataFrame(rows, columns=CANDIDATE_COLUMNS)


def build_signal_candidates(ideas: list) -> pd.DataFrame:
    """Convert SignalEngine.run_all_strategies() output to CANDIDATE_COLUMNS format."""
    if not ideas:
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)
        
    rows: list[dict[str, str]] = []
    for sig in ideas:
        direction = "LONG" if sig.direction > 0 else "SHORT"
        rows.append({
            "Candidate": f"{sig.asset} {direction}",
            "Asset Class": "Cross-Asset",
            "Source": f"Signal ({sig.strategy})",
            "Expression": "Quantitative Signal",
            "Priority": "High" if sig.confidence >= 0.8 else "Watch",
            "Evidence": sig.rationale,
        })
    return pd.DataFrame(rows, columns=CANDIDATE_COLUMNS)


def _generate_and_save_all_ideas() -> None:
    """Run all scanners and engines to generate ideas and save them to the DB."""
    import datetime
    from src.core.trade_ideas_db import save_candidates
    
    frames = []
    
    # 1. FX Carry
    try:
        from src.dashboard.trade_scanner_tab import load_latest_carry
        frames.append(build_fx_carry_candidates(load_latest_carry()))
    except Exception as e:
        logging.getLogger(__name__).warning("Failed to generate FX Carry ideas: %s", e)
        
    # 2. Rates RV
    try:
        from src.risk.rates_rv_engine import RatesRVEngine
        engine = RatesRVEngine()
        for currency, curve_key in [("USD", "USD-IRS"), ("EUR", "EUR-IRS"), ("HKD", "HKD-OIS")]:
            ideas = engine.generate_trade_ideas(currency, curve_key, datetime.date.today(), lookback_days=cfg.RATES_RV_LOOKBACK_DAYS)
            frames.append(build_rates_rv_idea_candidates(ideas))
    except Exception as e:
        logging.getLogger(__name__).warning("Failed to generate Rates RV ideas: %s", e)

    # 3. FX Vol
    try:
        from src.risk.fx_analytics_engine import get_fx_analytics_engine
        fx_engine = get_fx_analytics_engine()
        pairs = ["EURUSD", "USDJPY", "GBPUSD", "AUDUSD", "USDCAD", "USDCNH", "USDCHF"]
        ideas = fx_engine.generate_trade_ideas(pairs, tenor="3M", lookback_years=cfg.FX_VOL_LOOKBACK_YEARS)
        frames.append(build_fx_vol_candidates(ideas))
    except Exception as e:
        logging.getLogger(__name__).warning("Failed to generate FX Vol ideas: %s", e)

    # 4. Asymmetry Scanner
    try:
        from src.risk.asymmetry_scanner import get_all_opportunities
        frames.append(build_asymmetry_candidates(get_all_opportunities()))
    except Exception as e:
        logging.getLogger(__name__).warning("Failed to generate Asymmetry ideas: %s", e)
        
    # 5. Signal Engine
    try:
        from src.strategies.signal_engine import SignalEngine
        import src.core.config_ideas as cfg
        signal_engine = SignalEngine(min_confidence=cfg.SIGNAL_MIN_CONFIDENCE)
        frames.append(build_signal_candidates(signal_engine.run_all_strategies()))
    except Exception as e:
        logging.getLogger(__name__).warning("Failed to generate Signal Engine ideas: %s", e)

    if frames:
        all_candidates = pd.concat(frames, ignore_index=True)
        if not all_candidates.empty:
            save_candidates(all_candidates)


def _load_candidates() -> pd.DataFrame:
    """Load active candidates from the database."""
    try:
        from src.core.trade_ideas_db import load_active_candidates
        return load_active_candidates()
    except Exception as e:
        logging.getLogger(__name__).error(f"Failed to load ideas from DB: {e}")
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)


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

    col1, col2 = st.columns([3, 1])
    with col1:
        st.markdown("#### Candidate Queue")
    with col2:
        if st.button("Generate New Ideas", type="primary", use_container_width=True):
            with st.spinner("Running all strategy engines..."):
                _generate_and_save_all_ideas()
                st.rerun()

    candidates = _load_candidates()
    if candidates.empty:
        st.info("No candidates are available in the database. Click 'Generate New Ideas' to scan.")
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
