"""
curve_monitor_tab.py — Curve Cache Monitor page.

Shows per-curve preload checkboxes, cache stats (days cached, staleness),
and a refresh-all button. Toggling a checkbox writes to curve_registry.json.
"""
from datetime import date

import pandas as pd
import streamlit as st

from src.dashboard.curve_cache_manager import (
    REGISTRY_PATH,
    get_monitor_data,
    preload_curves,
    toggle_preload,
)


def render_curve_monitor_tab() -> None:
    """Render the Curve Cache Monitor page."""
    st.markdown('<p class="pika-section">Curve Cache Monitor</p>',
                unsafe_allow_html=True)
    st.markdown(
        "Monitor preloaded curve data. Toggle checkboxes to enable/disable "
        "automatic daily refresh for each curve."
    )

    # ── Refresh button ──
    col_left, col_right = st.columns([1, 4])
    with col_left:
        refresh_clicked = st.button("🔄 Fetch Now (Preloaded)", type="primary")

    if refresh_clicked:
        with st.spinner("Fetching today's data for preloaded curves..."):
            fetched = preload_curves(parallel=True)
        if fetched:
            st.success(f"Fetched and stored: {', '.join(fetched)}")
        else:
            st.info("All preloaded curves are already up to date.")
        st.rerun()

    # ── Load monitor data ──
    df = get_monitor_data()

    if df.empty:
        st.warning("No curves found in registry or database.")
        return

    # ── Summary stats ──
    total = len(df)
    preloaded = int(df["preload"].sum())
    with_bbg = int(df["has_bbg_ticker"].sum())
    up_to_date = int(df["up_to_date"].sum())

    st.markdown(f"**{total}** curves tracked · "
                f"**{preloaded}** preloaded · "
                f"**{with_bbg}** have Bloomberg tickers · "
                f"**{up_to_date}** up to date with today's data")

    # ── Curve table with checkboxes ──
    st.markdown("### Curve Status")

    # Format columns for display
    display_df = df[["curve_key", "currency", "type",
                     "preload", "days_cached", "max_date",
                     "staleness_days", "up_to_date"]].copy()

    display_df["max_date_str"] = display_df["max_date"].apply(
        lambda d: d.isoformat() if pd.notna(d) and isinstance(d, date) else "—"
    )
    display_df["status"] = display_df.apply(
        lambda r: "✅" if r["up_to_date"]
        else (f"⏳ {r['staleness_days']}d stale" if r["staleness_days"] > 0
              else "⬜ Never fetched"),
        axis=1,
    )

    edited_df = st.data_editor(
        display_df[["curve_key", "currency", "type", "preload",
                     "days_cached", "max_date_str", "status"]],
        column_config={
            "preload": st.column_config.CheckboxColumn(
                "Preload",
                help="Check to auto-fetch this curve at startup",
                default=False,
            ),
            "curve_key": "Curve",
            "currency": "CCY",
            "type": "Type",
            "days_cached": "Days Cached",
            "max_date_str": "Latest Snapshot",
            "status": "Status",
        },
        disabled=["curve_key", "currency", "type", "days_cached",
                  "max_date_str", "status"],
        hide_index=True,
        width="stretch",
        use_container_width=True,
        key="curve_monitor_editor",
    )

    # ── Apply toggle changes ──
    if "curve_monitor_prev" not in st.session_state:
        st.session_state.curve_monitor_prev = df["preload"].copy()

    changed = df["preload"] != st.session_state.curve_monitor_prev
    if changed.any():
        for idx in df.index[changed]:
            curve_key = df.at[idx, "curve_key"]
            new_val = bool(df.at[idx, "preload"])
            toggle_preload(curve_key, new_val)
        st.session_state.curve_monitor_prev = df["preload"].copy()
        st.rerun()
