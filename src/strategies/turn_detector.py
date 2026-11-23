"""
Calendar-based "turn" detector and LSEG FxDatesAndRates value-date engine for FX markets.

Detects calendar windows where seasonal funding flows and local holiday clusters distort
forward points / implied yields, and computes market-specific joint settlement windows
(turn_start, turn_end, accrual_days, turn_days, signature).

See docs/superpowers/specs/2026-06-27-quantlib-and-fwdscanner-fixes-design.md and
docs/superpowers/specs/2026-11-07-fx-points-lseg-turn-engine-design.md.
"""
from __future__ import annotations

import calendar
import datetime as dt
from typing import Any, Callable, Literal

try:
    from src.core.economic_calendar import _HARDCODED as _EC_HARDCODED
except Exception:
    _EC_HARDCODED = {}

TurnType = Literal["Month-End", "Quarter-End", "Year-End", "IMM", "Holiday", "Central-Bank"]

# Priority order — most specific wins when dates overlap
# (e.g. the 3rd Wed of Dec is both "IMM" and "Year-End" → return "IMM")
TURN_PRIORITY: list[str] = ["IMM", "Year-End", "Quarter-End", "Month-End", "Holiday"]
EXTENDED_TURN_PRIORITY: list[str] = ["IMM", "Year-End", "Quarter-End", "Month-End", "Central-Bank", "Holiday"]

# Per-type window sizes (in business days), per academic literature
WINDOW_DAYS: dict[str, int] = {
    "Month-End":   3,   # Aydoğan & Booth (2003)
    "Quarter-End": 3,   # Borio et al. (2018) — BIS
    "Year-End":    5,   # Fei (2023)
    "IMM":         1,   # 3rd Wednesday of Mar/Jun/Sep/Dec
    "Central-Bank": 1,
}

# Asymmetric holiday window — pre-holiday dominates per Fabozzi et al. (1994)
HOLIDAY_WINDOW_PRE: int = 3
HOLIDAY_WINDOW_POST: int = 1


# Hardcoded holiday calendars: US, EU, UK, JP, CN, HK, SG.
# Extended through 2030. Additional currencies are populated via QuantLib / holidays.
HOLIDAYS_BY_REGION: dict[str, list[dt.date]] = {
    "US": [
        # 2024
        dt.date(2024, 1, 1),   # New Year's Day
        dt.date(2024, 1, 15),  # MLK Day
        dt.date(2024, 2, 19),  # Presidents' Day
        dt.date(2024, 3, 29),  # Good Friday
        dt.date(2024, 5, 27),  # Memorial Day
        dt.date(2024, 6, 19),  # Juneteenth
        dt.date(2024, 7, 4),   # Independence Day
        dt.date(2024, 9, 2),   # Labor Day
        dt.date(2024, 11, 28), # Thanksgiving
        dt.date(2024, 12, 25), # Christmas
        # 2025
        dt.date(2025, 1, 1),
        dt.date(2025, 1, 20),
        dt.date(2025, 2, 17),
        dt.date(2025, 4, 18),
        dt.date(2025, 5, 26),
        dt.date(2025, 6, 19),
        dt.date(2025, 7, 4),
        dt.date(2025, 9, 1),
        dt.date(2025, 11, 27),
        dt.date(2025, 12, 25),
        # 2026
        dt.date(2026, 1, 1),
        dt.date(2026, 1, 19),
        dt.date(2026, 2, 16),
        dt.date(2026, 4, 3),
        dt.date(2026, 5, 25),
        dt.date(2026, 6, 19),
        dt.date(2026, 7, 3),   # Observed Fri (July 4 = Sat)
        dt.date(2026, 9, 7),
        dt.date(2026, 11, 26),
        dt.date(2026, 12, 25),
        # 2027
        dt.date(2027, 1, 1),
        dt.date(2027, 1, 18),
        dt.date(2027, 2, 15),
        dt.date(2027, 3, 26),
        dt.date(2027, 5, 31),
        dt.date(2027, 6, 18),  # Observed Fri (June 19 = Sun)
        dt.date(2027, 7, 5),   # Observed Mon (July 4 = Sun)
        dt.date(2027, 9, 6),
        dt.date(2027, 11, 25),
        dt.date(2027, 12, 24), # Observed Fri (Dec 25 = Sat)
        # 2028
        dt.date(2028, 1, 3),   # Observed Mon (Jan 1 = Sat)
        dt.date(2028, 1, 17),
        dt.date(2028, 2, 21),
        dt.date(2028, 4, 14),
        dt.date(2028, 5, 29),
        dt.date(2028, 6, 19),
        dt.date(2028, 7, 4),
        dt.date(2028, 9, 4),
        dt.date(2028, 11, 23),
        dt.date(2028, 12, 25),
        # 2029
        dt.date(2029, 1, 1),
        dt.date(2029, 1, 15),
        dt.date(2029, 2, 19),
        dt.date(2029, 3, 30),
        dt.date(2029, 5, 28),
        dt.date(2029, 6, 19),
        dt.date(2029, 7, 4),
        dt.date(2029, 9, 3),
        dt.date(2029, 11, 22),
        dt.date(2029, 12, 25),
        # 2030
        dt.date(2030, 1, 1),
        dt.date(2030, 1, 21),
        dt.date(2030, 2, 18),
        dt.date(2030, 4, 19),
        dt.date(2030, 5, 27),
        dt.date(2030, 6, 19),
        dt.date(2030, 7, 4),
        dt.date(2030, 9, 2),
        dt.date(2030, 11, 28),
        dt.date(2030, 12, 25),
    ],
    "EU": [
        # 2024
        dt.date(2024, 1, 1),
        dt.date(2024, 3, 29),
        dt.date(2024, 4, 1),
        dt.date(2024, 5, 1),
        dt.date(2024, 12, 25),
        dt.date(2024, 12, 26),
        # 2025
        dt.date(2025, 1, 1),
        dt.date(2025, 4, 18),
        dt.date(2025, 4, 21),
        dt.date(2025, 5, 1),
        dt.date(2025, 12, 25),
        dt.date(2025, 12, 26),
        # 2026
        dt.date(2026, 1, 1),
        dt.date(2026, 4, 3),
        dt.date(2026, 4, 6),
        dt.date(2026, 5, 1),
        dt.date(2026, 12, 25),
        dt.date(2026, 12, 28), # Observed Mon (Dec 26 = Sat)
        # 2027
        dt.date(2027, 1, 1),
        dt.date(2027, 3, 26),
        dt.date(2027, 3, 29),
        dt.date(2027, 5, 3),   # Observed Mon (May 1 = Sat)
        dt.date(2027, 12, 24), # Observed Fri (Dec 25 = Sat)
        dt.date(2027, 12, 27), # Observed Mon (Dec 26 = Sun)
        # 2028
        dt.date(2028, 1, 3),   # Observed Mon (Jan 1 = Sat)
        dt.date(2028, 4, 14),
        dt.date(2028, 4, 17),
        dt.date(2028, 5, 1),
        dt.date(2028, 12, 25),
        dt.date(2028, 12, 26),
        # 2029
        dt.date(2029, 1, 1),
        dt.date(2029, 3, 30),
        dt.date(2029, 4, 2),
        dt.date(2029, 5, 1),
        dt.date(2029, 12, 25),
        dt.date(2029, 12, 26),
        # 2030
        dt.date(2030, 1, 1),
        dt.date(2030, 4, 19),
        dt.date(2030, 4, 22),
        dt.date(2030, 5, 1),
        dt.date(2030, 12, 25),
        dt.date(2030, 12, 26),
    ],
    "UK": [
        # 2024
        dt.date(2024, 1, 1),
        dt.date(2024, 3, 29),
        dt.date(2024, 4, 1),
        dt.date(2024, 5, 6),
        dt.date(2024, 5, 27),
        dt.date(2024, 8, 26),
        dt.date(2024, 12, 25),
        dt.date(2024, 12, 26),
        # 2025
        dt.date(2025, 1, 1),
        dt.date(2025, 4, 18),
        dt.date(2025, 4, 21),
        dt.date(2025, 5, 5),
        dt.date(2025, 5, 26),
        dt.date(2025, 8, 25),
        dt.date(2025, 12, 25),
        dt.date(2025, 12, 26),
        # 2026
        dt.date(2026, 1, 1),
        dt.date(2026, 4, 3),
        dt.date(2026, 4, 6),
        dt.date(2026, 5, 4),
        dt.date(2026, 5, 25),
        dt.date(2026, 8, 31),
        dt.date(2026, 12, 25),
        dt.date(2026, 12, 28),
        # 2027
        dt.date(2027, 1, 1),
        dt.date(2027, 3, 26),
        dt.date(2027, 3, 29),
        dt.date(2027, 5, 3),
        dt.date(2027, 5, 31),
        dt.date(2027, 8, 30),
        dt.date(2027, 12, 27), # Observed Mon (Dec 25 = Sat)
        dt.date(2027, 12, 28), # Observed Tue (Dec 26 = Sun)
        # 2028
        dt.date(2028, 1, 3),
        dt.date(2028, 4, 14),
        dt.date(2028, 4, 17),
        dt.date(2028, 5, 1),
        dt.date(2028, 5, 29),
        dt.date(2028, 8, 28),
        dt.date(2028, 12, 25),
        dt.date(2028, 12, 26),
        # 2029
        dt.date(2029, 1, 1),
        dt.date(2029, 3, 30),
        dt.date(2029, 4, 2),
        dt.date(2029, 5, 7),
        dt.date(2029, 5, 28),
        dt.date(2029, 8, 27),
        dt.date(2029, 12, 25),
        dt.date(2029, 12, 26),
        # 2030
        dt.date(2030, 1, 1),
        dt.date(2030, 4, 19),
        dt.date(2030, 4, 22),
        dt.date(2030, 5, 6),
        dt.date(2030, 5, 27),
        dt.date(2030, 8, 26),
        dt.date(2030, 12, 25),
        dt.date(2030, 12, 26),
    ],
    "JP": [
        # 2024 (includes Japanese Bank Act holidays Jan 2, Jan 3, Dec 31)
        dt.date(2024, 1, 1), dt.date(2024, 1, 2), dt.date(2024, 1, 3),
        dt.date(2024, 1, 8), dt.date(2024, 2, 11),
        dt.date(2024, 2, 12), dt.date(2024, 2, 23), dt.date(2024, 3, 20),
        dt.date(2024, 4, 29), dt.date(2024, 5, 3), dt.date(2024, 5, 4),
        dt.date(2024, 5, 5), dt.date(2024, 5, 6), dt.date(2024, 7, 15),
        dt.date(2024, 8, 11), dt.date(2024, 8, 12), dt.date(2024, 9, 16),
        dt.date(2024, 9, 22), dt.date(2024, 9, 23), dt.date(2024, 10, 14),
        dt.date(2024, 11, 3), dt.date(2024, 11, 4), dt.date(2024, 11, 23),
        dt.date(2024, 12, 31),
        # 2025
        dt.date(2025, 1, 1), dt.date(2025, 1, 2), dt.date(2025, 1, 3),
        dt.date(2025, 1, 13), dt.date(2025, 2, 11),
        dt.date(2025, 2, 23), dt.date(2025, 2, 24), dt.date(2025, 3, 20),
        dt.date(2025, 4, 29), dt.date(2025, 5, 3), dt.date(2025, 5, 4),
        dt.date(2025, 5, 5), dt.date(2025, 5, 6), dt.date(2025, 7, 21),
        dt.date(2025, 8, 11), dt.date(2025, 9, 15), dt.date(2025, 9, 23),
        dt.date(2025, 10, 13), dt.date(2025, 11, 3), dt.date(2025, 11, 23),
        dt.date(2025, 11, 24), dt.date(2025, 12, 31),
        # 2026
        dt.date(2026, 1, 1), dt.date(2026, 1, 2), dt.date(2026, 1, 3),
        dt.date(2026, 1, 12), dt.date(2026, 2, 11),
        dt.date(2026, 2, 23), dt.date(2026, 3, 20), dt.date(2026, 4, 29),
        dt.date(2026, 5, 3), dt.date(2026, 5, 4), dt.date(2026, 5, 5),
        dt.date(2026, 5, 6), dt.date(2026, 7, 20), dt.date(2026, 8, 11),
        dt.date(2026, 9, 21), dt.date(2026, 9, 22), dt.date(2026, 9, 23),
        dt.date(2026, 10, 12), dt.date(2026, 11, 3), dt.date(2026, 11, 23),
        dt.date(2026, 12, 31),
        # 2027
        dt.date(2027, 1, 1), dt.date(2027, 1, 2), dt.date(2027, 1, 3),
        dt.date(2027, 1, 11), dt.date(2027, 2, 11),
        dt.date(2027, 2, 23), dt.date(2027, 3, 21), dt.date(2027, 3, 22),
        dt.date(2027, 4, 29), dt.date(2027, 5, 3), dt.date(2027, 5, 4),
        dt.date(2027, 5, 5), dt.date(2027, 7, 19), dt.date(2027, 8, 11),
        dt.date(2027, 9, 20), dt.date(2027, 9, 22), dt.date(2027, 9, 23),
        dt.date(2027, 10, 11), dt.date(2027, 11, 3), dt.date(2027, 11, 23),
        dt.date(2027, 12, 31),
        # 2028
        dt.date(2028, 1, 1), dt.date(2028, 1, 2), dt.date(2028, 1, 3),
        dt.date(2028, 1, 10), dt.date(2028, 2, 11),
        dt.date(2028, 2, 23), dt.date(2028, 3, 20), dt.date(2028, 4, 29),
        dt.date(2028, 5, 3), dt.date(2028, 5, 4), dt.date(2028, 5, 5),
        dt.date(2028, 7, 17), dt.date(2028, 8, 11), dt.date(2028, 9, 18),
        dt.date(2028, 9, 22), dt.date(2028, 10, 9), dt.date(2028, 11, 3),
        dt.date(2028, 11, 23), dt.date(2028, 12, 31),
        # 2029
        dt.date(2029, 1, 1), dt.date(2029, 1, 2), dt.date(2029, 1, 3),
        dt.date(2029, 1, 8), dt.date(2029, 2, 11),
        dt.date(2029, 2, 12), dt.date(2029, 2, 23), dt.date(2029, 3, 20),
        dt.date(2029, 4, 29), dt.date(2029, 4, 30), dt.date(2029, 5, 3),
        dt.date(2029, 5, 4), dt.date(2029, 5, 5), dt.date(2029, 7, 16),
        dt.date(2029, 8, 11), dt.date(2029, 9, 17), dt.date(2029, 9, 22),
        dt.date(2029, 9, 23), dt.date(2029, 10, 8), dt.date(2029, 11, 3),
        dt.date(2029, 11, 23), dt.date(2029, 12, 31),
        # 2030
        dt.date(2030, 1, 1), dt.date(2030, 1, 2), dt.date(2030, 1, 3),
        dt.date(2030, 1, 14), dt.date(2030, 2, 11),
        dt.date(2030, 2, 23), dt.date(2030, 3, 20), dt.date(2030, 4, 29),
        dt.date(2030, 5, 3), dt.date(2030, 5, 4), dt.date(2030, 5, 5),
        dt.date(2030, 5, 6), dt.date(2030, 7, 15), dt.date(2030, 8, 11),
        dt.date(2030, 8, 12), dt.date(2030, 9, 16), dt.date(2030, 9, 22),
        dt.date(2030, 9, 23), dt.date(2030, 10, 14), dt.date(2030, 11, 3),
        dt.date(2030, 11, 4), dt.date(2030, 11, 23), dt.date(2030, 12, 31),
    ],
    "CN": [
        # 2024
        dt.date(2024, 1, 1), dt.date(2024, 2, 9), dt.date(2024, 2, 12),
        dt.date(2024, 2, 13), dt.date(2024, 2, 14), dt.date(2024, 2, 15),
        dt.date(2024, 2, 16), dt.date(2024, 4, 4), dt.date(2024, 4, 5),
        dt.date(2024, 5, 1), dt.date(2024, 5, 2), dt.date(2024, 5, 3),
        dt.date(2024, 6, 10), dt.date(2024, 9, 16), dt.date(2024, 9, 17),
        dt.date(2024, 10, 1), dt.date(2024, 10, 2), dt.date(2024, 10, 3),
        dt.date(2024, 10, 4), dt.date(2024, 10, 7),
        # 2025
        dt.date(2025, 1, 1), dt.date(2025, 1, 28), dt.date(2025, 1, 29),
        dt.date(2025, 1, 30), dt.date(2025, 1, 31), dt.date(2025, 2, 3),
        dt.date(2025, 2, 4), dt.date(2025, 4, 4), dt.date(2025, 4, 7),
        dt.date(2025, 5, 1), dt.date(2025, 5, 2), dt.date(2025, 5, 5),
        dt.date(2025, 5, 31), dt.date(2025, 6, 2), dt.date(2025, 10, 1),
        dt.date(2025, 10, 2), dt.date(2025, 10, 3), dt.date(2025, 10, 6),
        dt.date(2025, 10, 7), dt.date(2025, 10, 8),
        # 2026
        dt.date(2026, 1, 1), dt.date(2026, 1, 2), dt.date(2026, 2, 16),
        dt.date(2026, 2, 17), dt.date(2026, 2, 18), dt.date(2026, 2, 19),
        dt.date(2026, 2, 20), dt.date(2026, 4, 6), dt.date(2026, 5, 1),
        dt.date(2026, 5, 4), dt.date(2026, 5, 5), dt.date(2026, 6, 19),
        dt.date(2026, 9, 24), dt.date(2026, 9, 25), dt.date(2026, 10, 1),
        dt.date(2026, 10, 2), dt.date(2026, 10, 5), dt.date(2026, 10, 6),
        dt.date(2026, 10, 7),
        # 2027
        dt.date(2027, 1, 1), dt.date(2027, 2, 5), dt.date(2027, 2, 8),
        dt.date(2027, 2, 9), dt.date(2027, 2, 10), dt.date(2027, 2, 11),
        dt.date(2027, 2, 12), dt.date(2027, 4, 5), dt.date(2027, 4, 6),
        dt.date(2027, 5, 3), dt.date(2027, 5, 4), dt.date(2027, 6, 9),
        dt.date(2027, 9, 15), dt.date(2027, 9, 16), dt.date(2027, 10, 1),
        dt.date(2027, 10, 4), dt.date(2027, 10, 5), dt.date(2027, 10, 6),
        dt.date(2027, 10, 7),
        # 2028
        dt.date(2028, 1, 3), dt.date(2028, 1, 4), dt.date(2028, 1, 5),
        dt.date(2028, 1, 6), dt.date(2028, 1, 7), dt.date(2028, 1, 10),
        dt.date(2028, 1, 11), dt.date(2028, 4, 4), dt.date(2028, 5, 1),
        dt.date(2028, 5, 2), dt.date(2028, 5, 3), dt.date(2028, 6, 9),
        dt.date(2028, 9, 22), dt.date(2028, 9, 25), dt.date(2028, 10, 2),
        dt.date(2028, 10, 3), dt.date(2028, 10, 4), dt.date(2028, 10, 5),
        dt.date(2028, 10, 6),
        # 2029
        dt.date(2029, 1, 1), dt.date(2029, 2, 12), dt.date(2029, 2, 13),
        dt.date(2029, 2, 14), dt.date(2029, 2, 15), dt.date(2029, 2, 16),
        dt.date(2029, 2, 19), dt.date(2029, 4, 2), dt.date(2029, 4, 3),
        dt.date(2029, 5, 1), dt.date(2029, 5, 2), dt.date(2029, 5, 3),
        dt.date(2029, 6, 8), dt.date(2029, 9, 21), dt.date(2029, 9, 24),
        dt.date(2029, 10, 1), dt.date(2029, 10, 2), dt.date(2029, 10, 3),
        dt.date(2029, 10, 4), dt.date(2029, 10, 5),
        # 2030
        dt.date(2030, 1, 1), dt.date(2030, 2, 1), dt.date(2030, 2, 4),
        dt.date(2030, 2, 5), dt.date(2030, 2, 6), dt.date(2030, 2, 7),
        dt.date(2030, 2, 8), dt.date(2030, 4, 22), dt.date(2030, 5, 1),
        dt.date(2030, 5, 2), dt.date(2030, 5, 3), dt.date(2030, 6, 7),
        dt.date(2030, 9, 20), dt.date(2030, 9, 23), dt.date(2030, 10, 1),
        dt.date(2030, 10, 2), dt.date(2030, 10, 3), dt.date(2030, 10, 4),
        dt.date(2030, 10, 7),
    ],
    "HK": [
        # 2024
        dt.date(2024, 1, 1), dt.date(2024, 2, 10), dt.date(2024, 2, 12),
        dt.date(2024, 2, 13), dt.date(2024, 3, 29), dt.date(2024, 4, 1),
        dt.date(2024, 4, 4), dt.date(2024, 5, 1), dt.date(2024, 5, 15),
        dt.date(2024, 6, 10), dt.date(2024, 7, 1), dt.date(2024, 9, 18),
        dt.date(2024, 10, 1), dt.date(2024, 10, 11), dt.date(2024, 12, 25),
        dt.date(2024, 12, 26),
        # 2025
        dt.date(2025, 1, 1), dt.date(2025, 1, 29), dt.date(2025, 1, 30),
        dt.date(2025, 1, 31), dt.date(2025, 4, 4), dt.date(2025, 4, 18),
        dt.date(2025, 4, 21), dt.date(2025, 5, 1), dt.date(2025, 5, 5),
        dt.date(2025, 5, 31), dt.date(2025, 7, 1), dt.date(2025, 10, 1),
        dt.date(2025, 10, 7), dt.date(2025, 10, 29), dt.date(2025, 12, 25),
        dt.date(2025, 12, 26),
        # 2026
        dt.date(2026, 1, 1), dt.date(2026, 2, 17), dt.date(2026, 2, 18),
        dt.date(2026, 2, 19), dt.date(2026, 4, 3), dt.date(2026, 4, 6),
        dt.date(2026, 4, 7), dt.date(2026, 5, 1), dt.date(2026, 5, 25),
        dt.date(2026, 6, 19), dt.date(2026, 7, 1), dt.date(2026, 9, 25),
        dt.date(2026, 10, 1), dt.date(2026, 10, 19), dt.date(2026, 12, 25),
        # 2027
        dt.date(2027, 1, 1), dt.date(2027, 2, 6), dt.date(2027, 2, 8),
        dt.date(2027, 2, 9), dt.date(2027, 3, 26), dt.date(2027, 3, 29),
        dt.date(2027, 4, 5), dt.date(2027, 5, 1), dt.date(2027, 5, 13),
        dt.date(2027, 6, 9), dt.date(2027, 7, 1), dt.date(2027, 9, 16),
        dt.date(2027, 10, 1), dt.date(2027, 10, 8), dt.date(2027, 12, 25),
        dt.date(2027, 12, 27),
        # 2028
        dt.date(2028, 1, 3), dt.date(2028, 1, 4), dt.date(2028, 2, 15),
        dt.date(2028, 2, 16), dt.date(2028, 4, 4), dt.date(2028, 5, 1),
        dt.date(2028, 5, 18), dt.date(2028, 6, 19), dt.date(2028, 7, 1),
        dt.date(2028, 10, 2), dt.date(2028, 10, 4), dt.date(2028, 10, 27),
        dt.date(2028, 12, 25), dt.date(2028, 12, 26),
        # 2029
        dt.date(2029, 1, 1), dt.date(2029, 2, 5), dt.date(2029, 2, 6),
        dt.date(2029, 4, 6), dt.date(2029, 4, 9), dt.date(2029, 5, 1),
        dt.date(2029, 5, 7), dt.date(2029, 5, 28), dt.date(2029, 7, 2),
        dt.date(2029, 9, 21), dt.date(2029, 10, 1), dt.date(2029, 10, 17),
        dt.date(2029, 12, 25), dt.date(2029, 12, 26),
        # 2030
        dt.date(2030, 1, 1), dt.date(2030, 2, 4), dt.date(2030, 2, 5),
        dt.date(2030, 2, 6), dt.date(2030, 4, 5), dt.date(2030, 4, 19),
        dt.date(2030, 4, 22), dt.date(2030, 5, 1), dt.date(2030, 5, 9),
        dt.date(2030, 6, 5), dt.date(2030, 7, 1), dt.date(2030, 9, 13),
        dt.date(2030, 10, 1), dt.date(2030, 10, 7), dt.date(2030, 12, 25),
        dt.date(2030, 12, 26),
    ],
    "SG": [
        # 2024
        dt.date(2024, 1, 1), dt.date(2024, 2, 10), dt.date(2024, 2, 11),
        dt.date(2024, 2, 12), dt.date(2024, 3, 29), dt.date(2024, 4, 10),
        dt.date(2024, 5, 1), dt.date(2024, 5, 22), dt.date(2024, 6, 17),
        dt.date(2024, 8, 9), dt.date(2024, 10, 31), dt.date(2024, 12, 25),
        # 2025
        dt.date(2025, 1, 1), dt.date(2025, 1, 29), dt.date(2025, 1, 30),
        dt.date(2025, 3, 31), dt.date(2025, 4, 18), dt.date(2025, 5, 1),
        dt.date(2025, 5, 12), dt.date(2025, 6, 2), dt.date(2025, 8, 9),
        dt.date(2025, 10, 20), dt.date(2025, 12, 25),
        # 2026
        dt.date(2026, 1, 1), dt.date(2026, 2, 17), dt.date(2026, 2, 18),
        dt.date(2026, 3, 20), dt.date(2026, 4, 3), dt.date(2026, 5, 1),
        dt.date(2026, 5, 27), dt.date(2026, 5, 31), dt.date(2026, 6, 1),
        dt.date(2026, 8, 10), dt.date(2026, 11, 9), dt.date(2026, 12, 25),
        # 2027
        dt.date(2027, 1, 1), dt.date(2027, 2, 6), dt.date(2027, 2, 7),
        dt.date(2027, 2, 8), dt.date(2027, 3, 10), dt.date(2027, 3, 26),
        dt.date(2027, 5, 1), dt.date(2027, 5, 3), dt.date(2027, 5, 17),
        dt.date(2027, 5, 20), dt.date(2027, 8, 9), dt.date(2027, 10, 28),
        dt.date(2027, 12, 25), dt.date(2027, 12, 27),
        # 2028
        dt.date(2028, 1, 3), dt.date(2028, 1, 4), dt.date(2028, 1, 5),
        dt.date(2028, 1, 6), dt.date(2028, 1, 7), dt.date(2028, 1, 10),
        dt.date(2028, 2, 15), dt.date(2028, 3, 24), dt.date(2028, 4, 14),
        dt.date(2028, 5, 1), dt.date(2028, 5, 8), dt.date(2028, 5, 31),
        dt.date(2028, 6, 5), dt.date(2028, 8, 9), dt.date(2028, 10, 16),
        dt.date(2028, 11, 30), dt.date(2028, 12, 25),
        # 2029
        dt.date(2029, 1, 1), dt.date(2029, 1, 2), dt.date(2029, 2, 5),
        dt.date(2029, 2, 12), dt.date(2029, 3, 30), dt.date(2029, 4, 13),
        dt.date(2029, 5, 1), dt.date(2029, 5, 28), dt.date(2029, 6, 25),
        dt.date(2029, 8, 9), dt.date(2029, 10, 5), dt.date(2029, 11, 19),
        dt.date(2029, 12, 25),
        # 2030
        dt.date(2030, 1, 1), dt.date(2030, 2, 4), dt.date(2030, 2, 5),
        dt.date(2030, 3, 5), dt.date(2030, 4, 19), dt.date(2030, 5, 1),
        dt.date(2030, 5, 13), dt.date(2030, 5, 17), dt.date(2030, 8, 9),
        dt.date(2030, 10, 25), dt.date(2030, 12, 25),
    ],
}


# Map ISO currency codes to the region calendar used for settlement holidays.
CURRENCY_TO_REGION: dict[str, str] = {
    "USD": "US",
    "EUR": "EU",
    "GBP": "UK",
    "JPY": "JP",
    "CNY": "CN",
    "CNH": "CN",
    "HKD": "HK",
    "SGD": "SG",
    "KRW": "KR",
    "TWD": "TW",
    "INR": "IN",
    "IDR": "ID",
    "AUD": "AU",
    "NZD": "NZ",
    "CAD": "CA",
    "CHF": "CH",
    "MXN": "MX",
    "BRL": "BR",
    "ZAR": "ZA",
    "TRY": "TR",
    "NOK": "NO",
    "SEK": "SE",
    "PLN": "PL",
    "CZK": "CZ",
    "HUF": "HU",
    "THB": "TH",
    "MYR": "MY",
    "PHP": "PH",
}

_DYNAMIC_REGION_HOLIDAYS_CACHE: dict[str, set[dt.date]] = {}


def _get_dynamic_region_holidays(region: str) -> set[dt.date]:
    """Return holiday dates for ``region`` across 2020..2030 using hardcoded, QuantLib, or holidays pkg."""
    if region in HOLIDAYS_BY_REGION:
        return set(HOLIDAYS_BY_REGION[region])
    if region in _DYNAMIC_REGION_HOLIDAYS_CACHE:
        return _DYNAMIC_REGION_HOLIDAYS_CACHE[region]

    dates: set[dt.date] = set()
    # 1. Try python-holidays library first (fast and broad ISO coverage)
    try:
        import holidays as py_holidays
        country_cal = py_holidays.country_holidays(region, years=range(2020, 2031))
        dates.update(country_cal.keys())
    except Exception:
        pass

    # 2. Supplement with QuantLib settlement calendar where available
    try:
        import QuantLib as ql
        ql_map = {
            "KR": lambda: ql.SouthKorea(ql.SouthKorea.Settlement),
            "TW": ql.Taiwan,
            "IN": ql.India,
            "ID": ql.Indonesia,
            "AU": ql.Australia,
            "NZ": ql.NewZealand,
            "CA": ql.Canada,
            "CH": ql.Switzerland,
            "MX": ql.Mexico,
            "BR": ql.Brazil,
            "ZA": ql.SouthAfrica,
            "TR": ql.Turkey,
            "NO": ql.Norway,
            "SE": ql.Sweden,
            "PL": ql.Poland,
            "CZ": ql.CzechRepublic,
            "HU": ql.Hungary,
            "TH": ql.Thailand,
        }
        if region in ql_map:
            cal = ql_map[region]()
            cur = dt.date(2020, 1, 1)
            end = dt.date(2030, 12, 31)
            while cur <= end:
                if cur.weekday() < 5:
                    qd = ql.Date(cur.day, cur.month, cur.year)
                    if not cal.isBusinessDay(qd):
                        dates.add(cur)
                cur += dt.timedelta(days=1)
    except Exception:
        pass

    _DYNAMIC_REGION_HOLIDAYS_CACHE[region] = dates
    return dates


def _is_weekend(d: dt.date) -> bool:
    return d.weekday() >= 5  # Sat=5, Sun=6


def _all_holidays() -> list[dt.date]:
    """Return a flat list of all holidays across all regions (deduplicated)."""
    seen = set()
    out = []
    for region_list in HOLIDAYS_BY_REGION.values():
        for d in region_list:
            if d not in seen:
                seen.add(d)
                out.append(d)
    return sorted(out)


_ALL_HOLIDAYS_FLAT: list[dt.date] = _all_holidays()


# =============================================================================
# Business day & Joint Calendar helpers (LSEG FxDatesAndRates conventions)
# =============================================================================


def _add_business_days(d: dt.date, n: int) -> dt.date:
    """Add ``n`` business days to ``d``. ``n`` may be negative."""
    step = 1 if n >= 0 else -1
    remaining = abs(n)
    cur = d
    while remaining > 0:
        cur = cur + dt.timedelta(days=step)
        if not _is_weekend(cur):
            remaining -= 1
    return cur


def _last_business_day_of_month(year: int, month: int) -> dt.date:
    """Return the last business day of ``month`` in ``year``."""
    if month == 12:
        next_month = dt.date(year + 1, 1, 1)
    else:
        next_month = dt.date(year, month + 1, 1)
    last_day = next_month - dt.timedelta(days=1)
    while _is_weekend(last_day):
        last_day -= dt.timedelta(days=1)
    return last_day


def get_holidays_for_regions(regions: list[str]) -> set[dt.date]:
    """Return the union of holidays for the requested ``regions``."""
    out: set[dt.date] = set()
    for region in regions:
        out |= _get_dynamic_region_holidays(region)
    return out


def _clean_pair_code(pair: str | None) -> str:
    if not pair:
        return ""
    clean = (
        pair.upper()
        .replace("CURNCY", "")
        .replace("/", "")
        .replace("-", "")
        .replace("_", "")
        .replace(" ", "")
        .strip()
    )
    return clean[:6] if len(clean) >= 6 else clean


def get_holidays_for_pair(pair: str) -> set[dt.date]:
    """Return the union of holidays for the two currencies in ``pair``.

    ``pair`` is expected to be a 6-character ISO FX pair such as ``EURUSD``.
    If the pair is unknown or the currencies are not mapped, falls back to US.
    """
    clean = _clean_pair_code(pair)
    if len(clean) == 6:
        base_ccy = clean[:3]
        quote_ccy = clean[3:]
        regions = [
            CURRENCY_TO_REGION[c]
            for c in (base_ccy, quote_ccy)
            if c in CURRENCY_TO_REGION
        ]
        if regions:
            return get_holidays_for_regions(regions)
    return get_holidays_for_regions(["US"])


def is_joint_business_day(d: dt.date, pair: str | None = None) -> bool:
    """Return True if ``d`` is a valid joint settlement business day for ``pair``."""
    if _is_weekend(d):
        return False
    hols = get_holidays_for_pair(pair) if pair else get_holidays_for_regions(["US"])
    return d not in hols


def add_joint_business_days(d: dt.date, n: int, pair: str | None = None) -> dt.date:
    """Add ``n`` joint business days to ``d`` using the pair's combined holiday calendar."""
    if n == 0:
        return d
    step = 1 if n > 0 else -1
    remaining = abs(n)
    cur = d
    hols = get_holidays_for_pair(pair) if pair else get_holidays_for_regions(["US"])
    while remaining > 0:
        cur = cur + dt.timedelta(days=step)
        if not _is_weekend(cur) and cur not in hols:
            remaining -= 1
    return cur


def last_joint_business_day_of_month(year: int, month: int, pair: str | None = None) -> dt.date:
    """Return the last joint settlement business day of ``month`` in ``year`` for ``pair``."""
    if month == 12:
        next_month = dt.date(year + 1, 1, 1)
    else:
        next_month = dt.date(year, month + 1, 1)
    last_day = next_month - dt.timedelta(days=1)
    hols = get_holidays_for_pair(pair) if pair else get_holidays_for_regions(["US"])
    while _is_weekend(last_day) or last_day in hols:
        last_day -= dt.timedelta(days=1)
    return last_day


def get_spot_lag(pair: str) -> int:
    """Return standard market spot settlement lag in business days (T+1 or T+2)."""
    clean = _clean_pair_code(pair)
    if clean in {"USDCAD", "CADUSD", "USDTRY", "TRYUSD", "USDPHP", "PHPUSD", "USDRUB", "RUBUSD"}:
        return 1
    return 2


def get_spot_date(trade_date: dt.date, pair: str) -> dt.date:
    """Compute the spot value date from ``trade_date`` following LSEG FxDatesAndRates rules."""
    lag = get_spot_lag(pair)
    spot = add_joint_business_days(trade_date, lag, pair=pair)
    # Ensure USD settlement holiday is also respected on Spot date
    us_hols = get_holidays_for_regions(["US"])
    while not is_joint_business_day(spot, pair=pair) or spot in us_hols:
        spot += dt.timedelta(days=1)
    return spot


def _roll_modified_following_eom(spot_date: dt.date, months: int, pair: str) -> dt.date:
    """Roll ``spot_date`` forward by ``months`` using Modified Following and the End-End (EOM) rule."""
    total_month = (spot_date.year * 12 + (spot_date.month - 1)) + months
    target_year = total_month // 12
    target_month = (total_month % 12) + 1

    spot_is_eom = spot_date == last_joint_business_day_of_month(spot_date.year, spot_date.month, pair=pair)
    if spot_is_eom:
        return last_joint_business_day_of_month(target_year, target_month, pair=pair)

    max_day = calendar.monthrange(target_year, target_month)[1]
    candidate = dt.date(target_year, target_month, min(spot_date.day, max_day))
    if is_joint_business_day(candidate, pair=pair):
        return candidate

    # Roll forward (Following) unless it crosses into next month (Modified Following)
    fwd = add_joint_business_days(candidate, 1, pair=pair)
    if fwd.month == target_month:
        return fwd
    return last_joint_business_day_of_month(target_year, target_month, pair=pair)


def get_standard_pillar_dates(
    trade_date: dt.date,
    pair: str,
    tenors: list[str] | None = None,
) -> dict[str, dt.date]:
    """Return LSEG FxDatesAndRates value dates for standard FX forward tenors."""
    default_tenors = [
        "ON", "TN", "Spot", "SN",
        "1W", "2W", "3W",
        "1M", "2M", "3M", "4M", "5M", "6M", "9M", "12M", "1Y", "18M", "2Y",
    ]
    req_tenors = tenors if tenors is not None else default_tenors
    spot = get_spot_date(trade_date, pair)
    on_date = add_joint_business_days(trade_date, 1, pair=pair)
    sn_date = add_joint_business_days(spot, 1, pair=pair)

    out: dict[str, dt.date] = {}
    for t in req_tenors:
        tu = t.upper().strip()
        if tu == "ON":
            out[t] = on_date
        elif tu == "TN":
            out[t] = spot
        elif tu == "SPOT":
            out[t] = spot
        elif tu == "SN":
            out[t] = sn_date
        elif tu.endswith("W") and tu[:-1].isdigit():
            weeks = int(tu[:-1])
            cand = spot + dt.timedelta(days=7 * weeks)
            if not is_joint_business_day(cand, pair=pair):
                cand = add_joint_business_days(cand, 1, pair=pair)
            out[t] = cand
        elif tu.endswith("M") and tu[:-1].isdigit():
            months = int(tu[:-1])
            out[t] = _roll_modified_following_eom(spot, months, pair)
        elif tu.endswith("Y") and tu[:-1].isdigit():
            years = int(tu[:-1])
            out[t] = _roll_modified_following_eom(spot, years * 12, pair)
    return out


# =============================================================================
# Detection functions
# =============================================================================


def is_month_end(d: dt.date, window_days: int = 3) -> bool:
    """True if ``d`` is within the last ``window_days`` business days of the month."""
    last_bday = _last_business_day_of_month(d.year, d.month)
    window_start = _add_business_days(last_bday, -(window_days - 1))
    return window_start <= d <= last_bday


def is_quarter_end(d: dt.date, window_days: int = 3) -> bool:
    """True if ``d`` is within the last ``window_days`` business days of a quarter-end month."""
    if d.month not in (3, 6, 9, 12):
        return False
    return is_month_end(d, window_days)


def is_year_end(d: dt.date, window_days: int = 5) -> bool:
    """True if ``d`` is within the last ``window_days`` business days of December."""
    if d.month != 12:
        return False
    last_bday = _last_business_day_of_month(d.year, 12)
    window_start = _add_business_days(last_bday, -(window_days - 1))
    return window_start <= d <= last_bday


def is_imm(d: dt.date) -> bool:
    """True if ``d`` is the 3rd Wednesday of Mar/Jun/Sep/Dec (IMM expiry)."""
    if d.month not in (3, 6, 9, 12):
        return False
    if not (15 <= d.day <= 21):
        return False
    return d.weekday() == 2  # Wednesday


def is_holiday_window(
    d: dt.date,
    pair: str | None = None,
    pre_days: int = HOLIDAY_WINDOW_PRE,
    post_days: int = HOLIDAY_WINDOW_POST,
) -> bool:
    """True if ``d`` is within ``pre_days``/+``post_days`` business days of a holiday.

    When ``pair`` is supplied the holiday calendar is restricted to the two
    currencies in the pair; otherwise the US calendar is used.
    """
    holidays = (
        get_holidays_for_pair(pair)
        if pair is not None
        else get_holidays_for_regions(["US"])
    )
    for h in holidays:
        if _add_business_days(h, -pre_days) <= d <= _add_business_days(h, post_days):
            return True
    return False


# Map ISO currency codes to central bank meeting keys in economic calendar
CURRENCY_TO_CENTRAL_BANK: dict[str, str] = {
    "USD": "FOMC",
    "EUR": "ECB",
    "JPY": "BOJ",
    "GBP": "BOE",
    "AUD": "RBA",
    "CNH": "PBOC",
    "CNY": "PBOC",
    "CAD": "BOC",
    "NZD": "RBNZ",
    "KRW": "BOK",
    "BRL": "BCB",
    "MXN": "BANXICO",
    "TRY": "CBRT",
    "ZAR": "SARB",
}

_CB_DATES_CACHE: dict[str, set[dt.date]] = {}


def get_cb_dates_for_currency(ccy: str) -> set[dt.date]:
    """Return the set of central bank meeting dates for currency ``ccy``."""
    cb_key = CURRENCY_TO_CENTRAL_BANK.get(ccy.upper().strip())
    if not cb_key:
        return set()
    if cb_key in _CB_DATES_CACHE:
        return _CB_DATES_CACHE[cb_key]
    raw_list = _EC_HARDCODED.get(cb_key, [])
    dates: set[dt.date] = set()
    for s in raw_list:
        try:
            dates.add(dt.date.fromisoformat(str(s)[:10]))
        except Exception:
            pass
    _CB_DATES_CACHE[cb_key] = dates
    return dates


def get_cb_dates_for_pair(pair: str) -> set[dt.date]:
    """Return union of central bank meeting dates for currencies in ``pair``."""
    clean = _clean_pair_code(pair)
    if len(clean) >= 6:
        base_ccy = clean[:3]
        quote_ccy = clean[3:6]
        return get_cb_dates_for_currency(base_ccy) | get_cb_dates_for_currency(quote_ccy)
    return get_cb_dates_for_currency("USD")


def is_central_bank_meeting(d: dt.date, pair: str | None = None) -> bool:
    """True if ``d`` is a central bank rate decision date for ``pair`` (or FOMC if pair is None)."""
    if pair is not None:
        return d in get_cb_dates_for_pair(pair)
    return d in get_cb_dates_for_currency("USD")


TURN_CHECKS: dict[str, Callable[[dt.date], bool]] = {
    "Month-End": is_month_end,
    "Quarter-End": is_quarter_end,
    "Year-End": is_year_end,
    "IMM": is_imm,
    "Central-Bank": is_central_bank_meeting,
}


def detect_turn(
    d: dt.date, pair: str | None = None, types: list[str] | None = None
) -> str:
    """Return the highest-priority turn type matching ``d``, or ``""`` if none.

    Priority: IMM > Year-End > Quarter-End > Month-End > Central-Bank > Holiday.
    ``types`` filters the set of considered types; ``None`` defaults to TURN_PRIORITY.
    """
    priority_list = TURN_PRIORITY if types is None else EXTENDED_TURN_PRIORITY
    active = set(types) if types is not None else set(TURN_PRIORITY)
    for ttype in priority_list:
        if ttype not in active:
            continue
        if ttype == "Holiday":
            if is_holiday_window(d, pair=pair):
                return ttype
        elif ttype == "Central-Bank":
            if is_central_bank_meeting(d, pair=pair):
                return ttype
        elif TURN_CHECKS[ttype](d):
            return ttype
    return ""


def next_turn(
    from_date: dt.date,
    pair: str | None = None,
    types: list[str] | None = None,
    lookahead_days: int = 60,
) -> tuple[dt.date | None, str]:
    """Return the next (turn_date, turn_type) within ``lookahead_days``, else (None, "")."""
    for i in range(1, lookahead_days + 1):
        d = from_date + dt.timedelta(days=i)
        t = detect_turn(d, pair=pair, types=types)
        if t:
            return d, t
    return None, ""


def _resolve_turn_signature(
    turn_type: str,
    turn_start: dt.date,
    turn_end: dt.date,
    pair: str | None,
) -> str:
    """Classify the market-specific signature of a turn for historical analog matching."""
    clean = _clean_pair_code(pair)
    accrual_days = (turn_end - turn_start).days

    if turn_type == "Year-End":
        return "Year-End"

    if turn_type == "Quarter-End":
        if "JPY" in clean and turn_start.month == 3:
            return "JP-Fiscal-Year-End"
        if "JPY" in clean and turn_start.month == 9:
            return "JP-Fiscal-Half-Year"
        if any(c in clean for c in ("CNH", "CNY")) and turn_start.month == 9 and accrual_days >= 5:
            return "CN-Golden-Week"
        q_idx = turn_start.month // 3
        return f"Quarter-End-Q{q_idx}"

    if turn_type == "Month-End":
        if any(c in clean for c in ("CNH", "CNY", "KRW", "TWD", "HKD", "SGD")) and turn_start.month in (1, 2) and accrual_days >= 5:
            return "Lunar-New-Year"
        return "Month-End"

    if turn_type == "Holiday":
        oct_1 = dt.date(turn_start.year, 10, 1)
        if any(c in clean for c in ("CNH", "CNY")) and (turn_start <= oct_1 < turn_end or turn_start.month == 10) and accrual_days >= 5:
            return "CN-Golden-Week"
        if any(c in clean for c in ("CNH", "CNY")) and turn_start.month == 9 and accrual_days >= 4:
            return "CN-Mid-Autumn"
        if any(c in clean for c in ("CNH", "CNY", "KRW", "TWD", "HKD", "SGD")) and turn_start.month in (1, 2) and accrual_days >= 5:
            return "Lunar-New-Year"
        if "KRW" in clean and turn_start.month in (9, 10) and accrual_days >= 4:
            return "KR-Chuseok"
        return "Holiday"

    return turn_type


def get_turns_in_interval(
    start_date: dt.date | str,
    end_date: dt.date | str,
    pair: str | None = None,
    types: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Return all discrete turn boundary events occurring strictly within (start_date, end_date].

    Computes exact market-specific joint settlement windows:
    - ``turn_start`` (and ``turn_date``): Last good joint settlement date on or before the boundary.
    - ``turn_end``: First good joint settlement date strictly after the boundary / holiday cluster.
    - ``accrual_days``: ``(turn_end - turn_start).days`` (exact calendar nights across the turn).
    - ``turn_days``: ``max(WINDOW_DAYS[turn_type], accrual_days)`` (effective turn window days).
    - ``signature``: Market-specific signature (e.g. ``Year-End``, ``JP-Fiscal-Year-End``, ``CN-Golden-Week``, ``Lunar-New-Year``).
    """
    if isinstance(start_date, str):
        start_date = dt.date.fromisoformat(start_date[:10])
    if isinstance(end_date, str):
        end_date = dt.date.fromisoformat(end_date[:10])

    if end_date <= start_date:
        return []

    active = set(types) if types is not None else {"IMM", "Year-End", "Quarter-End", "Month-End", "Holiday"}
    turns_by_start: dict[dt.date, dict[str, Any]] = {}

    # 1. Scan calendar days for Month-End / Quarter-End / Year-End (on pair's joint calendar), IMM, and optional Central-Bank
    cur = start_date + dt.timedelta(days=1)
    while cur <= end_date:
        if cur.weekday() < 5:
            detected: list[str] = []
            last_joint_bday = last_joint_business_day_of_month(cur.year, cur.month, pair=pair)
            if cur == last_joint_bday:
                if cur.month == 12:
                    if "Year-End" in active:
                        detected.append("Year-End")
                elif cur.month in (3, 6, 9):
                    if "Quarter-End" in active:
                        detected.append("Quarter-End")
                else:
                    if "Month-End" in active:
                        detected.append("Month-End")

            if is_imm(cur) and "IMM" in active and is_joint_business_day(cur, pair=pair):
                detected.append("IMM")

            if "Central-Bank" in active and is_central_bank_meeting(cur, pair=pair):
                detected.append("Central-Bank")

            if detected:
                best_type = sorted(detected, key=lambda t: EXTENDED_TURN_PRIORITY.index(t))[0]
                t_start = cur
                t_end = add_joint_business_days(t_start, 1, pair=pair)
                accrual_days = max(1, (t_end - t_start).days)
                win_days = max(WINDOW_DAYS.get(best_type, 1), accrual_days)
                sig = _resolve_turn_signature(best_type, t_start, t_end, pair)
                boundary_day = calendar.monthrange(cur.year, cur.month)[1]
                boundary_date = dt.date(cur.year, cur.month, boundary_day) if best_type in ("Year-End", "Quarter-End", "Month-End") else cur
                turns_by_start[t_start] = {
                    "turn_date": t_start,
                    "turn_start": t_start,
                    "turn_end": t_end,
                    "boundary_date": boundary_date,
                    "accrual_days": accrual_days,
                    "turn_days": win_days,
                    "turn_type": best_type,
                    "signature": sig,
                    "description": f"{sig} ({best_type}) turn {t_start.isoformat()} -> {t_end.isoformat()} ({accrual_days}d)",
                }
        cur += dt.timedelta(days=1)

    # 2. Scan for standalone multi-day regional holiday clusters (Lunar New Year, Golden Week, Chuseok, etc.)
    if "Holiday" in active:
        cur_bday = start_date + dt.timedelta(days=1)
        while cur_bday <= end_date and not is_joint_business_day(cur_bday, pair=pair):
            cur_bday += dt.timedelta(days=1)
        while cur_bday <= end_date:
            next_bday = add_joint_business_days(cur_bday, 1, pair=pair)
            gap_days = (next_bday - cur_bday).days
            # A gap of >= 5 calendar days (e.g. LNY, Golden Week, Chuseok) that is not already a month-end turn
            if gap_days >= 5 and cur_bday not in turns_by_start:
                sig = _resolve_turn_signature("Holiday", cur_bday, next_bday, pair)
                if sig in ("Lunar-New-Year", "CN-Golden-Week", "KR-Chuseok") or types == ["Holiday"]:
                    turns_by_start[cur_bday] = {
                        "turn_date": cur_bday,
                        "turn_start": cur_bday,
                        "turn_end": next_bday,
                        "boundary_date": cur_bday + dt.timedelta(days=1),
                        "accrual_days": gap_days,
                        "turn_days": gap_days,
                        "turn_type": "Holiday",
                        "signature": sig,
                        "description": f"{sig} holiday turn {cur_bday.isoformat()} -> {next_bday.isoformat()} ({gap_days}d)",
                    }
            cur_bday = next_bday

    return [turns_by_start[k] for k in sorted(turns_by_start.keys())]


def get_central_bank_meetings(
    pair: str | None = None,
    start_date: dt.date | str | None = None,
    end_date: dt.date | str | None = None,
) -> list[dict[str, Any]]:
    """Return all central bank rate decision meetings for currencies in ``pair`` within [start_date, end_date]."""
    if start_date is None:
        start_date = dt.date.today()
    elif isinstance(start_date, str):
        start_date = dt.date.fromisoformat(start_date[:10])

    if end_date is None:
        end_date = start_date + dt.timedelta(days=365)
    elif isinstance(end_date, str):
        end_date = dt.date.fromisoformat(end_date[:10])

    clean = _clean_pair_code(pair) if pair else "USD"
    if len(clean) >= 6:
        base_ccy = clean[:3]
        quote_ccy = clean[3:6]
        ccy_legs = [(base_ccy, "base"), (quote_ccy, "quote")]
    else:
        ccy_legs = [(clean[:3], "quote")]

    meetings: list[dict[str, Any]] = []
    for ccy, leg in ccy_legs:
        cb_key = CURRENCY_TO_CENTRAL_BANK.get(ccy)
        if not cb_key:
            continue
        dates_list = _EC_HARDCODED.get(cb_key, [])
        for d_str in dates_list:
            try:
                d = dt.date.fromisoformat(str(d_str)[:10])
                if start_date <= d <= end_date:
                    meetings.append({
                        "meeting_date": d,
                        "central_bank": cb_key,
                        "currency": ccy,
                        "leg": leg,
                        "description": f"{cb_key} ({ccy}) rate decision on {d.isoformat()}",
                    })
            except Exception:
                pass

    return sorted(meetings, key=lambda x: (x["meeting_date"], x["leg"]))


def compute_turn_jump_premium(
    spot: float,
    points_actual: float,
    points_smooth: float,
    pair: str,
    turn_type: TurnType = "Year-End",
    turn_days: int | None = None,
) -> dict[str, float]:
    """
    Computes the discrete annualized turn jump rate (in bps) and point contribution
    for contracts spanning calendar regulatory turns (Fei, 2023; Borio et al., 2018).

    Aligned with FXForwardPricer.pip_scale(pair) and FXForwardPricer.basis_divisor(pair).
    """
    if spot <= 0.0:
        raise ValueError(f"Spot FX rate must be strictly positive, got {spot}")

    from src.pricing.fx_forward_pricer import FXForwardPricer

    pip_scale = FXForwardPricer.pip_scale(pair)
    basis_divisor = FXForwardPricer.basis_divisor(pair)

    days = turn_days or WINDOW_DAYS.get(turn_type, 5)
    days = max(days, 1)

    points_turn = points_actual - points_smooth
    outright_turn_impact = points_turn / pip_scale

    jump_rate_annualized = (outright_turn_impact / spot) * (basis_divisor / float(days))
    jump_rate_bps = jump_rate_annualized * 10000.0

    return {
        "points_turn": float(points_turn),
        "turn_window_days": float(days),
        "turn_jump_rate_bps": float(jump_rate_bps),
        "annualized_rate_pct": float(jump_rate_annualized * 100.0),
    }
