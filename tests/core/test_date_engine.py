# -*- coding: utf-8 -*-
import datetime as dt
import pytest
from src.core.date_engine import (
    is_business_day,
    business_day_offset,
    business_day_count,
    prev_business_date,
    next_business_date,
    RelativeDate
)

def test_is_business_day_basic():
    # 2026-07-27 is Monday (business day)
    monday = dt.date(2026, 7, 27)
    # 2026-07-26 is Sunday (weekend)
    sunday = dt.date(2026, 7, 26)

    assert is_business_day(monday) == True
    assert is_business_day(sunday) == False

def test_is_business_day_holidays():
    # Christmas 2026-12-25 (Friday) under US calendar
    xmas = dt.date(2026, 12, 25)
    assert is_business_day(xmas, calendars=["US"]) == False

def test_business_day_offset():
    # 2026-07-24 is Friday
    fri = dt.date(2026, 7, 24)
    # +1 business day should be Monday 2026-07-27
    next_b = business_day_offset(fri, 1)
    assert next_b == dt.date(2026, 7, 27)

    # -1 business day from Monday should be Friday
    mon = dt.date(2026, 7, 27)
    prev_b = business_day_offset(mon, -1)
    assert prev_b == dt.date(2026, 7, 24)

def test_business_day_count():
    fri = dt.date(2026, 7, 24)
    mon = dt.date(2026, 7, 27)
    count = business_day_count(fri, mon)
    assert count == 1

def test_relative_date_rules():
    base = dt.date(2026, 7, 24)  # Friday
    
    rd_1d = RelativeDate("-1d")
    assert rd_1d.apply_rule(base) == dt.date(2026, 7, 23)

    rd_1b = RelativeDate("+1b")
    assert rd_1b.apply_rule(base) == dt.date(2026, 7, 27)

    rd_composite = RelativeDate("1m+2b")
    # 2026-07-24 + 1m = 2026-08-24 (Monday), + 2b = 2026-08-26 (Wednesday)
    assert rd_composite.apply_rule(base) == dt.date(2026, 8, 26)

def test_prev_next_business_date():
    fri = dt.date(2026, 7, 24)
    assert next_business_date(fri) == dt.date(2026, 7, 27)
    mon = dt.date(2026, 7, 27)
    assert prev_business_date(mon) == dt.date(2026, 7, 24)

def test_relative_datetime_intraday_rules():
    from src.core.date_engine import RelativeDateTime
    base = dt.datetime(2026, 7, 28, 9, 0, 0)  # Tuesday 09:00:00

    # 35 minutes after
    rd_35m = RelativeDate("35minutes after")
    assert rd_35m.apply_rule(base) == dt.datetime(2026, 7, 28, 9, 35, 0)

    # 2 hours before
    rd_2h = RelativeDateTime("2 hours before")
    assert rd_2h.apply_rule(base) == dt.datetime(2026, 7, 28, 7, 0, 0)

    # Composite: -1d +35min
    rd_comp = RelativeDateTime("35 minutes after -1d")
    assert rd_comp.apply_rule(base) == dt.datetime(2026, 7, 27, 9, 35, 0)

    # Time pin @14:30
    rd_pin = RelativeDateTime("@14:30")
    assert rd_pin.apply_rule(base) == dt.datetime(2026, 7, 28, 14, 30, 0)

