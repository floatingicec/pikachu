from __future__ import annotations
"""
cb_policy_monitor.py — Central Bank Policy Divergence Monitor

Computes central bank policy rate expectations, OIS-implied rate paths,
real yield differentials, and a policy divergence index using SQL data
+ web-sourced rate probabilities (no Bloomberg dependency).

Data sources
-----------
- ``ir_swaps``: USD OIS swap rates (2Y-30Y) for implied rate path
- ``ir_curves``: Government bond yields per currency for global comparison
- ``daily_prices``: US Treasury yields and breakeven inflation rates
- Hard-coded FedWatch probabilities from prediction market aggregation
"""

import logging
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.data import dao

logger = logging.getLogger(__name__)


# ── Current Fed policy snapshot (web-sourced, updated periodically) ─────────
# ── Tenor metadata for curve display ────────────────────────────────────────
SWAP_TENOR_ORDER = ["2Y", "5Y", "10Y", "30Y"]
SWAP_TENOR_LABELS = {"2Y": "2Y", "5Y": "5Y", "10Y": "10Y", "30Y": "30Y"}

CB_METADATA = {
    "USD": {"name": "Federal Reserve", "code": "FOMC", "currency": "USD"},
    "CNY": {"name": "People's Bank of China", "code": "PBOC", "currency": "CNY"},
}


def fetch_ois_curve(days: int = 365) -> pd.DataFrame:
    """Fetch USD OIS swap rates from ir_swaps as a proxy for rate path.

    Returns a DataFrame with columns: quote_date, 2Y, 5Y, 10Y, 30Y.
    Data only goes to 2023-06-30 — useful for historical context.
    """
    min_date = date.today() - timedelta(days=days)
    df = dao.datasets.load(
        "rates.ois.history",
        filters={"ccy": "USD", "start_date": min_date},
    ).require_usable()

    pivot = df.pivot_table(
        index="quote_date", columns="tenor", values="rate", aggfunc="last",
    ).sort_index()

    # Keep only standard tenors in order
    available = [t for t in SWAP_TENOR_ORDER if t in pivot.columns]
    if not available:
        return pd.DataFrame()

    return pivot[available].ffill()


def fetch_government_yields(days: int = 365) -> pd.DataFrame:
    """Fetch government bond yields per currency from ir_curves.

    Returns a DataFrame with columns: curve_date, ccy, 2Y, 5Y, 10Y.
    """
    min_date = date.today() - timedelta(days=days)
    df = dao.datasets.load(
        "rates.government_yields.history",
        filters={"start_date": min_date},
    ).require_usable()

    # Multi-index pivot: (curve_date, ccy) -> tenors
    df["key"] = df["ccy"] + "_" + df["tenor"]
    pivot = df.pivot_table(
        index="curve_date", columns="key", values="discount_factor", aggfunc="last",
    ).sort_index().ffill()

    return pivot


def fetch_breakeven_rates(days: int = 365) -> pd.DataFrame:
    """Fetch US breakeven inflation rates from daily_prices.

    Returns DataFrame with columns: trade_date, 2Y BE, 5Y BE, 10Y BE, 30Y BE.
    """
    symbols = (
        "USGGBE02 Index",
        "USGGBE05 Index",
        "USGGBE10 Index",
        "USGGBE30 Index",
    )
    df = dao.market.history(
        symbols=symbols,
        start=date.today() - timedelta(days=days),
        end=date.today(),
        fields=("close_price",),
    ).require_usable()

    rename = {
        "USGGBE02 Index": "2Y",
        "USGGBE05 Index": "5Y",
        "USGGBE10 Index": "10Y",
        "USGGBE30 Index": "30Y",
    }

    if {"trade_date", "symbol", "close_price"}.issubset(df.columns):
        df["close_price"] = pd.to_numeric(df["close_price"], errors="coerce")
        pivot = df.pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="last",
        ).sort_index().ffill()
    else:
        pivot = df.apply(pd.to_numeric, errors="coerce").ffill()

    available_renames = {k: v for k, v in rename.items() if k in pivot.columns}
    pivot = pivot.rename(columns=available_renames)
    cols = [v for v in rename.values() if v in pivot.columns]
    return pivot[cols] if cols else pivot


def compute_real_yields(
    yields_df: pd.DataFrame,
    be_df: pd.DataFrame,
) -> pd.DataFrame:
    """Compute USD real yields = nominal yield - breakeven inflation.

    Both DataFrames should be date-indexed with '2Y', '5Y', '10Y', '30Y' columns.
    Returns DataFrame with same structure containing real yields (%).
    """
    common_dates = yields_df.index.intersection(be_df.index)
    if common_dates.empty:
        return pd.DataFrame()

    real = yields_df.loc[common_dates] - be_df.loc[common_dates]
    return real


def compute_policy_divergence_index(yields_pivot: pd.DataFrame) -> pd.DataFrame:
    """Compute cross-currency policy divergence index.

    For each date, measures the dispersion (std dev) of 2Y yields
    across available currencies.

    Returns DataFrame with columns: date, divergence_2Y, divergence_5Y, divergence_10Y.
    """
    # Extract columns by currency and tenor
    ccy_2y = [c for c in yields_pivot.columns if c.endswith("_2Y")]
    ccy_5y = [c for c in yields_pivot.columns if c.endswith("_5Y")]
    ccy_10y = [c for c in yields_pivot.columns if c.endswith("_10Y")]

    rows = []
    for dt in yields_pivot.index:
        row = {"date": dt}
        if ccy_2y:
            vals = yields_pivot.loc[dt, ccy_2y].dropna()
            row["divergence_2Y"] = round(float(vals.std()), 4) if len(vals) >= 2 else 0.0
        if ccy_5y:
            vals = yields_pivot.loc[dt, ccy_5y].dropna()
            row["divergence_5Y"] = round(float(vals.std()), 4) if len(vals) >= 2 else 0.0
        if ccy_10y:
            vals = yields_pivot.loc[dt, ccy_10y].dropna()
            row["divergence_10Y"] = round(float(vals.std()), 4) if len(vals) >= 2 else 0.0
        rows.append(row)

    return pd.DataFrame(rows).set_index("date")


def get_fed_rate_snapshot() -> Dict[str, object]:
    """Return the latest versioned Fed policy snapshot."""
    frame = dao.datasets.load(
        "macro.central_bank_policy.latest",
        filters={"central_bank": "FED"},
    ).require_usable()
    return frame.iloc[0].dropna().to_dict()


def get_latest_yield_comparison() -> pd.DataFrame:
    """Return the latest 2Y yield across all available currencies.

    Returns DataFrame with: ccy, yield_2Y, label, code.
    """
    df = dao.datasets.load(
        "rates.government_yields.latest",
        filters={"tenor": "2Y"},
    ).require_usable()

    df["label"] = df["ccy"].map(lambda c: CB_METADATA.get(c, {}).get("name", c))
    df["code"] = df["ccy"].map(lambda c: CB_METADATA.get(c, {}).get("code", c))
    df = df.rename(columns={"discount_factor": "yield_2Y_pct"})
    return df[["ccy", "yield_2Y_pct", "label", "code"]]


class CBPolicyMonitor:
    """High-level interface for the Central Bank Policy Divergence system."""

    def __init__(self) -> None:
        self._cache: Dict[str, object] = {}

    def refresh(self) -> None:
        """Fetch all data fresh from SQL."""
        self._cache["fed_snapshot"] = get_fed_rate_snapshot()
        self._cache["ois_curve"] = fetch_ois_curve()
        self._cache["govt_yields"] = fetch_government_yields()
        self._cache["breakeven"] = fetch_breakeven_rates()
        self._cache["yield_comparison"] = get_latest_yield_comparison()

        # Real yields (USD only since only USD has breakeven data)
        yields_df = self._cache.get("govt_yields")
        be_df = self._cache.get("breakeven")
        if isinstance(yields_df, pd.DataFrame) and isinstance(be_df, pd.DataFrame):
            # Extract USD columns
            usd_cols = [c for c in yields_df.columns if c.startswith("USD_")]
            if usd_cols:
                usd_rename = {c: c.replace("USD_", "") for c in usd_cols}
                usd_yields = yields_df[usd_cols].rename(columns=usd_rename)
                self._cache["real_yields"] = compute_real_yields(usd_yields, be_df)
            else:
                self._cache["real_yields"] = pd.DataFrame()
        else:
            self._cache["real_yields"] = pd.DataFrame()

        # Policy divergence index
        self._cache["divergence"] = compute_policy_divergence_index(
            yields_df if isinstance(yields_df, pd.DataFrame) else pd.DataFrame()
        )

    def get_fed_snapshot(self) -> Dict[str, object]:
        if "fed_snapshot" not in self._cache:
            self.refresh()
        return self._cache.get("fed_snapshot", {})

    def get_ois_curve(self) -> pd.DataFrame:
        if "ois_curve" not in self._cache:
            self.refresh()
        return self._cache.get("ois_curve", pd.DataFrame())

    def get_govt_yields(self) -> pd.DataFrame:
        if "govt_yields" not in self._cache:
            self.refresh()
        return self._cache.get("govt_yields", pd.DataFrame())

    def get_breakeven(self) -> pd.DataFrame:
        if "breakeven" not in self._cache:
            self.refresh()
        return self._cache.get("breakeven", pd.DataFrame())

    def get_real_yields(self) -> pd.DataFrame:
        if "real_yields" not in self._cache:
            self.refresh()
        return self._cache.get("real_yields", pd.DataFrame())

    def get_divergence(self) -> pd.DataFrame:
        if "divergence" not in self._cache:
            self.refresh()
        return self._cache.get("divergence", pd.DataFrame())

    def get_yield_comparison(self) -> pd.DataFrame:
        if "yield_comparison" not in self._cache:
            self.refresh()
        return self._cache.get("yield_comparison", pd.DataFrame())
