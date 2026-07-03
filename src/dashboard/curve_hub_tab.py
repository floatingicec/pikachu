"""
Curve Hub - unified curve view, member overrides, refresh controls, and status.
"""
from __future__ import annotations

from typing import Any

import streamlit as st

from src.dashboard.curve_browser_tab import (
    _filter_curve_records,
    _render_curve_browser_styles,
)
from src.dashboard.curve_hub_commodity_adapter import CommodityCurveHubAdapter
from src.dashboard.curve_hub_fx_forwards_adapter import FxForwardsCurveHubAdapter
from src.dashboard.curve_hub_models import HubAssetCapabilities, HubRecord
from src.dashboard.curve_hub_rates_adapter import RatesCurveHubAdapter


def _build_adapters() -> dict[str, Any]:
    return {
        "Rates": RatesCurveHubAdapter(),
        "FX Forwards": FxForwardsCurveHubAdapter(),
        "Commodity": CommodityCurveHubAdapter(),
    }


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


def _shell_record(record: HubRecord) -> dict[str, Any]:
    filters = dict(record.filters)
    return {
        "curve_key": record.structure_key,
        "label": record.label,
        "detail_text": record.detail_text,
        "currency": filters.get("currency", ""),
        "curve_type": filters.get("curve_type", ""),
        "bbg_ticker": filters.get("bbg_ticker", ""),
        "snapshots": int(filters.get("snapshots", 0) or 0),
        "name": filters.get("name") or record.structure_key,
        "region": filters.get("region", "Other"),
        "preload": bool(filters.get("preload")),
        "refresh_priority": int(filters.get("refresh_priority", 999) or 999),
    }


def _empty_records_message(asset_class: str) -> str:
    if asset_class == "Rates":
        return "No Rates curve data found. Run `scripts/populate_curve_objects.py` or refresh from Bloomberg."
    return f"No {asset_class} curve definitions are available yet. Check the asset adapter or run its refresh workflow."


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
        st.warning(_empty_records_message(selected_asset))
        return
    records = [_shell_record(record) for record in hub_records]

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
            format_func=lambda key: curve_map[key]["label"],
            key="curve_hub_key",
        )
        st.caption(curve_map[selected_key]["detail_text"])

    dates = adapter.load_dates(selected_key) if selected_key else []

    with col2:
        date_options = {d.isoformat(): d for d in dates}
        selected_date_str = None
        if date_options:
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
        if selected_date_str is None:
            st.info("No snapshots available for this curve yet. Use Refresh to load the first snapshot.")
        else:
            adapter.render_view(selected_key, date_options, selected_date_str)

    if "Members" in tabs:
        with tabs["Members"]:
            adapter.render_members(selected_record)

    if "Refresh" in tabs:
        with tabs["Refresh"]:
            adapter.render_refresh(selected_record, filtered_records, records)

    if "Status" in tabs:
        with tabs["Status"]:
            adapter.render_status(records)
