"""
FX Carry Model — Ticker Configuration

Defines 25 USDXXX currency pairs and Bloomberg field mappings for 6 macro variables:
- Swap rate differential vs USD
- CPI expectation differential vs USD  
- RGDP expectation differential vs USD
- M1 velocity differential vs USD
- M1 growth differential vs USD
- Private debt growth differential vs USD

All rates are converted to US-differential (local - US) for regression.
"""

from dataclasses import dataclass
from typing import Dict, List

# ============================================================================
# Currency Pairs — 25 USDXXX pairs
# ============================================================================

@dataclass
class FXTicker:
    """Currency pair with Bloomberg ticker and field mappings"""
    pair: str                    # e.g., "USD-ZAR"
    bbg_spot: str                # e.g., "ZAR Curncy" (note: BBG uses XXX Curncy, USD is base)
    bbg_swap: str                # e.g., "ZARSW2Y Index" (2Y swap rate)
    bbg_cpi: str                 # e.g., "BCPIFUTM Index" (CPI forward)
    bbg_rgdp: str                # e.g., "ECGDUS 1Y Index" (RGDP forecast)
    bbg_m1_vel: str              # e.g., "M1VTTL Index" (M1 velocity)
    bbg_m1_growth: str           # e.g., "M1 Index" (M1 money supply)
    bbg_debt: str                # e.g., "CREDITFA Index" (private debt growth)


# 25 USDXXX pairs with Bloomberg tickers
FX_TICKERS: List[FXTicker] = [
    FXTicker("USD-EUR", "EUR Curncy", "EUPSW2Y Index", "BCPIEUR Index", "ECGDEU 1Y Index", "M1VTTL EU Index", "M1 EU Index", "CREDITFA EU Index"),
    FXTicker("USD-ZAR", "ZAR Curncy", "ZARSW2Y Index", "BCPIZAR Index", "ECGDZA 1Y Index", "M1VTTL ZA Index", "M1 ZA Index", "CREDITFA ZA Index"),
    FXTicker("USD-GBP", "GBP Curncy", "GBPSW2Y Index", "BCPIGBP Index", "ECGDUK 1Y Index", "M1VTTL UK Index", "M1 UK Index", "CREDITFA UK Index"),
    FXTicker("USD-JPY", "JPY Curncy", "JPYSW2Y Index", "BCPIJPY Index", "ECGDJP 1Y Index", "M1VTTL JP Index", "M1 JP Index", "CREDITFA JP Index"),
    FXTicker("USD-CNH", "CNH Curncy", "CNHSW2Y Index", "BCPICNH Index", "ECGDCN 1Y Index", "M1VTTL CN Index", "M1 CN Index", "CREDITFA CN Index"),
    FXTicker("USD-KRW", "KRW Curncy", "KRWSW2Y Index", "BCPIKRW Index", "ECGDKR 1Y Index", "M1VTTL KR Index", "M1 KR Index", "CREDITFA KR Index"),
    FXTicker("USD-SGD", "SGD Curncy", "SGDSW2Y Index", "BCPISGD Index", "ECGDSG 1Y Index", "M1VTTL SG Index", "M1 SG Index", "CREDITFA SG Index"),
    FXTicker("USD-THB", "THB Curncy", "THBSW2Y Index", "BCPITHB Index", "ECGDTH 1Y Index", "M1VTTL TH Index", "M1 TH Index", "CREDITFA TH Index"),
    FXTicker("USD-INR", "INR Curncy", "INRSW2Y Index", "BCPIINR Index", "ECGDIN 1Y Index", "M1VTTL IN Index", "M1 IN Index", "CREDITFA IN Index"),
    FXTicker("USD-IDR", "IDR Curncy", "IDRSW2Y Index", "BCPIIDR Index", "ECGDID 1Y Index", "M1VTTL ID Index", "M1 ID Index", "CREDITFA ID Index"),
    FXTicker("USD-MYR", "MYR Curncy", "MYRSW2Y Index", "BCPIMYR Index", "ECGDMY 1Y Index", "M1VTTL MY Index", "M1 MY Index", "CREDITFA MY Index"),
    FXTicker("USD-PHP", "PHP Curncy", "PHPSW2Y Index", "BCPIPHP Index", "ECGDPH 1Y Index", "M1VTTL PH Index", "M1 PH Index", "CREDITFA PH Index"),
    FXTicker("USD-VND", "VND Curncy", "VNDSW2Y Index", "BCPIVND Index", "ECGDVN 1Y Index", "M1VTTL VN Index", "M1 VN Index", "CREDITFA VN Index"),
    FXTicker("USD-TWD", "TWD Curncy", "TWDSW2Y Index", "BCPITWD Index", "ECGDTW 1Y Index", "M1VTTL TW Index", "M1 TW Index", "CREDITFA TW Index"),
    FXTicker("USD-MXN", "MXN Curncy", "MXNSW2Y Index", "BCPIMXN Index", "ECGDMX 1Y Index", "M1VTTL MX Index", "M1 MX Index", "CREDITFA MX Index"),
    FXTicker("USD-BRL", "BRL Curncy", "BRLSW2Y Index", "BCPIBR Index", "ECGDBR 1Y Index", "M1VTTL BR Index", "M1 BR Index", "CREDITFA BR Index"),
    FXTicker("USD-TRY", "TRY Curncy", "TRYSW2Y Index", "BCPITRY Index", "ECGDTR 1Y Index", "M1VTTL TR Index", "M1 TR Index", "CREDITFA TR Index"),
    FXTicker("USD-PLN", "PLN Curncy", "PLNSW2Y Index", "BCPIPLN Index", "ECGDPL 1Y Index", "M1VTTL PL Index", "M1 PL Index", "CREDITFA PL Index"),
    FXTicker("USD-HUF", "HUF Curncy", "HUFSW2Y Index", "BCPIHUF Index", "ECGDHU 1Y Index", "M1VTTL HU Index", "M1 HU Index", "CREDITFA HU Index"),
    FXTicker("USD-CZK", "CZK Curncy", "CZKSW2Y Index", "BCPICZK Index", "ECGDCZ 1Y Index", "M1VTTL CZ Index", "M1 CZ Index", "CREDITFA CZ Index"),
    FXTicker("USD-RON", "RON Curncy", "RONSW2Y Index", "BCPIRON Index", "ECGDRO 1Y Index", "M1VTTL RO Index", "M1 RO Index", "CREDITFA RO Index"),
    FXTicker("USD-ILS", "ILS Curncy", "ILSSW2Y Index", "BCPIILS Index", "ECGDIL 1Y Index", "M1VTTL IL Index", "M1 IL Index", "CREDITFA IL Index"),
    FXTicker("USD-AUD", "AUD Curncy", "AUDSW2Y Index", "BCPIAUD Index", "ECGDAU 1Y Index", "M1VTTL AU Index", "M1 AU Index", "CREDITFA AU Index"),
    FXTicker("USD-NZD", "NZD Curncy", "NZDSW2Y Index", "BCPI NZ Index", "ECGDNZ 1Y Index", "M1VTTL NZ Index", "M1 NZ Index", "CREDITFA NZ Index"),
    FXTicker("USD-CAD", "CAD Curncy", "CADSW2Y Index", "BCPI CAD Index", "ECGDCA 1Y Index", "M1VTTL CA Index", "M1 CA Index", "CREDITFA CA Index"),
    FXTicker("USD-SEK", "SEK Curncy", "SEKSW2Y Index", "BCPISEK Index", "ECGDSE 1Y Index", "M1VTTL SE Index", "M1 SE Index", "CREDITFA SE Index"),
]


# US reference tickers (for differential calculation)
US_TICKERS = {
    "swap": "USSW2Y Index",      # 2Y USD swap rate
    "cpi": "BCPI Index",          # US CPI
    "rgdp": "ECGDUS 1Y Index",   # US RGDP forecast
    "m1_vel": "M1VTTL Index",     # US M1 velocity
    "m1_growth": "M1 Index",      # US M1 money supply
    "debt": "CREDITFA Index",    # US private debt growth
}


def get_ticker_dict() -> Dict[str, FXTicker]:
    """Return a dictionary mapping pair name to FXTicker"""
    return {t.pair: t for t in FX_TICKERS}
