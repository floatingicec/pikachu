"""Generate hardcoded holiday calendars for turn_detector.py.

Outputs the formatted holiday block to stdout, intended to be pasted into
src/strategies/turn_detector.py HOLIDAYS_BY_REGION dict.

NOTE: This is a BUILD-TIME script only. The runtime turn_detector module
does not depend on the `holidays` package — the data is inlined.

Source: holidays package (pip install holidays>=0.99) + FX-specific overrides.

Overrides vs raw holidays package:
- US:  Remove Columbus Day, Veterans Day, Inauguration Day (NYSE is open).
        Add Good Friday (NYSE closes). Juneteenth only from 2021 onwards.
- EU:  Strict TARGET calendar (Jan 1, May 1, Dec 25, Dec 26 + Good Fri / Easter Mon).
        Do NOT use DE proxy (includes Ascension, Whit Monday, Oct 3).
- JP:  Add Tokyo bank year-end closures: Dec 31, Jan 2, Jan 3 (not national holidays).
- CN:  Accept holidays package output (handles lunar calendar).
- HK:  Accept holidays package output + manual Good Friday / Easter Monday (missing in pkg).
- SG:  Accept holidays package output (handles lunar + Islamic calendar).

Run: python scripts/build_holiday_calendars.py
Then copy the printed block into src/strategies/turn_detector.py replacing
the existing HOLIDAYS_BY_REGION dict.
"""
from __future__ import annotations
import datetime as dt
from typing import List
import holidays

YEARS = range(2006, 2031)


# =============================================================================
# Easter calculation (Anonymous Gregorian algorithm / "computus")
# =============================================================================
def easter_sunday(year: int) -> dt.date:
    """Return Easter Sunday for the given year (Gregorian calendar)."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return dt.date(year, month, day)


def good_friday(year: int) -> dt.date:
    return easter_sunday(year) - dt.timedelta(days=2)


def easter_monday(year: int) -> dt.date:
    return easter_sunday(year) + dt.timedelta(days=1)


# =============================================================================
# Region generators
# =============================================================================
def gen_us(years: range) -> List[dt.date]:
    """NYSE-closing holidays only (10 per typical year)."""
    us = holidays.US(years=years)
    out = set()
    for d, name in us.items():
        # Skip non-NYSE federal holidays
        if any(x in name for x in ("Columbus", "Veterans", "Inauguration")):
            continue
        # Juneteenth only from 2021 (signed into law Dec 2020)
        if "Juneteenth" in name and d.year < 2021:
            continue
        out.add(d)
    # Add Good Friday (NYSE closes but not a US federal holiday)
    for y in years:
        gf = good_friday(y)
        # NYSE rule: when Good Friday falls on a date already excluded, it's still observed
        out.add(gf)
    return sorted(out)


def gen_eu(years: range) -> List[dt.date]:
    """Strict TARGET closing days for euro settlement (6 per year)."""
    out = []
    for y in years:
        out.append(dt.date(y, 1, 1))   # New Year's Day
        out.append(good_friday(y))     # Good Friday
        out.append(easter_monday(y))   # Easter Monday
        out.append(dt.date(y, 5, 1))   # Labour Day
        out.append(dt.date(y, 12, 25)) # Christmas Day
        out.append(dt.date(y, 12, 26)) # Boxing Day
    return sorted(out)


def gen_uk(years: range) -> List[dt.date]:
    """England & Wales bank holidays."""
    uk = holidays.GB(years=years, subdiv="England")
    return sorted(uk.keys())


def gen_jp(years: range) -> List[dt.date]:
    """Japanese national holidays + Tokyo bank year-end closures."""
    jp = holidays.JP(years=years)
    out = set(jp.keys())
    for y in years:
        out.add(dt.date(y, 12, 31))  # Year-end bank holiday
        out.add(dt.date(y, 1, 2))    # Year-beginning bank holiday
        out.add(dt.date(y, 1, 3))    # Year-beginning bank holiday
    return sorted(out)


def gen_cn(years: range) -> List[dt.date]:
    """Chinese public holidays (lunar calendar handled by package)."""
    cn = holidays.CN(years=years)
    return sorted(cn.keys())


def gen_hk(years: range) -> List[dt.date]:
    """Hong Kong general holidays + manual Good Friday / Easter Monday."""
    hk = holidays.HK(years=years)
    out = set(hk.keys())
    # holidays.HK for some years misses Good Friday / Easter Monday - add explicitly
    for y in years:
        out.add(good_friday(y))
        out.add(easter_monday(y))
    return sorted(out)


def gen_sg(years: range) -> List[dt.date]:
    """Singapore public holidays (lunar + Islamic calendar)."""
    sg = holidays.SG(years=years)
    return sorted(sg.keys())


# =============================================================================
# Main: generate output
# =============================================================================
def main() -> None:
    regions = {
        "US": gen_us(YEARS),
        "EU": gen_eu(YEARS),
        "UK": gen_uk(YEARS),
        "JP": gen_jp(YEARS),
        "CN": gen_cn(YEARS),
        "HK": gen_hk(YEARS),
        "SG": gen_sg(YEARS),
    }

    # Print summary stats
    print(f"Generated holidays for {len(YEARS)} years: {YEARS.start}-{YEARS.stop - 1}")
    print()
    for region, dates in regions.items():
        per_year = {}
        for d in dates:
            per_year[d.year] = per_year.get(d.year, 0) + 1
        print(f"  {region}: {len(dates)} total | per-year min={min(per_year.values())} max={max(per_year.values())}")

    # Print first 5 and last 5 dates for each region (sample)
    print()
    for region, dates in regions.items():
        print(f"\n{region} sample (first 10 / last 10):")
        for d in dates[:10]:
            print(f"  {d} {d.strftime('%a')}")
        print("  ...")
        for d in dates[-10:]:
            print(f"  {d} {d.strftime('%a')}")

    # Print the formatted dict block for paste-into-turn_detector.py
    print()
    print("=" * 80)
    print("HOLIDAYS_BY_REGION block (paste into src/strategies/turn_detector.py):")
    print("=" * 80)
    print()
    print("HOLIDAYS_BY_REGION: dict[str, list[dt.date]] = {")
    for region, dates in regions.items():
        by_year: dict[int, list[dt.date]] = {}
        for d in dates:
            by_year.setdefault(d.year, []).append(d)
        print(f"    {region!r}: [")
        for y in sorted(by_year.keys()):
            print(f"        # {y}")
            for d in by_year[y]:
                print(f"        dt.date({d.year}, {d.month}, {d.day}),")
        print("    ],")
    print("}")


if __name__ == "__main__":
    main()
