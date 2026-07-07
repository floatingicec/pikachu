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

G10_CURRENCIES = {"USD", "EUR", "JPY", "GBP", "AUD", "NZD", "CAD", "CHF", "NOK", "SEK"}
ASIA_FX_CURRENCIES = {"JPY", "CNH", "CNY", "HKD", "SGD", "KRW", "TWD", "INR", "IDR", "MYR", "THB", "PHP"}

import math
import numpy as np

def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))

def garman_kohlhagen_price(spot: float, strike: float, vol: float, r_dom: float, r_for: float, t: float, option_type: str) -> float:
    """
    Calculate the Garman-Kohlhagen option price for foreign exchange options.
    spot: current spot rate
    strike: option strike
    vol: volatility (e.g. 0.12 for 12%)
    r_dom: domestic risk-free interest rate (e.g. 0.05 for 5%)
    r_for: foreign risk-free interest rate (e.g. 0.03 for 3%)
    t: time to maturity in years (e.g. 0.25 for 3 months)
    option_type: 'call', 'put', 'digital_call', 'digital_put'
    """
    if t <= 0:
        if option_type == 'call':
            return max(spot - strike, 0.0)
        elif option_type == 'put':
            return max(strike - spot, 0.0)
        elif option_type == 'digital_call':
            return 100.0 if spot >= strike else 0.0
        elif option_type == 'digital_put':
            return 100.0 if spot <= strike else 0.0

    d1 = (math.log(spot / strike) + (r_dom - r_for + 0.5 * vol**2) * t) / (vol * math.sqrt(t))
    d2 = d1 - vol * math.sqrt(t)

    if option_type == 'call':
        price = spot * math.exp(-r_for * t) * norm_cdf(d1) - strike * math.exp(-r_dom * t) * norm_cdf(d2)
    elif option_type == 'put':
        price = strike * math.exp(-r_dom * t) * norm_cdf(-d2) - spot * math.exp(-r_for * t) * norm_cdf(-d1)
    elif option_type == 'digital_call':
        price = 100.0 * math.exp(-r_dom * t) * norm_cdf(d2)
    elif option_type == 'digital_put':
        price = 100.0 * math.exp(-r_dom * t) * norm_cdf(-d2)
    else:
        raise ValueError(f"Unknown option_type: {option_type}")
    return price

def _fxvol_tab_labels() -> list[str]:
    return [
        "Vol Monitor",
        "RV Monitors",
        "Curve Structure",
        "Vol-Carry",
        "Correlation",
        "Options Scanners",
        "Macro Carry Model",
        "Vol Cone",
        "Microstructure",
    ]

def _select_extreme_zscore_row(df: pd.DataFrame, z_col: str):
    if z_col not in df.columns:
        return None
    valid = df.dropna(subset=[z_col])
    if valid.empty:
        return None
    return valid.sort_values(z_col, key=lambda s: s.abs(), ascending=False).iloc[0]

def _count_abs_zscore_above(values: pd.Series, threshold: float) -> int:
    numeric = pd.to_numeric(values, errors="coerce")
    return int((numeric.abs() > threshold).sum())

def _pair_currencies(pair: str) -> set[str]:
    clean = str(pair).upper().replace(" ", "").replace("CURNCY", "")
    if len(clean) < 6:
        return {clean}
    return {clean[:3], clean[3:6]}

def _filter_fx_pairs_by_group(pairs, group: str) -> list[str]:
    if group == "All":
        return list(pairs)
    filtered = []
    for pair in pairs:
        currencies = _pair_currencies(pair)
        is_g10 = currencies.issubset(G10_CURRENCIES)
        is_asia = bool(currencies & ASIA_FX_CURRENCIES)
        if group == "G10" and is_g10:
            filtered.append(pair)
        elif group == "EM" and not is_g10:
            filtered.append(pair)
        elif group == "Asia FX" and is_asia:
            filtered.append(pair)
    return filtered

def _select_fx_cross_section_pairs(selected_pairs, all_pairs, group: str) -> list[str]:
    if group == "All":
        return list(selected_pairs)
    source_pairs = list(all_pairs) or list(selected_pairs)
    return _filter_fx_pairs_by_group(source_pairs, group)

def _build_vol_cross_section_dataframe(
    imp_df: pd.DataFrame,
    hist_df: pd.DataFrame,
    pairs,
) -> pd.DataFrame:
    rows = []
    common_idx = imp_df.index.intersection(hist_df.index)
    if common_idx.empty:
        return pd.DataFrame()
    imp_df = imp_df.loc[common_idx]
    hist_df = hist_df.loc[common_idx]

    import numpy as np
    for pair in pairs:
        if pair not in imp_df.columns or pair not in hist_df.columns:
            continue
        aligned = pd.DataFrame({
            "implied": imp_df[pair],
            "realized": hist_df[pair]
        }).dropna()
        if aligned.empty:
            continue
        latest_iv = aligned["implied"].iloc[-1]
        latest_hv = aligned["realized"].iloc[-1]
        ratio = latest_hv / latest_iv if latest_iv > 0 else np.nan
        perf_days = (aligned["realized"] > aligned["implied"]).sum()
        perf_pct = (perf_days / len(aligned)) * 100 if not aligned.empty else 0.0
        
        iv_mean = aligned["implied"].mean()
        iv_std = aligned["implied"].std()
        iv_z = (latest_iv - iv_mean) / iv_std if iv_std and iv_std > 0 else np.nan

        rows.append({
            "Pair": pair,
            "Latest Implied Vol": round(latest_iv, 2),
            "Latest Realized Vol": round(latest_hv, 2),
            "Realized/Implied Ratio": round(ratio, 2) if not np.isnan(ratio) else np.nan,
            "Performing Percent": round(perf_pct, 1),
            "Implied Vol Z-Score": round(iv_z, 2) if not np.isnan(iv_z) else np.nan,
        })
    return pd.DataFrame(rows)

def _summarize_vol_carry_history(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame()
    # Sort by index (date) so the latest is last
    df_sorted = df.sort_index()
    # Drop duplicates keeping the last row per pair
    pair_col = "pair" if "pair" in df_sorted.columns else "Pair"
    summary = df_sorted.drop_duplicates(subset=[pair_col], keep="last").copy()
    
    def get_signal(val):
        if pd.isna(val):
            return "Neutral"
        if val > 0.3:
            return "Positive"
        if val < -0.3:
            return "Negative"
        return "Neutral"
        
    summary["vol_carry_corr_signal"] = summary["vol_carry_corr"].apply(get_signal)
    return summary

def _build_fx_rv_pack(
    fx_engine,
    pairs,
    selected_pair,
    lookback,
    lookback_years,
    grid_starts,
    grid_tenors,
    fva_start,
    fva_window,
    fva_compare,
    smile_tenor,
    skew_tenor,
    payoff_strike,
    payoff_ko,
    payoff_leverage,
) -> dict:
    """Run the full FX RV monitor pack from one user action."""
    return {
        "grid": fx_engine.compute_forward_vol_grid(
            selected_pair,
            start_months=grid_starts,
            tenor_months=grid_tenors,
            lookback=lookback,
        ),
        "fva": fx_engine.compute_fva_history(
            selected_pair,
            start_months=fva_start,
            tenor_months=fva_window,
            comparison_months=fva_compare,
            lookback=lookback,
        ),
        "term": fx_engine.compute_term_structure_cross_section(
            pairs,
            lookback_years=lookback_years,
        ),
        "smile": fx_engine.compute_smile_percentile_heatmap(
            pairs,
            tenor=smile_tenor,
            lookback_years=lookback_years,
        ),
        "butterfly": fx_engine.compute_butterfly_percentiles(
            pairs,
            lookback_years=lookback_years,
        ),
        "skew": fx_engine.compute_skew_dislocation_summary(
            pairs,
            tenor=skew_tenor,
            lookback_years=lookback_years,
        ),
        "payoff": fx_engine.compute_vol_swap_payoff_profile(
            strike_vol=payoff_strike,
            realized_min=5.0,
            realized_max=13.0,
            leverage=payoff_leverage,
            knockout_vol=payoff_ko,
        ),
    }

def style_z_col(val):
    if pd.isna(val): return ""
    alpha = min(abs(val) / 3.0, 1.0) * 0.5
    if val > 0:
        return f"background-color: rgba(0, 200, 83, {alpha:.2f});"
    else:
        return f"background-color: rgba(255, 23, 72, {alpha:.2f});"

def style_spread_col(val):
    if pd.isna(val): return ""
    alpha = min(abs(val) / 5.0, 1.0) * 0.5
    if val > 0:
        return f"background-color: rgba(255, 112, 67, {alpha:.2f});"
    else:
        return f"background-color: rgba(38, 166, 154, {alpha:.2f});"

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
        "📊 RV Monitors", 
        "💹 Vol-Carry", 
        "🔗 Correlation", 
        "🍦 Options Scanners", 
        "🌍 Macro Carry Model",
        "🌪️ Vol Cone", 
        "💧 Microstructure",
        "ð¥ Crowded Trades"
    ])

    # ── Tab 1: Vol Monitor (sectioned layout) ──
    with vol_tabs[0]:
        st.subheader("Volatility Monitor")
        st.caption("Cross-sectional view of implied vs. realized volatility across tenors.")

        # Unified Tenor Control & Color coding Toggle
        t_col1, t_col2 = st.columns([1, 1])
        with t_col1:
            mon_tenor = st.selectbox(
                "Tenor", [1, 2, 3, 6, 9, 12, 18, 24], index=0,
                format_func=lambda x: f"{x}M", key="fxvol_mon_tenor",
            )
        with t_col2:
            color_by = st.radio(
                "Color Table By", ["Z-score", "IV-HV Spread"], 
                horizontal=True, key="fxvol_mon_color_by"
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
            
            # Fetch Implied Vol Regime Heatmap data (10-year percentiles)
            try:
                regime_df = analyzer.compute_implied_vol_percentiles(sel_pairs, lookback_years=10)
            except Exception:
                regime_df = pd.DataFrame()

            # Cross-section scatter data
            cross_df = _build_vol_cross_section_dataframe(imp_df, hist_df, sel_pairs)

            return (df, imp_df, hist_df, regime_df, cross_df), None

        def _mon_render(result):
            import numpy as np
            df, imp_df, hist_df, regime_df, cross_df = result
            df = df.fillna(np.nan)
            z_col = "252d Z-score" if "252d Z-score" in df.columns else "70d Z-score"
            extreme = _select_extreme_zscore_row(df, z_col)
            
            tiles = [
                (f"Most Extreme: {extreme['Pair']}",
                 f"Z={extreme[z_col]:+.2f}",
                 f"IV-HV={extreme['Diff (IV-HV)']:+.2f}",
                 None) if extreme is not None else ("Most Extreme", "—", None, None),
                ("Mean IV", f"{df[f'Implied V{mon_tenor}M'].mean():.2f}%", None, None),
                ("Mean HV", f"{df[f'Hist V{mon_tenor}M'].mean():.2f}%", None, None),
                ("Pairs |Z|>2",
                 f"{_count_abs_zscore_above(df[z_col], 2.0)}", None, None),
            ]
            styled_metric_row(tiles, columns=4)

            # Styled Table & Z-score bar chart side by side
            data_col, chart_col = st.columns([1.2, 1])
            with data_col:
                # Apply styles based on toggle
                styler = df.style
                if color_by == "Z-score" and z_col in df.columns:
                    styler = styler.map(style_z_col, subset=[z_col])
                    if "70d Z-score" in df.columns:
                        styler = styler.map(style_z_col, subset=["70d Z-score"])
                elif color_by == "IV-HV Spread":
                    styler = styler.map(style_spread_col, subset=["Diff (IV-HV)"])
                
                # Render formatted dataframe
                st.dataframe(
                    styler.format({
                        f"Implied V{mon_tenor}M": "{:.2f}%",
                        f"Hist V{mon_tenor}M": "{:.2f}%",
                        "Diff (IV-HV)": "{:+.2f}%",
                        "70d Mean": "{:.2f}%",
                        "70d SD": "{:.2f}%",
                        "70d Z-score": "{:+.2f}",
                        "252d Mean": "{:.2f}%",
                        "252d SD": "{:.2f}%",
                        "252d Z-score": "{:+.2f}",
                    }),
                    hide_index=True, use_container_width=True,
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
                        st.plotly_chart(fig, use_container_width=True)

            # Historical Line Chart for selected pair
            st.markdown("### 📈 Historical Volatility Trend")
            pair_chart = st.selectbox("Select Pair to Plot", sel_pairs, key="fxvol_mon_pair")
            _plot_iv_hv_chart({mon_tenor: imp_df}, {mon_tenor: hist_df},
                              pair_chart, mon_tenor)

            # Cross-section scatter plot (Latest Implied vs Latest Realized)
            if not cross_df.empty:
                st.markdown("### 🎯 Implied vs. Realized Cross-Section")
                fig_scatter = go.Figure()
                
                # Add scatter points
                import numpy as np
                fig_scatter.add_trace(go.Scatter(
                    x=cross_df["Latest Implied Vol"],
                    y=cross_df["Latest Realized Vol"],
                    mode="markers+text",
                    text=cross_df["Pair"],
                    textposition="top center",
                    marker=dict(size=10, color=cross_df["Realized/Implied Ratio"], 
                                colorscale="Tealrose", showscale=True,
                                colorbar=dict(title="HV/IV Ratio")),
                    customdata=np.stack((cross_df["Pair"], cross_df["Realized/Implied Ratio"], cross_df["Implied Vol Z-Score"]), axis=-1),
                    hovertemplate="<b>%{customdata[0]}</b><br>Implied: %{x}%<br>Realized: %{y}%<br>Ratio: %{customdata[1]:.2f}<br>IV Z-score: %{customdata[2]:.2f}<extra></extra>"
                ))
                
                # Add Y=X identity line
                min_val = min(cross_df["Latest Implied Vol"].min(), cross_df["Latest Realized Vol"].min()) * 0.9
                max_val = max(cross_df["Latest Implied Vol"].max(), cross_df["Latest Realized Vol"].max()) * 1.1
                fig_scatter.add_trace(go.Scatter(
                    x=[min_val, max_val], y=[min_val, max_val],
                    mode="lines", line=dict(color="rgba(255,255,255,0.3)", dash="dash"),
                    name="HV = IV (VRP = 0)"
                ))
                
                apply_plotly_theme(fig_scatter)
                fig_scatter.update_layout(
                    title=f"Cross-Section Scatter ({mon_tenor}M Tenor)",
                    xaxis_title="Implied Volatility (%)",
                    yaxis_title="Realized Volatility (%)",
                    height=450,
                    showlegend=False
                )
                st.plotly_chart(fig_scatter, use_container_width=True)

            # Implied Vol Regime Heatmap
            if not regime_df.empty:
                st.markdown("### 🌡️ Implied Volatility Regime Heatmap")
                st.caption("Current implied vol percentile relative to its 10-year history (red = rich/high, green = cheap/low).")
                
                fig_regime = go.Figure(data=go.Heatmap(
                    x=regime_df.columns,
                    y=regime_df.index,
                    z=regime_df.values,
                    colorscale="RdYlGn_r", # Green cheap, Red rich
                    zmin=0, zmax=100,
                    text=regime_df.values.round(0),
                    texttemplate="%{text}%",
                    hovertemplate="<b>%{y} %{x}</b><br>Percentile: %{z:.1f}%<extra></extra>"
                ))
                apply_plotly_theme(fig_regime)
                fig_regime.update_layout(
                    height=400,
                    margin=dict(l=0, r=0, t=30, b=0),
                    xaxis_title="Tenor",
                    yaxis_title="Pair"
                )
                st.plotly_chart(fig_regime, use_container_width=True)

        render_panel("Vol Monitor", _mon_compute, _mon_render, panel_key="vol_mon")

    # ── Tab 2: Relative Value (RV) Monitors ──
    with vol_tabs[1]:
        st.subheader("Relative Value (RV) Monitors")
        st.caption("Cross-sectional RV tools: Forward Vol Grid, FVA, Term Structure, Skew, Smile, and Payoffs.")

        from src.risk.fx_analytics_engine import get_fx_analytics_engine
        fx_engine = get_fx_analytics_engine()

        def style_percentile_col(val):
            if pd.isna(val): return ""
            alpha = abs(val - 50) / 50.0 * 0.5
            if val > 50:
                return f"background-color: rgba(255, 23, 72, {alpha:.2f});" # red/rich
            else:
                return f"background-color: rgba(0, 200, 83, {alpha:.2f});" # green/cheap

        # Layout inputs for RV Pack
        c1, c2, c3 = st.columns([1, 1, 2])
        with c1:
            rv_pair = st.selectbox("Select Pair", sel_pairs, key="fxvol_rv_pair")
            lookback_years = st.slider("Percentile Lookback (Years)", 1, 10, 5, key="fxvol_rv_lb_y")
            if st.button("🔄 Force Refresh Pack", key="fxvol_rv_refresh", use_container_width=True):
                st.session_state["fxvol_rv_pack"] = None
                st.rerun()
        with c2:
            smile_tenor = st.selectbox("Smile Tenor", ["1M", "3M", "6M", "1Y"], index=3, key="fxvol_rv_smile_t")
            skew_tenor = st.selectbox("Skew Tenor", ["1M", "3M", "6M", "1Y"], index=3, key="fxvol_rv_skew_t")
        with c3:
            payoff_strike = st.slider("Payoff Strike Vol", 5.0, 20.0, 10.0, 0.1, key="fxvol_rv_payoff_strike")
            payoff_ko = st.slider("Knock-Out Vol (0 to disable)", 0.0, 30.0, 15.0, 0.5, key="fxvol_rv_payoff_ko")
            payoff_leverage = st.slider("Payoff Leverage", 0.5, 3.0, 1.0, 0.1, key="fxvol_rv_payoff_lev")

        current_rv_params = {
            "pairs": sorted(sel_pairs),
            "selected_pair": rv_pair,
            "lookback": lookback,
            "lookback_years": lookback_years,
            "smile_tenor": smile_tenor,
            "skew_tenor": skew_tenor,
            "payoff_strike": payoff_strike,
            "payoff_ko": payoff_ko,
            "payoff_leverage": payoff_leverage,
        }

        cached_rv_params = st.session_state.get("fxvol_rv_params")
        pack = st.session_state.get("fxvol_rv_pack")

        if pack is None or cached_rv_params != current_rv_params:
            with st.spinner("Building Relative Value monitors..."):
                try:
                    pack = _build_fx_rv_pack(
                        fx_engine,
                        pairs=sel_pairs,
                        selected_pair=rv_pair,
                        lookback=lookback,
                        lookback_years=lookback_years,
                        grid_starts=[1, 2, 3],
                        grid_tenors=[1, 3, 6],
                        fva_start=6,
                        fva_window=3,
                        fva_compare=3,
                        smile_tenor=smile_tenor,
                        skew_tenor=skew_tenor,
                        payoff_strike=payoff_strike,
                        payoff_ko=payoff_ko if payoff_ko > 0 else None,
                        payoff_leverage=payoff_leverage,
                    )
                    st.session_state["fxvol_rv_pack"] = pack
                    st.session_state["fxvol_rv_params"] = current_rv_params
                except Exception as e:
                    st.error(f"Error building RV monitors: {e}")

        if pack:
            st.markdown("---")
            # ── 1. Forward Vol Grid ──
            st.markdown("### 🔲 Forward Implied Volatility Grid")
            st.dataframe(pack["grid"].style.format("{:.2f}%"), use_container_width=True)

            # ── 2. FVA History ──
            st.markdown("### 📈 Forward Vol Agreement (FVA) History")
            fva_data = pack["fva"]
            if fva_data and "history" in fva_data:
                fva_df = fva_data["history"]
                if not fva_df.empty:
                    fig_fva = go.Figure()
                    col_name = [c for c in fva_df.columns if c != "date"][0]
                    fig_fva.add_trace(go.Scatter(x=fva_df["date"], y=fva_df[col_name], mode="lines", name=col_name))
                    apply_plotly_theme(fig_fva)
                    fig_fva.update_layout(title=f"{rv_pair} {col_name} Trend (Current Ptile: {fva_data.get('current_percentile', 0.0):.1f}%)", height=300)
                    st.plotly_chart(fig_fva, use_container_width=True)

            # ── 3. Curve Structure Sub-section ──
            st.markdown("### 📊 Forward Vol Curve Structure")
            tenors_sel = st.multiselect("Tenors (months)", [1, 2, 3, 6, 9, 12, 18, 24],
                                        default=[1, 3, 6, 12], key="fxvol_rv_curve_tenors")
            with st.spinner("Building vol curves..."):
                try:
                    df_curve = analyzer.compute_curve_structure(sel_pairs, tenors_sel, lookback=lookback)
                except Exception:
                    df_curve = pd.DataFrame()
            if not df_curve.empty:
                st.dataframe(df_curve.style.format(precision=2), use_container_width=True, hide_index=True)
                with st.spinner("Fetching curve data..."):
                    curve_df = analyzer.get_vol_curve_data(rv_pair, tenors_sel, lookback)
                if not curve_df.empty:
                    fig_curve = go.Figure()
                    fig_curve.add_trace(go.Scatter(x=curve_df["Tenor"], y=curve_df["Implied Vol"],
                                              mode="lines+markers", name="Implied Vol",
                                              line=dict(color="#00d2ff", width=3)))
                    fig_curve.add_trace(go.Scatter(x=curve_df["Tenor"], y=curve_df["Hist Vol"],
                                              mode="lines+markers", name="Hist Vol",
                                              line=dict(color="#ff9f1c", width=2, dash="dash")))
                    apply_plotly_theme(fig_curve)
                    fig_curve.update_layout(title=f"{rv_pair} Vol Curve Structure", height=350,
                                      xaxis_title="Tenor", yaxis_title="Volatility (%)")
                    st.plotly_chart(fig_curve, use_container_width=True)

            # ── 4. Smile & Butterfly Percentiles heatmaps ──
            st.markdown("### 🌡️ Smile Curvature & Butterfly Percentiles")
            col_smile, col_bf = st.columns([1, 1])
            with col_smile:
                st.markdown("#### Smile Percentile Heatmap")
                st.dataframe(pack["smile"].style.format(precision=2), use_container_width=True, hide_index=True)
            with col_bf:
                st.markdown("#### Butterfly Curvature Heatmap")
                bf_df = pack["butterfly"]
                if not bf_df.empty:
                    styler_bf = bf_df.style
                    pct_cols = [c for c in bf_df.columns if "Pct" in c or "Ratio Pct" in c or "Percentile" in c]
                    if pct_cols:
                        styler_bf = styler_bf.map(style_percentile_col, subset=pct_cols)
                    st.dataframe(styler_bf.format(precision=2), use_container_width=True, hide_index=True)
                else:
                    st.warning("No butterfly surface data available.")

            # ── 5. Skew Dislocation Scatter ──
            st.markdown("### 🎯 Skew Dislocation Summary")
            st.dataframe(pack["skew"].style.format(precision=2), use_container_width=True, hide_index=True)

            # ── 6. Payoff Profile ──
            st.markdown("### 🍦 Volatility Swap Payoff Profile")
            fig_payoff = go.Figure()
            fig_payoff.add_trace(go.Scatter(x=pack["payoff"]["Realized Vol"], y=pack["payoff"]["Vol Payoff"], mode="lines", name="Vol Swap Payoff"))
            apply_plotly_theme(fig_payoff)
            fig_payoff.update_layout(title=f"Vol Swap Payoff (Strike Vol: {payoff_strike}%)", height=300, xaxis_title="Realized Vol (%)", yaxis_title="Payoff")
            st.plotly_chart(fig_payoff, use_container_width=True)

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

        # ── Merged Crowded Trade Monitor Sub-section ──
        st.markdown("---")
        st.subheader("🎯 Crowded Trade Detection & Positioning Proxy")
        st.caption("Flags potential crowded trades using carry/fwd/basis z-scores from fx_carry_analysis.")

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
                df_crowd = get_crowded_trade_dataframe()
                if not df_crowd.empty:
                    st.session_state["crowded_df"] = df_crowd
                    st.success(f"Loaded {len(df_crowd)} pairs")
                else:
                    st.warning("No crowding data available.")

        df_crowd = st.session_state.get("crowded_df", pd.DataFrame())
        if df_crowd.empty:
            df_crowd = get_crowded_trade_dataframe()
            if not df_crowd.empty:
                st.session_state["crowded_df"] = df_crowd

        if not df_crowd.empty:
            def _crowd_color(val):
                if val >= 70: return 'background: #ff1744; color: white'
                if val >= 40: return 'background: #ffa000; color: white'
                if val >= 20: return 'background: #fff3e0'
                return ''

            styled = df_crowd.style.map(
                _crowd_color, subset=['Crowding Score']
            ).map(
                lambda v: 'background: #ff1744; color: white' if v in ('Extreme Long', 'Extreme Short') else (
                    'background: #ffa000' if v == 'Moderate Crowding' else ''
                ), subset=['Label']
            )
            st.dataframe(styled, width='stretch', hide_index=True)

            fig_crowd = go.Figure()
            colors = ['#ff1744' if s >= 70 else '#ffa000' if s >= 40 else '#78909c'
                      for s in df_crowd['Crowding Score']]
            fig_crowd.add_trace(go.Bar(
                x=df_crowd['Pair'], y=df_crowd['Crowding Score'],
                marker_color=colors,
                text=df_crowd['Crowding Score'].round(1).astype(str),
                textposition='outside',
            ))
            fig_crowd.update_layout(
                template="plotly_dark",
                title='FX Crowding Scores by Pair', height=350,
                yaxis_title='Crowding Score (0-100)', xaxis_title='',
            )
            fig_crowd.add_hline(y=70, line_dash='dot', line_color='red',
                          annotation_text='Extreme')
            fig_crowd.add_hline(y=40, line_dash='dot', line_color='orange',
                          annotation_text='Moderate')
            st.plotly_chart(fig_crowd, width='stretch')

            with st.expander("Detailed Signal Breakdown"):
                scores = compute_crowding_scores()
                for s in scores:
                    if s.signals:
                        st.markdown(f"**{s.pair}** — Score: {s.composite_score:.1f} — Label: *{s.label}*")
                        for sig in s.signals:
                            st.markdown(f"- {sig.signal_type}: {sig.value:.3f} "
                                       f"(threshold={sig.threshold}) → {sig.direction}")
        else:
            st.info("No crowding signals detected. All pairs are within normal ranges.")

    # ── Tab 4: Correlation (sectioned layout, 4 modes) ──
    with vol_tabs[3]:
        from src.dashboard.fxvol_correlation import (
            compute_corr_matrix,
            compute_implied_correlation,
            _rv_series, _iv_series, _fwdvol_series, _cross_uni_series,
        )
        from src.risk.vol_analyzer import (
            get_available_fx_universes, load_fx_pairs_from_universes,
        )

        mode = st.segmented_control(
            "Correlation Mode",
            options=["Realized Vol", "Implied Vol", "Forward Vol", "Cross-Universe", "Implied Correlation"],
            default="Realized Vol",
            key="fxvol_corr_mode",
        )

        pairs_b = []
        if mode == "Cross-Universe":
            other_unis = [u for u in get_available_fx_universes() if u not in sel_unis]
            with st.popover("⚙️ Cross-Universe Settings"):
                other_uni = st.selectbox(
                    "Second universe", other_unis, key="fxvol_corr_uni2",
                )
                pairs_b = (load_fx_pairs_from_universes([other_uni])
                           if other_uni else [])

        corr_lookback = 252
        iv_tenor = 3
        fv_tenors = [1, 3, 6, 12]
        implied_base = "USD"
        implied_tenor = 1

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
            elif mode == "Implied Correlation":
                implied_base = st.selectbox(
                    "Base Currency", ["USD", "EUR", "JPY", "GBP"], index=0, key="fxvol_corr_imp_base"
                )
                implied_tenor = st.selectbox(
                    "Tenor", [1, 3, 6, 12], index=0, format_func=lambda x: f"{x}M", key="fxvol_corr_imp_t"
                )

        def _corr_compute():
            if mode == "Implied Correlation":
                df_long, df_implied, df_spread, hist_series = compute_implied_correlation(
                    sel_pairs, base_ccy=implied_base, tenor=implied_tenor, lookback=corr_lookback, all_pairs=pairs
                )
                return (df_long, df_implied, df_spread, hist_series), None
            elif mode == "Realized Vol":
                series = _rv_series(sel_pairs, corr_lookback)
            elif mode == "Implied Vol":
                series = _iv_series(sel_pairs, iv_tenor, corr_lookback)
            elif mode == "Forward Vol":
                series = _fwdvol_series(sel_pairs, fv_tenors, corr_lookback)
            else:  # Cross-Universe
                series = _cross_uni_series(sel_pairs, pairs_b, corr_lookback)
            if len(series) < 2:
                return None, f"Need at least 2 series for correlation, got {len(series)}."
            
            return compute_corr_matrix(series, corr_lookback), None

        def _corr_render(result):
            if mode == "Implied Correlation":
                df_long, df_implied, df_spread, hist_series = result
                if df_implied.empty:
                    st.warning("No implied correlation data available.")
                    return
                
                st.markdown("#### Implied Correlation Heatmap Matrix")
                fig_implied = go.Figure(data=go.Heatmap(
                    z=df_implied.values,
                    x=list(df_implied.columns), y=list(df_implied.index),
                    colorscale="RdBu_r", zmin=-1, zmax=1,
                    text=df_implied.values, texttemplate="%{text:.2f}",
                ))
                apply_plotly_theme(fig_implied)
                fig_implied.update_layout(height=450)
                st.plotly_chart(fig_implied, use_container_width=True)

                st.markdown("#### Implied - Realized Spread Heatmap Matrix")
                fig_spread = go.Figure(data=go.Heatmap(
                    z=df_spread.values,
                    x=list(df_spread.columns), y=list(df_spread.index),
                    colorscale="BrBG", zmin=-0.5, zmax=0.5,
                    text=df_spread.values, texttemplate="%{text:.2f}",
                ))
                apply_plotly_theme(fig_spread)
                fig_spread.update_layout(height=450)
                st.plotly_chart(fig_spread, use_container_width=True)

                st.markdown("#### Largest Spreads / Dislocations")
                if not df_long.empty:
                    df_sorted = df_long.sort_values(by="Spread (Im-Re)", key=lambda x: x.abs(), ascending=False).head(10)
                    fig_top = go.Figure(data=[go.Bar(
                        x=df_sorted["Pair 1"] + "-" + df_sorted["Pair 2"],
                        y=df_sorted["Spread (Im-Re)"],
                        marker_color=["#ff1744" if v > 0 else "#00c853" for v in df_sorted["Spread (Im-Re)"]],
                        text=df_sorted["Spread (Im-Re)"].round(3),
                        textposition="outside",
                    )])
                    apply_plotly_theme(fig_top)
                    fig_top.update_layout(title="Top 10 Implied-Realized Correlation Spreads", yaxis_title="Spread", height=350)
                    st.plotly_chart(fig_top, use_container_width=True)

                    st.dataframe(df_sorted.round(4), hide_index=True, use_container_width=True)
                return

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
                    "Min Corr":     {"type": "number", "format": "%+.2f"},
                    "Max Corr":     {"type": "number", "format": "%+.2f"},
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

            st.markdown("---")
            st.markdown("### 🍦 Option Structure Payoff Builder")
            st.caption("Build custom option structures and view their conditional payoff profiles.")

            structure = st.selectbox(
                "Select Structure",
                ["Call Spread", "Put Spread", "Digital Call", "Digital Put", "Worst-Of Basket Digital"],
                key="fxvol_opt_payoff_structure"
            )

            if structure != "Worst-Of Basket Digital":
                payoff_pair = st.selectbox("Select Pair", sel_pairs, key="fxvol_opt_payoff_pair")
                try:
                    spot_val = float(st.number_input("Current Spot Price", value=1.0000, format="%.4f", step=0.0001, key="fxvol_opt_payoff_spot"))
                except Exception:
                    spot_val = 1.0000

                col_p1, col_p2, col_p3 = st.columns(3)
                with col_p1:
                    if "Spread" in structure:
                        lower_strike = st.number_input("Lower Strike", value=spot_val * 0.98, format="%.4f", step=0.0001, key="fxvol_opt_lower_k")
                        upper_strike = st.number_input("Upper Strike", value=spot_val * 1.02, format="%.4f", step=0.0001, key="fxvol_opt_upper_k")
                    else:
                        strike = st.number_input("Strike", value=spot_val, format="%.4f", step=0.0001, key="fxvol_opt_k")
                with col_p2:
                    payout_pct = st.number_input("Payout (%)", value=100.0, step=5.0, key="fxvol_opt_payout")
                    premium_input = st.number_input("Manual Premium Offset (%)", value=0.0, step=0.1, key="fxvol_opt_premium_offset")
                with col_p3:
                    vol_input = st.slider("Implied Volatility (%)", 2.0, 30.0, 10.0, 0.1, key="fxvol_opt_vol_input")
                    days_input = st.number_input("Days to Expiry", value=90, step=1, key="fxvol_opt_days")

                col_r1, col_r2 = st.columns(2)
                with col_r1:
                    r_dom_input = st.number_input("Domestic Risk-Free Rate (%)", value=5.25, step=0.1, key="fxvol_opt_r_dom")
                with col_r2:
                    r_for_input = st.number_input("Foreign Risk-Free Rate (%)", value=3.75, step=0.1, key="fxvol_opt_r_for")

                t = days_input / 365.0
                sig = vol_input / 100.0
                rd = r_dom_input / 100.0
                rf = r_for_input / 100.0

                # Compute GK premium
                gk_prem = 0.0
                if structure == "Call Spread":
                    p_low = garman_kohlhagen_price(spot_val, lower_strike, sig, rd, rf, t, 'call')
                    p_high = garman_kohlhagen_price(spot_val, upper_strike, sig, rd, rf, t, 'call')
                    gk_prem = p_low - p_high
                elif structure == "Put Spread":
                    p_high = garman_kohlhagen_price(spot_val, upper_strike, sig, rd, rf, t, 'put')
                    p_low = garman_kohlhagen_price(spot_val, lower_strike, sig, rd, rf, t, 'put')
                    gk_prem = p_high - p_low
                elif structure == "Digital Call":
                    gk_prem = garman_kohlhagen_price(spot_val, strike, sig, rd, rf, t, 'digital_call') * (payout_pct / 100.0)
                elif structure == "Digital Put":
                    gk_prem = garman_kohlhagen_price(spot_val, strike, sig, rd, rf, t, 'digital_put') * (payout_pct / 100.0)

                gk_prem_pct = gk_prem / spot_val * 100.0
                gk_prem_bps = gk_prem_pct * 100.0

                st.markdown(f"""
                <div style="background-color:#1e1e24; padding:15px; border-radius:8px; border-left: 5px solid #00d2ff; margin-bottom:15px;">
                    <h4 style="margin:0; color:#00d2ff;">📊 Garman-Kohlhagen Pricing Result</h4>
                    <p style="margin:5px 0 0 0; font-size:16px;">
                        Option Premium: <b>{gk_prem:.5f}</b> (spot terms) &nbsp;|&nbsp; 
                        <b>{gk_prem_pct:.3f}%</b> of Notional (<b>{gk_prem_bps:.1f} bps</b>)
                    </p>
                </div>
                """, unsafe_allow_html=True)

                if st.button("Generate Payoff Chart", key="fxvol_opt_payoff_gen"):
                    try:
                        opt_type = structure.lower().replace(" ", "_")
                        df_payoff = fx_engine.compute_option_payoff_profile(
                            option_type=opt_type,
                            spot=spot_val,
                            strike=strike if "Spread" not in structure else None,
                            lower_strike=lower_strike if "Spread" in structure else None,
                            upper_strike=upper_strike if "Spread" in structure else None,
                            payout_pct=payout_pct,
                            premium_pct=gk_prem_pct + premium_input
                        )
                        
                        fig_opt = go.Figure()
                        fig_opt.add_trace(go.Scatter(x=df_payoff["Spot"], y=df_payoff["Payoff"], name="Gross Payoff", line=dict(color="#00d2ff")))
                        fig_opt.add_trace(go.Scatter(x=df_payoff["Spot"], y=df_payoff["Net Payoff"], name="Net Payoff (inc. GK Premium)", line=dict(color="#ff9f1c", dash="dash")))
                        apply_plotly_theme(fig_opt)
                        fig_opt.update_layout(title=f"{payoff_pair} {structure} Payoff Profile", xaxis_title="Spot Price at Expiry", yaxis_title="Payout (%)", height=350)
                        st.plotly_chart(fig_opt, use_container_width=True)
                    except Exception as e:
                        st.error(f"Error calculating payoff: {e}")
            else:
                st.markdown("#### Worst-Of Conditional Basket Digital")
                col_l1, col_l2 = st.columns(2)
                with col_l1:
                    st.markdown("**Leg 1**")
                    leg1_pair = st.selectbox("Pair 1", sel_pairs, index=0, key="fxvol_worst_l1_pair")
                    leg1_spot = st.number_input("Spot 1", value=1.0000, format="%.4f", key="fxvol_worst_l1_spot")
                    leg1_strike = st.number_input("Strike 1", value=1.0000, format="%.4f", key="fxvol_worst_l1_k")
                    leg1_dir = st.selectbox("Direction 1", ["Call", "Put"], key="fxvol_worst_l1_dir")
                    leg1_vol = st.slider("Vol 1 (%)", 2.0, 30.0, 10.0, 0.1, key="fxvol_worst_l1_vol")
                    leg1_r_for = st.number_input("Foreign Rate 1 (%)", value=3.75, step=0.1, key="fxvol_worst_l1_rf")
                with col_l2:
                    st.markdown("**Leg 2**")
                    leg2_pair = st.selectbox("Pair 2", sel_pairs, index=1 if len(sel_pairs) > 1 else 0, key="fxvol_worst_l2_pair")
                    leg2_spot = st.number_input("Spot 2", value=1.0000, format="%.4f", key="fxvol_worst_l2_spot")
                    leg2_strike = st.number_input("Strike 2", value=1.0000, format="%.4f", key="fxvol_worst_l2_k")
                    leg2_dir = st.selectbox("Direction 2", ["Call", "Put"], key="fxvol_worst_l2_dir")
                    leg2_vol = st.slider("Vol 2 (%)", 2.0, 30.0, 10.0, 0.1, key="fxvol_worst_l2_vol")
                    leg2_r_for = st.number_input("Foreign Rate 2 (%)", value=3.75, step=0.1, key="fxvol_worst_l2_rf")

                col_w1, col_w2, col_w3 = st.columns(3)
                with col_w1:
                    payout_pct = st.number_input("Payout (%)", value=10.0, step=1.0, key="fxvol_worst_payout")
                    premium_input = st.number_input("Manual Premium Offset (%)", value=0.0, step=0.1, key="fxvol_worst_premium_offset")
                with col_w2:
                    days_input = st.number_input("Days to Expiry", value=90, step=1, key="fxvol_worst_days")
                    r_dom_input = st.number_input("Domestic Rate (%)", value=5.25, step=0.1, key="fxvol_worst_r_dom")
                with col_w3:
                    basket_corr = st.slider("Correlation", -1.0, 1.0, 0.5, 0.05, key="fxvol_worst_corr")

                # Compute MC pricing
                t = days_input / 365.0
                sig1 = leg1_vol / 100.0
                sig2 = leg2_vol / 100.0
                rd = r_dom_input / 100.0
                rf1 = leg1_r_for / 100.0
                rf2 = leg2_r_for / 100.0

                # Simple MC solver
                np.random.seed(42) # determinism
                cov = [[1.0, basket_corr], [basket_corr, 1.0]]
                z = np.random.multivariate_normal([0.0, 0.0], cov, 10000)
                s1_T = leg1_spot * np.exp((rd - rf1 - 0.5 * sig1**2) * t + sig1 * math.sqrt(t) * z[:, 0])
                s2_T = leg2_spot * np.exp((rd - rf2 - 0.5 * sig2**2) * t + sig2 * math.sqrt(t) * z[:, 1])
                cond1 = (s1_T >= leg1_strike) if leg1_dir.lower() == 'call' else (s1_T <= leg1_strike)
                cond2 = (s2_T >= leg2_strike) if leg2_dir.lower() == 'call' else (s2_T <= leg2_strike)
                payoffs = np.where(cond1 & cond2, payout_pct, 0.0)
                gk_prem = float(np.mean(payoffs)) * math.exp(-rd * t)
                gk_prem_bps = gk_prem * 100.0

                st.markdown(f"""
                <div style="background-color:#1e1e24; padding:15px; border-radius:8px; border-left: 5px solid #ff9f1c; margin-bottom:15px;">
                    <h4 style="margin:0; color:#ff9f1c;">🎲 Bivariate Monte Carlo Pricing Result</h4>
                    <p style="margin:5px 0 0 0; font-size:16px;">
                        Option Premium: <b>{gk_prem_bps:.1f} bps</b> of Notional (pays {payout_pct:.1f}% if both conditions met)
                    </p>
                </div>
                """, unsafe_allow_html=True)

                if st.button("Generate Worst-Of Payoff Table", key="fxvol_worst_payoff_gen"):
                    try:
                        legs = [
                            {"name": leg1_pair, "spot": leg1_spot, "strike": leg1_strike, "direction": leg1_dir.lower()},
                            {"name": leg2_pair, "spot": leg2_spot, "strike": leg2_strike, "direction": leg2_dir.lower()}
                        ]
                        df_worst = fx_engine.compute_worst_of_payoff_grid(
                            legs=legs, payout_pct=payout_pct, premium_pct=gk_prem + premium_input
                        )
                        st.dataframe(df_worst, use_container_width=True, hide_index=True)
                    except Exception as e:
                        st.error(f"Error calculating worst-of payoff: {e}")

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
                        
                        x_vals = df_cone["Days"].tolist()
                        x_labels = df_cone["Tenor"].tolist()
                        
                        # Define traces exactly matching the specification
                        traces = [
                            ("Min RVol", "Min", "solid", "#1f77b4", 1),       # blue
                            ("Max RVol", "Max", "solid", "#ff7f0e", 1),       # orange
                            ("Median RVol", "Median", "solid", "#2ca02c", 3), # thick green
                            ("90 Prctl RVol", "90th", "solid", "#d62728", 1), # red
                            ("30 Prctl RVol", "30th", "solid", "#9467bd", 1), # purple
                            ("Recent RVol", "Current Realized", "dashdot", "#bcbd22", 2), # gold/yellow
                            ("Implied (T=0)", "Implied (T=0)", "dashdot", "#0000ff", 2),  # blue dash
                            ("Implied (T-7)", "Implied (T-7)", "dashdot", "#m000ff", 2),  # magenta (approx)
                            ("Min Implied (10y)", "Min Implied", "dashdot", "#008000", 2) # green dash
                        ]
                        
                        # Custom color map fix
                        color_map = {
                            "Min RVol": "#1f77b4", "Max RVol": "#ff7f0e", "Median RVol": "#2ca02c",
                            "90 Prctl RVol": "#d62728", "30 Prctl RVol": "#9467bd",
                            "Recent RVol": "#bcbd22", "Implied (T=0)": "#0000ff",
                            "Implied (T-7)": "#ff00ff", "Min Implied (10y)": "#008000"
                        }
                        
                        for name, col, dash, color, width in traces:
                            if col in df_cone.columns and not df_cone[col].isna().all():
                                fig_cone.add_trace(go.Scatter(
                                    x=x_vals, y=df_cone[col],
                                    mode='lines+markers',
                                    line=dict(color=color_map[name], width=width, dash=dash),
                                    marker=dict(size=6),
                                    name=name,
                                    customdata=x_labels,
                                    hovertemplate="<b>%{customdata}</b><br>%{y:.2f}%<extra></extra>"
                                ))
                                
                        apply_plotly_theme(fig_cone)
                        fig_cone.update_layout(
                            title=f"{cone_pair} fx Vol Cone",
                            xaxis_title="Days to Maturity",
                            yaxis_title="Volatility (%)",
                            height=550,
                            hovermode="x unified",
                            xaxis=dict(tickvals=x_vals, ticktext=x_labels),
                            legend=dict(orientation="h", yanchor="bottom", y=-0.2, xanchor="center", x=0.5)
                        )
                        
                        st.plotly_chart(fig_cone, use_container_width=True)
                        
                        # Embedded-style Table
                        st.markdown(f"**{cone_pair} Volatility Summary**")
                        # Format table matching the image
                        cols_to_show = ["Tenor", "Implied (T=0)", "Implied (T-7)", "Min Implied", "Current Realized", "Min"]
                        disp_df = df_cone[[c for c in cols_to_show if c in df_cone.columns]].copy()
                        disp_df = disp_df.rename(columns={"Implied (T=0)": "I Vol", "Implied (T-7)": "I Vol T-7", 
                                                          "Min Implied": "Min I Vol", "Current Realized": "R Vol", 
                                                          "Min": "Min RVol"})
                        st.dataframe(disp_df.set_index("Tenor").style.format("{:.2f}%"), use_container_width=True)
                        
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
