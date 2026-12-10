# -*- coding: utf-8 -*-
"""
macro_data_fetcher.py — Pikachu Macro Data Fetchers

Fetches macro data from:
  - Bloomberg ECST (primary, via api_bloomberg.py)
  - World Bank API (BOP, growth, fiscal, trade)
  - IMF Data API (BOP, reserves, fiscal)
  - FRED (US data, some global indicators)
"""

from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional, Any

import numpy as np
import pandas as pd
import requests

logger = logging.getLogger(__name__)

# Try to import Bloomberg API
try:
    from src.data import dao, unified_dao
    BBG_AVAILABLE = True
except ImportError:
    BBG_AVAILABLE = False
    logger.warning("Bloomberg API not available — BBG fetches will be skipped")

# =============================================================================
# API Base URLs
# =============================================================================

WORLD_BANK_API = "https://api.worldbank.org/v2"
IMF_DATA_API = "https://dataservices.imf.org/REST/SDMX_JSON.svc"
FRED_API = "https://api.stlouisfed.org/fred"
OECD_API = "https://stats.oecd.org/SDMX-JSON/data"

# =============================================================================
# World Bank FRED API Key (optional - some endpoints don't need it)
# =============================================================================

FRED_API_KEY = ""  # Set via env var FRED_API_KEY if available


# =============================================================================
# Country Code Mappings
# =============================================================================

WB_COUNTRY_CODES = {
    # Asia (13, incl. JP)
    "CN": "CHN",  # China
    "KR": "KOR",  # South Korea
    "SG": "SGP",  # Singapore
    "TH": "THA",  # Thailand
    "JP": "JPN",  # Japan
    "AU": "AUS",  # Australia
    "NZ": "NZL",  # New Zealand
    "IN": "IND",  # India
    "ID": "IDN",  # Indonesia
    "MY": "MYS",  # Malaysia
    "PH": "PHL",  # Philippines
    "VN": "VNM",  # Vietnam
    "TW": "TWN",  # Taiwan
    # Other G7 (6)
    "US": "USA",  # United States
    "GB": "GBR",  # United Kingdom
    "DE": "DEU",  # Germany
    "FR": "FRA",  # France
    "IT": "ITA",  # Italy
    "CA": "CAN",  # Canada
}

IMF_COUNTRY_CODES = {
    # Asia (13, incl. JP)
    "CN": "CHN",
    "KR": "KOR",
    "SG": "SGP",
    "TH": "THA",
    "JP": "JPN",
    "AU": "AUS",
    "NZ": "NZL",
    "IN": "IND",
    "ID": "IDN",
    "MY": "MYS",
    "PH": "PHL",
    "VN": "VNM",
    "TW": "TWN",
    # Other G7 (6)
    "US": "USA",
    "GB": "GBR",
    "DE": "DEU",
    "FR": "FRA",
    "IT": "ITA",
    "CA": "CAN",
}


# =============================================================================
# World Bank Indicator Mappings
# Maps abbreviated indicator codes to World Bank API indicator codes
# =============================================================================

WB_INDICATORS = {
    # Balance of Payments / Current Account
    "CA": {
        "CA_GDP": "BN.CAB.XOKA.GD.ZS",  # Current account balance (% of GDP)
        "RES_TOTAL": "FI.RES.TOTL.CD",  # Total reserves (includes gold)
        "RES_M": "FI.RES.TOTL.MO",  # Total reserves in months of imports
        "RES_EX_GOLD": "FI.RES.XGLD.CD",  # Total reserves minus gold (current US$)
        "CA_BAL": "BN.CAB.XOKA.CD",  # Current account balance (BoP, current US$)
    },
    # Inflation (strictly exact indicators — no CPI-for-PPI substitution)
    "CPI": {
        "CPI_Y": "FP.CPI.TOTL.ZG",  # Inflation, consumer prices (annual %)
    },
    # Growth
    "GROWTH": {
        "NGDP_R_K": "NY.GDP.MKTP.KD.ZG",  # GDP growth (annual %)
        "IND_R_K": "NV.IND.TOTL.KD.ZG",  # Industry (including construction), growth (annual %)
    },
    # Financial Condition (no World Bank credit-spread proxy; source via Bloomberg/FRED)
    "FCI": {},
    # Government Finance Statistics
    "GFS": {
        "GGXWDG_NGDP": "GC.DOD.TOTL.GD.ZS",  # Central government debt, total (% of GDP)
        "GGXCLB_NGDP": "GC.BAL.CASH.GD.ZS",  # Cash surplus/deficit (% of GDP)
    },
    # Terms of Trade
    "TOT": {
        "TT_PI": "TT.PRI.MRCH.XD",  # Index of terms of trade (2000 = 100)
    },
    # Capital Account / Flows
    "KA": {
        "FDI_KA": "BX.KLT.DINV.CD.WD",  # Foreign direct investment, net inflows (BoP, current US$)
        "FDI_GDP": "BX.KLT.DINV.WD.GD.ZS",  # FDI, net inflows (% of GDP)
    },
}


# =============================================================================
# Publication Lag Tracking (observation_date vs release_date / available_at)
# =============================================================================

DEFAULT_PUBLICATION_LAG_DAYS: Dict[str, int] = {
    "WorldBank": 180,  # Annual WDI series typically published ~6 months post period-end
    "IMF": 90,         # Quarterly/annual IMF SDMX releases
    "FRED": 30,        # Default monthly macro release lag
    "BBG": 1,          # Market data default; macro tickers overridden below
}

_MARKET_FAST_INDICATORS = frozenset({
    "DGS10", "DGS2", "DFF", "DFII10", "SP500", "PC", "RREAL",
    "EQUITY", "FX_RATE", "CHNGTEN10", "KORGTEN10", "SGPGTEN10", "THAGTEN",
})


def resolve_publication_lag_days(source: str, indicator: Optional[str] = None) -> int:
    """Return conservative calendar-day publication lag between period observation and release."""
    src = str(source or "").strip()
    ind_u = str(indicator or "").strip().upper()
    if src == "WorldBank":
        return DEFAULT_PUBLICATION_LAG_DAYS["WorldBank"]
    if src == "IMF":
        return DEFAULT_PUBLICATION_LAG_DAYS["IMF"]
    if ind_u in _MARKET_FAST_INDICATORS or ind_u.startswith("DGS"):
        return 1
    if "ICSA" in ind_u:
        return 5
    if any(tok in ind_u for tok in ("GDP", "CA_GDP", "CA_BAL", "GGX")):
        return 45
    if any(tok in ind_u for tok in ("CPI", "PPI", "PCE", "UNRATE", "UNEMPLOYMENT", "M2", "PMI", "RES_")):
        return 30
    return DEFAULT_PUBLICATION_LAG_DAYS.get(src, 30)


def attach_publication_lag(
    df: pd.DataFrame,
    *,
    source: str,
    indicator: Optional[str] = None,
    lag_days: Optional[int] = None,
    date_col: str = "date",
    release_date_col: Optional[str] = None,
) -> pd.DataFrame:
    """Attach explicit ``observation_date``, ``release_date``, ``available_at`` (UTC), and lag days."""
    if df is None or df.empty or date_col not in df.columns:
        return df
    out = df.copy()
    obs_ts = pd.to_datetime(out[date_col], errors="coerce")
    eff_lag = int(lag_days) if lag_days is not None else resolve_publication_lag_days(source, indicator)
    out["observation_date"] = obs_ts
    inferred_rel = obs_ts + pd.to_timedelta(eff_lag, unit="D")
    if release_date_col and release_date_col in out.columns:
        explicit_rel = pd.to_datetime(out[release_date_col], errors="coerce")
        rel_ts = explicit_rel.where(explicit_rel.notna() & (explicit_rel >= obs_ts), inferred_rel)
    else:
        rel_ts = inferred_rel
    out["release_date"] = rel_ts
    out["available_at"] = rel_ts.dt.tz_localize(timezone.utc) if rel_ts.dt.tz is None else rel_ts.dt.tz_convert(timezone.utc)
    out["publication_lag_days"] = (rel_ts - obs_ts).dt.days
    return out


# =============================================================================
# FRED Indicator Mappings (single unified canonical registry)
# =============================================================================

FRED_INDICATORS: Dict[str, Dict[str, str]] = {
    # United States (primary)
    "US": {
        "DGS10": "DGS10",       # 10-Year Treasury Constant Maturity Rate
        "DGS2": "DGS2",         # 2-Year Treasury Constant Maturity Rate
        "CPI_Y": "CPIAUCSL",    # Consumer Price Index for All Urban Consumers
        "NGDP_R_K": "GDPC1",    # Real Gross Domestic Product
        "PC": "DFF",            # Effective Federal Funds Rate
        "RREAL": "DFII10",      # Real 10-Year Interest Rate
        "M2": "M2SL",           # M2 Money Stock
        "UNRATE": "UNRATE",     # Unemployment Rate
        "ICSA": "ICSA",         # Initial Claims for Unemployment Insurance
        "PCE": "PCEPI",         # Personal Consumption Expenditures Price Index
        "SP500": "SP500",       # S&P 500
    },
    # China
    "CN": {
        "DGS10": "CHNGTEN10",        # China 10-Year Government Bond Yield
        "CPI_Y": "CHNCPIALLMINMEI",  # China Consumer Price Index YoY
        "NGDP_R_K": "CHNGDPDEFAULTQ",  # China GDP YoY
        "PPI_Y": "CHNPPDMMINMEI",    # China Producer Price Index YoY
        "PMI_M": "CHNPMIMEI",        # China Purchasing Managers Index Manufacturing
        "RES_TOTAL": "CHNFAB",       # China Foreign Assets
    },
    # South Korea
    "KR": {
        "DGS10": "KORGTEN10",          # South Korea 10-Year Government Bond Yield
        "CPI_Y": "KORCPIALLMINMEI",    # South Korea Consumer Price Index YoY
        "NGDP_R_K": "KORGDPEXPFRQMEI", # South Korea GDP YoY
        "PPI_Y": "KORPPIITMMEI",       # South Korea Producer Price Index YoY
    },
    # Singapore
    "SG": {
        "DGS10": "SGPGTEN10",          # Singapore 10-Year Government Bond Yield
        "CPI_Y": "SGPCPIYOY",          # Singapore Consumer Price Index YoY
        "NGDP_R_K": "SGPGDPQOISMEI",   # Singapore GDP YoY
    },
    # Thailand
    "TH": {
        "DGS10": "THAGTEN",            # Thailand 10-Year Government Bond Yield
        "CPI_Y": "THACPIALLMINMEI",    # Thailand Consumer Price Index YoY
        "NGDP_R_K": "THAGDPQOISMEI",   # Thailand GDP YoY
    },
}

# Lowercase alias map preserving backward lookup without overwriting canonical FRED_INDICATORS
FRED_INDICATOR_ALIASES: Dict[str, str] = {
    "dgs10": "DGS10",
    "dgs2": "DGS2",
    "cpi_annual": "CPI_Y",
    "cpi_yoy": "CPI_Y",
    "gdp": "NGDP_R_K",
    "gdp_yoy": "NGDP_R_K",
    "fed_funds": "PC",
    "m2": "M2",
    "unemployment": "UNRATE",
    "icsa": "ICSA",
    "pce": "PCE",
    "s_p500": "SP500",
    "cnb_10y": "DGS10",
    "krb_10y": "DGS10",
    "sgb_10y": "DGS10",
    "thb_10y": "DGS10",
    "ppi_yoy": "PPI_Y",
    "pmi_mfg": "PMI_M",
    "fx_reserves": "RES_TOTAL",
}


# =============================================================================
# Data Fetcher Base Class
# =============================================================================

class BaseFetcher:
    """Base class for data fetchers."""

    def __init__(self, cache: Optional[Dict] = None):
        self._cache = cache or {}

    def _get_cached(self, key: str) -> Optional[Any]:
        return self._cache.get(key)

    def _set_cached(self, key: str, value: Any):
        self._cache[key] = value

    def fetch(self, **kwargs) -> pd.DataFrame:
        raise NotImplementedError


# =============================================================================
# Bloomberg ECST Fetcher
# =============================================================================

BBG_TICKER_MAP = {}  # Populated from macro_tickers.py


class BloombergFetcher(BaseFetcher):
    """Fetch data from Bloomberg Terminal via ECST page.

    Uses Bloomberg's pdblp interface to fetch economic data series.
    Requires Bloomberg terminal running with DAPI server enabled.
    """

    def __init__(self, ticker_map: Optional[Dict[str, Dict[str, str]]] = None):
        super().__init__()
        self._ticker_map = ticker_map or {}
        if not BBG_AVAILABLE:
            logger.warning("Bloomberg not available — BBG fetches will return empty")

    def set_ticker_map(self, ticker_map: Dict[str, Dict[str, str]]):
        """Set the ticker mapping dictionary."""
        self._ticker_map = ticker_map

    def fetch_point(
        self,
        country_code: str,
        indicator: str,
        as_of_date: Optional[datetime] = None,
    ) -> Optional[float]:
        """
        Fetch a single point-in-time value from Bloomberg.

        Args:
            country_code: 2-letter country code (e.g., 'CN', 'US')
            indicator: Indicator key (e.g., 'GDP_YOY', 'CPI_YOY')
            as_of_date: Optional reference date for the data

        Returns:
            Single float value or None if not available
        """
        if not BBG_AVAILABLE:
            return None

        ticker = self._get_ticker(country_code, indicator)
        if ticker is None:
            return None

        try:
            result = bdp(ticker, "LAST_PRICE")
            if result is not None and not result.empty:
                val = result.iloc[0, 0] if hasattr(result, 'iloc') else result['value'].iloc[0]
                return float(val)
        except Exception as e:
            logger.debug(f"BBG point fetch failed for {ticker}: {e}")

        return None

    def fetch_historical(
        self,
        country_code: str,
        indicator: str,
        start_date: datetime,
        end_date: Optional[datetime] = None,
        field: str = "LAST_PRICE",
    ) -> pd.DataFrame:
        """
        Fetch historical time series from Bloomberg.

        For equity/FX: uses bdh (daily time series).
        For economic indicators: uses bdp with periodicity overrides, or single point.

        Args:
            country_code: 2-letter country code
            indicator: Indicator key
            start_date: Start date
            end_date: End date (default: today)
            field: Bloomberg field

        Returns:
            DataFrame with columns: date, value, ticker, country_code, indicator
        """
        if not BBG_AVAILABLE:
            return pd.DataFrame()

        ticker = self._get_ticker(country_code, indicator)
        if ticker is None:
            return pd.DataFrame()

        if end_date is None:
            end_date = datetime.now()

        # For equity and FX, try bdh first
        if indicator in ("EQUITY", "FX_RATE"):
            try:
                df = bdh(ticker, field, start_date, end_date)
                if df is not None and not df.empty:
                    df = df.reset_index()
                    df.columns = ["date", "value"]
                    df["ticker"] = ticker
                    df["country_code"] = country_code
                    df["indicator"] = indicator
                    df["source"] = "BBG"
                    return attach_publication_lag(df, source="BBG", indicator=indicator)
            except Exception as e:
                logger.debug(f"BBG bdh failed for {ticker}, trying bdp: {e}")

        # For economic indicators, use bdp to get current value and use as single point
        try:
            result = bdp(ticker, field)
            if result is not None and not result.empty:
                val = result.iloc[0, 0] if hasattr(result, 'iloc') else result['value'].iloc[0]
                df = pd.DataFrame({
                    "date": [end_date],
                    "value": [val],
                    "ticker": [ticker],
                    "country_code": [country_code],
                    "indicator": [indicator],
                    "source": ["BBG"],
                })
                return attach_publication_lag(df, source="BBG", indicator=indicator)
        except Exception as e:
            logger.debug(f"BBG bdp failed for {ticker}: {e}")

        return pd.DataFrame()

    def fetch_all_indicators(
        self,
        country_code: str,
        start_date: datetime,
        end_date: Optional[datetime] = None,
    ) -> pd.DataFrame:
        """
        Fetch all available indicators for a country.

        Args:
            country_code: 2-letter country code
            start_date: Start date
            end_date: End date

        Returns:
            DataFrame with columns: date, value, ticker, country_code, indicator, source
        """
        if not BBG_AVAILABLE:
            return pd.DataFrame()

        if country_code not in self._ticker_map:
            logger.warning(f"No ticker map for country: {country_code}")
            return pd.DataFrame()

        all_dfs = []
        country_tickers = self._ticker_map[country_code]

        for indicator, ticker in country_tickers.items():
            if ticker is None:
                continue

            df = self.fetch_historical(country_code, indicator, start_date, end_date)
            if not df.empty:
                df["indicator"] = indicator
                all_dfs.append(df)

            time.sleep(0.1)  # Rate limiting for Bloomberg

        if not all_dfs:
            return pd.DataFrame()

        return pd.concat(all_dfs, ignore_index=True)

    def _get_ticker(self, country_code: str, indicator: str) -> Optional[str]:
        """Get Bloomberg ticker for a country/indicator pair."""
        if country_code not in self._ticker_map:
            return None
        return self._ticker_map[country_code].get(indicator)


# =============================================================================
# World Bank Fetcher
# =============================================================================

class WorldBankFetcher(BaseFetcher):
    """Fetch data from World Bank API."""

    BASE_URL = "https://api.worldbank.org/v2"

    def __init__(self):
        super().__init__()
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})

    def fetch_indicator(
        self,
        country_code: str,
        indicator: str,
        start_year: int = 2010,
        end_year: int = None,
        per_page: int = 100,
    ) -> pd.DataFrame:
        """
        Fetch a single indicator for a country.

        Args:
            country_code: ISO-3 country code (e.g., 'CHN')
            indicator: World Bank indicator code
            start_year: Start year for data
            end_year: End year (default: current year)
            per_page: Results per page

        Returns:
            DataFrame with columns: country, date, value
        """
        if end_year is None:
            end_year = datetime.now().year

        url = f"{self.BASE_URL}/country/{country_code}/indicator/{indicator}"
        params = {
            "format": "json",
            "date": f"{start_year}:{end_year}",
            "per_page": per_page,
        }

        try:
            response = self.session.get(url, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()

            if not data or len(data) < 2:
                return pd.DataFrame()

            records = data[1]  # data[0] is metadata
            rows = []
            for record in records:
                if record["value"] is not None:
                    raw_d = str(record["date"]).strip()
                    obs_dt = pd.to_datetime(f"{raw_d}-12-31") if len(raw_d) == 4 and raw_d.isdigit() else pd.to_datetime(raw_d)
                    rows.append({
                        "country_code": country_code,
                        "date": obs_dt,
                        "value": float(record["value"]),
                        "indicator": indicator,
                    })

            if not rows:
                return pd.DataFrame()
            return attach_publication_lag(pd.DataFrame(rows), source="WorldBank", indicator=indicator)

        except Exception as e:
            logger.error(f"WorldBank fetch error for {indicator}: {e}")
            return pd.DataFrame()

    def fetch_all_indicators(
        self,
        country_code: str,
        indicators: Dict[str, str],
        start_year: int = 2010,
    ) -> pd.DataFrame:
        """
        Fetch multiple indicators for a country.

        Args:
            country_code: ISO-3 country code
            indicators: Dict mapping angle to indicator code
            start_year: Start year

        Returns:
            DataFrame with columns: country, date, indicator, value, angle
        """
        all_data = []

        for angle, indicator_code in indicators.items():
            df = self.fetch_indicator(country_code, indicator_code, start_year)
            if not df.empty:
                df["angle"] = angle
                all_data.append(df)

            time.sleep(0.25)  # Rate limiting

        if not all_data:
            return pd.DataFrame()

        return pd.concat(all_data, ignore_index=True)


# =============================================================================
# FRED Fetcher
# =============================================================================

class FredFetcher(BaseFetcher):
    """Fetch data from FRED (Federal Reserve Economic Data)."""

    BASE_URL = "https://api.stlouisfed.org/fred"

    def __init__(self, api_key: str = ""):
        super().__init__()
        self.api_key = api_key or FRED_API_KEY
        self.session = requests.Session()

    def fetch_series(
        self,
        series_id: str,
        start_date: str = "2010-01-01",
        end_date: str = None,
    ) -> pd.DataFrame:
        """
        Fetch a FRED series.

        Args:
            series_id: FRED series ID (e.g., 'CPIAUCSL')
            start_date: Start date (YYYY-MM-DD)
            end_date: End date (YYYY-MM-DD, default: today)

        Returns:
            DataFrame with columns: date, value
        """
        if not self.api_key:
            logger.warning("FRED API key not set — skipping fetch")
            return pd.DataFrame()

        if end_date is None:
            end_date = datetime.now().strftime("%Y-%m-%d")

        url = f"{self.BASE_URL}/series/observations"
        params = {
            "series_id": series_id,
            "api_key": self.api_key,
            "file_type": "json",
            "observation_start": start_date,
            "observation_end": end_date,
        }

        try:
            response = self.session.get(url, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()

            if "error" in data:
                logger.error(f"FRED error: {data['error']}")
                return pd.DataFrame()

            observations = data.get("observations", [])
            rows = []
            for obs in observations:
                if obs["value"] != ".":
                    rows.append({
                        "date": pd.to_datetime(obs["date"]),
                        "value": float(obs["value"]),
                        "series_id": series_id,
                        "realtime_start": obs.get("realtime_start"),
                    })

            if not rows:
                return pd.DataFrame()
            out_df = attach_publication_lag(
                pd.DataFrame(rows),
                source="FRED",
                indicator=series_id,
                release_date_col="realtime_start",
            )
            return out_df.drop(columns=["realtime_start"], errors="ignore")

        except Exception as e:
            logger.error(f"FRED fetch error for {series_id}: {e}")
            return pd.DataFrame()


# =============================================================================
# IMF Fetcher
# =============================================================================

class IMFFetcher(BaseFetcher):
    """Fetch data from IMF Data API."""

    BASE_URL = "https://dataservices.imf.org/REST/SDMX_JSON.svc"

    def __init__(self):
        super().__init__()
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})

    def fetch_series(
        self,
        code: str,
        start_period: str = "2010",
        end_period: str = None,
    ) -> pd.DataFrame:
        """
        Fetch an IMF series.

        Args:
            code: IMF dataflow code (e.g., 'DPJ5_OECDMarea_Wholesale')
            start_period: Start period (YYYY or YYYY-QM)
            end_period: End period

        Returns:
            DataFrame with columns: date, value
        """
        if end_period is None:
            end_period = datetime.now().strftime("%Y")

        url = f"{self.BASE_URL}/CompactData/{code}"
        params = {
            "startPeriod": start_period,
            "endPeriod": end_period,
        }

        try:
            response = self.session.get(url, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()

            # Parse IMF JSON structure
            if "CompactData" not in data:
                return pd.DataFrame()

            series_data = data["CompactData"].get("DataSet", {})
            series = series_data.get("Series", [])

            rows = []
            for s in series:
                obs_list = s.get("Obs", [])
                if not isinstance(obs_list, list):
                    obs_list = [obs_list]

                for obs in obs_list:
                    if "Value" in obs and obs["Value"] != "":
                        rows.append({
                            "date": pd.to_datetime(obs.get("TimePeriod", "")),
                            "value": float(obs["Value"]),
                            "series": code,
                        })

            if not rows:
                return pd.DataFrame()
            return attach_publication_lag(pd.DataFrame(rows), source="IMF", indicator=code)

        except Exception as e:
            logger.error(f"IMF fetch error for {code}: {e}")
            return pd.DataFrame()


# =============================================================================
# Macro Data Collector
# =============================================================================

class MacroDataCollector:
    """
    Main collector that pulls data from all sources in priority order:
      1. Bloomberg (primary, via pdblp)
      2. World Bank API (fallback)
      3. FRED (US-specific)
      4. IMF Data API (additional BOP/reserves)

    Consolidates into a unified DataFrame with source tracking.
    """

    def __init__(self, countries: List[str], bbg_ticker_map: Optional[Dict] = None):
        self.countries = countries
        self.bbg_fetcher = BloombergFetcher(bbg_ticker_map)
        self.wb_fetcher = WorldBankFetcher()
        self.fred_fetcher = FredFetcher()
        self.imf_fetcher = IMFFetcher()
        self._data: Dict[str, pd.DataFrame] = {}

    def set_bbg_ticker_map(self, ticker_map: Dict):
        """Set Bloomberg ticker map after initialization."""
        self.bbg_fetcher.set_ticker_map(ticker_map)

    def fetch_all(self, lookback_years: int = 10) -> Dict[str, pd.DataFrame]:
        """
        Fetch all macro data for configured countries.

        Returns:
            Dict mapping country_code to DataFrame with columns:
            country_code, angle, indicator, value, report_date, source
        """
        self._data = {}
        start_date = datetime(datetime.now().year - lookback_years, 1, 1)

        for cc in self.countries:
            logger.info(f"Fetching data for {cc}")
            country_data = self._fetch_country(cc, start_date)
            if not country_data.empty:
                self._data[cc] = country_data

        return self._data

    def _fetch_country(self, country_code: str, start_date: datetime) -> pd.DataFrame:
        """Fetch all data for a single country from all sources."""
        all_rows = []

        # Priority 1: Bloomberg ECST (primary source)
        if BBG_AVAILABLE:
            bbg_df = self.bbg_fetcher.fetch_all_indicators(
                country_code, start_date
            )
            if not bbg_df.empty:
                bbg_df["angle"] = bbg_df["indicator"].apply(self._infer_angle)
                bbg_df["source"] = "BBG"
                all_rows.append(bbg_df)

        # Priority 2: World Bank indicators
        wb_code = WB_COUNTRY_CODES.get(country_code, country_code.upper())

        for angle, indicators in WB_INDICATORS.items():
            for metric_name, indicator_code in indicators.items():
                df = self.wb_fetcher.fetch_indicator(wb_code, indicator_code, start_date.year)
                if not df.empty:
                    df["angle"] = angle
                    df["indicator"] = metric_name
                    df["source"] = "WorldBank"
                    df["country_code"] = country_code
                    all_rows.append(df)

                time.sleep(0.25)  # Rate limiting

        # Priority 3: FRED indicators (for countries with FRED data)
        if country_code in FRED_INDICATORS:
            fred_codes = FRED_INDICATORS[country_code]
            for metric_name, series_id in fred_codes.items():
                df = self.fred_fetcher.fetch_series(series_id, start_date.strftime("%Y-%m-%d"))
                if not df.empty:
                    angle = self._infer_angle_from_metric(metric_name)
                    df["angle"] = angle
                    df["indicator"] = metric_name
                    df["source"] = "FRED"
                    df["country_code"] = country_code
                    all_rows.append(df)

                time.sleep(0.1)

        if not all_rows:
            return pd.DataFrame()

        combined = pd.concat(all_rows, ignore_index=True)
        combined = combined.rename(columns={"date": "report_date"})
        return combined

    def _infer_angle(self, indicator: str) -> str:
        """Infer macro angle from indicator name."""
        ind_upper = indicator.upper()
        if "GDP" in ind_upper or "IP" in ind_upper or "IND" in ind_upper:
            return "GROWTH"
        elif "CPI" in ind_upper or "PPI" in ind_upper:
            return "CPI"
        elif "UNEMPLOYMENT" in ind_upper or "UR" in ind_upper:
            return "LABOR"
        elif "RATE" in ind_upper or "YIELD" in ind_upper or "MONETARY" in ind_upper:
            return "MON"
        elif "DEBT" in ind_upper or "BUDGET" in ind_upper or "FISCAL" in ind_upper:
            return "GFS"
        elif "CA" in ind_upper or "CURRENT_ACCOUNT" in ind_upper:
            return "CA"
        elif "RESERVES" in ind_upper or "FX" in ind_upper:
            return "RES"
        elif "TRADE" in ind_upper:
            return "TOT"
        elif "EQUITY" in ind_upper:
            return "FCI"
        return "GROWTH"

    def _infer_angle_from_metric(self, metric_name: str) -> str:
        """Infer macro angle from abbreviated metric name.

        Maps metric prefixes to angle codes:
          CA_* → CA, CPI_* → CPI, NGDP_* → GROWTH, etc.
        """
        prefix_map = {
            "CA": "CA",      # Current Account
            "CPI": "CPI",    # Inflation
            "PPI": "CPI",    # Inflation (PPI maps to CPI)
            "NGDP": "GROWTH",  # GDP
            "IND": "GROWTH",  # Industrial
            "PMI": "GROWTH",  # PMI
            "CS": "FCI",     # Credit Spread
            "EQ": "FCI",     # Equity
            "DGS": "MON",    # Rates/Yields
            "PC": "MON",     # Policy Rate
            "RREAL": "MON",  # Real Rate
            "RD": "MON",     # Rate Differential
            "GGX": "GFS",    # Government Finance
            "SPREAD": "GFS", # Spread
            "TT": "TOT",     # Terms of Trade
            "X": "TOT",      # Exports
            "M": "TOT",      # Imports
            "FDI": "KA",     # FDI
            "PF": "KA",      # Portfolio Flows
            "RES": "KA",     # Reserves
            "WGI": "WGI",   # Governance
        }

        # Try exact prefix match first
        for prefix, angle in prefix_map.items():
            if metric_name.upper().startswith(prefix):
                return angle

        # Try contains match
        upper_name = metric_name.upper()
        if "GDP" in upper_name or "GROWTH" in upper_name:
            return "GROWTH"
        elif "CPI" in upper_name or "PPI" in upper_name or "INFLATION" in upper_name:
            return "CPI"
        elif "RATE" in upper_name or "YIELD" in upper_name or "TREASURY" in upper_name:
            return "MON"
        elif "DEBT" in upper_name or "FISCAL" in upper_name:
            return "GFS"
        elif "RESERVE" in upper_name or "FDI" in upper_name or "FLOW" in upper_name:
            return "KA"
        elif "TRADE" in upper_name or "EXPORT" in upper_name or "IMPORT" in upper_name:
            return "TOT"

        return "GROWTH"  # Default

    def get_data(self) -> Dict[str, pd.DataFrame]:
        """Get collected data."""
        return self._data


# =============================================================================
# Convenience Functions
# =============================================================================

def fetch_macro_data(
    countries: List[str],
    lookback_years: int = 10,
) -> Dict[str, pd.DataFrame]:
    """
    Fetch all macro data for given countries.

    Usage:
        data = fetch_macro_data(["CN", "KR", "US", "SG", "TH"])
    """
    collector = MacroDataCollector(countries)
    return collector.fetch_all(lookback_years=lookback_years)


def fetch_world_bank_indicator(
    country_code: str,
    indicator: str,
    start_year: int = 2010,
) -> pd.DataFrame:
    """Fetch a single World Bank indicator."""
    fetcher = WorldBankFetcher()
    return fetcher.fetch_indicator(country_code, indicator, start_year)


def fetch_fred_series(
    series_id: str,
    start_date: str = "2010-01-01",
    api_key: str = "",
) -> pd.DataFrame:
    """Fetch a single FRED series."""
    fetcher = FredFetcher(api_key=api_key)
    return fetcher.fetch_series(series_id, start_date)


# =============================================================================
# CLI Test
# =============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    print("=== Macro Data Fetcher Test ===")

    # Test World Bank
    print("\n1. Testing World Bank...")
    wb = WorldBankFetcher()
    df = wb.fetch_indicator("CHN", "NY.GDP.MKTP.KD.ZG", 2020)
    if not df.empty:
        print(f"   China GDP growth: {df['value'].iloc[-1]:.2f}% ({df['date'].iloc[-1].year})")
    else:
        print("   No data returned")

    # Test FRED
    print("\n2. Testing FRED...")
    fred = FredFetcher()
    # Won't work without API key, but tests the structure
    print("   FRED requires API key for full fetch")

    # Test collector
    print("\n3. Testing MacroDataCollector...")
    collector = MacroDataCollector(["CN", "KR"])
    data = collector.fetch_all(lookback_years=2)
    for cc, df in data.items():
        print(f"   {cc}: {len(df)} records")

