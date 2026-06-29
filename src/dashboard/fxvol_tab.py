# -*- coding: utf-8 -*-
"""
FX Volatility Tab for Pikachu Dashboard.
"""

import streamlit as st
import pandas as pd
import plotly.graph_objects as go

from src.dashboard.utils import apply_plotly_theme

from src.dashboard.fxvol_helpers import (
    format_dataframe,
    render_panel,
    styled_metric_row,
)

@st.cache_data(ttl=3600)
def cached_fetch_implied_vol(pairs, tenors, lookback):
    from src.risk.vol_analyzer import get_vol_analyzer
    return get_vol_analyzer().fetch_implied_vol(pairs, tenors, lookback)

@st.cache_data(ttl=3600)
def cached_fetch_realized_vol(pairs, tenors, lookback):
    from src.risk.vol_analyzer import get_vol_analyzer
    return get_vol_analyzer().fetch_realized_vol(pairs, tenors, lookback)

def _build_mon_dataframe(imp_df, hist_df, sel_pairs, mon_tenor) -> pd.DataFrame:
    """Build the per-pair Z-score DataFrame for the Vol Monitor table."""
    import numpy as np
    rows = []
    for pair in sel_pairs:
        if pair not in imp_df.columns or pair not in hist_df.columns:
            continue
        iv = imp_df[pair].dropna()
        hv = hist_df[pair].dropna()
        if iv.empty or hv.empty:
            continue
        diff = (iv - hv).dropna()
        if diff.empty:
            continue
        latest_iv = iv.iloc[-1]
        latest_hv = hv.iloc[-1]
        latest_diff = diff.iloc[-1]
        ma70 = diff.rolling(70).mean().iloc[-1] if len(diff) >= 70 else np.nan
        sd70 = diff.rolling(70).std().iloc[-1] if len(diff) >= 70 else np.nan
        ma252 = diff.rolling(252).mean().iloc[-1] if len(diff) >= 252 else np.nan
        sd252 = diff.rolling(252).std().iloc[-1] if len(diff) >= 252 else np.nan
        z70 = (latest_diff - ma70) / sd70 if sd70 and sd70 > 0 else np.nan
        z252 = (latest_diff - ma252) / sd252 if sd252 and sd252 > 0 else np.nan

        def _r(v, d=2):
            return round(v, d) if not np.isnan(v) else None

        rows.append({
            "Pair": pair,
            f"Implied V{mon_tenor}M": _r(latest_iv),
            f"Hist V{mon_tenor}M": _r(latest_hv),
            "Diff (IV-HV)": _r(latest_diff),
            "70d Mean": _r(ma70),
            "70d SD": _r(sd70),
            "70d Z-score": _r(z70),
            "252d Mean": _r(ma252),
            "252d SD": _r(sd252),
            "252d Z-score": _r(z252),
        })
    return pd.DataFrame(rows)


def _plot_iv_hv_chart(imp_s, hist_s, pair_chart, mon_tenor):
    """Plot IV (current and lagged), HV, and diff for one pair."""
    try:
        iv_s = imp_s[mon_tenor][pair_chart]
        hv_s = hist_s[mon_tenor][pair_chart]
        shift_days = int(mon_tenor * 21)
        iv_shifted = iv_s.shift(shift_days)
        diff_shifted = iv_shifted - hv_s
        fig2 = go.Figure()
        fig2.add_trace(go.Scatter(x=iv_s.index, y=iv_s, mode="lines",
                                  name=f"Implied V{mon_tenor}M"))
        fig2.add_trace(go.Scatter(x=iv_s.index, y=iv_shifted, mode="lines",
                                  name=f"Implied V{mon_tenor}M (lag {shift_days}d)",
                                  line=dict(dash="dash")))
        fig2.add_trace(go.Scatter(x=hv_s.index, y=hv_s, mode="lines",
                                  name=f"Hist V{mon_tenor}M"))
        fig2.add_trace(go.Scatter(x=iv_s.index, y=diff_shifted, mode="lines",
                                  name="Diff (lag IV - HV)", line=dict(dash="dot")))
        fig2.update_layout(
            template="plotly_dark",
            title=f"{pair_chart} — {mon_tenor}M Implied vs Hist Vol",
            height=400,
        )
        st.plotly_chart(fig2, width="stretch")
    except Exception as e:
        st.error(f"Chart error: {e}")



def render_fxvol_tab():
    """📊 FX Volatility — Vol Monitor, Curve Structure, Vol-Carry, Correlation."""
    from src.risk.vol_analyzer import VolAnalyzer, get_vol_analyzer, get_available_fx_universes, load_fx_pairs_from_universes
    from src.dashboard.widgets.regime_badge import render_regime_badge
    render_regime_badge()

    st.markdown("### 📊 FX Volatility Suite")
    st.markdown("*Implied & Historical Vol, Forward Curve Structure, Vol-Carry, and Correlation Analysis*")
    st.markdown("---")

    # ── Universe & pair selection (shared across sub-tabs) ──
    all_unis = get_available_fx_universes()
    if not all_unis:
        all_unis = ["G10 FX"]
        
    analyzer = get_vol_analyzer()

    with st.expander("⚙️ Global FX Controls", expanded=True):
        col_uni, col_pair, col_lb = st.columns([1, 2, 1])
        with col_uni:
            sel_unis = st.multiselect("Universes", all_unis, default=[all_unis[0]], key="fxvol_unis")
        with col_pair:
            pairs = load_fx_pairs_from_universes(sel_unis) if sel_unis else []
            sel_pairs = st.multiselect("FX Pairs", pairs, default=pairs[:6] if len(pairs) > 6 else pairs, key="fxvol_pairs")
        with col_lb:
            lookback = st.slider("Lookback (days)", 60, 730, 370, key="fxvol_lb")

    if not sel_pairs:
        st.info("Select at least one FX pair to begin.")
        return

    vol_tabs = st.tabs([
        "📈 Vol Monitor", 
        "📊 Curve Structure", 
        "💹 Vol-Carry", 
        "🔗 Correlation", 
        "🍦 Options Scanners", 
        "🌍 Macro Carry Model",
        "🌪️ Vol Cone", 
        "💧 Microstructure",
        "🎯 Crowded Trade"
    ])

    # ── Tab 1: Vol Monitor (sectioned layout) ──
    with vol_tabs[0]:
        mon_tenor = st.selectbox(
            "Tenor", [1, 2, 3, 6, 9, 12, 18, 24], index=0,
            format_func=lambda x: f"{x}M", key="fxvol_mon_tenor",
        )

        def _mon_compute():
            imp = cached_fetch_implied_vol(sel_pairs, [mon_tenor], lookback)
            hist = cached_fetch_realized_vol(sel_pairs, [mon_tenor], lookback)
            imp_df = imp.get(mon_tenor, pd.DataFrame())
            hist_df = hist.get(mon_tenor, pd.DataFrame())
            if imp_df.empty or hist_df.empty:
                return None, f"No {mon_tenor}M data for selected pairs."
            common_idx = imp_df.index.intersection(hist_df.index)
            imp_df = imp_df.loc[common_idx]
            hist_df = hist_df.loc[common_idx]
            df = _build_mon_dataframe(imp_df, hist_df, sel_pairs, mon_tenor)
            if df.empty:
                return None, "Insufficient data for monitor table."
            return (df, imp_df, hist_df), None

        def _mon_render(result):
            df, imp_df, hist_df = result
            z_col = "252d Z-score" if "252d Z-score" in df.columns else "70d Z-score"
            extreme = (
                df.dropna(subset=[z_col]).sort_values(z_col, key=lambda s: s.abs(),
                                                     ascending=False).iloc[0]
                if z_col in df.columns else None
            )
            tiles = [
                (f"Most Extreme: {extreme['Pair']}",
                 f"Z={extreme[z_col]:+.2f}",
                 f"IV-HV={extreme['Diff (IV-HV)']:+.2f}",
                 None) if extreme is not None else ("Most Extreme", "—", None, None),
                ("Mean IV", f"{df[f'Implied V{mon_tenor}M'].mean():.2f}", None, None),
                ("Mean HV", f"{df[f'Hist V{mon_tenor}M'].mean():.2f}", None, None),
                ("Pairs |Z|>2",
                 f"{(df[z_col].abs() > 2).sum()}", None, None),
            ]
            styled_metric_row(tiles, columns=4)

            data_col, chart_col = st.columns([1.2, 1])
            with data_col:
                specs = {
                    "Pair":               {"type": "text"},
                    f"Implied V{mon_tenor}M": {"type": "number", "format": "%.2f"},
                    f"Hist V{mon_tenor}M":    {"type": "number", "format": "%.2f"},
                    "Diff (IV-HV)":       {"type": "number", "format": "%+.2f"},
                    "70d Z-score":        {"type": "progress", "min": -3, "max": 3,
                                           "format": "%+.2f"},
                    "252d Z-score":       {"type": "progress", "min": -3, "max": 3,
                                           "format": "%+.2f"},
                }
                st.dataframe(
                    format_dataframe(df, specs),
                    hide_index=True, width="stretch",
                )
            with chart_col:
                if z_col in df.columns:
                    valid = df.dropna(subset=[z_col])
                    if not valid.empty:
                        fig = go.Figure(data=[go.Bar(
                            x=valid["Pair"], y=valid[z_col],
                            marker_color=[
                                "#ff1744" if v < -2 else "#00c853" if v > 2
                                else "#78909c"
                                for v in valid[z_col]
                            ],
                        )])
                        fig.update_layout(
                            template="plotly_dark",
                            title=f"{mon_tenor}M Z-Score by Pair",
                            yaxis_title="Z-Score", height=350,
                            margin=dict(l=0, r=0, t=30, b=0),
                        )
                        fig.add_hline(y=2, line_dash="dot", line_color="red")
                        fig.add_hline(y=-2, line_dash="dot", line_color="red")
                        st.plotly_chart(fig, width="stretch")

            st.markdown("---")
            pair_chart = st.selectbox("Chart pair", sel_pairs, key="fxvol_mon_pair")
            _plot_iv_hv_chart({mon_tenor: imp_df}, {mon_tenor: hist_df},
                              pair_chart, mon_tenor)

        render_panel("Vol Monitor", _mon_compute, _mon_render, panel_key="vol_mon")

    # ── Tab 2: Curve Structure ──
    with vol_tabs[1]:
        st.subheader("Forward Vol Curve Structure")
        st.caption("Implied vol curve across tenors with FVA forward vols and steepness Z-scores")

        # FIX: Expand the tenor dropdown to include 1M, 2M, 3M, 6M, 9M, 12M, 18M, 24M
        tenors_sel = st.multiselect("Tenors (months)", [1, 2, 3, 6, 9, 12, 18, 24],
                                    default=[1, 3, 6, 12], key="fxvol_tenors")

        if st.button("🔄 Build Curve", key="fxvol_curve_refresh"):
            st.rerun()

        with st.spinner("Building vol curves..."):
            df_curve = analyzer.compute_curve_structure(sel_pairs, tenors_sel, lookback=lookback)

        if df_curve.empty:
            st.warning("No curve data available.")
        else:
            st.dataframe(df_curve, width='stretch', hide_index=True)

            pair_curve = st.selectbox("Chart pair", sel_pairs, key="fxvol_curve_pair")
            with st.spinner("Fetching curve data..."):
                curve_df = analyzer.get_vol_curve_data(pair_curve, tenors_sel, lookback)
            if not curve_df.empty:
                fig3 = go.Figure()
                fig3.add_trace(go.Scatter(x=curve_df["Tenor"], y=curve_df["Implied Vol"],
                                          mode="lines+markers", name="Implied Vol",
                                          line=dict(color="#00d2ff", width=3)))
                fig3.add_trace(go.Scatter(x=curve_df["Tenor"], y=curve_df["Hist Vol"],
                                          mode="lines+markers", name="Hist Vol",
                                          line=dict(color="#ff9f1c", width=2, dash="dash")))
                apply_plotly_theme(fig3)
                fig3.update_layout(title=f"{pair_curve} Vol Curve", height=400,
                                  xaxis_title="Tenor", yaxis_title="Volatility")
                st.plotly_chart(fig3, width='stretch')

    # ── Tab 3: Vol-Carry (sectioned layout) ──
    with vol_tabs[2]:
        carry_tenor = st.selectbox(
            "Tenor", [1, 2, 3, 6, 9], index=2, key="fxvol_carry_tenor",
        )

        def _carry_compute():
            df = analyzer.compute_vol_carry(sel_pairs, tenor=carry_tenor,
                                            lookback=lookback)
            if df.empty:
                return None, "No carry data for selected pairs/tenor."
            return df, None

        def _carry_render(df):
            carry_cols = ["Pair", "Static Carry (bps)", "Vol-Carry Ratio",
                          "Z-Score Static Carry", "Z-Score Vol-Carry"]
            display_carry = [c for c in carry_cols if c in df.columns]

            if "Static Carry (bps)" in df.columns:
                idx_max = df["Static Carry (bps)"].idxmax()
                idx_min = df["Static Carry (bps)"].idxmin()
                tiles = [
                    ("Highest Carry",
                     f"{df.loc[idx_max, 'Static Carry (bps)']:+.1f} bps",
                     df.loc[idx_max, "Pair"], None),
                    ("Lowest Carry",
                     f"{df.loc[idx_min, 'Static Carry (bps)']:+.1f} bps",
                     df.loc[idx_min, "Pair"], None),
                    ("Mean Vol-Carry",
                     f"{df['Vol-Carry Ratio'].mean():.2f}", None, None),
                    ("Pairs |Z|>1.5",
                     f"{(df['Z-Score Static Carry'].abs() > 1.5).sum()}", None, None),
                ]
                styled_metric_row(tiles, columns=4)

            st.dataframe(
                format_dataframe(df, {
                    "Pair":                    {"type": "text"},
                    "Static Carry (bps)":      {"type": "number", "format": "%+.1f"},
                    "Vol-Carry Ratio":         {"type": "number", "format": "%.2f"},
                    "Z-Score Static Carry":    {"type": "progress", "min": -3, "max": 3,
                                                 "format": "%+.2f"},
                    "Z-Score Vol-Carry":       {"type": "progress", "min": -3, "max": 3,
                                                 "format": "%+.2f"},
                }),
                hide_index=True, width="stretch",
            )

            if ("Static Carry (bps)" in df.columns
                    and "Vol-Carry Ratio" in df.columns):
                sc = df["Static Carry (bps)"].dropna()
                vcr = df["Vol-Carry Ratio"].dropna()
                if not sc.empty and not vcr.empty and len(sc) == len(vcr):
                    fig4 = go.Figure(data=[go.Scatter(
                        x=sc, y=vcr, mode="markers+text",
                        text=df.loc[sc.index, "Pair"]
                             if "Pair" in df.columns else None,
                        textposition="top center",
                        marker=dict(
                            size=10, color=sc, colorscale="RdYlGn",
                            showscale=True, colorbar=dict(title="Carry (bps)")
                        ),
                    )])
                    fig4.update_layout(
                        template="plotly_dark",
                        title=f"Vol-Carry Scatter ({carry_tenor}m)",
                        xaxis_title="Static Carry (bps)",
                        yaxis_title="Vol-Carry Ratio", height=450,
                    )
                    fig4.add_hline(y=0, line_dash="dot", line_color="gray")
                    fig4.add_vline(x=0, line_dash="dot", line_color="gray")
                    st.plotly_chart(fig4, width="stretch")

        render_panel("Vol-Carry", _carry_compute, _carry_render, panel_key="vol_carry")

        # ── Vol-Carry Correlation Heatmap ──
        st.markdown("---")
        st.subheader("Vol-Carry Correlation")
        st.caption("Rolling 63d correlation between vol changes and carry changes. "
                   "Positive correlation = carry trade blowup risk (vol and carry rise together). "
                   "Negative correlation = opportunity to add risk.")

        if st.button("🔄 Compute Vol-Carry Correlation", key="fxvol_vc_corr_refresh"):
            st.rerun()

        try:
            from src.risk.vol_carry_analyzer import VolCarryAnalyzer
        except ImportError:
            st.warning("Vol-Carry Analyzer module not available.")
            return

        vc_analyzer = VolCarryAnalyzer()
        vc_analyzer.refresh()
        vc_summary = vc_analyzer.get_summary()

        if not vc_summary.empty:
            # Color-code the correlation signal
            def _corr_color(signal):
                if signal == "Positive": return "#ff1744"
                if signal == "Negative": return "#00c853"
                return "#78909c"

            vc_summary["color"] = vc_summary["vol_carry_corr_signal"].map(_corr_color)

            # Bar chart of vol-carry correlations
            fig_vc = go.Figure()
            fig_vc.add_trace(go.Bar(
                x=vc_summary["pair"],
                y=vc_summary["vol_carry_corr"],
                marker_color=vc_summary["color"],
                text=vc_summary["vol_carry_corr"].round(3),
                textposition="outside",
            ))
            fig_vc.update_layout(
                title="Vol-Carry Correlation by Pair",
                height=300,
                template="plotly_dark",
                yaxis_title="Correlation (vol chg vs carry chg)",
                xaxis_tickangle=-45,
                margin=dict(l=40, r=20, t=30, b=60),
            )
            fig_vc.add_hline(y=0.3, line_dash="dot", line_color="#ff1744",
                             annotation_text="Blowup Risk")
            fig_vc.add_hline(y=-0.3, line_dash="dot", line_color="#00c853",
                             annotation_text="Add Risk")
            st.plotly_chart(fig_vc, width='stretch')

            # Data table
            st.dataframe(
                vc_summary[["pair", "latest_carry_zscore", "latest_vol",
                            "vol_carry_corr", "vol_carry_corr_signal"]].round(3),
                column_config={
                    "pair": "Pair",
                    "latest_carry_zscore": "Carry Z",
                    "latest_vol": "21d RV",
                    "vol_carry_corr": "Vol-Carry Corr",
                    "vol_carry_corr_signal": "Signal",
                },
                width='stretch',
                hide_index=True,
            )
        else:
            st.info("No vol-carry correlation data available.")

    # ── Tab 4: Correlation (sectioned layout, 4 modes) ──
    with vol_tabs[3]:
        from src.dashboard.fxvol_correlation import (
            compute_corr_matrix,
            _rv_series, _iv_series, _fwdvol_series, _cross_uni_series,
        )
        from src.risk.vol_analyzer import (
            get_available_fx_universes, load_fx_pairs_from_universes,
        )

        mode = st.segmented_control(
            "Correlation Mode",
            options=["Realized Vol", "Implied Vol", "Forward Vol", "Cross-Universe"],
            default="Realized Vol",
            key="fxvol_corr_mode",
        )

        # Cross-Universe second-universe picker
        pairs_b = []
        if mode == "Cross-Universe":
            other_unis = [u for u in get_available_fx_universes() if u not in sel_unis]
            with st.popover("⚙️ Cross-Universe Settings"):
                other_uni = st.selectbox(
                    "Second universe", other_unis, key="fxvol_corr_uni2",
                )
                pairs_b = (load_fx_pairs_from_universes([other_uni])
                           if other_uni else [])

        # Mode-specific lookback / tenor controls
        corr_lookback = 252
        iv_tenor = 3
        fv_tenors = [1, 3, 6, 12]
        with st.popover("⚙️ Settings"):
            corr_lookback = st.slider(
                "Lookback (days)", 60, 500, 252, key="fxvol_corr_lb",
            )
            if mode == "Implied Vol":
                iv_tenor = st.selectbox(
                    "IV tenor", [1, 2, 3, 6, 9, 12], index=0,
                    format_func=lambda x: f"{x}M", key="fxvol_corr_iv_t",
                )
            elif mode == "Forward Vol":
                fv_tenors = st.multiselect(
                    "Tenors (months)", [1, 2, 3, 6, 9, 12, 18, 24],
                    default=[1, 3, 6, 12], key="fxvol_corr_fv_t",
                )

        def _corr_compute():
            if mode == "Realized Vol":
                series = _rv_series(sel_pairs, corr_lookback)
            elif mode == "Implied Vol":
                series = _iv_series(sel_pairs, iv_tenor, corr_lookback)
            elif mode == "Forward Vol":
                series = _fwdvol_series(sel_pairs, fv_tenors, corr_lookback)
            else:  # Cross-Universe
                series = _cross_uni_series(sel_pairs, pairs_b, corr_lookback)
            if len(series) < 2:
                return None, f"Need at least 2 series for correlation, got {len(series)}."
            
            # compute_fn must return (result_data, error_string)
            return compute_corr_matrix(series, corr_lookback), None

        def _corr_render(result):
            df_corr, corr_pivot = result
            if corr_pivot is not None and not corr_pivot.empty:
                fig5 = go.Figure(data=go.Heatmap(
                    z=corr_pivot.values,
                    x=list(corr_pivot.columns), y=list(corr_pivot.index),
                    colorscale="RdBu_r", zmin=-1, zmax=1,
                    text=corr_pivot.values, texttemplate="%{text:.2f}",
                    textfont={"size": 9},
                ))
                fig5.update_layout(
                    template="plotly_dark", height=450,
                )
                st.plotly_chart(fig5, width="stretch")

            st.markdown("**Pairwise Correlation Details**")
            st.dataframe(
                format_dataframe(df_corr, {
                    "Pair 1":       {"type": "text"},
                    "Pair 2":       {"type": "text"},
                    "Hist Corr":    {"type": "number", "format": "%+.2f"},
                    "Corr 30d":     {"type": "number", "format": "%+.2f"},
                    "Corr 60d":     {"type": "number", "format": "%+.2f"},
                    "Corr 90d":     {"type": "number", "format": "%+.2f"},
                    "90d Z-score":  {"type": "progress", "min": -3, "max": 3,
                                     "format": "%+.2f"},
                }),
                hide_index=True, width="stretch",
            )

            if "90d Z-score" in df_corr.columns:
                valid_z = df_corr.dropna(subset=["90d Z-score"])
                if not valid_z.empty:
                    labels = valid_z.apply(
                        lambda r: f"{r['Pair 1']}/{r['Pair 2']}", axis=1
                    )
                    fig6 = go.Figure(data=[go.Bar(
                        x=labels, y=valid_z["90d Z-score"],
                        marker_color=[
                            "#ff1744" if v < -2 else "#00c853" if v > 2
                            else "#78909c"
                            for v in valid_z["90d Z-score"]
                        ],
                    )])
                    fig6.update_layout(
                        template="plotly_dark",
                        title="Correlation Z-Score (90d rolling vs historical)",
                        yaxis_title="Z-Score", height=350,
                    )
                    fig6.add_hline(y=2, line_dash="dot", line_color="red")
                    fig6.add_hline(y=-2, line_dash="dot", line_color="red")
                    st.plotly_chart(fig6, width="stretch")

        render_panel(f"Correlation — {mode}", _corr_compute, _corr_render,
                     panel_key="correlation")

    # ── Tab 5: Vanilla Scanner ──
    with vol_tabs[4]:
        st.subheader("Options Scanners")
        st.caption("Vanilla, Digital, ERKO, RKO, and DNT pricing via QuantLib Engine.")
        
        if st.button("🔄 Compute Options Matrices", key="fxvol_options_refresh"):
            st.rerun()
            
        with st.spinner("Fetching vol surface, deriving implied yields, and computing prices..."):
            try:
                from src.pricing.options_scanner import get_options_scanner
                scanner = get_options_scanner()
                matrices = scanner.calculate_scanner_metrics(sel_pairs)
            except Exception as e:
                st.error(f"Error computing options: {e}")
                matrices = {}
                
        if not matrices:
            st.warning("Not enough data to calculate options pricing metrics.")
        else:
            def highlight_percentile(s):
                if "%tile" in s.name or "Spot in range" in s.name:
                    return ['background-color: rgba(0, 128, 0, 0.4)' if type(v) in (float, int) and v > 75 else 
                            'background-color: rgba(255, 0, 0, 0.4)' if type(v) in (float, int) and v < 25 else '' for v in s]
                return ['' for _ in s]
            
            # Format dictionaries
            fmt_van = {c: "{:.2f}%" if "Price" in c or "decay" in c or "roll down" in c or "%tile" in c else "{:.4f}" for c in matrices["Vanilla"]["CALL"].columns if c != "CCY" and "Dir" not in c}
            fmt_dnt = {c: "{:.2f}%" if "Price" in c or "OTMS" in c or "%tile" in c or "range" in c else "{:.4f}" for c in matrices["DNT"].columns if c != "Currency"}

            st.markdown("### Vanilla Pricing")
            c_van1, c_van2 = st.tabs(["USD Calls", "USD Puts"])
            with c_van1:
                if not matrices["Vanilla"]["CALL"].empty:
                    st.dataframe(matrices["Vanilla"]["CALL"].style.apply(highlight_percentile).format(fmt_van), use_container_width=True, hide_index=True)
            with c_van2:
                if not matrices["Vanilla"]["PUT"].empty:
                    st.dataframe(matrices["Vanilla"]["PUT"].style.apply(highlight_percentile).format(fmt_van), use_container_width=True, hide_index=True)

            st.markdown("---")
            st.markdown("### Digital Pricing")
            c_dig1, c_dig2 = st.tabs(["USD Calls", "USD Puts"])
            with c_dig1:
                if not matrices["Digital"]["CALL"].empty:
                    st.dataframe(matrices["Digital"]["CALL"].style.apply(highlight_percentile).format(fmt_van), use_container_width=True, hide_index=True)
            with c_dig2:
                if not matrices["Digital"]["PUT"].empty:
                    st.dataframe(matrices["Digital"]["PUT"].style.apply(highlight_percentile).format(fmt_van), use_container_width=True, hide_index=True)

            st.markdown("---")
            st.markdown("### ERKO (European Reverse Knock-Out) Pricing")
            c_erk1, c_erk2 = st.tabs(["USD Calls", "USD Puts"])
            with c_erk1:
                if not matrices["ERKO"]["CALL"].empty:
                    st.dataframe(matrices["ERKO"]["CALL"].style.apply(highlight_percentile).format(fmt_van), use_container_width=True, hide_index=True)
            with c_erk2:
                if not matrices["ERKO"]["PUT"].empty:
                    st.dataframe(matrices["ERKO"]["PUT"].style.apply(highlight_percentile).format(fmt_van), use_container_width=True, hide_index=True)

            st.markdown("---")
            st.markdown("### RKO (American Reverse Knock-Out) Pricing")
            c_rko1, c_rko2 = st.tabs(["USD Calls", "USD Puts"])
            with c_rko1:
                if not matrices["RKO"]["CALL"].empty:
                    st.dataframe(matrices["RKO"]["CALL"].style.apply(highlight_percentile).format(fmt_van), use_container_width=True, hide_index=True)
            with c_rko2:
                if not matrices["RKO"]["PUT"].empty:
                    st.dataframe(matrices["RKO"]["PUT"].style.apply(highlight_percentile).format(fmt_van), use_container_width=True, hide_index=True)

            st.markdown("---")
            st.markdown("### DNT Pricing (Target Premium: 10%)")
            if not matrices["DNT"].empty:
                st.dataframe(matrices["DNT"].style.apply(highlight_percentile).format(fmt_dnt), use_container_width=True, hide_index=True)

    with vol_tabs[5]:
        st.subheader("FX Macro Carry Model")
        st.caption("OLS regression forecasting using macro differentials (Swap, CPI, Growth, Money Velocity/Growth, Debt).")
        
        c1, c2, c3 = st.columns([1, 1, 2])
        with c1:
            use_lags = st.checkbox("Include 1-3 Month Lags", value=True, key="fxvol_macro_lags")
        with c2:
            st.write("") # spacing
            run_macro = st.button("🔄 Run Regression Model", type="primary", width='stretch', key="fxvol_macro_run")
            
        if run_macro:
            with st.spinner("Fetching macro variables and running OLS regression..."):
                try:
                    from src.pricing.fx_carry_model import run_all_regressions, results_to_dataframe
                    results = run_all_regressions(sel_pairs)
                    
                    if results:
                        df_macro = results_to_dataframe(results)
                        
                        st.markdown("#### Regression Forecast Results")
                        st.dataframe(df_macro, width='stretch', hide_index=True)
                        
                        st.markdown("#### Variable Contributions to Forecast (%)")
                        # Prepare data for stacked bar chart
                        contrib_cols = ["Swap Contrib", "CPI Contrib", "RGDP Contrib", 
                                        "M1 Vel Contrib", "M1 Growth Contrib", "Debt Contrib"]
                        
                        fig_macro = go.Figure()
                        colors = ['#4361ee', '#f72585', '#4cc9f0', '#f8961e', '#f9c74f', '#90be6d']
                        
                        for i, col in enumerate(contrib_cols):
                            # Multiply by 100 to show in percent (matching pct_diff)
                            fig_macro.add_trace(go.Bar(
                                name=col.replace(" Contrib", ""),
                                x=df_macro["Pair"],
                                y=df_macro[col] * 100,
                                marker_color=colors[i]
                            ))
                            
                        fig_macro.update_layout(
                            barmode='relative',
                            title="Forecast Decomposition by Macro Factor",
                            yaxis_title="Contribution to Forecast (%)",
                            height=450,
                            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
                        )
                        apply_plotly_theme(fig_macro)
                        st.plotly_chart(fig_macro, width='stretch')
                    else:
                        st.warning("Insufficient data to run regression for selected pairs.")
                except Exception as e:
                    st.error(f"Error running macro model: {e}")
    with vol_tabs[6]:
        st.subheader("Volatility Cone")
        st.caption("Historical percentiles of realized volatility vs. current implied volatility.")

        vc1, vc2 = st.columns([1, 1])
        with vc1:
            cone_pair = st.selectbox("Select Pair", sel_pairs, key="fxvol_cone_pair")
        with vc2:
            cone_lookback = st.slider("Lookback History (Years)", 1, 10, 5, key="fxvol_cone_lb")

        if st.button("🔄 Generate Vol Cone", key="fxvol_cone_refresh", type="primary"):
            with st.spinner(f"Computing historical vol percentiles for {cone_pair}..."):
                try:
                    res = analyzer.compute_vol_cone(cone_pair, cone_lookback)
                    if not res or not res.get("success"):
                        st.warning("Insufficient data to generate volatility cone.")
                    else:
                        df_cone = res["df_cone"]
                        
                        # Plotly Chart
                        fig_cone = go.Figure()
                        
                        # 1. Plot the Shaded Percentile Bands (Max to Min, 75th to 25th)
                        # We use 'toself' fill for bands. Must trace upper bound, then lower bound backwards.
                        x_vals = df_cone["Tenor"].tolist()
                        x_rev = x_vals[::-1]
                        
                        # Max-Min Band (Lightest)
                        y_max = df_cone["Max"].tolist()
                        y_min = df_cone["Min"].tolist()[::-1]
                        fig_cone.add_trace(go.Scatter(
                            x=x_vals + x_rev,
                            y=y_max + y_min,
                            fill='toself',
                            fillcolor='rgba(163, 175, 191, 0.1)', # Muted grey
                            line=dict(color='rgba(255,255,255,0)'),
                            hoverinfo="skip",
                            name='Max - Min Range'
                        ))
                        
                        # 75th-25th Band (Darker)
                        y_75 = df_cone["75th"].tolist()
                        y_25 = df_cone["25th"].tolist()[::-1]
                        fig_cone.add_trace(go.Scatter(
                            x=x_vals + x_rev,
                            y=y_75 + y_25,
                            fill='toself',
                            fillcolor='rgba(91, 122, 255, 0.2)', # Accent blue
                            line=dict(color='rgba(255,255,255,0)'),
                            hoverinfo="skip",
                            name='25th - 75th Percentile'
                        ))
                        
                        # 2. Plot Median (Dashed line)
                        fig_cone.add_trace(go.Scatter(
                            x=x_vals, y=df_cone["Median"],
                            mode='lines+markers',
                            line=dict(color='#a3afbf', width=2, dash='dash'),
                            name='Historical Median'
                        ))
                        
                        # 3. Plot Current Realized (Solid Orange)
                        fig_cone.add_trace(go.Scatter(
                            x=x_vals, y=df_cone["Current Realized"],
                            mode='lines+markers',
                            line=dict(color='#ffbe0b', width=3),
                            marker=dict(size=8),
                            name='Current Realized Vol'
                        ))
                        
                        # 4. Plot Current Implied (Solid Cyan)
                        if "Current Implied" in df_cone.columns and not df_cone["Current Implied"].isna().all():
                            fig_cone.add_trace(go.Scatter(
                                x=x_vals, y=df_cone["Current Implied"],
                                mode='lines+markers',
                                line=dict(color='#00e5ff', width=3),
                                marker=dict(size=8, symbol='diamond'),
                                name='Current Implied Vol'
                            ))
                            
                        apply_plotly_theme(fig_cone)
                        fig_cone.update_layout(
                            title=f"{cone_pair} Volatility Cone ({cone_lookback}Y History)",
                            xaxis_title="Tenor",
                            yaxis_title="Volatility (%)",
                            height=500,
                            hovermode="x unified",
                            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
                        )
                        st.plotly_chart(fig_cone, width='stretch')
                        
                        # Data Table
                        st.markdown(f"**Data Table: {cone_pair}**")
                        display_df = df_cone.copy()
                        for c in display_df.columns:
                            if c not in ["Tenor", "Days"]:
                                display_df[c] = display_df[c].apply(lambda x: f"{x:.2f}%" if pd.notnull(x) else "-")
                        st.dataframe(display_df.drop(columns=["Days"]), width='stretch', hide_index=True)
                        
                except Exception as e:
                    st.error(f"Error generating Vol Cone: {e}")
    # ── Tab 8: Liquidity & Microstructure ──
    with vol_tabs[7]:
        st.subheader("💧 Intraday Liquidity & Microstructure")
        st.caption("Time-of-Day (TOD) volume distribution and VWAP levels using minute-level tick data.")

        lm1, lm2 = st.columns([1, 1])
        with lm1:
            micro_pair = st.selectbox("Select Pair", sel_pairs, key="fxvol_micro_pair")
        with lm2:
            micro_days = st.slider("Lookback Days", 5, 60, 30, key="fxvol_micro_lb")

        if st.button("🔄 Analyze Microstructure", key="fxvol_micro_refresh", type="primary"):
            with st.spinner(f"Fetching minute-level data for {micro_pair}..."):
                try:
                    import src.core.api_bloomberg as bw
                    from src.data.s_data_analysis import s_data_analysis as sda
                    import datetime as _dt
                    import numpy as np

                    # Convert to Bloomberg Spot Ticker securely
                    clean_pair = micro_pair.replace(" Curncy", "").strip()
                    
                    if clean_pair in ["XAUUSD", "XAGUSD", "XAU", "XAG"]:
                        spot_ticker = f"{clean_pair[:3]} Curncy"
                    elif clean_pair.startswith("USD") and len(clean_pair) >= 6:
                        spot_ticker = f"{clean_pair[3:]} Curncy"
                    elif clean_pair.endswith("USD") and len(clean_pair) >= 6:
                        spot_ticker = f"{clean_pair[:-3]} Curncy"
                    else:
                        spot_ticker = f"{clean_pair} Curncy"

                    # 1. Fetch minute data via Bloomberg (proxy for volume via tick density)
                    end_dt = _dt.datetime.now()
                    start_dt = end_dt - _dt.timedelta(days=micro_days)
                    
                    df_min = bw.bdbars(spot_ticker, start_dt, end_dt, barsize=60) # 1-hour bars for faster TOD

                    if df_min is None or df_min.empty:
                        st.warning("Could not retrieve intraday tick data from Bloomberg.")
                    else:
                        df_min.index.name = 'datetime'
                        # Standardize columns to match expectations
                        df_min = df_min.rename(columns={'close': 'close_price'})
                        
                        # In FX, actual 'volume' is often 0. We want tick density ('numEvents')
                        if 'numEvents' in df_min.columns:
                            df_min['volume'] = df_min['numEvents']
                        elif 'volume' not in df_min.columns:
                            df_min['volume'] = 1
                            
                        # If volume is somehow 0, fill with 1 to avoid DivZero in VWAP
                        df_min['volume'] = df_min['volume'].replace(0, 1)

                        # 2. Time of Day (TOD) Profile
                        st.markdown("#### Time-of-Day (TOD) Activity Profile")
                        st.write("Identifies when the most liquidity/volatility occurs during the 24-hour global trading cycle (Local Time).")
                        
                        df_min['date'] = df_min.index.date
                        df_min['time'] = df_min.index.time
                        
                        # Filter out weekends (Saturday=5, Sunday=6) to avoid empty volume skewing the TOD profile
                        df_weekdays = df_min[df_min.index.dayofweek < 5]
                        
                        tod_profile = df_weekdays.groupby('time')['volume'].mean()
                        
                        fig_tod = go.Figure()
                        fig_tod.add_trace(go.Bar(
                            x=[t.strftime("%H:%M") for t in tod_profile.index],
                            y=tod_profile.values,
                            marker_color='#5b7aff',
                            name="Avg Tick Volume"
                        ))
                        apply_plotly_theme(fig_tod)
                        fig_tod.update_layout(
                            height=350,
                            xaxis_title="Time of Day (Local)",
                            yaxis_title="Average Activity",
                            margin=dict(l=0, r=0, t=30, b=0)
                        )
                        st.plotly_chart(fig_tod, width='stretch')

                        # 3. Key Volume Nodes (VWAP Levels)
                        st.markdown("#### Key Volume Nodes & VWAP")
                        st.write("Anchored VWAP levels to identify critical intraday support and resistance.")
                        
                        # Calculate VWAPs
                        try:
                            # 24-hour VWAP
                            cur_t = df_weekdays.index[-1]
                            old_t_24 = cur_t - pd.Timedelta('24 hours')
                            df_24h = df_weekdays[df_weekdays.index >= old_t_24]
                            vwap_24 = float(np.dot(df_24h['close_price'], df_24h['volume']) / np.sum(df_24h['volume']))

                            # 1-Week VWAP
                            old_t_1w = cur_t - pd.Timedelta('7 days')
                            df_1w = df_weekdays[df_weekdays.index >= old_t_1w]
                            vwap_1w = float(np.dot(df_1w['close_price'], df_1w['volume']) / np.sum(df_1w['volume']))
                            
                            # Latest Spot
                            current_spot = float(df_weekdays['close_price'].iloc[-1])

                            vm1, vm2, vm3 = st.columns(3)
                            vm1.metric("Current Spot", f"{current_spot:.4f}")
                            vm2.metric("24-Hour VWAP", f"{vwap_24:.4f}", f"{(current_spot/vwap_24 - 1)*100:.2f}%")
                            vm3.metric("1-Week VWAP", f"{vwap_1w:.4f}", f"{(current_spot/vwap_1w - 1)*100:.2f}%")

                            # Plot price vs VWAP (Use rangebreaks to hide weekends on the X-axis)
                            fig_px = go.Figure()
                            fig_px.add_trace(go.Scatter(x=df_1w.index, y=df_1w['close_price'], mode='lines', name='Price', line=dict(color='#a3afbf')))
                            fig_px.add_hline(y=vwap_24, line_dash="dash", line_color="#00e5ff", annotation_text="24h VWAP")
                            fig_px.add_hline(y=vwap_1w, line_dash="dash", line_color="#ffbe0b", annotation_text="1W VWAP")
                            apply_plotly_theme(fig_px)
                            
                            fig_px.update_xaxes(
                                rangebreaks=[
                                    dict(bounds=["sat", "mon"]) # Hide weekends
                                ]
                            )
                            
                            fig_px.update_layout(height=400, yaxis_title="Price", title="Price vs Key Volume Levels (Last 7 Days)")
                            st.plotly_chart(fig_px, width='stretch')
                            
                        except Exception as v_err:
                            st.error(f"Error calculating VWAP: {v_err}")

                        # 4. Volume Profile / Market Profile (Volume at Price)
                        st.markdown("#### Volume Profile (Volume at Price)")
                        st.write("Aggregates total trading activity at specific price levels over the lookback period to identify liquidity clusters.")
                        
                        try:
                            # Create price bins for the volume profile
                            df_vp = df_weekdays.copy()
                            
                            # Determine bin size (e.g., 50 bins across the min-max range)
                            min_px = df_vp['close_price'].min()
                            max_px = df_vp['close_price'].max()
                            
                            # Use pd.cut to group prices into bins
                            df_vp['price_bin'] = pd.cut(df_vp['close_price'], bins=50)
                            
                            # Group by the bins and sum the volume
                            vol_profile = df_vp.groupby('price_bin')['volume'].sum().reset_index()
                            
                            # Extract the mid-point of each bin for the Y-axis labels
                            vol_profile['bin_mid'] = vol_profile['price_bin'].apply(lambda x: x.mid).astype(float)
                            
                            # Point of Control (POC) - The price level with the highest volume
                            poc_idx = vol_profile['volume'].idxmax()
                            poc_price = vol_profile.loc[poc_idx, 'bin_mid']
                            
                            # Horizontal Bar Chart for Volume Profile
                            fig_vp = go.Figure()
                            
                            fig_vp.add_trace(go.Bar(
                                y=vol_profile['bin_mid'],
                                x=vol_profile['volume'],
                                orientation='h',
                                marker_color='rgba(91, 122, 255, 0.6)',
                                hoverinfo='x+y',
                                name="Volume"
                            ))
                            
                            # Highlight the Point of Control (POC)
                            fig_vp.add_hline(y=poc_price, line_dash="solid", line_color="#ff1744", annotation_text="POC (Highest Vol)")
                            
                            apply_plotly_theme(fig_vp)
                            fig_vp.update_layout(
                                height=400,
                                title=f"Volume Profile (Last {micro_days} Days)",
                                xaxis_title="Aggregated Tick Volume",
                                yaxis_title="Price Level",
                                margin=dict(l=0, r=0, t=30, b=0),
                                yaxis=dict(tickformat=".4f")
                            )
                            st.plotly_chart(fig_vp, width='stretch')
                            
                        except Exception as vp_err:
                            st.error(f"Error calculating Volume Profile: {vp_err}")

                except Exception as e:
                    st.error(f"Error analyzing microstructure: {e}")

    # ── Tab 9: Crowded Trade Monitor ──
    with vol_tabs[8]:
        st.subheader("Crowded Trade Detection & Positioning Proxy")
        st.caption("Flags potential crowded trades using carry/fwd/basis z-scores from fx_carry_analysis. "
                   "Red/orange = stretched positioning, vulnerable to mean reversion.")

        try:
            from src.risk.crowded_trade_monitor import (
                get_crowded_trade_dataframe,
                compute_crowding_scores,
            )
        except ImportError:
            st.warning("Crowded Trade Monitor module not available.")
            return

        if st.button("🔄 Refresh Crowding Signals", key="fxvol_crowded_refresh", type="primary"):
            with st.spinner("Computing crowding scores..."):
                df = get_crowded_trade_dataframe()
                if not df.empty:
                    st.session_state["crowded_df"] = df
                    st.success(f"Loaded {len(df)} pairs")
                else:
                    st.warning("No crowding data available.")

        df = st.session_state.get("crowded_df", pd.DataFrame())
        if df.empty:
            # Initial load
            df = get_crowded_trade_dataframe()
            if not df.empty:
                st.session_state["crowded_df"] = df

        if not df.empty:
            # Color-coding
            def _crowd_color(val):
                if val >= 70: return 'background: #ff1744; color: white'
                if val >= 40: return 'background: #ffa000; color: white'
                if val >= 20: return 'background: #fff3e0'
                return ''

            styled = df.style.applymap(
                _crowd_color, subset=['Crowding Score']
            ).applymap(
                lambda v: 'background: #ff1744; color: white' if v in ('Extreme Long', 'Extreme Short') else (
                    'background: #ffa000' if v == 'Moderate Crowding' else ''
                ), subset=['Label']
            )
            st.dataframe(styled, width='stretch', hide_index=True)

            # Bar chart of crowding scores
            fig = go.Figure()
            colors = ['#ff1744' if s >= 70 else '#ffa000' if s >= 40 else '#78909c'
                      for s in df['Crowding Score']]
            fig.add_trace(go.Bar(
                x=df['Pair'], y=df['Crowding Score'],
                marker_color=colors,
                text=df['Crowding Score'].round(1).astype(str),
                textposition='outside',
            ))
            fig.update_layout(
                title='FX Crowding Scores by Pair', height=350,
                yaxis_title='Crowding Score (0-100)', xaxis_title='',
                template='plotly_white',
            )
            fig.add_hline(y=70, line_dash='dot', line_color='red',
                          annotation_text='Extreme')
            fig.add_hline(y=40, line_dash='dot', line_color='orange',
                          annotation_text='Moderate')
            st.plotly_chart(fig, width='stretch')

            # Show detailed signals
            with st.expander("Detailed Signal Breakdown"):
                scores = compute_crowding_scores()
                for s in scores:
                    if s.signals:
                        st.markdown(f"**{s.pair}** — Score: {s.composite_score} — Label: *{s.label}*")
                        for sig in s.signals:
                            st.markdown(f"- {sig.signal_type}: {sig.value:.3f} "
                                       f"(threshold={sig.threshold}) → {sig.direction}")
        else:
            st.info("No crowding signals detected. All pairs are within normal ranges.")
