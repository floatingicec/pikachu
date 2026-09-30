# -*- coding: utf-8 -*-
"""
Database Viewer/Editor Tab for Pikachu Dashboard.
"""

import streamlit as st
import pandas as pd
from src.dashboard.utils import (
    get_databases,
    get_tables,
    get_table_row_count,
    get_table_info,
    get_table_data,
    database_probe_enabled
)

def render_database_tab() -> None:
    """Render the Database Viewer/Editor tab."""
    st.markdown('<p class="pika-section">🗄️ Database Viewer</p>', unsafe_allow_html=True)

    # ── Step 1: Show selectors immediately (no DB blocking) ──
    available_dbs = get_databases()
    selected_db = st.selectbox("Database", available_dbs, key="db_select")

    tables = get_tables(selected_db)
    if not tables:
        st.warning("No tables found")
        return
    selected_table = st.selectbox("Table", tables, key="table_select")

    # Cache key based on current selection
    _cache_key = f"db_{selected_db}_{selected_table}"

    # ── Step 2: "Load Data" button defers all slow DB calls ──
    col_btn, col_reset = st.columns([1, 4])
    with col_btn:
        load_clicked = st.button("▶ Load Data", key="db_load_btn")
    with col_reset:
        reset_label = f"Reset: {selected_db}.{selected_table}" if selected_table else "Reset"
        if st.button(f"🔄 Reset {selected_table}", key="db_reset_btn"):
            for k in list(st.session_state.keys()):
                if k.startswith("db_") or k in ["rows_pp", "db_page"]:
                    st.session_state.pop(k, None)
            st.rerun()

    if not load_clicked and _cache_key not in st.session_state:
        st.info("👆 Select a database and table above, then click **Load Data** to fetch results.")
        return

    # ── Step 3: Load data on demand (cached in session state) ──
    if not database_probe_enabled():
        st.warning("Live database probing is disabled because the configured SQL service is offline. Set PIKACHU_PROBE_DATABASE=1 when the database is reachable, then reload the app.")
        return

    if _cache_key not in st.session_state:
        with st.spinner(f"Fetching {selected_table} (first load — may take a moment)..."):
            row_count = get_table_row_count(selected_db, selected_table)
            table_info = get_table_info(selected_db, selected_table)
            # Store in session state keyed by current selection
            st.session_state[_cache_key] = {
                "row_count": row_count,
                "table_info": table_info,
            }
            st.session_state.db_page = 1
            st.session_state.db_rows_pp = 100

    stored = st.session_state[_cache_key]
    row_count = stored["row_count"]
    table_info = stored["table_info"]

    # Display metrics
    col1, col2 = st.columns(2)
    with col1:
        st.metric("Total Rows", f"{row_count:,}")
    with col2:
        st.metric("Columns", len(table_info) if not table_info.empty else 0)

    rows_per_page = st.select_slider("Rows per page", options=[10, 25, 50, 100, 250],
                                     value=st.session_state.get("db_rows_pp", 100),
                                     key="db_rows_pp")
    total_pages = max(1, (row_count - 1) // rows_per_page + 1)

    _DATE_FIELDS = {'datetime', 'trade_date', 'date', 'created_at'}
    _fields = set(table_info['Field'].values) if not table_info.empty else set()
    has_datetime = bool(_fields & _DATE_FIELDS)
    date_col = next((f for f in ('trade_date', 'datetime', 'date', 'created_at') if f in _fields), 'datetime')

    if "db_page" not in st.session_state:
        st.session_state.db_page = 1
        st.session_state.page_history = []
        st.session_state._advance_page = False

    current_page = st.session_state.db_page

    # ── Page navigation row (buttons only) ──────────────────────
    nav_col1, nav_col2, nav_col3, nav_col4 = st.columns([1, 1, 1, 1])
    with nav_col1:
        st.button("⏮ First", key="db_pg_first",
                  disabled=(current_page <= 1),
                  on_click=lambda: st.session_state.update(db_page=1, page_history=[], _advance_page=False))
    with nav_col2:
        def on_prev():
            st.session_state.db_page = max(1, current_page - 1)
            if st.session_state.page_history:
                st.session_state.page_history.pop()
            st.session_state._advance_page = False
        st.button("◀ Prev", key="db_pg_prev",
                  disabled=(current_page <= 1),
                  on_click=on_prev)
    with nav_col3:
        def on_next():
            st.session_state.db_page += 1
            st.session_state._advance_page = True
        st.button("Next ▶", key="db_pg_next",
                  disabled=(current_page >= total_pages),
                  on_click=on_next)
    with nav_col4:
        st.button("Last ⏭", key="db_pg_last",
                  disabled=True, help="Disabled under Keyset Pagination")

    st.caption(f"Page {current_page:,} of {total_pages:,}  ·  "
                f"Rows {((current_page-1)*rows_per_page)+1:,}–{min(current_page*rows_per_page, row_count):,} of {row_count:,}")

    last_seen_date = None
    offset = (current_page - 1) * rows_per_page
    
    if has_datetime and st.session_state.get('page_history') and current_page > 1:
        last_seen_date = st.session_state.page_history[-1]

    df = get_table_data(selected_db, selected_table, limit=rows_per_page, offset=offset, last_seen_date=last_seen_date if has_datetime else None)

    if st.session_state.get('_advance_page'):
        if not df.empty and has_datetime and date_col in df.columns:
            last_date_in_df = df[date_col].iloc[-1]
            st.session_state.page_history.append(str(last_date_in_df))
        st.session_state._advance_page = False

    if not df.empty:
        st.dataframe(df, use_container_width=True, height=400)
        st.download_button("Download current page as CSV", data=df.to_csv(index=False).encode("utf-8"), file_name=f"{selected_db}_{selected_table}_page_{current_page}.csv", mime="text/csv", key="db_download_csv")

        with st.expander("ℹ️ Table Structure"):
            if not table_info.empty:
                st.dataframe(table_info, use_container_width=True)

