# -*- coding: utf-8 -*-
"""
Economic Calendar Engine — Pikachu Dashboard
=============================================
Provides structured economic event data (FOMC, NFP, BOJ, ECB, PBoC, CPI, etc.)
for use as chart annotations across both Streamlit and Dash interfaces.

Usage:
    from src.core.economic_calendar import get_events, KNOWN_EVENT_TYPES

    events = get_events(
        start="2024-01-01",
        end="2024-12-31",
        types=["FOMC", "NFP"],
    )
    for e in events:
        print(e.dt, e.label, e.color)
"""

from __future__ import annotations

import logging
import datetime as _dt
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Union

import pandas as pd

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Event type configuration
# ---------------------------------------------------------------------------

# importance: 1=critical, 2=high, 3=medium
_EVENT_META = {
    "FOMC":  dict(label="CB: FOMC",       short="FOMC",  color="#ff1744", importance=1, emoji="🏛"),
    "NFP":   dict(label="NFP",        short="NFP",   color="#ff6d00", importance=1, emoji="💼"),
    "CPI":   dict(label="US CPI",     short="CPI",   color="#ffd600", importance=2, emoji="📊"),
    "PPI":   dict(label="US PPI",     short="PPI",   color="#ffab40", importance=3, emoji="🏭"),
    "PCE":   dict(label="US PCE",     short="PCE",   color="#ff9800", importance=2, emoji="🛒"),
    "BOJ":   dict(label="CB: BOJ",        short="BOJ",   color="#00bcd4", importance=2, emoji="🗾"),
    "ECB":   dict(label="CB: ECB",        short="ECB",   color="#2979ff", importance=2, emoji="🇪🇺"),
    "BOE":   dict(label="CB: BOE",        short="BOE",   color="#aa00ff", importance=2, emoji="🇬🇧"),
    "RBA":   dict(label="CB: RBA",        short="RBA",   color="#00e676", importance=3, emoji="🇦🇺"),
    "PBOC":  dict(label="CB: PBoC LPR",   short="PBoC",  color="#ff4081", importance=2, emoji="🇨🇳"),
    "OPEC":  dict(label="OPEC",       short="OPEC",  color="#76ff03", importance=3, emoji="🛢"),
    "QEND":  dict(label="Quarter End", short="QEnd",  color="#9c27b0", importance=3, emoji="📅"),
    "CME":   dict(label="Corp Month End", short="CME", color="#795548", importance=3, emoji="🏢"),
    "FME":   dict(label="Fin Month End", short="FME", color="#607d8b", importance=3, emoji="🏦"),
    "USELEC": dict(label="US Election", short="USElec", color="#d32f2f", importance=1, emoji="🗳️"),
    "BOC":   dict(label="CB: BOC",        short="BOC",   color="#f44336", importance=2, emoji="🇨🇦"),
    "RBNZ":  dict(label="CB: RBNZ",       short="RBNZ",  color="#00c853", importance=2, emoji="🇳🇿"),
    "BOK":   dict(label="CB: BOK",        short="BOK",   color="#651fff", importance=2, emoji="🇰🇷"),
    "BCB":   dict(label="CB: BCB",        short="BCB",   color="#4caf50", importance=2, emoji="🇧🇷"),
    "BANXICO": dict(label="CB: Banxico",  short="Banxico", color="#009688", importance=2, emoji="🇲🇽"),
    "CBRT":  dict(label="CB: CBRT",       short="CBRT",  color="#d50000", importance=2, emoji="🇹🇷"),
    "SARB":  dict(label="CB: SARB",       short="SARB",  color="#ffc107", importance=2, emoji="🇿🇦"),
    "CN_DATA": dict(label="CN Data Dump", short="CN Data", color="#e91e63", importance=1, emoji="📈"),
    "CN_PMI":  dict(label="CN NBS PMI",   short="CN PMI",  color="#c2185b", importance=1, emoji="🏭"),
    "MAS":     dict(label="CB: MAS MPS",      short="MAS", color="#00acc1", importance=2, emoji="🇸🇬"),
    "RBI":     dict(label="CB: RBI MPC",      short="RBI", color="#ff7043", importance=2, emoji="🇮🇳"),
    "BOT":     dict(label="CB: BoT MPC",      short="BoT", color="#26a69a", importance=3, emoji="🇹🇭"),
    "BI":      dict(label="CB: Bank Indonesia", short="BI", color="#ec407a", importance=2, emoji="🇮🇩"),
    "BNM":     dict(label="CB: BNM MPC",      short="BNM", color="#42a5f5", importance=3, emoji="🇲🇾"),
    "BSP":     dict(label="CB: BSP MB",       short="BSP", color="#ab47bc", importance=3, emoji="🇵🇭"),
    "CUSTOM": dict(label="Custom",    short="★",     color="#ffffff", importance=3, emoji="★"),
}

KNOWN_EVENT_TYPES = list(_EVENT_META.keys())
ASIA_CB_EVENT_TYPES = ("BOJ", "PBOC", "BOK", "MAS", "RBI", "BOT", "BI", "BNM", "BSP")

# Default time-of-day for events (UTC)
_EVENT_TIMES_UTC = {
    "FOMC":  "19:00",   # 14:00 ET = 19:00 UTC (EDT); 15:00 ET = 20:00 UTC (EST)
    "NFP":   "13:30",   # 08:30 ET
    "CPI":   "13:30",   # 08:30 ET
    "PPI":   "13:30",   # 08:30 ET
    "PCE":   "13:30",   # 08:30 ET
    "BOJ":   "03:00",   # approx 12:00 Tokyo
    "ECB":   "12:15",   # 13:15 Frankfurt
    "BOE":   "12:00",   # 12:00 London
    "RBA":   "03:30",   # 14:30 Sydney
    "PBOC":  "01:30",   # 09:30 Beijing
    "OPEC":  "09:00",   # varies
    "QEND":  "21:00",
    "CME":   "21:00",
    "FME":   "21:00",
    "USELEC": "05:00",  # Polls open approx 5am-7am ET
    "BOC":   "14:00",
    "RBNZ":  "02:00",
    "BOK":   "01:00",
    "BCB":   "21:30",
    "BANXICO": "19:00",
    "CBRT":  "11:00",
    "SARB":  "13:00",
    "CN_DATA": "02:00",
    "CN_PMI": "01:30",
    "MAS":   "00:00",   # 08:00 SGT
    "RBI":   "04:30",   # 10:00 IST
    "BOT":   "07:00",   # 14:00 ICT
    "BI":    "07:30",   # 14:30 WIB
    "BNM":   "07:00",   # 15:00 MYT
    "BSP":   "07:00",   # 15:00 PHT
    "CUSTOM": "00:00",
}


@dataclass
class EconEvent:
    """A single economic event with display metadata."""
    dt: _dt.datetime        # UTC datetime
    event_type: str         # e.g. "FOMC"
    label: str              # e.g. "FOMC +25bps"
    short_label: str        # e.g. "FOMC"
    color: str              # hex color for annotation
    importance: int         # 1=critical, 2=high, 3=medium
    emoji: str = ""
    note: str = ""          # optional additional text


# ---------------------------------------------------------------------------
# Hardcoded schedule 2023-2027
# Format: {"TYPE": ["YYYY-MM-DD", ...]}
# All dates are the actual decision/release date (ET timezone)
# ---------------------------------------------------------------------------

_HARDCODED: dict[str, list[str]] = {
    "FOMC": [
        # 2023
        "2023-02-01", "2023-03-22", "2023-05-03", "2023-06-14",
        "2023-07-26", "2023-09-20", "2023-11-01", "2023-12-13",
        # 2024
        "2024-01-31", "2024-03-20", "2024-05-01", "2024-06-12",
        "2024-07-31", "2024-09-18", "2024-11-07", "2024-12-18",
        # 2025
        "2025-01-29", "2025-03-19", "2025-05-07", "2025-06-18",
        "2025-07-30", "2025-09-17", "2025-10-29", "2025-12-10",
        # 2026
        "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17",
        "2026-07-29", "2026-09-16", "2026-11-04", "2026-12-09",
        # 2027
        "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-16",
        "2027-07-28", "2027-09-22", "2027-11-03", "2027-12-15",
    ],
    "NFP": [
        # 2024 (first Friday of each month)
        "2024-01-05", "2024-02-02", "2024-03-08", "2024-04-05",
        "2024-05-03", "2024-06-07", "2024-07-05", "2024-08-02",
        "2024-09-06", "2024-10-04", "2024-11-01", "2024-12-06",
        # 2025
        "2025-01-10", "2025-02-07", "2025-03-07", "2025-04-04",
        "2025-05-02", "2025-06-06", "2025-07-03", "2025-08-01",
        "2025-09-05", "2025-10-03", "2025-11-07", "2025-12-05",
        # 2026
        "2026-01-09", "2026-02-06", "2026-03-06", "2026-04-03",
        "2026-05-08", "2026-06-05", "2026-07-10", "2026-08-07",
        "2026-09-04", "2026-10-02", "2026-11-06", "2026-12-04",
    ],
    "CPI": [
        # 2024
        "2024-01-11", "2024-02-13", "2024-03-12", "2024-04-10",
        "2024-05-15", "2024-06-12", "2024-07-11", "2024-08-14",
        "2024-09-11", "2024-10-10", "2024-11-13", "2024-12-11",
        # 2025
        "2025-01-15", "2025-02-12", "2025-03-12", "2025-04-10",
        "2025-05-13", "2025-06-11", "2025-07-15", "2025-08-12",
        "2025-09-10", "2025-10-14", "2025-11-12", "2025-12-10",
        # 2026
        "2026-01-14", "2026-02-11", "2026-03-11", "2026-04-09",
        "2026-05-13", "2026-06-10", "2026-07-14", "2026-08-12",
        "2026-09-09", "2026-10-13", "2026-11-11", "2026-12-09",
    ],
    "PPI": [
        # 2024
        "2024-01-12", "2024-02-16", "2024-03-14", "2024-04-11",
        "2024-05-14", "2024-06-13", "2024-07-12", "2024-08-13",
        "2024-09-12", "2024-10-11", "2024-11-14", "2024-12-12",
        # 2025
        "2025-01-14", "2025-02-13", "2025-03-13", "2025-04-11",
        "2025-05-15", "2025-06-12", "2025-07-15", "2025-08-14",
        "2025-09-11", "2025-10-09", "2025-11-13", "2025-12-11",
        # 2026
        "2026-01-15", "2026-02-12", "2026-03-12", "2026-04-09",
        "2026-05-14", "2026-06-11", "2026-07-16", "2026-08-13",
    ],
    "PCE": [
        # 2024
        "2024-01-26", "2024-02-29", "2024-03-29", "2024-04-26",
        "2024-05-31", "2024-06-28", "2024-07-26", "2024-08-30",
        "2024-09-27", "2024-10-31", "2024-11-27", "2024-12-20",
        # 2025 (tentative)
        "2025-01-31", "2025-02-28", "2025-03-28", "2025-04-25",
        "2025-05-30", "2025-06-27", "2025-07-25", "2025-08-29",
        "2025-09-26", "2025-10-31", "2025-11-26", "2025-12-24",
        # 2026 (tentative)
        "2026-01-30", "2026-02-27", "2026-03-27", "2026-04-24",
        "2026-05-29", "2026-06-26", "2026-07-31", "2026-08-28",
        "2026-09-25", "2026-10-30", "2026-11-25", "2026-12-24",
    ],
    "ECB": [
        # 2024
        "2024-01-25", "2024-03-07", "2024-04-11", "2024-06-06",
        "2024-07-18", "2024-09-12", "2024-10-17", "2024-12-12",
        # 2025
        "2025-01-30", "2025-03-06", "2025-04-17", "2025-06-05",
        "2025-07-24", "2025-09-11", "2025-10-30", "2025-12-18",
        # 2026
        "2026-01-22", "2026-03-05", "2026-04-16", "2026-06-04",
        "2026-07-23", "2026-09-10", "2026-10-22", "2026-12-17",
        # 2027
        "2027-02-04", "2027-03-18", "2027-04-29", "2027-06-10",
        "2027-07-22", "2027-09-09", "2027-10-28", "2027-12-16",
    ],
    "BOJ": [
        # 2024
        "2024-01-23", "2024-03-19", "2024-04-26", "2024-06-14",
        "2024-07-31", "2024-09-20", "2024-10-31", "2024-12-19",
        # 2025
        "2025-01-24", "2025-03-19", "2025-04-30", "2025-06-17",
        "2025-07-31", "2025-09-19", "2025-10-29", "2025-12-19",
        # 2026
        "2026-01-23", "2026-03-19", "2026-04-28", "2026-06-19",
        "2026-07-30", "2026-09-18", "2026-10-28", "2026-12-18",
        # 2027
        "2027-01-22", "2027-03-19", "2027-04-28", "2027-06-18",
        "2027-07-30", "2027-09-17", "2027-10-29", "2027-12-17",
    ],
    "BOE": [
        # 2024
        "2024-02-01", "2024-03-21", "2024-05-09", "2024-06-20",
        "2024-08-01", "2024-09-19", "2024-11-07", "2024-12-19",
        # 2025
        "2025-02-06", "2025-03-20", "2025-05-08", "2025-06-19",
        "2025-08-07", "2025-09-18", "2025-11-06", "2025-12-18",
        # 2026
        "2026-02-05", "2026-03-19", "2026-05-07", "2026-06-18",
        "2026-08-06", "2026-09-17", "2026-11-05", "2026-12-17",
        # 2027
        "2027-02-04", "2027-03-18", "2027-05-06", "2027-06-17",
        "2027-08-05", "2027-09-16", "2027-11-04", "2027-12-16",
    ],
    "RBA": [
        # 2024
        "2024-02-06", "2024-03-19", "2024-05-07", "2024-06-18",
        "2024-08-06", "2024-09-24", "2024-11-05", "2024-12-10",
        # 2025
        "2025-02-18", "2025-04-01", "2025-05-20", "2025-07-08",
        "2025-08-05", "2025-09-23", "2025-11-04", "2025-12-09",
        # 2026
        "2026-02-17", "2026-03-31", "2026-05-05", "2026-07-07",
        "2026-08-04", "2026-09-22", "2026-11-03", "2026-12-08",
        # 2027
        "2027-02-09", "2027-03-30", "2027-05-18", "2027-07-06",
        "2027-08-17", "2027-09-28", "2027-11-02", "2027-12-07",
    ],
    "PBOC": [
        # PBoC LPR announcements (monthly, 20th or near)
        # 2024
        "2024-01-22", "2024-02-20", "2024-03-20", "2024-04-22",
        "2024-05-20", "2024-06-20", "2024-07-22", "2024-08-20",
        "2024-09-23", "2024-10-21", "2024-11-20", "2024-12-20",
        # 2025
        "2025-01-20", "2025-02-20", "2025-03-20", "2025-04-21",
        "2025-05-20", "2025-06-20", "2025-07-21", "2025-08-20",
        "2025-09-22", "2025-10-20", "2025-11-20", "2025-12-22",
        # 2026
        "2026-01-20", "2026-02-20", "2026-03-20", "2026-04-20",
        "2026-05-20", "2026-06-22", "2026-07-20", "2026-08-20",
        "2026-09-21", "2026-10-20", "2026-11-20", "2026-12-21",
        # 2027
        "2027-01-20", "2027-02-22", "2027-03-22", "2027-04-20",
        "2027-05-20", "2027-06-21", "2027-07-20", "2027-08-20",
        "2027-09-20", "2027-10-20", "2027-11-22", "2027-12-20",
    ],
    "BOC": [
        '2024-01-24', '2024-03-06', '2024-04-10', '2024-06-05', '2024-07-24', '2024-09-04', '2024-10-23', '2024-12-11',
        '2025-01-29', '2025-03-12', '2025-04-16', '2025-06-04', '2025-07-30', '2025-09-17', '2025-10-29', '2025-12-10',
        '2026-01-28', '2026-03-18', '2026-04-29', '2026-06-10', '2026-07-29', '2026-09-16', '2026-10-28', '2026-12-09',
        '2027-01-27', '2027-03-10', '2027-04-14', '2027-06-02', '2027-07-14', '2027-09-08', '2027-10-27', '2027-12-08',
    ],
    "RBNZ": [
        '2024-02-28', '2024-04-10', '2024-05-22', '2024-07-10', '2024-08-14', '2024-10-09', '2024-11-27',
        '2025-02-19', '2025-04-09', '2025-05-28', '2025-07-09', '2025-08-20', '2025-10-08', '2025-11-26',
        '2026-02-18', '2026-04-08', '2026-05-27', '2026-07-08', '2026-08-19', '2026-10-07', '2026-12-09',
        '2027-02-10', '2027-04-07', '2027-05-26', '2027-07-14', '2027-08-18', '2027-10-06', '2027-11-24',
    ],
    "BOK": [
        '2024-01-11', '2024-02-22', '2024-04-12', '2024-05-23', '2024-07-11', '2024-08-22', '2024-10-11', '2024-11-29',
        '2025-01-17', '2025-02-27', '2025-04-10', '2025-05-22', '2025-07-10', '2025-08-28', '2025-10-23', '2025-11-27',
        '2026-01-15', '2026-02-26', '2026-04-10', '2026-05-28', '2026-07-16', '2026-08-27', '2026-10-22', '2026-11-26',
        '2027-01-14', '2027-02-25', '2027-04-15', '2027-05-27', '2027-07-15', '2027-08-26', '2027-10-14', '2027-11-25',
    ],
    "MAS": [
        # Monetary Authority of Singapore quarterly MPS (Jan/Apr/Jul/Oct)
        "2024-01-29", "2024-04-12", "2024-07-26", "2024-10-14",
        "2025-01-24", "2025-04-14", "2025-07-30", "2025-10-14",
        "2026-01-29", "2026-04-14", "2026-07-30", "2026-10-14",
        "2027-01-29", "2027-04-14", "2027-07-30", "2027-10-14",
    ],
    "RBI": [
        # Reserve Bank of India bi-monthly MPC
        "2024-02-08", "2024-04-05", "2024-06-07", "2024-08-08", "2024-10-09", "2024-12-06",
        "2025-02-07", "2025-04-09", "2025-06-06", "2025-08-06", "2025-10-01", "2025-12-05",
        "2026-02-06", "2026-04-08", "2026-06-05", "2026-08-07", "2026-10-09", "2026-12-04",
    ],
    "BOT": [
        # Bank of Thailand MPC
        "2024-02-07", "2024-04-10", "2024-06-12", "2024-08-21", "2024-10-16", "2024-12-18",
        "2025-02-26", "2025-04-30", "2025-06-25", "2025-08-13", "2025-10-08", "2025-12-17",
        "2026-02-25", "2026-04-29", "2026-06-24", "2026-08-19", "2026-10-07", "2026-12-16",
    ],
    "BI": [
        # Bank Indonesia monthly RDG
        "2024-01-17", "2024-02-21", "2024-03-20", "2024-04-24", "2024-05-22", "2024-06-20",
        "2024-07-17", "2024-08-21", "2024-09-18", "2024-10-16", "2024-11-20", "2024-12-18",
        "2025-01-15", "2025-02-19", "2025-03-19", "2025-04-23", "2025-05-21", "2025-06-18",
        "2025-07-16", "2025-08-20", "2025-09-17", "2025-10-22", "2025-11-19", "2025-12-17",
        "2026-01-21", "2026-02-18", "2026-03-18", "2026-04-22", "2026-05-20", "2026-06-17",
        "2026-07-22", "2026-08-19", "2026-09-23", "2026-10-21", "2026-11-18", "2026-12-16",
    ],
    "BNM": [
        # Bank Negara Malaysia bi-monthly MPC
        "2024-01-24", "2024-03-07", "2024-05-09", "2024-07-11", "2024-09-05", "2024-11-06",
        "2025-01-22", "2025-03-06", "2025-05-08", "2025-07-09", "2025-09-04", "2025-11-06",
        "2026-01-22", "2026-03-05", "2026-05-07", "2026-07-09", "2026-09-03", "2026-11-05",
    ],
    "BSP": [
        # Bangko Sentral ng Pilipinas Monetary Board
        "2024-02-15", "2024-04-08", "2024-05-16", "2024-06-27", "2024-08-15", "2024-10-16", "2024-12-19",
        "2025-02-13", "2025-04-10", "2025-06-19", "2025-08-28", "2025-10-09", "2025-12-11",
        "2026-02-19", "2026-04-23", "2026-06-18", "2026-08-27", "2026-10-08", "2026-12-17",
    ],
    "BCB": [
        '2024-01-31', '2024-03-20', '2024-05-08', '2024-06-19', '2024-07-31', '2024-09-18', '2024-11-06', '2024-12-11', '2025-01-29', '2025-03-19', '2025-05-07', '2025-06-18', '2025-07-30', '2025-09-17', '2025-11-05', '2025-12-10'
    ],
    "BANXICO": [
        '2024-02-08', '2024-03-21', '2024-05-09', '2024-06-27', '2024-08-08', '2024-09-26', '2024-11-14', '2024-12-19', '2025-02-13', '2025-03-27', '2025-05-15', '2025-06-26', '2025-08-07', '2025-09-25', '2025-11-13', '2025-12-18'
    ],
    "CBRT": [
        '2024-01-25', '2024-02-22', '2024-03-21', '2024-04-25', '2024-05-23', '2024-06-27', '2024-07-25', '2024-08-22', '2024-09-19', '2024-10-17', '2024-11-21', '2024-12-26', '2025-01-23', '2025-03-06', '2025-04-17', '2025-06-19', '2025-07-24', '2025-09-11', '2025-10-23', '2025-12-11'
    ],
    "SARB": [
        '2024-01-25', '2024-03-27', '2024-05-30', '2024-07-18', '2024-09-19', '2024-11-21', '2025-01-30', '2025-03-20', '2025-05-29', '2025-07-31', '2025-09-18', '2025-11-20'
    ],
    "CN_DATA": [
        '2024-01-17', '2024-03-18', '2024-04-16', '2024-05-17', '2024-06-17', '2024-07-15', '2024-08-15', '2024-09-14', '2024-10-18', '2024-11-15', '2024-12-16', '2025-01-18', '2025-03-17', '2025-04-16', '2025-05-19', '2025-06-16', '2025-07-15', '2025-08-15', '2025-09-15', '2025-10-20', '2025-11-14', '2025-12-15'
    ],
    "CN_PMI": [
        '2024-01-31', '2024-02-29', '2024-03-31', '2024-04-30', '2024-05-31', '2024-06-30', '2024-07-31', '2024-08-31', '2024-09-30', '2024-10-31', '2024-11-30', '2024-12-31', '2025-01-31', '2025-03-04', '2025-03-31', '2025-04-30', '2025-05-31', '2025-06-30', '2025-07-31', '2025-08-31', '2025-09-30', '2025-10-31', '2025-11-30', '2025-12-31'
    ],
    "OPEC": [
        # Major OPEC/OPEC+ meetings
        "2024-02-01", "2024-06-02", "2024-12-05",
        "2025-02-03", "2025-06-01", "2025-12-04",
        "2026-06-07",
    ],
}


def _parse_date_to_dt(date_str: str, event_type: str) -> _dt.datetime:
    """Convert a YYYY-MM-DD string to a UTC datetime using the known event time."""
    time_str = _EVENT_TIMES_UTC.get(event_type, "00:00")
    h, m = int(time_str[:2]), int(time_str[3:5])
    d = _dt.date.fromisoformat(date_str)
    return _dt.datetime(d.year, d.month, d.day, h, m, tzinfo=_dt.timezone.utc)


def _make_event(date_str: str, event_type: str, note: str = "") -> EconEvent:
    meta = _EVENT_META[event_type]
    dt = _parse_date_to_dt(date_str, event_type)
    label = meta["label"]
    if note:
        label = f"{label} ({note})"
    return EconEvent(
        dt=dt,
        event_type=event_type,
        label=label,
        short_label=meta["short"],
        color=meta["color"],
        importance=meta["importance"],
        emoji=meta["emoji"],
        note=note,
    )


def get_events(
    start: Union[str, _dt.date, _dt.datetime, None] = None,
    end: Union[str, _dt.date, _dt.datetime, None] = None,
    types: Optional[Sequence[str]] = None,
    include_custom: Optional[List[dict]] = None,
    try_bloomberg: bool = True,
) -> List[EconEvent]:
    """
    Return a sorted list of economic events within [start, end].

    Parameters
    ----------
    start : date-like or None
        Start of the window (inclusive). None = no lower bound.
    end : date-like or None
        End of the window (inclusive). None = no upper bound.
    types : list of str, optional
        Filter to specific event types (e.g. ["FOMC", "NFP"]).
        Defaults to all known types.
    include_custom : list of dict, optional
        Extra user-defined events, each with keys:
          {"date": "YYYY-MM-DD", "label": "...", "color": "#aabbcc"}
    try_bloomberg : bool
        Attempt to fetch next scheduled FOMC date from Bloomberg if terminal
        is available (non-blocking, errors silently).

    Returns
    -------
    list of EconEvent sorted by datetime ascending
    """
    # Normalise start/end
    def _to_dt(v) -> Optional[_dt.datetime]:
        if v is None:
            return None
        if isinstance(v, _dt.datetime):
            return v.replace(tzinfo=_dt.timezone.utc) if v.tzinfo is None else v
        if isinstance(v, _dt.date):
            return _dt.datetime(v.year, v.month, v.day, tzinfo=_dt.timezone.utc)
        if isinstance(v, str):
            d = _dt.date.fromisoformat(v[:10])
            return _dt.datetime(d.year, d.month, d.day, tzinfo=_dt.timezone.utc)
        raise TypeError(f"Unsupported type for date: {type(v)}")

    t_start = _to_dt(start)
    t_end = _to_dt(end)
    if t_end is not None:
        # Include the full end day
        t_end = t_end.replace(hour=23, minute=59, second=59)

    selected_types = set(types) if types else set(_HARDCODED.keys())

    events: List[EconEvent] = []

    # Build from hardcoded schedule
    for etype, dates in _HARDCODED.items():
        if etype not in selected_types:
            continue
        for ds in dates:
            ev = _make_event(ds, etype)
            if t_start and ev.dt < t_start:
                continue
            if t_end and ev.dt > t_end:
                continue
            events.append(ev)
            
    # Dynamic events
    d_start_pd = t_start.date() if t_start else _dt.date(2023, 1, 1)
    d_end_pd = t_end.date() if t_end else _dt.date(2027, 12, 31)
    
    dynamic_types = {
        "FME": "BME",
        "QEND": "BQE-DEC",
        "CME": "BME"  # Corporate month end is FME (T+2 = month end)
    }
    
    for etype, freq in dynamic_types.items():
        if etype in selected_types:
            try:
                idx = pd.date_range(d_start_pd, d_end_pd, freq=freq)
                for d in idx:
                    if etype == "CME":
                        d_cme = d - pd.offsets.BDay(2)
                        events.append(_make_event(d_cme.strftime("%Y-%m-%d"), etype))
                    else:
                        events.append(_make_event(d.strftime("%Y-%m-%d"), etype))
            except Exception as e:
                logger.warning(f"Failed to generate {etype} dates: {e}")

    if "USELEC" in selected_types:
        for y in range(d_start_pd.year, d_end_pd.year + 1):
            if y % 2 == 0:
                nov1 = _dt.date(y, 11, 1)
                first_mon = nov1 + _dt.timedelta(days=(7 - nov1.weekday()) % 7)
                election_day = first_mon + _dt.timedelta(days=1)
                if d_start_pd <= election_day <= d_end_pd:
                    events.append(_make_event(election_day.strftime("%Y-%m-%d"), "USELEC"))

    # Try Bloomberg supplement for upcoming FOMC dates
    if try_bloomberg and "FOMC" in selected_types:
        try:
            _supplement_from_bloomberg(events, t_start, t_end)
        except Exception as exc:
            logger.debug(f"Bloomberg calendar supplement skipped: {exc}")

    # Custom events
    if include_custom:
        for custom in include_custom:
            date_str = custom.get("date", "")
            label = custom.get("label", "Event")
            color = custom.get("color", "#ffffff")
            if not date_str:
                continue
            try:
                ev = EconEvent(
                    dt=_parse_date_to_dt(date_str, "CUSTOM"),
                    event_type="CUSTOM",
                    label=label,
                    short_label="★",
                    color=color,
                    importance=3,
                    emoji="★",
                    note=label,
                )
                if t_start and ev.dt < t_start:
                    continue
                if t_end and ev.dt > t_end:
                    continue
                events.append(ev)
            except Exception:
                pass

    # Deduplicate and sort
    seen = set()
    unique_events = []
    for ev in events:
        key = (ev.event_type, ev.dt.date())
        if key not in seen:
            seen.add(key)
            unique_events.append(ev)

    return sorted(unique_events, key=lambda e: e.dt)


def _supplement_from_bloomberg(
    events: List[EconEvent],
    t_start: Optional[_dt.datetime],
    t_end: Optional[_dt.datetime],
) -> None:
    """
    Attempt to pull next FOMC date via governed Unified DAO reference snapshot.
    Silently returns if unavailable.
    """
    try:
        from src.data import unified_dao
        res = unified_dao.reference.snapshot(
            ("FOMC0 Index",),
            ("NEXT_RELEASE_DATE",),
            allow_ingest=True,
            cache_ttl=3600,
        )
        df = getattr(res, "data", None)
        if df is None or df.empty:
            return
        row = df.iloc[0]
        val = None
        for col in ("NEXT_RELEASE_DATE", "next_release_date", "value"):
            if col in df.columns:
                val = row[col]
                break
        if val is None and len(df.columns) > 0:
            val = row.iloc[0]
        if val is None or (isinstance(val, float) and val != val):
            return
        # Provider returns date as string or datetime
        if hasattr(val, "date"):
            next_date = val.date().isoformat()
        else:
            next_date = str(val)[:10]
        ev = _make_event(next_date, "FOMC", note="DAO")
        if t_start and ev.dt < t_start:
            return
        if t_end and ev.dt > t_end:
            return
        # Only add if not already present
        existing_dates = {e.dt.date() for e in events if e.event_type == "FOMC"}
        if ev.dt.date() not in existing_dates:
            events.append(ev)
            logger.debug(f"Added FOMC date from Unified DAO: {next_date}")
    except Exception as exc:
        logger.debug(f"Unified DAO FOMC lookup: {exc}")


def get_next_cb_meeting(
    event_type: str = "FOMC",
    as_of: Optional[Union[_dt.date, _dt.datetime, str]] = None,
) -> Optional[str]:
    """Return the ISO YYYY-MM-DD date of the next scheduled central bank meeting."""
    if as_of is None:
        ref_date = _dt.date.today()
    elif isinstance(as_of, _dt.datetime):
        ref_date = as_of.date()
    elif isinstance(as_of, _dt.date):
        ref_date = as_of
    else:
        ref_date = _dt.date.fromisoformat(str(as_of).strip()[:10])

    key = str(event_type or "FOMC").strip().upper()
    dates = sorted(set(_HARDCODED.get(key, ())))
    for d_str in dates:
        try:
            d_val = _dt.date.fromisoformat(d_str)
        except ValueError:
            continue
        if d_val >= ref_date:
            return d_val.isoformat()
    return None


def events_to_dataframe(events: List[EconEvent]) -> pd.DataFrame:
    """Convert a list of EconEvents to a tidy DataFrame for display."""
    return pd.DataFrame([
        {
            "DateTime (UTC)": e.dt.strftime("%Y-%m-%d %H:%M"),
            "Type": e.event_type,
            "Label": e.label,
            "Importance": e.importance,
            "Color": e.color,
        }
        for e in events
    ])
