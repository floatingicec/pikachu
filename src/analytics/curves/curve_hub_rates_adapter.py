from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from functools import lru_cache

from src.analytics.curves.curve_cache_manager import (
    check_curve_status,
    fetch_and_store_curve,
    fetch_curve_tenor_tickers,
    get_monitor_data,
    get_preloaded_curves,
    load_registry,
    refresh_curve_keys,
    toggle_preload,
    update_registry_entry,
)
from src.analytics.curves.curve_hub_models import HubAssetCapabilities, HubRecord, HubSnapshot
from src.analytics.curves.tenor_utils import _tenor_sort_key, _tenor_to_years
from src.analytics.engines.curve_browser_engine import CurveBrowserEngine

_engine = CurveBrowserEngine()


@lru_cache(maxsize=1)
def _load_curve_keys() -> list[tuple]:
    """Load available curve keys from curve_objects."""
    return _engine.load_curve_keys()


def _load_curve_dates(curve_key: str) -> list[date]:
    """Load available dates for a given curve key."""
    return _engine.load_curve_dates(curve_key)


def _load_curve_snapshot(curve_key: str, as_of_date: date) -> dict:
    """Load the curve snapshot for a given key and date."""
    return _engine.load_curve_snapshot(curve_key, as_of_date)


def _curve_detail_text(record: dict) -> str:
    parts = []
    if record.get("bbg_ticker"):
        parts.append(f"[{record['bbg_ticker']}]")
    parts.append(f"{record.get('snapshots', 0)} snapshots")
    if record.get("preload"):
        parts.append("✨ auto-refresh")
    return " · ".join(parts)


def _curve_select_label(record: dict) -> str:
    return f"{record.get('curve_key', '')} ({record.get('currency', '')} {record.get('curve_type', '')})"


def _curve_records(keys: list[tuple]) -> list[dict]:
    registry = load_registry().get("curves", {})
    records = []
    for row in keys:
        ck, ccy, ctype, bbg, snaps = row
        entry = registry.get(ck, {})
        records.append({
            "curve_key": ck,
            "currency": ccy,
            "curve_type": ctype,
            "bbg_ticker": bbg,
            "snapshots": snaps,
            "region": entry.get("region", "Other"),
            "name": entry.get("name", ck),
            "preload": entry.get("preload", False),
            "refresh_priority": entry.get("refresh_priority", 999),
        })
    return records


def _render_meta_strip(meta: dict, selected_date_str: str) -> None:
    col_a, col_b, col_c, col_d = st.columns(4)
    col_a.metric("Source", meta.get('source', '-'))
    col_b.metric("Currency", meta.get('currency', '-'))
    col_c.metric("Curve Type", meta.get('curve_type', '-'))
    col_d.metric("BBG Ticker", meta.get('bbg_ticker', '-') or 'N/A')


def _tenor_rates_display_frame(tenors: dict, tenor_tickers: dict | None = None) -> pd.DataFrame:
    sorted_tenors = sorted(tenors.keys(), key=_tenor_sort_key)
    data = {
        'Tenor': sorted_tenors,
        'Rate': [tenors[t] for t in sorted_tenors],
    }
    if tenor_tickers is not None:
        data['Ticker'] = [tenor_tickers.get(t, "") for t in sorted_tenors]

    df = pd.DataFrame(data)
    if 'Ticker' in df.columns:
        df = df[['Tenor', 'Ticker', 'Rate']]
    return df



class RatesCurveHubAdapter:
    asset_class = "rates"
    capabilities = HubAssetCapabilities(
        supports_members=True,
        supports_status=True,
        supports_refresh=True,
    )

    def list_records(self) -> list[HubRecord]:
        records = _curve_records(_load_curve_keys())
        return [
            HubRecord(
                asset_class="rates",
                structure_key=record["curve_key"],
                label=_curve_select_label(record),
                filters={
                    "region": record["region"],
                    "currency": record["currency"],
                    "curve_type": record["curve_type"],
                    "bbg_ticker": record["bbg_ticker"],
                    "name": record["name"],
                    "snapshots": record["snapshots"],
                    "preload": record["preload"],
                    "refresh_priority": record["refresh_priority"],
                },
                detail_text=_curve_detail_text(record),
            )
            for record in records
        ]

    def load_dates(self, structure_key: str) -> list[date]:
        return _load_curve_dates(structure_key)

    def load_snapshot(
        self,
        structure_key: str,
        as_of_date: date,
        options: dict[str, Any] | None = None,
    ) -> HubSnapshot | None:
        raw_snapshot = _load_curve_snapshot(structure_key, as_of_date)
        if not raw_snapshot:
            return None

        tenors = raw_snapshot.get("tenor_rates") or {}
        sorted_tenors = sorted(tenors.keys(), key=_tenor_sort_key)
        return HubSnapshot(
            asset_class="rates",
            structure_key=structure_key,
            label=structure_key,
            as_of_date=as_of_date,
            x_points=[_tenor_to_years(tenor) for tenor in sorted_tenors],
            y_points=[tenors[tenor] for tenor in sorted_tenors],
            point_labels=sorted_tenors,
            series_name="Rate",
            meta={
                "curve_key": raw_snapshot.get("curve_key", structure_key),
                "source": raw_snapshot.get("source", "-"),
                "currency": raw_snapshot.get("currency", "-"),
                "curve_type": raw_snapshot.get("curve_type", "-"),
                "bbg_ticker": raw_snapshot.get("bbg_ticker"),
                "tenor_rates": tenors,
            },
        )

    def refresh(
        self,
        structure_keys: list[str],
        lookback_years: int = 1,
        options: dict[str, Any] | None = None,
    ) -> list[str]:
        return refresh_curve_keys(structure_keys, lookback_years=lookback_years)

    def render_view(
        self,
        selected_key: str,
        date_options: dict[str, date],
        selected_date_str: str,
    ) -> None:
        self._render_missing_bloomberg_fetch(selected_key)

        selected_date = date_options[selected_date_str]
        snapshot = self.load_snapshot(selected_key, selected_date)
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
        st.dataframe(df, use_container_width=True, hide_index=True)

        st.markdown("### Curve Shape")
        sorted_tenors = df["Tenor"].tolist()
        numeric_x = [_tenor_to_years(tenor) for tenor in sorted_tenors]

        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=numeric_x,
                y=[tenors[tenor] for tenor in sorted_tenors],
                mode="lines+markers",
                name=f"{selected_key} @ {selected_date_str}",
                line=dict(width=3),
                marker=dict(size=10),
                customdata=sorted_tenors,
                hovertemplate="<b>%{customdata}</b><br>Rate: %{y:.4f}<extra></extra>",
            )
        )
        fig.update_layout(
            title=f"{selected_key} â€” {selected_date_str}",
            xaxis_title="Tenor (Years to Maturity)",
            yaxis_title="Rate / Discount Factor",
            height=450,
            hovermode="closest",
            xaxis=dict(tickvals=numeric_x, ticktext=sorted_tenors, tickangle=-45),
        )
        st.plotly_chart(fig, use_container_width=True)

        st.markdown("### Historical Tenor Comparison")
        with st.expander("Compare across dates", expanded=False):
            other_date_str = st.selectbox(
                "Compare with date",
                options=list(date_options.keys()),
                index=min(len(date_options) - 1, 5),
                key="curve_hub_compare_date",
            )
            other_date = date_options[other_date_str]
            other_snap = self.load_snapshot(selected_key, other_date)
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

    def render_members(self, selected_record: dict[str, Any]) -> None:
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

        base_df = self._load_member_editor_frame(selected_record)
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
            if self._save_member_overrides(curve_key, edited_df):
                st.success(f"Saved tenor member overrides for {curve_key}.")
                st.rerun()
            st.error("Could not save the member overrides.")

        if clear_clicked:
            if update_registry_entry(curve_key, {"tenor_ticker_fallback": None}):
                st.success(f"Cleared tenor member overrides for {curve_key}.")
                st.rerun()
            st.error("Could not clear the member overrides.")

    def render_refresh(
        self,
        selected_record: dict[str, Any],
        filtered_records: list[dict[str, Any]],
        all_records: list[dict[str, Any]],
    ) -> None:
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

        refresh_keys = self._refresh_keys_for_scope(scope, selected_record, filtered_records, all_records)
        refresh_keys = [key for key in refresh_keys if any(record["curve_key"] == key for record in all_records)]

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
                fetched = self.refresh(refresh_keys, lookback_years=int(years))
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

    def render_status(self, records: list[dict[str, Any]]) -> None:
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
            f"**{total}** curves tracked Â· **{preloaded}** preloaded Â· "
            f"**{with_bbg}** have Bloomberg tickers Â· **{up_to_date}** up to date"
        )

        display_df = df[
            ["curve_key", "currency", "type", "preload", "days_cached", "max_date", "staleness_days", "up_to_date"]
        ].copy()
        display_df["max_date_str"] = display_df["max_date"].apply(
            lambda value: value.isoformat() if pd.notna(value) and isinstance(value, date) else "â€”"
        )
        display_df["status"] = display_df.apply(
            lambda row: "âœ…"
            if row["up_to_date"]
            else (f"â³ {row['staleness_days']}d stale" if row["staleness_days"] > 0 else "â¬œ Never fetched"),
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
            for curve_key, new_value in changes.items():
                toggle_preload(curve_key, new_value)
            st.success("Updated preload flags.")
            st.rerun()

    def _render_missing_bloomberg_fetch(self, selected_key: str) -> None:
        registry = load_registry()
        entry = registry.get("curves", {}).get(selected_key)
        if not entry or not entry.get("bbg_ticker"):
            return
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

    def _load_member_editor_frame(self, selected_record: dict[str, Any]) -> pd.DataFrame:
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

    def _save_member_overrides(self, curve_key: str, edited_df: pd.DataFrame) -> bool:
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
        self,
        scope: str,
        selected_record: dict[str, Any],
        filtered_records: list[dict[str, Any]],
        all_records: list[dict[str, Any]],
    ) -> list[str]:
        normalized_scope = scope.strip().lower()
        if normalized_scope == "selected curve":
            return [selected_record["curve_key"]]
        if normalized_scope == "filtered set":
            return [record["curve_key"] for record in filtered_records if record.get("bbg_ticker")]
        if normalized_scope == "selected region":
            return [
                record["curve_key"]
                for record in all_records
                if record["region"] == selected_record["region"] and record.get("bbg_ticker")
            ]
        if normalized_scope == "selected currency":
            return [
                record["curve_key"]
                for record in all_records
                if record["currency"] == selected_record["currency"] and record.get("bbg_ticker")
            ]
        if normalized_scope == "preloaded curves":
            registry = load_registry()
            return [curve_key for curve_key, entry, _ in get_preloaded_curves(registry, preloaded_only=True)]
        if normalized_scope == "stale bloomberg curves":
            monitor = get_monitor_data()
            if monitor.empty:
                return []
            stale = monitor[(monitor["has_bbg_ticker"]) & (~monitor["up_to_date"])]
            return stale["curve_key"].astype(str).tolist()
        return []


