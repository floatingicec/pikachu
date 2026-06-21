"""
Cross-Asset Analytics Tab — Correlation Matrix, CIP Basis Monitor, Funding Stress.
"""
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from datetime import date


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
    ])

    # ── Tab 0: Risk Regime (PCA-based Risk-On/Off) ──
    with cross_tabs[0]:
        st.subheader("PCA Risk Regime Classifier")
        st.caption("Rolling 63-day PCA on SPX, US2Y, US10Y, DXY, EURUSD, XAU. "
                   "Risk-On = PC1 positive + >60% assets aligned. "
                   "Risk-Off = PC1 negative + >60% aligned. "
                   "Divergent = mixed signals or PC2 explains >40% variance.")

        try:
            from src.risk.regime_detector import RegimeDetector
        except ImportError:
            st.warning("Regime Detector module not available.")
            return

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

            # Regime history chart
            history = regime.get("history", pd.DataFrame())
            if isinstance(history, list):
                history = pd.DataFrame(history)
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
                st.plotly_chart(fig, width='stretch')
        else:
            st.info("Regime data not available — insufficient price history.")

    # ── Tab 1: CIP Basis Monitor ──
    with cross_tabs[0]:
        st.subheader("Cross-Currency Basis (CIP Deviation)")
        st.caption("CIP basis = forward-implied rate - USD swap rate. "
                   "Negative = USD funding premium (dollar shortage). "
                   "Positive = foreign currency funding premium.")

        try:
            from src.risk.cip_basis_monitor import get_latest_cip_summary
        except ImportError:
            st.warning("CIP Basis Monitor module not available.")
            return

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

    # ── Tab 2: FX Correlation Matrix ──
    with cross_tabs[1]:
        st.subheader("FX Correlation Matrix")
        st.caption("Rolling correlation of FX forward returns. "
                   "Under construction — will be driven by real returns data.")

        lookback = st.slider("Correlation Lookback (days)", 60, 500, 252,
                             key="cross_corr_lb")
        st.info(f"Will compute {lookback}-day rolling correlations when "
                f"FX spot return data is available from daily_prices.")

    # ── Tab 3: Funding Stress ──
    with cross_tabs[2]:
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

