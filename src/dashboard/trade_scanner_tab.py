"""
FX Trade Scanner & Initiation Tab.

Loads real fx_carry_analysis data, computes risk-parity sizing,
provides one-click trade initiation, and logs signals.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import pandas as pd
import streamlit as st

from src.strategies.risk_overlays import calculate_risk_parity_size
from src.data import dao
from src.core.oms import get_oms

oms = get_oms()

# ── helpers ──────────────────────────────────────────────────────────────────


@st.cache_data(ttl=120)
def load_latest_carry() -> pd.DataFrame:
    return dao.datasets.load("analytics.fx_carry.latest").require_usable()


@st.cache_data(ttl=60)
def load_signal_log(limit: int = 200) -> pd.DataFrame:
    return dao.datasets.load(
        "analytics.fx_signals.recent",
        filters={"limit": limit},
    ).require_usable()


@st.cache_data(ttl=60)
def load_active_trades() -> pd.DataFrame:
    return dao.trading.positions().require_usable()


def _compute_confidence(row: dict[str, Any]) -> float:
    """
    Composite confidence score.

    Factors (all from fx_carry_analysis):
      - carry_bps (±~37 bps): absolute carry level (annualised)
      - carry_zscore (±~0.5): timing — is carry above/below its 60d norm?
      - fwd_zscore   (±~0.6): forward points confirm/deny
      - basis_zscore (±~1.2): model differential (funding stress proxy)

    Scoring:
      1. Absolute carry level → more bps = more potential
      2. Timing alignment → carry_z and fwd_z same sign = confirm
      3. Penalty for extreme basis (funding stress)
    """
    abs_carry: float = abs(row.get("carry_bps") or 0.0)
    cz: float = row.get("carry_zscore") or 0.0
    fz: float = row.get("fwd_zscore") or 0.0
    bz: float = row.get("basis_zscore") or 0.0

    # Normalised carry level: 50 bps ≈ 1.0
    carry_norm = min(abs_carry / 50.0, 1.0)

    # Alignment bonus: carry and fwd pointing same direction
    alignment = 0.3 if (cz * fz) > 0 else -0.2

    raw = carry_norm * 0.8 + cz * 1.5 + alignment - abs(fz) * 0.1 - abs(bz) * 0.05
    # Normalise to [0, 100]: raw typically ∈ [-1.5, +2.5]
    return max(0.0, min(100.0, (raw + 2.0) / 5.0 * 100.0))


def _initiate_trade(
    pair: str, direction: str, carry_z: float,
    fwd_z: float, basis_z: float,
) -> str | None:
    return oms.initiate_trade(pair, direction, carry_z, fwd_z, basis_z)


# ── render ───────────────────────────────────────────────────────────────────


def render_trade_scanner_tab() -> None:
    """Main entry point for the FX Trade Scanner dashboard tab."""
    st.header("🔥 FX Trade Scanner & Initiation")
    st.markdown(
        "Real-time carry analysis with risk-parity sizing, macro overlays, "
        "and one-click paper trade initiation."
    )

    # ── Global Controls ──────────────────────────────────────────────────
    st.subheader("Global Control Panel")
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.text_input("Universe", value="G10 FX, EM Asia (11 pairs)", disabled=True)
    with col2:
        st.text_input("Roll Model", value="Scheduled Roll (Default)", disabled=True)
    with col3:
        st.text_input("Last Updated", value="2026-06-10", disabled=True)
    with col4:
        if st.button("🔄 Run On-Demand Scan", type="primary", use_container_width=True):
            st.cache_data.clear()
            st.rerun()

    st.markdown("---")

    # ── Load data ────────────────────────────────────────────────────────
    carry_df = load_latest_carry()
    if carry_df.empty:
        st.warning("No fx_carry_analysis data available. Run populate_ir_fx.py first.")
        return

    # Compute composite confidence and risk-parity size for each pair
    rows: list[dict[str, Any]] = []
    for _, r in carry_df.iterrows():
        conf = _compute_confidence(r.to_dict())
        import src.core.config_ideas as cfg
        ann_vol = cfg.DEFAULT_ANNUALISED_VOL
        risk_size = calculate_risk_parity_size(ann_vol, target_risk_usd=100_000)
        # Direction: LONG if we receive carry, SHORT if we pay carry
        direction = "LONG" if r["carry_bps"] > 0 else "SHORT"
        rows.append({
            "Pair": r["pair"],
            "Direction": direction,
            "Carry (bps)": f'{r["carry_bps"]:.1f}',
            "Carry Z": f'{r["carry_zscore"]:.2f}',
            "Fwd Z": f'{r["fwd_zscore"]:.2f}',
            "Basis Z": f'{r["basis_zscore"]:.2f}',
            "Confidence %": f"{conf:.0f}%",
            "Risk Size ($)": f"${risk_size:,.0f}",
            "is_optimal": conf >= 60.0 and r["fwd_zscore"] > -1.0,
        })

    result_df = pd.DataFrame(rows)

    # ── Tabs ─────────────────────────────────────────────────────────────
    tab1, tab2 = st.tabs(["📊 Recommended Trades", "📋 Paper Trading & Signal Log"])

    # ── Tab 1: Recommended Trades ────────────────────────────────────────
    with tab1:
        st.subheader("Optimal Signals (Confidence ≥ 60%, Fwd Z > -1.0)")

        optimal = result_df[result_df["is_optimal"]].copy()
        display_cols = ["Pair", "Direction", "Carry (bps)", "Confidence %", "Risk Size ($)"]

        if optimal.empty:
            st.info("No optimal signals right now. Scores update daily after fx_carry_analysis ETL.")
        else:
            st.dataframe(optimal[display_cols], use_container_width=True, hide_index=True)

            # One-click initiation for top optimal pick
            top = optimal.iloc[0]
            st.markdown("### Initiate Trade")
            trade_col1, trade_col2 = st.columns([3, 1])
            with trade_col1:
                st.info(
                    f"**One-Click Trade Ticket: {top['Pair']} {top['Direction']}**\n\n"
                    f"**Signal:** Carry Z={top['Carry Z']}, Fwd Z={top['Fwd Z']}  \n"
                    f"**Risk Size:** {top['Risk Size ($)']} @ 10% vol  \n"
                    f"**Entry:** Nearest 3M forward"
                )
            with trade_col2:
                btn_key = f"init_{top['Pair']}"
                if st.button(
                    "✅ Confirm Initiation",
                    key=btn_key,
                    type="primary",
                    use_container_width=True,
                ):
                    tid = _initiate_trade(
                        pair=str(top["Pair"]),
                        direction=str(top["Direction"]),
                        carry_z=float(top["Carry Z"]),
                        fwd_z=float(top["Fwd Z"]),
                        basis_z=float(top["Basis Z"]),
                    )
                    if tid:
                        st.success(f"✅ Trade initiated! ID: {tid[:8]}...")
                        st.cache_data.clear()
                        st.rerun()
                    else:
                        st.error("DB write failed. Check migration status.")

                if st.button("🤖 Analyze with AI Committee", key=f"ai_analyze_{top['Pair']}", use_container_width=True):
                    st.session_state["ai_cc_prompt"] = f"Evaluate FX Carry & Forward Trade: {top['Pair']} {top['Direction']} (Carry Z={top['Carry Z']}, Fwd Z={top['Fwd Z']}). Synthesize asymmetric hedging and risk challenge."
                    st.session_state.current_section = "ai_command_center"
                    st.rerun()

        # All scored pairs (expandable)
        with st.expander("All Scored Pairs"):
            st.dataframe(result_df[display_cols], use_container_width=True, hide_index=True)

    # ── Tab 2: Paper Trading & Signal Log ────────────────────────────────
    with tab2:
        st.subheader("Active Paper Trades")
        active_df = load_active_trades()
        if active_df.empty:
            st.info("No active paper trades. Start one from the Recommended Trades tab.")
        else:
            st.dataframe(active_df, use_container_width=True, hide_index=True)

        st.markdown("---")
        st.subheader("Complete Signal Audit Log")
        log_df = load_signal_log()
        if log_df.empty:
            st.info("No signals generated yet. The log populates as trades are initiated.")
        else:
            st.dataframe(log_df, use_container_width=True, hide_index=True)
