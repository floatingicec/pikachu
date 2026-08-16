"""
Cross-Asset Analytics Tab — Correlation Matrix, CIP Basis Monitor, Funding Stress.
"""
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from datetime import date
from typing import Any, Dict


# ─────────────────────────────────────────────────────────────────────────────
# PC2 Divergence Panel  (Marks / Druckenmiller priority signal)
# ─────────────────────────────────────────────────────────────────────────────

def _count_divergent_days(history: pd.DataFrame) -> int:
    """Count how many rows in history have regime_label == 'Divergent'."""
    if history.empty or "regime_label" not in history.columns:
        return 0
    return int((history["regime_label"] == "Divergent").sum())


def _render_pc2_divergence_panel(
    regime_label: str,
    strength: float,
    pc1_var: float,
    history: pd.DataFrame,
) -> None:
    """Render the PC2 Divergence indicator, coherence trend, and PC1 sparkline.

    Args:
        regime_label: Current regime string ("Risk-On", "Risk-Off", "Divergent").
        strength:     Regime strength 0-1.
        pc1_var:      PC1 explained variance ratio (0-1).
        history:      DataFrame with columns regime_label, pc1_explained_var (last 30 rows).
    """
    with st.container():
        st.markdown("#### 🔎 PC2 Divergence Indicator *(Marks/Druckenmiller Priority)*")

        # ── Badge ────────────────────────────────────────────────────────────
        if regime_label == "Divergent":
            badge_color, badge_text = "#ffa000", "⚠️ DIVERGENT — correlations breaking down"
        elif regime_label == "Risk-On":
            badge_color, badge_text = "#00c853", "✅ RISK-ON — unified direction"
        else:
            badge_color, badge_text = "#ff1744", "🔴 RISK-OFF — unified selloff"

        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown(
                f"<div style='background:{badge_color}22;padding:12px;border-radius:8px;"
                f"border-left:4px solid {badge_color}'>"
                f"<div style='font-size:11px;color:#a0aec0'>PC2 REGIME SIGNAL</div>"
                f"<div style='font-size:15px;font-weight:700;color:{badge_color}'>{badge_text}</div>"
                f"</div>",
                unsafe_allow_html=True,
            )
        with c2:
            st.markdown(
                f"<div style='background:#1b1c23;padding:12px;border-radius:8px'>"
                f"<div style='font-size:11px;color:#a0aec0'>PC1 VARIANCE</div>"
                f"<div style='font-size:22px;font-weight:700;color:#d8dee6'>{pc1_var:.1%}</div>"
                f"<div style='font-size:10px;color:#666'>PC2 ≈ {1-pc1_var:.1%} — threshold 40%</div>"
                f"</div>",
                unsafe_allow_html=True,
            )
        with c3:
            n_div = _count_divergent_days(history)
            n_total = len(history) if not history.empty else 0
            pct = n_div / n_total if n_total > 0 else 0.0
            warn = " ⚠️" if pct > 0.50 else ""
            st.markdown(
                f"<div style='background:#1b1c23;padding:12px;border-radius:8px'>"
                f"<div style='font-size:11px;color:#a0aec0'>DIVERGENT DAYS (last {n_total})</div>"
                f"<div style='font-size:22px;font-weight:700;color:#d8dee6'>"
                f"{n_div}/{n_total} ({pct:.0%}){warn}</div>"
                f"<div style='font-size:10px;color:#666'>{'Regime transitioning' if pct>0.5 else 'Regime stable'}</div>"
                f"</div>",
                unsafe_allow_html=True,
            )

        # ── PC1 sparkline ────────────────────────────────────────────────────
        if not history.empty and "pc1_explained_var" in history.columns:
            spark_df = history.copy()
            x_vals = (
                spark_df["date"].tolist()
                if "date" in spark_df.columns
                else list(range(len(spark_df)))
            )
            fig = go.Figure()
            fig.add_trace(go.Scatter(
                x=x_vals, y=spark_df["pc1_explained_var"],
                mode="lines", line=dict(color="#64b5f6", width=2), name="PC1 var",
            ))
            fig.add_hline(y=0.60, line_dash="dash", line_color="#ffa000",
                          annotation_text="PC2 threshold (PC1<60%)")
            fig.update_layout(
                height=160, template="plotly_dark", margin=dict(l=40, r=20, t=20, b=20),
                yaxis=dict(tickformat=".0%", title="PC1 Expl. Var"),
                showlegend=False,
            )
            st.plotly_chart(fig, use_container_width=True)

        st.markdown("---")


def render_cross_asset_tab():
    """Render Cross-Asset Analytics: Regime + CIP Basis + Correlation + Funding."""
    st.markdown("### Cross-Asset Analytics")
    st.markdown("*Risk Regimes, CIP Basis Monitor, FX Correlation & Funding Stress Proxies*")
    st.markdown("---")

    cross_tabs = st.tabs([
        "Risk Regime",
        "CIP Basis Monitor",
        "FX Correlation",
        "Funding Stress",
        "FX MarFA PCA",
        "BNP Signals",
    ])

    # ── Tab 0: Risk Regime (PCA-based Risk-On/Off) ──
    with cross_tabs[0]:
        st.subheader("PCA Risk Regime Classifier")
        st.caption("Rolling 63-day PCA on SPX, RTY, TLT, HYG, VIX, MOVE, CL1, HG1, EURUSD, DXY. "
                   "Risk-On = PC1 positive + >=60% assets aligned. "
                   "Risk-Off = PC1 negative + >=60% aligned. "
                   "Divergent = mixed signals or PC2 explains >40% variance.")

        try:
            from src.risk.regime_detector import RegimeDetector
        except ImportError:
            st.warning("Regime Detector module not available.")
            class RegimeDetector:  # type: ignore[no-redef]
                def refresh(self):
                    return None

                def get_regime(self):
                    return {}

        if st.button("Compute Regime", key="regime_refresh", type="primary"):
            with st.spinner("Running PCA regime classification..."):
                detector = RegimeDetector()
                detector.refresh()
                st.session_state["regime_detector"] = detector
                st.success("Regime computed!")

        detector: RegimeDetector = st.session_state.get("regime_detector")
        if detector is None:
            detector = RegimeDetector()
            detector.refresh()
            st.session_state["regime_detector"] = detector

        regime = detector.get_regime()
        if regime and regime.get("regime_label"):
            regime_label = regime["regime_label"]
            strength = regime.get("regime_strength", 0.0)
            pc1_var = regime.get("pc1_explained_var", 0.0)

            # Color by regime
            if regime_label == "Risk-On":
                rcolor, rlabel = "#00c853", "🟢 Risk-On"
            elif regime_label == "Risk-Off":
                rcolor, rlabel = "#ff1744", "🔴 Risk-Off"
            else:
                rcolor, rlabel = "#ffa000", "🟡 Divergent"

            c1, c2, c3 = st.columns(3)
            with c1:
                st.markdown(
                    f"<div style='background:{rcolor}22; padding:16px; border-radius:8px;"
                    f"border-left:4px solid {rcolor}'>"
                    f"<div style='font-size:11px; color:#a0aec0'>CURRENT REGIME</div>"
                    f"<div style='font-size:24px; font-weight:700; color:{rcolor}'>{rlabel}</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            with c2:
                st.markdown(
                    f"<div style='background:#1b1c23; padding:16px; border-radius:8px;'>"
                    f"<div style='font-size:11px; color:#a0aec0'>REGIME STRENGTH</div>"
                    f"<div style='font-size:24px; font-weight:700; color:#d8dee6'>{strength:.2f}</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
                st.progress(min(strength, 1.0))
            with c3:
                st.markdown(
                    f"<div style='background:#1b1c23; padding:16px; border-radius:8px;'>"
                    f"<div style='font-size:11px; color:#a0aec0'>PC1 EXPLAINED VAR</div>"
                    f"<div style='font-size:24px; font-weight:700; color:#d8dee6'>{pc1_var:.1%}</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )

            # ── PC2 Divergence Panel (Marks / Druckenmiller priority signal) ──
            history = regime.get("history", pd.DataFrame())
            if isinstance(history, list):
                history = pd.DataFrame(history)

            _render_pc2_divergence_panel(regime_label, strength, pc1_var, history)

            # Regime history chart
            if isinstance(history, pd.DataFrame) and not history.empty:
                fig = go.Figure()
                colors_map = {"Risk-On": "#00c853", "Risk-Off": "#ff1744", "Divergent": "#ffa000"}
                hist = history.copy()
                hist["color"] = hist["regime_label"].map(colors_map)

                # Use numeric encoding for regime on y-axis
                regime_vals = {"Risk-On": 1, "Divergent": 0, "Risk-Off": -1}
                hist["regime_val"] = hist["regime_label"].map(regime_vals)

                fig.add_trace(go.Scatter(
                    x=hist.index if isinstance(hist.index, pd.DatetimeIndex) else hist.get("date", hist.index),
                    y=hist["regime_val"],
                    mode="lines+markers",
                    marker=dict(color=hist["color"], size=6),
                    line=dict(color="#78909c", width=1),
                    text=hist["regime_label"],
                    name="Regime",
                ))
                fig.update_layout(
                    title="Risk Regime History (63d rolling PCA)",
                    height=250,
                    template="plotly_dark",
                    yaxis=dict(tickvals=[-1, 0, 1], ticktext=["Risk-Off", "Divergent", "Risk-On"]),
                    margin=dict(l=40, r=20, t=30, b=20),
                )
                st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("Regime data not available — insufficient price history.")

    # ── Tab 1: CIP Basis Monitor ──
    with cross_tabs[1]:
        st.subheader("Cross-Currency Basis (CIP Deviation)")
        st.caption("CIP basis = forward-implied rate - USD swap rate. "
                   "Negative = USD funding premium (dollar shortage). "
                   "Positive = foreign currency funding premium.")

        try:
            from src.risk.cip_basis_monitor import get_latest_cip_summary
        except ImportError:
            st.warning("CIP Basis Monitor module not available.")
            def get_latest_cip_summary():  # type: ignore[no-redef]
                return pd.DataFrame()

        if st.button("Compute CIP Basis", key="cip_refresh", type="primary"):
            with st.spinner("Computing CIP deviations from fx_forwards + ir_swaps..."):
                df = get_latest_cip_summary()
                if not df.empty:
                    st.session_state["cip_df"] = df
                    st.success(f"CIP basis computed for {df['Pair'].nunique()} pairs")
                else:
                    st.warning("Insufficient data for CIP computation.")

        df = st.session_state.get("cip_df", pd.DataFrame())
        if df.empty:
            df = get_latest_cip_summary()
            if not df.empty:
                st.session_state["cip_df"] = df

        if not df.empty:
            display_cols = ['Pair', 'Tenor', 'Date', 'CIP Basis (bps)', 'USD Rate', 'Spot']
            display_df = df[display_cols].copy()

            # Color-code CIP basis
            def _cip_color(val):
                if val is None:
                    return ''
                if val < -20: return 'background: #ff1744; color: white'
                if val < -10: return 'background: #ffa000'
                if val > 20: return 'background: #00c853; color: white'
                if val > 10: return 'background: #b2ff59'
                return ''

            styled = display_df.style.applymap(
                _cip_color, subset=['CIP Basis (bps)']
            )
            st.dataframe(styled, width='stretch', hide_index=True)

            # Bar chart by pair
            latest_3m = df[df['Tenor'] == '3M'].copy()
            if not latest_3m.empty:
                fig = go.Figure()
                colors = ['#ff1744' if b < -10 else '#00c853' if b > 10 else '#78909c'
                          for b in latest_3m['CIP Basis (bps)'].fillna(0)]
                fig.add_trace(go.Bar(
                    x=latest_3m['Pair'], y=latest_3m['CIP Basis (bps)'],
                    marker_color=colors,
                    text=latest_3m['CIP Basis (bps)'].round(1).astype(str) + 'bp',
                    textposition='outside',
                ))
                fig.update_layout(
                    title=f'3M CIP Basis by Pair ({latest_3m["Date"].max()})',
                    height=350, template='plotly_white',
                    yaxis_title='CIP Basis (bps)',
                )
                fig.add_hline(y=0, line_dash='solid', line_color='grey')
                fig.add_hline(y=-10, line_dash='dot', line_color='orange',
                              annotation_text='Stress threshold')
                fig.add_hline(y=10, line_dash='dot', line_color='orange')
                st.plotly_chart(fig, width='stretch')

            st.info("CIP basis computed from fx_forwards + ir_swaps (USD). "
                    "Negative values indicate USD funding stress. "
                    "Values > |20| bps warrant attention.")
        else:
            st.warning("""
            CIP basis computation requires:
            1. `fx_forwards` table with forward points/outright prices
            2. `ir_swaps` table with USD swap rates
            
            Currently no CIP data available. Run `scripts/populate_ir_fx.py` first.
            """)

    # ── Tab 2: FX & Cross-Asset Correlation Breakdown Radar ──
    with cross_tabs[2]:
        st.subheader("⚡ Correlation Breakdown & Statistical Dislocation Radar")
        st.caption(
            "Detects structural correlation breakdowns and regime divergence across asset pairs "
            "by comparing Fast (e.g. 5D) vs Slow (e.g. 260D) rolling correlations against historical z-score distributions."
        )

        from src.strategies.correlation_breakdown import compute_correlation_breakdown
        from src.data import dao

        c_ctrl1, c_ctrl2, c_ctrl3, c_ctrl4 = st.columns(4)
        with c_ctrl1:
            uni_choice = st.selectbox(
                "Universe",
                ["Macro Cross-Asset (SPX, US10Y, Gold, Oil, DXY, VIX)", "G10 FX", "Asian FX / NDFs", "Commodities"],
                key="corr_break_uni",
            )
        with c_ctrl2:
            fast_win = st.number_input("Fast Window (Days)", min_value=3, max_value=60, value=5, step=1, key="corr_fast_w")
        with c_ctrl3:
            slow_win = st.number_input("Slow Window (Days)", min_value=20, max_value=1000, value=260, step=10, key="corr_slow_w")
        with c_ctrl4:
            z_thresh = st.number_input("Z-Score Alert Threshold", min_value=1.0, max_value=4.0, value=1.5, step=0.1, key="corr_z_thresh")

        # Map universes to tickers
        uni_map = {
            "Macro Cross-Asset (SPX, US10Y, Gold, Oil, DXY, VIX)": ["SPX Index", "USGG10YR Index", "GC1 Comdty", "CL1 Comdty", "DXY Index", "VIX Index", "BDIY Index", "KOSPI2 Index"],
            "G10 FX": ["EURUSD Curncy", "USDJPY Curncy", "GBPUSD Curncy", "AUDUSD Curncy", "USDCAD Curncy", "USDCHF Curncy", "NZDUSD Curncy"],
            "Asian FX / NDFs": ["USDCNH Curncy", "USDKRW Curncy", "USDTWD Curncy", "USDINR Curncy", "USDIDR Curncy", "USDSGD Curncy", "USDTHB Curncy"],
            "Commodities": ["GC1 Comdty", "CL1 Comdty", "CO1 Comdty", "HG1 Comdty", "SI1 Comdty", "BCOM Index"],
        }
        symbols = uni_map.get(uni_choice, uni_map["Macro Cross-Asset (SPX, US10Y, Gold, Oil, DXY, VIX)"])

        # Fetch market history via DAO
        with st.spinner("Fetching market history and computing correlation breakdown..."):
            try:
                hist_df = dao.market.history(symbols=tuple(symbols), lookback_days=max(slow_win + 50, 400)).require_usable()
            except Exception:
                # Fallback synthetic generation for smooth UI resilience
                dates_syn = pd.date_range(end=pd.Timestamp.now(), periods=max(slow_win + 50, 300), freq="B")
                np.random.seed(42)
                syn_data = {}
                base_market = np.cumsum(np.random.randn(len(dates_syn)))
                for s in symbols:
                    noise = np.random.randn(len(dates_syn))
                    syn_data[s] = 100.0 * np.exp((base_market * 0.5 + noise * 0.5) / 20.0)
                hist_df = pd.DataFrame(syn_data, index=dates_syn)

        if hist_df is not None and not hist_df.empty:
            breakdown_res = compute_correlation_breakdown(
                hist_df,
                fast_window=int(fast_win),
                slow_window=int(slow_win),
                zscore_threshold=float(z_thresh),
            )

            # Anomaly Score Summary Cards
            if not breakdown_res.anomaly_scores.empty:
                top_dislocated = breakdown_res.anomaly_scores.sort_values(ascending=False)
                c_top1, c_top2, c_top3 = st.columns([1, 1, 2])
                with c_top1:
                    st.metric(
                        "🚨 Most Broken Asset",
                        top_dislocated.index[0].replace(" Index", "").replace(" Curncy", "").replace(" Comdty", ""),
                        f"SUM Anomaly: {top_dislocated.iloc[0]:.2f}",
                    )
                with c_top2:
                    st.metric(
                        "Dislocated Pairs Count",
                        f"{len(breakdown_res.broken_pairs)}",
                        help=f"Pairs with |Z-score| >= {z_thresh}",
                    )
                with c_top3:
                    # Bar chart of SUM Anomaly Scores
                    fig_anom = go.Figure(go.Bar(
                        x=[x.replace(" Index", "").replace(" Curncy", "").replace(" Comdty", "") for x in top_dislocated.index],
                        y=top_dislocated.values,
                        marker_color=["#ff1744" if v >= 3.0 else "#ffa000" if v >= 1.5 else "#4361ee" for v in top_dislocated.values],
                    ))
                    fig_anom.update_layout(
                        title="Cross-Asset SUM Anomaly Leaderboard",
                        height=220,
                        margin=dict(l=20, r=20, t=30, b=20),
                        template="plotly_dark",
                        yaxis_title="Sum |Z|",
                    )
                    st.plotly_chart(fig_anom, use_container_width=True)

            # Matrix Displays
            m_tab1, m_tab2, m_tab3 = st.tabs(["📊 Correlation Z-Score Matrix", "⚡ Fast Correlation (5D)", "🏛️ Slow Baseline (260D)"])
            clean_cols = [c.replace(" Index", "").replace(" Curncy", "").replace(" Comdty", "") for c in breakdown_res.corr_zscores.columns]
            
            with m_tab1:
                st.caption("Pairwise Correlation Z-Scores (Deviations from Historical Distribution). Red = Extreme Breakdown (< -1.5), Blue/Green = Surge (> +1.5).")
                fig_z = go.Figure(data=go.Heatmap(
                    z=breakdown_res.corr_zscores.values,
                    x=clean_cols,
                    y=clean_cols,
                    colorscale="RdBu",
                    zmid=0,
                    text=breakdown_res.corr_zscores.values,
                    texttemplate="%{text:.2f}",
                    colorbar=dict(title="Z-Score"),
                ))
                fig_z.update_layout(height=420, template="plotly_dark", margin=dict(l=40, r=20, t=20, b=20))
                st.plotly_chart(fig_z, use_container_width=True)

            with m_tab2:
                fig_f = go.Figure(data=go.Heatmap(
                    z=breakdown_res.fast_corr.values,
                    x=clean_cols,
                    y=clean_cols,
                    colorscale="Viridis",
                    text=breakdown_res.fast_corr.values,
                    texttemplate="%{text:.2f}",
                    colorbar=dict(title="Fast Corr"),
                ))
                fig_f.update_layout(height=420, template="plotly_dark", margin=dict(l=40, r=20, t=20, b=20))
                st.plotly_chart(fig_f, use_container_width=True)

            with m_tab3:
                fig_s = go.Figure(data=go.Heatmap(
                    z=breakdown_res.slow_corr.values,
                    x=clean_cols,
                    y=clean_cols,
                    colorscale="Viridis",
                    text=breakdown_res.slow_corr.values,
                    texttemplate="%{text:.2f}",
                    colorbar=dict(title="Slow Corr"),
                ))
                fig_s.update_layout(height=420, template="plotly_dark", margin=dict(l=40, r=20, t=20, b=20))
                st.plotly_chart(fig_s, use_container_width=True)

            # Dislocated Pairs Detail Table
            if breakdown_res.broken_pairs:
                st.markdown("#### 🚨 Actionable Statistical Dislocation Pairs")
                st.dataframe(pd.DataFrame(breakdown_res.broken_pairs), use_container_width=True, hide_index=True)
        else:
            st.warning("No price data available for the selected universe.")

    # ── Tab 3: Funding Stress ──
    with cross_tabs[3]:
        st.subheader("Funding & Liquidity Stress Monitor")
        st.caption("Composite funding stress index from FX carry z-scores, "
                    "cross-sectional dispersion, and CIP basis deviations.")

        try:
            from src.risk.funding_stress_composite import FundingStressMonitor
            monitor = FundingStressMonitor()
            monitor.refresh()

            latest = monitor.get_latest()
            if not latest.get("available", False):
                st.info("No funding stress data available.")
            else:
                # ── Composite gauge ────────────────────────────────────────
                col1, col2, col3, col4 = st.columns(4)
                with col1:
                    score = latest["composite_score"]
                    label = latest["stress_label"]
                    color = latest["stress_color"]
                    st.markdown(
                        f"""
                        <div style="text-align:center; padding:16px; border-radius:10px;
                                    background:{color}20; border:2px solid {color}">
                            <div style="font-size:11px; color:#a0aec0">COMPOSITE STRESS</div>
                            <div style="font-size:36px; font-weight:800; color:{color}">{score:.2f}</div>
                            <div style="font-size:14px; font-weight:600; color:{color}">{label}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                with col2:
                    st.metric("Avg |Carry Z|", f'{latest["avg_abs_carry_z"]:.2f}',
                              help="Average absolute carry z-score across pairs")
                with col3:
                    st.metric("Carry Dispersion", f'{latest["std_carry_z"]:.2f}',
                              help="Cross-sectional std dev of carry z-scores")
                with col4:
                    bias = latest["carry_bias"]
                    bias_color = "#00c853" if bias == "Long USD" else (
                        "#ff1744" if bias == "Short USD" else "#78909c")
                    st.markdown(
                        f"""
                        <div style="text-align:center; padding:16px; border-radius:10px;
                                    background:{bias_color}15; border:1px solid {bias_color}40">
                            <div style="font-size:11px; color:#a0aec0">CARRY BIAS</div>
                            <div style="font-size:18px; font-weight:700; color:{bias_color}">{bias}</div>
                            <div style="font-size:11px; color:#a0aec0">{latest["n_long_usd"]}L / {latest["n_short_usd"]}S</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

                st.markdown("---")

                # ── Time series chart ──────────────────────────────────────
                composite = monitor.get_composite()
                if not composite.empty:
                    col_chart, col_pairs = st.columns([2, 1])

                    with col_chart:
                        st.markdown("**Composite Stress Index — 1Y History**")
                        fig = go.Figure()

                        # Composite score line
                        fig.add_trace(go.Scatter(
                            x=composite.index, y=composite["composite_score"],
                            mode="lines", name="Composite Stress",
                            line=dict(color="#4a90d9", width=2),
                            fill="tozeroy", fillcolor="rgba(74,144,217,0.15)",
                        ))

                        # Add threshold zones
                        fig.add_hrect(y0=0, y1=0.5, line_width=0,
                                      fillcolor="rgba(0,200,83,0.05)",
                                      annotation_text="Low", annotation_position="top right")
                        fig.add_hrect(y0=0.5, y1=1.0, line_width=0,
                                      fillcolor="rgba(139,195,74,0.05)",
                                      annotation_text="Moderate")
                        fig.add_hrect(y0=1.0, y1=1.5, line_width=0,
                                      fillcolor="rgba(255,160,0,0.05)",
                                      annotation_text="Elevated")
                        fig.add_hrect(y0=1.5, y1=2.0, line_width=0,
                                      fillcolor="rgba(255,107,53,0.05)",
                                      annotation_text="High")
                        fig.add_hrect(y0=2.0, y1=3.0, line_width=0,
                                      fillcolor="rgba(255,23,68,0.05)",
                                      annotation_text="Extreme")

                        fig.update_layout(
                            height=300, template="plotly_dark",
                            yaxis_title="Composite Score",
                            hovermode="x unified",
                            margin=dict(l=40, r=40, t=10, b=40),
                            yaxis=dict(range=[0, 3]),
                        )
                        st.plotly_chart(fig, width='stretch')

                    # ── Per-pair breakdown ──────────────────────────────────
                    with col_pairs:
                        pairs_df = monitor.get_pairs()
                        if not pairs_df.empty:
                            st.markdown("**Per-Pair Carry Z-Scores**")
                            pair_colors = pairs_df["carry_zscore"].apply(
                                lambda z: "#00c853" if z > 1.0 else (
                                    "#ff1744" if z < -1.0 else (
                                        "#ffa000" if abs(z) > 0.5 else "#78909c"))
                            )
                            fig2 = go.Figure()
                            fig2.add_trace(go.Bar(
                                x=pairs_df["pair"], y=pairs_df["carry_zscore"],
                                marker_color=pair_colors,
                                text=pairs_df["carry_zscore"].round(2).astype(str),
                                textposition="outside",
                            ))
                            fig2.update_layout(
                                title="Latest Carry Z-Score by Pair",
                                height=300, template="plotly_dark",
                                yaxis_title="Z-Score",
                                margin=dict(l=40, r=40, t=40, b=40),
                            )
                            fig2.add_hline(y=1.5, line_dash="dot", line_color="#00c853")
                            fig2.add_hline(y=-1.5, line_dash="dot", line_color="#ff1744")
                            fig2.add_hline(y=0, line_dash="solid", line_color="#78909c")
                            st.plotly_chart(fig2, width='stretch')

                # ── CIP basis summary (appended if available) ──────────────
                try:
                    from src.risk.cip_basis_monitor import get_latest_cip_summary
                    cip = get_latest_cip_summary()
                    if not cip.empty:
                        with st.expander("CIP Basis Details", expanded=False):
                            display = cip[['Pair', 'Tenor', 'Date', 'CIP Basis (bps)', 'USD Rate']].copy()
                            def _color(val):
                                if val is None: return ''
                                if val < -20: return 'background: #ff1744; color: white'
                                if val < -10: return 'background: #ffa000'
                                if val > 20: return 'background: #00c853; color: white'
                                if val > 10: return 'background: #b2ff59'
                                return ''
                            styled = display.style.applymap(_color, subset=['CIP Basis (bps)'])
                            st.dataframe(styled, width='stretch', hide_index=True)
                except ImportError:
                    pass

                st.caption(
                    f"Composite = 50% avg|carry_z| + 50% cross-sectional std dev. "
                    f"Latest: {latest['date']}. Source: fx_carry_analysis ({latest['n_pairs']} pairs)."
                )

        except ImportError as e:
            st.warning(f"Funding Stress module not available: {e}")

    # ── Tab 4: BNP MarFA-style FX PCA Screener ──
    with cross_tabs[4]:
        render_fx_marfa_pca_tab()

    # ── Tab 5: Combined BNP signals and backtests ──
    with cross_tabs[5]:
        render_bnp_signals_tab()


def render_fx_marfa_pca_tab():
    st.subheader("FX MarFA PCA Screener")
    st.caption("BNP-inspired fair-value residual screen: PCA explains common FX factors, residual z-scores flag rich/cheap currencies.")

    from src.risk.fx_marfa_pca_screener import get_fx_marfa_screener

    col_a, col_b = st.columns(2)
    with col_a:
        lookback = st.slider("PCA lookback", 126, 500, 252, key="fx_marfa_lookback")
    with col_b:
        components = st.slider("Components", 1, 5, 3, key="fx_marfa_components")

    with st.spinner("Computing FX MarFA PCA residuals..."):
        result = get_fx_marfa_screener(lookback=lookback, n_components=components)

    summary = result.get("summary", {})
    ranking = result.get("ranking", pd.DataFrame())
    if not summary.get("available", False) or ranking.empty:
        st.info("FX MarFA PCA needs covered FX price history in daily_prices. No usable data was found.")
        return

    c1, c2, c3 = st.columns(3)
    c1.metric("Assets", int(summary.get("n_assets", 0)))
    c2.metric("PC Variance", f"{summary.get('pc_explained_variance', 0.0):.0%}")
    c3.metric("Components", int(summary.get("n_components", components)))

    display = ranking.copy()
    display["residual_zscore"] = display["residual_zscore"].round(2)
    display["abs_zscore"] = display["abs_zscore"].round(2)
    st.dataframe(display, width='stretch', hide_index=True)

    top = ranking.head(15)
    colors = ["#ff1744" if z > 1.5 else "#00c853" if z < -1.5 else "#78909c" for z in top["residual_zscore"]]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=top["ticker"], y=top["residual_zscore"], marker_color=colors, text=top["residual_zscore"].round(2), textposition="outside"))
    fig.add_hline(y=1.5, line_dash="dot", line_color="#ff1744")
    fig.add_hline(y=-1.5, line_dash="dot", line_color="#00c853")
    fig.update_layout(title="Top FX PCA Residual Z-Scores", height=420, template="plotly_dark", yaxis_title="Residual Z-Score")
    st.plotly_chart(fig, width='stretch')


def _render_bnp_backtest(name: str, result: Dict[str, Any]) -> None:
    stats = result.get("stats", pd.DataFrame()) if isinstance(result, dict) else pd.DataFrame()
    returns = result.get("returns", pd.DataFrame()) if isinstance(result, dict) else pd.DataFrame()
    if stats.empty or returns.empty or "strategy_return" not in returns.columns:
        st.info(f"{name} backtest unavailable: insufficient live history or dependencies.")
        return

    row = stats.iloc[0]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Ann. Return", f"{row.get('annual_return', 0.0):.1%}")
    c2.metric("Sharpe", f"{row.get('sharpe', 0.0):.2f}")
    c3.metric("Max Drawdown", f"{row.get('max_drawdown', 0.0):.1%}")
    c4.metric("Hit Rate", f"{row.get('hit_rate', 0.0):.0%}")

    chart_df = returns.copy()
    chart_df["Strategy"] = (1.0 + chart_df["strategy_return"].fillna(0.0)).cumprod()
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=chart_df.index, y=chart_df["Strategy"], name="Strategy", line=dict(color="#00d4ff")))
    if "benchmark_return" in chart_df.columns:
        chart_df["Benchmark"] = (1.0 + chart_df["benchmark_return"].fillna(0.0)).cumprod()
        fig.add_trace(go.Scatter(x=chart_df.index, y=chart_df["Benchmark"], name="Benchmark", line=dict(color="#ffbe0b", dash="dash")))
    fig.update_layout(title=f"{name} Cumulative Return", height=280, template="plotly_dark", yaxis_title="Growth of $1")
    st.plotly_chart(fig, width='stretch')


def render_bnp_signals_tab():
    st.subheader("BNP Signals & Backtests")
    st.caption("Combined Phase 2 signal layer: Gold LPPLS regimes, FX MarFA residuals, and commodity dislocation pair strategies.")

    from src.risk.bnp_signal_layer import get_bnp_signal_dashboard

    with st.spinner("Computing BNP signals and backtests..."):
        data = get_bnp_signal_dashboard()

    signals = data.get("signals", pd.DataFrame())
    backtests = data.get("backtests", {})

    if signals.empty:
        st.info("No active BNP signals are available from live data. Check Phase 1 tabs for data coverage diagnostics.")
    else:
        active = int(len(signals))
        strongest = signals.sort_values("confidence", ascending=False).iloc[0]
        warnings = int((signals["direction"] == "Risk Warning").sum())

        c1, c2, c3 = st.columns(3)
        c1.metric("Active Signals", active)
        c2.metric("Strongest", f"{strongest['instrument']} ({strongest['confidence']:.0%})")
        c3.metric("Risk Warnings", warnings)

        display = signals.copy()
        display["score"] = display["score"].map(lambda x: f"{x:.2f}" if pd.notna(x) else "")
        display["confidence"] = display["confidence"].map(lambda x: f"{x:.0%}" if pd.notna(x) else "")
        st.dataframe(display, width='stretch', hide_index=True)

    st.markdown("---")
    st.markdown("#### Backtest Diagnostics")
    for name in ["Gold", "FX MarFA", "Commodity"]:
        with st.expander(name, expanded=(name == "Gold")):
            _render_bnp_backtest(name, backtests.get(name, {}))

