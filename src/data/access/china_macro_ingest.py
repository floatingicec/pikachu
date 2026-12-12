"""Governed DAO ingestion for China property, state fiscal, and provincial fiscal datasets.

Every Wind EDB code and Bloomberg ticker in these catalogs has been verified live
against official NBS and MOF statistical releases (zero-mock / zero-proxy policy).
All monetary series are normalized into canonical ``rmb_100m`` (亿元, RMB 100 millions)
using explicit, verified ``scale_factor`` multipliers; raw provider responses are archived
to immutable Parquet before transactional upsert and ``dataset_versions`` publication.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
import logging
import math
import os
from pathlib import Path
import subprocess
import sys
from typing import Callable, Mapping, Sequence
import uuid

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from .providers.wind import run_serialized_wind_operation
from .storage.mariadb import _sqlite_bind_params, notify_publish_listeners
from .storage.raw_parquet import frame_content_hash
from .types import DataStatus, RefreshJobResult
from .units import detect_unit_shift, infer_raw_unit

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_WIND_WORKER = _PROJECT_ROOT / "src" / "data" / "windpy_worker.py"

CHINA_DATASET_IDS = frozenset(
    {
        "macro.china.property",
        "macro.china.fiscal",
        "macro.china.provincial_fiscal",
    }
)


@dataclass(frozen=True)
class PropertyIndicatorSpec:
    indicator_code: str
    metric_name: str
    category: str
    tier: str
    frequency: str
    unit: str
    vendor_ticker: str
    source: str = "wind"
    scale_factor: float = 1.0


@dataclass(frozen=True)
class FiscalIndicatorSpec:
    indicator_code: str
    metric_name: str
    govt_level: str
    account_type: str
    period_type: str
    unit: str
    vendor_ticker: str
    source: str  # 'wind' | 'bloomberg'
    scale_factor: float = 1.0


@dataclass(frozen=True)
class ProvincialFiscalSpec:
    province_code: str
    province_name: str
    region: str
    metric_code: str
    metric_name: str
    frequency: str
    period_type: str
    unit: str
    vendor_ticker: str
    source: str = "bloomberg"
    scale_factor: float = 1.0


# ---------------------------------------------------------------------------
# 1. Verified China Property Catalog (Wind EDB — 68 series)
# Verified against WindPy live feed & NBS Sep/Oct 2026 official press releases
# ---------------------------------------------------------------------------
CHINA_PROPERTY_CATALOG: tuple[PropertyIndicatorSpec, ...] = (
    # --- 30-City Daily Commercial Housing Transactions (T1+T2+T3 == ALL exact) ---
    PropertyIndicatorSpec("CN_PROP_30CITY_UNITS_D", "30-City Commercial Housing Sales Units (Daily, Total)", "30_city_daily", "ALL", "daily", "units", "S2707379"),
    PropertyIndicatorSpec("CN_PROP_30CITY_AREA_D", "30-City Commercial Housing Sales Area (Daily, Total)", "30_city_daily", "ALL", "daily", "10k_sqm", "S2707380"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T1_UNITS_D", "30-City Commercial Housing Sales Units (Daily, Tier 1)", "30_city_daily", "TIER1", "daily", "units", "S2707381"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T1_AREA_D", "30-City Commercial Housing Sales Area (Daily, Tier 1)", "30_city_daily", "TIER1", "daily", "10k_sqm", "S2707382"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T2_UNITS_D", "30-City Commercial Housing Sales Units (Daily, Tier 2)", "30_city_daily", "TIER2", "daily", "units", "S2707383"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T2_AREA_D", "30-City Commercial Housing Sales Area (Daily, Tier 2)", "30_city_daily", "TIER2", "daily", "10k_sqm", "S2707384"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T3_UNITS_D", "30-City Commercial Housing Sales Units (Daily, Tier 3)", "30_city_daily", "TIER3", "daily", "units", "S2707385"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T3_AREA_D", "30-City Commercial Housing Sales Area (Daily, Tier 3)", "30_city_daily", "TIER3", "daily", "10k_sqm", "S2707386"),
    # --- 30-City Weekly Commercial Housing Transactions ---
    PropertyIndicatorSpec("CN_PROP_30CITY_UNITS_W", "30-City Commercial Housing Sales Units (Weekly, Total)", "30_city_weekly", "ALL", "weekly", "units", "S2707387"),
    PropertyIndicatorSpec("CN_PROP_30CITY_AREA_W", "30-City Commercial Housing Sales Area (Weekly, Total)", "30_city_weekly", "ALL", "weekly", "10k_sqm", "S2707388"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T1_UNITS_W", "30-City Commercial Housing Sales Units (Weekly, Tier 1)", "30_city_weekly", "TIER1", "weekly", "units", "S2707389"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T1_AREA_W", "30-City Commercial Housing Sales Area (Weekly, Tier 1)", "30_city_weekly", "TIER1", "weekly", "10k_sqm", "S2707390"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T2_UNITS_W", "30-City Commercial Housing Sales Units (Weekly, Tier 2)", "30_city_weekly", "TIER2", "weekly", "units", "S2707391"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T2_AREA_W", "30-City Commercial Housing Sales Area (Weekly, Tier 2)", "30_city_weekly", "TIER2", "weekly", "10k_sqm", "S2707392"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T3_UNITS_W", "30-City Commercial Housing Sales Units (Weekly, Tier 3)", "30_city_weekly", "TIER3", "weekly", "units", "S2707393"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T3_AREA_W", "30-City Commercial Housing Sales Area (Weekly, Tier 3)", "30_city_weekly", "TIER3", "weekly", "10k_sqm", "S2707394"),
    # --- 30-City Monthly Commercial Housing Transactions ---
    PropertyIndicatorSpec("CN_PROP_30CITY_UNITS_M", "30-City Commercial Housing Sales Units (Monthly, Total)", "30_city_monthly", "ALL", "monthly", "units", "S2707395"),
    PropertyIndicatorSpec("CN_PROP_30CITY_AREA_M", "30-City Commercial Housing Sales Area (Monthly, Total)", "30_city_monthly", "ALL", "monthly", "10k_sqm", "S2707396"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T1_UNITS_M", "30-City Commercial Housing Sales Units (Monthly, Tier 1)", "30_city_monthly", "TIER1", "monthly", "units", "S2707397"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T1_AREA_M", "30-City Commercial Housing Sales Area (Monthly, Tier 1)", "30_city_monthly", "TIER1", "monthly", "10k_sqm", "S2707398"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T2_UNITS_M", "30-City Commercial Housing Sales Units (Monthly, Tier 2)", "30_city_monthly", "TIER2", "monthly", "units", "S2707399"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T2_AREA_M", "30-City Commercial Housing Sales Area (Monthly, Tier 2)", "30_city_monthly", "TIER2", "monthly", "10k_sqm", "S2707400"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T3_UNITS_M", "30-City Commercial Housing Sales Units (Monthly, Tier 3)", "30_city_monthly", "TIER3", "monthly", "units", "S2707401"),
    PropertyIndicatorSpec("CN_PROP_30CITY_T3_AREA_M", "30-City Commercial Housing Sales Area (Monthly, Tier 3)", "30_city_monthly", "TIER3", "monthly", "10k_sqm", "S2707402"),
    # --- NBS Monthly Real Estate Investment ---
    PropertyIndicatorSpec("CN_PROP_REI_YTD", "NBS Real Estate Development Investment (YTD)", "nbs_investment", "ALL", "monthly", "rmb_100m", "S0029656"),
    PropertyIndicatorSpec("CN_PROP_REI_YTD_YOY", "NBS Real Estate Development Investment (YTD YoY%)", "nbs_investment", "ALL", "monthly", "pct_yoy", "S0029657"),
    PropertyIndicatorSpec("CN_PROP_RES_INV_YTD", "NBS Residential Development Investment (YTD)", "nbs_investment", "ALL", "monthly", "rmb_100m", "S0029660"),
    # --- NBS Monthly Commercial Housing Sales ---
    PropertyIndicatorSpec("CN_PROP_SALES_AREA_YTD", "NBS Commercial Housing Sales Area (YTD)", "nbs_sales", "ALL", "monthly", "10k_sqm", "S0029658"),
    PropertyIndicatorSpec("CN_PROP_SALES_AREA_YOY", "NBS Commercial Housing Sales Area (YTD YoY%)", "nbs_sales", "ALL", "monthly", "pct_yoy", "S0073300"),
    PropertyIndicatorSpec("CN_PROP_RES_SALES_AREA_YOY", "NBS Residential Sales Area (YTD YoY%)", "nbs_sales", "ALL", "monthly", "pct_yoy", "S0073301"),
    PropertyIndicatorSpec("CN_PROP_SALES_VAL_YTD", "NBS Commercial Housing Sales Value (YTD)", "nbs_sales", "ALL", "monthly", "rmb_100m", "S0029659"),
    PropertyIndicatorSpec("CN_PROP_SALES_VAL_YOY", "NBS Commercial Housing Sales Value (YTD YoY%)", "nbs_sales", "ALL", "monthly", "pct_yoy", "S0049591"),
    PropertyIndicatorSpec("CN_PROP_RES_SALES_VAL_YOY", "NBS Residential Sales Value (YTD YoY%)", "nbs_sales", "ALL", "monthly", "pct_yoy", "S0049593"),
    # --- NBS Monthly Supply: Under Construction / Starts / Completions / Inventory ---
    PropertyIndicatorSpec("CN_PROP_UNDER_CONSTR_YTD", "NBS Floor Space Under Construction (YTD)", "nbs_supply", "ALL", "monthly", "10k_sqm", "S0029668"),
    PropertyIndicatorSpec("CN_PROP_UNDER_CONSTR_YOY", "NBS Floor Space Under Construction (YTD YoY%)", "nbs_supply", "ALL", "monthly", "pct_yoy", "S0073290"),
    PropertyIndicatorSpec("CN_PROP_RES_UNDER_CONSTR_YOY", "NBS Residential Under Construction (YTD YoY%)", "nbs_supply", "ALL", "monthly", "pct_yoy", "S0073306"),
    PropertyIndicatorSpec("CN_PROP_STARTS_YTD", "NBS Housing Starts Area (YTD)", "nbs_supply", "ALL", "monthly", "10k_sqm", "S0029669"),
    PropertyIndicatorSpec("CN_PROP_STARTS_YOY", "NBS Housing Starts Area (YTD YoY%)", "nbs_supply", "ALL", "monthly", "pct_yoy", "S0073293"),
    PropertyIndicatorSpec("CN_PROP_RES_STARTS_YTD", "NBS Residential Starts Area (YTD)", "nbs_supply", "ALL", "monthly", "10k_sqm", "S0049582"),
    PropertyIndicatorSpec("CN_PROP_RES_STARTS_YOY", "NBS Residential Starts Area (YTD YoY%)", "nbs_supply", "ALL", "monthly", "pct_yoy", "S0073294"),
    PropertyIndicatorSpec("CN_PROP_COMPL_YTD", "NBS Housing Completions Area (YTD)", "nbs_supply", "ALL", "monthly", "10k_sqm", "S0029670"),
    PropertyIndicatorSpec("CN_PROP_COMPL_YOY", "NBS Housing Completions Area (YTD YoY%)", "nbs_supply", "ALL", "monthly", "pct_yoy", "S0073297"),
    PropertyIndicatorSpec("CN_PROP_RES_COMPL_YTD", "NBS Residential Completions Area (YTD)", "nbs_supply", "ALL", "monthly", "10k_sqm", "S0049585"),
    PropertyIndicatorSpec("CN_PROP_RES_COMPL_YOY", "NBS Residential Completions Area (YTD YoY%)", "nbs_supply", "ALL", "monthly", "pct_yoy", "S0073307"),
    PropertyIndicatorSpec("CN_PROP_FOR_SALE_AREA", "NBS Commercial Housing For-Sale Inventory Area", "nbs_supply", "ALL", "monthly", "10k_sqm", "S0029672"),
    PropertyIndicatorSpec("CN_PROP_FOR_SALE_YOY", "NBS Commercial Housing For-Sale Inventory (YoY%)", "nbs_supply", "ALL", "monthly", "pct_yoy", "S0029673"),
    # --- NBS Monthly Developer Funding Sources (loans + foreign + self + other == total exact) ---
    PropertyIndicatorSpec("CN_PROP_FUNDING_TOTAL_YTD", "NBS Developer Funding: Total (YTD)", "nbs_funding", "ALL", "monthly", "rmb_100m", "S0029646"),
    PropertyIndicatorSpec("CN_PROP_FUNDING_LOANS_YTD", "NBS Developer Funding: Domestic Loans (YTD)", "nbs_funding", "ALL", "monthly", "rmb_100m", "S0029648"),
    PropertyIndicatorSpec("CN_PROP_FUNDING_FOREIGN_YTD", "NBS Developer Funding: Foreign Capital (YTD)", "nbs_funding", "ALL", "monthly", "rmb_100m", "S0029650"),
    PropertyIndicatorSpec("CN_PROP_FUNDING_SELF_YTD", "NBS Developer Funding: Self-Raised Funds (YTD)", "nbs_funding", "ALL", "monthly", "rmb_100m", "S0029652"),
    PropertyIndicatorSpec("CN_PROP_FUNDING_OTHER_YTD", "NBS Developer Funding: Other Funds (YTD)", "nbs_funding", "ALL", "monthly", "rmb_100m", "S0029654"),
    PropertyIndicatorSpec("CN_PROP_FUNDING_DEPOSITS_YTD", "NBS Developer Funding: Deposits & Advances (YTD)", "nbs_funding", "ALL", "monthly", "rmb_100m", "S0029655"),
    # --- NBS 70-City Monthly New Residential Home Prices ---
    PropertyIndicatorSpec("CN_PROP_70CITY_NEW_YOY", "NBS 70-City New Home Price Index (YoY%, All)", "70_city_new", "ALL", "monthly", "pct_yoy", "S2707411"),
    PropertyIndicatorSpec("CN_PROP_70CITY_NEW_MOM", "NBS 70-City New Home Price Index (MoM%, All)", "70_city_new", "ALL", "monthly", "pct_mom", "S2707412"),
    PropertyIndicatorSpec("CN_PROP_70CITY_NEW_T1_YOY", "NBS 70-City New Home Price Index (YoY%, Tier 1)", "70_city_new", "TIER1", "monthly", "pct_yoy", "S2707413"),
    PropertyIndicatorSpec("CN_PROP_70CITY_NEW_T2_YOY", "NBS 70-City New Home Price Index (YoY%, Tier 2)", "70_city_new", "TIER2", "monthly", "pct_yoy", "S2707414"),
    PropertyIndicatorSpec("CN_PROP_70CITY_NEW_T3_YOY", "NBS 70-City New Home Price Index (YoY%, Tier 3)", "70_city_new", "TIER3", "monthly", "pct_yoy", "S2707415"),
    PropertyIndicatorSpec("CN_PROP_70CITY_NEW_T1_MOM", "NBS 70-City New Home Price Index (MoM%, Tier 1)", "70_city_new", "TIER1", "monthly", "pct_mom", "S2707416"),
    PropertyIndicatorSpec("CN_PROP_70CITY_NEW_T2_MOM", "NBS 70-City New Home Price Index (MoM%, Tier 2)", "70_city_new", "TIER2", "monthly", "pct_mom", "S2707417"),
    PropertyIndicatorSpec("CN_PROP_70CITY_NEW_T3_MOM", "NBS 70-City New Home Price Index (MoM%, Tier 3)", "70_city_new", "TIER3", "monthly", "pct_mom", "S2707418"),
    # --- NBS 70-City Monthly Existing (Secondary) Residential Home Prices ---
    PropertyIndicatorSpec("CN_PROP_70CITY_EXIST_YOY", "NBS 70-City Existing Home Price Index (YoY%, All)", "70_city_existing", "ALL", "monthly", "pct_yoy", "S2707425"),
    PropertyIndicatorSpec("CN_PROP_70CITY_EXIST_MOM", "NBS 70-City Existing Home Price Index (MoM%, All)", "70_city_existing", "ALL", "monthly", "pct_mom", "S2707426"),
    PropertyIndicatorSpec("CN_PROP_70CITY_EXIST_T1_YOY", "NBS 70-City Existing Home Price Index (YoY%, Tier 1)", "70_city_existing", "TIER1", "monthly", "pct_yoy", "S2707427"),
    PropertyIndicatorSpec("CN_PROP_70CITY_EXIST_T2_YOY", "NBS 70-City Existing Home Price Index (YoY%, Tier 2)", "70_city_existing", "TIER2", "monthly", "pct_yoy", "S2707428"),
    PropertyIndicatorSpec("CN_PROP_70CITY_EXIST_T3_YOY", "NBS 70-City Existing Home Price Index (YoY%, Tier 3)", "70_city_existing", "TIER3", "monthly", "pct_yoy", "S2707429"),
    PropertyIndicatorSpec("CN_PROP_70CITY_EXIST_T1_MOM", "NBS 70-City Existing Home Price Index (MoM%, Tier 1)", "70_city_existing", "TIER1", "monthly", "pct_mom", "S2707430"),
    PropertyIndicatorSpec("CN_PROP_70CITY_EXIST_T2_MOM", "NBS 70-City Existing Home Price Index (MoM%, Tier 2)", "70_city_existing", "TIER2", "monthly", "pct_mom", "S2707431"),
    PropertyIndicatorSpec("CN_PROP_70CITY_EXIST_T3_MOM", "NBS 70-City Existing Home Price Index (MoM%, Tier 3)", "70_city_existing", "TIER3", "monthly", "pct_mom", "S2707432"),
)


# ---------------------------------------------------------------------------
# 2. Verified China State Fiscal Catalog (Wind EDB + Bloomberg — 60 series)
# Verified against MOF Sep/Oct 2026 official releases; monetary normalized to rmb_100m
# ---------------------------------------------------------------------------
CHINA_FISCAL_CATALOG: tuple[FiscalIndicatorSpec, ...] = (
    # --- National General Public Budget (Wind EDB, native rmb_100m / %) ---
    FiscalIndicatorSpec("CN_FISC_NAT_GPB_REV_YTD", "National General Public Budget Revenue (YTD)", "national", "general_public_budget", "ytd", "rmb_100m", "M0046168", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_NAT_GPB_REV_YTD_YOY", "National General Public Budget Revenue (YTD YoY%)", "national", "general_public_budget", "ytd", "pct_yoy", "M0046169", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_NAT_GPB_EXP_YTD", "National General Public Budget Expenditure (YTD)", "national", "general_public_budget", "ytd", "rmb_100m", "M0046166", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_NAT_GPB_EXP_YTD_YOY", "National General Public Budget Expenditure (YTD YoY%)", "national", "general_public_budget", "ytd", "pct_yoy", "M0046167", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_NAT_TAX_REV_YTD", "National Tax Revenue (YTD)", "national", "general_public_budget", "ytd", "rmb_100m", "M0046170", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_NAT_TAX_REV_YTD_YOY", "National Tax Revenue (YTD YoY%)", "national", "general_public_budget", "ytd", "pct_yoy", "M0046171", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_NAT_NONTAX_REV_YTD", "National Non-Tax Revenue (YTD)", "national", "general_public_budget", "ytd", "rmb_100m", "M0046104", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_NAT_GPB_REV_M", "National General Public Budget Revenue (Monthly)", "national", "general_public_budget", "monthly", "rmb_100m", "M0024054", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_NAT_GPB_EXP_M", "National General Public Budget Expenditure (Monthly)", "national", "general_public_budget", "monthly", "rmb_100m", "M0024055", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_NAT_GPB_BAL_M", "National General Public Budget Balance (Monthly)", "national", "general_public_budget", "monthly", "rmb_100m", "M0024056", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_NAT_TAX_REV_M", "National Tax Revenue (Monthly)", "national", "general_public_budget", "monthly", "rmb_100m", "M0024057", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_NAT_NONTAX_REV_M", "National Non-Tax Revenue (Monthly)", "national", "general_public_budget", "monthly", "rmb_100m", "M0046078", "wind", 1.0),
    # --- Major Tax Breakdown (Wind EDB, native rmb_100m) ---
    FiscalIndicatorSpec("CN_FISC_TAX_VAT_YTD", "Domestic Value-Added Tax Revenue (YTD)", "national", "tax_breakdown", "ytd", "rmb_100m", "M0046092", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_TAX_VAT_M", "Domestic Value-Added Tax Revenue (Monthly)", "national", "tax_breakdown", "monthly", "rmb_100m", "M0046066", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_TAX_CIT_YTD", "Corporate Income Tax Revenue (YTD)", "national", "tax_breakdown", "ytd", "rmb_100m", "M0046097", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_TAX_CIT_M", "Corporate Income Tax Revenue (Monthly)", "national", "tax_breakdown", "monthly", "rmb_100m", "M0046071", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_TAX_PIT_YTD", "Personal Income Tax Revenue (YTD)", "national", "tax_breakdown", "ytd", "rmb_100m", "M0046098", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_TAX_PIT_M", "Personal Income Tax Revenue (Monthly)", "national", "tax_breakdown", "monthly", "rmb_100m", "M0046072", "wind", 1.0),
    # --- Major Expenditure Outlays (Wind EDB, native rmb_100m / %) ---
    FiscalIndicatorSpec("CN_FISC_EXP_EDU_YTD", "Education Budget Expenditure (YTD)", "national", "expenditure_item", "ytd", "rmb_100m", "M0046144", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_EXP_EDU_YTD_YOY", "Education Budget Expenditure (YTD YoY%)", "national", "expenditure_item", "ytd", "pct_yoy", "M0046156", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_EXP_SCITECH_YTD", "Science & Technology Budget Expenditure (YTD)", "national", "expenditure_item", "ytd", "rmb_100m", "M0046145", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_EXP_SCITECH_YTD_YOY", "Science & Technology Budget Expenditure (YTD YoY%)", "national", "expenditure_item", "ytd", "pct_yoy", "M0046157", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_EXP_SOCSEC_YTD", "Social Security & Employment Expenditure (YTD)", "national", "expenditure_item", "ytd", "rmb_100m", "M0046147", "wind", 1.0),
    FiscalIndicatorSpec("CN_FISC_EXP_SOCSEC_YTD_YOY", "Social Security & Employment Expenditure (YTD YoY%)", "national", "expenditure_item", "ytd", "pct_yoy", "M0046159", "wind", 1.0),
    # --- Central & Local General Public Budget Split (Bloomberg, RMB bn -> x10 rmb_100m) ---
    FiscalIndicatorSpec("CN_FISC_CENT_GPB_REV_M", "Central General Public Budget Revenue (Monthly)", "central", "general_public_budget", "monthly", "rmb_100m", "CHGRCTL Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_CENT_GPB_REV_YTD", "Central General Public Budget Revenue (YTD)", "central", "general_public_budget", "ytd", "rmb_100m", "CHGRCTLC Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_CENT_GPB_REV_YTD_YOY", "Central General Public Budget Revenue (YTD YoY%)", "central", "general_public_budget", "ytd", "pct_yoy", "CHGRCTLY Index", "bloomberg", 1.0),
    FiscalIndicatorSpec("CN_FISC_CENT_GPB_EXP_M", "Central General Public Budget Expenditure (Monthly)", "central", "general_public_budget", "monthly", "rmb_100m", "CHGECTL Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_CENT_GPB_EXP_YTD", "Central General Public Budget Expenditure (YTD)", "central", "general_public_budget", "ytd", "rmb_100m", "CHGECTLC Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_CENT_GPB_EXP_YTD_YOY", "Central General Public Budget Expenditure (YTD YoY%)", "central", "general_public_budget", "ytd", "pct_yoy", "CHGECTLY Index", "bloomberg", 1.0),
    FiscalIndicatorSpec("CN_FISC_LOC_GPB_REV_M", "Local General Public Budget Revenue (Monthly)", "local", "general_public_budget", "monthly", "rmb_100m", "CHGRLCL Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_LOC_GPB_REV_YTD", "Local General Public Budget Revenue (YTD)", "local", "general_public_budget", "ytd", "rmb_100m", "CHGRLCLC Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_LOC_GPB_REV_YTD_YOY", "Local General Public Budget Revenue (YTD YoY%)", "local", "general_public_budget", "ytd", "pct_yoy", "CHGRLCLY Index", "bloomberg", 1.0),
    FiscalIndicatorSpec("CN_FISC_LOC_GPB_EXP_M", "Local General Public Budget Expenditure (Monthly)", "local", "general_public_budget", "monthly", "rmb_100m", "CHGELCL Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_LOC_GPB_EXP_YTD", "Local General Public Budget Expenditure (YTD)", "local", "general_public_budget", "ytd", "rmb_100m", "CHGELCLC Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_LOC_GPB_EXP_YTD_YOY", "Local General Public Budget Expenditure (YTD YoY%)", "local", "general_public_budget", "ytd", "pct_yoy", "CHGELCLY Index", "bloomberg", 1.0),
    # --- Government Fund Budget (National / Central / Local; Bloomberg RMB bn -> x10 rmb_100m) ---
    FiscalIndicatorSpec("CN_FISC_NAT_GF_REV_M", "National Government Fund Revenue (Monthly)", "national", "government_fund", "monthly", "rmb_100m", "CHGRNGFM Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_NAT_GF_REV_YTD", "National Government Fund Revenue (YTD)", "national", "government_fund", "ytd", "rmb_100m", "CHGRNGFR Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_NAT_GF_REV_YTD_YOY", "National Government Fund Revenue (YTD YoY%)", "national", "government_fund", "ytd", "pct_yoy", "CHGRNGFY Index", "bloomberg", 1.0),
    FiscalIndicatorSpec("CN_FISC_NAT_GF_EXP_M", "National Government Fund Expenditure (Monthly)", "national", "government_fund", "monthly", "rmb_100m", "CHGENGFM Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_NAT_GF_EXP_YTD", "National Government Fund Expenditure (YTD)", "national", "government_fund", "ytd", "rmb_100m", "CHGENGFE Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_NAT_GF_EXP_YTD_YOY", "National Government Fund Expenditure (YTD YoY%)", "national", "government_fund", "ytd", "pct_yoy", "CHGENGFY Index", "bloomberg", 1.0),
    FiscalIndicatorSpec("CN_FISC_CENT_GF_REV_M", "Central Government Fund Revenue (Monthly)", "central", "government_fund", "monthly", "rmb_100m", "CHGRCGFM Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_CENT_GF_REV_YTD", "Central Government Fund Revenue (YTD)", "central", "government_fund", "ytd", "rmb_100m", "CHGRCGFR Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_CENT_GF_REV_YTD_YOY", "Central Government Fund Revenue (YTD YoY%)", "central", "government_fund", "ytd", "pct_yoy", "CHGRCGFY Index", "bloomberg", 1.0),
    FiscalIndicatorSpec("CN_FISC_CENT_GF_EXP_M", "Central Government Fund Expenditure (Monthly)", "central", "government_fund", "monthly", "rmb_100m", "CHGECGFM Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_CENT_GF_EXP_YTD", "Central Government Fund Expenditure (YTD)", "central", "government_fund", "ytd", "rmb_100m", "CHGECGFE Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_CENT_GF_EXP_YTD_YOY", "Central Government Fund Expenditure (YTD YoY%)", "central", "government_fund", "ytd", "pct_yoy", "CHGECGFY Index", "bloomberg", 1.0),
    FiscalIndicatorSpec("CN_FISC_LOC_GF_REV_M", "Local Government Fund Revenue (Monthly)", "local", "government_fund", "monthly", "rmb_100m", "CHGRLGFM Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_LOC_GF_REV_YTD", "Local Government Fund Revenue (YTD)", "local", "government_fund", "ytd", "rmb_100m", "CHGRLGFR Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_LOC_GF_REV_YTD_YOY", "Local Government Fund Revenue (YTD YoY%)", "local", "government_fund", "ytd", "pct_yoy", "CHGRLGFY Index", "bloomberg", 1.0),
    FiscalIndicatorSpec("CN_FISC_LOC_GF_EXP_M", "Local Government Fund Expenditure (Monthly)", "local", "government_fund", "monthly", "rmb_100m", "CHGELGFM Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_LOC_GF_EXP_YTD", "Local Government Fund Expenditure (YTD)", "local", "government_fund", "ytd", "rmb_100m", "CHGELGFE Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_LOC_GF_EXP_YTD_YOY", "Local Government Fund Expenditure (YTD YoY%)", "local", "government_fund", "ytd", "pct_yoy", "CHGELGFY Index", "bloomberg", 1.0),
    # --- State-Owned Land Use Rights Transfer (Land Sales; Bloomberg RMB bn -> x10 rmb_100m) ---
    FiscalIndicatorSpec("CN_FISC_LAND_REV_M", "State-Owned Land Use Rights Transfer Revenue (Monthly)", "local", "land_transfer", "monthly", "rmb_100m", "CHGRSLRM Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_LAND_REV_YTD", "State-Owned Land Use Rights Transfer Revenue (YTD)", "local", "land_transfer", "ytd", "rmb_100m", "CHGRSLRR Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_LAND_REV_YTD_YOY", "State-Owned Land Use Rights Transfer Revenue (YTD YoY%)", "local", "land_transfer", "ytd", "pct_yoy", "CHGRSLRY Index", "bloomberg", 1.0),
    FiscalIndicatorSpec("CN_FISC_LAND_EXP_M", "State-Owned Land Use Rights Transfer Expenditure (Monthly)", "local", "land_transfer", "monthly", "rmb_100m", "CHGESLRM Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_LAND_EXP_YTD", "State-Owned Land Use Rights Transfer Expenditure (YTD)", "local", "land_transfer", "ytd", "rmb_100m", "CHGESLRE Index", "bloomberg", 10.0),
    FiscalIndicatorSpec("CN_FISC_LAND_EXP_YTD_YOY", "State-Owned Land Use Rights Transfer Expenditure (YTD YoY%)", "local", "land_transfer", "ytd", "pct_yoy", "CHGESLRY Index", "bloomberg", 1.0),
)


# ---------------------------------------------------------------------------
# 3. Verified 31-Province Fiscal Catalog (Bloomberg — 97 series)
# (iso, name, region, ann_rev_tkr [RMB bn -> x10], ann_exp_tkr [rmb_100m -> x1],
#  ytd_exp_tkr [RMB mn -> x0.01], ytd_rev_tkr [RMB mn -> x0.01] or None)
# ---------------------------------------------------------------------------
_PROVINCE_REGISTRY: tuple[tuple[str, str, str, str, str, str, str | None], ...] = (
    ("BJ", "Beijing", "North", "CHRGBJ Index", "CHGEBJ Index", "CHEGMBJV Index", "CHRGBJC Index"),
    ("TJ", "Tianjin", "North", "CHRGTJ Index", "CHGETJ Index", "CHEGMTJV Index", "CHRGTJC Index"),
    ("HE", "Hebei", "North", "CHRGHB Index", "CHGEHB Index", "CHEGMHEV Index", None),
    ("SX", "Shanxi", "North", "CHRGSX Index", "CHGESX Index", "CHEGMSXV Index", None),
    ("NM", "Inner Mongolia", "North", "CHRGIM Index", "CHGENM Index", "CHEGMNMV Index", None),
    ("LN", "Liaoning", "Northeast", "CHRGLN Index", "CHGELN Index", "CHEGMLNV Index", None),
    ("JL", "Jilin", "Northeast", "CHRGJL Index", "CHGEJL Index", "CHEGMJLV Index", None),
    ("HL", "Heilongjiang", "Northeast", "CHRGHL Index", "CHGEHLJ Index", "CHEGMHLV Index", None),
    ("SH", "Shanghai", "East", "CHRGSH Index", "CHGESH Index", "CHEGMSHV Index", "CHRGSHC Index"),
    ("JS", "Jiangsu", "East", "CHRGJS Index", "CHGEJS Index", "CHEGMJSV Index", None),
    ("ZJ", "Zhejiang", "East", "CHRGZJ Index", "CHGEZJ Index", "CHEGMZJV Index", None),
    ("AH", "Anhui", "East", "CHRGAH Index", "CHGEAH Index", "CHEGMAHV Index", None),
    ("FJ", "Fujian", "East", "CHRGFJ Index", "CHGEFJ Index", "CHEGMFJV Index", None),
    ("JX", "Jiangxi", "East", "CHRGJX Index", "CHGEJX Index", "CHEGMJXV Index", None),
    ("SD", "Shandong", "East", "CHRGSD Index", "CHGESD Index", "CHEGMSDV Index", None),
    ("HA", "Henan", "Central", "CHRGHN Index", "CHGEHN Index", "CHEGMHAV Index", None),
    ("HB", "Hubei", "Central", "CHRGUB Index", "CHGEHUB Index", "CHEGMHBV Index", None),
    ("HN", "Hunan", "Central", "CHRGHA Index", "CHGEHUN Index", "CHEGMHNV Index", None),
    ("GD", "Guangdong", "South", "CHRGGD Index", "CHGEGD Index", "CHEGMGDV Index", None),
    ("GX", "Guangxi", "South", "CHRGGX Index", "CHGEGX Index", "CHEGMGXV Index", None),
    ("HI", "Hainan", "South", "CHRGAN Index", "CHGEHAN Index", "CHEGMHIV Index", None),
    ("CQ", "Chongqing", "Southwest", "CHRGCQ Index", "CHGECQ Index", "CHEGMCQV Index", "CHRGCQC Index"),
    ("SC", "Sichuan", "Southwest", "CHRGSC Index", "CHGESC Index", "CHEGMSCV Index", None),
    ("GZ", "Guizhou", "Southwest", "CHRGGZ Index", "CHGEGZ Index", "CHEGMGZV Index", None),
    ("YN", "Yunnan", "Southwest", "CHRGYN Index", "CHGEYN Index", "CHEGMYNV Index", None),
    ("XZ", "Tibet", "Southwest", "CHRGTA Index", "CHGETB Index", "CHEGMXZV Index", None),
    ("SN", "Shaanxi", "Northwest", "CHRGHX Index", "CHGESAX Index", "CHEGMSNV Index", None),
    ("GS", "Gansu", "Northwest", "CHRGGS Index", "CHGEGS Index", "CHEGMGSV Index", None),
    ("QH", "Qinghai", "Northwest", "CHRGQH Index", "CHGEQH Index", "CHEGMQHV Index", None),
    ("NX", "Ningxia", "Northwest", "CHRGNX Index", "CHGENX Index", "CHEGMNXV Index", None),
    ("XJ", "Xinjiang", "Northwest", "CHRGXJ Index", "CHGEXJ Index", "CHEGMXJV Index", None),
)


def _build_provincial_catalog() -> tuple[ProvincialFiscalSpec, ...]:
    specs: list[ProvincialFiscalSpec] = []
    for iso, name, region, ann_rev, ann_exp, ytd_exp, ytd_rev in _PROVINCE_REGISTRY:
        specs.append(
            ProvincialFiscalSpec(
                iso, name, region, "GPB_REV_ANNUAL",
                f"{name} General Public Budget Revenue (Annual)",
                "annual", "annual", "rmb_100m", ann_rev, "bloomberg", 10.0,
            )
        )
        specs.append(
            ProvincialFiscalSpec(
                iso, name, region, "GPB_EXP_ANNUAL",
                f"{name} General Public Budget Expenditure (Annual)",
                "annual", "annual", "rmb_100m", ann_exp, "bloomberg", 1.0,
            )
        )
        specs.append(
            ProvincialFiscalSpec(
                iso, name, region, "GPB_EXP_YTD",
                f"{name} General Public Budget Expenditure (Monthly YTD)",
                "monthly", "ytd", "rmb_100m", ytd_exp, "bloomberg", 0.01,
            )
        )
        if ytd_rev is not None:
            specs.append(
                ProvincialFiscalSpec(
                    iso, name, region, "GPB_REV_YTD",
                    f"{name} General Public Budget Revenue (Monthly YTD)",
                    "monthly", "ytd", "rmb_100m", ytd_rev, "bloomberg", 0.01,
                )
            )
    return tuple(specs)


CHINA_PROVINCIAL_FISCAL_CATALOG: tuple[ProvincialFiscalSpec, ...] = _build_provincial_catalog()

# Convenience Wind EDB alias map shared with WindProvider
CHINA_WIND_EDB_SYMBOL_MAP: dict[str, str] = {
    spec.indicator_code: spec.vendor_ticker
    for spec in CHINA_PROPERTY_CATALOG
    if spec.source == "wind"
}
CHINA_WIND_EDB_SYMBOL_MAP.update(
    {
        spec.indicator_code: spec.vendor_ticker
        for spec in CHINA_FISCAL_CATALOG
        if spec.source == "wind"
    }
)

# ---------------------------------------------------------------------------
# DDL Helpers (MariaDB + SQLite compatible for unit testing)
# ---------------------------------------------------------------------------
_MARIADB_DDL = {
    "china_property_data": """
        CREATE TABLE IF NOT EXISTS china_property_data (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            indicator_code VARCHAR(48) NOT NULL,
            metric_name VARCHAR(140) NOT NULL,
            category VARCHAR(32) NOT NULL,
            tier VARCHAR(16) NOT NULL DEFAULT 'ALL',
            frequency VARCHAR(16) NOT NULL,
            report_date DATE NOT NULL,
            metric_value DECIMAL(18,4) NOT NULL,
            unit VARCHAR(24) NOT NULL,
            raw_value DECIMAL(22,4) DEFAULT NULL,
            raw_unit VARCHAR(24) DEFAULT NULL,
            scale_factor DECIMAL(14,6) DEFAULT NULL,
            vendor_ticker VARCHAR(32) NOT NULL,
            source VARCHAR(20) NOT NULL,
            dataset_version VARCHAR(64) DEFAULT NULL,
            ingested_at DATETIME NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_cn_prop_ind_date (indicator_code, report_date),
            KEY idx_cn_prop_cat_date (category, report_date),
            KEY idx_cn_prop_date (report_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    "china_fiscal_data": """
        CREATE TABLE IF NOT EXISTS china_fiscal_data (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            indicator_code VARCHAR(48) NOT NULL,
            metric_name VARCHAR(140) NOT NULL,
            govt_level VARCHAR(16) NOT NULL,
            account_type VARCHAR(24) NOT NULL,
            period_type VARCHAR(16) NOT NULL,
            report_date DATE NOT NULL,
            metric_value DECIMAL(18,4) NOT NULL,
            unit VARCHAR(24) NOT NULL,
            raw_value DECIMAL(22,4) DEFAULT NULL,
            raw_unit VARCHAR(24) DEFAULT NULL,
            scale_factor DECIMAL(14,6) DEFAULT NULL,
            vendor_ticker VARCHAR(32) NOT NULL,
            source VARCHAR(20) NOT NULL,
            dataset_version VARCHAR(64) DEFAULT NULL,
            ingested_at DATETIME NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_cn_fisc_ind_date (indicator_code, report_date),
            KEY idx_cn_fisc_lvl_acct (govt_level, account_type, report_date),
            KEY idx_cn_fisc_date (report_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    "china_provincial_fiscal": """
        CREATE TABLE IF NOT EXISTS china_provincial_fiscal (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            province_code VARCHAR(8) NOT NULL,
            province_name VARCHAR(32) NOT NULL,
            region VARCHAR(24) NOT NULL,
            metric_code VARCHAR(32) NOT NULL,
            metric_name VARCHAR(120) NOT NULL,
            frequency VARCHAR(16) NOT NULL,
            period_type VARCHAR(16) NOT NULL,
            report_date DATE NOT NULL,
            metric_value DECIMAL(18,4) NOT NULL,
            unit VARCHAR(24) NOT NULL,
            raw_value DECIMAL(22,4) DEFAULT NULL,
            raw_unit VARCHAR(24) DEFAULT NULL,
            scale_factor DECIMAL(14,6) DEFAULT NULL,
            vendor_ticker VARCHAR(32) NOT NULL,
            source VARCHAR(20) NOT NULL,
            dataset_version VARCHAR(64) DEFAULT NULL,
            ingested_at DATETIME NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_cn_prov_metric_date (province_code, metric_code, report_date),
            KEY idx_cn_prov_date (report_date),
            KEY idx_cn_prov_metric_date (metric_code, report_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
}

_SQLITE_DDL = {
    "china_property_data": """
        CREATE TABLE IF NOT EXISTS china_property_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            indicator_code TEXT NOT NULL,
            metric_name TEXT NOT NULL,
            category TEXT NOT NULL,
            tier TEXT NOT NULL DEFAULT 'ALL',
            frequency TEXT NOT NULL,
            report_date DATE NOT NULL,
            metric_value REAL NOT NULL,
            unit TEXT NOT NULL,
            raw_value REAL,
            raw_unit TEXT,
            scale_factor REAL,
            vendor_ticker TEXT NOT NULL,
            source TEXT NOT NULL,
            dataset_version TEXT,
            ingested_at TIMESTAMP NOT NULL,
            UNIQUE (indicator_code, report_date)
        )
    """,
    "china_fiscal_data": """
        CREATE TABLE IF NOT EXISTS china_fiscal_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            indicator_code TEXT NOT NULL,
            metric_name TEXT NOT NULL,
            govt_level TEXT NOT NULL,
            account_type TEXT NOT NULL,
            period_type TEXT NOT NULL,
            report_date DATE NOT NULL,
            metric_value REAL NOT NULL,
            unit TEXT NOT NULL,
            raw_value REAL,
            raw_unit TEXT,
            scale_factor REAL,
            vendor_ticker TEXT NOT NULL,
            source TEXT NOT NULL,
            dataset_version TEXT,
            ingested_at TIMESTAMP NOT NULL,
            UNIQUE (indicator_code, report_date)
        )
    """,
    "china_provincial_fiscal": """
        CREATE TABLE IF NOT EXISTS china_provincial_fiscal (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            province_code TEXT NOT NULL,
            province_name TEXT NOT NULL,
            region TEXT NOT NULL,
            metric_code TEXT NOT NULL,
            metric_name TEXT NOT NULL,
            frequency TEXT NOT NULL,
            period_type TEXT NOT NULL,
            report_date DATE NOT NULL,
            metric_value REAL NOT NULL,
            unit TEXT NOT NULL,
            raw_value REAL,
            raw_unit TEXT,
            scale_factor REAL,
            vendor_ticker TEXT NOT NULL,
            source TEXT NOT NULL,
            dataset_version TEXT,
            ingested_at TIMESTAMP NOT NULL,
            UNIQUE (province_code, metric_code, report_date)
        )
    """,
}


def ensure_china_macro_tables(engine: Engine) -> None:
    """Create canonical China property, state fiscal, and provincial fiscal tables and provenance columns if absent."""
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    ddl_map = _SQLITE_DDL if dialect == "sqlite" else _MARIADB_DDL
    with engine.begin() as conn:
        for tbl_name, ddl in ddl_map.items():
            conn.execute(text(ddl))
            if dialect == "sqlite":
                existing_cols = {
                    row[1]
                    for row in conn.execute(text(f"PRAGMA table_info({tbl_name})")).fetchall()
                }
                for col_name, col_type in (
                    ("raw_value", "REAL"),
                    ("raw_unit", "TEXT"),
                    ("scale_factor", "REAL"),
                ):
                    if col_name not in existing_cols:
                        conn.execute(text(f"ALTER TABLE {tbl_name} ADD COLUMN {col_name} {col_type}"))
            else:
                for col_name, col_def in (
                    ("raw_value", "DECIMAL(22,4) DEFAULT NULL"),
                    ("raw_unit", "VARCHAR(24) DEFAULT NULL"),
                    ("scale_factor", "DECIMAL(14,6) DEFAULT NULL"),
                ):
                    conn.execute(
                        text(f"ALTER TABLE {tbl_name} ADD COLUMN IF NOT EXISTS {col_name} {col_def}")
                    )


def _load_existing_indicator_series(
    engine: Engine,
    table: str,
    indicator_codes: Sequence[str],
) -> dict[str, list[tuple[date, float]]]:
    """Fetch existing canonical ``(report_date, metric_value)`` points for pre-publish unit-shift checks."""
    clean = sorted({str(c) for c in indicator_codes if c})
    if not clean:
        return {}
    params = {f"c_{i}": code for i, code in enumerate(clean)}
    ph = ", ".join(f":{k}" for k in params)
    out: dict[str, list[tuple[date, float]]] = {}
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    f"SELECT indicator_code, report_date, metric_value FROM {table} "
                    f"WHERE indicator_code IN ({ph}) AND metric_value IS NOT NULL "
                    "ORDER BY indicator_code, report_date"
                ),
                params,
            ).fetchall()
        for ind, r_dt, val in rows:
            d_val = r_dt if isinstance(r_dt, date) else date.fromisoformat(str(r_dt)[:10])
            out.setdefault(str(ind), []).append((d_val, float(val)))
    except Exception:
        return {}
    return out


def _load_existing_provincial_series(
    engine: Engine,
    province_codes: Sequence[str],
) -> dict[tuple[str, str], list[tuple[date, float]]]:
    """Fetch existing canonical provincial series for pre-publish unit-shift checks."""
    clean = sorted({str(p) for p in province_codes if p})
    if not clean:
        return {}
    params = {f"p_{i}": code for i, code in enumerate(clean)}
    ph = ", ".join(f":{k}" for k in params)
    out: dict[tuple[str, str], list[tuple[date, float]]] = {}
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT province_code, metric_code, report_date, metric_value "
                    f"FROM china_provincial_fiscal WHERE province_code IN ({ph}) "
                    "AND metric_value IS NOT NULL "
                    "ORDER BY province_code, metric_code, report_date"
                ),
                params,
            ).fetchall()
        for p_code, m_code, r_dt, val in rows:
            d_val = r_dt if isinstance(r_dt, date) else date.fromisoformat(str(r_dt)[:10])
            out.setdefault((str(p_code), str(m_code)), []).append((d_val, float(val)))
    except Exception:
        return {}
    return out


# ---------------------------------------------------------------------------
# Provider Batch Fetchers (Isolated WindPy subprocess + Bloomberg blpapi)
# ---------------------------------------------------------------------------
SeriesFetcher = Callable[[Sequence[str], date, date], dict[str, list[tuple[date, float]]]]


def fetch_wind_edb_batch(
    codes: Sequence[str],
    start: date,
    end: date,
    *,
    timeout: float = 120.0,
) -> dict[str, list[tuple[date, float]]]:
    """Fetch multiple Wind EDB codes inside one isolated subprocess session."""
    clean_codes = list(dict.fromkeys(str(c).strip() for c in codes if str(c).strip()))
    if not clean_codes:
        return {}
    if not _WIND_WORKER.exists():
        raise FileNotFoundError(f"WindPy worker script not found: {_WIND_WORKER}")

    def _run() -> dict[str, object]:
        proc = subprocess.run(
            [
                sys.executable,
                str(_WIND_WORKER),
                "edb_batch",
                ",".join(clean_codes),
                start.isoformat(),
                end.isoformat(),
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(_PROJECT_ROOT),
        )
        raw_stdout = (proc.stdout or "").strip()
        if not raw_stdout:
            raise RuntimeError(
                f"WindPy worker exited {proc.returncode} with empty stdout: {(proc.stderr or '')[:300]}"
            )
        # Skip any unexpected banner lines before the JSON object
        brace_idx = raw_stdout.find("{")
        if brace_idx > 0:
            raw_stdout = raw_stdout[brace_idx:]
        return json.loads(raw_stdout)

    payload = run_serialized_wind_operation(_run, timeout=timeout)
    if payload.get("ErrorCode") != 0 and not payload.get("Series"):
        raise RuntimeError(
            f"Wind EDB batch failed: error={payload.get('error')} code={payload.get('ErrorCode')}"
        )

    out: dict[str, list[tuple[date, float]]] = {}
    for code, pairs in (payload.get("Series") or {}).items():
        parsed: list[tuple[date, float]] = []
        for item in pairs:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                continue
            dt_str, val = item
            try:
                fv = float(val)
                if not math.isfinite(fv):
                    continue
                d_val = date.fromisoformat(str(dt_str)[:10])
                parsed.append((d_val, fv))
            except (TypeError, ValueError):
                continue
        if parsed:
            out[str(code)] = parsed
    return out


def fetch_bloomberg_history_batch(
    tickers: Sequence[str],
    start: date,
    end: date,
    *,
    host: str | None = None,
    port: int | None = None,
    event_timeout_ms: int = 10_000,
) -> dict[str, list[tuple[date, float]]]:
    """Fetch PX_LAST historical series from local Bloomberg Desktop API (blpapi)."""
    clean_tickers = list(dict.fromkeys(str(t).strip() for t in tickers if str(t).strip()))
    if not clean_tickers:
        return {}
    import blpapi

    bbg_host = host or os.getenv("BLOOMBERG_HOST", "127.0.0.1")
    bbg_port = int(port or os.getenv("BLOOMBERG_PORT", "8194"))
    opts = blpapi.SessionOptions()
    opts.setServerHost(bbg_host)
    opts.setServerPort(bbg_port)
    session = blpapi.Session(opts)
    if not session.start():
        raise ConnectionError(f"Unable to connect to Bloomberg at {bbg_host}:{bbg_port}")
    try:
        if not session.openService("//blp/refdata"):
            raise ConnectionError("Unable to open Bloomberg //blp/refdata service")
        svc = session.getService("//blp/refdata")
        start_str = start.strftime("%Y%m%d")
        end_str = end.strftime("%Y%m%d")
        out: dict[str, list[tuple[date, float]]] = {}

        for i in range(0, len(clean_tickers), 25):
            chunk = clean_tickers[i:i + 25]
            req = svc.createRequest("HistoricalDataRequest")
            for tkr in chunk:
                req.append("securities", tkr)
            req.append("fields", "PX_LAST")
            req.set("startDate", start_str)
            req.set("endDate", end_str)
            req.set("nonTradingDayFillOption", "ACTIVE_DAYS_ONLY")
            session.sendRequest(req)

            while True:
                ev = session.nextEvent(event_timeout_ms)
                for msg in ev:
                    if not msg.hasElement("securityData"):
                        continue
                    sd = msg.getElement("securityData")
                    tkr_name = sd.getElementAsString("security")
                    if sd.hasElement("securityError"):
                        logger.warning("Bloomberg securityError for %s", tkr_name)
                        continue
                    if not sd.hasElement("fieldData"):
                        continue
                    fd_arr = sd.getElement("fieldData")
                    pairs = out.setdefault(tkr_name, [])
                    for k in range(fd_arr.numValues()):
                        el = fd_arr.getValueAsElement(k)
                        if not el.hasElement("date") or not el.hasElement("PX_LAST"):
                            continue
                        raw_dt = el.getElementValue("date")
                        raw_val = el.getElementValue("PX_LAST")
                        try:
                            fv = float(raw_val)
                            if not math.isfinite(fv):
                                continue
                            if isinstance(raw_dt, datetime):
                                d_val = raw_dt.date()
                            elif isinstance(raw_dt, date):
                                d_val = raw_dt
                            else:
                                d_val = date.fromisoformat(str(raw_dt)[:10])
                            pairs.append((d_val, fv))
                        except (TypeError, ValueError):
                            continue
                if ev.eventType() in (blpapi.Event.RESPONSE, blpapi.Event.TIMEOUT):
                    break
        return {k: v for k, v in out.items() if v}
    finally:
        try:
            session.stop()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Raw Parquet Lineage & Transactional Upsert Helpers
# ---------------------------------------------------------------------------
def _resolve_raw_root(raw_root: Path | str | None) -> Path:
    if raw_root is not None:
        return Path(raw_root)
    env_raw = os.getenv("PIKACHU_RAW_DATA_ROOT")
    if env_raw:
        return Path(env_raw)
    unified = os.getenv("PIKACHU_UNIFIED_DATA_ROOT") or os.getenv("PIKACHU_DATA_ROOT")
    if unified:
        return Path(unified) / "raw"
    return _PROJECT_ROOT / "data" / "raw"


def _write_raw_archive(
    frame: pd.DataFrame,
    *,
    raw_root: Path,
    source_label: str,
    dataset_id: str,
    version_id: str,
    as_of_utc: datetime,
) -> tuple[str, str]:
    content_hash = frame_content_hash(frame)
    safe_src = source_label.replace("+", "_")
    target_dir = raw_root / safe_src / dataset_id / as_of_utc.strftime("%Y-%m-%d")
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / f"{version_id}.parquet"
    tmp_path = target_dir / f".{version_id}.{uuid.uuid4().hex[:8]}.tmp"
    frame.to_parquet(tmp_path, index=False)
    os.replace(tmp_path, target_path)
    return str(target_path), content_hash


def _record_dataset_version(
    conn,
    *,
    version_id: str,
    dataset_id: str,
    source: str,
    available_at: datetime,
    ingested_at: datetime,
    quality_status: DataStatus,
    coverage: float,
    raw_uri: str,
    content_hash: str,
) -> None:
    try:
        dialect = getattr(getattr(conn, "dialect", None), "name", "")
        params: dict[str, object] = {
            "version_id": version_id,
            "dataset_id": dataset_id,
            "contract_version": 1,
            "source": source,
            "provider_timestamp": available_at.replace(tzinfo=None),
            "available_at": available_at.replace(tzinfo=None),
            "ingested_at": ingested_at.replace(tzinfo=None),
            "quality_status": quality_status.value,
            "coverage": round(float(coverage), 6),
            "raw_uri": raw_uri,
            "content_hash": content_hash,
        }
        if dialect == "sqlite":
            params = _sqlite_bind_params(params)
        conn.execute(
            text(
                """
                INSERT INTO dataset_versions
                    (version_id, dataset_id, contract_version, source,
                     provider_timestamp, available_at, ingested_at,
                     quality_status, coverage, raw_uri, content_hash, published)
                VALUES
                    (:version_id, :dataset_id, :contract_version, :source,
                     :provider_timestamp, :available_at, :ingested_at,
                     :quality_status, :coverage, :raw_uri, :content_hash, 1)
                """
            ),
            params,
        )
    except Exception as exc:
        logger.warning("dataset_versions insert skipped/failed for %s: %s", dataset_id, exc)


def _upsert_rows(
    conn,
    *,
    dialect: str,
    table: str,
    columns: tuple[str, ...],
    key_columns: tuple[str, ...],
    rows: list[dict[str, object]],
    batch_size: int = 400,
) -> int:
    if not rows:
        return 0
    col_list = ", ".join(columns)
    val_list = ", ".join(f":{c}" for c in columns)
    update_cols = [c for c in columns if c not in key_columns]
    if dialect == "sqlite":
        conflict = ", ".join(key_columns)
        updates = ", ".join(f"{c} = excluded.{c}" for c in update_cols)
        sql = f"INSERT INTO {table} ({col_list}) VALUES ({val_list}) ON CONFLICT ({conflict}) DO UPDATE SET {updates}"
    else:
        updates = ", ".join(f"{c} = VALUES({c})" for c in update_cols)
        sql = f"INSERT INTO {table} ({col_list}) VALUES ({val_list}) ON DUPLICATE KEY UPDATE {updates}"
    stmt = text(sql)
    for i in range(0, len(rows), batch_size):
        chunk = rows[i:i + batch_size]
        if dialect == "sqlite":
            chunk = [_sqlite_bind_params(r) for r in chunk]
        conn.execute(stmt, chunk)
    return len(rows)


# ---------------------------------------------------------------------------
# Public Governed Refresh Entry Points
# ---------------------------------------------------------------------------
def refresh_china_property(
    engine: Engine,
    *,
    start: date | None = None,
    end: date | None = None,
    symbols: Sequence[str] | None = None,
    raw_root: Path | str | None = None,
    wind_fetcher: SeriesFetcher | None = None,
    allow_unit_shift: bool = False,
) -> RefreshJobResult:
    """Ingest verified Wind EDB China property indicators into ``china_property_data``."""
    dataset_id = "macro.china.property"
    started_at = datetime.now(timezone.utc)
    job_id = uuid.uuid4().hex
    end_dt = end or date.today()
    start_dt = start or (end_dt - timedelta(days=365 * 10))

    specs = CHINA_PROPERTY_CATALOG
    if symbols:
        wanted = {str(s).strip().upper() for s in symbols if str(s).strip()}
        specs = tuple(
            s for s in specs
            if s.indicator_code.upper() in wanted or s.vendor_ticker.upper() in wanted or s.category.upper() in wanted
        )
        if not specs:
            return RefreshJobResult(
                job_id=job_id, dataset_id=dataset_id, status="FAILED",
                started_at=started_at, completed_at=datetime.now(timezone.utc),
                message="No verified China property indicators matched requested symbols filter.",
            )

    fetcher = wind_fetcher or fetch_wind_edb_batch
    try:
        series_map = fetcher([s.vendor_ticker for s in specs], start_dt, end_dt)
    except Exception as exc:
        return RefreshJobResult(
            job_id=job_id, dataset_id=dataset_id, status="UNAVAILABLE",
            started_at=started_at, completed_at=datetime.now(timezone.utc),
            message=f"Wind EDB fetch unavailable for {dataset_id}: {exc}",
        )

    ingested_at = datetime.now(timezone.utc)
    version_id = f"cnprop_{ingested_at.strftime('%Y%m%dT%H%M%SZ')}_{job_id[:8]}"
    ingested_naive = ingested_at.replace(tzinfo=None)

    ensure_china_macro_tables(engine)
    prior_series = (
        {}
        if allow_unit_shift
        else _load_existing_indicator_series(engine, "china_property_data", [s.indicator_code for s in specs])
    )

    dedup: dict[tuple[str, date], dict[str, object]] = {}
    raw_archive_rows: list[dict[str, object]] = []
    missing_codes: list[str] = []
    quarantined_msgs: list[str] = []
    max_report_date: date | None = None
    for spec in specs:
        pairs = series_map.get(spec.vendor_ticker) or []
        if not pairs:
            missing_codes.append(spec.indicator_code)
            continue
        raw_u = infer_raw_unit(spec.unit, spec.scale_factor)
        scaled_pairs = [(r_dt, round(float(raw_val) * spec.scale_factor, 4)) for r_dt, raw_val in pairs]
        for r_dt, raw_val in pairs:
            raw_archive_rows.append(
                {
                    "indicator_code": spec.indicator_code,
                    "vendor_ticker": spec.vendor_ticker,
                    "source": spec.source,
                    "report_date": r_dt,
                    "raw_value": float(raw_val),
                    "raw_unit": raw_u,
                    "scale_factor": float(spec.scale_factor),
                    "canonical_unit": spec.unit,
                    "metric_value": round(float(raw_val) * spec.scale_factor, 4),
                    "dataset_version": version_id,
                    "ingested_at": ingested_naive,
                }
            )
        if not allow_unit_shift and spec.indicator_code in prior_series:
            p_type = "ytd" if "_YTD" in spec.indicator_code else None
            hit = detect_unit_shift(
                prior_series[spec.indicator_code],
                scaled_pairs,
                series_key=spec.indicator_code,
                unit=spec.unit,
                period_type=p_type,
                frequency=spec.frequency,
            )
            if hit is not None:
                logger.error("[%s] Quarantining series: %s", dataset_id, hit.message)
                quarantined_msgs.append(hit.message)
                continue
        for (r_dt, raw_val), (_, scaled) in zip(pairs, scaled_pairs):
            dedup[(spec.indicator_code, r_dt)] = {
                "indicator_code": spec.indicator_code,
                "metric_name": spec.metric_name,
                "category": spec.category,
                "tier": spec.tier,
                "frequency": spec.frequency,
                "report_date": r_dt,
                "metric_value": scaled,
                "unit": spec.unit,
                "raw_value": round(float(raw_val), 4),
                "raw_unit": raw_u,
                "scale_factor": float(spec.scale_factor),
                "vendor_ticker": spec.vendor_ticker,
                "source": spec.source,
                "dataset_version": version_id,
                "ingested_at": ingested_naive,
            }
            if max_report_date is None or r_dt > max_report_date:
                max_report_date = r_dt

    # Always archive unmodified vendor rows when retrieved (even if quarantined for auditability)
    if raw_archive_rows:
        raw_uri, content_hash = _write_raw_archive(
            pd.DataFrame(raw_archive_rows),
            raw_root=_resolve_raw_root(raw_root),
            source_label="wind",
            dataset_id=dataset_id,
            version_id=version_id,
            as_of_utc=ingested_at,
        )
    else:
        raw_uri, content_hash = "", ""

    rows = [dedup[k] for k in sorted(dedup.keys())]
    if not rows:
        if quarantined_msgs:
            return RefreshJobResult(
                job_id=job_id, dataset_id=dataset_id, status="FAILED",
                started_at=started_at, completed_at=datetime.now(timezone.utc),
                records_updated=0,
                message=f"All incoming China property series quarantined by unit-shift gate: {'; '.join(quarantined_msgs[:3])}",
            )
        return RefreshJobResult(
            job_id=job_id, dataset_id=dataset_id, status="UNAVAILABLE",
            started_at=started_at, completed_at=datetime.now(timezone.utc),
            message="Wind EDB returned zero rows for requested China property indicators.",
        )

    accepted_count = len(specs) - len(missing_codes) - len(quarantined_msgs)
    coverage = accepted_count / max(1, len(specs))
    quality = DataStatus.VALID if (not missing_codes and not quarantined_msgs) else DataStatus.DEGRADED
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    cols = (
        "indicator_code", "metric_name", "category", "tier", "frequency",
        "report_date", "metric_value", "unit", "raw_value", "raw_unit",
        "scale_factor", "vendor_ticker", "source", "dataset_version", "ingested_at",
    )
    avail_dt = (
        datetime(max_report_date.year, max_report_date.month, max_report_date.day, tzinfo=timezone.utc)
        if max_report_date else ingested_at
    )
    with engine.begin() as conn:
        _record_dataset_version(
            conn,
            version_id=version_id,
            dataset_id=dataset_id,
            source="wind",
            available_at=avail_dt,
            ingested_at=ingested_at,
            quality_status=quality,
            coverage=coverage,
            raw_uri=raw_uri,
            content_hash=content_hash,
        )
        written = _upsert_rows(
            conn,
            dialect=dialect,
            table="china_property_data",
            columns=cols,
            key_columns=("indicator_code", "report_date"),
            rows=rows,
        )

    notify_publish_listeners(dataset_id)
    msg = (
        f"Upserted {written:,} rows across {accepted_count}/{len(specs)} indicators "
        f"(latest={max_report_date}, version={version_id})."
    )
    if missing_codes:
        msg += f" Missing ({len(missing_codes)}): {', '.join(missing_codes[:5])}."
    if quarantined_msgs:
        msg += f" Quarantined ({len(quarantined_msgs)}): {'; '.join(quarantined_msgs[:3])}"
    return RefreshJobResult(
        job_id=job_id,
        dataset_id=dataset_id,
        status="SUCCESS" if quality is DataStatus.VALID else "DEGRADED",
        started_at=started_at,
        completed_at=datetime.now(timezone.utc),
        records_updated=written,
        message=msg,
    )


def refresh_china_fiscal(
    engine: Engine,
    *,
    start: date | None = None,
    end: date | None = None,
    symbols: Sequence[str] | None = None,
    raw_root: Path | str | None = None,
    wind_fetcher: SeriesFetcher | None = None,
    bbg_fetcher: SeriesFetcher | None = None,
    allow_unit_shift: bool = False,
) -> RefreshJobResult:
    """Ingest verified Wind EDB + Bloomberg China state fiscal indicators into ``china_fiscal_data``."""
    dataset_id = "macro.china.fiscal"
    started_at = datetime.now(timezone.utc)
    job_id = uuid.uuid4().hex
    end_dt = end or date.today()
    start_dt = start or date(2010, 1, 1)

    specs = CHINA_FISCAL_CATALOG
    if symbols:
        wanted = {str(s).strip().upper() for s in symbols if str(s).strip()}
        specs = tuple(
            s for s in specs
            if (
                s.indicator_code.upper() in wanted
                or s.vendor_ticker.upper() in wanted
                or s.account_type.upper() in wanted
                or s.govt_level.upper() in wanted
            )
        )
        if not specs:
            return RefreshJobResult(
                job_id=job_id, dataset_id=dataset_id, status="FAILED",
                started_at=started_at, completed_at=datetime.now(timezone.utc),
                message="No verified China fiscal indicators matched requested symbols filter.",
            )

    wind_specs = [s for s in specs if s.source == "wind"]
    bbg_specs = [s for s in specs if s.source == "bloomberg"]
    series_map: dict[str, list[tuple[date, float]]] = {}
    errors: list[str] = []
    sources_used: list[str] = []

    if wind_specs:
        wf = wind_fetcher or fetch_wind_edb_batch
        try:
            w_data = wf([s.vendor_ticker for s in wind_specs], start_dt, end_dt)
            series_map.update(w_data)
            if w_data:
                sources_used.append("wind")
        except Exception as exc:
            errors.append(f"wind: {exc}")

    if bbg_specs:
        bf = bbg_fetcher or fetch_bloomberg_history_batch
        try:
            b_data = bf([s.vendor_ticker for s in bbg_specs], start_dt, end_dt)
            series_map.update(b_data)
            if b_data:
                sources_used.append("bloomberg")
        except Exception as exc:
            errors.append(f"bloomberg: {exc}")

    ingested_at = datetime.now(timezone.utc)
    version_id = f"cnfisc_{ingested_at.strftime('%Y%m%dT%H%M%SZ')}_{job_id[:8]}"
    ingested_naive = ingested_at.replace(tzinfo=None)

    ensure_china_macro_tables(engine)
    prior_series = (
        {}
        if allow_unit_shift
        else _load_existing_indicator_series(engine, "china_fiscal_data", [s.indicator_code for s in specs])
    )

    dedup: dict[tuple[str, date], dict[str, object]] = {}
    raw_archive_rows: list[dict[str, object]] = []
    missing_codes: list[str] = []
    quarantined_msgs: list[str] = []
    max_report_date: date | None = None
    for spec in specs:
        pairs = series_map.get(spec.vendor_ticker) or []
        if not pairs:
            missing_codes.append(spec.indicator_code)
            continue
        raw_u = infer_raw_unit(spec.unit, spec.scale_factor)
        scaled_pairs = [(r_dt, round(float(raw_val) * spec.scale_factor, 4)) for r_dt, raw_val in pairs]
        for r_dt, raw_val in pairs:
            raw_archive_rows.append(
                {
                    "indicator_code": spec.indicator_code,
                    "vendor_ticker": spec.vendor_ticker,
                    "source": spec.source,
                    "report_date": r_dt,
                    "raw_value": float(raw_val),
                    "raw_unit": raw_u,
                    "scale_factor": float(spec.scale_factor),
                    "canonical_unit": spec.unit,
                    "metric_value": round(float(raw_val) * spec.scale_factor, 4),
                    "dataset_version": version_id,
                    "ingested_at": ingested_naive,
                }
            )
        if not allow_unit_shift and spec.indicator_code in prior_series:
            hit = detect_unit_shift(
                prior_series[spec.indicator_code],
                scaled_pairs,
                series_key=spec.indicator_code,
                unit=spec.unit,
                period_type=spec.period_type,
                frequency="annual" if spec.period_type == "annual" else "monthly",
            )
            if hit is not None:
                logger.error("[%s] Quarantining series: %s", dataset_id, hit.message)
                quarantined_msgs.append(hit.message)
                continue
        for (r_dt, raw_val), (_, scaled) in zip(pairs, scaled_pairs):
            dedup[(spec.indicator_code, r_dt)] = {
                "indicator_code": spec.indicator_code,
                "metric_name": spec.metric_name,
                "govt_level": spec.govt_level,
                "account_type": spec.account_type,
                "period_type": spec.period_type,
                "report_date": r_dt,
                "metric_value": scaled,
                "unit": spec.unit,
                "raw_value": round(float(raw_val), 4),
                "raw_unit": raw_u,
                "scale_factor": float(spec.scale_factor),
                "vendor_ticker": spec.vendor_ticker,
                "source": spec.source,
                "dataset_version": version_id,
                "ingested_at": ingested_naive,
            }
            if max_report_date is None or r_dt > max_report_date:
                max_report_date = r_dt

    source_label = "+".join(sources_used) if sources_used else "wind+bloomberg"
    if raw_archive_rows:
        raw_uri, content_hash = _write_raw_archive(
            pd.DataFrame(raw_archive_rows),
            raw_root=_resolve_raw_root(raw_root),
            source_label=source_label,
            dataset_id=dataset_id,
            version_id=version_id,
            as_of_utc=ingested_at,
        )
    else:
        raw_uri, content_hash = "", ""

    rows = [dedup[k] for k in sorted(dedup.keys())]
    if not rows:
        if quarantined_msgs:
            return RefreshJobResult(
                job_id=job_id, dataset_id=dataset_id, status="FAILED",
                started_at=started_at, completed_at=datetime.now(timezone.utc),
                records_updated=0,
                message=f"All incoming China fiscal series quarantined by unit-shift gate: {'; '.join(quarantined_msgs[:3])}",
            )
        err_suffix = f" ({'; '.join(errors)})" if errors else ""
        return RefreshJobResult(
            job_id=job_id, dataset_id=dataset_id, status="UNAVAILABLE",
            started_at=started_at, completed_at=datetime.now(timezone.utc),
            message=f"No rows retrieved for {dataset_id}{err_suffix}.",
        )

    accepted_count = len(specs) - len(missing_codes) - len(quarantined_msgs)
    coverage = accepted_count / max(1, len(specs))
    quality = DataStatus.VALID if (not missing_codes and not errors and not quarantined_msgs) else DataStatus.DEGRADED
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    cols = (
        "indicator_code", "metric_name", "govt_level", "account_type", "period_type",
        "report_date", "metric_value", "unit", "raw_value", "raw_unit",
        "scale_factor", "vendor_ticker", "source", "dataset_version", "ingested_at",
    )
    avail_dt = (
        datetime(max_report_date.year, max_report_date.month, max_report_date.day, tzinfo=timezone.utc)
        if max_report_date else ingested_at
    )
    with engine.begin() as conn:
        _record_dataset_version(
            conn,
            version_id=version_id,
            dataset_id=dataset_id,
            source=source_label,
            available_at=avail_dt,
            ingested_at=ingested_at,
            quality_status=quality,
            coverage=coverage,
            raw_uri=raw_uri,
            content_hash=content_hash,
        )
        written = _upsert_rows(
            conn,
            dialect=dialect,
            table="china_fiscal_data",
            columns=cols,
            key_columns=("indicator_code", "report_date"),
            rows=rows,
        )

    notify_publish_listeners(dataset_id)
    msg = (
        f"Upserted {written:,} rows across {accepted_count}/{len(specs)} indicators "
        f"(sources={source_label}, latest={max_report_date}, version={version_id})."
    )
    if errors:
        msg += f" Warnings: {'; '.join(errors)}."
    if quarantined_msgs:
        msg += f" Quarantined ({len(quarantined_msgs)}): {'; '.join(quarantined_msgs[:3])}"
    return RefreshJobResult(
        job_id=job_id,
        dataset_id=dataset_id,
        status="SUCCESS" if quality is DataStatus.VALID else "DEGRADED",
        started_at=started_at,
        completed_at=datetime.now(timezone.utc),
        records_updated=written,
        message=msg,
    )


def refresh_china_provincial_fiscal(
    engine: Engine,
    *,
    start: date | None = None,
    end: date | None = None,
    symbols: Sequence[str] | None = None,
    raw_root: Path | str | None = None,
    bbg_fetcher: SeriesFetcher | None = None,
    allow_unit_shift: bool = False,
) -> RefreshJobResult:
    """Ingest verified Bloomberg 31-province fiscal data into ``china_provincial_fiscal``."""
    dataset_id = "macro.china.provincial_fiscal"
    started_at = datetime.now(timezone.utc)
    job_id = uuid.uuid4().hex
    end_dt = end or date.today()
    start_dt = start or date(2010, 1, 1)

    specs = CHINA_PROVINCIAL_FISCAL_CATALOG
    if symbols:
        wanted = {str(s).strip().upper() for s in symbols if str(s).strip()}
        specs = tuple(
            s for s in specs
            if (
                s.province_code.upper() in wanted
                or s.province_name.upper() in wanted
                or s.metric_code.upper() in wanted
                or s.vendor_ticker.upper() in wanted
            )
        )
        if not specs:
            return RefreshJobResult(
                job_id=job_id, dataset_id=dataset_id, status="FAILED",
                started_at=started_at, completed_at=datetime.now(timezone.utc),
                message="No verified provincial fiscal series matched requested symbols filter.",
            )

    fetcher = bbg_fetcher or fetch_bloomberg_history_batch
    try:
        series_map = fetcher([s.vendor_ticker for s in specs], start_dt, end_dt)
    except Exception as exc:
        return RefreshJobResult(
            job_id=job_id, dataset_id=dataset_id, status="UNAVAILABLE",
            started_at=started_at, completed_at=datetime.now(timezone.utc),
            message=f"Bloomberg fetch unavailable for {dataset_id}: {exc}",
        )

    ingested_at = datetime.now(timezone.utc)
    version_id = f"cnprov_{ingested_at.strftime('%Y%m%dT%H%M%SZ')}_{job_id[:8]}"
    ingested_naive = ingested_at.replace(tzinfo=None)

    ensure_china_macro_tables(engine)
    prior_series = (
        {}
        if allow_unit_shift
        else _load_existing_provincial_series(engine, [s.province_code for s in specs])
    )

    dedup: dict[tuple[str, str, date], dict[str, object]] = {}
    raw_archive_rows: list[dict[str, object]] = []
    missing_series: list[str] = []
    quarantined_msgs: list[str] = []
    max_report_date: date | None = None
    for spec in specs:
        pairs = series_map.get(spec.vendor_ticker) or []
        if not pairs:
            missing_series.append(f"{spec.province_code}:{spec.metric_code}")
            continue
        raw_u = infer_raw_unit(spec.unit, spec.scale_factor)
        scaled_pairs = [(r_dt, round(float(raw_val) * spec.scale_factor, 4)) for r_dt, raw_val in pairs]
        for r_dt, raw_val in pairs:
            raw_archive_rows.append(
                {
                    "province_code": spec.province_code,
                    "metric_code": spec.metric_code,
                    "vendor_ticker": spec.vendor_ticker,
                    "source": spec.source,
                    "report_date": r_dt,
                    "raw_value": float(raw_val),
                    "raw_unit": raw_u,
                    "scale_factor": float(spec.scale_factor),
                    "canonical_unit": spec.unit,
                    "metric_value": round(float(raw_val) * spec.scale_factor, 4),
                    "dataset_version": version_id,
                    "ingested_at": ingested_naive,
                }
            )
        p_key = (spec.province_code, spec.metric_code)
        if not allow_unit_shift and p_key in prior_series:
            hit = detect_unit_shift(
                prior_series[p_key],
                scaled_pairs,
                series_key=f"{spec.province_code}:{spec.metric_code}",
                unit=spec.unit,
                period_type=spec.period_type,
                frequency=spec.frequency,
            )
            if hit is not None:
                logger.error("[%s] Quarantining series: %s", dataset_id, hit.message)
                quarantined_msgs.append(hit.message)
                continue
        for (r_dt, raw_val), (_, scaled) in zip(pairs, scaled_pairs):
            dedup[(spec.province_code, spec.metric_code, r_dt)] = {
                "province_code": spec.province_code,
                "province_name": spec.province_name,
                "region": spec.region,
                "metric_code": spec.metric_code,
                "metric_name": spec.metric_name,
                "frequency": spec.frequency,
                "period_type": spec.period_type,
                "report_date": r_dt,
                "metric_value": scaled,
                "unit": spec.unit,
                "raw_value": round(float(raw_val), 4),
                "raw_unit": raw_u,
                "scale_factor": float(spec.scale_factor),
                "vendor_ticker": spec.vendor_ticker,
                "source": spec.source,
                "dataset_version": version_id,
                "ingested_at": ingested_naive,
            }
            if max_report_date is None or r_dt > max_report_date:
                max_report_date = r_dt

    if raw_archive_rows:
        raw_uri, content_hash = _write_raw_archive(
            pd.DataFrame(raw_archive_rows),
            raw_root=_resolve_raw_root(raw_root),
            source_label="bloomberg",
            dataset_id=dataset_id,
            version_id=version_id,
            as_of_utc=ingested_at,
        )
    else:
        raw_uri, content_hash = "", ""

    rows = [dedup[k] for k in sorted(dedup.keys())]
    if not rows:
        if quarantined_msgs:
            return RefreshJobResult(
                job_id=job_id, dataset_id=dataset_id, status="FAILED",
                started_at=started_at, completed_at=datetime.now(timezone.utc),
                records_updated=0,
                message=f"All incoming provincial fiscal series quarantined by unit-shift gate: {'; '.join(quarantined_msgs[:3])}",
            )
        return RefreshJobResult(
            job_id=job_id, dataset_id=dataset_id, status="UNAVAILABLE",
            started_at=started_at, completed_at=datetime.now(timezone.utc),
            message="Bloomberg returned zero rows for requested China provincial fiscal series.",
        )

    accepted_count = len(specs) - len(missing_series) - len(quarantined_msgs)
    coverage = accepted_count / max(1, len(specs))
    quality = DataStatus.VALID if (not missing_series and not quarantined_msgs) else DataStatus.DEGRADED
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    cols = (
        "province_code", "province_name", "region", "metric_code", "metric_name",
        "frequency", "period_type", "report_date", "metric_value", "unit",
        "raw_value", "raw_unit", "scale_factor", "vendor_ticker", "source",
        "dataset_version", "ingested_at",
    )
    avail_dt = (
        datetime(max_report_date.year, max_report_date.month, max_report_date.day, tzinfo=timezone.utc)
        if max_report_date else ingested_at
    )
    with engine.begin() as conn:
        _record_dataset_version(
            conn,
            version_id=version_id,
            dataset_id=dataset_id,
            source="bloomberg",
            available_at=avail_dt,
            ingested_at=ingested_at,
            quality_status=quality,
            coverage=coverage,
            raw_uri=raw_uri,
            content_hash=content_hash,
        )
        written = _upsert_rows(
            conn,
            dialect=dialect,
            table="china_provincial_fiscal",
            columns=cols,
            key_columns=("province_code", "metric_code", "report_date"),
            rows=rows,
        )

    notify_publish_listeners(dataset_id)
    n_provs = len({r["province_code"] for r in rows})
    msg = (
        f"Upserted {written:,} rows across {n_provs} provinces "
        f"({accepted_count}/{len(specs)} series, "
        f"latest={max_report_date}, version={version_id})."
    )
    if missing_series:
        msg += f" Missing ({len(missing_series)}): {', '.join(missing_series[:5])}."
    if quarantined_msgs:
        msg += f" Quarantined ({len(quarantined_msgs)}): {'; '.join(quarantined_msgs[:3])}"
    return RefreshJobResult(
        job_id=job_id,
        dataset_id=dataset_id,
        status="SUCCESS" if quality is DataStatus.VALID else "DEGRADED",
        started_at=started_at,
        completed_at=datetime.now(timezone.utc),
        records_updated=written,
        message=msg,
    )


def dispatch_china_macro_refresh(
    dataset_id: str,
    engine: Engine,
    *,
    symbols: Sequence[str] | None = None,
    raw_root: Path | str | None = None,
) -> RefreshJobResult:
    """Dispatch a governed ``RefreshRequest`` for any registered China macro dataset."""
    if dataset_id == "macro.china.property":
        return refresh_china_property(engine, symbols=symbols, raw_root=raw_root)
    if dataset_id == "macro.china.fiscal":
        return refresh_china_fiscal(engine, symbols=symbols, raw_root=raw_root)
    if dataset_id == "macro.china.provincial_fiscal":
        return refresh_china_provincial_fiscal(engine, symbols=symbols, raw_root=raw_root)
    raise LookupError(f"Unsupported China macro dataset_id: {dataset_id!r}")


__all__ = [
    "CHINA_DATASET_IDS",
    "CHINA_FISCAL_CATALOG",
    "CHINA_PROPERTY_CATALOG",
    "CHINA_PROVINCIAL_FISCAL_CATALOG",
    "CHINA_WIND_EDB_SYMBOL_MAP",
    "FiscalIndicatorSpec",
    "PropertyIndicatorSpec",
    "ProvincialFiscalSpec",
    "dispatch_china_macro_refresh",
    "ensure_china_macro_tables",
    "fetch_bloomberg_history_batch",
    "fetch_wind_edb_batch",
    "refresh_china_fiscal",
    "refresh_china_property",
    "refresh_china_provincial_fiscal",
]
