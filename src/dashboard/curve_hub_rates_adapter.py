from __future__ import annotations

from datetime import date
from typing import Any

from src.dashboard.curve_browser_tab import (
    _curve_detail_text,
    _curve_records,
    _curve_select_label,
    _load_curve_dates,
    _load_curve_keys,
    _load_curve_snapshot,
    _tenor_sort_key,
    _tenor_to_years,
)
from src.dashboard.curve_cache_manager import refresh_curve_keys
from src.dashboard.curve_hub_models import HubAssetCapabilities, HubRecord, HubSnapshot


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
