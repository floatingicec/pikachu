from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd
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


