"""Governed commodity inventory and supply/demand datasets."""

from __future__ import annotations

import datetime
from typing import Any

import pandas as pd

from src.data import dao, unified_dao


class CommodityFundamentals:
    def __init__(self, *, data_access=dao):
        self._dao = data_access
        self._unified_dao = getattr(data_access, "datasets", None) and data_access or unified_dao

    def get_inventory_data(
        self,
        commodity: str,
        source: str,
        weeks: int = 52,
    ) -> pd.DataFrame:
        if weeks < 1:
            raise ValueError("weeks must be positive")
        end_date = datetime.date.today()
        start_date = end_date - datetime.timedelta(weeks=weeks)
        frame = self._unified_dao.datasets.load(
            "commodities.inventory.history",
            filters={
                "commodity": commodity,
                "source": source,
                "start_date": start_date,
            },
        ).require_usable().copy()
        required = {"observation_date", "inventory"}
        missing = required.difference(frame.columns)
        if missing:
            raise RuntimeError(
                "Canonical commodity inventory is missing columns: "
                + ", ".join(sorted(missing))
            )
        frame["observation_date"] = pd.to_datetime(
            frame["observation_date"], errors="coerce"
        )
        frame["Inventory"] = pd.to_numeric(frame["inventory"], errors="coerce")
        frame = frame.dropna(subset=["observation_date", "Inventory"])
        if frame.empty:
            raise RuntimeError(
                f"No canonical {commodity} {source} inventory observations"
            )
        if "five_year_average" in frame.columns:
            frame["5Yr_Avg"] = pd.to_numeric(
                frame["five_year_average"], errors="coerce"
            )
        else:
            frame["5Yr_Avg"] = frame["Inventory"].rolling(
                window=min(260, max(12, len(frame))),
                min_periods=12,
            ).mean()
        return frame.set_index("observation_date").sort_index()

    def get_supply_demand_balance(
        self,
        commodity: str,
        year: int,
    ) -> dict[str, Any]:
        frame = self._unified_dao.datasets.load(
            "commodities.supply_demand.year",
            filters={"commodity": commodity, "year": int(year)},
        ).require_usable().copy()
        required = {"commodity", "year", "supply", "demand", "unit"}
        missing = required.difference(frame.columns)
        if missing or frame.empty:
            raise RuntimeError(
                "Canonical commodity balance is incomplete: "
                + ", ".join(sorted(missing))
            )
        row = frame.iloc[0]
        supply = float(row["supply"])
        demand = float(row["demand"])
        balance = (
            float(row["balance"])
            if "balance" in frame.columns and pd.notna(row["balance"])
            else supply - demand
        )
        return {
            "Commodity": str(row["commodity"]),
            "Year": int(row["year"]),
            "Supply": supply,
            "Demand": demand,
            "Balance": balance,
            "Unit": str(row["unit"]),
            "Status": "Deficit" if balance < 0 else "Surplus",
        }

