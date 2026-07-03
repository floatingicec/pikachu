from __future__ import annotations

from datetime import date
import re
from typing import Any

import pandas as pd
import streamlit as st
from sqlalchemy import text

from src.dashboard.curve_hub_models import HubAssetCapabilities, HubRecord, HubSnapshot
from src.dashboard.curve_hub_renderers import (
    render_snapshot_chart,
    render_snapshot_meta,
    render_snapshot_table,
)
from src.dashboard.utils import get_engine


_G10_CURRENCIES = {"USD", "EUR", "JPY", "GBP", "CHF", "AUD", "NZD", "CAD", "NOK", "SEK"}
_ASIA_CURRENCIES = {"CNH", "CNY", "HKD", "SGD", "KRW", "INR", "IDR", "MYR", "PHP", "THB", "TWD"}
_LATAM_CURRENCIES = {"BRL", "MXN", "CLP", "COP", "PEN"}
_EMEA_CURRENCIES = {"ZAR", "TRY", "ILS", "PLN", "HUF", "CZK"}
_SUPPORTED_PAIRS = (
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "USDCHF",
    "AUDUSD",
    "NZDUSD",
    "USDCAD",
    "USDCNH",
    "USDMXN",
    "USDZAR",
    "USDBRL",
    "USDSGD",
    "USDINR",
    "USDKRW",
    "USDTWD",
    "USDTRY",
    "USDNOK",
    "USDSEK",
    "USDPLN",
    "USDCNY",
    "USDHKD",
    "USDHUF",
    "USDCZK",
    "USDRON",
    "USDILS",
    "USDCOP",
    "USDCLP",
    "USDPEN",
    "USDARS",
    "USDTHB",
    "USDIDR",
    "USDMYR",
    "USDPHP",
)


def _forward_tenor_years(tenor: str) -> float:
    label = str(tenor).strip().upper()
    cash_tenors = {"ON": 0.0, "TN": 1 / 365, "SN": 2 / 365}
    if label in cash_tenors:
        return cash_tenors[label]

    match = re.fullmatch(r"(\d+(?:\.\d+)?)([DWMY])", label)
    if not match:
        return 999.0

    number = float(match.group(1))
    unit = match.group(2)
    if unit == "D":
        return number / 365
    if unit == "W":
        return number / 52
    if unit == "M":
        return number / 12
    return number


def _focus_currency(pair: str) -> str:
    pair = str(pair).strip().upper()
    if len(pair) >= 6:
        base = pair[:3]
        quote = pair[3:6]
        if base == "USD":
            return quote
        if quote == "USD":
            return base
        return base
    return pair


def _currency_region(currency: str) -> str:
    ccy = str(currency).strip().upper()
    if ccy in _G10_CURRENCIES:
        return "G10"
    if ccy in _ASIA_CURRENCIES:
        return "Asia"
    if ccy in _LATAM_CURRENCIES:
        return "LatAm"
    if ccy in _EMEA_CURRENCIES:
        return "EMEA"
    return "Other"


class FxForwardsCurveHubAdapter:
    asset_class = "fx_forwards"
    capabilities = HubAssetCapabilities(
        supports_members=False,
        supports_status=False,
        supports_refresh=True,
    )

    def list_records(self) -> list[HubRecord]:
        df = self._load_records_frame()
        db_rows: dict[str, dict[str, Any]] = {}
        if not df.empty and "pair" in df.columns:
            for _, row in df.iterrows():
                db_rows[str(row["pair"]).strip().upper()] = dict(row)

        records: list[HubRecord] = []
        pair_universe = sorted(set(_SUPPORTED_PAIRS).union(db_rows.keys()))
        for pair in pair_universe:
            row = db_rows.get(pair, {})
            currency = _focus_currency(pair)
            snapshots = int(row.get("snapshots", 0) or 0)
            latest = row.get("latest_date")
            latest_text = pd.to_datetime(latest).date().isoformat() if pd.notna(latest) else "none"
            records.append(
                HubRecord(
                    asset_class=self.asset_class,
                    structure_key=pair,
                    label=pair,
                    filters={
                        "region": _currency_region(currency),
                        "currency": currency,
                        "curve_type": "FX Forward",
                        "bbg_ticker": f"{pair} Curncy",
                        "name": pair,
                        "snapshots": snapshots,
                        "preload": False,
                        "refresh_priority": 999,
                    },
                    detail_text=f"{_currency_region(currency)} | {snapshots} snapshots | latest {latest_text}",
                )
            )
        return records

    def load_dates(self, structure_key: str) -> list[date]:
        df = self._load_dates_frame(structure_key)
        if df.empty or "as_of_date" not in df.columns:
            return []
        dates = pd.to_datetime(df["as_of_date"], errors="coerce").dropna()
        return [value.date() for value in dates]

    def load_snapshot(
        self,
        structure_key: str,
        as_of_date: date,
        options: dict[str, Any] | None = None,
    ) -> HubSnapshot | None:
        metric = (options or {}).get("metric", "forward_rate")
        metric = "forward_points" if metric == "forward_points" else "forward_rate"
        df = self._normalize_pair_frame(self._load_pair_frame(structure_key, as_of_date))
        if df.empty:
            return None

        value_column = metric
        if value_column not in df.columns:
            return None

        curve_df = df[["tenor", value_column]].copy()
        curve_df[value_column] = pd.to_numeric(curve_df[value_column], errors="coerce")
        curve_df = curve_df.dropna(subset=["tenor", value_column])
        if curve_df.empty:
            return None
        curve_df["tenor_years"] = curve_df["tenor"].map(_forward_tenor_years)
        curve_df = curve_df.sort_values(["tenor_years", "tenor"])

        series_name = "Forward Points" if metric == "forward_points" else "Forward Rate"
        return HubSnapshot(
            asset_class=self.asset_class,
            structure_key=structure_key,
            label=structure_key,
            as_of_date=as_of_date,
            x_points=curve_df["tenor_years"].astype(float).tolist(),
            y_points=curve_df[value_column].astype(float).tolist(),
            point_labels=curve_df["tenor"].astype(str).tolist(),
            series_name=series_name,
            meta={
                "pair": structure_key,
                "currency": _focus_currency(structure_key),
                "metric": metric,
                "source": "fx_forwards",
            },
        )

    def refresh(
        self,
        structure_keys: list[str],
        lookback_years: int = 1,
        options: dict[str, Any] | None = None,
    ) -> list[str]:
        try:
            from scripts.populate_ir_fx import populate_fx_forwards

            df = populate_fx_forwards()
        except Exception:
            return []

        if df is None or getattr(df, "empty", True) or "pair" not in df.columns:
            return []
        refreshed_pairs = {str(pair).upper() for pair in df["pair"].dropna().unique()}
        wanted = {str(key).upper() for key in structure_keys}
        return sorted(refreshed_pairs.intersection(wanted))

    def render_view(
        self,
        selected_key: str,
        date_options: dict[str, date],
        selected_date_str: str,
    ) -> None:
        metric = st.selectbox(
            "Metric",
            options=["forward_rate", "forward_points"],
            format_func=lambda value: "Forward Rate" if value == "forward_rate" else "Forward Points",
            key=f"curve_hub_fx_metric_{selected_key}",
        )
        snapshot = self.load_snapshot(selected_key, date_options[selected_date_str], {"metric": metric})
        if not snapshot:
            st.warning("No FX forward data for this combination.")
            return

        render_snapshot_meta(snapshot)
        render_snapshot_table(snapshot)
        render_snapshot_chart(snapshot)

    def render_refresh(
        self,
        selected_record: dict[str, Any],
        filtered_records: list[dict[str, Any]],
        all_records: list[dict[str, Any]],
    ) -> None:
        st.markdown("### Refresh")
        st.caption("Refresh FX forward curves from the FX forward population workflow.")
        scope = st.selectbox(
            "Refresh scope",
            ["Selected curve", "Filtered set"],
            key="curve_hub_fx_refresh_scope",
        )
        refresh_keys = (
            [selected_record["curve_key"]]
            if scope == "Selected curve"
            else [record["curve_key"] for record in filtered_records]
        )
        st.caption(f"{len(refresh_keys)} pair(s) selected for refresh.")
        if refresh_keys:
            st.code(", ".join(refresh_keys[:20]), language="text")

        if st.button("Refresh FX Forwards", type="primary", key="curve_hub_fx_refresh_btn"):
            with st.spinner(f"Refreshing {len(refresh_keys)} FX forward pair(s)..."):
                refreshed = self.refresh(refresh_keys)
            if refreshed:
                st.success(f"Refreshed: {', '.join(refreshed)}")
                st.rerun()
            else:
                st.info("No FX forward rows were refreshed.")

    def _schema_columns(self) -> set[str]:
        try:
            engine = get_engine("riskv")
            with engine.connect() as conn:
                result = conn.execute(text("SHOW COLUMNS FROM fx_forwards"))
                return {str(row[0]) for row in result}
        except Exception:
            return set()

    def _date_column(self) -> str | None:
        columns = self._schema_columns()
        if not columns:
            return "val_date"
        if "val_date" in columns:
            return "val_date"
        if "quote_date" in columns:
            return "quote_date"
        return None

    def _load_records_frame(self) -> pd.DataFrame:
        date_column = self._date_column()
        if not date_column:
            return pd.DataFrame()
        try:
            query = text(
                f"""
                SELECT pair, COUNT(DISTINCT `{date_column}`) AS snapshots, MAX(`{date_column}`) AS latest_date
                FROM fx_forwards
                GROUP BY pair
                """
            )
            return pd.read_sql(query, get_engine("riskv"))
        except Exception:
            return pd.DataFrame()

    def _load_dates_frame(self, pair: str) -> pd.DataFrame:
        date_column = self._date_column()
        if not date_column:
            return pd.DataFrame()
        try:
            query = text(
                f"""
                SELECT DISTINCT `{date_column}` AS as_of_date
                FROM fx_forwards
                WHERE pair = :pair
                ORDER BY `{date_column}` DESC
                """
            )
            return pd.read_sql(query, get_engine("riskv"), params={"pair": pair})
        except Exception:
            return pd.DataFrame()

    def _load_pair_frame(self, pair: str, as_of_date: date) -> pd.DataFrame:
        date_column = self._date_column()
        if not date_column:
            return pd.DataFrame()
        try:
            query = text(
                f"""
                SELECT *
                FROM fx_forwards
                WHERE pair = :pair AND `{date_column}` = :as_of_date
                """
            )
            return pd.read_sql(
                query,
                get_engine("riskv"),
                params={"pair": pair, "as_of_date": as_of_date},
            )
        except Exception:
            return pd.DataFrame()

    def _normalize_pair_frame(self, df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df
        normalized = df.copy()
        if "forward_points" not in normalized.columns and "fwd_points" in normalized.columns:
            normalized["forward_points"] = normalized["fwd_points"]
        if "forward_rate" not in normalized.columns and "outright" in normalized.columns:
            normalized["forward_rate"] = normalized["outright"]
        return normalized
