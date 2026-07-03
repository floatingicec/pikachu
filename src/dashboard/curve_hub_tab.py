"""
Curve Hub - unified curve view, member overrides, refresh controls, and status.
"""
from __future__ import annotations

import json
from datetime import date
from html import escape
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.dashboard.curve_browser_tab import (
    _curve_detail_text,
    _curve_select_label,
    _filter_curve_records,
    _load_curve_dates,
    _render_curve_browser_styles,
    _render_meta_strip,
    _tenor_rates_display_frame,
    _tenor_sort_key,
    _tenor_to_years,
)
from src.dashboard.curve_cache_manager import (
    check_curve_status,
    fetch_and_store_curve,
    fetch_curve_tenor_tickers,
    get_monitor_data,
    get_preloaded_curves,
    load_registry,
    preload_curves,
    toggle_preload,
    update_registry_entry,
)
from src.dashboard.curve_hub_models import HubAssetCapabilities, HubRecord
from src.dashboard.curve_hub_rates_adapter import RatesCurveHubAdapter


def _build_adapters() -> dict[str, Any]:
    return {"Rates": RatesCurveHubAdapter()}


def _asset_class_options(adapters: dict[str, Any]) -> list[str]:
    return list(adapters.keys())


def _tab_labels_for_capabilities(capabilities: HubAssetCapabilities) -> list[str]:
    labels = ["View"]
    if capabilities.supports_members:
        labels.append("Members")
    if capabilities.supports_refresh:
        labels.append("Refresh")
    if capabilities.supports_status:
        labels.append("Status")
    return labels


def _legacy_curve_record(record: HubRecord) -> dict[str, Any]:
    filters = dict(record.filters)
    return {
        "curve_key": record.structure_key,
        "currency": filters.get("currency", ""),
        "curve_type": filters.get("curve_type", ""),
        "bbg_ticker": filters.get("bbg_ticker", ""),
        "snapshots": int(filters.get("snapshots", 0) or 0),
        "name": filters.get("name") or record.structure_key,
        "region": filters.get("region", "Other"),
        "preload": bool(filters.get("preload")),
        "refresh_priority": int(filters.get("refresh_priority", 999) or 999),
    }


def _load_member_editor_frame(selected_record: dict[str, Any]) -> pd.DataFrame:
    """Build an editable tenor member map for the selected curve."""
    selected_key = selected_record["curve_key"]
    registry = load_registry().get("curves", {})
    entry = registry.get(selected_key, {})
    fallback_map = entry.get("tenor_ticker_fallback") or {}

    live_map: dict[str, str] | None = None
    bbg_ticker = selected_record.get("bbg_ticker") or entry.get("bbg_ticker")
    if bbg_ticker:
        try:
            live_map = fetch_curve_tenor_tickers(bbg_ticker)
        except Exception:
            live_map = None

    seed_map = fallback_map or live_map or {}
    rows: list[dict[str, str]] = []
    for tenor in sorted(seed_map.keys(), key=_tenor_sort_key):
        rows.append(
            {
                "Tenor": tenor,
                "Bloomberg Ticker": str(seed_map.get(tenor, "")),
            }
        )

    if not rows:
        rows = [{"Tenor": "", "Bloomberg Ticker": ""}]

    return pd.DataFrame(rows)


def _save_member_overrides(curve_key: str, edited_df: pd.DataFrame) -> bool:
    """Persist tenor member overrides back to curve_registry.json."""
    overrides: dict[str, str] = {}
    for _, row in edited_df.iterrows():
        tenor = str(row.get("Tenor", "")).strip()
        ticker = str(row.get("Bloomberg Ticker", "")).strip()
        if tenor and ticker:
            overrides[tenor] = ticker

    return update_registry_entry(
        curve_key,
        {"tenor_ticker_fallback": overrides or None},
    )


def _refresh_keys_for_scope(
    scope: str,
    selected_record: dict[str, Any],
    filtered_records: list[dict[str, Any]],
    all_records: list[dict[str, Any]],
) -> list[str]:
    """Return curve keys to refresh for the chosen scope."""
    scope = scope.strip().lower()
    if scope == "selected curve":
        return [selected_record["curve_key"]]
    if scope == "filtered set":
        return [r["curve_key"] for r in filtered_records if r.get("bbg_ticker")]
    if scope == "selected region":
        return [
            r["curve_key"]
            for r in all_records
            if r["region"] == selected_record["region"] and r.get("bbg_ticker")
        ]
    if scope == "selected currency":
        return [
            r["curve_key"]
            for r in all_records
            if r["currency"] == selected_record["currency"] and r.get("bbg_ticker")
        ]
    if scope == "preloaded curves":
        registry = load_registry()
        return [k for k, entry, _ in get_preloaded_curves(registry, preloaded_only=True)]
    if scope == "stale bloomberg curves":
        monitor = get_monitor_data()
        if monitor.empty:
            return []
        stale = monitor[(monitor["has_bbg_ticker"]) & (~monitor["up_to_date"])]
        return stale["curve_key"].astype(str).tolist()
    return []


def _render_curve_view(
    adapter: Any,
    selected_key: str,
    date_options: dict[str, date],
    selected_date_str: str,
) -> None:
    """Render the curve snapshot, table, and plot for the active selection."""
    selected_date = date_options[selected_date_str]
    snapshot = adapter.load_snapshot(selected_key, selected_date)
    if not snapshot:
        st.warning("No data for this combination.")
        return

    meta = dict(snapshot.meta)
    tenors = meta.get("tenor_rates", {})
    _render_meta_strip(
        {
            "curve_key": meta.get("curve_key", selected_key),
            "source": meta.get("source", "-"),
            "currency": meta.get("currency", "-"),
            "curve_type": meta.get("curve_type", "-"),
            "bbg_ticker": meta.get("bbg_ticker"),
        },
        selected_date_str,
    )

    if not tenors:
        st.info("Empty tenor_rates for this snapshot.")
        return

    tenor_tickers: dict[str, str] | None = None
    if meta.get("bbg_ticker"):
        try:
            tenor_tickers = fetch_curve_tenor_tickers(str(meta["bbg_ticker"]))
        except Exception:
            tenor_tickers = None

    st.markdown("### Tenor Rates")
    df = _tenor_rates_display_frame(tenors, tenor_tickers)
    st.dataframe(df, width="stretch", hide_index=True)

    st.markdown("### Curve Shape")
    sorted_tenors = df["Tenor"].tolist()
    numeric_x = [_tenor_to_years(t) for t in sorted_tenors]

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=numeric_x,
            y=[tenors[t] for t in sorted_tenors],
            mode="lines+markers",
            name=f"{selected_key} @ {selected_date_str}",
            line=dict(width=3),
            marker=dict(size=10),
            customdata=sorted_tenors,
            hovertemplate="<b>%{customdata}</b><br>Rate: %{y:.4f}<extra></extra>",
        )
    )
    fig.update_layout(
        title=f"{selected_key} — {selected_date_str}",
        xaxis_title="Tenor (Years to Maturity)",
        yaxis_title="Rate / Discount Factor",
        height=450,
        hovermode="closest",
        xaxis=dict(tickvals=numeric_x, ticktext=sorted_tenors, tickangle=-45),
    )
    st.plotly_chart(fig, width="stretch")

    st.markdown("### Historical Tenor Comparison")
    with st.expander("Compare across dates", expanded=False):
        other_date_str = st.selectbox(
            "Compare with date",
            options=list(date_options.keys()),
            index=min(len(date_options) - 1, 5),
            key="curve_hub_compare_date",
        )
        other_date = date_options[other_date_str]
        other_snap = adapter.load_snapshot(selected_key, other_date)
        other_tenors = dict(other_snap.meta).get("tenor_rates", {}) if other_snap else {}
        if other_snap and other_tenors:
            curr_df = _tenor_rates_display_frame(tenors)
            other_df = _tenor_rates_display_frame(other_tenors)
            merged = curr_df.merge(other_df, on="Tenor", how="outer", suffixes=("_curr", "_other"))
            merged["Tenor"] = merged["Tenor"].fillna("").astype(str)
            merged["Rate Curr"] = merged["Rate_curr"]
            merged["Rate Other"] = merged["Rate_other"]
            st.dataframe(merged[["Tenor", "Rate Curr", "Rate Other"]], width="stretch", hide_index=True)
        else:
            st.info("No comparison snapshot available for that date.")


def _render_member_editor(selected_record: dict[str, Any]) -> None:
    """Render and persist tenor member overrides for the selected curve."""
    curve_key = selected_record["curve_key"]
    st.markdown("### Member Overrides")
    st.caption(
        "Edit the fallback tenor member map that the loader uses when Bloomberg bulkref is missing."
    )

    registry = load_registry().get("curves", {})
    entry = registry.get(curve_key, {})
    live_map = None
    bbg_ticker = selected_record.get("bbg_ticker") or entry.get("bbg_ticker")
    if bbg_ticker:
        try:
            live_map = fetch_curve_tenor_tickers(bbg_ticker)
        except Exception:
            live_map = None

    current_fallback = entry.get("tenor_ticker_fallback") or {}
    if current_fallback:
        st.info(f"Saved override members found for {curve_key}.")
    elif live_map:
        st.info(f"Loaded live Bloomberg tenor members for {curve_key}.")
    else:
        st.warning(
            "No Bloomberg tenor member map is available for this curve. "
            "You can still store an override map manually, but live lookup is currently unavailable."
        )

    base_df = _load_member_editor_frame(selected_record)
    edited_df = st.data_editor(
        base_df,
        num_rows="dynamic",
        width="stretch",
        hide_index=True,
        key=f"curve_hub_member_editor_{curve_key}",
        column_config={
            "Tenor": st.column_config.TextColumn("Tenor", help="Curve tenor label, e.g. 1Y"),
            "Bloomberg Ticker": st.column_config.TextColumn(
                "Bloomberg Ticker",
                help="Bloomberg tenor member ticker used when bulkref is unavailable",
            ),
        },
    )

    col_save, col_clear, col_copy = st.columns([1, 1, 2])
    with col_save:
        save_clicked = st.button("Save Members", key=f"curve_hub_save_members_{curve_key}", type="primary")
    with col_clear:
        clear_clicked = st.button("Clear Override", key=f"curve_hub_clear_members_{curve_key}")
    with col_copy:
        if live_map:
            st.caption("Tip: copy live Bloomberg members, tweak the rows, then save.")

    if save_clicked:
        if _save_member_overrides(curve_key, edited_df):
            st.success(f"Saved tenor member overrides for {curve_key}.")
            st.rerun()
        st.error("Could not save the member overrides.")

    if clear_clicked:
        if update_registry_entry(curve_key, {"tenor_ticker_fallback": None}):
            st.success(f"Cleared tenor member overrides for {curve_key}.")
            st.rerun()
        st.error("Could not clear the member overrides.")


def _render_refresh_controls(
    adapter: Any,
    selected_record: dict[str, Any],
    filtered_records: list[dict[str, Any]],
    all_records: list[dict[str, Any]],
) -> None:
    """Render refresh scope controls and execute Bloomberg refreshes."""
    st.markdown("### Refresh")
    st.caption("Choose the curve set to refresh from Bloomberg.")

    scope_options = [
        "Selected curve",
        "Filtered set",
        "Selected region",
        "Selected currency",
        "Preloaded curves",
        "Stale Bloomberg curves",
    ]
    scope = st.selectbox("Refresh scope", scope_options, key="curve_hub_refresh_scope")
    years = st.number_input(
        "Lookback years",
        min_value=1,
        max_value=20,
        value=1,
        step=1,
        key="curve_hub_refresh_years",
    )

    refresh_keys = _refresh_keys_for_scope(scope, selected_record, filtered_records, all_records)
    refresh_keys = [k for k in refresh_keys if any(r["curve_key"] == k for r in all_records)]

    if refresh_keys:
        st.caption(f"{len(refresh_keys)} curve(s) selected for refresh.")
        preview = ", ".join(refresh_keys[:12])
        if len(refresh_keys) > 12:
            preview += ", ..."
        st.code(preview, language="text")
    else:
        st.info("No curves match the chosen refresh scope.")

    refresh_clicked = st.button("Refresh From Bloomberg", type="primary", key="curve_hub_refresh_btn")
    if refresh_clicked:
        if not refresh_keys:
            st.warning("No curves to refresh for the selected scope.")
            return
        with st.spinner(f"Refreshing {len(refresh_keys)} curve(s) from Bloomberg..."):
            fetched = adapter.refresh(refresh_keys, lookback_years=int(years))
        if fetched:
            st.success(f"Refreshed: {', '.join(fetched)}")
        else:
            st.info("No curves needed refreshing or Bloomberg returned no usable data.")
        st.rerun()

    st.divider()
    st.markdown("### Live Fetch for Current Curve")
    current_key = selected_record["curve_key"]
    status = check_curve_status(current_key)
    registry_entry = load_registry().get("curves", {}).get(current_key)
    st.write(
        f"Latest snapshot: {status.get('max_date') or 'none'} | "
        f"Cached rows: {status.get('days_cached', 0)}"
    )
    if not status.get("has_today") and selected_record.get("bbg_ticker"):
        if st.button("Fetch Current Curve From Bloomberg", key=f"curve_hub_fetch_{current_key}"):
            ok = fetch_and_store_curve(
                curve_key=current_key,
                bbg_ticker=selected_record.get("bbg_ticker", ""),
                curve_id=registry_entry.get("curve_id") if registry_entry else None,
                currency=selected_record.get("currency", ""),
                curve_type=selected_record.get("curve_type", ""),
                entry=registry_entry,
            )
            if ok:
                st.success("Current curve fetched successfully.")
                st.rerun()
            else:
                st.error("Bloomberg did not return usable tenor data for this curve.")


def _render_status_panel(records: list[dict[str, Any]]) -> None:
    """Render curve freshness and preload policy status."""
    st.markdown("### Status")
    df = get_monitor_data()
    if df.empty:
        st.warning("No curves found in registry or database.")
        return

    total = len(df)
    preloaded = int(df["preload"].sum())
    with_bbg = int(df["has_bbg_ticker"].sum())
    up_to_date = int(df["up_to_date"].sum())

    st.markdown(
        f"**{total}** curves tracked · **{preloaded}** preloaded · "
        f"**{with_bbg}** have Bloomberg tickers · **{up_to_date}** up to date"
    )

    display_df = df[
        ["curve_key", "currency", "type", "preload", "days_cached", "max_date", "staleness_days", "up_to_date"]
    ].copy()
    display_df["max_date_str"] = display_df["max_date"].apply(
        lambda d: d.isoformat() if pd.notna(d) and isinstance(d, date) else "—"
    )
    display_df["status"] = display_df.apply(
        lambda r: "✅"
        if r["up_to_date"]
        else (f"⏳ {r['staleness_days']}d stale" if r["staleness_days"] > 0 else "⬜ Never fetched"),
        axis=1,
    )

    edited_df = st.data_editor(
        display_df[["curve_key", "currency", "type", "preload", "days_cached", "max_date_str", "status"]],
        column_config={
            "preload": st.column_config.CheckboxColumn(
                "Preload",
                help="Check to auto-refresh this curve during startup/background preload",
                default=False,
            ),
            "curve_key": "Curve",
            "currency": "CCY",
            "type": "Type",
            "days_cached": "Days Cached",
            "max_date_str": "Latest Snapshot",
            "status": "Status",
        },
        disabled=["curve_key", "currency", "type", "days_cached", "max_date_str", "status"],
        hide_index=True,
        width="stretch",
        use_container_width=True,
        key="curve_hub_status_editor",
    )

    original = display_df.set_index("curve_key")["preload"].astype(bool)
    edited = edited_df.set_index("curve_key")["preload"].astype(bool)
    common = original.index.intersection(edited.index)
    changes = {
        curve_key: bool(edited.at[curve_key])
        for curve_key in common
        if bool(original.at[curve_key]) != bool(edited.at[curve_key])
    }

    if changes:
        for curve_key, new_val in changes.items():
            toggle_preload(curve_key, new_val)
        st.success("Updated preload flags.")
        st.rerun()


def render_curve_hub_tab() -> None:
    """Render the unified curve hub."""
    _render_curve_browser_styles()
    st.markdown('<p class="pika-section">Curve Hub</p>', unsafe_allow_html=True)
    st.markdown("*View, override, refresh, and monitor curve snapshots from one place.*")

    adapters = _build_adapters()
    asset_options = _asset_class_options(adapters)
    default_asset_index = asset_options.index("Rates") if "Rates" in asset_options else 0
    selected_asset = st.selectbox(
        "Asset Class",
        options=asset_options,
        index=default_asset_index,
        key="curve_hub_asset_class",
    )
    adapter = adapters[selected_asset]

    hub_records = adapter.list_records()
    if not hub_records:
        st.warning("No curve data found. Run `scripts/populate_curve_objects.py` first.")
        return
    records = [_legacy_curve_record(record) for record in hub_records]

    regions = ["All"] + [r for r in ["G10", "Asia", "EMEA", "LatAm", "Other"] if any(x["region"] == r for x in records)]
    curve_types_all = sorted({r["curve_type"] for r in records if r["curve_type"]}, key=lambda x: x.upper())

    st.markdown('<div class="curve-browser-kicker">Filters</div>', unsafe_allow_html=True)
    filter_cols = st.columns([1, 1, 1.4, 1.2, 0.8])
    with filter_cols[0]:
        selected_region = st.selectbox("Region", regions, key="curve_hub_region")

    region_scoped = [r for r in records if selected_region == "All" or r["region"] == selected_region]
    currencies = ["All"] + sorted({r["currency"] for r in region_scoped if r["currency"]})

    with filter_cols[1]:
        selected_currency = st.selectbox("Currency", currencies, key="curve_hub_currency")
    with filter_cols[2]:
        selected_types = st.multiselect("Curve Type", curve_types_all, key="curve_hub_types")
    with filter_cols[3]:
        search_text = st.text_input("Search", key="curve_hub_search")
    with filter_cols[4]:
        live_only = st.checkbox("BBG", value=False, key="curve_hub_bbg_only")

    filtered_records = _filter_curve_records(
        records,
        selected_region,
        selected_currency,
        selected_types,
        search_text,
        live_only,
    )
    st.caption(f"Showing {len(filtered_records)} of {len(records)} curves")
    if not filtered_records:
        st.info("No curves match the current filters.")
        return

    curve_map = {r["curve_key"]: r for r in filtered_records}
    option_keys = list(curve_map.keys())
    current_key = st.session_state.get("curve_hub_key")
    selected_index = option_keys.index(current_key) if current_key in option_keys else 0

    st.markdown('<div class="curve-browser-kicker">Selection</div>', unsafe_allow_html=True)
    col1, col2 = st.columns([2, 1])
    with col1:
        selected_key = st.selectbox(
            "Curve",
            options=option_keys,
            index=selected_index,
            format_func=lambda k: _curve_select_label(curve_map[k]),
            key="curve_hub_key",
        )
        st.caption(_curve_detail_text(curve_map[selected_key]))

    dates = adapter.load_dates(selected_key) if selected_key else []
    if not dates:
        st.info("No snapshots available for this curve yet.")
        return

    with col2:
        date_options = {d.isoformat(): d for d in dates}
        selected_date_str = st.selectbox(
            "As of Date",
            options=list(date_options.keys()),
            index=0,
            key="curve_hub_date",
        )

    selected_record = curve_map[selected_key]
    tab_labels = _tab_labels_for_capabilities(adapter.capabilities)
    tabs = dict(zip(tab_labels, st.tabs(tab_labels)))

    with tabs["View"]:
        registry = load_registry()
        entry = registry.get("curves", {}).get(selected_key)
        if entry and entry.get("bbg_ticker"):
            try:
                status = check_curve_status(selected_key)
                if not status.get("has_today"):
                    st.warning(f"Missing Bloomberg snapshot for {date.today().isoformat()}.")
                    if st.button("Fetch Missing Data from Bloomberg", key=f"curve_hub_fetch_missing_{selected_key}"):
                        ok = fetch_and_store_curve(
                            curve_key=selected_key,
                            bbg_ticker=entry["bbg_ticker"],
                            curve_id=entry.get("curve_id"),
                            currency=entry.get("currency", ""),
                            curve_type=entry.get("type", ""),
                            entry=entry,
                        )
                        if ok:
                            st.success("Missing Bloomberg curve data fetched successfully.")
                            st.rerun()
                        else:
                            st.error("Bloomberg may be unavailable or returned no usable tenor data.")
            except Exception:
                st.info("Could not check curve status at this time.")

        _render_curve_view(adapter, selected_key, date_options, selected_date_str)

    if "Members" in tabs:
        with tabs["Members"]:
            _render_member_editor(selected_record)

    if "Refresh" in tabs:
        with tabs["Refresh"]:
            _render_refresh_controls(adapter, selected_record, filtered_records, records)

    if "Status" in tabs:
        with tabs["Status"]:
            _render_status_panel(records)
