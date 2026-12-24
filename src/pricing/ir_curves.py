"""
Interest Rate Curve Module using QuantLib

Supports 5 currencies: HKD, USD, CNH, EUR, SGD
Provides curve building via bootstrapping (deposits, FRAs, swaps),
discount factor extraction, and forward rate calculations.

Data Sources:
- Bloomberg API (BAPI)
- Bloomberg BQL 
- SQL Database
- CSV/Excel files
- Sample/Hypothetical data for testing
"""

import pandas as pd
import numpy as np
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple, Union, Any
from enum import Enum
import warnings
import os
import logging

from src.data import dao

logger = logging.getLogger(__name__)

# Try to import QuantLib
QUANTLIB_AVAILABLE = False
ql = None

try:
    import QuantLib as ql
    QUANTLIB_AVAILABLE = True
except ImportError:
    warnings.warn("QuantLib not installed. Curve building will not work. Install with: pip install QuantLib")

# Try to import Bloomberg libraries
BLOOMBERG_AVAILABLE = False
try:
    import blp
    BLOOMBERG_AVAILABLE = True
except ImportError:
    try:
        from bloomberg import Bloomberg
        BLOOMBERG_AVAILABLE = True
    except ImportError:
        pass


# =============================================================================
# Currency Configuration
# =============================================================================

class Currency(Enum):
    HKD = "HKD"
    USD = "USD"
    CNH = "CNH"
    EUR = "EUR"
    SGD = "SGD"
    KRW = "KRW"
    GBP = "GBP"
    JPY = "JPY"
    INR = "INR"


@dataclass
class CurrencyConfig:
    """Currency-specific conventions for curve building"""
    currency: Currency
    calendar: Any  # ql.Calendar
    day_counter: Any  # ql.DayCounter
    settlement_days: int
    frequency: Any  # ql.Frequency
    convention: Any  # ql.BusinessDayConvention
    eom: bool  # End of month flag
    
    # Bloomberg ticker mappings for each curve type
    deposit_tickers: Dict[str, str] = field(default_factory=dict)
    swap_tickers: Dict[str, str] = field(default_factory=dict)
    
    # Instrument tenors supported
    deposit_tenors: List[str] = field(default_factory=lambda: ["ON", "TN", "1W", "1M", "3M", "6M", "12M"])
    swap_tenors: List[str] = field(default_factory=lambda: ["1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "30Y"])


def _resolve_calendar(name: str, market_attr: Optional[str] = None):
    """Resolve a QuantLib native calendar, documenting WeekendsOnly fallback if unavailable."""
    cal_cls = getattr(ql, name, None)
    if cal_cls is None:
        logger.warning(
            "QuantLib calendar '%s' unavailable in this build; falling back to ql.WeekendsOnly().",
            name,
        )
        return ql.WeekendsOnly()
    if market_attr is not None:
        market = getattr(cal_cls, market_attr, None)
        if market is not None:
            return cal_cls(market)
    return cal_cls()


def _get_currency_config(currency: Currency) -> CurrencyConfig:
    """Get currency configuration with Bloomberg tickers and native QuantLib conventions."""

    if not QUANTLIB_AVAILABLE:
        raise RuntimeError("QuantLib is required to use this module. Install with: pip install QuantLib")

    configs = {
        Currency.HKD: CurrencyConfig(
            currency=Currency.HKD,
            calendar=_resolve_calendar("HongKong"),
            day_counter=ql.Actual365Fixed(),
            settlement_days=2,
            frequency=ql.Quarterly,
            convention=ql.ModifiedFollowing,
            eom=True,
            deposit_tickers={
                "1W": "HIHD1W Index", "1M": "HIHD01M Index", "2M": "HIHD02M Index",
                "3M": "HIHD03M Index", "6M": "HIHD06M Index", "12M": "HIHD12M Index"
            },
            swap_tickers={
                "1Y": "HDSW1 Curncy", "2Y": "HDSW2 Curncy", "3Y": "HDSW3 Curncy",
                "4Y": "HDSW4 Curncy", "5Y": "HDSW5 Curncy", "7Y": "HDSW7 Curncy", "10Y": "HDSW10 Curncy"
            },
        ),
        Currency.USD: CurrencyConfig(
            currency=Currency.USD,
            calendar=_resolve_calendar("UnitedStates", "NYSE"),
            day_counter=ql.Actual360(),
            settlement_days=2,
            frequency=ql.Annual,
            convention=ql.ModifiedFollowing,
            eom=True,
            deposit_tickers={
                "ON": "SOFRRATE Index", "1W": "USOSFR1Z Curncy",
                "1M": "USOSFRA Curncy", "3M": "USOSFRC Curncy", "6M": "USOSFRF Curncy"
            },
            swap_tickers={
                "1Y": "USOSFR1 Curncy", "2Y": "USOSFR2 Curncy", "3Y": "USOSFR3 Curncy",
                "5Y": "USOSFR5 Curncy", "7Y": "USOSFR7 Curncy", "10Y": "USOSFR10 Curncy",
                "30Y": "USOSFR30 Curncy"
            },
        ),
        Currency.CNH: CurrencyConfig(
            currency=Currency.CNH,
            calendar=_resolve_calendar("China", "IB"),
            day_counter=ql.Actual365Fixed(),
            settlement_days=2,
            frequency=ql.Quarterly,
            convention=ql.ModifiedFollowing,
            eom=True,
            deposit_tickers={
                "1W": "CNRR007 Index", "1M": "CCSWNIA Curncy",
                "3M": "CCSWNIC Curncy", "6M": "CCSWNIF Curncy", "9M": "CCSWNII Curncy"
            },
            swap_tickers={
                "1Y": "CCSWNI1 Curncy", "2Y": "CCSWNI2 Curncy", "3Y": "CCSWNI3 Curncy",
                "5Y": "CCSWNI5 Curncy", "7Y": "CCSWNI7 Curncy", "10Y": "CCSWNI10 Curncy"
            },
        ),
        Currency.EUR: CurrencyConfig(
            currency=Currency.EUR,
            calendar=_resolve_calendar("TARGET"),
            day_counter=ql.Actual360(),
            settlement_days=2,
            frequency=ql.Annual,
            convention=ql.ModifiedFollowing,
            eom=True,
            deposit_tickers={
                "ON": "ESTRON Index", "1W": "EESWE1Z Curncy",
                "1M": "EESWEA Curncy", "3M": "EESWEC Curncy", "6M": "EESWEF Curncy"
            },
            swap_tickers={
                "1Y": "EESWE1 Curncy", "2Y": "EESWE2 Curncy", "3Y": "EESWE3 Curncy",
                "5Y": "EESWE5 Curncy", "7Y": "EESWE7 Curncy", "10Y": "EESWE10 Curncy",
                "30Y": "EESWE30 Curncy"
            },
        ),
        Currency.SGD: CurrencyConfig(
            currency=Currency.SGD,
            calendar=_resolve_calendar("Singapore"),
            day_counter=ql.Actual365Fixed(),
            settlement_days=2,
            frequency=ql.Annual,
            convention=ql.ModifiedFollowing,
            eom=True,
            deposit_tickers={
                "ON": "SIBCSORA Index", "1M": "SDSOAA Curncy",
                "3M": "SDSOAC Curncy", "6M": "SDSOAF Curncy"
            },
            swap_tickers={
                "1Y": "SDSOA1 Curncy", "2Y": "SDSOA2 Curncy", "3Y": "SDSOA3 Curncy",
                "5Y": "SDSOA5 Curncy", "7Y": "SDSOA7 Curncy", "10Y": "SDSOA10 Curncy",
                "20Y": "SDSOA20 Curncy", "30Y": "SDSOA30 Curncy"
            },
        ),
        Currency.KRW: CurrencyConfig(
            currency=Currency.KRW,
            calendar=_resolve_calendar("SouthKorea", "Settlement"),
            day_counter=ql.Actual365Fixed(),
            settlement_days=1,
            frequency=ql.Quarterly,
            convention=ql.ModifiedFollowing,
            eom=True,
            deposit_tickers={
                "3M": "KWCDC Index"
            },
            swap_tickers={
                "6M": "KWSWOF Curncy", "9M": "KWSWOI Curncy", "1Y": "KWSWO1 Curncy",
                "2Y": "KWSWO2 Curncy", "3Y": "KWSWO3 Curncy", "5Y": "KWSWO5 Curncy",
                "10Y": "KWSWO10 Curncy"
            },
        ),
        Currency.JPY: CurrencyConfig(
            currency=Currency.JPY,
            calendar=_resolve_calendar("Japan"),
            day_counter=ql.Actual365Fixed(),
            settlement_days=2,
            frequency=ql.Annual,
            convention=ql.ModifiedFollowing,
            eom=True,
            deposit_tickers={
                "ON": "MUTKCALM Index", "1W": "JYSO1Z Curncy",
                "1M": "JYSOA Curncy", "3M": "JYSOC Curncy", "6M": "JYSOF Curncy"
            },
            swap_tickers={
                "1Y": "JYSO1 Curncy", "2Y": "JYSO2 Curncy", "3Y": "JYSO3 Curncy",
                "5Y": "JYSO5 Curncy", "7Y": "JYSO7 Curncy", "10Y": "JYSO10 Curncy",
                "20Y": "JYSO20 Curncy", "30Y": "JYSO30 Curncy"
            },
        ),
        Currency.GBP: CurrencyConfig(
            currency=Currency.GBP,
            calendar=_resolve_calendar("UnitedKingdom"),
            day_counter=ql.Actual365Fixed(),
            settlement_days=0,
            frequency=ql.Annual,
            convention=ql.ModifiedFollowing,
            eom=True,
            deposit_tickers={
                "ON": "SONIO/N Index", "1W": "BPSWS1Z Curncy",
                "1M": "BPSWSA Curncy", "3M": "BPSWSC Curncy", "6M": "BPSWSF Curncy"
            },
            swap_tickers={
                "1Y": "BPSWS1 Curncy", "2Y": "BPSWS2 Curncy", "3Y": "BPSWS3 Curncy",
                "5Y": "BPSWS5 Curncy", "7Y": "BPSWS7 Curncy", "10Y": "BPSWS10 Curncy",
                "30Y": "BPSWS30 Curncy"
            },
        ),
        Currency.INR: CurrencyConfig(
            currency=Currency.INR,
            calendar=_resolve_calendar("India"),
            day_counter=ql.Actual365Fixed(),
            settlement_days=0,
            frequency=ql.Semiannual,
            convention=ql.ModifiedFollowing,
            eom=True,
            deposit_tickers={},
            swap_tickers={},
        ),
    }
    if currency not in configs:
        raise ValueError(f"Unsupported currency: {currency!r}")
    return configs[currency]


def _tenor_to_period(tenor_str: str) -> Optional[Any]:
    """Convert tenor string to QuantLib Period"""
    if not QUANTLIB_AVAILABLE:
        return None
        
    s = tenor_str.strip().upper()
    if s == "ON":
        return ql.Period(1, ql.Days)
    if s == "TN":
        return ql.Period(2, ql.Days)
    if s == "SN":
        return ql.Period(3, ql.Days)
        
    try:
        if s.endswith("D"):
            return ql.Period(int(s[:-1]), ql.Days)
        if s.endswith("W"):
            return ql.Period(int(s[:-1]), ql.Weeks)
        if s.endswith("M"):
            return ql.Period(int(s[:-1]), ql.Months)
        if s.endswith("Y"):
            return ql.Period(int(s[:-1]), ql.Years)
    except (ValueError, TypeError):
        pass
        
    mapping = {
        "ON": ql.Period(1, ql.Days),
        "TN": ql.Period(2, ql.Days),
        "1W": ql.Period(1, ql.Weeks),
        "2W": ql.Period(2, ql.Weeks),
        "3W": ql.Period(3, ql.Weeks),
        "1M": ql.Period(1, ql.Months),
        "2M": ql.Period(2, ql.Months),
        "3M": ql.Period(3, ql.Months),
        "4M": ql.Period(4, ql.Months),
        "5M": ql.Period(5, ql.Months),
        "6M": ql.Period(6, ql.Months),
        "7M": ql.Period(7, ql.Months),
        "8M": ql.Period(8, ql.Months),
        "9M": ql.Period(9, ql.Months),
        "10M": ql.Period(10, ql.Months),
        "11M": ql.Period(11, ql.Months),
        "12M": ql.Period(1, ql.Years),
        "1Y": ql.Period(1, ql.Years),
        "2Y": ql.Period(2, ql.Years),
        "3Y": ql.Period(3, ql.Years),
        "4Y": ql.Period(4, ql.Years),
        "5Y": ql.Period(5, ql.Years),
        "7Y": ql.Period(7, ql.Years),
        "10Y": ql.Period(10, ql.Years),
        "15Y": ql.Period(15, ql.Years),
        "20Y": ql.Period(20, ql.Years),
        "30Y": ql.Period(30, ql.Years),
    }
    return mapping.get(s, ql.Period(1, ql.Years))


# =============================================================================
from src.pricing.rates.live_curve_loader import fetch_live_rates_curves, RATE_TICKER_MAP, DEFAULT_MARKET_CURVES
_fetch_live_rates_curves = fetch_live_rates_curves

# =============================================================================
# Data Source Interfaces
# =============================================================================

class DataSource(Enum):
    DAO = "dao"
    BLOOMBERG_API = "bloomberg_api"
    BLOOMBERG_BQL = "bloomberg_bql"
    SQL = "sql"
    CSV = "csv"
    EXCEL = "excel"
    SAMPLE = "sample"  # Hypothetical/sample data for testing


@dataclass
class MarketData:
    """Container for all market data for a single currency"""
    currency: Currency
    valuation_date: date
    source: DataSource = DataSource.SAMPLE
    deposits: List[Tuple[str, float]] = field(default_factory=list)  # (tenor, rate)
    fras: List[Tuple[str, str, float]] = field(default_factory=list)  # (start_tenor, end_tenor, rate)
    swaps: List[Tuple[str, float]] = field(default_factory=list)  # (tenor, rate)
    _deposit_df: pd.DataFrame = field(default_factory=pd.DataFrame, repr=False)
    _swap_df: pd.DataFrame = field(default_factory=pd.DataFrame, repr=False)
    
    def add_deposit(self, tenor: str, rate: float):
        self.deposits.append((tenor, rate))
    
    def add_fra(self, start_tenor: str, end_tenor: str, rate: float):
        self.fras.append((start_tenor, end_tenor, rate))
    
    def add_swap(self, tenor: str, rate: float):
        self.swaps.append((tenor, rate))
    
    def get_deposit_df(self) -> pd.DataFrame:
        if self._deposit_df.empty and self.deposits:
            self._deposit_df = pd.DataFrame(self.deposits, columns=["Tenor", "Rate"])
        return self._deposit_df
    
    def get_swap_df(self) -> pd.DataFrame:
        if self._swap_df.empty and self.swaps:
            self._swap_df = pd.DataFrame(self.swaps, columns=["Tenor", "Rate"])
        return self._swap_df


# =============================================================================
# Bloomberg Data Loaders
# =============================================================================

class BloombergDataLoader:
    """
    Load interest rate curve data from Bloomberg API.
    """
    
    def __init__(self):
        self.session = None
        if BLOOMBERG_AVAILABLE:
            try:
                self.session = blp.BlpSession()
                self.session.start()
            except Exception as e:
                warnings.warn(f"Could not connect to Bloomberg: {e}")
    
    def __enter__(self):
        return self
    
    def __exit__(self, *args):
        self.close()
    
    def _load_rates(self, tickers: Dict[str, str], label: str) -> List[Tuple[str, float]]:
        """Load rates from Bloomberg for a set of tickers."""
        if not BLOOMBERG_AVAILABLE or self.session is None:
            warnings.warn(f"Bloomberg not available for {label}")
            return []
        
        results = []
        for tenor, ticker in tickers.items():
            try:
                ref_data = self.session.referenceRequest(ticker, "PX_LAST")
                if ref_data:
                    rate = ref_data[0].get("PX_LAST", None)
                    if rate is not None:
                        results.append((tenor, rate / 100))
            except Exception as e:
                warnings.warn(f"Could not load {ticker}: {e}")
        return results
    
    def load_deposit_rates(self, tickers: Dict[str, str], 
                           val_date: date) -> List[Tuple[str, float]]:
        return self._load_rates(tickers, "deposits")
    
    def load_swap_rates(self, tickers: Dict[str, str],
                        val_date: date) -> List[Tuple[str, float]]:
        return self._load_rates(tickers, "swaps")
    
    def load_curve_from_tickers(self, ccy_config: CurrencyConfig,
                                val_date: date) -> MarketData:
        md = MarketData(
            currency=ccy_config.currency,
            valuation_date=val_date,
            source=DataSource.BLOOMBERG_API
        )
        
        deposits = self.load_deposit_rates(ccy_config.deposit_tickers, val_date)
        for tenor, rate in deposits:
            md.add_deposit(tenor, rate)
        
        swaps = self.load_swap_rates(ccy_config.swap_tickers, val_date)
        for tenor, rate in swaps:
            md.add_swap(tenor, rate)
        
        return md
    
    def close(self):
        if self.session:
            self.session.stop()


class BQLDataLoader:
    """
    Load interest rate curve data from Bloomberg BQL.
    """
    
    def __init__(self):
        self.connection = None
        if BLOOMBERG_AVAILABLE:
            try:
                import bql
                self.bqll = bql
                self.connection = self.bqll.Service()
            except Exception as e:
                warnings.warn(f"Could not initialize BQL: {e}")
    
    def _load_rates_bql(self, tickers: Dict[str, str], label: str) -> List[Tuple[str, float]]:
        """Load rates using BQL with persistent DAO SQL caching and Bloomberg quota governance."""
        if not BLOOMBERG_AVAILABLE or self.connection is None:
            return []

        gov = None
        make_key = None
        try:
            from src.data.access.providers.bbg_quota import (
                get_bloomberg_quota_governor,
                make_bbg_cache_key,
            )
            gov = get_bloomberg_quota_governor()
            make_key = make_bbg_cache_key
        except Exception:
            pass

        cache_key = (
            make_key("BQL", label, sorted(tickers.items()))
            if (gov is not None and make_key is not None)
            else None
        )
        if gov is not None and cache_key is not None:
            cached, is_fresh = gov.cache_get(cache_key, max_age_seconds=900)
            if isinstance(cached, list) and is_fresh:
                return [(str(t), float(v)) for t, v in cached]
            allowed, reason = gov.check_budget(list(tickers.values()), max(1, len(tickers)), call_type="BQL")
            if not allowed:
                stale, _ = gov.cache_get(cache_key, allow_stale=True)
                if isinstance(stale, list):
                    return [(str(t), float(v)) for t, v in stale]
                warnings.warn(f"BQL quota guard active: {reason}")
                return []

        results: List[Tuple[str, float]] = []
        queried_syms: List[str] = []
        for tenor, ticker in tickers.items():
            try:
                query = f"GET PX_LAST FOR Securities('{ticker}')"
                result = self.connection.execute(query)
                queried_syms.append(ticker)
                if result and len(result) > 0:
                    rate = result[0].get_value()
                    if rate is not None:
                        results.append((tenor, rate / 100))
            except Exception as e:
                warnings.warn(f"BQL error for {ticker}: {e}")
        if gov is not None and queried_syms:
            gov.record_usage(queried_syms, max(1, len(queried_syms)), call_type="BQL")
            if cache_key is not None and results:
                gov.cache_set(cache_key, "BQL", queried_syms, [[t, v] for t, v in results], ttl_seconds=900)
        return results
    
    def load_deposit_rates_bql(self, tickers: Dict[str, str],
                               val_date: date) -> List[Tuple[str, float]]:
        return self._load_rates_bql(tickers, "deposits")
    
    def load_swap_rates_bql(self, tickers: Dict[str, str],
                           val_date: date) -> List[Tuple[str, float]]:
        return self._load_rates_bql(tickers, "swaps")


# =============================================================================
# SQL Data Loader
# =============================================================================

class SQLDataLoader:
    """
    Load canonical interest rate curve data through the unified DAO.
    """
    
    def __init__(self, connection_string: str = None):
        """
        Args:
            connection_string: Rejected. Connections are owned by the unified DAO.
        """
        if connection_string is not None:
            raise ValueError("SQL connections are owned by the Unified DAO")
    
    def load_deposit_rates(self, ccy: Currency, val_date: date,
                           table_name: str = "ir_deposits") -> List[Tuple[str, float]]:
        """
        Load the latest deposit-rate snapshot on or before the valuation date.
        
        Expected table schema:
        - ccy (VARCHAR): Currency code
        - tenor (VARCHAR): Tenor string
        - rate (FLOAT): Rate
        - val_date (DATE): Valuation date
        """
        if table_name != "ir_deposits":
            raise ValueError("Interest-rate datasets are selected by the Unified DAO")
        frame = dao.datasets.load(
            "rates.deposits.snapshot",
            filters={"ccy": ccy.value, "as_of_date": val_date},
        ).require_usable()
        return list(zip(frame["tenor"].tolist(), frame["rate"].tolist()))
    
    def load_swap_rates(self, ccy: Currency, val_date: date,
                       table_name: str = "ir_swaps") -> List[Tuple[str, float]]:
        """
        Load the latest swap-rate snapshot on or before the valuation date.
        
        Expected table schema:
        - ccy (VARCHAR): Currency code
        - tenor (VARCHAR): Tenor string
        - rate (FLOAT): Rate
        - val_date (DATE): Valuation date
        """
        if table_name != "ir_swaps":
            raise ValueError("Interest-rate datasets are selected by the Unified DAO")
        frame = dao.datasets.load(
            "rates.swaps.snapshot",
            filters={"ccy": ccy.value, "as_of_date": val_date},
        ).require_usable()
        return list(zip(frame["tenor"].tolist(), frame["rate"].tolist()))
    
    def load_curve_from_db(self, ccy: Currency, val_date: date,
                          deposit_table: str = "ir_deposits",
                          swap_table: str = "ir_swaps") -> MarketData:
        """Load full curve from SQL database"""
        md = MarketData(
            currency=ccy,
            valuation_date=val_date,
            source=DataSource.SQL
        )
        
        deposits = self.load_deposit_rates(ccy, val_date, deposit_table)
        for tenor, rate in deposits:
            md.add_deposit(tenor, rate)
        
        swaps = self.load_swap_rates(ccy, val_date, swap_table)
        for tenor, rate in swaps:
            md.add_swap(tenor, rate)
        
        return md


# =============================================================================
# CSV/Excel Data Loader
# =============================================================================

class FileDataLoader:
    """
    Load interest rate curve data from CSV or Excel files.
    """
    
    @staticmethod
    def load_from_csv(filepath: str, tenor_col: str = "Tenor",
                      rate_col: str = "Rate") -> List[Tuple[str, float]]:
        """Load rates from CSV file"""
        try:
            df = pd.read_csv(filepath)
            return list(zip(df[tenor_col].tolist(), df[rate_col].tolist()))
        except Exception as e:
            warnings.warn(f"CSV error: {e}")
            return []
    
    @staticmethod
    def load_from_excel(filepath: str, sheet_name: str = 0,
                       tenor_col: str = "Tenor",
                       rate_col: str = "Rate") -> List[Tuple[str, float]]:
        """Load rates from Excel file"""
        try:
            df = pd.read_excel(filepath, sheet_name=sheet_name)
            return list(zip(df[tenor_col].tolist(), df[rate_col].tolist()))
        except Exception as e:
            warnings.warn(f"Excel error: {e}")
            return []
    
    @staticmethod
    def load_deposit_curve(filepath: str, tenor_col: str = "Tenor",
                          rate_col: str = "Rate") -> pd.DataFrame:
        """Load deposit curve from file"""
        data = FileDataLoader.load_from_csv(filepath, tenor_col, rate_col)
        if not data:
            data = FileDataLoader.load_from_excel(filepath, tenor_col, rate_col)
        return pd.DataFrame(data, columns=["Tenor", "Rate"])
    
    @staticmethod
    def load_swap_curve(filepath: str, tenor_col: str = "Tenor",
                        rate_col: str = "Rate") -> pd.DataFrame:
        """Load swap curve from file"""
        data = FileDataLoader.load_from_csv(filepath, tenor_col, rate_col)
        if not data:
            data = FileDataLoader.load_from_excel(filepath, tenor_col, rate_col)
        return pd.DataFrame(data, columns=["Tenor", "Rate"])


# =============================================================================
# Sample Data Builders
# =============================================================================

def create_sample_market_data(currency: Currency, val_date: date = None) -> MarketData:
    """
    Create sample/hypothetical market data for a currency.
    Uses realistic rates based on typical market conditions.
    """
    if val_date is None:
        val_date = date.today()
    
    md = MarketData(currency=currency, valuation_date=val_date, source=DataSource.SAMPLE)
    
    # Currency-specific sample data
    sample_data = {
        Currency.HKD: {
            "deposits": [("ON", 0.0420), ("1M", 0.0430), 
                        ("3M", 0.0435), ("6M", 0.0440)],
            "swaps": [("1Y", 0.0445), ("2Y", 0.0440), ("3Y", 0.0435),
                     ("5Y", 0.0440), ("7Y", 0.0445), ("10Y", 0.0455),
                     ("15Y", 0.0462), ("20Y", 0.0468), ("30Y", 0.0472)]
        },
        Currency.USD: {
            "deposits": [("ON", 0.0520), ("1M", 0.0530),
                        ("3M", 0.0515), ("6M", 0.0500)],
            "swaps": [("1Y", 0.0475), ("2Y", 0.0450), ("3Y", 0.0440),
                     ("5Y", 0.0435), ("7Y", 0.0440), ("10Y", 0.0450),
                     ("15Y", 0.0460), ("20Y", 0.0465), ("30Y", 0.0470)]
        },
        Currency.CNH: {
            "deposits": [("ON", 0.0150), ("1M", 0.0200), ("3M", 0.0220),
                        ("6M", 0.0240)],
            "swaps": [("1Y", 0.0250), ("2Y", 0.0260), ("3Y", 0.0270),
                     ("5Y", 0.0280), ("7Y", 0.0290), ("10Y", 0.0300),
                     ("15Y", 0.0310), ("20Y", 0.0315), ("30Y", 0.0320)]
        },
        Currency.EUR: {
            "deposits": [("1M", 0.0380), ("3M", 0.0370), ("6M", 0.0360)],
            "swaps": [("1Y", 0.0330), ("2Y", 0.0320), ("3Y", 0.0315),
                     ("5Y", 0.0310), ("7Y", 0.0320), ("10Y", 0.0330),
                     ("15Y", 0.0340), ("20Y", 0.0345), ("30Y", 0.0350)]
        },
        Currency.SGD: {
            "deposits": [("1M", 0.0350), ("3M", 0.0345), ("6M", 0.0340)],
            "swaps": [("1Y", 0.0330), ("2Y", 0.0325), ("3Y", 0.0320),
                     ("5Y", 0.0325), ("7Y", 0.0330), ("10Y", 0.0340),
                     ("15Y", 0.0350), ("20Y", 0.0355), ("30Y", 0.0360)]
        },
        Currency.KRW: {
            "deposits": [("ON", 0.0325), ("1W", 0.0330), ("1M", 0.0335),
                        ("3M", 0.0338), ("6M", 0.0332)],
            "swaps": [("1Y", 0.0320), ("2Y", 0.0310), ("3Y", 0.0305),
                     ("5Y", 0.0315), ("7Y", 0.0322), ("10Y", 0.0330),
                     ("15Y", 0.0335), ("20Y", 0.0332), ("30Y", 0.0330)]
        },
    }
    
    if currency in sample_data:
        for tenor, rate in sample_data[currency]["deposits"]:
            md.add_deposit(tenor, rate)
        for tenor, rate in sample_data[currency]["swaps"]:
            md.add_swap(tenor, rate)
    
    return md


# =============================================================================
# Curve Builder
# =============================================================================

class IRCurve:
    """
    Interest Rate Curve built using QuantLib.
    Supports bootstrapping from deposits, FRAs, and swaps.
    """
    
    def __init__(self, currency: Currency, market_data: MarketData):
        self.currency = currency
        self.config = _get_currency_config(currency)
        self.market_data = market_data
        self._curve = None
        self._handle = None
        
    def _to_ql_date(self, d: date):
        return ql.Date(d.day, d.month, d.year)
    
    def build_curve(self, interpolate: str = "log_linear"):
        """
        Build the yield curve using bootstrapping.
        
        Args:
            interpolate: Interpolation method - "log_linear", "linear", "cubic"
                         Default is log_linear for better forward rate stability.
        
        Returns:
            QuantLib YieldTermStructureHandle
        """
        if not QUANTLIB_AVAILABLE:
            raise RuntimeError("QuantLib is required to build curves. Install with: pip install QuantLib")
        
        from src.pricing.common.ql_context import ql_eval_context

        with ql_eval_context(self._to_ql_date(self.market_data.valuation_date)) as val_date_ql:
            helpers = self._build_rate_helpers()
            if not helpers:
                raise ValueError("No valid market rate instruments provided to build curve")

            if interpolate == "log_linear":
                raw_curve = ql.PiecewiseLogLinearDiscount(
                    val_date_ql, helpers, self.config.day_counter
                )
            elif interpolate == "linear":
                raw_curve = ql.PiecewiseLinearDiscount(
                    val_date_ql, helpers, self.config.day_counter
                )
            elif interpolate == "cubic":
                cubic_cls = getattr(ql, "PiecewiseNaturalLogCubicDiscount", getattr(ql, "PiecewiseCubicZero", ql.PiecewiseLogCubicDiscount))
                raw_curve = cubic_cls(
                    val_date_ql, helpers, self.config.day_counter
                )
            else:
                raise ValueError(f"Unknown interpolation: {interpolate}")

            raw_curve.enableExtrapolation()
            # Eagerly bootstrap & freeze inside ql_eval_context so cross-thread evaluationDate shifts never corrupt discounts
            node_dates = [n[0] for n in raw_curve.nodes()]
            node_dfs = [float(raw_curve.discount(d)) for d in node_dates]
            if len(node_dates) >= 2:
                if interpolate == "cubic":
                    frozen_cls = getattr(ql, "MonotonicLogCubicDiscountCurve", ql.DiscountCurve)
                    self._curve = frozen_cls(node_dates, node_dfs, self.config.day_counter)
                else:
                    self._curve = ql.DiscountCurve(node_dates, node_dfs, self.config.day_counter)
                self._curve.enableExtrapolation()
            else:
                self._curve = raw_curve
            self._handle = ql.YieldTermStructureHandle(self._curve)
            return self._handle

    def _resolve_tenor_and_lag(self, tenor: str) -> Tuple[Any, int]:
        """Resolve tenor period and spot settlement lag (ON=0, TN=1, else currency settlement lag)."""
        s = str(tenor).strip().upper()
        if s == "ON":
            return ql.Period(1, ql.Days), 0
        if s == "TN":
            return ql.Period(1, ql.Days), 1
        if s == "SN":
            return ql.Period(1, ql.Days), self.config.settlement_days
        return _tenor_to_period(tenor), self.config.settlement_days

    def _build_rate_helpers(self):
        """Construct, deduplicate and sort rate helpers strictly by pillar date.

        OIS currencies (USD SOFR, EUR ESTR, GBP SONIA, JPY TONAR, SGD SORA, INR MIBOR)
        are wired via ``ql.OISRateHelper`` with native overnight indices and spot lags.
        IBOR currencies (HKD HIBOR, CNH NDIRS, KRW CD) use ``ql.DepositRateHelper``
        for money-market tenors and ``ql.SwapRateHelper`` with explicit ``ql.IborIndex``
        instances for swap tenors.
        """
        index = self._get_ibor_index()
        is_ois = isinstance(index, ql.OvernightIndex)
        helpers = []
        for tenor, rate in self.market_data.deposits:
            period, dep_lag = self._resolve_tenor_and_lag(tenor)
            quote = ql.QuoteHandle(ql.SimpleQuote(rate))
            if is_ois:
                helpers.append(ql.OISRateHelper(dep_lag, period, quote, index))
            else:
                helpers.append(ql.DepositRateHelper(
                    quote, period, dep_lag,
                    self.config.calendar, self.config.convention, self.config.eom, self.config.day_counter,
                ))
        for start_tenor, end_tenor, rate in self.market_data.fras:
            start_period, end_period = _tenor_to_period(start_tenor), _tenor_to_period(end_tenor)
            helpers.append(ql.FRARateHelper(
                ql.QuoteHandle(ql.SimpleQuote(rate)), int(start_period.length()), int(end_period.length()),
                self.config.settlement_days, self.config.calendar, self.config.convention, self.config.eom, self.config.day_counter,
            ))
        for tenor, rate in self.market_data.swaps:
            period, swap_lag = self._resolve_tenor_and_lag(tenor)
            quote = ql.QuoteHandle(ql.SimpleQuote(rate))
            if is_ois:
                helpers.append(ql.OISRateHelper(
                    swap_lag, period, quote, index, paymentFrequency=self.config.frequency
                ))
            else:
                helpers.append(ql.SwapRateHelper(
                    quote, period, self.config.calendar,
                    self.config.frequency, self.config.convention, self.config.day_counter, index,
                ))
        unique = {h.pillarDate(): h for h in helpers}
        return [unique[d] for d in sorted(unique.keys())]

    def _get_ibor_index(self):
        """Return the native QuantLib OvernightIndex / IborIndex for ``self.currency``.

        Uses QuantLib Python's PascalCase overnight indices (``ql.Sofr``, ``ql.Estr``,
        ``ql.Sonia``, ``ql.Tonar``) for G4 OIS curves and explicit ``ql.OvernightIndex``
        or ``ql.IborIndex`` instances with native calendars, ACT/365F vs ACT/360 day counts,
        and market settlement lags for Asian currencies (HKD, CNH, SGD, KRW, INR).
        Never falls back silently to ``ql.Euribor3M``; raises ``ValueError`` for unknown
        currencies.
        """
        handle = self._handle if self._handle is not None else ql.YieldTermStructureHandle()

        if self.currency == Currency.USD:
            return ql.Sofr(handle)
        if self.currency == Currency.EUR:
            return ql.Estr(handle)
        if self.currency == Currency.GBP:
            return ql.Sonia(handle)
        if self.currency == Currency.JPY:
            return ql.Tonar(handle)
        if self.currency == Currency.HKD:
            return ql.IborIndex(
                "HKD-HIBOR",
                ql.Period("3M"),
                2,
                ql.HKDCurrency(),
                _resolve_calendar("HongKong"),
                ql.ModifiedFollowing,
                True,
                ql.Actual365Fixed(),
                handle,
            )
        if self.currency == Currency.CNH:
            cnh_ccy = ql.CNHCurrency() if hasattr(ql, "CNHCurrency") else ql.CNYCurrency()
            return ql.IborIndex(
                "CNH-NDIRS",
                ql.Period("3M"),
                2,
                cnh_ccy,
                _resolve_calendar("China", "IB"),
                ql.ModifiedFollowing,
                True,
                ql.Actual365Fixed(),
                handle,
            )
        if self.currency == Currency.SGD:
            return ql.OvernightIndex(
                "SORA",
                0,
                ql.SGDCurrency(),
                _resolve_calendar("Singapore"),
                ql.Actual365Fixed(),
                handle,
            )
        if self.currency == Currency.KRW:
            return ql.IborIndex(
                "KRW-CD",
                ql.Period("3M"),
                1,
                ql.KRWCurrency(),
                _resolve_calendar("SouthKorea", "Settlement"),
                ql.ModifiedFollowing,
                True,
                ql.Actual365Fixed(),
                handle,
            )
        if self.currency == Currency.INR:
            return ql.OvernightIndex(
                "INR-MIBOR",
                0,
                ql.INRCurrency(),
                _resolve_calendar("India"),
                ql.Actual365Fixed(),
                handle,
            )

        raise ValueError(f"Unsupported currency for QuantLib rate index: {self.currency!r}")
    
    def get_handle(self):
        """Get the yield curve handle"""
        return self._handle
    
    def get_discount_factor(self, d: date) -> float:
        """Get discount factor for a given date"""
        if self._handle is None:
            raise ValueError("Curve not built. Call build_curve() first.")
        ql_date = self._to_ql_date(d)
        return self._handle.discount(ql_date)
    
    def get_discount_factor_years(self, years: float) -> float:
        """Get discount factor for a given year fraction"""
        if self._handle is None:
            raise ValueError("Curve not built. Call build_curve() first.")
        return self._handle.discount(years)
    
    def get_forward_rate(self, start_date: date, end_date: date) -> float:
        """Get forward rate between two dates"""
        if self._handle is None:
            raise ValueError("Curve not built. Call build_curve() first.")
        ql_start = self._to_ql_date(start_date)
        ql_end = self._to_ql_date(end_date)
        return self._handle.forwardRate(
            ql_start, ql_end, self.config.day_counter, ql.Continuous
        ).rate()
    
    def get_forward_rate_tenor(self, start_tenor: str, end_tenor: str) -> float:
        """Get forward rate between two tenors"""
        if self._handle is None:
            raise ValueError("Curve not built. Call build_curve() first.")
        
        val_date = self._to_ql_date(self.market_data.valuation_date)
        start_date = self.config.calendar.advance(val_date, _tenor_to_period(start_tenor))
        end_date = self.config.calendar.advance(val_date, _tenor_to_period(end_tenor))
        
        return self._handle.forwardRate(
            start_date, end_date, self.config.day_counter, ql.Continuous
        ).rate()
    
    def get_forward_swap_rate(self, start_tenor: str, swap_tenor: str) -> float:
        """
        Approximate forward-starting par swap rate using the discount curve.
        """
        if self._handle is None:
            raise ValueError("Curve not built. Call build_curve() first.")
        
        val_date = self._to_ql_date(self.market_data.valuation_date)
        start_date = self.config.calendar.advance(val_date, _tenor_to_period(start_tenor))
        end_date = self.config.calendar.advance(start_date, _tenor_to_period(swap_tenor))
        
        freq = self.config.frequency
        if freq == ql.Annual:
            months = 12
        elif freq == ql.Semiannual:
            months = 6
        elif freq == ql.Quarterly:
            months = 3
        else:
            months = 6 # Default fallback
            
        # Build payment schedule from start_date to end_date
        payment_dates = []
        curr_date = start_date
        while curr_date < end_date:
            curr_date = self.config.calendar.advance(curr_date, ql.Period(months, ql.Months))
            if curr_date > end_date:
                curr_date = end_date
            payment_dates.append(curr_date)
            
        if not payment_dates:
            return 0.0
            
        def _to_py_date(qd):
            return date(qd.year(), qd.month(), qd.dayOfMonth())
            
        df_start = self.get_discount_factor(_to_py_date(start_date))
        df_end = self.get_discount_factor(_to_py_date(end_date))
        
        # Calculate annuity (PV01)
        pv01 = 0.0
        prev_date = start_date
        for p_date in payment_dates:
            dt = self.config.day_counter.yearFraction(prev_date, p_date)
            df_p = self.get_discount_factor(_to_py_date(p_date))
            pv01 += dt * df_p
            prev_date = p_date
            
        if pv01 == 0:
            return 0.0
            
        return (df_start - df_end) / pv01

    def get_zero_rate(self, d: date, compounding=None) -> float:
        """Get zero rate for a given date"""
        if self._handle is None:
            raise ValueError("Curve not built. Call build_curve() first.")
        if compounding is None:
            compounding = ql.Continuous
        ql_date = self._to_ql_date(d)
        year_fraction = self.config.day_counter.yearFraction(
            self._to_ql_date(self.market_data.valuation_date), ql_date
        )
        return self._handle.zeroRate(year_fraction, compounding).rate()
    
    def get_zero_rate_tenor(self, tenor: str, compounding=None) -> float:
        """Get zero rate for a given tenor"""
        if self._handle is None:
            raise ValueError("Curve not built. Call build_curve() first.")
        if compounding is None:
            compounding = ql.Continuous
        
        period = _tenor_to_period(tenor)
        val_date = self._to_ql_date(self.market_data.valuation_date)
        end_date = self.config.calendar.advance(val_date, period)
        year_fraction = self.config.day_counter.yearFraction(val_date, end_date)
        
        return self._handle.zeroRate(year_fraction, compounding).rate()
    
    def get_curve_dataframe(self, tenors: List[str] = None) -> pd.DataFrame:
        """Get curve data as a DataFrame"""
        if self._handle is None:
            raise ValueError("Curve not built. Call build_curve() first.")
        
        if tenors is None:
            tenors = ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "30Y"]
        
        val_date = self._to_ql_date(self.market_data.valuation_date)
        data = []
        
        for tenor in tenors:
            period = _tenor_to_period(tenor)
            maturity = self.config.calendar.advance(val_date, period)
            year_frac = self.config.day_counter.yearFraction(val_date, maturity)
            
            zero_rate = self._handle.zeroRate(year_frac, ql.Continuous).rate()
            df = self._handle.discount(maturity)
            
            # Forward rate approximation
            next_period = ql.Period(max(1, period.length() // 2), period.units())
            next_maturity = self.config.calendar.advance(maturity, next_period)
            fwd_rate = self._handle.forwardRate(
                maturity, next_maturity, self.config.day_counter, ql.Continuous
            ).rate()
            
            data.append({
                "Tenor": tenor,
                "Maturity": maturity.ISO(),
                "YearFrac": year_frac,
                "ZeroRate": zero_rate,
                "ZeroRatePct": zero_rate * 100,
                "DiscountFactor": df,
                "ForwardRate": fwd_rate,
                "ForwardRatePct": fwd_rate * 100,
            })
        
        return pd.DataFrame(data)


# =============================================================================
# Curve Container
# =============================================================================

class CurveSet:
    """
    Container for multiple currency curves.
    Provides convenient access to all curves and cross-currency calculations.
    """
    
    def __init__(self):
        self.curves: Dict[Currency, IRCurve] = {}
        self.market_data: Dict[Currency, MarketData] = {}
    
    def add_curve(self, currency: Currency, market_data: MarketData,
                  interpolate: str = "log_linear") -> IRCurve:
        """Add and build a curve for a currency"""
        curve = IRCurve(currency, market_data)
        curve.build_curve(interpolate=interpolate)
        self.curves[currency] = curve
        self.market_data[currency] = market_data
        return curve
    
    def add_curve_from_source(self, currency: Currency, source: DataSource,
                              val_date: date = None,
                              interpolate: str = "log_linear",
                              sql_connection: str = None,
                              csv_path: str = None) -> IRCurve:
        """
        Add curve by loading data from specified source.
        
        Args:
            currency: Currency to build curve for
            source: Data source type
            val_date: Valuation date
            interpolate: Interpolation method
            sql_connection: SQL connection string (for SQL source)
            csv_path: Path to CSV file (for CSV source)
        """
        if val_date is None:
            val_date = date.today()
        
        if source == DataSource.SAMPLE:
            md = create_sample_market_data(currency, val_date)
        elif source == DataSource.BLOOMBERG_API:
            loader = BloombergDataLoader()
            config = _get_currency_config(currency)
            md = loader.load_curve_from_tickers(config, val_date)
            loader.close()
        elif source == DataSource.SQL:
            loader = SQLDataLoader(sql_connection)
            md = loader.load_curve_from_db(currency, val_date)
        elif source == DataSource.CSV:
            loader = FileDataLoader()
            md = MarketData(currency=currency, valuation_date=val_date, source=source)
            deposits = loader.load_deposit_curve(os.path.join(csv_path, f"{currency.value}_deposits.csv"))
            swaps = loader.load_swap_curve(os.path.join(csv_path, f"{currency.value}_swaps.csv"))
            md.deposits.extend(zip(deposits["Tenor"].tolist(), deposits["Rate"].tolist()))
        elif source == DataSource.DAO:
            curves = fetch_live_rates_curves([currency.value])
            ccy_curve = curves.get(currency.value, {})
            md = MarketData(currency=currency, valuation_date=val_date, source=source)
            for tenor, rate in ccy_curve.items():
                if "M" in tenor or tenor in ["ON", "TN", "1W"]:
                    md.deposits.append((tenor, rate / 100.0))
                else:
                    md.swaps.append((tenor, rate / 100.0))
        else:
            raise ValueError(f"Unknown source: {source}")
        
        return self.add_curve(currency, md, interpolate)
    
    def get_curve(self, currency: Currency):
        """Get curve for a currency"""
        return self.curves.get(currency)
    
    def get_discount_factor(self, currency: Currency, d: date) -> float:
        """Get discount factor for a currency"""
        curve = self.curves.get(currency)
        if curve is None:
            raise ValueError(f"Curve not found for {currency}")
        return curve.get_discount_factor(d)
    
    def get_forward_rate(self, currency: Currency, start_date: date,
                         end_date: date) -> float:
        """Get forward rate for a currency"""
        curve = self.curves.get(currency)
        if curve is None:
            raise ValueError(f"Curve not found for {currency}")
        return curve.get_forward_rate(start_date, end_date)
    
    def get_zero_rate(self, currency: Currency, d: date) -> float:
        """Get zero rate for a currency"""
        curve = self.curves.get(currency)
        if curve is None:
            raise ValueError(f"Curve not found for {currency}")
        return curve.get_zero_rate(d)
    
    def get_all_curves_dataframe(self) -> pd.DataFrame:
        """Get all curve data combined"""
        all_data = []
        for currency, curve in self.curves.items():
            df = curve.get_curve_dataframe()
            df["Currency"] = currency.value
            all_data.append(df)
        if all_data:
            return pd.concat(all_data, ignore_index=True)
        return pd.DataFrame()
    
    def get_forward_rates_matrix(self, tenors: List[str]) -> pd.DataFrame:
        """Get forward rates matrix for all currencies and tenors"""
        if not QUANTLIB_AVAILABLE or not self.curves:
            return pd.DataFrame()
        
        data = []
        
        for currency, curve in self.curves.items():
            val_date = curve._to_ql_date(curve.market_data.valuation_date)
            row = {"Currency": currency.value}
            for tenor in tenors:
                try:
                    period = _tenor_to_period(tenor)
                    maturity = curve.config.calendar.advance(val_date, period)
                    fwd = curve._handle.forwardRate(
                        val_date, maturity, curve.config.day_counter, ql.Continuous
                    ).rate()
                    row[f"Fwd_{tenor}"] = fwd * 100
                except Exception:
                    row[f"Fwd_{tenor}"] = None
            data.append(row)
        
        return pd.DataFrame(data)
    
    def get_zero_rates_matrix(self, tenors: List[str]) -> pd.DataFrame:
        """Get zero rates matrix for all currencies and tenors"""
        if not QUANTLIB_AVAILABLE or not self.curves:
            return pd.DataFrame()
        
        data = []
        
        for currency, curve in self.curves.items():
            val_date = curve._to_ql_date(curve.market_data.valuation_date)
            row = {"Currency": currency.value}
            for tenor in tenors:
                try:
                    period = _tenor_to_period(tenor)
                    maturity = curve.config.calendar.advance(val_date, period)
                    year_frac = curve.config.day_counter.yearFraction(val_date, maturity)
                    zero = curve._handle.zeroRate(year_frac, ql.Continuous).rate()
                    row[f"Zero_{tenor}"] = zero * 100
                except Exception:
                    row[f"Zero_{tenor}"] = None
            data.append(row)
        
        return pd.DataFrame(data)


# =============================================================================
# Convenience Functions
# =============================================================================

def build_all_curves(source: DataSource = DataSource.SAMPLE,
                     val_date: Optional[date] = None,
                     sql_connection: Optional[str] = None,
                     csv_path: Optional[str] = None) -> CurveSet:
    """
    Build all 5 currency curves using specified data source.
    
    Args:
        source: Data source (SAMPLE, BLOOMBERG_API, SQL, CSV)
        val_date: Valuation date
        sql_connection: SQL connection string
        csv_path: Path to CSV files directory
        
    Returns:
        CurveSet with all 5 currency curves
    """
    if not QUANTLIB_AVAILABLE:
        raise RuntimeError("QuantLib is required to build curves. Install with: pip install QuantLib")
    
    if val_date is None:
        val_date = date.today()
    
    cs = CurveSet()
    
    for ccy in [Currency.HKD, Currency.USD, Currency.CNH, Currency.EUR, Currency.SGD, Currency.KRW]:
        try:
            cs.add_curve_from_source(
                ccy, source, val_date,
                sql_connection=sql_connection,
                csv_path=csv_path
            )
            logger.info(f"Built {ccy.value} curve successfully")
        except Exception as e:
            logger.error(f"Failed to build {ccy.value} curve: {e}")
    
    return cs


def get_interest_rate_differential(cs: CurveSet, ccy1: Currency, ccy2: Currency,
                                  tenor: str = "1Y") -> float:
    """
    Get interest rate differential between two currencies.
    Used for carry trade analysis.
    
    Args:
        cs: CurveSet containing both currencies
        ccy1: First currency
        ccy2: Second currency
        tenor: Tenor for the differential
        
    Returns:
        Interest rate differential (ccy1 - ccy2) in decimal
    """
    curve1 = cs.get_curve(ccy1)
    curve2 = cs.get_curve(ccy2)
    
    if curve1 is None or curve2 is None:
        raise ValueError("Both currencies must be in the CurveSet")
    
    rate1 = curve1.get_zero_rate_tenor(tenor)
    rate2 = curve2.get_zero_rate_tenor(tenor)
    
    return rate1 - rate2


def get_fx_forward_points(cs: CurveSet, domestic: Currency, foreign: Currency,
                          tenor: str = "1Y", spot_rate: float = None) -> Tuple[float, float]:
    """
    Calculate FX forward points from interest rate differential.
    
    Args:
        cs: CurveSet with both currencies
        domestic: Domestic currency
        foreign: Foreign currency
        tenor: Forward tenor
        spot_rate: Spot exchange rate (optional)
        
    Returns:
        (forward_points, forward_rate)
    """
    ir_diff = get_interest_rate_differential(cs, domestic, foreign, tenor)
    
    # Approximate forward points using interest rate differential
    # Forward = Spot * (1 + ir_dom) / (1 + ir_for)
    # Or approximated as: points = spot * ir_diff * years
    
    period = _tenor_to_period(tenor)
    years = period.length()
    if period.units() == ql.Months:
        years = period.length() / 12
    elif period.units() == ql.Days:
        years = period.length() / 365
    
    if spot_rate is not None:
        forward_rate = spot_rate * np.exp(ir_diff * years)
        forward_points = forward_rate - spot_rate
        return forward_points, forward_rate
    
    return ir_diff, ir_diff * years


# =============================================================================
# Main Test
# =============================================================================

if __name__ == "__main__":
    print("=" * 70)
    print("Interest Rate Curve Module Test")
    print("=" * 70)
    
    if not QUANTLIB_AVAILABLE:
        print("WARNING: QuantLib not installed. Cannot build curves.")
        print("Install with: pip install QuantLib")
    else:
        print(f"QuantLib version: {ql.__version__}")
        
        # Build all curves with sample data
        print("\nBuilding curves for HKD, USD, CNH, EUR, SGD (Sample Data)...")
        curves = build_all_curves(source=DataSource.SAMPLE)
        
        # Display curve summary
        print("\n" + "=" * 70)
        print("Zero Rates (%)")
        print("=" * 70)
        
        tenors = ["1Y", "2Y", "5Y", "10Y", "30Y"]
        for ccy in [Currency.HKD, Currency.USD, Currency.CNH, Currency.EUR, Currency.SGD, Currency.KRW]:
            curve = curves.get_curve(ccy)
            if curve:
                print(f"\n{ccy.value}:")
                for tenor in tenors:
                    try:
                        rate = curve.get_zero_rate_tenor(tenor)
                        print(f"  {tenor}: {rate*100:.4f}%")
                    except Exception as e:
                        print(f"  {tenor}: N/A")
        
        # Display interest rate differentials
        print("\n" + "=" * 70)
        print("Interest Rate Differentials (vs USD)")
        print("=" * 70)
        
        for ccy in [Currency.HKD, Currency.CNH, Currency.EUR, Currency.SGD, Currency.KRW]:
            if ccy != Currency.USD:
                try:
                    diff_1y = get_interest_rate_differential(curves, Currency.USD, ccy, "1Y")
                    diff_10y = get_interest_rate_differential(curves, Currency.USD, ccy, "10Y")
                    print(f"{ccy.value}: 1Y={diff_1y*100:+.4f}%, 10Y={diff_10y*100:+.4f}%")
                except Exception as e:
                    print(f"{ccy.value}: Error - {e}")
        
        # Display full curve data
        print("\n" + "=" * 70)
        print("Full Curve Data (USD as example)")
        print("=" * 70)
        
        usd_curve = curves.get_curve(Currency.USD)
        if usd_curve:
            df = usd_curve.get_curve_dataframe()
            print(df.to_string(index=False))
        
        # Display forward rates matrix
        print("\n" + "=" * 70)
        print("Forward Rates Matrix (%)")
        print("=" * 70)
        
        fwd_matrix = curves.get_forward_rates_matrix(["1Y", "5Y", "10Y"])
        print(fwd_matrix.to_string(index=False))
        
        # Display zero rates matrix
        print("\n" + "=" * 70)
        print("Zero Rates Matrix (%)")
        print("=" * 70)
        
        zero_matrix = curves.get_zero_rates_matrix(["1Y", "5Y", "10Y"])
        print(zero_matrix.to_string(index=False))
    
    print("\n" + "=" * 70)
    print("Available Data Sources:")
    print("=" * 70)
    print("  - SAMPLE: Hypothetical data for testing")
    print("  - BLOOMBERG_API: Direct Bloomberg API connection")
    print("  - BLOOMBERG_BQL: Bloomberg BQL queries")
    print("  - SQL: SQL database connection")
    print("  - CSV: CSV/Excel files")
    print("\nUsage Example:")
    print("  curves = build_all_curves(source=DataSource.BLOOMBERG_API)")
    print("  curves = build_all_curves(source=DataSource.SQL, sql_connection='...')")
