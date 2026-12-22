"""Canonical universe of major global commodities for consolidated move tracking."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class CommoditySpec:
    """Immutable metadata for one canonical commodity contract."""

    code: str
    name: str
    sector: str
    futures_symbol: str
    unit: str
    iv_fallback_symbol: Optional[str] = None
    spot_symbol: Optional[str] = None
    cot_name: Optional[str] = None


SECTOR_ORDER: tuple[str, ...] = ("Energy", "Precious", "Industrial", "Agriculture")

MAJOR_COMMODITIES: tuple[CommoditySpec, ...] = (
    # Energy (5)
    CommoditySpec("WTI", "WTI Crude Oil", "Energy", "CL1 Comdty", "$/bbl", "OVX Index", None, "Crude Oil"),
    CommoditySpec("BRENT", "Brent Crude Oil", "Energy", "CO1 Comdty", "$/bbl", "OVX Index", None, None),
    CommoditySpec("NATGAS", "Henry Hub NatGas", "Energy", "NG1 Comdty", "$/MMBtu", None, None, "Natural Gas"),
    CommoditySpec("RBOB", "RBOB Gasoline", "Energy", "XB1 Comdty", "c/gal", None, None, None),
    CommoditySpec("GASOIL", "ICE Gasoil", "Energy", "QS1 Comdty", "$/mt", None, None, None),
    # Precious Metals (4)
    CommoditySpec("GOLD", "Gold (COMEX)", "Precious", "GC1 Comdty", "$/oz", "XAUUSDV1M Curncy", "XAU Curncy", "Gold"),
    CommoditySpec("SILVER", "Silver (COMEX)", "Precious", "SI1 Comdty", "$/oz", "XAGUSDV1M Curncy", "XAG Curncy", "Silver"),
    CommoditySpec("PLATINUM", "Platinum", "Precious", "PL1 Comdty", "$/oz", "XPTUSDV1M Curncy", "XPT Curncy", None),
    CommoditySpec("PALLADIUM", "Palladium", "Precious", "PA1 Comdty", "$/oz", "XPDUSDV1M Curncy", "XPD Curncy", None),
    # Industrial Metals (4)
    CommoditySpec("COPPER", "Copper (COMEX)", "Industrial", "HG1 Comdty", "c/lb", None, None, "Copper"),
    CommoditySpec("ALUMINUM", "Aluminum (LME)", "Industrial", "LA1 Comdty", "$/mt", None, None, None),
    CommoditySpec("NICKEL", "Nickel (LME)", "Industrial", "LN1 Comdty", "$/mt", None, None, None),
    CommoditySpec("ZINC", "Zinc (LME)", "Industrial", "LX1 Comdty", "$/mt", None, None, None),
    # Agriculture & Softs (7)
    CommoditySpec("CORN", "Corn (CBOT)", "Agriculture", "C 1 Comdty", "c/bu", None, None, None),
    CommoditySpec("SOYBEANS", "Soybeans (CBOT)", "Agriculture", "S 1 Comdty", "c/bu", None, None, None),
    CommoditySpec("WHEAT", "Wheat (CBOT)", "Agriculture", "W 1 Comdty", "c/bu", None, None, None),
    CommoditySpec("SUGAR", "Sugar #11", "Agriculture", "SB1 Comdty", "c/lb", None, None, None),
    CommoditySpec("COFFEE", "Coffee Arabica", "Agriculture", "KC1 Comdty", "c/lb", None, None, None),
    CommoditySpec("COCOA", "Cocoa", "Agriculture", "CC1 Comdty", "$/mt", None, None, None),
    CommoditySpec("COTTON", "Cotton #2", "Agriculture", "CT1 Comdty", "c/lb", None, None, None),
)

STANDALONE_IV_INDICES: tuple[str, ...] = (
    "OVX Index",
    "GVZ Index",
    "VXSLV Index",
    "XAUUSDV1M Curncy",
    "XAGUSDV1M Curncy",
    "XPTUSDV1M Curncy",
    "XPDUSDV1M Curncy",
)


def get_commodity_universe(sector: Optional[str] = None) -> tuple[CommoditySpec, ...]:
    """Return canonical commodity specs, optionally filtered by sector."""
    if not sector or str(sector).strip().lower() == "all":
        return MAJOR_COMMODITIES
    target = str(sector).strip().lower()
    return tuple(spec for spec in MAJOR_COMMODITIES if spec.sector.lower() == target)


def get_commodity_spec(code_or_symbol: str) -> Optional[CommoditySpec]:
    """Resolve a CommoditySpec by short code, name, or Bloomberg futures symbol."""
    key = str(code_or_symbol or "").strip().lower()
    for spec in MAJOR_COMMODITIES:
        if key in {spec.code.lower(), spec.name.lower(), spec.futures_symbol.lower()}:
            return spec
    return None


def get_all_required_symbols(sector: Optional[str] = None) -> tuple[str, ...]:
    """Return deduplicated futures, spot, and fallback IV symbols for DAO queries."""
    seen: list[str] = []
    for spec in get_commodity_universe(sector):
        for sym in (spec.futures_symbol, spec.iv_fallback_symbol, spec.spot_symbol):
            if sym and sym not in seen:
                seen.append(sym)
    return tuple(seen)
