"""Global rates relative-value scanner and Planning candidate adapter."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.dashboard.trade_idea_funnel_tab import CANDIDATE_COLUMNS
from src.dashboard.engines.rates_rv_scanner_engine import RatesRVScannerEngine

build_rates_history_snapshot = RatesRVScannerEngine.build_rates_history_snapshot
build_rates_rv_candidates = RatesRVScannerEngine.build_rates_rv_candidates


DEFAULT_CURVE_KEYS = {
    "USD": "USD-IRS",
    "EUR": "EUR-IRS",
    "HKD": "HKD-OIS",
    "CNH": "CNH-OFFSHORE",
    "SGD": "SGD-OIS",
    "KRW": "KRW-3m",
}

SNAPSHOT_COLUMNS = ["Tenor", "Live", "1D Chg (bp)", "Mean", "Std", "Z-Score"]





def render_rates_rv_scanner_tab() -> None:
    """Render global outright and curve relative-value opportunities."""
    st.subheader("Global Rates Relative Value Scanner")
    st.caption("Historical dislocation, carry and roll-down across cached swap curves.")

    control_a, control_b, control_c, control_d = st.columns(4)
    with control_a:
        currency = st.selectbox("Currency", list(DEFAULT_CURVE_KEYS), key="rates_rv_currency")
    with control_b:
        curve_key = st.text_input(
            "Curve key",
            value=DEFAULT_CURVE_KEYS[currency],
            key=f"rates_rv_curve_key_{currency}",
        )
    with control_c:
        lookback = st.slider("History", 20, 252, 65, key="rates_rv_lookback")
    with control_d:
        forward_months = st.selectbox("Carry horizon", [1, 3, 6], index=1, format_func=lambda x: f"{x}M", key="rates_rv_horizon")

    try:
        snapshot, carry_roll, candidates = RatesRVScannerEngine.load_rates_rv_scan(
            currency, curve_key, lookback, forward_months
        )
    except Exception as exc:
        st.warning(f"Rates RV scan unavailable for {curve_key}: {exc}")
        return

    if snapshot.empty:
        st.info(f"No cached history is available for {curve_key}.")
        return

    st.dataframe(snapshot, use_container_width=True, hide_index=True)
    chart_data = snapshot.dropna(subset=["Z-Score"])
    if not chart_data.empty:
        colors = ["#ff1744" if z > 1.5 else "#00c853" if z < -1.5 else "#78909c" for z in chart_data["Z-Score"]]
        fig = go.Figure(go.Bar(x=chart_data["Tenor"], y=chart_data["Z-Score"], marker_color=colors))
        fig.add_hline(y=1.5, line_dash="dot", line_color="#ff1744")
        fig.add_hline(y=-1.5, line_dash="dot", line_color="#00c853")
        fig.update_layout(title=f"{currency} Curve Dislocations", height=340, yaxis_title="Z-Score", template="plotly_white")
        st.plotly_chart(fig, use_container_width=True)

    if not carry_roll.empty:
        with st.expander("Carry and roll-down"):
            st.dataframe(carry_roll, use_container_width=True, hide_index=True)

    st.markdown("#### Actionable Candidates")
    if candidates.empty:
        st.info("No observations exceed the current 1.5 z-score threshold.")
        return

    st.session_state["rates_rv_candidates"] = candidates
    st.dataframe(candidates, use_container_width=True, hide_index=True)
    if st.button("Send candidates to Trade Idea Funnel", type="primary", key="rates_rv_to_funnel"):
        st.session_state.current_section = "trade_funnel"
        st.rerun()
