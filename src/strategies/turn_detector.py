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

TurnType = Literal[
    "Month-End", "Quarter-End", "Year-End", "IMM",
    "Tax-Fiscal", "Holiday", "Central-Bank", "Seasonality",
]

# Priority order — most specific wins when dates overlap
# (e.g. the 3rd Wed of Dec is both "IMM" and "Year-End" → return "IMM")
TURN_PRIORITY: list[str] = ["IMM", "Year-End", "Quarter-End", "Month-End", "Holiday"]
EXTENDED_TURN_PRIORITY: list[str] = [
    "IMM", "Year-End", "Quarter-End", "Month-End",
    "Tax-Fiscal", "Central-Bank", "Holiday", "Seasonality",
]

# Per-type window sizes (in business days), per academic literature
WINDOW_DAYS: dict[str, int] = {
    "Month-End":   3,   # Aydoğan & Booth (2003)
    "Quarter-End": 3,   # Borio et al. (2018) — BIS
    "Year-End":    5,   # Fei (2023)
    "IMM":         1,   # 3rd Wednesday of Mar/Jun/Sep/Dec
    "Tax-Fiscal":  1,
    "Central-Bank": 1,
    "Seasonality": 1,
}

# Asymmetric holiday window — pre-holiday dominates per Fabozzi et al. (1994)
HOLIDAY_WINDOW_PRE: int = 3
HOLIDAY_WINDOW_POST: int = 1


# Hardcoded holiday calendars: US, EU, UK, JP, CN, HK, SG.
# Extended through 2030. Additional currencies are populated via QuantLib / holidays.
HOLIDAYS_BY_REGION: dict[str, list[dt.date]] = {
    "US": [
        # US Fedwire FX settlement calendar (matches QuantLib UnitedStates.FederalReserve):
        # Excludes NYSE equity Good Friday; includes Columbus Day & Veterans Day;
        # follows Federal Reserve Saturday-open rule (Friday stays open when holiday is Saturday).
        # 2024
        dt.date(2024, 1, 1),   # New Year's Day
        dt.date(2024, 1, 15),  # MLK Day
        dt.date(2024, 2, 19),  # Presidents' Day
        dt.date(2024, 5, 27),  # Memorial Day
        dt.date(2024, 6, 19),  # Juneteenth
        dt.date(2024, 7, 4),   # Independence Day
        dt.date(2024, 9, 2),   # Labor Day
        dt.date(2024, 10, 14), # Columbus Day
        dt.date(2024, 11, 11), # Veterans Day
        dt.date(2024, 11, 28), # Thanksgiving
        dt.date(2024, 12, 25), # Christmas
        # 2025
        dt.date(2025, 1, 1),
        dt.date(2025, 1, 20),
        dt.date(2025, 2, 17),
        dt.date(2025, 5, 26),
        dt.date(2025, 6, 19),
        dt.date(2025, 7, 4),
        dt.date(2025, 9, 1),
        dt.date(2025, 10, 13),
        dt.date(2025, 11, 11),
        dt.date(2025, 11, 27),
        dt.date(2025, 12, 25),
        # 2026 (July 4 = Sat -> Fedwire open Fri Jul 3)
        dt.date(2026, 1, 1),
        dt.date(2026, 1, 19),
        dt.date(2026, 2, 16),
        dt.date(2026, 5, 25),
        dt.date(2026, 6, 19),
        dt.date(2026, 9, 7),
        dt.date(2026, 10, 12),
        dt.date(2026, 11, 11),
        dt.date(2026, 11, 26),
        dt.date(2026, 12, 25),
        # 2027 (Jun 19, Dec 25 = Sat -> open Fri; Jul 4 = Sun -> closed Mon Jul 5)
        dt.date(2027, 1, 1),
        dt.date(2027, 1, 18),
        dt.date(2027, 2, 15),
        dt.date(2027, 5, 31),
        dt.date(2027, 7, 5),
        dt.date(2027, 9, 6),
        dt.date(2027, 10, 11),
        dt.date(2027, 11, 11),
        dt.date(2027, 11, 25),
        # 2028 (Jan 1, Nov 11 = Sat -> open Fri)
        dt.date(2028, 1, 17),
        dt.date(2028, 2, 21),
        dt.date(2028, 5, 29),
        dt.date(2028, 6, 19),
        dt.date(2028, 7, 4),
        dt.date(2028, 9, 4),
        dt.date(2028, 10, 9),
        dt.date(2028, 11, 23),
        dt.date(2028, 12, 25),
        # 2029 (Nov 11 = Sun -> closed Mon Nov 12)
        dt.date(2029, 1, 1),
        dt.date(2029, 1, 15),
        dt.date(2029, 2, 19),
        dt.date(2029, 5, 28),
        dt.date(2029, 6, 19),
        dt.date(2029, 7, 4),
        dt.date(2029, 9, 3),
        dt.date(2029, 10, 8),
        dt.date(2029, 11, 12),
        dt.date(2029, 11, 22),
        dt.date(2029, 12, 25),
        # 2030
        dt.date(2030, 1, 1),
        dt.date(2030, 1, 21),
        dt.date(2030, 2, 18),
        dt.date(2030, 5, 27),
        dt.date(2030, 6, 19),
        dt.date(2030, 7, 4),
        dt.date(2030, 9, 2),
        dt.date(2030, 10, 14),
        dt.date(2030, 11, 11),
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
        dt.date(2026, 9, 25), dt.date(2026, 10, 1),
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

_ASIAN_LOCAL_CURRENCIES: frozenset[str] = frozenset({
    "CNH", "CNY", "JPY", "HKD", "SGD", "KRW", "TWD", "INR", "THB", "IDR", "MYR", "PHP",
})

# Supplemental regional bank holidays not covered cleanly by generic calendars (2024-2030)
_ID_LEBARAN_DATES: tuple[dt.date, ...] = (
    # 2024 Idul Fitri + Cuti Bersama (Apr 8-15)
    dt.date(2024, 4, 8), dt.date(2024, 4, 9), dt.date(2024, 4, 10),
    dt.date(2024, 4, 11), dt.date(2024, 4, 12), dt.date(2024, 4, 15),
    # 2025 Idul Fitri + Cuti Bersama (Mar 31-Apr 4)
    dt.date(2025, 3, 31), dt.date(2025, 4, 1), dt.date(2025, 4, 2),
    dt.date(2025, 4, 3), dt.date(2025, 4, 4),
    # 2026 Idul Fitri + Cuti Bersama (Mar 19-25)
    dt.date(2026, 3, 19), dt.date(2026, 3, 20), dt.date(2026, 3, 23),
    dt.date(2026, 3, 24), dt.date(2026, 3, 25),
    # 2027 Idul Fitri + Cuti Bersama (Mar 8-12)
    dt.date(2027, 3, 8), dt.date(2027, 3, 9), dt.date(2027, 3, 10),
    dt.date(2027, 3, 11), dt.date(2027, 3, 12),
    # 2028 Idul Fitri + Cuti Bersama (Feb 25-Mar 1)
    dt.date(2028, 2, 25), dt.date(2028, 2, 28), dt.date(2028, 2, 29),
    dt.date(2028, 3, 1),
    # 2029 Idul Fitri + Cuti Bersama (Feb 13-16)
    dt.date(2029, 2, 13), dt.date(2029, 2, 14), dt.date(2029, 2, 15),
    dt.date(2029, 2, 16),
    # 2030 Idul Fitri + Cuti Bersama (Feb 4-7)
    dt.date(2030, 2, 4), dt.date(2030, 2, 5), dt.date(2030, 2, 6),
    dt.date(2030, 2, 7),
)

_ID_LEBARAN_SET: frozenset[dt.date] = frozenset(_ID_LEBARAN_DATES)

_SUPPLEMENTAL_ASIAN_HOLIDAYS: dict[str, tuple[dt.date, ...]] = {
    "ID": _ID_LEBARAN_DATES,
    "IN": (
        # India Annual Bank Closing (Apr 1) + Diwali / Laxmi Puja bank holiday cluster
        dt.date(2024, 4, 1), dt.date(2024, 11, 1),
        dt.date(2025, 4, 1), dt.date(2025, 10, 20), dt.date(2025, 10, 21),
        dt.date(2026, 4, 1), dt.date(2026, 11, 9), dt.date(2026, 11, 10),
        dt.date(2027, 4, 1), dt.date(2027, 10, 28), dt.date(2027, 10, 29),
        dt.date(2028, 4, 1), dt.date(2028, 10, 17), dt.date(2028, 10, 18),
        dt.date(2029, 4, 1), dt.date(2029, 11, 5), dt.date(2029, 11, 6),
        dt.date(2030, 4, 1), dt.date(2030, 10, 25), dt.date(2030, 10, 26),
    ),
}


def _load_ql_region_holidays(region: str, start_year: int, end_year: int) -> set[dt.date]:
    """Return weekday settlement holidays from QuantLib for ``region`` across [start_year, end_year]."""
    dates: set[dt.date] = set()
    try:
        import QuantLib as ql
        ql_map: dict[str, Callable[[], Any]] = {
            "US": lambda: ql.UnitedStates(ql.UnitedStates.FederalReserve),
            "EU": ql.TARGET,
            "UK": lambda: ql.UnitedKingdom(ql.UnitedKingdom.Settlement),
            "JP": ql.Japan,
            "CN": lambda: ql.China(ql.China.IB),
            "HK": ql.HongKong,
            "SG": ql.Singapore,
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
        factory = ql_map.get(region)
        if factory is None:
            return dates
        cal = factory()
        cur = dt.date(start_year, 1, 1)
        end = dt.date(end_year, 12, 31)
        while cur <= end:
            if cur.weekday() < 5 and not cal.isBusinessDay(ql.Date(cur.day, cur.month, cur.year)):
                dates.add(cur)
            cur += dt.timedelta(days=1)
    except Exception:
        pass
    return dates


def _get_dynamic_region_holidays(region: str) -> set[dt.date]:
    """Return FX settlement holiday dates for ``region`` across 2018..2030."""
    if region in _DYNAMIC_REGION_HOLIDAYS_CACHE:
        return _DYNAMIC_REGION_HOLIDAYS_CACHE[region]

    if region in HOLIDAYS_BY_REGION:
        # Hardcoded 2024-2030 + QuantLib settlement backfill for 2018-2023.
        # Do NOT call python-holidays for US (it falsely marks 2021-12-31 closed).
        hols = set(HOLIDAYS_BY_REGION[region])
        hols.update(_SUPPLEMENTAL_ASIAN_HOLIDAYS.get(region, ()))
        hols.update(_load_ql_region_holidays(region, 2018, 2023))
        _DYNAMIC_REGION_HOLIDAYS_CACHE[region] = hols
        return hols

    dates: set[dt.date] = set(_SUPPLEMENTAL_ASIAN_HOLIDAYS.get(region, ()))
    try:
        import holidays as py_holidays
        country_cal = py_holidays.country_holidays(region, years=range(2018, 2031))
        dates.update(country_cal.keys())
    except Exception:
        pass
    dates.update(_load_ql_region_holidays(region, 2018, 2030))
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
    clean = _clean_pair_code(pair)
    lag = get_spot_lag(clean)
    us_hols = _get_dynamic_region_holidays("US")
    if lag == 2 and len(clean) == 6 and ("USD" in (clean[:3], clean[3:6])):
        other_ccy = clean[3:6] if clean[:3] == "USD" else clean[:3]
        other_reg = CURRENCY_TO_REGION.get(other_ccy, "US")
        other_hols = _get_dynamic_region_holidays(other_reg)
        spot = trade_date
        remaining = lag
        while remaining > 0:
            spot += dt.timedelta(days=1)
            if not _is_weekend(spot) and spot not in other_hols:
                remaining -= 1
    else:
        spot = add_joint_business_days(trade_date, lag, pair=clean)
    # Ensure both pair legs and USD settlement holidays are respected on Spot date
    while not is_joint_business_day(spot, pair=clean) or spot in us_hols:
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


def _pair_asian_local_holidays(pair: str | None) -> tuple[str | None, set[dt.date]]:
    """Return ``(asian_ccy, local_holidays)`` when ``pair`` involves a tracked Asian local currency."""
    clean = _clean_pair_code(pair)
    candidates: list[str] = []
    if len(clean) >= 6:
        candidates = [clean[3:6], clean[:3]]
    elif len(clean) >= 3:
        candidates = [clean[:3]]
    for ccy in candidates:
        if ccy in _ASIAN_LOCAL_CURRENCIES and ccy in CURRENCY_TO_REGION:
            return ccy, _get_dynamic_region_holidays(CURRENCY_TO_REGION[ccy])
    return None, set()


def _interval_has_local_holiday(start: dt.date, end: dt.date, local_hols: set[dt.date]) -> bool:
    """Return True if at least one calendar day strictly inside ``(start, end)`` is in ``local_hols``."""
    if not local_hols or end <= start:
        return False
    cur = start + dt.timedelta(days=1)
    while cur < end:
        if cur in local_hols:
            return True
        cur += dt.timedelta(days=1)
    return False


def _resolve_turn_signature(
    turn_type: str,
    turn_start: dt.date,
    turn_end: dt.date,
    pair: str | None,
) -> str:
    """Classify the market-specific signature of a turn for historical analog matching."""
    clean = _clean_pair_code(pair)
    accrual_days = (turn_end - turn_start).days
    asian_ccy, local_hols = _pair_asian_local_holidays(clean)
    has_local_hol = _interval_has_local_holiday(turn_start, turn_end, local_hols) if asian_ccy else False

    if turn_type == "Year-End":
        return "Year-End"

    if turn_type == "Quarter-End":
        if "JPY" in clean and turn_start.month == 3:
            return "JP-Fiscal-Year-End"
        if "JPY" in clean and turn_start.month == 9:
            return "JP-Fiscal-Half-Year"
        if "INR" in clean and turn_start.month == 3:
            return "IN-Fiscal-Year-End"
        if any(c in clean for c in ("CNH", "CNY")) and turn_start.month == 9 and accrual_days >= 5:
            return "CN-Golden-Week"
        q_idx = turn_start.month // 3
        return f"Quarter-End-Q{q_idx}"

    if turn_type == "Month-End":
        if any(c in clean for c in ("CNH", "CNY")) and turn_start.month == 4 and accrual_days >= 4 and has_local_hol:
            return "CN-Labor-Day"
        if "THB" in clean and turn_start.month == 4 and accrual_days >= 4 and has_local_hol:
            return "TH-Labor-Coronation"
        if any(c in clean for c in ("CNH", "CNY")) and turn_start.month in (5, 6) and accrual_days >= 4 and has_local_hol:
            return "CN-Dragon-Boat"
        if any(c in clean for c in ("CNH", "CNY", "HKD", "KRW", "TWD", "SGD", "MYR", "IDR")) and turn_start.month in (1, 2) and accrual_days >= 5:
            return "Lunar-New-Year"
        return "Month-End"

    if turn_type == "Holiday":
        # Check Indonesia Lebaran explicitly first (dates shift earlier across lunar calendar)
        if asian_ccy == "IDR" and has_local_hol:
            cur_d = turn_start + dt.timedelta(days=1)
            while cur_d < turn_end:
                if cur_d in _ID_LEBARAN_SET:
                    return "ID-Lebaran"
                cur_d += dt.timedelta(days=1)
            if turn_start.month in (1, 2) and accrual_days >= 5:
                return "Lunar-New-Year"
            if turn_start.month in (3, 4) and accrual_days >= 5:
                return "ID-Lebaran"
            return "Holiday"

        if asian_ccy in ("CNH", "CNY") and has_local_hol:
            oct_1 = dt.date(turn_start.year, 10, 1)
            if turn_start.month in (1, 2) and accrual_days >= 5:
                return "Lunar-New-Year"
            if turn_start.month == 4 and turn_start.day <= 12 and accrual_days >= 3:
                return "CN-Qingming"
            if ((turn_start.month == 4 and turn_start.day >= 26) or (turn_start.month == 5 and turn_start.day <= 6)) and accrual_days >= 4:
                return "CN-Labor-Day"
            if ((turn_start.month == 5 and turn_start.day >= 20) or turn_start.month == 6) and accrual_days >= 3:
                return "CN-Dragon-Boat"
            if (turn_start <= oct_1 < turn_end or turn_start.month == 10) and accrual_days >= 5:
                return "CN-Golden-Week"
            if turn_start.month == 9 and accrual_days >= 3:
                return "CN-Mid-Autumn"
            return "Holiday"

        if asian_ccy == "JPY" and has_local_hol:
            if ((turn_start.month == 4 and turn_start.day >= 27) or (turn_start.month == 5 and turn_start.day <= 5)) and accrual_days >= 5:
                return "JP-Golden-Week"
            if turn_start.month == 9 and 14 <= turn_start.day <= 25 and accrual_days >= 5:
                return "JP-Silver-Week"
            return "Holiday"

        if asian_ccy == "HKD" and has_local_hol:
            if turn_start.month in (1, 2) and accrual_days >= 5:
                return "Lunar-New-Year"
            if turn_start.month in (3, 4) and accrual_days >= 5:
                return "HK-Easter-Ching-Ming"
            if turn_start.month in (9, 10) and accrual_days >= 4:
                return "HK-Mid-Autumn"
            return "Holiday"

        if asian_ccy == "SGD" and has_local_hol:
            if turn_start.month in (1, 2) and accrual_days >= 5:
                return "Lunar-New-Year"
            if turn_start.month in (3, 4, 5, 6) and accrual_days >= 4:
                return "SG-Hari-Raya"
            if turn_start.month in (10, 11) and accrual_days >= 4:
                return "SG-Deepavali"
            return "Holiday"

        if asian_ccy == "KRW" and has_local_hol:
            if turn_start.month in (1, 2) and accrual_days >= 5:
                return "Lunar-New-Year"
            if (turn_start.month == 9 or (turn_start.month == 10 and turn_start.day <= 5)) and accrual_days >= 4:
                return "KR-Chuseok"
            if turn_start.month == 10 and accrual_days >= 4:
                return "KR-Local-Holiday"
            return "Holiday"

        if asian_ccy == "TWD" and has_local_hol:
            if turn_start.month in (1, 2) and accrual_days >= 5:
                return "Lunar-New-Year"
            if turn_start.month == 4 and accrual_days >= 4:
                return "TW-Tomb-Sweeping"
            if turn_start.month in (5, 6) and accrual_days >= 4:
                return "TW-Dragon-Boat"
            if turn_start.month in (9, 10) and accrual_days >= 4:
                return "TW-Mid-Autumn"
            return "Holiday"

        if asian_ccy == "INR" and has_local_hol:
            if turn_start.month in (10, 11) and accrual_days >= 4:
                return "IN-Diwali"
            if turn_start.month == 3 and accrual_days >= 4:
                return "IN-Holi"
            return "Holiday"

        if asian_ccy == "THB" and has_local_hol:
            if turn_start.month == 4 and 6 <= turn_start.day <= 18 and accrual_days >= 4:
                return "TH-Songkran"
            if ((turn_start.month == 4 and turn_start.day >= 27) or (turn_start.month == 5 and turn_start.day <= 6)) and accrual_days >= 4:
                return "TH-Labor-Coronation"
            return "Holiday"

        if asian_ccy == "MYR" and has_local_hol:
            if turn_start.month in (1, 2) and accrual_days >= 5:
                return "Lunar-New-Year"
            if turn_start.month in (3, 4, 5, 6) and accrual_days >= 4:
                return "MY-Hari-Raya"
            return "Holiday"

        if asian_ccy == "PHP" and has_local_hol:
            if turn_start.month in (3, 4) and accrual_days >= 4:
                return "PH-Holy-Week"
            if turn_start.month == 12 and 20 <= turn_start.day <= 27 and accrual_days >= 5:
                return "PH-Christmas"
            return "Holiday"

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


def get_tn_value_window(trade_date: dt.date, pair: str | None = None) -> tuple[dt.date, dt.date, int]:
    """
    Return exact FX Tomorrow/Next (T/N) value-date window ``(v_start, v_end, period_days)``.

    Handles single-leg settlement holidays accurately (e.g. Good Friday in US when JP is open,
    or China local holidays when USD/HK are open) so realized T/N spikes align cleanly with
    market quotes without jumping over single-currency holidays.
    """
    clean = _clean_pair_code(pair) if pair else "USDJPY"
    lag = get_spot_lag(clean)
    if lag < 2:
        v_start = trade_date
        v_end = add_joint_business_days(trade_date, 1, pair=clean)
        return v_start, v_end, max(1, (v_end - v_start).days)

    raw_tom = _add_business_days(trade_date, 1)
    if is_joint_business_day(raw_tom, pair=clean):
        v_start = raw_tom
        v_end = add_joint_business_days(v_start, 1, pair=clean)
        return v_start, v_end, max(1, (v_end - v_start).days)

    # Check if raw_tom is a single-leg holiday (at least one currency center is open)
    if len(clean) == 6:
        reg_b = CURRENCY_TO_REGION.get(clean[:3], "US")
        reg_q = CURRENCY_TO_REGION.get(clean[3:6], "US")
        hol_b = _get_dynamic_region_holidays(reg_b)
        hol_q = _get_dynamic_region_holidays(reg_q)
        is_single_leg = (raw_tom not in hol_b) or (raw_tom not in hol_q)
    else:
        is_single_leg = False

    if is_single_leg:
        v_start = raw_tom
        v_end = add_joint_business_days(raw_tom, 1, pair=clean)
    else:
        v_start = add_joint_business_days(trade_date, 1, pair=clean)
        v_end = add_joint_business_days(v_start, 1, pair=clean)
    return v_start, v_end, max(1, (v_end - v_start).days)


def get_short_tenor_value_window(
    trade_date: dt.date,
    pair: str | None = None,
    tenor: str = "TN",
) -> tuple[dt.date, dt.date, int]:
    """
    Return exact FX short-tenor value-date window ``(v_start, v_end, period_days)``.

    Supports ``ON`` (``T -> next joint bday``), ``TN`` (delegates to ``get_tn_value_window``),
    and ``SN`` (``Spot -> next joint bday after Spot``), with optional slash aliases.
    """
    clean_tenor = str(tenor or "TN").upper().replace("/", "").strip()
    clean_pair = _clean_pair_code(pair) if pair else "USDJPY"
    if clean_tenor == "TN":
        return get_tn_value_window(trade_date, pair=clean_pair)
    if clean_tenor == "ON":
        v_start = trade_date
        v_end = add_joint_business_days(trade_date, 1, pair=clean_pair)
        return v_start, v_end, max(1, (v_end - v_start).days)
    if clean_tenor == "SN":
        spot = get_spot_date(trade_date, clean_pair)
        v_end = add_joint_business_days(spot, 1, pair=clean_pair)
        return spot, v_end, max(1, (v_end - spot).days)
    raise ValueError(f"Unsupported short tenor: {tenor!r}. Expected 'ON', 'TN', or 'SN'.")


def _prior_or_same_joint_bday(d: dt.date, pair: str | None = None) -> dt.date:
    """Roll ``d`` backward to the nearest joint business day on or before ``d``."""
    cur = d
    for _ in range(14):
        if is_joint_business_day(cur, pair=pair):
            return cur
        cur -= dt.timedelta(days=1)
    return d


def _classify_turn_driver(turn_type: str, signature: str) -> str:
    """Classify the structural economic driver of a turn (Regulatory, Tax-Fiscal, Holiday, Seasonality, etc.)."""
    sig = str(signature or "")
    if sig in ("JP-Fiscal-Year-End", "JP-Fiscal-Half-Year", "IN-Fiscal-Year-End") or turn_type in ("Year-End", "Quarter-End", "Month-End"):
        return "Regulatory"
    if turn_type == "Tax-Fiscal" or sig.startswith(("US-Corp-Tax", "CN-Tax-MLF", "IN-Advance-Tax")):
        return "Tax-Fiscal"
    if turn_type == "Seasonality" or sig.startswith(("JP-Gotobi", "CN-LPR", "Post-Month-End", "KR-Dividend", "TW-Dividend")):
        return "Seasonality"
    if turn_type == "Central-Bank":
        return "Central-Bank"
    if turn_type == "IMM":
        return "Market-Structure"
    if turn_type == "Holiday":
        return "Holiday"
    return "Other"


def get_turns_in_interval(
    start_date: dt.date | str,
    end_date: dt.date | str,
    pair: str | None = None,
    types: list[str] | None = None,
    turn_profile: str | None = None,
) -> list[dict[str, Any]]:
    """Return all discrete turn boundary events occurring strictly within (start_date, end_date].

    Parameters:
    - ``turn_profile``:
      - ``'core'``: structural regulatory turns (`Year-End`, `Quarter-End`), `Tax-Fiscal`, and major local `Holiday` turns.
      - ``'seasonality'``: `'core'` + `Month-End` + non-holiday `Seasonality` turns (`JP-Gotobi`, `CN-LPR`, `Post-Month-End-Reset`, dividend dates).
      - ``None`` / ``'full'``: default backward-compatible 5 categories (`IMM`, `Year-End`, `Quarter-End`, `Month-End`, `Holiday`).
    """
    if isinstance(start_date, str):
        start_date = dt.date.fromisoformat(start_date[:10])
    if isinstance(end_date, str):
        end_date = dt.date.fromisoformat(end_date[:10])

    if end_date <= start_date:
        return []

    if types is not None:
        active = set(types)
    elif turn_profile == "core":
        active = {"Year-End", "Quarter-End", "Tax-Fiscal", "Holiday"}
    elif turn_profile == "seasonality":
        active = {"Year-End", "Quarter-End", "Month-End", "Tax-Fiscal", "Holiday", "Seasonality"}
    else:
        active = {"IMM", "Year-End", "Quarter-End", "Month-End", "Holiday"}
    clean_pair = _clean_pair_code(pair)
    asian_ccy, local_hols = _pair_asian_local_holidays(pair)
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
                    "turn_driver": _classify_turn_driver(best_type, sig),
                    "signature": sig,
                    "description": f"{sig} ({best_type}) turn {t_start.isoformat()} -> {t_end.isoformat()} ({accrual_days}d)",
                }
        cur += dt.timedelta(days=1)

    # 2. Scan for standalone multi-day regional holiday clusters (China & Asian local holidays)
    if "Holiday" in active:
        min_gap = 3 if asian_ccy in ("CNH", "CNY") else (4 if asian_ccy else 5)
        cur_bday = start_date + dt.timedelta(days=1)
        while cur_bday <= end_date and not is_joint_business_day(cur_bday, pair=pair):
            cur_bday += dt.timedelta(days=1)
        while cur_bday <= end_date:
            next_bday = add_joint_business_days(cur_bday, 1, pair=pair)
            gap_days = (next_bday - cur_bday).days
            if gap_days >= min_gap and cur_bday not in turns_by_start:
                has_local = _interval_has_local_holiday(cur_bday, next_bday, local_hols) if asian_ccy else True
                if has_local:
                    sig = _resolve_turn_signature("Holiday", cur_bday, next_bday, pair)
                    if sig != "Holiday" or types == ["Holiday"]:
                        turns_by_start[cur_bday] = {
                            "turn_date": cur_bday,
                            "turn_start": cur_bday,
                            "turn_end": next_bday,
                            "boundary_date": cur_bday + dt.timedelta(days=1),
                            "accrual_days": gap_days,
                            "turn_days": gap_days,
                            "turn_type": "Holiday",
                            "turn_driver": _classify_turn_driver("Holiday", sig),
                            "signature": sig,
                            "description": f"{sig} holiday turn {cur_bday.isoformat()} -> {next_bday.isoformat()} ({gap_days}d)",
                        }
            cur_bday = next_bday

    # 3. Non-holiday Tax-Fiscal & Seasonality recurring dates across months in (start_date, end_date]
    def _register_calendar_turn(cand_raw: dt.date, ttype: str, sig_name: str, desc_prefix: str) -> None:
        t_s = _prior_or_same_joint_bday(cand_raw, pair=pair)
        if not (start_date < t_s <= end_date) or t_s in turns_by_start:
            return
        t_e = add_joint_business_days(t_s, 1, pair=pair)
        acc_d = max(1, (t_e - t_s).days)
        turns_by_start[t_s] = {
            "turn_date": t_s,
            "turn_start": t_s,
            "turn_end": t_e,
            "boundary_date": cand_raw,
            "accrual_days": acc_d,
            "turn_days": acc_d,
            "turn_type": ttype,
            "turn_driver": _classify_turn_driver(ttype, sig_name),
            "signature": sig_name,
            "description": f"{desc_prefix} ({t_s.isoformat()} -> {t_e.isoformat()})",
        }

    if active & {"Tax-Fiscal", "Seasonality"}:
        y, m = start_date.year, start_date.month
        end_ym = (end_date.year, end_date.month)
        while (y, m) <= end_ym:
            if "Tax-Fiscal" in active:
                if (not clean_pair or "USD" in clean_pair) and m in (4, 6, 9, 12):
                    _register_calendar_turn(dt.date(y, m, 15), "Tax-Fiscal", "US-Corp-Tax", "US Corporate Tax Remittance")
                if any(c in clean_pair for c in ("CNH", "CNY")) and m in (1, 4, 7, 10):
                    _register_calendar_turn(dt.date(y, m, 15), "Tax-Fiscal", "CN-Tax-MLF", "China Quarterly Tax & MLF")
                if "INR" in clean_pair and m in (3, 6, 9, 12):
                    _register_calendar_turn(dt.date(y, m, 15), "Tax-Fiscal", "IN-Advance-Tax", "India Advance Tax Installment")

            if "Seasonality" in active:
                if "JPY" in clean_pair:
                    for gday in (5, 10, 15, 20, 25):
                        _register_calendar_turn(dt.date(y, m, gday), "Seasonality", f"JP-Gotobi-{gday:02d}", f"Tokyo Gotobi Fix Day {gday}")
                if any(c in clean_pair for c in ("CNH", "CNY")):
                    _register_calendar_turn(dt.date(y, m, 20), "Seasonality", "CN-LPR-Liquidity", "China LPR Fixing & Mid-Month Liquidity")
                if "KRW" in clean_pair and m == 4:
                    _register_calendar_turn(dt.date(y, 4, 15), "Seasonality", "KR-Dividend-Season", "Korea Foreign Dividend Repatriation")
                if "TWD" in clean_pair and m in (7, 8):
                    _register_calendar_turn(dt.date(y, m, 15), "Seasonality", "TW-Dividend-Season", "Taiwan Cash Dividend Outflow")
                if (not clean_pair or any(c in clean_pair for c in ("EUR", "GBP", "JPY", "USD"))):
                    first_b = dt.date(y, m, 1)
                    while not is_joint_business_day(first_b, pair=pair) and first_b.month == m:
                        first_b += dt.timedelta(days=1)
                    if first_b.month == m:
                        _register_calendar_turn(first_b, "Seasonality", "Post-Month-End-Reset", "Post-Month-End Balance Sheet Reset")

            if m == 12:
                y, m = y + 1, 1
            else:
                m += 1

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
