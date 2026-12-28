"""Deferred composition for the default unified data-access object."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import os
from pathlib import Path
from typing import Mapping

from holidays import country_holidays, financial_holidays
import pandas as pd

from .admin import AdminService, SQLAdminRepository
from .contracts import DatasetRegistry
from .curve_snapshots import CurveSnapshotRefreshService
from .datasets import DatasetService, SQLDatasetRepository
from .facade import DAOComponents, DataAccessConfigurationError
from .providers import BloombergProvider, KRXProvider, PublicMarketProvider, WindProvider
from .quality import AlertManager, InMemoryIssueStore, QualityEngine, SQLIssueStore
from .query import QueryCoordinator
from .smart_sync import (
    MarketCloseScheduler,
    SmartDAOSyncEngine,
    SmartDemandStore,
    is_smart_sync_enabled,
)
from .watchdog import ProactiveDataWatchdog
from .reference import ReferenceService, SQLReferenceRepository
from .storage import (
    DataStoreConfigurationError,
    MariaDBMarketStore,
    RawParquetStore,
    SQLAlchemySnapshotManifestRepository,
    SnapshotStore,
    create_database_engine,
)
from .trading import SQLTradingRepository, TradingService


_PROJECT_ROOT = Path(__file__).parents[3]

try:
    from dotenv import load_dotenv
    for _env_candidate in [".env", "config/.env", "../.env", "../../.env"]:
        _env_path = _PROJECT_ROOT / _env_candidate
        if _env_path.exists():
            load_dotenv(str(_env_path), override=True)
            break
    else:
        load_dotenv(override=True)
except ImportError:
    pass


@dataclass(frozen=True)
class UnifiedDAOSettings:
    """Explicit configuration consumed only while the default graph is created."""

    database_url: str
    contract_directory: Path
    raw_root: Path
    snapshot_root: Path
    pool_size: int = 5
    max_overflow: int = 10
    pool_recycle: int = 3_600

    def __post_init__(self) -> None:
        if not isinstance(self.database_url, str) or not self.database_url.strip():
            raise DataAccessConfigurationError("PIKACHU_DB_URL must be a non-empty database URL")
        for name in ("contract_directory", "raw_root", "snapshot_root"):
            value = getattr(self, name)
            if not isinstance(value, (str, Path)):
                raise DataAccessConfigurationError(f"{name} must be a filesystem path")
            object.__setattr__(self, name, Path(value))
        if self.raw_root == self.snapshot_root:
            raise DataAccessConfigurationError("raw_root and snapshot_root must be distinct")
        if type(self.pool_size) is not int or self.pool_size < 1:
            raise DataAccessConfigurationError("pool_size must be a positive integer")
        if type(self.max_overflow) is not int or self.max_overflow < 0:
            raise DataAccessConfigurationError("max_overflow must be a non-negative integer")
        if type(self.pool_recycle) is not int or self.pool_recycle < 0:
            raise DataAccessConfigurationError("pool_recycle must be a non-negative integer")

    @classmethod
    def from_environment(
        cls,
        environment: Mapping[str, str] | None = None,
        *,
        project_root: Path | None = None,
    ) -> UnifiedDAOSettings:
        """Read deployment configuration without touching the filesystem at import time."""
        values = os.environ if environment is None else environment
        repository_root = Path(project_root) if project_root is not None else _PROJECT_ROOT
        database_url = (
            _optional_environment_value(values, "PIKACHU_DB_URL")
            or os.getenv("PIKACHU_DB_URL")
            or (
                f"mysql+pymysql://{values.get('DB_USER', '')}:{values.get('DB_PASSWORD', '')}@{values.get('DB_SERVER', 'localhost')}:{values.get('DB_PORT', '3307')}/{values.get('DB_NAME', 'pikachu_v2')}"
                if values.get('DB_USER')
                else f"sqlite:///{repository_root / 'data' / 'canonical.duckdb'}"
            )
        )
        data_root = (
            _optional_environment_value(values, "PIKACHU_UNIFIED_DATA_ROOT")
            or _optional_environment_value(values, "PIKACHU_DATA_ROOT")
            or str(repository_root / "data")
        )
        root = Path(data_root)
        contract_directory = Path(
            _optional_environment_value(values, "PIKACHU_DATA_CONTRACTS_DIR")
            or repository_root / "config" / "data_contracts"
        )
        raw_root = Path(_optional_environment_value(values, "PIKACHU_RAW_DATA_ROOT") or root / "raw")
        snapshot_root = Path(
            _optional_environment_value(values, "PIKACHU_SNAPSHOT_ROOT") or root / "snapshots"
        )
        return cls(
            database_url=database_url,
            contract_directory=contract_directory,
            raw_root=raw_root,
            snapshot_root=snapshot_root,
            pool_size=_optional_positive_integer(values, "PIKACHU_DB_POOL_SIZE", 5),
            max_overflow=_optional_nonnegative_integer(values, "PIKACHU_DB_MAX_OVERFLOW", 10),
            pool_recycle=_optional_nonnegative_integer(values, "PIKACHU_DB_POOL_RECYCLE", 3_600),
        )


def build_default_components() -> DAOComponents:
    """Build the deployment-configured graph on the first DAO operation."""
    return build_components(UnifiedDAOSettings.from_environment())


def build_components(settings: UnifiedDAOSettings) -> DAOComponents:
    """Compose concrete internal adapters without publishing them through the facade."""
    if not isinstance(settings, UnifiedDAOSettings):
        raise TypeError("settings must be a UnifiedDAOSettings")
    try:
        registry = DatasetRegistry.from_directory(settings.contract_directory)
        engine = create_database_engine(
            settings.database_url,
            pool_size=settings.pool_size,
            max_overflow=settings.max_overflow,
            pool_recycle=settings.pool_recycle,
        )
        canonical_store = MariaDBMarketStore(engine)
        snapshot_store = SnapshotStore(
            settings.snapshot_root,
            manifest_repository=SQLAlchemySnapshotManifestRepository(engine),
        )
        try:
            issue_store = SQLIssueStore(engine)
        except Exception:
            issue_store = InMemoryIssueStore()
        alert_manager = AlertManager(issue_store)
        from .providers.bbg_quota import configure_bloomberg_quota_governor
        quota_governor = configure_bloomberg_quota_governor(engine)
        providers = {
            "bloomberg": BloombergProvider(quota_governor=quota_governor),
            "krx": KRXProvider(),
            "wind": WindProvider(),
            "public_market": PublicMarketProvider(),
        }
        admin_store = SQLAdminRepository(engine)
        curve_snapshot_refresh = CurveSnapshotRefreshService(
            provider=providers["bloomberg"],
            publisher=admin_store.publish_curve_snapshot,
            registry_path=_PROJECT_ROOT / "config" / "curve_registry.json",
        )
        demand_store = SmartDemandStore(engine) if is_smart_sync_enabled() else None
        query = QueryCoordinator(
            registry=registry,
            providers=providers,
            canonical_store=canonical_store,
            raw_store=RawParquetStore(settings.raw_root),
            quality_engine=QualityEngine(),
            alerts=alert_manager,
            snapshot_store=snapshot_store,
            calendar=_business_calendar,
            curve_snapshot_refresh=curve_snapshot_refresh.refresh,
            demand_store=demand_store,
        )
        auto_tier2 = str(os.environ.get("PIKACHU_WATCHDOG_AUTO_TIER2", "false")).strip().lower() in {
            "1", "true", "yes", "on",
        }
        watchdog = ProactiveDataWatchdog(
            engine=engine,
            query=query,
            registry=registry,
            alerts=alert_manager,
            max_heal_tier2=int(os.environ.get("PIKACHU_WATCHDOG_MAX_HEAL_SYMBOLS", "200")),
            tier1_interval_seconds=float(os.environ.get("PIKACHU_WATCHDOG_TIER1_SECONDS", "1800")),
            tier2_interval_seconds=float(os.environ.get("PIKACHU_WATCHDOG_TIER2_SECONDS", "86400")),
            enable_auto_tier2=auto_tier2,
            quota_governor=quota_governor,
            demand_store=demand_store,
        )
        if demand_store is not None:
            def _refresh_cb_snaps() -> dict:
                from src.risk.cb_policy_monitor import CBPolicyMonitor
                return CBPolicyMonitor().refresh_snapshot(force=False)

            def _refresh_mat_views() -> dict:
                from .materialized_views import refresh_materialized_views
                return refresh_materialized_views(engine=engine)

            def _refresh_risk_ledger() -> dict:
                from src.risk.portfolio_risk_ledger import refresh_all_portfolio_risk_metrics
                return refresh_all_portfolio_risk_metrics()

            watchdog.attach_smart_sync(
                SmartDAOSyncEngine(
                    demand_store=demand_store,
                    scheduler=MarketCloseScheduler(engine),
                    query=query,
                    watchdog=watchdog,
                    quota_governor=quota_governor,
                    cb_snapshot_refresher=_refresh_cb_snaps,
                    materialized_refresher=_refresh_mat_views,
                    risk_ledger_refresher=_refresh_risk_ledger,
                )
            )
        admin = AdminService(
            store=admin_store,
            alerts=alert_manager,
            query=query,
            watchdog=watchdog,
            quota_governor=quota_governor,
        )
        reference = ReferenceService(SQLReferenceRepository(engine))
        datasets = DatasetService(SQLDatasetRepository(engine))
        trading = TradingService(SQLTradingRepository(engine))
    except DataAccessConfigurationError:
        raise
    except (DataStoreConfigurationError, OSError, TypeError, ValueError) as exc:
        raise DataAccessConfigurationError(
            "could not build the unified data-access component graph"
        ) from exc
    return DAOComponents(
        query=query,
        admin=admin,
        reference=reference,
        datasets=datasets,
        trading=trading,
    )


# ---------------------------------------------------------------------------
# Comprehensive market holiday calendar resolution for DAO quality checks
# ---------------------------------------------------------------------------

_EQUITY_EXCHANGE_COUNTRY: dict[str, str] = {
    "US": "US", "UN": "US", "UQ": "US", "UA": "US", "UP": "US", "UV": "US",
    "CH": "CN", "C1": "CN", "C2": "CN", "CG": "CN", "CS": "CN",
    "HK": "HK",
    "TT": "TW",
    "JP": "JP", "JT": "JP",
    "KS": "KR", "KQ": "KR",
    "LN": "GB",
    "GY": "DE", "GR": "DE",
    "FP": "FR",
    "NA": "NL",
    "IM": "IT",
    "SM": "ES",
    "SW": "CH", "SE": "CH",
    "SS": "SE",
    "NO": "NO",
    "DC": "DK",
    "SP": "SG",
    "AU": "AU",
    "NZ": "NZ",
    "IN": "IN", "IS": "IN",
    "MK": "MY",
    "IJ": "ID",
    "TB": "TH",
    "PM": "PH",
    "VN": "VN",
    "CN": "CA", "CT": "CA",
    "BZ": "BR",
    "MM": "MX",
    "SJ": "ZA",
}

_ISO_CCY_COUNTRY: dict[str, str] = {
    "USD": "US", "XAU": "US", "XAG": "US", "XPT": "US", "XPD": "US",
    "EUR": "ECB",
    "GBP": "GB",
    "JPY": "JP",
    "CHF": "CH",
    "CAD": "CA",
    "AUD": "AU",
    "NZD": "NZ",
    "SEK": "SE",
    "NOK": "NO",
    "DKK": "DK",
    "KRW": "KR",
    "CNY": "CN", "CNH": "CN",
    "HKD": "HK", "MOP": "HK",
    "SGD": "SG",
    "TWD": "TW",
    "INR": "IN",
    "MYR": "MY",
    "IDR": "ID",
    "THB": "TH",
    "PHP": "PH",
    "VND": "VN",
    "MXN": "MX",
    "BRL": "BR",
    "ZAR": "ZA",
    "PLN": "PL",
    "HUF": "HU",
    "CZK": "CZ",
    "RON": "RO",
    "TRY": "TR",
    "ILS": "IL",
    "SAR": "SA",
    "AED": "AE",
    "CLP": "CL",
    "COP": "CO",
    "PEN": "PE",
    "ARS": "AR",
    "RUB": "RU",
}

_SWAP_AND_NDF_PREFIX_COUNTRY: tuple[tuple[str, str], ...] = (
    ("USOSFR", "US"), ("USSW", "US"), ("USSO", "US"), ("USGG", "US"),
    ("US10Y", "US"), ("S0490", "US"), ("SD0490", "US"), ("BXY", "US"), ("DXY", "US"),
    ("BPSWS", "GB"),
    ("EUSA", "ECB"), ("EESWE", "ECB"),
    ("ADSW", "AU"),
    ("KWSW", "KR"), ("KWN", "KR"),
    ("CCSWNI", "CN"), ("CCN", "CN"),
    ("HDSW", "HK"), ("HDDR", "HK"),
    ("JYSOA", "JP"),
    ("SDSOA", "SG"),
    ("THBOS", "TH"),
    ("IHN", "ID"),
    ("IRN", "IN"),
    ("MRN", "MY"),
    ("NTN", "TW"),
    ("PPN", "PH"),
)

_INDEX_PREFIX_COUNTRY: tuple[tuple[str, str], ...] = (
    # United States (equities, vol, rates, credit, macro, COT)
    ("SPX", "US"), ("NDX", "US"), ("INDU", "US"), ("RTY", "US"), ("ES1", "US"),
    ("SOX", "US"), ("VIX", "US"), ("MOVE", "US"), ("OVX", "US"), ("GVZ", "US"),
    ("CVIX", "US"), ("DXY", "US"), ("USGG", "US"), ("US000", "US"), ("SOFR", "US"),
    ("DFF", "US"), ("FDTR", "US"), ("FEDL", "US"), ("LF98", "US"), ("I38220US", "US"),
    (".US", "US"), ("CRK321", "US"), ("CPI", "US"), ("CPUPX", "US"), ("PCE", "US"),
    ("USGDP", "US"), ("USURTOT", "US"), ("IMM0", "US"), ("CFTC", "US"), ("C 1", "US"),
    ("CMCPCORE", "US"), ("USD-IRS", "US"), ("ASIADOLR", "US"),
    # Europe / UK
    ("SX5E", "ECB"), ("V2X", "ECB"), ("ESTRON", "ECB"), ("EUR00", "ECB"),
    ("ECCPEMUM", "ECB"), ("EUR-IRS", "ECB"),
    ("DAX", "DE"), ("GRCP2HMM", "DE"),
    ("CAC", "FR"),
    ("AEX", "NL"),
    ("FTSEMIB", "IT"),
    ("IBEX", "ES"),
    ("SMI", "CH"),
    ("OMX", "SE"),
    ("UKX", "GB"), ("UKRPCJMR", "GB"), ("EFBF3M", "GB"),
    ("GSPT2Y", "PT"),
    # Asia-Pacific
    ("NKY", "JP"), ("TPX", "JP"), ("GDGCAFJP", "JP"), ("JPY-IRS", "JP"), ("JYGG", "JP"),
    ("KOSPI", "KR"), ("KOSDAQ", "KR"), ("GVSK", "KR"), ("KOCPI", "KR"),
    ("KTBBOND", "KR"), ("GDGCAKRA", "KR"), ("EQUITY.KOREA", "KR"),
    ("SHCOMP", "CN"), ("SZCOMP", "CN"), ("SHSZ", "CN"), ("CSI", "CN"),
    ("CNRR", "CN"), ("CNYMUSD", "CN"), ("FCCNYFIX", "CN"), ("XIN9I", "CN"),
    (".CHGOLD", "CN"), (".SCNB", "CN"), (".SCSB", "CN"),
    ("HSI", "HK"), ("HSCEI", "HK"), ("HSTECH", "HK"), ("HI1", "HK"),
    ("HIA", "HK"), ("HIHD", "HK"), ("HKDI", "HK"), ("HKTURN", "HK"),
    ("STI", "SG"), ("SICPIMOM", "SG"),
    ("AS51", "AU"), ("ASX200", "AU"), ("BBSW", "AU"), ("TDMIMOM", "AU"),
    ("TWSE", "TW"),
    ("SENSEX", "IN"), ("NIFTY", "IN"), ("GIND", "IN"), ("IN00", "IN"),
    ("CCIL", "IN"), ("MKTI", "IN"), ("IMSF", "IN"),
    ("KLCI", "MY"),
    ("JCI", "ID"),
    ("SET", "TH"), ("THB2Y", "TH"),
    ("PSEI", "PH"),
)

_COMDTY_GB_PREFIXES: tuple[str, ...] = (
    "CO", "QS", "LA", "LL", "LN", "LP", "LT", "LX", "LMA", "LMC", "SF",
)
_COMDTY_DE_PREFIXES: tuple[str, ...] = ("RX", "OE", "DU")


@lru_cache(maxsize=256)
def _resolve_holiday_dates(market_code: str, start_year: int, end_year: int) -> tuple[pd.Timestamp, ...]:
    """Return cached holiday timestamps for a country or financial exchange code."""
    years = range(start_year, end_year + 1)
    dates: set[pd.Timestamp] = set()
    try:
        if market_code == "US":
            dates.update(pd.Timestamp(d) for d in financial_holidays("NYSE", years=years).keys())
            dates.update(pd.Timestamp(d) for d in country_holidays("US", years=years).keys())
        elif market_code == "ECB":
            dates.update(pd.Timestamp(d) for d in financial_holidays("ECB", years=years).keys())
            dates.update(pd.Timestamp(d) for d in country_holidays("DE", years=years).keys())
        elif market_code == "JP":
            dates.update(pd.Timestamp(d) for d in financial_holidays("XJPX", years=years).keys())
            dates.update(pd.Timestamp(d) for d in country_holidays("JP", years=years).keys())
        elif market_code == "IN":
            for exch in ("XNSE", "XBOM"):
                try:
                    dates.update(pd.Timestamp(d) for d in financial_holidays(exch, years=years).keys())
                except Exception:
                    pass
            dates.update(pd.Timestamp(d) for d in country_holidays("IN", years=years).keys())
        else:
            dates.update(pd.Timestamp(d) for d in country_holidays(market_code, years=years).keys())
    except Exception:
        return ()
    return tuple(sorted(dates))


def _resolve_symbol_market(symbol: str) -> str | None:
    """Resolve a Bloomberg/DAO symbol to its primary holiday calendar code."""
    raw = str(symbol).strip()
    if not raw:
        return None
    upper = raw.upper()
    tokens = upper.split()

    # 1. Equities: "<TICKER> <EXCH> EQUITY" or "<TICKER> US"
    if len(tokens) >= 3 and tokens[-1] == "EQUITY":
        cc = _EQUITY_EXCHANGE_COUNTRY.get(tokens[-2])
        if cc is not None:
            return cc
    if len(tokens) == 2 and tokens[-1] in _EQUITY_EXCHANGE_COUNTRY:
        return _EQUITY_EXCHANGE_COUNTRY[tokens[-1]]

    # 2. Commodities & rates futures: "<ROOT><N> COMDTY"
    if tokens[-1] == "COMDTY":
        root = tokens[0]
        if any(root.startswith(p) and (len(root) == len(p) or root[len(p)].isdigit() or p in ("LMA", "LMC")) for p in _COMDTY_GB_PREFIXES):
            return "GB"
        if any(root.startswith(p) and (len(root) == len(p) or root[len(p)].isdigit()) for p in _COMDTY_DE_PREFIXES):
            return "DE"
        return "US"

    # 3. Currencies, FX forwards, FX vol, NDFs, IRS swaps: "<PAIR/ROOT> CURNCY"
    if tokens[-1] == "CURNCY":
        root = tokens[0]
        for prefix, cc in _SWAP_AND_NDF_PREFIX_COUNTRY:
            if root.startswith(prefix):
                return cc
        # 6-letter FX pair or vol/RR/BF ticker starting with two ISO codes (e.g. USDJPYV1M, EURUSD)
        if len(root) >= 6 and root[:3] in _ISO_CCY_COUNTRY and root[3:6] in _ISO_CCY_COUNTRY:
            c1, c2 = root[:3], root[3:6]
            # Prefer non-USD leg for local holiday awareness (USD crosses inherit local center holidays)
            if c1 == "USD" and c2 != "USD":
                return _ISO_CCY_COUNTRY[c2]
            if c2 == "USD" and c1 != "USD":
                return _ISO_CCY_COUNTRY[c1]
            return _ISO_CCY_COUNTRY[c1]
        # 3-letter currency root (e.g. JPY Curncy, CNH1M Curncy, EURV1M Curncy, AUD F043 Curncy)
        if len(root) >= 3 and root[:3] in _ISO_CCY_COUNTRY:
            return _ISO_CCY_COUNTRY[root[:3]]

    # 4. Indices, macro series, curve keys, and custom DAO identifiers
    for prefix, cc in _INDEX_PREFIX_COUNTRY:
        if upper.startswith(prefix):
            return cc

    return None


_GLOBAL_EOD_CLOSE_HOUR_UTC = 22


def _business_calendar(request: object, contract: object) -> Mapping[str, pd.DatetimeIndex]:
    """Return trading days per requested symbol, including supported local holidays."""
    start = getattr(request, "start", None)
    end = getattr(request, "end", None)
    if start is None or end is None:
        raise ValueError("history calendar requires request start and end dates")
    symbols = getattr(request, "symbols", ())
    if not isinstance(symbols, tuple):
        raise ValueError("history calendar requires request symbols")

    frequency = str(getattr(contract, "frequency", "business_daily") or "business_daily").lower()
    if frequency in {"monthly", "quarterly", "annual", "weekly"}:
        return {symbol: pd.DatetimeIndex(()) for symbol in symbols}

    from .watchdog import is_non_daily_symbol

    # Never expect today's EOD bar before the global close (22:00 UTC): cap the
    # calendar at yesterday so intraday dashboard requests do not raise false
    # MISSING_EXPECTED_OBSERVATION alerts. Historical ranges are untouched.
    utc_now = datetime.now(timezone.utc)
    effective_end = pd.Timestamp(end).date()
    if effective_end >= utc_now.date() and utc_now.hour < _GLOBAL_EOD_CLOSE_HOUR_UTC:
        effective_end = utc_now.date() - timedelta(days=1)
        if effective_end < pd.Timestamp(start).date():
            return {symbol: pd.DatetimeIndex(()) for symbol in symbols}

    weekdays = pd.bdate_range(start=start, end=effective_end)
    calendars: dict[str, pd.DatetimeIndex] = {}
    for symbol in symbols:
        if is_non_daily_symbol(symbol):
            calendars[symbol] = pd.DatetimeIndex(())
            continue
        market_holidays = _local_market_holidays(symbol, start, end)
        calendars[symbol] = weekdays.difference(market_holidays)
    return calendars


def _local_market_holidays(symbol: str, start: object, end: object) -> pd.DatetimeIndex:
    """Resolve holidays for known global equity, rates, FX, and commodity market calendars."""
    market_code = _resolve_symbol_market(symbol)
    if market_code is None:
        return pd.DatetimeIndex(())

    start_year = pd.Timestamp(start).year
    end_year = pd.Timestamp(end).year
    hols = _resolve_holiday_dates(market_code, start_year, end_year)
    return pd.DatetimeIndex(hols)



def _required_environment_value(values: Mapping[str, str], name: str) -> str:
    value = _optional_environment_value(values, name)
    if value is None:
        raise DataAccessConfigurationError(f"{name} must be configured")
    return value


def _optional_environment_value(values: Mapping[str, str], name: str) -> str | None:
    value = values.get(name)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise DataAccessConfigurationError(f"{name} must be a non-empty string when configured")
    return value.strip()


def _optional_positive_integer(values: Mapping[str, str], name: str, default: int) -> int:
    value = _optional_environment_value(values, name)
    if value is None:
        return default
    try:
        parsed = int(value)
    except ValueError as exc:
        raise DataAccessConfigurationError(f"{name} must be an integer") from exc
    if parsed < 1:
        raise DataAccessConfigurationError(f"{name} must be a positive integer")
    return parsed


def _optional_nonnegative_integer(values: Mapping[str, str], name: str, default: int) -> int:
    value = _optional_environment_value(values, name)
    if value is None:
        return default
    try:
        parsed = int(value)
    except ValueError as exc:
        raise DataAccessConfigurationError(f"{name} must be an integer") from exc
    if parsed < 0:
        raise DataAccessConfigurationError(f"{name} must be a non-negative integer")
    return parsed


__all__ = ["UnifiedDAOSettings", "build_components", "build_default_components"]
