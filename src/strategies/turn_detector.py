"""
Calendar-based "turn" detector for FX markets.

Detects 5 types of calendar windows where seasonal flows distort forward
points / implied yields, based on the FX market microstructure literature.

See docs/superpowers/specs/2026-06-27-quantlib-and-fwdscanner-fixes-design.md
for the academic grounding.
"""
from __future__ import annotations
import datetime as dt
from typing import Literal

TurnType = Literal["Month-End", "Quarter-End", "Year-End", "IMM", "Holiday"]

# Priority order — most specific wins when dates overlap
# (e.g. the 3rd Wed of Dec is both "IMM" and "Year-End" → return "IMM")
TURN_PRIORITY: list[str] = ["IMM", "Year-End", "Quarter-End", "Month-End", "Holiday"]

# Per-type window sizes (in business days), per academic literature
WINDOW_DAYS: dict[str, int] = {
    "Month-End":   3,   # Aydoğan & Booth (2003)
    "Quarter-End": 3,   # Borio et al. (2018) — BIS
    "Year-End":    5,   # Fei (2023)
    "IMM":         1,   # 3rd Wednesday of Mar/Jun/Sep/Dec
}

# Asymmetric holiday window — pre-holiday dominates per Fabozzi et al. (1994)
HOLIDAY_WINDOW_PRE: int = 3
HOLIDAY_WINDOW_POST: int = 1


# Hardcoded holiday calendars: US, EU, UK, JP, CN, HK, SG.
# Extended through 2030. Weekend holidays roll forward to Monday
# (handled by helper below, not here).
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
        # 2024
        dt.date(2024, 1, 1), dt.date(2024, 1, 8), dt.date(2024, 2, 11),
        dt.date(2024, 2, 12), dt.date(2024, 2, 23), dt.date(2024, 3, 20),
        dt.date(2024, 4, 29), dt.date(2024, 5, 3), dt.date(2024, 5, 4),
        dt.date(2024, 5, 5), dt.date(2024, 5, 6), dt.date(2024, 7, 15),
        dt.date(2024, 8, 11), dt.date(2024, 8, 12), dt.date(2024, 9, 16),
        dt.date(2024, 9, 22), dt.date(2024, 9, 23), dt.date(2024, 10, 14),
        dt.date(2024, 11, 3), dt.date(2024, 11, 4), dt.date(2024, 11, 23),
        # 2025
        dt.date(2025, 1, 1), dt.date(2025, 1, 13), dt.date(2025, 2, 11),
        dt.date(2025, 2, 23), dt.date(2025, 2, 24), dt.date(2025, 3, 20),
        dt.date(2025, 4, 29), dt.date(2025, 5, 3), dt.date(2025, 5, 4),
        dt.date(2025, 5, 5), dt.date(2025, 5, 6), dt.date(2025, 7, 21),
        dt.date(2025, 8, 11), dt.date(2025, 9, 15), dt.date(2025, 9, 23),
        dt.date(2025, 10, 13), dt.date(2025, 11, 3), dt.date(2025, 11, 23),
        dt.date(2025, 11, 24),
        # 2026
        dt.date(2026, 1, 1), dt.date(2026, 1, 12), dt.date(2026, 2, 11),
        dt.date(2026, 2, 23), dt.date(2026, 3, 20), dt.date(2026, 4, 29),
        dt.date(2026, 5, 3), dt.date(2026, 5, 4), dt.date(2026, 5, 5),
        dt.date(2026, 5, 6), dt.date(2026, 7, 20), dt.date(2026, 8, 11),
        dt.date(2026, 9, 21), dt.date(2026, 9, 22), dt.date(2026, 9, 23),
        dt.date(2026, 10, 12), dt.date(2026, 11, 3), dt.date(2026, 11, 23),
        # 2027
        dt.date(2027, 1, 1), dt.date(2027, 1, 11), dt.date(2027, 2, 11),
        dt.date(2027, 2, 23), dt.date(2027, 3, 21), dt.date(2027, 3, 22),
        dt.date(2027, 4, 29), dt.date(2027, 5, 3), dt.date(2027, 5, 4),
        dt.date(2027, 5, 5), dt.date(2027, 7, 19), dt.date(2027, 8, 11),
        dt.date(2027, 9, 20), dt.date(2027, 9, 22), dt.date(2027, 9, 23),
        dt.date(2027, 10, 11), dt.date(2027, 11, 3), dt.date(2027, 11, 23),
        # 2028
        dt.date(2028, 1, 1), dt.date(2028, 1, 10), dt.date(2028, 2, 11),
        dt.date(2028, 2, 23), dt.date(2028, 3, 20), dt.date(2028, 4, 29),
        dt.date(2028, 5, 3), dt.date(2028, 5, 4), dt.date(2028, 5, 5),
        dt.date(2028, 7, 17), dt.date(2028, 8, 11), dt.date(2028, 9, 18),
        dt.date(2028, 9, 22), dt.date(2028, 10, 9), dt.date(2028, 11, 3),
        dt.date(2028, 11, 23),
        # 2029
        dt.date(2029, 1, 1), dt.date(2029, 1, 8), dt.date(2029, 2, 11),
        dt.date(2029, 2, 12), dt.date(2029, 2, 23), dt.date(2029, 3, 20),
        dt.date(2029, 4, 29), dt.date(2029, 4, 30), dt.date(2029, 5, 3),
        dt.date(2029, 5, 4), dt.date(2029, 5, 5), dt.date(2029, 7, 16),
        dt.date(2029, 8, 11), dt.date(2029, 9, 17), dt.date(2029, 9, 22),
        dt.date(2029, 9, 23), dt.date(2029, 10, 8), dt.date(2029, 11, 3),
        dt.date(2029, 11, 23),
        # 2030
        dt.date(2030, 1, 1), dt.date(2030, 1, 14), dt.date(2030, 2, 11),
        dt.date(2030, 2, 23), dt.date(2030, 3, 20), dt.date(2030, 4, 29),
        dt.date(2030, 5, 3), dt.date(2030, 5, 4), dt.date(2030, 5, 5),
        dt.date(2030, 5, 6), dt.date(2030, 7, 15), dt.date(2030, 8, 11),
        dt.date(2030, 8, 12), dt.date(2030, 9, 16), dt.date(2030, 9, 22),
        dt.date(2030, 9, 23), dt.date(2030, 10, 14), dt.date(2030, 11, 3),
        dt.date(2030, 11, 4), dt.date(2030, 11, 23),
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
        dt.date(2026, 5, 1), dt.date(2026, 5, 25), dt.date(2026, 6, 19),
        dt.date(2026, 7, 1), dt.date(2026, 9, 25), dt.date(2026, 10, 1),
        dt.date(2026, 10, 19), dt.date(2026, 12, 25),
        # 2027
        dt.date(2027, 1, 1), dt.date(2027, 2, 6), dt.date(2027, 2, 8),
        dt.date(2027, 2, 9), dt.date(2027, 4, 5), dt.date(2027, 4, 6),
        dt.date(2027, 5, 3), dt.date(2027, 5, 4), dt.date(2027, 5, 31),
        dt.date(2027, 7, 1), dt.date(2027, 9, 15), dt.date(2027, 9, 16),
        dt.date(2027, 10, 1), dt.date(2027, 10, 8), dt.date(2027, 12, 24),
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
        dt.date(2030, 1, 1), dt.date(2030, 1, 2), dt.date(2030, 1, 3),
        dt.date(2030, 1, 6), dt.date(2030, 1, 7), dt.date(2030, 1, 8),
        dt.date(2030, 1, 9), dt.date(2030, 1, 10), dt.date(2030, 4, 19),
        dt.date(2030, 4, 22), dt.date(2030, 5, 1), dt.date(2030, 5, 6),
        dt.date(2030, 7, 1), dt.date(2030, 10, 1), dt.date(2030, 10, 7),
        dt.date(2030, 12, 25), dt.date(2030, 12, 26),
    ],
    "SG": [
        # 2024
        dt.date(2024, 1, 1), dt.date(2024, 2, 10), dt.date(2024, 2, 11),
        dt.date(2024, 2, 12), dt.date(2024, 3, 29), dt.date(2024, 4, 10),
        dt.date(2024, 5, 1), dt.date(2024, 5, 22), dt.date(2024, 6, 17),
        dt.date(2024, 8, 9), dt.date(2024, 9, 16), dt.date(2024, 11, 1),
        # 2025
        dt.date(2025, 1, 1), dt.date(2025, 1, 29), dt.date(2025, 1, 30),
        dt.date(2025, 3, 31), dt.date(2025, 4, 18), dt.date(2025, 5, 1),
        dt.date(2025, 5, 12), dt.date(2025, 6, 2), dt.date(2025, 8, 9),
        dt.date(2025, 10, 20), dt.date(2025, 12, 25),
        # 2026
        dt.date(2026, 1, 1), dt.date(2026, 2, 17), dt.date(2026, 2, 18),
        dt.date(2026, 3, 20), dt.date(2026, 4, 3), dt.date(2026, 5, 1),
        dt.date(2026, 5, 31), dt.date(2026, 6, 1), dt.date(2026, 8, 10),
        dt.date(2026, 11, 9), dt.date(2026, 12, 25),
        # 2027
        dt.date(2027, 1, 1), dt.date(2027, 2, 6), dt.date(2027, 2, 7),
        dt.date(2027, 2, 8), dt.date(2027, 3, 26), dt.date(2027, 5, 3),
        dt.date(2027, 5, 20), dt.date(2027, 6, 18), dt.date(2027, 8, 9),
        dt.date(2027, 10, 28), dt.date(2027, 12, 27),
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
        dt.date(2030, 1, 1), dt.date(2030, 1, 2), dt.date(2030, 1, 3),
        dt.date(2030, 1, 4), dt.date(2030, 1, 7), dt.date(2030, 1, 8),
        dt.date(2030, 1, 9), dt.date(2030, 1, 10), dt.date(2030, 1, 11),
        dt.date(2030, 1, 14), dt.date(2030, 1, 15), dt.date(2030, 1, 16),
        dt.date(2030, 1, 17), dt.date(2030, 1, 18), dt.date(2030, 1, 21),
        dt.date(2030, 1, 22), dt.date(2030, 1, 23), dt.date(2030, 1, 24),
        dt.date(2030, 1, 25), dt.date(2030, 1, 28), dt.date(2030, 1, 29),
        dt.date(2030, 1, 30), dt.date(2030, 1, 31), dt.date(2030, 2, 1),
        dt.date(2030, 2, 4), dt.date(2030, 2, 5), dt.date(2030, 2, 6),
        dt.date(2030, 2, 7), dt.date(2030, 2, 8), dt.date(2030, 2, 11),
        dt.date(2030, 2, 12), dt.date(2030, 2, 13), dt.date(2030, 2, 14),
        dt.date(2030, 2, 15), dt.date(2030, 2, 18), dt.date(2030, 2, 19),
        dt.date(2030, 2, 20), dt.date(2030, 2, 21), dt.date(2030, 2, 22),
        dt.date(2030, 2, 25), dt.date(2030, 2, 26), dt.date(2030, 2, 27),
        dt.date(2030, 2, 28), dt.date(2030, 3, 1), dt.date(2030, 3, 4),
        dt.date(2030, 3, 5), dt.date(2030, 3, 6), dt.date(2030, 3, 7),
        dt.date(2030, 3, 8), dt.date(2030, 3, 11), dt.date(2030, 3, 12),
        dt.date(2030, 3, 13), dt.date(2030, 3, 14), dt.date(2030, 3, 15),
        dt.date(2030, 3, 18), dt.date(2030, 3, 19), dt.date(2030, 3, 20),
        dt.date(2030, 3, 21), dt.date(2030, 3, 22), dt.date(2030, 3, 25),
        dt.date(2030, 3, 26), dt.date(2030, 3, 27), dt.date(2030, 3, 28),
        dt.date(2030, 3, 29),
    ],
}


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
