from types import SimpleNamespace

import pandas as pd
import pytest

from src.strategies.central_bank_nlp import (
    get_central_bank_sentiment,
    get_rolling_sentiment_timeseries,
    load_central_bank_communications,
)


class _Result:
    def __init__(self, data=None, error=None):
        self._data = data
        self._error = error

    def require_usable(self):
        if self._error is not None:
            raise self._error
        return self._data


def _communications():
    return pd.DataFrame(
        [
            {
                "Date": pd.Timestamp("2026-07-01"),
                "Bank": "Fed",
                "Speaker": "FOMC",
                "Score": 0.6,
                "Sentiment": "Hawkish",
                "Key_Phrase": "Inflation remains elevated.",
            },
            {
                "Date": pd.Timestamp("2026-07-02"),
                "Bank": "ECB",
                "Speaker": "President",
                "Score": -0.4,
                "Sentiment": "Dovish",
                "Key_Phrase": "Risks have moderated.",
            },
        ]
    )


def test_communications_load_once_from_typed_dao_dataset():
    calls = []
    fake = SimpleNamespace(
        datasets=SimpleNamespace(
            load=lambda dataset_id, **kwargs: (
                calls.append((dataset_id, kwargs)) or _Result(_communications())
            )
        )
    )

    frame = load_central_bank_communications(lookback_days=365, data_access=fake)

    assert len(frame) == 2
    assert calls[0][0] == "macro.central_bank_communications.history"
    assert set(calls[0][1]["filters"]) == {"start_date", "end_date"}


def test_sentiment_views_derive_from_one_governed_frame():
    communications = _communications()

    latest = get_central_bank_sentiment(communications=communications)
    rolling = get_rolling_sentiment_timeseries(communications=communications)

    assert latest.iloc[0]["Bank"] == "ECB"
    assert rolling.loc[pd.Timestamp("2026-07-01"), "Fed_Sentiment"] == 0.6
    assert rolling.loc[pd.Timestamp("2026-07-02"), "ECB_Sentiment"] == -0.4


def test_missing_communications_raise_instead_of_static_statement_fallback():
    fake = SimpleNamespace(
        datasets=SimpleNamespace(
            load=lambda *_args, **_kwargs: _Result(
                error=RuntimeError("communications unavailable")
            )
        )
    )

    with pytest.raises(RuntimeError, match="communications unavailable"):
        load_central_bank_communications(data_access=fake)
