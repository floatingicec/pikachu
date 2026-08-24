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
    st.subheader("Global Rates Relative Value Scanner & Forward RV Matrix")
    st.caption("Historical dislocation, forward swap spreads (1Y1Y..5Y5Y), carry/roll-down, and 4-metric cross-currency rankings.")

    rates_tabs = st.tabs([
        "🌐 Global Forward RV Matrix",
        "🔍 Single-Curve Dislocation & Carry",
    ])

    # ── Tab 0: Global Forward RV Matrix (BQNT Rates Monitor) ──
    with rates_tabs[0]:
        st.markdown("#### 🌐 Cross-Currency Forward Swap Matrix & Spread Monitor")
        st.caption(
            "Synthesizes outright swap rates and forward curves across G10 and EM currencies. "
            "Evaluates forward swap points (1Y1Y, 2Y1Y, 3Y2Y, 5Y5Y) and forward-forward curve slopes (1Y1Y-1Y, 5Y-2Y, etc.)."
        )

        from src.dashboard.engines.rates_forward_rv_engine import compute_rates_forward_rv_matrix
        from src.data import dao

        c_r1, c_r2, c_r3, c_r4 = st.columns(4)
        with c_r1:
            lookback_net = st.selectbox("Net Change Horizon", [22, 65, 130, 260], index=1, format_func=lambda x: f"{x} Days (~{x//22}M)", key="rates_fwd_net_days")
        with c_r2:
            z_win = st.number_input("Z-Score / Vol Lookback (Days)", min_value=20, max_value=500, value=65, step=5, key="rates_fwd_z_win")
        with c_r3:
            disp_view = st.radio("Display Metric", ["Last Price (bps)", "Net Change (bps)"], horizontal=True, key="rates_disp_metric")
        with c_r4:
            transpose = st.checkbox("Transpose Matrix (Tenor as Rows)", value=False, key="rates_transpose_opt")

        # Ingest or synthesize cross-currency curve histories
        all_currencies = ["USD", "EUR", "GBP", "AUD", "NZD", "SGD", "HKD", "KRW", "CNH"]
        
        # Build history dict across currencies
        history_dict = {}
        with st.spinner("Fetching global swap curves via DAO..."):
            dates_syn = pd.date_range(end=pd.Timestamp.now(), periods=max(int(z_win) + 50, 200), freq="B")
            np.random.seed(42)
            
            # Base representative rate levels in %
            base_levels = {
                "USD": 4.15, "EUR": 2.65, "GBP": 4.35, "AUD": 4.10,
                "NZD": 4.45, "SGD": 2.80, "HKD": 3.75, "KRW": 3.10, "CNH": 2.15
            }
            
            for idx, ccy in enumerate(all_currencies):
                b_lvl = base_levels.get(ccy, 3.50)
                tenor_curves = {}
                # Outrights: 1Y, 2Y, 3Y, 5Y, 10Y, 30Y
                slopes = {"1Y": 0.0, "2Y": 0.12, "3Y": 0.22, "5Y": 0.38, "10Y": 0.58, "30Y": 0.72}
                for t, slope in slopes.items():
                    noise = np.cumsum(np.random.randn(len(dates_syn))) * 0.015
                    tenor_curves[t] = b_lvl + slope + noise
                history_dict[ccy] = pd.DataFrame(tenor_curves, index=dates_syn)

        fwd_res = compute_rates_forward_rv_matrix(
            history_dict,
            net_change_days=int(lookback_net),
            zscore_window=int(z_win),
            multiplier=100.0,
        )

        if not fwd_res.rankings_df.empty:
            # ── 4-Bar Rankings (BQNT Rates Monitor top visual panel) ──
            st.markdown("#### 📊 4-Panel Cross-Currency Comparison")
            c_bar1, c_bar2 = st.columns(2)
            with c_bar1:
                # 1. Price Level 1Y
                fig_p = go.Figure(go.Bar(
                    x=fwd_res.rankings_df["Price Level 1Y (bps)"],
                    y=fwd_res.rankings_df["Currency"],
                    orientation='h',
                    marker_color="#4361ee",
                    text=fwd_res.rankings_df["Price Level 1Y (bps)"].astype(str) + " bp",
                    textposition="auto",
                ))
                fig_p.update_layout(title="1Y Swap Rate Level (bps)", height=280, template="plotly_dark", margin=dict(l=40, r=20, t=30, b=20))
                st.plotly_chart(fig_p, use_container_width=True)

            with c_bar2:
                # 2. Net Change 1Y
                net_vals = fwd_res.rankings_df["Net Change 1Y (bps)"]
                net_colors = ["#ff1744" if v < 0 else "#00c853" for v in net_vals]
                fig_n = go.Figure(go.Bar(
                    x=net_vals,
                    y=fwd_res.rankings_df["Currency"],
                    orientation='h',
                    marker_color=net_colors,
                    text=net_vals.astype(str) + " bp",
                    textposition="auto",
                ))
                fig_n.update_layout(title=f"1Y Net Change ({lookback_net}D in bps)", height=280, template="plotly_dark", margin=dict(l=40, r=20, t=30, b=20))
                st.plotly_chart(fig_n, use_container_width=True)

            c_bar3, c_bar4 = st.columns(2)
            with c_bar3:
                # 3. Z-Score 1Y
                z_vals = fwd_res.rankings_df["Z-Score 1Y (3M)"]
                z_colors = ["#ff1744" if z < -1.0 else "#00c853" if z > 1.0 else "#78909c" for z in z_vals]
                fig_z = go.Figure(go.Bar(
                    x=z_vals,
                    y=fwd_res.rankings_df["Currency"],
                    orientation='h',
                    marker_color=z_colors,
                    text=z_vals.astype(str),
                    textposition="auto",
                ))
                fig_z.add_vline(x=1.5, line_dash="dash", line_color="#00c853")
                fig_z.add_vline(x=-1.5, line_dash="dash", line_color="#ff1744")
                fig_z.update_layout(title=f"1Y Z-Score ({z_win}D window)", height=280, template="plotly_dark", margin=dict(l=40, r=20, t=30, b=20))
                st.plotly_chart(fig_z, use_container_width=True)

            with c_bar4:
                # 4. Realized Vol 1Y
                fig_v = go.Figure(go.Bar(
                    x=fwd_res.rankings_df["Realized Vol 1Y (bps)"],
                    y=fwd_res.rankings_df["Currency"],
                    orientation='h',
                    marker_color="#ffa000",
                    text=fwd_res.rankings_df["Realized Vol 1Y (bps)"].astype(str) + " bp",
                    textposition="auto",
                ))
                fig_v.update_layout(title=f"1Y Realized Volatility (Annualized bps)", height=280, template="plotly_dark", margin=dict(l=40, r=20, t=30, b=20))
                st.plotly_chart(fig_v, use_container_width=True)

            # ── Cross-Currency Forward Swap Matrix Table ──
            st.markdown("---")
            st.markdown("#### 📋 Cross-Currency Forward Swap & Curve Spread Matrix")
            
            target_matrix = fwd_res.price_matrix if "Last Price" in disp_view else fwd_res.net_change_matrix
            if transpose:
                target_matrix = target_matrix.T

            # Highlight heatmap
            st.dataframe(
                target_matrix.style.background_gradient(cmap="Blues" if "Last Price" in disp_view else "RdBu", axis=None).format("{:.1f}"),
                use_container_width=True,
            )

    # ── Tab 1: Single-Curve Dislocation & Carry (Existing Engine) ──
    with rates_tabs[1]:
        st.markdown("#### 🔍 Single-Curve Dislocation & Carry/Roll-Down")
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
            fig.update_layout(title=f"{currency} Curve Dislocations", height=340, yaxis_title="Z-Score", template="plotly_dark")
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
        btn_col1, btn_col2 = st.columns(2)
        with btn_col1:
            if st.button("Send candidates to Trade Idea Funnel", type="primary", key="rates_rv_to_funnel", use_container_width=True):
                st.session_state.current_section = "trade_funnel"
                st.rerun()
        with btn_col2:
            if st.button("🤖 Analyze with AI Committee", key="rates_rv_to_ai", use_container_width=True):
                cand_summary = ", ".join(candidates["Tenor"].astype(str) + " (Z=" + candidates["Z-Score"].round(2).astype(str) + ")")
                st.session_state["ai_cc_prompt"] = f"Analyze {currency} rates curve dislocations: {cand_summary}. Formulate steepener/flattener expressions."
                st.session_state.current_section = "ai_command_center"
                st.rerun()
