"""Central-bank communication sentiment derived from governed DAO records."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from src.data import dao, unified_dao


_DISPLAY_COLUMNS = (
    "Date",
    "Bank",
    "Speaker",
    "Score",
    "Sentiment",
    "Key_Phrase",
)


def load_central_bank_communications(
    lookback_days: int = 365,
    *,
    data_access=dao,
) -> pd.DataFrame:
    """Load a bounded, versioned communication history from the unified unified_dao."""
    if lookback_days < 1:
        raise ValueError("lookback_days must be positive")
    end_date = date.today()
    start_date = end_date - timedelta(days=lookback_days)
    frame = data_access.datasets.load(
        "macro.central_bank_communications.history",
        filters={"start_date": start_date, "end_date": end_date},
    ).require_usable()
    frame = frame.copy()
    missing = [column for column in _DISPLAY_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(
            "central-bank communication dataset is missing columns: "
            + ", ".join(missing)
        )
    frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce")
    frame["Score"] = pd.to_numeric(frame["Score"], errors="coerce")
    frame = frame.dropna(subset=["Date", "Bank", "Score"])
    if frame.empty:
        raise ValueError(
            "central-bank communication dataset has no complete observations"
        )
    return frame.sort_values(["Date", "Bank"]).reset_index(drop=True)


def get_central_bank_sentiment(
    *,
    communications: pd.DataFrame | None = None,
    data_access=dao,
) -> pd.DataFrame:
    """Return recent communication rows without scraping or static fallback."""
    frame = (
        load_central_bank_communications(data_access=data_access)
        if communications is None
        else communications.copy()
    )
    missing = [column for column in _DISPLAY_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(
            "central-bank communication dataset is missing columns: "
            + ", ".join(missing)
        )
    frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce")
    return (
        frame.loc[:, _DISPLAY_COLUMNS]
        .dropna(subset=["Date", "Bank", "Score"])
        .sort_values("Date", ascending=False)
        .reset_index(drop=True)
    )


def get_rolling_sentiment_timeseries(
    lookback_days: int = 365,
    *,
    communications: pd.DataFrame | None = None,
    data_access=dao,
) -> pd.DataFrame:
    """Pivot governed Fed/ECB communication scores into a daily time series."""
    frame = (
        load_central_bank_communications(
            lookback_days=lookback_days,
            data_access=data_access,
        )
        if communications is None
        else communications.copy()
    )
    required = {"Date", "Bank", "Score"}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(
            "central-bank communication dataset is missing columns: "
            + ", ".join(sorted(missing))
        )
    frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce").dt.normalize()
    frame["Score"] = pd.to_numeric(frame["Score"], errors="coerce")
    frame = frame.dropna(subset=["Date", "Bank", "Score"])
    bank_names = frame["Bank"].astype(str).str.strip().str.lower()
    frame = frame.assign(
        _series=bank_names.map(
            {
                "fed": "Fed_Sentiment",
                "federal reserve": "Fed_Sentiment",
                "fomc": "Fed_Sentiment",
                "ecb": "ECB_Sentiment",
                "european central bank": "ECB_Sentiment",
            }
        )
    ).dropna(subset=["_series"])
    if frame.empty:
        return pd.DataFrame(columns=["Fed_Sentiment", "ECB_Sentiment"])
    pivot = frame.pivot_table(
        index="Date",
        columns="_series",
        values="Score",
        aggfunc="last",
    ).sort_index()
    pivot.columns.name = None
    return pivot.reindex(columns=["Fed_Sentiment", "ECB_Sentiment"])

