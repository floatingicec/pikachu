"""Seasonality Scanner tab — Briefing Panel + Manual Workbench.

Two zones:
  1. Briefing Panel — auto-loads on page open using a Universe Manager universe.
     Shows Active/Upcoming setups across 7d/14d/30d windows, plus best-per-ticker.
  2. Workbench — manual ticker/window/threshold explorer (expander, collapsed by default).
"""
from __future__ import annotations

import logging
from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.dashboard.utils import _load_universes
from src.strategies.seasonality_scanner import SeasonalityScanner, pick_best_per_ticker

logger = logging.getLogger(__name__)

_BRIEFING_WINDOWS = [7, 14, 30]
_RANK_OPTIONS = ["Sharpe", "Sortino", "Calmar"]
_DEFAULT_MIN_HIT = 0.65
_DEFAULT_MIN_YEARS = 3


from src.strategies.cycle_detector import get_rate_cycle_state

def render_seasonality_scanner() -> None:
    """Main entry point — renders both zones."""
    st.markdown('<p class="pika-section">🎯 Seasonality Scanner</p>', unsafe_allow_html=True)
    
    # 1. Regime Status (Explainability)
    current_regime = get_rate_cycle_state()
    st.info(f"Current Market Regime: {current_regime}")
    
    # 2. Regime Filter Dropdown
    regime_filter = st.multiselect(
        "Filter by Policy Regime", 
        ["Active Hiking", "Terminal Rate Plateau", "Pivot", "Active Cutting", "Neutral Plateau"],
        default=[current_regime]
    )

    _render_briefing_panel(regime_filter)
    _render_workbench()


# ── Zone 1: Briefing Panel ────────────────────────────────────────────────────

def _render_briefing_panel(regime_filter: list[str]) -> None:
    """Auto-loads seasonal signals from chosen universe. Cached per (universe, date)."""
    universes = _load_universes()
    uni_names = list(universes.keys())
    if not uni_names:
        st.info("No universes defined. Create one in the Variable Workshop tab.")
        return

    ctrl1, ctrl2, ctrl3 = st.columns([3, 2, 1])
    with ctrl1:
        uni = st.selectbox("Universe", uni_names, key="seas_briefing_uni")
    with ctrl2:
        rank_col = st.selectbox("Rank by", _RANK_OPTIONS, key="seas_briefing_rank")
    with ctrl3:
        st.markdown("<br>", unsafe_allow_html=True)
        refresh = st.button("🔄", key="seas_briefing_refresh", help="Refresh scan")

    cache_key = f"seas_briefing_{uni}_{date.today()}"
    if refresh and cache_key in st.session_state:
        del st.session_state[cache_key]

    if cache_key not in st.session_state:
        tickers = universes.get(uni, [])
        tickers = [t for t in tickers if not t.startswith("[custom]")]
        if not tickers:
            st.warning(f"Universe '{uni}' has no tickers.")
            return
        with st.spinner(f"Scanning {len(tickers)} tickers × {_BRIEFING_WINDOWS} windows…"):
            scanner = SeasonalityScanner()
            df = scanner.scan_market(
                tickers, _BRIEFING_WINDOWS,
                min_hit_rate=_DEFAULT_MIN_HIT,
                min_years=_DEFAULT_MIN_YEARS,
                regime_filter=regime_filter,
            )
        st.session_state[cache_key] = df

    df_all: pd.DataFrame = st.session_state[cache_key]
    if df_all.empty:
        st.info("No seasonal signals found for this universe and threshold settings.")
        return

    _render_active_now_tabs(df_all, rank_col)
    _render_best_per_ticker(df_all, rank_col)


def _render_active_now_tabs(df: pd.DataFrame, rank_col: str) -> None:
    """Active + Upcoming signals in sub-tabs by window length."""
    st.markdown("#### 📅 Active & Upcoming")
    visible = df[df["Status"].isin(["Active", "Upcoming"])].copy()
    if visible.empty:
        st.caption("No Active or Upcoming signals right now.")
        return

    cols_show = ["Ticker", "Dir", "Window", "Hit%", rank_col, "Status"]
    tabs = st.tabs([f"{w}d" for w in _BRIEFING_WINDOWS])
    for tab, window in zip(tabs, _BRIEFING_WINDOWS):
        with tab:
            sub = visible[visible["window_days"] == window].sort_values(
                rank_col, ascending=False
            )
            if sub.empty:
                st.caption("No signals for this window.")
            else:
                _styled_opps_table(sub[cols_show], key=f"seas_brief_{window}")


def _render_best_per_ticker(df: pd.DataFrame, rank_col: str) -> None:
    """Best window per ticker across all windows."""
    st.markdown("#### 🏆 Best Setup Per Ticker")
    best = pick_best_per_ticker(df, rank_col)
    cols_show = ["Ticker", "Dir", "window_days", "Window", "Hit%",
                 "Sharpe", "Sortino", "Calmar", "Status"]
    _styled_opps_table(best[cols_show], key="seas_best_per_ticker")


def _styled_opps_table(df: pd.DataFrame, key: str) -> None:
    """Render opportunities table with colour-coded Status and Dir columns."""
    def _style_status(val: str) -> str:
        colors = {"Active": "#00c853", "Upcoming": "#ff9800", "Past": "#9e9e9e"}
        return f"color: {colors.get(val, '#9e9e9e')}"

    def _style_dir(val: str) -> str:
        return "color: #00c853" if val == "Long" else "color: #ff1744"

    styled = df.style
    if "Status" in df.columns:
        styled = styled.applymap(_style_status, subset=["Status"])
    if "Dir" in df.columns:
        styled = styled.applymap(_style_dir, subset=["Dir"])

    st.dataframe(
        styled,
        use_container_width=True,
        hide_index=True,
        selection_mode="single-row",
        on_select="rerun",
        key=key,
    )


# ── Zone 2: Manual Workbench ──────────────────────────────────────────────────

def _render_workbench() -> None:
    """Manual scanner: user picks tickers, windows, thresholds."""
    with st.expander("🔬 Manual Scanner", expanded=False):
        universes = _load_universes()
        uni_names = list(universes.keys())

        wb1, wb2 = st.columns([2, 1])
        with wb1:
            wb_uni = st.selectbox("Universe", uni_names, key="seas_wb_uni")
            all_tickers = [t for t in universes.get(wb_uni, [])
                           if not t.startswith("[custom]")]
            selected_tickers = st.multiselect(
                "Tickers", all_tickers, default=all_tickers[:5], key="seas_wb_tickers"
            )
        with wb2:
            st.markdown("**Windows**")
            w7 = st.checkbox("7d", value=True, key="seas_wb_w7")
            w14 = st.checkbox("14d", value=True, key="seas_wb_w14")
            w30 = st.checkbox("30d", value=True, key="seas_wb_w30")
            custom_w = st.number_input("Custom (days)", min_value=3,
                                       max_value=90, value=21, key="seas_wb_custom")
            use_custom = st.checkbox("Include custom", value=False, key="seas_wb_use_custom")

        th1, th2, th3 = st.columns(3)
        with th1:
            min_hit = st.slider("Min Hit Rate", 0.50, 0.95, _DEFAULT_MIN_HIT,
                                step=0.05, key="seas_wb_hit")
        with th2:
            min_yrs = st.slider("Min Years", 2, 5, _DEFAULT_MIN_YEARS,
                                key="seas_wb_years")
        with th3:
            wb_rank = st.selectbox("Rank by", _RANK_OPTIONS, key="seas_wb_rank")

        run = st.button("▶ Run Scan", key="seas_wb_run", type="primary")

        if run:
            windows = [w for flag, w in [(w7, 7), (w14, 14), (w30, 30)] if flag]
            if use_custom and custom_w not in windows:
                windows.append(custom_w)
            if not windows:
                st.warning("Select at least one window.")
                return
            if not selected_tickers:
                st.warning("Select at least one ticker.")
                return
            with st.spinner(f"Scanning {len(selected_tickers)} tickers…"):
                scanner = SeasonalityScanner()
                result = scanner.scan_market(
                    selected_tickers, windows, min_hit_rate=min_hit, min_years=min_yrs
                )
            st.session_state["seas_wb_results"] = result
            st.session_state["seas_wb_windows"] = windows

        if "seas_wb_results" not in st.session_state:
            return

        wb_df: pd.DataFrame = st.session_state["seas_wb_results"]
        wb_windows: list[int] = st.session_state.get("seas_wb_windows", [30])

        if wb_df.empty:
            st.info("No signals found. Try lowering Min Hit Rate or Min Years.")
            return

        _render_workbench_results(wb_df, wb_windows, wb_rank)


def _render_workbench_results(df: pd.DataFrame, windows: list[int], rank_col: str) -> None:
    """Results sub-tabs by window + drill-in chart on row selection."""
    tab_labels = [f"{w}d" for w in windows]
    tabs = st.tabs(tab_labels)

    for tab, window in zip(tabs, windows):
        with tab:
            sub = df[df["window_days"] == window].sort_values(rank_col, ascending=False)
            if sub.empty:
                st.caption("No signals for this window.")
                continue

            col_left, col_right = st.columns([1, 2])
            with col_left:
                cols_show = ["Ticker", "Dir", "Hit%", "Sharpe", "Sortino",
                             "Calmar", "mean_ret", "worst_year_ret", "Status"]
                _styled_opps_table(sub[cols_show], key=f"seas_wb_tbl_{window}")

            with col_right:
                sel_key = f"seas_wb_tbl_{window}"
                selection = st.session_state.get(sel_key)
                if selection and len(selection.selection.get("rows", [])) > 0:
                    idx = selection.selection["rows"][0]
                    row = sub.iloc[idx]
                    _render_drill_chart(row)
                else:
                    st.info("👈 Select a row to view the seasonal chart.")


def _render_drill_chart(row: pd.Series) -> None:
    """Cumulative return fan chart for selected ticker/window."""
    ticker = row["Ticker"]
    start_doy = row["start_doy"]
    end_doy = row["end_doy"]

    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Hit%", row["Hit%"])
    m2.metric("Sharpe", f"{row['Sharpe']:.2f}")
    m3.metric("Sortino", f"{row['Sortino']:.2f}")
    m4.metric("Calmar", f"{row['Calmar']:.2f}")
    m5.metric("Mean Ret%", f"{row['mean_ret']:.2f}%")
    m6.metric("Worst Yr%", f"{row['worst_year_ret']:.2f}%")
    
    # Calculate Z-Score: (current_yr - mean_hist) / std_hist
    import numpy as np
    scanner = SeasonalityScanner()
    chart_data = scanner.get_chart_data(ticker)
    if not chart_data.empty:
        current_year = str(_dt.datetime.now().year)
        hist_cols = [c for c in chart_data.columns if c != current_year and c != "Seasonal Avg"]
        if current_year in chart_data.columns and hist_cols:
            current_val = chart_data[current_year].iloc[-1]
            hist_vals = chart_data[hist_cols].iloc[-1]
            z_score = (current_val - hist_vals.mean()) / hist_vals.std() if hist_vals.std() > 0 else 0
            st.metric("Z-Score", f"{z_score:.2f}")

    st.markdown(f"**{ticker}** — {row['Window']}")
    scanner = SeasonalityScanner()
    chart_data = scanner.get_chart_data(ticker)
    if chart_data.empty:
        st.warning("Insufficient data to render chart.")
        return

    _plot_seasonal_chart(chart_data, start_doy, end_doy, ticker)


def _plot_seasonal_chart(
    chart_data: pd.DataFrame, start_doy: int, end_doy: int, ticker: str
) -> None:
    """Plotly cumulative return fan chart with vrect highlight."""
    import datetime as _dt
    current_year = str(_dt.datetime.now().year)
    gray = ["#424242", "#616161", "#757575", "#9e9e9e", "#bdbdbd"]
    fig = go.Figure()
    gray_idx = 0

    for col in chart_data.columns:
        if col == "Seasonal Avg":
            fig.add_trace(go.Scatter(
                x=chart_data.index, y=chart_data[col], mode="lines",
                name="Seasonal Avg", line=dict(color="#ff9800", width=3)
            ))
        elif col == current_year:
            fig.add_trace(go.Scatter(
                x=chart_data.index, y=chart_data[col], mode="lines",
                name=f"Current ({current_year})", line=dict(color="#00e5ff", width=3)
            ))
        else:
            fig.add_trace(go.Scatter(
                x=chart_data.index, y=chart_data[col], mode="lines",
                name=col, line=dict(color=gray[gray_idx % len(gray)], width=1)
            ))
            gray_idx += 1

    if start_doy > end_doy:
        fig.add_vrect(x0=start_doy, x1=365, fillcolor="white", opacity=0.1,
                      layer="below", line_width=0)
        fig.add_vrect(x0=1, x1=end_doy, fillcolor="white", opacity=0.1,
                      layer="below", line_width=0)
    else:
        fig.add_vrect(x0=start_doy, x1=end_doy, fillcolor="white", opacity=0.1,
                      layer="below", line_width=0)

    month_doys = [1, 32, 60, 91, 121, 152, 182, 213, 244, 274, 305, 335]
    month_names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                   "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    fig.update_xaxes(tickvals=month_doys, ticktext=month_names)
    fig.update_layout(
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        yaxis_title="Cumulative Return %",
        xaxis_title="Day of Year",
        height=520,
        margin=dict(l=0, r=0, t=30, b=0),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    st.plotly_chart(fig, use_container_width=True)