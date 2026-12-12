"""Bloomberg FX Options & Spot Session Cut Registry (Single Source of Truth).

Defines canonical dual-cut session specifications (**Tokyo 15:00** ``TKY_1500``,
**NY 10:00** ``NYC_1000``, and **Generic Daily Close** ``BGN``), ticker builders,
default pair-to-cut routing, DB/Bloomberg verified availability metadata, and
bounded live Bloomberg probe/ingestion helpers.

Strict Zero-Mock / Fail-Closed contract:
- Never fabricate or guess pricing-source availability when Bloomberg is offline
  or rejects a security with ``BAD_SEC``.
- Cut-specific ticker candidate builders NEVER silently include generic ``BGN``
  symbols so strict cut loading cannot accidentally mix session timestamps.
"""

from __future__ import annotations

from dataclasses import dataclass
import datetime as dt
import logging
import socket
from typing import Any, Sequence

import pandas as pd

from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

FX_VOL_CUTS: tuple[str, ...] = ("BGN", "TKY_1500", "NYC_1000")

FX_VOL_CUT_UNIVERSE: tuple[str, ...] = (
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "USDCAD",
    "AUDUSD",
    "NZDUSD",
    "USDCHF",
    "EURJPY",
    "EURGBP",
    "USDCNH",
    "USDSGD",
    "USDHKD",
    "USDTHB",
    "USDKRW",
    "USDINR",
    "USDMYR",
    "XAUUSD",
)

FX_VOL_CUT_TENORS: tuple[str, ...] = ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y")

TKY_DEFAULT_PAIRS: frozenset[str] = frozenset({
    "USDJPY",
    "EURJPY",
    "AUDUSD",
    "NZDUSD",
    "USDCNH",
    "USDCNY",
    "USDSGD",
    "USDHKD",
    "USDTHB",
    "USDKRW",
    "USDINR",
    "USDMYR",
    "USDTWD",
    "USDIDR",
    "USDPHP",
    "AUDJPY",
})

NYC_DEFAULT_PAIRS: frozenset[str] = frozenset({
    "EURUSD",
    "GBPUSD",
    "USDCAD",
    "USDCHF",
    "EURGBP",
    "XAUUSD",
    "XAGUSD",
})

_CUT_ALIASES: dict[str, str] = {
    "BGN": "BGN",
    "DAILY_CLOSE": "BGN",
    "GENERIC": "BGN",
    "EOD": "BGN",
    "TKY_1500": "TKY_1500",
    "TKY": "TKY_1500",
    "T150": "TKY_1500",
    "CMPT": "TKY_1500",
    "BGNT": "TKY_1500",
    "TOKYO_1500": "TKY_1500",
    "NYC_1000": "NYC_1000",
    "NYC": "NYC_1000",
    "N100": "NYC_1000",
    "CMPN": "NYC_1000",
    "BGNN": "NYC_1000",
    "NY_1000": "NYC_1000",
}

_QUOTE_TOKENS: dict[str, str] = {
    "ATM": "V",
    "atm": "V",
    "25R": "25R",
    "rr25": "25R",
    "25B": "25B",
    "bf25": "25B",
    "10R": "10R",
    "rr10": "10R",
    "10B": "10B",
    "bf10": "10B",
}


@dataclass(frozen=True)
class FXVolCutSpec:
    """Metadata describing one FX option/spot valuation cut."""

    cut_id: str
    label: str
    local_time_label: str
    spot_source_code: str | None
    vol_source_code: str | None
    spot_probe_codes: tuple[str, ...]
    vol_probe_codes: tuple[str, ...]


FX_VOL_CUT_SPECS: dict[str, FXVolCutSpec] = {
    "BGN": FXVolCutSpec(
        cut_id="BGN",
        label="Generic Daily Close (BGN)",
        local_time_label="NY 17:00 EOD (BGN)",
        spot_source_code=None,
        vol_source_code=None,
        spot_probe_codes=(),
        vol_probe_codes=(),
    ),
    "TKY_1500": FXVolCutSpec(
        cut_id="TKY_1500",
        label="Tokyo 15:00 Expiry Cut",
        local_time_label="15:00 JST (Tokyo)",
        spot_source_code="T150",
        vol_source_code="T150",
        spot_probe_codes=("T150", "CMPT", "BGNT", "TKY"),
        vol_probe_codes=("T150", "CMPT", "BGNT", "TKY"),
    ),
    "NYC_1000": FXVolCutSpec(
        cut_id="NYC_1000",
        label="New York 10:00 Expiry Cut",
        local_time_label="10:00 ET (New York)",
        spot_source_code="N100",
        vol_source_code="N100",
        spot_probe_codes=("N100", "CMPN", "BGNN", "NYC"),
        vol_probe_codes=("N100", "CMPN", "BGNN", "NYC"),
    ),
}


def _bgn_entry(
    atm: tuple[str, ...],
    rr25: tuple[str, ...] = (),
    bf25: tuple[str, ...] = (),
    *,
    spot: bool = True,
    notes: str = "DB-verified in pikachu_v2.daily_prices (source='bloomberg').",
) -> dict[str, Any]:
    return {
        "spot": spot,
        "vol_tenors": atm,
        "rr25_tenors": rr25,
        "bf25_tenors": bf25,
        "spot_source_code": None,
        "vol_source_code": None,
        "verified_status": "DB_VERIFIED" if atm else "SPOT_ONLY_DB_VERIFIED",
        "notes": notes,
    }


def _verified_cut_entry(
    atm: tuple[str, ...] = (),
    rr25: tuple[str, ...] = (),
    bf25: tuple[str, ...] = (),
    *,
    spot: bool = True,
    spot_code: str | None = None,
    vol_code: str | None = None,
    verified_status: str = "LIVE_VERIFIED",
    notes: str = "",
) -> dict[str, Any]:
    return {
        "spot": spot,
        "vol_tenors": atm,
        "rr25_tenors": rr25,
        "bf25_tenors": bf25,
        "spot_source_code": spot_code,
        "vol_source_code": vol_code,
        "verified_status": verified_status,
        "notes": notes,
    }


def _unverified_cut_entry(
    cut_id: str,
    *,
    spot_db_verified: bool = False,
    spot_code: str | None = None,
) -> dict[str, Any]:
    if spot_db_verified:
        return {
            "spot": True,
            "vol_tenors": (),
            "rr25_tenors": (),
            "bf25_tenors": (),
            "spot_source_code": spot_code,
            "vol_source_code": None,
            "verified_status": "SPOT_ONLY_DB_VERIFIED",
            "notes": (
                f"{spot_code} spot verified in pikachu_v2.daily_prices (415 obs); "
                "Bloomberg 127.0.0.1:8194 offline during probe so cut vol series are absent/unverified."
            ),
        }
    return {
        "spot": False,
        "vol_tenors": (),
        "rr25_tenors": (),
        "bf25_tenors": (),
        "spot_source_code": None,
        "vol_source_code": None,
        "verified_status": "UNVERIFIED_BBG_OFFLINE",
        "notes": (
            f"No {cut_id} rows in pikachu_v2.daily_prices; local Bloomberg Terminal "
            "127.0.0.1:8194 was offline during Phase 1 probe (zero guessing/mocking)."
        ),
    }


# Exact availability verified live against Bloomberg Terminal (127.0.0.1:8194) and
# ingested into pikachu_v2.daily_prices on 2026-12-12 (through 2026-12-11):
# - TKY_1500: spot=T150 (17/17 pairs), vol=CMPT (16/17 pairs) and BGNT (USDCNH).
# - NYC_1000: spot=CMPN (17/17 pairs), vol=CMPN (16/17 pairs; USDCNH SPOT_ONLY).
FX_VOL_CUT_AVAILABILITY: dict[str, dict[str, dict[str, Any]]] = {
    "EURUSD": {
        "BGN": _bgn_entry(
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1W", "1M", "3M", "6M", "1Y"),
            ("1W", "1M", "3M", "6M", "1Y"),
        ),
        "TKY_1500": _verified_cut_entry(
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "GBPUSD": {
        "BGN": _bgn_entry(
            ("ON", "1W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1W", "1M", "3M", "6M", "1Y"),
            ("1M", "3M", "1Y"),
        ),
        "TKY_1500": _verified_cut_entry(
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "6M", "9M", "1Y"),
            ("ON", "2W", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "6M", "9M", "1Y"),
            ("ON", "2W", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "USDJPY": {
        "BGN": _bgn_entry(
            ("ON", "1W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1W", "1M", "3M", "6M", "1Y"),
            ("1M", "3M", "1Y"),
        ),
        "TKY_1500": _verified_cut_entry(
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "1M", "2M", "3M", "9M"),
            ("ON", "1W", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "1M", "2M", "3M", "9M"),
            ("ON", "1W", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "USDCAD": {
        "BGN": _bgn_entry(
            ("1W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1M", "3M", "1Y"),
            ("1M", "3M", "1Y"),
        ),
        "TKY_1500": _verified_cut_entry(
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W"),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W"),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "AUDUSD": {
        "BGN": _bgn_entry(
            ("ON", "1W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1M", "3M", "1Y"),
            ("1M", "3M", "1Y"),
        ),
        "TKY_1500": _verified_cut_entry(
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "1M", "2M", "1Y"),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "1M", "2M", "1Y"),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "NZDUSD": {
        "BGN": _bgn_entry(
            ("ON", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1M", "1Y"),
            (),
        ),
        "TKY_1500": _verified_cut_entry(
            ("ON", "1W", "2W", "2M", "3M", "9M", "1Y"),
            ("ON", "1W", "2W", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "9M"),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("ON", "1W", "2W", "2M", "3M", "9M", "1Y"),
            ("ON", "1W", "2W", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "9M"),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "USDCHF": {
        "BGN": _bgn_entry(
            ("ON", "1W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1M", "3M", "1Y"),
            ("1M", "3M", "1Y"),
        ),
        "TKY_1500": _verified_cut_entry(
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "EURJPY": {
        "BGN": _bgn_entry(
            (),
            (),
            (),
            notes='Spot in daily_prices; historical 1M ATM (2019-2024) only in vol_surfaces.',
        ),
        "TKY_1500": _verified_cut_entry(
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "EURGBP": {
        "BGN": _bgn_entry(
            ("1M", "2M", "3M", "6M", "9M", "1Y"),
            (),
            (),
        ),
        "TKY_1500": _verified_cut_entry(
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "USDCNH": {
        "BGN": _bgn_entry(
            ("ON", "1W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1W", "1M", "3M", "6M", "1Y"),
            ("1M", "3M", "1Y"),
        ),
        "TKY_1500": _verified_cut_entry(
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='T150',
            vol_code='BGNT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(spot=True, spot_code='CMPN', vol_code=None, verified_status="SPOT_ONLY", notes='Live Bloomberg BDP verified on 2026-12-12.'),
    },
    "USDSGD": {
        "BGN": _bgn_entry(
            ("ON", "1W", "1M", "3M"),
            ("1M",),
            ("1M",),
        ),
        "TKY_1500": _verified_cut_entry(
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "USDHKD": {
        "BGN": _bgn_entry(
            (),
            (),
            (),
            notes='Spot in daily_prices; historical 1M ATM (2019-2024) only in vol_surfaces.',
        ),
        "TKY_1500": _verified_cut_entry(
            ("ON", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1Y"),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("ON", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("ON", "1Y"),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "USDTHB": {
        "BGN": _bgn_entry(
            ("1M", "3M"),
            (),
            (),
        ),
        "TKY_1500": _verified_cut_entry(
            ("1M", "2M", "3M", "6M", "9M", "1Y"),
            (),
            (),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("1M", "2M", "3M", "6M", "9M", "1Y"),
            (),
            (),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "USDKRW": {
        "BGN": _bgn_entry(
            ("ON", "1W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1W", "1M", "3M"),
            (),
        ),
        "TKY_1500": _verified_cut_entry(
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("2W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "USDINR": {
        "BGN": _bgn_entry(
            ("ON", "1M", "2M", "3M", "6M", "9M", "1Y"),
            (),
            (),
        ),
        "TKY_1500": _verified_cut_entry(
            ("1M", "3M", "6M", "1Y"),
            ("1M", "2M", "6M", "1Y"),
            (),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("1M", "3M", "6M", "1Y"),
            ("1M", "2M", "6M", "1Y"),
            (),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "USDMYR": {
        "BGN": _bgn_entry(
            ("1M", "2M", "3M", "6M", "9M", "1Y"),
            (),
            (),
        ),
        "TKY_1500": _verified_cut_entry(
            ("1M", "2M", "3M", "6M", "1Y"),
            (),
            (),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("1M", "2M", "3M", "6M", "1Y"),
            (),
            (),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
    "XAUUSD": {
        "BGN": _bgn_entry(
            ("ON", "1W", "1M", "2M", "3M", "6M", "9M", "1Y"),
            ("1W", "1M", "3M", "6M", "1Y"),
            ("1M", "3M"),
        ),
        "TKY_1500": _verified_cut_entry(
            ("1W", "2W", "2M", "3M", "6M", "9M", "1Y"),
            ("1M", "2M"),
            (),
            spot=True,
            spot_code='T150',
            vol_code='CMPT',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
        "NYC_1000": _verified_cut_entry(
            ("1W", "2W", "2M", "3M", "6M", "9M", "1Y"),
            ("1M", "2M"),
            (),
            spot=True,
            spot_code='CMPN',
            vol_code='CMPN',
            verified_status='LIVE_VERIFIED',
            notes='Live Bloomberg BDP verified on 2026-12-12.',
        ),
    },
}

def _clean_pair(pair: str) -> str:
    raw = str(pair or "").strip().upper()
    if raw.endswith(" CURNCY"):
        raw = raw[: -len(" CURNCY")].strip()
    token = raw.split()[0] if raw else ""
    clean = "".join(ch for ch in token if ch.isalpha())
    if clean in ("XAU", "GOLD"):
        return "XAUUSD"
    if clean in ("XAG", "SILVER"):
        return "XAGUSD"
    if len(clean) == 3 and clean != "USD":
        return f"{clean}USD" if clean in ("EUR", "GBP", "AUD", "NZD") else f"USD{clean}"
    return clean


def resolve_default_cut_for_pair(pair: str) -> str:
    """Return institutional default expiry cut (``TKY_1500`` for Asia/JPY, ``NYC_1000`` for Americas/Europe)."""
    clean = _clean_pair(pair)
    if clean in TKY_DEFAULT_PAIRS:
        return "TKY_1500"
    if clean in NYC_DEFAULT_PAIRS:
        return "NYC_1000"
    # Route any remaining JPY/Asia quote pairs to Tokyo 15:00; all others to NY 10:00
    if len(clean) == 6 and (clean.endswith("JPY") or clean[3:] in ("CNH", "CNY", "SGD", "HKD", "THB", "KRW", "INR", "MYR", "TWD", "IDR", "PHP")):
        return "TKY_1500"
    return "NYC_1000"


def normalize_vol_cut(cut: str | None, pair: str | None = None) -> str:
    """Normalize cut strings (``'BGN'``, ``'TKY_1500'``, ``'NYC_1000'``, ``'AUTO'``, or BBG source aliases)."""
    if cut is None or str(cut).strip() == "":
        return "BGN"
    key = str(cut).strip().upper()
    if key == "AUTO":
        if not pair:
            raise ValueError("pair is required when resolving val_cut='AUTO'.")
        return resolve_default_cut_for_pair(pair)
    if key in _CUT_ALIASES:
        return _CUT_ALIASES[key]
    raise ValueError(
        f"Unsupported FX vol session cut {cut!r}. Expected one of {FX_VOL_CUTS} or 'AUTO'."
    )


def _normalize_tenor(tenor: str) -> str:
    t = str(tenor or "").strip().upper()
    if t == "12M":
        return "1Y"
    if t not in FX_VOL_CUT_TENORS:
        raise ValueError(f"Unsupported FX vol tenor {tenor!r}. Expected one of {FX_VOL_CUT_TENORS}.")
    return t


def _vol_prefixes(clean_pair: str) -> tuple[str, ...]:
    prefixes = [clean_pair]
    if len(clean_pair) == 6:
        base, quote = clean_pair[:3], clean_pair[3:]
        if base == "USD" and quote != "USD":
            prefixes.append(quote)
        elif quote == "USD" and base != "USD":
            prefixes.append(base)
    return tuple(dict.fromkeys(prefixes))


def build_spot_cut_ticker(pair: str, cut: str = "BGN") -> str:
    """Return canonical Bloomberg spot ticker for ``(pair, cut)``."""
    clean = _clean_pair(pair)
    norm_cut = normalize_vol_cut(cut, clean)
    spec = FX_VOL_CUT_SPECS[norm_cut]
    if spec.spot_source_code is None:
        return f"{clean} Curncy"
    return f"{clean} {spec.spot_source_code} Curncy"


def build_spot_cut_candidates(pair: str, cut: str = "BGN") -> tuple[str, ...]:
    """Return ordered cut-specific spot ticker candidates (NEVER mixing BGN into non-BGN cuts)."""
    clean = _clean_pair(pair)
    norm_cut = normalize_vol_cut(cut, clean)
    spec = FX_VOL_CUT_SPECS[norm_cut]
    if norm_cut == "BGN":
        cands = [f"{clean} Curncy", clean]
        if clean == "XAUUSD":
            cands.append("XAU Curncy")
        elif clean == "XAGUSD":
            cands.append("XAG Curncy")
        return tuple(dict.fromkeys(cands))
    return tuple(f"{clean} {code} Curncy" for code in spec.spot_probe_codes)


def build_vol_cut_tickers(pair: str, tenor: str, cut: str = "BGN") -> dict[str, str]:
    """Return canonical primary Bloomberg vol tickers ``{'ATM', '25R', '25B'}`` for ``(pair, tenor, cut)``."""
    clean = _clean_pair(pair)
    t = _normalize_tenor(tenor)
    norm_cut = normalize_vol_cut(cut, clean)
    spec = FX_VOL_CUT_SPECS[norm_cut]
    suffix = f" {spec.vol_source_code} Curncy" if spec.vol_source_code else " Curncy"
    return {
        "ATM": f"{clean}V{t}{suffix}",
        "25R": f"{clean}25R{t}{suffix}",
        "25B": f"{clean}25B{t}{suffix}",
    }


def build_vol_cut_candidates(pair: str, tenor: str, quote_key: str, cut: str = "BGN") -> tuple[str, ...]:
    """Return ordered cut-specific vol aliases (NEVER mixing BGN into non-BGN cuts)."""
    clean = _clean_pair(pair)
    t = _normalize_tenor(tenor)
    norm_cut = normalize_vol_cut(cut, clean)
    token = _QUOTE_TOKENS.get(quote_key)
    if token is None:
        raise ValueError(f"Unsupported vol quote_key {quote_key!r}. Expected ATM/25R/25B/10R/10B.")
    spec = FX_VOL_CUT_SPECS[norm_cut]
    t_aliases = ("1Y", "12M") if t == "1Y" else (t,)
    prefixes = _vol_prefixes(clean)
    out: list[str] = []
    if norm_cut == "BGN":
        for ta in t_aliases:
            for pfx in prefixes:
                out.append(f"{pfx}{token}{ta} Curncy")
                out.append(f"{pfx}{token}{ta}")
        return tuple(dict.fromkeys(out))
    for code in spec.vol_probe_codes:
        for ta in t_aliases:
            for pfx in prefixes:
                out.append(f"{pfx}{token}{ta} {code} Curncy")
    return tuple(dict.fromkeys(out))


def is_bloomberg_online(host: str = "127.0.0.1", port: int = 8194, timeout_sec: float = 0.5) -> bool:
    """Fast non-blocking TCP check for local Bloomberg API daemon (``127.0.0.1:8194``)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(max(0.1, float(timeout_sec)))
    try:
        return sock.connect_ex((host, int(port))) == 0
    except OSError:
        return False
    finally:
        sock.close()


def probe_live_vol_cuts(
    pairs: Sequence[str] = FX_VOL_CUT_UNIVERSE,
    cuts: Sequence[str] = ("TKY_1500", "NYC_1000"),
    tenors: Sequence[str] = FX_VOL_CUT_TENORS,
) -> dict[str, Any]:
    """Probe live Bloomberg ``bdp`` to verify exact cut pricing-source availability (fail-closed)."""
    if not is_bloomberg_online():
        return {
            "status": DataStatus.UNAVAILABLE.value,
            "bloomberg_online": False,
            "reason": "Bloomberg Terminal API (127.0.0.1:8194) is offline; zero tickers guessed.",
            "availability": {},
        }

    from src.core import api_bloomberg

    norm_pairs = [_clean_pair(p) for p in pairs]
    norm_cuts = [normalize_vol_cut(c) for c in cuts if normalize_vol_cut(c) != "BGN"]
    norm_tenors = [_normalize_tenor(t) for t in tenors]
    avail: dict[str, dict[str, dict[str, Any]]] = {}

    for cut_id in norm_cuts:
        spec = FX_VOL_CUT_SPECS[cut_id]
        spot_tkrs = [f"{p} {code} Curncy" for p in norm_pairs for code in spec.spot_probe_codes]
        vol_tkrs = [
            f"{p}{tok}{t} {code} Curncy"
            for p in norm_pairs
            for t in norm_tenors
            for tok in ("V", "25R", "25B")
            for code in spec.vol_probe_codes
        ]
        spot_df = api_bloomberg.bdp(spot_tkrs, ["PX_LAST"]) if spot_tkrs else pd.DataFrame()
        live_spot = set(spot_df.index[spot_df["PX_LAST"].notna()]) if spot_df is not None and not spot_df.empty else set()

        live_vol: set[str] = set()
        for i in range(0, len(vol_tkrs), 150):
            chunk = vol_tkrs[i : i + 150]
            vdf = api_bloomberg.bdp(chunk, ["PX_LAST"])
            if vdf is not None and not vdf.empty and "PX_LAST" in vdf.columns:
                live_vol.update(vdf.index[vdf["PX_LAST"].notna()])

        for p in norm_pairs:
            s_code = next((c for c in spec.spot_probe_codes if f"{p} {c} Curncy" in live_spot), None)
            v_code = next(
                (c for c in spec.vol_probe_codes if any(f"{p}V{t} {c} Curncy" in live_vol for t in norm_tenors)),
                None,
            )
            atm_t = tuple(t for t in norm_tenors if v_code and f"{p}V{t} {v_code} Curncy" in live_vol)
            rr_t = tuple(t for t in norm_tenors if v_code and f"{p}25R{t} {v_code} Curncy" in live_vol)
            bf_t = tuple(t for t in norm_tenors if v_code and f"{p}25B{t} {v_code} Curncy" in live_vol)
            avail.setdefault(p, {})[cut_id] = {
                "spot": s_code is not None,
                "vol_tenors": atm_t,
                "rr25_tenors": rr_t,
                "bf25_tenors": bf_t,
                "spot_source_code": s_code,
                "vol_source_code": v_code,
                "verified_status": "LIVE_VERIFIED" if (s_code and atm_t) else ("SPOT_ONLY" if s_code else "UNAVAILABLE"),
                "notes": f"Live Bloomberg BDP verified on {dt.date.today().isoformat()}.",
            }

    return {
        "status": DataStatus.VALID.value,
        "bloomberg_online": True,
        "availability": avail,
    }


def ingest_verified_vol_cuts(
    pairs: Sequence[str] = FX_VOL_CUT_UNIVERSE,
    cuts: Sequence[str] = ("TKY_1500", "NYC_1000"),
    start_date: dt.date = dt.date(2025, 1, 1),
    end_date: dt.date = dt.date(2026, 12, 4),
    batch_size: int = 50,
) -> dict[str, Any]:
    """Probe live Bloomberg for verified cut tickers and batch-ingest via ``UnifiedDAO``."""
    probe = probe_live_vol_cuts(pairs=pairs, cuts=cuts)
    if not probe.get("bloomberg_online"):
        return {
            "status": DataStatus.UNAVAILABLE.value,
            "bloomberg_online": False,
            "reason": probe.get("reason"),
            "symbols_requested": 0,
            "symbols_ingested": 0,
            "rows_ingested": 0,
        }

    from src.data import dao

    tickers: list[str] = []
    for p, cut_map in probe["availability"].items():
        for _cut_id, info in cut_map.items():
            s_code = info.get("spot_source_code")
            v_code = info.get("vol_source_code")
            if s_code:
                tickers.append(f"{p} {s_code} Curncy")
            if v_code:
                for t in info.get("vol_tenors", ()):
                    tickers.append(f"{p}V{t} {v_code} Curncy")
                for t in info.get("rr25_tenors", ()):
                    tickers.append(f"{p}25R{t} {v_code} Curncy")
                for t in info.get("bf25_tenors", ()):
                    tickers.append(f"{p}25B{t} {v_code} Curncy")

    uniq = list(dict.fromkeys(tickers))
    ingested_syms = 0
    ingested_rows = 0
    for i in range(0, len(uniq), max(1, int(batch_size))):
        chunk = tuple(uniq[i : i + max(1, int(batch_size))])
        res = dao.market.ensure_history(
            chunk,
            start=start_date,
            end=end_date,
            fields=("close_price",),
            allow_ingest=True,
            fresh_as_of=end_date,
        )
        df = getattr(res, "data", None)
        if df is not None and not df.empty:
            ingested_syms += int((df.notna().sum() > 0).sum())
            ingested_rows += int(df.notna().sum().sum())

    return {
        "status": DataStatus.VALID.value if ingested_syms > 0 else DataStatus.UNAVAILABLE.value,
        "bloomberg_online": True,
        "symbols_requested": len(uniq),
        "symbols_ingested": ingested_syms,
        "rows_ingested": ingested_rows,
        "availability": probe["availability"],
    }


__all__ = [
    "FX_VOL_CUTS",
    "FX_VOL_CUT_AVAILABILITY",
    "FX_VOL_CUT_SPECS",
    "FX_VOL_CUT_TENORS",
    "FX_VOL_CUT_UNIVERSE",
    "FXVolCutSpec",
    "NYC_DEFAULT_PAIRS",
    "TKY_DEFAULT_PAIRS",
    "build_spot_cut_candidates",
    "build_spot_cut_ticker",
    "build_vol_cut_candidates",
    "build_vol_cut_tickers",
    "ingest_verified_vol_cuts",
    "is_bloomberg_online",
    "normalize_vol_cut",
    "probe_live_vol_cuts",
    "resolve_default_cut_for_pair",
]
