from __future__ import annotations

from collections.abc import Callable
from datetime import date
import json
import re
from typing import Any

import pandas as pd

from src.data import dao, unified_dao
from src.data.access.types import DataUnavailableError
from src.analytics.curves.curve_hub_models import HubAssetCapabilities, HubRecord, HubSnapshot
from src.pricing.futures_curve import FuturesCurvePricer


_COMMODITIES: dict[str, dict[str, Any]] = {
    "WTI": {"prefix": "CL", "sector": "Energy"},
    "Brent": {"prefix": "CO", "sector": "Energy"},
    "Gold": {"prefix": "GC", "sector": "Metals"},
    "Silver": {"prefix": "SI", "sector": "Metals"},
    "Copper": {"prefix": "HG", "sector": "Metals"},
    "Natural Gas": {"prefix": "NG", "sector": "Energy"},
    "Corn": {"prefix": "C ", "sector": "Agriculture"},
    "Soybeans": {"prefix": "S ", "sector": "Agriculture"},
}

_NON_CONTRACT_COLUMNS = {"id", "index", "datetime", "date", "Date", "Timestamp", "trade_date"}


def _contract_sort_value(label: str) -> float:
    text_label = str(label).strip()
    month_match = re.search(r"\bMonth\s+(\d+)\b", text_label, flags=re.IGNORECASE)
    if month_match:
        return float(month_match.group(1))

    ticker_match = re.search(r"([A-Z]+\s?)(\d+)\s+Comdty", text_label, flags=re.IGNORECASE)
    if ticker_match:
        return float(ticker_match.group(2))

    return 999.0


def _front_contract_ticker(commodity: str) -> str:
    prefix = str(_COMMODITIES[commodity]["prefix"])
    if prefix.endswith(" "):
        return f"{prefix.strip()} 1 Comdty"
    return f"{prefix}1 Comdty"


class CommodityCurveHubAdapter:
    asset_class = "commodity"
    capabilities = HubAssetCapabilities(
        supports_members=False,
        supports_status=False,
        supports_refresh=True,
    )

    def __init__(self, today_fn: Callable[[], date] | None = None):
        self._today_fn = today_fn or date.today

    def list_records(self) -> list[HubRecord]:
        records: list[HubRecord] = []
        for commodity, meta in _COMMODITIES.items():
            snapshots = self._snapshot_count(commodity)
            sector = str(meta["sector"])
            records.append(
                HubRecord(
                    asset_class=self.asset_class,
                    structure_key=commodity,
                    label=commodity,
                    filters={
                        "region": "Other",
                        "currency": sector,
                        "curve_type": "Commodity Future",
                        "bbg_ticker": _front_contract_ticker(commodity),
                        "name": commodity,
                        "snapshots": snapshots,
                        "preload": False,
                        "refresh_priority": 999,
                    },
                    detail_text=f"{sector} | {snapshots} snapshots | {_front_contract_ticker(commodity)}",
                )
            )
        return records

    def load_dates(self, structure_key: str) -> list[date]:
        df = self._load_dates_frame(structure_key)
        if df.empty or "as_of_date" not in df.columns:
            return []
        values = pd.to_datetime(df["as_of_date"], errors="coerce").dropna()
        dates = [value.date() for value in values]
        return dates

    def load_snapshot(
        self,
        structure_key: str,
        as_of_date: date,
        options: dict[str, Any] | None = None,
    ) -> HubSnapshot | None:
        df = self._load_curve_frame(structure_key, as_of_date)
        points = self._curve_points_from_frame(df)
        if not points:
            return None

        labels, x_points, y_points = zip(*points)
        return HubSnapshot(
            asset_class=self.asset_class,
            structure_key=structure_key,
            label=structure_key,
            as_of_date=as_of_date,
            x_points=list(x_points),
            y_points=list(y_points),
            point_labels=list(labels),
            series_name="Futures Price",
            meta={
                "commodity": structure_key,
                "source": "commodity_curve",
                "front_contract": _front_contract_ticker(structure_key),
            },
        )

    def refresh(
        self,
        structure_keys: list[str],
        lookback_years: int = 1,
        options: dict[str, Any] | None = None,
    ) -> list[str]:
        try:
            from scripts.update_commodity_data import fetch_and_store_data

            fetch_and_store_data()
        except Exception:
            return []

        wanted = {str(key) for key in structure_keys}
        return [commodity for commodity in _COMMODITIES if commodity in wanted]

    def _snapshot_count(self, commodity: str) -> int:
        try:
            return len(self._load_dates_frame(commodity))
        except DataUnavailableError:
            return 0

    def _load_dates_frame(self, commodity: str) -> pd.DataFrame:
        return unified_dao.datasets.load(
            "curves.dates",
            filters={"curve_key": commodity},
        ).require_usable()

    def _load_curve_frame(self, commodity: str, as_of_date: date) -> pd.DataFrame:
        db_frame = self._load_db_curve_frame(commodity, as_of_date)
        if not db_frame.empty:
            return db_frame
        return FuturesCurvePricer().get_futures_curve(commodity, as_of_date)

    def _load_db_curve_frame(self, commodity: str, as_of_date: date) -> pd.DataFrame:
        try:
            frame = unified_dao.datasets.load(
                "curves.snapshot",
                filters={"curve_key": commodity, "as_of_date": as_of_date},
            ).require_usable()
        except DataUnavailableError:
            return pd.DataFrame()
        if "tenor_rates" not in frame.columns or frame.empty:
            return frame
        value = frame.iloc[0]["tenor_rates"]
        if isinstance(value, str):
            value = json.loads(value)
        if not isinstance(value, dict):
            raise ValueError("curves.snapshot tenor_rates must be a mapping")
        return pd.DataFrame([value])

    def _curve_points_from_frame(self, df: pd.DataFrame) -> list[tuple[str, float, float]]:
        if df.empty:
            return []

        if {"Contract", "Price"}.issubset(df.columns):
            curve_df = df[["Contract", "Price"]].copy()
            contract_sort = curve_df["Contract"].map(_contract_sort_value)
            if (contract_sort < 999.0).any():
                curve_df["x_value"] = contract_sort
            elif "Month_Offset" in df.columns:
                curve_df["x_value"] = pd.to_numeric(df["Month_Offset"], errors="coerce") + 1
            else:
                curve_df["x_value"] = contract_sort
            curve_df["Price"] = pd.to_numeric(curve_df["Price"], errors="coerce")
            curve_df = curve_df.dropna(subset=["Contract", "Price", "x_value"])
            curve_df = curve_df.sort_values(["x_value", "Contract"])
            return [
                (str(row["Contract"]), float(row["x_value"]), float(row["Price"]))
                for _, row in curve_df.iterrows()
            ]

        row = df.iloc[0]
        points: list[tuple[str, float, float]] = []
        for column, value in row.items():
            if column in _NON_CONTRACT_COLUMNS:
                continue
            numeric_value = pd.to_numeric(value, errors="coerce")
            if pd.isna(numeric_value):
                continue
            points.append((str(column), _contract_sort_value(str(column)), float(numeric_value)))
        return sorted(points, key=lambda item: (item[1], item[0]))

