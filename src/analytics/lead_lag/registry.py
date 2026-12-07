# -*- coding: utf-8 -*-
"""Series catalog, BFIX cut clocks, pair alignment classifier, and preset universes."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional

_EOD_TOKENS: frozenset[str] = frozenset({"", "EOD", "BGN", "DAILY_CLOSE", "GENERIC"})
_TOKYO_CUT_RE = re.compile(r"^T(09|1[0-4])([03])$")
_LONDON_CUT_RE = re.compile(r"^L(0[89]|1[0-6])([03])$")

BFIX_UI_CUT_OPTIONS: tuple[tuple[str, str], ...] = (
    ("EOD", "EOD / BGN (Native Close)"),
    ("T090", "T090 — Tokyo 09:00 JST (00:00 UTC)"),
    ("T100", "T100 — Tokyo 10:00 JST (01:00 UTC)"),
    ("T110", "T110 — Tokyo 11:00 JST (02:00 UTC)"),
    ("T120", "T120 — Tokyo 12:00 JST (03:00 UTC)"),
    ("T130", "T130 — Tokyo 13:00 JST (04:00 UTC)"),
    ("T133", "T133 — Tokyo 13:30 JST (04:30 UTC)"),
    ("T140", "T140 — Tokyo 14:00 JST (05:00 UTC)"),
    ("L080", "L080 — London 08:00 UTC"),
    ("L120", "L120 — London 12:00 UTC"),
    ("L160", "L160 — London 16:00 UTC (WM)"),
)


@dataclass(frozen=True)
class SeriesSpec:
    """Metadata describing a canonical time series for lead-lag analysis."""

    series_id: str
    label: str
    source: str
    db_key: str
    frequency: str
    transform: str
    close_clock_utc: float
    pub_lag_days: int = 0
    is_matrix_priced: bool = False
    category: str = "other"
    bfix_prefix: Optional[str] = None


@dataclass(frozen=True)
class AlignmentInfo:
    """Timestamp synchronization & tradability classification for an (X, Y) pair."""

    status: str
    lag1_is_tz_gap: bool
    tradable_min_lag: int
    clock_diff_hours: float
    warning: str


def bfix_cut_utc_hour(cut: Optional[str]) -> Optional[float]:
    """Return UTC decimal hour for supported BFIX cuts (`T090`–`T140`, `L080`–`L160`).

    Excludes all `Nxxx` cuts (invalid on Bloomberg) and returns ``None`` for EOD tokens.
    """
    if cut is None:
        return None
    token = str(cut).strip().upper()
    if token in _EOD_TOKENS or token.startswith("N"):
        return None
    mt = _TOKYO_CUT_RE.match(token)
    if mt:
        local_hr = int(mt.group(1)) + (0.5 if mt.group(2) == "3" else 0.0)
        return (local_hr - 9.0) if local_hr <= 14.0 else None
    ml = _LONDON_CUT_RE.match(token)
    if ml:
        local_hr = int(ml.group(1)) + (0.5 if ml.group(2) == "3" else 0.0)
        return local_hr if local_hr <= 16.0 else None
    return None


def classify_pair_alignment(
    spec_x: SeriesSpec,
    spec_y: SeriesSpec,
    *,
    bfix_cut: Optional[str] = None,
) -> AlignmentInfo:
    """Classify close-clock and PIT alignment for leader ``spec_x`` -> follower ``spec_y``."""
    cut_utc = bfix_cut_utc_hour(bfix_cut)
    if cut_utc is not None and spec_x.bfix_prefix and spec_y.bfix_prefix:
        cut_lbl = str(bfix_cut).strip().upper()
        return AlignmentInfo(
            status="SYNCHRONOUS",
            lag1_is_tz_gap=False,
            tradable_min_lag=1,
            clock_diff_hours=0.0,
            warning=f"Matched BFIX {cut_lbl} cut ({cut_utc:.1f}h UTC).",
        )

    cx = cut_utc if (cut_utc is not None and spec_x.bfix_prefix) else spec_x.close_clock_utc
    cy = cut_utc if (cut_utc is not None and spec_y.bfix_prefix) else spec_y.close_clock_utc
    diff_h = round(float(cx) - float(cy), 2)

    if spec_x.pub_lag_days > 0 or spec_y.pub_lag_days > 0:
        note = (
            f"PIT release-shifted (X +{spec_x.pub_lag_days}d, "
            f"Y +{spec_y.pub_lag_days}d); tradable lag >= 1."
        )
        return AlignmentInfo("PIT_LAGGED", False, 1, diff_h, note)

    if spec_y.is_matrix_priced:
        note = (
            f"{spec_y.series_id} is matrix-priced; lag-1 may reflect stale index marks "
            "(tradable lag >= 2)."
        )
        return AlignmentInfo("STALE_MATRIX_INDEX", False, 2, diff_h, note)

    if spec_x.frequency == "D" and spec_y.frequency == "D" and cx > cy + 0.5:
        note = (
            f"{spec_x.series_id} closes ~{diff_h:.1f}h after {spec_y.series_id}; "
            "lag-1 mixes overnight TZ gap (tradable lag >= 2)."
        )
        return AlignmentInfo("NON_SYNCHRONOUS_TZ", True, 2, diff_h, note)

    return AlignmentInfo("SYNCHRONOUS", False, 1, diff_h, "")


def _build_market_catalog() -> dict[str, SeriesSpec]:
    """Construct verified equity, volatility, rates, and credit specs."""
    specs = [
        SeriesSpec("SPX", "S&P 500 Index", "daily_prices", "SPX Index", "D", "logret", 21.0, category="Equities"),
        SeriesSpec("NKY", "Nikkei 225 Index", "daily_prices", "NKY Index", "D", "logret", 6.0, category="Equities"),
        SeriesSpec("KOSPI", "KOSPI Index", "daily_prices", "KOSPI Index", "D", "logret", 6.5, category="Equities"),
        SeriesSpec("SHCOMP", "Shanghai Composite", "daily_prices", "SHCOMP Index", "D", "logret", 7.0, category="Equities"),
        SeriesSpec("HSI", "Hang Seng Index", "daily_prices", "HSI Index", "D", "logret", 8.0, category="Equities"),
        SeriesSpec("SX5E", "Euro Stoxx 50", "daily_prices", "SX5E Index", "D", "logret", 16.5, category="Equities"),
        SeriesSpec("VIX", "CBOE VIX Index", "daily_prices", "VIX Index", "D", "diff", 21.0, category="Volatility"),
        SeriesSpec("MOVE", "ICE BofA MOVE Index", "daily_prices", "MOVE Index", "D", "diff", 20.0, category="Volatility"),
        SeriesSpec("US2Y", "US 2Y Treasury Yield", "daily_prices", "USGG2YR Index", "D", "diff", 20.0, category="Rates"),
        SeriesSpec("US10Y", "US 10Y Treasury Yield", "daily_prices", "USGG10YR Index", "D", "diff", 20.0, category="Rates"),
        SeriesSpec("US2S10S", "US 2s10s Yield Slope", "ir_curves", "USD:10Y-2Y", "D", "diff", 20.0, category="Rates"),
        SeriesSpec("IR_USD_5Y", "USD 5Y Curve Yield", "ir_curves", "USD:5Y", "D", "diff", 20.0, category="Rates"),
        SeriesSpec("IR_CNY_2Y", "CNY 2Y Curve Yield", "ir_curves", "CNY:2Y", "D", "diff", 8.5, category="Rates"),
        SeriesSpec("IR_CNY_10Y", "CNY 10Y Curve Yield", "ir_curves", "CNY:10Y", "D", "diff", 8.5, category="Rates"),
        SeriesSpec("USBE10Y", "US 10Y Breakeven Inflation", "daily_prices", "USGGBE10 Index", "D", "diff", 20.0, category="Rates"),
        SeriesSpec("LF98OAS", "US HY OAS (Matrix)", "daily_prices", "LF98OAS Index", "D", "diff", 20.0, is_matrix_priced=True, category="Credit"),
        SeriesSpec("HYG", "iShares HY Corp Bond ETF", "daily_prices", "HYG US Equity", "D", "logret", 21.0, category="Credit"),
        SeriesSpec("LQD", "iShares IG Corp Bond ETF", "daily_prices", "LQD US Equity", "D", "logret", 21.0, category="Credit"),
        SeriesSpec("TLT", "iShares 20+Y Treasury ETF", "daily_prices", "TLT US Equity", "D", "logret", 21.0, category="Rates"),
    ]
    return {s.series_id: s for s in specs}


def _build_fx_macro_catalog() -> dict[str, SeriesSpec]:
    """Construct verified FX (with BFIX prefixes), commodity, COT, and CN macro specs."""
    specs = [
        SeriesSpec("DXY", "US Dollar Index (DXY)", "daily_prices", "DXY Curncy", "D", "logret", 22.0, category="FX"),
        SeriesSpec("EURUSD", "EUR/USD Spot", "daily_prices", "EURUSD Curncy", "D", "logret", 22.0, category="FX", bfix_prefix="EURUSD"),
        SeriesSpec("GBPUSD", "GBP/USD Spot", "daily_prices", "GBPUSD Curncy", "D", "logret", 22.0, category="FX", bfix_prefix="GBPUSD"),
        SeriesSpec("AUDUSD", "AUD/USD Spot", "daily_prices", "AUDUSD Curncy", "D", "logret", 22.0, category="FX", bfix_prefix="AUDUSD"),
        SeriesSpec("USDJPY", "USD/JPY Spot", "daily_prices", "USDJPY Curncy", "D", "logret", 22.0, category="FX", bfix_prefix="USDJPY"),
        SeriesSpec("USDCNH", "USD/CNH Spot", "daily_prices", "USDCNH Curncy", "D", "logret", 22.0, category="FX", bfix_prefix="USDCNH"),
        SeriesSpec("USDKRW", "USD/KRW Spot", "daily_prices", "USDKRW Curncy", "D", "logret", 22.0, category="FX", bfix_prefix="USDKRW"),
        SeriesSpec("USDSGD", "USD/SGD Spot", "daily_prices", "USDSGD Curncy", "D", "logret", 22.0, category="FX", bfix_prefix="USDSGD"),
        SeriesSpec("USDTHB", "USD/THB Spot", "daily_prices", "USDTHB Curncy", "D", "logret", 22.0, category="FX", bfix_prefix="USDTHB"),
        SeriesSpec("USDTWD", "USD/TWD Spot", "daily_prices", "USDTWD Curncy", "D", "logret", 22.0, category="FX", bfix_prefix="USDTWD"),
        SeriesSpec("USDHKD", "USD/HKD Spot", "daily_prices", "USDHKD Curncy", "D", "logret", 22.0, category="FX", bfix_prefix="USDHKD"),
        SeriesSpec("USDINR", "USD/INR Spot", "daily_prices", "USDINR Curncy", "D", "logret", 22.0, category="FX", bfix_prefix="USDINR"),
        SeriesSpec("COPPER", "COMEX Copper (HG1)", "daily_prices", "HG1 Comdty", "D", "logret", 18.0, category="Commodities"),
        SeriesSpec("GOLD", "Spot Gold (XAU/USD)", "daily_prices", "XAU Curncy", "D", "logret", 22.0, category="Commodities"),
        SeriesSpec("WTI", "WTI Crude Oil (CL1)", "daily_prices", "CL1 Comdty", "D", "logret", 19.5, category="Commodities"),
        SeriesSpec("COT_EUR", "CFTC COT EUR Net % OI", "cot_data", "EUR", "W", "diff", 20.5, pub_lag_days=3, category="Positioning"),
        SeriesSpec("COT_JPY", "CFTC COT JPY Net % OI", "cot_data", "JPY", "W", "diff", 20.5, pub_lag_days=3, category="Positioning"),
        SeriesSpec("COT_GBP", "CFTC COT GBP Net % OI", "cot_data", "GBP", "W", "diff", 20.5, pub_lag_days=3, category="Positioning"),
        SeriesSpec("COT_AUD", "CFTC COT AUD Net % OI", "cot_data", "AUD", "W", "diff", 20.5, pub_lag_days=3, category="Positioning"),
        SeriesSpec("COT_CAD", "CFTC COT CAD Net % OI", "cot_data", "CAD", "W", "diff", 20.5, pub_lag_days=3, category="Positioning"),
        SeriesSpec("COT_CHF", "CFTC COT CHF Net % OI", "cot_data", "CHF", "W", "diff", 20.5, pub_lag_days=3, category="Positioning"),
        SeriesSpec("COT_MXN", "CFTC COT MXN Net % OI", "cot_data", "MXN", "W", "diff", 20.5, pub_lag_days=3, category="Positioning"),
        SeriesSpec("CN_CORE_CPI_YOY", "China Core CPI YoY (%)", "macro_data", "CN:CN_CORE_CPI_YOY", "M", "diff", 8.0, pub_lag_days=10, category="China Macro"),
        SeriesSpec("CN_PPI_RM_YOY", "China PPI Raw Materials YoY (%)", "macro_data", "CN:CN_PPI_RM_YOY", "M", "diff", 8.0, pub_lag_days=10, category="China Macro"),
        SeriesSpec("CN_M2_YOY_PCT", "China M2 Money Supply YoY (%)", "macro_data", "CN:CN_M2_YOY_PCT", "M", "diff", 8.0, pub_lag_days=14, category="China Macro"),
        SeriesSpec("CN_IP_YOY_PCT", "China Industrial Prod YoY (%)", "macro_data", "CN:CN_IP_YOY_PCT", "M", "diff", 8.0, pub_lag_days=15, category="China Macro"),
        SeriesSpec("CN_RETAIL_YOY_PCT", "China Retail Sales YoY (%)", "macro_data", "CN:CN_RETAIL_YOY_PCT", "M", "diff", 8.0, pub_lag_days=15, category="China Macro"),
        SeriesSpec("CN_FAI_YTD_YOY_PCT", "China FAI YTD YoY (%)", "macro_data", "CN:CN_FAI_YTD_YOY_PCT", "M", "diff", 8.0, pub_lag_days=15, category="China Macro"),
    ]
    return {s.series_id: s for s in specs}


def _build_china_korea_catalog() -> dict[str, SeriesSpec]:
    """Construct verified China property/fiscal and Korea PIT flow specs."""
    specs = [
        SeriesSpec("CN_PROP_30CITY_AREA_D", "CN 30-City Sales Area (Daily)", "china_property", "CN_PROP_30CITY_AREA_D", "D", "diff", 8.0, pub_lag_days=1, category="China Property"),
        SeriesSpec("CN_PROP_30CITY_AREA_W", "CN 30-City Sales Area (Weekly)", "china_property", "CN_PROP_30CITY_AREA_W", "W", "diff", 8.0, pub_lag_days=2, category="China Property"),
        SeriesSpec("CN_PROP_30CITY_AREA_M", "CN 30-City Sales Area (Monthly)", "china_property", "CN_PROP_30CITY_AREA_M", "M", "diff", 8.0, pub_lag_days=3, category="China Property"),
        SeriesSpec("CN_PROP_70CITY_T1_YOY", "CN 70-City T1 Existing YoY (%)", "china_property", "CN_PROP_70CITY_EXIST_T1_YOY", "M", "diff", 8.0, pub_lag_days=16, category="China Property"),
        SeriesSpec("CN_FISC_GPB_BAL_M", "CN Fiscal General Budget Bal (M)", "china_fiscal", "CN_FISC_NAT_GPB_BAL_M", "M", "diff", 8.0, pub_lag_days=20, category="China Fiscal"),
        SeriesSpec("CN_FISC_GPB_EXP_M", "CN Fiscal General Budget Exp (M)", "china_fiscal", "CN_FISC_NAT_GPB_EXP_M", "M", "diff", 8.0, pub_lag_days=20, category="China Fiscal"),
        SeriesSpec("CN_FISC_TAX_REV_M", "CN Fiscal Tax Revenue (M)", "china_fiscal", "CN_FISC_NAT_TAX_REV_M", "M", "diff", 8.0, pub_lag_days=20, category="China Fiscal"),
        SeriesSpec("KR_KRX_FOREIGN_D", "KRX KOSPI Foreign Net Flow (T+1)", "korea_flows", "krx_investor_flows:foreign_net_flow", "D", "diff", 6.5, pub_lag_days=1, category="Korea Flows"),
        SeriesSpec("KR_KOSDAQ_FOREIGN_D", "KRX KOSDAQ Foreign Net Flow (T+1)", "korea_flows", "krx_kosdaq_flows:foreign_net_flow", "D", "diff", 6.5, pub_lag_days=1, category="Korea Flows"),
        SeriesSpec("KR_SEIBRO_OUTBOUND_D", "KSD SEIBRO Outbound Flow (T+1)", "korea_flows", "seibro_outbound_flows:outbound_net_flow", "D", "diff", 6.5, pub_lag_days=1, category="Korea Flows"),
        SeriesSpec("KR_BOP_CA_M", "Korea BoP Current Account (M)", "korea_flows", "bok_bop_bpm6_monthly:ca", "M", "diff", 6.5, pub_lag_days=38, category="Korea Flows"),
        SeriesSpec("KR_BOP_PI_ASSET_M", "Korea BoP Resident PI Asset (M)", "korea_flows", "bok_bop_bpm6_monthly:pi_asset", "M", "diff", 6.5, pub_lag_days=38, category="Korea Flows"),
        SeriesSpec("KR_BOP_PI_LIAB_M", "Korea BoP Foreign PI Liab (M)", "korea_flows", "bok_bop_bpm6_monthly:pi_liab", "M", "diff", 6.5, pub_lag_days=38, category="Korea Flows"),
        SeriesSpec("KR_TRADE_BAL_M", "Korea Customs Trade Balance (M)", "korea_flows", "bok_customs_monthly_hist:trade_balance_usd_mn", "M", "diff", 6.5, pub_lag_days=15, category="Korea Flows"),
        SeriesSpec("KR_EXPORTS_M", "Korea Customs Total Exports (M)", "korea_flows", "bok_customs_monthly_hist:total_export_usd_mn", "M", "diff", 6.5, pub_lag_days=15, category="Korea Flows"),
        SeriesSpec("KR_FX_RESERVES_M", "Korea FX Reserves (M)", "korea_flows", "bok_fx_reserves_monthly:total_usd_mn", "M", "diff", 6.5, pub_lag_days=5, category="Korea Flows"),
        SeriesSpec("KR_FX_DEPOSITS_M", "Korea Onshore FX Deposits (M)", "korea_flows", "bok_fx_deposits_monthly:fx_deposits_krw_bn", "M", "diff", 6.5, pub_lag_days=20, category="Korea Flows"),
    ]
    return {s.series_id: s for s in specs}


SERIES_CATALOG: dict[str, SeriesSpec] = {
    **_build_market_catalog(),
    **_build_fx_macro_catalog(),
    **_build_china_korea_catalog(),
}

PRESET_UNIVERSES: dict[str, dict[str, Any]] = {
    "cross_asset_daily": {
        "label": "Cross-Asset Daily (TZ-Aware)",
        "description": "Global equities, rates, credit, FX, volatility, and commodities with explicit close-clock TZ checks.",
        "default_freq": "D",
        "default_max_lag": 10,
        "default_bfix_cut": None,
        "pairs": [
            ("SPX", "NKY"),
            ("SPX", "KOSPI"),
            ("SPX", "HSI"),
            ("SPX", "SX5E"),
            ("SPX", "HYG"),
            ("VIX", "SPX"),
            ("VIX", "USDJPY"),
            ("US10Y", "USDJPY"),
            ("US2Y", "DXY"),
            ("DXY", "GOLD"),
            ("COPPER", "AUDUSD"),
            ("COPPER", "USDCNH"),
            ("HYG", "LF98OAS"),
        ],
    },
    "bfix_fx_sync": {
        "label": "BFIX FX Synchronized (T110)",
        "description": "Intraday Tokyo BFIX spot cuts matched to the exact same timestamp (eliminates close-clock gaps).",
        "default_freq": "D",
        "default_max_lag": 10,
        "default_bfix_cut": "T110",
        "pairs": [
            ("USDCNH", "USDKRW"),
            ("USDCNH", "USDSGD"),
            ("USDCNH", "USDTWD"),
            ("USDCNH", "USDTHB"),
            ("USDJPY", "USDCNH"),
            ("USDJPY", "USDKRW"),
            ("USDSGD", "USDTHB"),
            ("USDKRW", "USDTWD"),
            ("USDCNH", "USDHKD"),
        ],
    },
    "rates_credit": {
        "label": "Rates & Credit Spreads",
        "description": "Treasury curve, 2s10s slope, breakevens, MOVE/VIX vol, HY/IG ETFs, and matrix-priced OAS.",
        "default_freq": "D",
        "default_max_lag": 10,
        "default_bfix_cut": None,
        "pairs": [
            ("US2Y", "US10Y"),
            ("US2S10S", "SPX"),
            ("USBE10Y", "US10Y"),
            ("MOVE", "US10Y"),
            ("MOVE", "VIX"),
            ("HYG", "LF98OAS"),
            ("VIX", "LF98OAS"),
            ("TLT", "HYG"),
            ("IR_USD_5Y", "DXY"),
            ("IR_CNY_10Y", "USDCNH"),
        ],
    },
    "cot_weekly": {
        "label": "CFTC COT Weekly (PIT Fri)",
        "description": "Tuesday CFTC net % OI positioning shifted +3d to Friday release vs G10 FX, rates, and copper.",
        "default_freq": "W",
        "default_max_lag": 8,
        "default_bfix_cut": None,
        "pairs": [
            ("COT_EUR", "EURUSD"),
            ("COT_JPY", "USDJPY"),
            ("COT_GBP", "GBPUSD"),
            ("COT_AUD", "AUDUSD"),
            ("COT_JPY", "US10Y"),
            ("COT_AUD", "COPPER"),
            ("COT_EUR", "DXY"),
        ],
    },
    "china_macro_property": {
        "label": "China Macro, Property & Fiscal (PIT)",
        "description": "Clean PIT China macro (NBS Core CPI, PPIRM, M2), 30/70-city property, and fiscal impulse vs Asia assets.",
        "default_freq": "M",
        "default_max_lag": 6,
        "default_bfix_cut": None,
        "pairs": [
            ("CN_M2_YOY_PCT", "SHCOMP"),
            ("CN_M2_YOY_PCT", "COPPER"),
            ("CN_CORE_CPI_YOY", "IR_CNY_10Y"),
            ("CN_PPI_RM_YOY", "COPPER"),
            ("CN_PROP_30CITY_AREA_M", "SHCOMP"),
            ("CN_PROP_30CITY_AREA_M", "HSI"),
            ("CN_PROP_30CITY_AREA_M", "AUDUSD"),
            ("CN_PROP_70CITY_T1_YOY", "USDCNH"),
            ("CN_FISC_GPB_BAL_M", "SHCOMP"),
            ("CN_FISC_GPB_EXP_M", "COPPER"),
        ],
    },
    "korea_pit_flows": {
        "label": "Korea PIT Flows (DuckDB)",
        "description": "Daily T+1 KRX/KOSDAQ/SEIBRO flows and monthly PIT BoP/customs trade vs USDKRW and KOSPI.",
        "default_freq": "D",
        "default_max_lag": 6,
        "default_bfix_cut": None,
        "pairs": [
            ("KR_KRX_FOREIGN_D", "USDKRW"),
            ("KR_KRX_FOREIGN_D", "KOSPI"),
            ("KR_KOSDAQ_FOREIGN_D", "KOSPI"),
            ("KR_SEIBRO_OUTBOUND_D", "USDKRW"),
            ("KR_TRADE_BAL_M", "USDKRW"),
            ("KR_EXPORTS_M", "KOSPI"),
            ("KR_BOP_CA_M", "USDKRW"),
            ("KR_BOP_PI_ASSET_M", "USDKRW"),
            ("KR_FX_RESERVES_M", "USDKRW"),
        ],
    },
}


def get_series_spec(series_id: str) -> SeriesSpec:
    """Lookup a canonical :class:`SeriesSpec` by ID (raises ``KeyError`` if unknown)."""
    key = str(series_id).strip()
    if key not in SERIES_CATALOG:
        raise KeyError(f"Unknown lead-lag series_id: {series_id!r}")
    return SERIES_CATALOG[key]


def list_series_options() -> list[dict[str, str]]:
    """Return Dash dropdown options sorted by category and series ID."""
    ordered = sorted(SERIES_CATALOG.values(), key=lambda s: (s.category, s.series_id))
    return [
        {"label": f"[{s.category}] {s.series_id} — {s.label}", "value": s.series_id}
        for s in ordered
    ]
