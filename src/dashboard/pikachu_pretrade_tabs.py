# -*- coding: utf-8 -*-
"""
pikachu_pretrade_tabs.py — Streamlit UI tabs for Positioning Engine & Event Playbook.
Imported by pikachu.py to render the 📡 COT Positioning and 📅 Event Playbook tabs.
"""

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go


def render_positioning_tab():
    """Render CFTC COT Positioning & Crowded Trade Detection Tab."""
    st.markdown("### 📡 CFTC COT Positioning & Crowded Trade Detection")
    st.markdown("*Non-Commercial Net Positioning, Squeeze Risk Assessment & Dealer Gamma Proxy*")
    st.markdown("---")

    try:
        from src.risk.positioning_engine import get_positioning_engine
    except ImportError:
        st.warning("⚠️ Positioning Engine not available. Check that positioning_engine.py is present.")
        return

    pos_tabs = st.tabs(["📊 Positioning Heatmap", "📈 Time Series", "🎯 Gamma Exposure"])

    # ── Tab 1: Positioning Heatmap ──
    with pos_tabs[0]:
        st.subheader("G10 FX + Commodity Positioning Heatmap")
        st.caption("CFTC IMM Non-Commercial Net Long positions with 52w and 3Y Z-scores. Updated weekly (Fridays).")

        col1, col2 = st.columns([1, 2])
        with col1:
            currencies = st.multiselect(
                "FX Currencies",
                ["EUR", "JPY", "GBP", "AUD", "CAD", "CHF", "NZD", "MXN"],
                default=["EUR", "JPY", "GBP", "AUD", "CAD", "CHF"],
                key="pos_ccys"
            )

        if st.button("🔄 Fetch COT Data", key="pos_fetch_btn", type="primary"):
            with st.spinner("Loading governed CFTC positioning history..."):
                try:
                    engine = get_positioning_engine()
                    heatmap_df = engine.get_positioning_heatmap(currencies)
                    if not heatmap_df.empty:
                        st.session_state["pos_heatmap"] = heatmap_df
                        st.success(f"Loaded positioning for {len(heatmap_df)} currencies")
                    else:
                        st.warning(
                            "No usable positioning data is available from the "
                            "unified DAO. No substitute values were generated."
                        )
                except Exception as e:
                    st.error(f"Error fetching positioning: {e}")

        heatmap_df = st.session_state.get("pos_heatmap", pd.DataFrame())
        if not heatmap_df.empty:
            st.dataframe(heatmap_df, use_container_width=True, hide_index=True)

            # Z-Score bar chart
            if "Z-Score (3Y)" in heatmap_df.columns:
                fig = go.Figure(data=[go.Bar(
                    x=heatmap_df["Currency"], y=heatmap_df["Z-Score (3Y)"],
                    marker_color=["#ff1744" if abs(z) > 2 else "#ffa000" if abs(z) > 1.5 else "#78909c" for z in heatmap_df["Z-Score (3Y)"]],
                    text=[f"{z:+.2f}" for z in heatmap_df["Z-Score (3Y)"]], textposition="outside",
                )])
                fig.update_layout(
                    title="Net Positioning Z-Score (3Y Rolling)", yaxis_title="Z-Score", height=350,
                    template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                )
                fig.add_hline(y=2.0, line_dash="dot", line_color="red", annotation_text="Extreme Long")
                fig.add_hline(y=-2.0, line_dash="dot", line_color="red", annotation_text="Extreme Short")
                fig.add_hline(y=1.5, line_dash="dot", line_color="orange")
                fig.add_hline(y=-1.5, line_dash="dot", line_color="orange")
                st.plotly_chart(fig, use_container_width=True)

            if "Net Contracts" in heatmap_df.columns:
                fig2 = go.Figure(data=[go.Bar(
                    x=heatmap_df["Currency"], y=heatmap_df["Net Contracts"],
                    marker_color=["#00c853" if n > 0 else "#ff1744" for n in heatmap_df["Net Contracts"]],
                )])
                fig2.update_layout(
                    title="Net Non-Commercial Contracts", yaxis_title="Contracts", height=300,
                    template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                )
                fig2.add_hline(y=0, line_dash="solid", line_color="grey")
                st.plotly_chart(fig2, use_container_width=True)

    # ── Tab 2: Time Series ──
    with pos_tabs[1]:
        st.subheader("Historical Positioning Time Series")
        st.caption("Net long/short contracts over time with Z-score bands.")

        ts_ccy = st.selectbox("Currency", ["EUR", "JPY", "GBP", "AUD", "CAD", "CHF", "NZD", "MXN"], index=0, key="pos_ts_ccy")
        ts_lookback = st.slider("Lookback (days)", 180, 1500, 756, key="pos_ts_lb")

        if st.button("📈 Load Time Series", key="pos_ts_btn", type="primary"):
            with st.spinner(f"Loading {ts_ccy} positioning history..."):
                try:
                    engine = get_positioning_engine()
                    ts_df = engine.get_positioning_timeseries(ts_ccy, lookback_days=ts_lookback)
                    if not ts_df.empty:
                        st.session_state[f"pos_ts_{ts_ccy}"] = ts_df
                        st.success(f"Loaded {len(ts_df)} data points for {ts_ccy}")
                    else:
                        st.warning(
                            f"No usable positioning history is available for "
                            f"{ts_ccy} from the unified DAO."
                        )
                except Exception as e:
                    st.error(f"Error: {e}")

        ts_df = st.session_state.get(f"pos_ts_{ts_ccy}", pd.DataFrame())
        if not ts_df.empty:
            fig = go.Figure()
            fig.add_trace(go.Scatter(
                x=ts_df.index, y=ts_df["net_contracts"], mode="lines",
                name="Net Contracts", line=dict(color="#4a90d9", width=2), fill="tozeroy",
            ))
            fig.update_layout(
                title=f"{ts_ccy} IMM Non-Commercial Net Contracts", yaxis_title="Contracts", height=350,
                template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
            )
            fig.add_hline(y=0, line_dash="solid", line_color="grey")
            st.plotly_chart(fig, use_container_width=True)

            if "zscore_1y" in ts_df.columns:
                fig2 = go.Figure()
                fig2.add_trace(go.Scatter(x=ts_df.index, y=ts_df["zscore_1y"], mode="lines", name="Z-Score (1Y)", line=dict(color="#00bcd4", width=1.5)))
                if "zscore_3y" in ts_df.columns:
                    fig2.add_trace(go.Scatter(x=ts_df.index, y=ts_df["zscore_3y"], mode="lines", name="Z-Score (3Y)", line=dict(color="#e91e63", width=2)))
                fig2.update_layout(
                    title=f"{ts_ccy} Positioning Z-Scores", yaxis_title="Z-Score", height=300,
                    template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                )
                fig2.add_hline(y=2.0, line_dash="dot", line_color="red")
                fig2.add_hline(y=-2.0, line_dash="dot", line_color="red")
                fig2.add_hline(y=0, line_dash="solid", line_color="grey")
                st.plotly_chart(fig2, use_container_width=True)

    # ── Tab 3: Gamma Exposure ──
    with pos_tabs[2]:
        st.subheader("Dealer Gamma Exposure Proxy")
        st.caption("Estimated dealer gamma = OI * Spot^2 * ATM Vol * sqrt(T). High gamma = price pinning. Low gamma = trending.")

        gamma_ccys = st.multiselect("Currencies", ["EUR", "JPY", "GBP", "AUD", "CAD", "CHF", "NZD"], default=["EUR", "JPY", "GBP", "AUD"], key="pos_gamma_ccys")

        if st.button("🎯 Compute Gamma", key="pos_gamma_btn", type="primary"):
            with st.spinner("Computing gamma exposure..."):
                try:
                    engine = get_positioning_engine()
                    gamma_df = engine.get_gamma_dataframe(gamma_ccys)
                    if not gamma_df.empty:
                        st.session_state["pos_gamma"] = gamma_df
                        st.success(f"Gamma computed for {len(gamma_df)} currencies")
                    else:
                        st.warning(
                            "No usable gamma inputs are available from the "
                            "unified DAO. No substitute exposure was generated."
                        )
                except Exception as e:
                    st.error(f"Gamma error: {e}")

        gamma_df = st.session_state.get("pos_gamma", pd.DataFrame())
        if not gamma_df.empty:
            st.dataframe(gamma_df, use_container_width=True, hide_index=True)
            if "Gamma Z-Score" in gamma_df.columns:
                fig = go.Figure(data=[go.Bar(
                    x=gamma_df["Currency"], y=gamma_df["Gamma Z-Score"],
                    marker_color=["#ff1744" if abs(z) > 2 else "#ffa000" if abs(z) > 1 else "#78909c" for z in gamma_df["Gamma Z-Score"]],
                    text=[f"{z:+.2f}" for z in gamma_df["Gamma Z-Score"]], textposition="outside",
                )])
                fig.update_layout(
                    title="Dealer Gamma Z-Score (1Y Rolling)", yaxis_title="Z-Score", height=350,
                    template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                )
                fig.add_hline(y=2.0, line_dash="dot", line_color="red", annotation_text="High Pin Risk")
                fig.add_hline(y=-2.0, line_dash="dot", line_color="red")
                st.plotly_chart(fig, use_container_width=True)


# =============================================================================
# Event Playbook Tab
# =============================================================================

def render_event_playbook_tab():
    """Render Event Playbook: Macro Event Reaction Analysis."""
    st.markdown("### 📅 Event Playbook — Macro Reaction Analysis")
    st.markdown("*How do assets react to economic data releases? Beat/Miss bucketing, conditional returns & pre-trade positioning.*")
    st.markdown("---")

    try:
        from src.strategies.event_playbook import get_event_playbook, list_available_events, list_available_assets
    except ImportError:
        st.warning("⚠️ Event Playbook not available. Check that event_playbook.py is present.")
        return

    ep_tabs = st.tabs(["📊 Playbook Summary", "📈 Reaction Chart", "📋 Release History"])

    # ── Tab 1: Playbook Summary ──
    with ep_tabs[0]:
        st.subheader("Event Reaction Summary")
        st.caption("Select a macro event and target assets to see historical reaction patterns.")

        col1, col2 = st.columns([1, 1])
        with col1:
            events = list_available_events()
            sel_event = st.selectbox("Macro Event", events, index=0, key="ep_event")
        with col2:
            assets = list_available_assets()
            sel_assets = st.multiselect("Target Assets", assets, default=["USDCNH", "EURUSD", "Gold", "US 10Y", "DXY"], key="ep_assets")

        lookback_yrs = st.slider("Lookback (years)", 1, 10, 5, key="ep_lb")

        if st.button("📊 Run Playbook", key="ep_run_btn", type="primary"):
            with st.spinner(f"Analyzing {sel_event} reactions across {len(sel_assets)} assets..."):
                try:
                    playbook = get_event_playbook()
                    summary_df = playbook.get_playbook_summary(sel_event, sel_assets, lookback_yrs)
                    if not summary_df.empty:
                        st.session_state["ep_summary"] = summary_df
                        st.session_state["ep_last_event"] = sel_event
                        st.success(f"Analyzed {len(summary_df)} assets for {sel_event}")
                    else:
                        st.warning("No playbook results. Check Bloomberg connection and data availability.")
                except Exception as e:
                    st.error(f"Playbook error: {e}")

        summary_df = st.session_state.get("ep_summary", pd.DataFrame())
        if not summary_df.empty:
            st.dataframe(summary_df, use_container_width=True, hide_index=True)

            # Avg return chart at T+1
            if "Avg Ret Beat (T+1)" in summary_df.columns and "Avg Ret Miss (T+1)" in summary_df.columns:
                fig = go.Figure()
                fig.add_trace(go.Bar(x=summary_df["Asset"], y=summary_df["Avg Ret Beat (T+1)"], name="Beat (T+1)", marker_color="#00c853"))
                fig.add_trace(go.Bar(x=summary_df["Asset"], y=summary_df["Avg Ret Miss (T+1)"], name="Miss (T+1)", marker_color="#ff1744"))
                fig.update_layout(
                    title="Average T+1 Return by Beat/Miss", yaxis_title="Return (%)", height=350,
                    barmode="group", template="plotly_white",
                    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                )
                fig.add_hline(y=0, line_dash="solid", line_color="grey")
                st.plotly_chart(fig, use_container_width=True)

            # T+5 chart
            if "Avg Ret Beat (T+5)" in summary_df.columns and "Avg Ret Miss (T+5)" in summary_df.columns:
                fig2 = go.Figure()
                fig2.add_trace(go.Bar(x=summary_df["Asset"], y=summary_df["Avg Ret Beat (T+5)"], name="Beat (T+5)", marker_color="#2196f3"))
                fig2.add_trace(go.Bar(x=summary_df["Asset"], y=summary_df["Avg Ret Miss (T+5)"], name="Miss (T+5)", marker_color="#e91e63"))
                fig2.update_layout(
                    title="Average T+5 Return by Beat/Miss", yaxis_title="Return (%)", height=350,
                    barmode="group", template="plotly_white",
                    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                )
                fig2.add_hline(y=0, line_dash="solid", line_color="grey")
                st.plotly_chart(fig2, use_container_width=True)

    # ── Tab 2: Reaction Chart (Fan Chart) ──
    with ep_tabs[1]:
        st.subheader("Event Reaction Fan Chart")
        st.caption("Overlay all historical event-day paths for a single asset. Thick lines = average Beat/Miss path.")

        col1, col2 = st.columns([1, 1])
        with col1:
            fan_event = st.selectbox("Macro Event", list_available_events(), index=0, key="ep_fan_event")
        with col2:
            fan_asset = st.selectbox("Target Asset", list_available_assets(), index=0, key="ep_fan_asset")

        fan_lookback = st.slider("Lookback (years)", 1, 10, 3, key="ep_fan_lb")

        if st.button("📈 Generate Fan Chart", key="ep_fan_btn", type="primary"):
            with st.spinner("Building reaction paths..."):
                try:
                    playbook = get_event_playbook()
                    chart_data = playbook.get_reaction_chart_data(fan_event, fan_asset, fan_lookback, horizons=list(range(-5, 11)))
                    if chart_data:
                        st.session_state["ep_fan_data"] = chart_data
                        st.session_state["ep_fan_label"] = f"{fan_event} -> {fan_asset}"
                        st.success("Generated fan chart data")
                    else:
                        st.warning("No reaction data available.")
                except Exception as e:
                    st.error(f"Fan chart error: {e}")

        chart_data = st.session_state.get("ep_fan_data", {})
        if chart_data:
            fig = go.Figure()
            horizons = list(range(-5, 11))

            # Individual paths (thin, low opacity)
            if "all_paths" in chart_data:
                all_df = chart_data["all_paths"]
                for col_name in all_df.columns[:30]:
                    fig.add_trace(go.Scatter(
                        x=horizons[:len(all_df[col_name].dropna())],
                        y=all_df[col_name].dropna().values,
                        mode="lines",
                        line=dict(color="rgba(150,150,150,0.15)", width=1),
                        showlegend=False, hoverinfo="skip",
                    ))

            # Average Beat path
            if "avg_beat" in chart_data:
                avg_b = chart_data["avg_beat"]
                fig.add_trace(go.Scatter(
                    x=avg_b.index.astype(int).tolist(), y=avg_b.values,
                    mode="lines+markers", name="Avg BEAT",
                    line=dict(color="#00c853", width=3), marker=dict(size=5),
                ))

            # Average Miss path
            if "avg_miss" in chart_data:
                avg_m = chart_data["avg_miss"]
                fig.add_trace(go.Scatter(
                    x=avg_m.index.astype(int).tolist(), y=avg_m.values,
                    mode="lines+markers", name="Avg MISS",
                    line=dict(color="#ff1744", width=3), marker=dict(size=5),
                ))

            fig.add_vline(x=0, line_dash="dash", line_color="white", line_width=2, annotation_text="Release")
            fig.add_hline(y=0, line_dash="solid", line_color="grey")
            fig.update_layout(
                title=f"Reaction Fan Chart: {st.session_state.get('ep_fan_label', '')}",
                xaxis_title="Trading Days from Release",
                yaxis_title="Cumulative Return (%)",
                height=500, template="plotly_white",
                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
            )
            st.plotly_chart(fig, use_container_width=True)

    # ── Tab 3: Release History ──
    with ep_tabs[2]:
        st.subheader("Economic Release History")
        st.caption("Individual releases with actual vs survey, surprise classification.")

        rel_event = st.selectbox("Event", list_available_events(), index=0, key="ep_rel_event")
        rel_years = st.slider("Years of history", 1, 10, 3, key="ep_rel_yrs")

        if st.button("📋 Load Releases", key="ep_rel_btn", type="primary"):
            with st.spinner("Loading release history..."):
                try:
                    from src.strategies.event_playbook import get_event_playbook, EVENT_CATALOG
                    playbook = get_event_playbook()
                    releases = playbook.get_releases(rel_event, rel_years)
                    if releases:
                        rel_rows = [{
                            "Date": f"{r.release_date} {EVENT_CATALOG.get(rel_event, {}).get('release_time', '')} {EVENT_CATALOG.get(rel_event, {}).get('timezone', '')}".strip(),
                            "Initial Print (PIT)": round(r.actual_pit, 3),
                            "Revised Print": round(r.actual_revised, 3),
                            "Prelim Revision": round(r.preliminary_revision, 3) if r.preliminary_revision is not None else None,
                            "Final Revision": round(r.final_revision, 3) if r.final_revision is not None else None,
                            "Survey": round(r.survey, 3),
                            "Whisper": round(r.whisper, 3) if r.whisper is not None else None,
                            "Surprise": round(r.surprise, 3),
                            "Surprise %": round(r.surprise_pct, 2),
                            "Bucket": r.bucket,
                        } for r in releases]
                        st.session_state["ep_releases"] = pd.DataFrame(rel_rows)
                        st.success(f"Loaded {len(rel_rows)} releases for {rel_event}")
                    else:
                        st.warning("No releases found.")
                except Exception as e:
                    st.error(f"Release history error: {e}")

        rel_df = st.session_state.get("ep_releases", pd.DataFrame())
        if not rel_df.empty:
            st.dataframe(rel_df, use_container_width=True, hide_index=True)

            if "Surprise" in rel_df.columns:
                fig = go.Figure(data=[go.Histogram(x=rel_df["Surprise"], nbinsx=20, marker_color="#4a90d9")])
                fig.update_layout(
                    title="Surprise Distribution",
                    xaxis_title="Surprise (Actual - Survey)",
                    yaxis_title="Frequency", height=300,
                    template="plotly_white",
                    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                )
                fig.add_vline(x=0, line_dash="dash", line_color="grey")
                st.plotly_chart(fig, use_container_width=True)


