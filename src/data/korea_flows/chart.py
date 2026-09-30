"""Shared normalization for the Korea foreign-flow chart."""

from __future__ import annotations

import pandas as pd


def prepare_krx_flow_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Normalize KRX cash-flow records into KRW billions and raw KRW."""
    if frame.empty:
        return pd.DataFrame(columns=["trade_date", "flow_krw_bn", "flow_krw"])

    date_col = next((name for name in ("trade_date", "date") if name in frame.columns), None)
    value_col = next(
        (name for name in ("foreign_net_flow", "foreign_cash_krw") if name in frame.columns),
        None,
    )
    if date_col is None or value_col is None:
        return pd.DataFrame(columns=["trade_date", "flow_krw_bn", "flow_krw"])

    normalized = pd.DataFrame(
        {
            "trade_date": pd.to_datetime(frame[date_col], errors="coerce").dt.normalize(),
            "flow_value": pd.to_numeric(frame[value_col], errors="coerce"),
        }
    ).dropna(subset=["trade_date", "flow_value"])
    if normalized.empty:
        return pd.DataFrame(columns=["trade_date", "flow_krw_bn", "flow_krw"])

    raw_values = normalized["flow_value"]
    # Cached values are already in KRW billions. Canonical provider values are
    # raw KRW and are converted to the same display unit for the chart.
    if value_col == "foreign_cash_krw" or raw_values.abs().max() < 100_000_000:
        normalized["flow_krw_bn"] = raw_values
        normalized["flow_krw"] = raw_values * 1_000_000_000
    else:
        normalized["flow_krw"] = raw_values
        normalized["flow_krw_bn"] = raw_values / 1_000_000_000

    return (
        normalized.drop(columns=["flow_value"])
        .drop_duplicates(subset=["trade_date"], keep="last")
        .sort_values("trade_date")
        .reset_index(drop=True)
    )


def prepare_seibro_flow_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Normalize SEIBRO settlement rows into a signed daily outbound series.

    Positive means net purchases of overseas securities (cash leaving Korea);
    negative means net sales/repatriation. This deliberately preserves the
    sign instead of applying abs to gross settlement amounts.
    """
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["trade_date", "outbound_net_flow"])

    date_col = next((name for name in ("trade_date", "date") if name in frame.columns), None)
    value_col = next(
        (name for name in ("outbound_net_flow", "net_outbound_flow", "net_flow") if name in frame.columns),
        None,
    )
    if date_col is None or value_col is None:
        return pd.DataFrame(columns=["trade_date", "outbound_net_flow"])

    normalized = pd.DataFrame(
        {
            "trade_date": pd.to_datetime(frame[date_col], errors="coerce").dt.normalize(),
            "outbound_net_flow": pd.to_numeric(frame[value_col], errors="coerce"),
        }
    ).dropna()
    return normalized

def prepare_nps_flow_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Normalize NPS portfolio flow records."""
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["trade_date", "flow_krw_bn"])
    
    # Standardize column names
    frame = frame.rename(columns={"date": "trade_date", "net_outflow": "flow_krw_bn"})
    return frame[["trade_date", "flow_krw_bn"]].dropna()

