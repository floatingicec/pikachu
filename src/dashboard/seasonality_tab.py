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
import streamlit as st

from src.dashboard.utils import _load_universes
from src.strategies.seasonality_scanner import SeasonalityScanner, pick_best_per_ticker

logger = logging.getLogger(__name__)

_BRIEFING_WINDOWS = [7, 14, 30]
_RANK_OPTIONS = ["Sharpe", "Sortino", "Calmar"]
_DEFAULT_MIN_HIT = 0.65
_DEFAULT_MIN_YEARS = 3


def render_seasonality_scanner() -> None:
    """Main entry point — renders both zones."""
    st.markdown('<p class="pika-section">🎯 Seasonality Scanner</p>', unsafe_allow_html=True)
    _render_briefing_panel()
    _render_workbench()


# ── Zone 1: Briefing Panel ────────────────────────────────────────────────────

def _render_briefing_panel() -> None:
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


def _render_workbench() -> None:
    """Manual scanner workbench — implemented in Task 6."""
    pass