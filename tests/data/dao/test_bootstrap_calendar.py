"""Tests for the deployment trading-calendar adapter."""

from datetime import date

import pandas as pd

from src.data.access.bootstrap import _business_calendar
from src.data.access.requests import HistoryRequest


def test_thai_currency_calendar_excludes_thailand_market_holidays():
    request = HistoryRequest(
        symbols=("THB Curncy", "EUR Curncy"),
        start=date(2026, 7, 27),
        end=date(2026, 7, 31),
    )

    calendars = _business_calendar(request, object())

    assert pd.Timestamp("2026-07-28") not in calendars["THB Curncy"]
    assert pd.Timestamp("2026-07-29") not in calendars["THB Curncy"]
    assert pd.Timestamp("2026-07-28") in calendars["EUR Curncy"]
    assert pd.Timestamp("2026-07-29") in calendars["EUR Curncy"]
