# -*- coding: utf-8 -*-
"""
GS Quant Market Dates & Business Day Engine for Pikachu Quant Analytics.
Inspired by gs_quant.datetime (Goldman Sachs Marquee SDK).

Provides:
- is_business_day
- business_day_offset
- business_day_count
- prev_business_date / next_business_date
- RelativeDate (GS-Quant style relative date rule parser)
"""

import datetime as dt
import re
import numpy as np
import pandas as pd
from typing import Union, List, Optional, Sequence

try:
    import gs_quant.datetime.date as gs_date
    import gs_quant.datetime.relative_date as gs_relative_date
    HAS_GS_QUANT = True
except ImportError:
    HAS_GS_QUANT = False

# ---------------------------------------------------------------------------
# Pre-defined Holiday Calendars (NYSE, LSE, HKEX, TSE, SSE, TARGET2)
# ---------------------------------------------------------------------------
# Common fixed / annual holidays for major financial centers (Month, Day)
HOLIDAYS_MAP = {
    "US": [(1, 1), (1, 15), (2, 19), (5, 27), (6, 19), (7, 4), (9, 2), (11, 28), (12, 25)],
    "NYSE": [(1, 1), (1, 15), (2, 19), (5, 27), (6, 19), (7, 4), (9, 2), (11, 28), (12, 25)],
    "UK": [(1, 1), (5, 6), (5, 27), (8, 26), (12, 25), (12, 26)],
    "LSE": [(1, 1), (5, 6), (5, 27), (8, 26), (12, 25), (12, 26)],
    "HK": [(1, 1), (2, 12), (2, 13), (3, 29), (4, 1), (4, 4), (5, 15), (7, 1), (10, 1), (10, 11), (12, 25), (12, 26)],
    "HKEX": [(1, 1), (2, 12), (2, 13), (3, 29), (4, 1), (4, 4), (5, 15), (7, 1), (10, 1), (10, 11), (12, 25), (12, 26)],
    "JP": [(1, 1), (1, 8), (2, 11), (2, 23), (3, 20), (4, 29), (5, 3), (5, 4), (5, 5), (7, 15), (8, 11), (9, 16), (9, 22), (10, 14), (11, 3), (11, 23)],
    "TSE": [(1, 1), (1, 8), (2, 11), (2, 23), (3, 20), (4, 29), (5, 3), (5, 4), (5, 5), (7, 15), (8, 11), (9, 16), (9, 22), (10, 14), (11, 3), (11, 23)],
    "CN": [(1, 1), (2, 10), (2, 11), (2, 12), (2, 13), (2, 14), (2, 15), (2, 16), (4, 4), (5, 1), (5, 2), (5, 3), (6, 10), (9, 16), (10, 1), (10, 2), (10, 3), (10, 4), (10, 7)],
    "SSE": [(1, 1), (2, 10), (2, 11), (2, 12), (2, 13), (2, 14), (2, 15), (2, 16), (4, 4), (5, 1), (5, 2), (5, 3), (6, 10), (9, 16), (10, 1), (10, 2), (10, 3), (10, 4), (10, 7)],
    "EU": [(1, 1), (3, 29), (4, 1), (5, 1), (12, 25), (12, 26)],
    "TARGET2": [(1, 1), (3, 29), (4, 1), (5, 1), (12, 25), (12, 26)],
}


def _get_holidays_dates(calendars: Sequence[str], years: Sequence[int]) -> List[np.datetime64]:
    """Generates numpy datetime64 array of holidays for specified calendars and year range."""
    holidays = set()
    for cal in calendars:
        cal_upper = cal.upper()
        if cal_upper in HOLIDAYS_MAP:
            for m, d in HOLIDAYS_MAP[cal_upper]:
                for y in years:
                    try:
                        holidays.add(np.datetime64(dt.date(y, m, d)))
                    except ValueError:
                        pass
    return sorted(list(holidays))


def _to_date(val: Union[str, dt.date, dt.datetime, np.datetime64, pd.Timestamp]) -> dt.date:
    """Helper to convert inputs to standard datetime.date."""
    if isinstance(val, dt.datetime):
        return val.date()
    elif isinstance(val, dt.date):
        return val
    elif isinstance(val, pd.Timestamp):
        return val.date()
    elif isinstance(val, np.datetime64):
        return pd.to_datetime(val).date()
    elif isinstance(val, str):
        return pd.to_datetime(val).date()
    raise TypeError(f"Cannot convert type {type(val)} to datetime.date")


# ---------------------------------------------------------------------------
# Business Day Calculations
# ---------------------------------------------------------------------------

def is_business_day(
    dates: Union[dt.date, str, Sequence[dt.date]],
    calendars: Sequence[str] = (),
    week_mask: Optional[str] = "1111100"
) -> Union[bool, List[bool]]:
    """
    Check if date(s) are business days according to week_mask and exchange calendars.
    Matches GS-Quant gs_quant.datetime.date.is_business_day signature.
    """
    if HAS_GS_QUANT and calendars:
        try:
            return gs_date.is_business_day(dates, calendars=calendars, week_mask=week_mask)
        except Exception:
            pass

    is_single = not isinstance(dates, (list, tuple, np.ndarray, pd.Series))
    date_list = [dates] if is_single else list(dates)
    parsed_dates = [_to_date(d) for d in date_list]

    years = list(set(d.year for d in parsed_dates))
    holidays = _get_holidays_dates(calendars, years)

    mask = week_mask or "1111100"
    busday_mask = np.is_busday(
        np.array(parsed_dates, dtype="datetime64[D]"),
        weekmask=mask,
        holidays=holidays
    )

    res = list(busday_mask.tolist())
    return res[0] if is_single else res


def business_day_offset(
    dates: Union[dt.date, str],
    offsets: int,
    roll: str = "modifiedfollowing",
    calendars: Sequence[str] = (),
    week_mask: Optional[str] = "1111100"
) -> dt.date:
    """
    Offset a date by N business days with ISDA rolling rules.
    Roll conventions: 'forward', 'backward', 'modifiedfollowing', 'raise'.
    """
    if HAS_GS_QUANT and calendars:
        try:
            return gs_date.business_day_offset(dates, offsets, roll=roll, calendars=calendars, week_mask=week_mask)
        except Exception:
            pass

    base_d = _to_date(dates)
    years = range(base_d.year - 2, base_d.year + 5)
    holidays = _get_holidays_dates(calendars, years)
    mask = week_mask or "1111100"

    roll_map = {
        "forward": "following",
        "backward": "preceding",
        "modifiedfollowing": "modifiedfollowing",
        "modifiedpreceding": "modifiedpreceding",
        "raise": "raise"
    }
    np_roll = roll_map.get(roll.lower(), "following")

    np_date = np.datetime64(base_d)
    res_np = np.busday_offset(np_date, offsets, roll=np_roll, weekmask=mask, holidays=holidays)
    return pd.to_datetime(res_np).date()


def business_day_count(
    begin_dates: Union[dt.date, str],
    end_dates: Union[dt.date, str],
    calendars: Sequence[str] = (),
    week_mask: Optional[str] = "1111100"
) -> int:
    """
    Calculates the number of business days between begin_date and end_date.
    """
    if HAS_GS_QUANT and calendars:
        try:
            return gs_date.business_day_count(begin_dates, end_dates, calendars=calendars, week_mask=week_mask)
        except Exception:
            pass

    b_date = _to_date(begin_dates)
    e_date = _to_date(end_dates)

    years = range(min(b_date.year, e_date.year), max(b_date.year, e_date.year) + 2)
    holidays = _get_holidays_dates(calendars, years)
    mask = week_mask or "1111100"

    return int(np.busday_count(
        np.datetime64(b_date),
        np.datetime64(e_date),
        weekmask=mask,
        holidays=holidays
    ))


def prev_business_date(
    dates: Optional[Union[dt.date, str]] = None,
    calendars: Sequence[str] = (),
    week_mask: Optional[str] = "1111100"
) -> dt.date:
    """Returns the previous business day from base date (default: today)."""
    target = _to_date(dates) if dates else dt.date.today()
    return business_day_offset(target, -1, roll="backward", calendars=calendars, week_mask=week_mask)


def next_business_date(
    dates: Optional[Union[dt.date, str]] = None,
    calendars: Sequence[str] = (),
    week_mask: Optional[str] = "1111100"
) -> dt.date:
    """Returns the next business day from base date (default: today)."""
    target = _to_date(dates) if dates else dt.date.today()
    return business_day_offset(target, 1, roll="forward", calendars=calendars, week_mask=week_mask)


def _to_datetime(val: Union[str, dt.date, dt.datetime, np.datetime64, pd.Timestamp]) -> dt.datetime:
    """Helper to convert inputs to standard datetime.datetime."""
    if isinstance(val, dt.datetime):
        return val
    elif isinstance(val, dt.date):
        return dt.datetime.combine(val, dt.time.min)
    elif isinstance(val, pd.Timestamp):
        return val.to_pydatetime()
    elif isinstance(val, np.datetime64):
        return pd.to_datetime(val).to_pydatetime()
    elif isinstance(val, str):
        return pd.to_datetime(val).to_pydatetime()
    raise TypeError(f"Cannot convert type {type(val)} to datetime.datetime")


# ---------------------------------------------------------------------------
# GS-Quant RelativeDate & RelativeDateTime Classes
# ---------------------------------------------------------------------------

class RelativeDateTime:
    """
    Evaluates relative date and intraday time rules.
    Examples:
      - '35minutes after': 35 minutes after base time
      - '35 minutes after -1d': 1 calendar day prior + 35 minutes
      - '+2h': 2 hours forward
      - '-10min': 10 minutes prior
      - '+30s': 30 seconds forward
      - '@14:30': Fixed time set to 14:30:00 on the calculated date
    """

    def __init__(self, rule: str):
        self.rule = str(rule).strip()

    def apply_rule(
        self,
        base_datetime: Optional[Union[dt.datetime, dt.date, str]] = None,
        calendars: Sequence[str] = (),
        roll: str = "modifiedfollowing"
    ) -> dt.datetime:
        curr_dt = _to_datetime(base_datetime) if base_datetime else dt.datetime.now()
        rule = self.rule.strip()
        rule_lower = rule.lower()

        # 1. Parse natural language phrases (e.g. '35minutes after', '2 hours before', '15 seconds after')
        nl_match = re.search(r'(\d+)\s*(minutes?|mins?|hours?|hrs?|seconds?|secs?)\s*(after|before|later|prior|ago)', rule_lower)
        if nl_match:
            amount = int(nl_match.group(1))
            unit = nl_match.group(2)
            direction = nl_match.group(3)
            mult = -1 if direction in ('before', 'prior', 'ago') else 1

            if 'min' in unit:
                curr_dt += dt.timedelta(minutes=amount * mult)
            elif 'hour' in unit or 'hr' in unit:
                curr_dt += dt.timedelta(hours=amount * mult)
            elif 'sec' in unit:
                curr_dt += dt.timedelta(seconds=amount * mult)

            # Strip the matched natural language phrase to allow further date token processing
            rule_lower = rule_lower.replace(nl_match.group(0), "").strip()

        # 2. Parse fixed time pinning e.g. '@14:30' or '@14:30:00'
        time_pin = re.search(r'@\s*(\d{1,2}):(\d{2})(?::(\d{2}))?', rule_lower)
        if time_pin:
            hh = int(time_pin.group(1))
            mm = int(time_pin.group(2))
            ss = int(time_pin.group(3)) if time_pin.group(3) else 0
            curr_dt = curr_dt.replace(hour=hh, minute=mm, second=ss, microsecond=0)
            rule_lower = rule_lower.replace(time_pin.group(0), "").strip()

        # 3. Parse compact intraday time tokens (e.g., '+35min', '-2h', '+15s')
        time_tokens = re.findall(r'([+-]?\d+)\s*(min|mins|h|hr|hrs|s|sec|secs)\b', rule_lower)
        for val_str, u_str in time_tokens:
            amount = int(val_str)
            if 'min' in u_str:
                curr_dt += dt.timedelta(minutes=amount)
            elif 'h' in u_str:
                curr_dt += dt.timedelta(hours=amount)
            elif 's' in u_str:
                curr_dt += dt.timedelta(seconds=amount)
            # Remove parsed time token
            rule_lower = re.sub(rf'{re.escape(val_str)}\s*{re.escape(u_str)}\b', '', rule_lower).strip()

        # 4. Parse remaining date tokens (e.g., '-1d', '+5b', '-1w', '-1m', '-1y')
        date_tokens = re.findall(r'([+-]?\d+[dbwmy])', rule_lower)
        if date_tokens:
            curr_date = curr_dt.date()
            for token in date_tokens:
                m = re.match(r'^([+-]?\d+)([dbwmy])$', token)
                if not m:
                    continue
                num = int(m.group(1))
                unit = m.group(2)

                if unit == 'd':
                    curr_date = curr_date + dt.timedelta(days=num)
                elif unit == 'b':
                    curr_date = business_day_offset(curr_date, num, roll=roll, calendars=calendars)
                elif unit == 'w':
                    curr_date = curr_date + dt.timedelta(weeks=num)
                elif unit == 'm':
                    curr_date = (pd.Timestamp(curr_date) + pd.DateOffset(months=num)).date()
                elif unit == 'y':
                    curr_date = (pd.Timestamp(curr_date) + pd.DateOffset(years=num)).date()

            curr_dt = dt.datetime.combine(curr_date, curr_dt.time())

        return curr_dt

    def __repr__(self) -> str:
        return f"RelativeDateTime('{self.rule}')"


class RelativeDate:
    """
    Evaluates relative date rules inspired by GS-Quant RelativeDate.
    Supports date rules ('-1d', '+5b', '-1m') as well as intraday time rules ('35minutes after', '+2h').
    """

    def __init__(self, rule: str):
        self.rule = str(rule).strip()

    def apply_rule(
        self,
        base_date: Optional[Union[dt.date, dt.datetime, str]] = None,
        calendars: Sequence[str] = (),
        roll: str = "modifiedfollowing"
    ) -> Union[dt.date, dt.datetime]:
        rule_lower = self.rule.lower()

        # Check if intraday time components exist
        has_time = any(w in rule_lower for w in ['min', 'hour', 'hr', 'sec', 'after', 'before', 'ago', '@']) or \
                   bool(re.search(r'[+-]?\d+\s*(min|h|s)\b', rule_lower))

        if has_time:
            rdt = RelativeDateTime(self.rule)
            return rdt.apply_rule(base_datetime=base_date, calendars=calendars, roll=roll)

        if HAS_GS_QUANT and calendars:
            try:
                r = gs_relative_date.RelativeDate(self.rule)
                return r.apply_rule(base_date=base_date, calendars=calendars, roll=roll)
            except Exception:
                pass

        curr = _to_date(base_date) if base_date else dt.date.today()

        # Composite rules (e.g. '1m+2b', '-1y-3b')
        tokens = re.findall(r'([+-]?\d+[dbwmy])', rule_lower)
        if not tokens:
            tokens = [rule_lower]

        for token in tokens:
            m = re.match(r'^([+-]?\d+)([dbwmy])$', token)
            if not m:
                continue

            num = int(m.group(1))
            unit = m.group(2)

            if unit == 'd':
                curr = curr + dt.timedelta(days=num)
            elif unit == 'b':
                curr = business_day_offset(curr, num, roll=roll, calendars=calendars)
            elif unit == 'w':
                curr = curr + dt.timedelta(weeks=num)
            elif unit == 'm':
                curr = (pd.Timestamp(curr) + pd.DateOffset(months=num)).date()
            elif unit == 'y':
                curr = (pd.Timestamp(curr) + pd.DateOffset(years=num)).date()

        return curr

    def __repr__(self) -> str:
        return f"RelativeDate('{self.rule}')"

