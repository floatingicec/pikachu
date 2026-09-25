"""Deferred composition for the default unified data-access object."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Mapping

from holidays import country_holidays
import pandas as pd

from .admin import AdminService, SQLAdminRepository
from .contracts import DatasetRegistry
from .curve_snapshots import CurveSnapshotRefreshService
from .datasets import DatasetService, SQLDatasetRepository
from .facade import DAOComponents, DataAccessConfigurationError
from .providers import BloombergProvider, KRXProvider, PublicMarketProvider, WindProvider
from .quality import AlertManager, QualityEngine
from .query import QueryCoordinator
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
        alert_manager = AlertManager()
        providers = {
            "bloomberg": BloombergProvider(),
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
        )
        admin = AdminService(
            store=admin_store,
            alerts=alert_manager,
            query=query,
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


def _business_calendar(request: object, contract: object) -> Mapping[str, pd.DatetimeIndex]:
    """Return trading days per requested symbol, including supported local holidays."""
    start = getattr(request, "start", None)
    end = getattr(request, "end", None)
    if start is None or end is None:
        raise ValueError("history calendar requires request start and end dates")
    weekdays = pd.bdate_range(start=start, end=end)
    symbols = getattr(request, "symbols", ())
    if not isinstance(symbols, tuple):
        raise ValueError("history calendar requires request symbols")

    calendars: dict[str, pd.DatetimeIndex] = {}
    for symbol in symbols:
        market_holidays = _local_market_holidays(symbol, start, end)
        calendars[symbol] = weekdays.difference(market_holidays)
    return calendars


def _local_market_holidays(symbol: str, start: object, end: object) -> pd.DatetimeIndex:
    """Resolve holidays for known G3 and Asian market calendars.

    Bloomberg currency tickers are used as the primary key. Equity index
    tickers (e.g. 'NKY Index') and rate tickers (e.g. 'JYGG10YR Index') are
    mapped by prefix/suffix patterns.
    """
    # Map from ticker patterns → `holidays` country code (ISO 3166-1 alpha-2)
    _TICKER_COUNTRY: dict[str, str] = {
        # FX spot / NDF
        "JPY Curncy": "JP",  "USDJPY Curncy": "JP",
        "KRW Curncy": "KR",  "USDKRW Curncy": "KR",
        "CNY Curncy": "CN",  "CNH Curncy": "CN",  "USDCNY Curncy": "CN",  "USDCNH Curncy": "CN",
        "HKD Curncy": "HK",  "USDHKD Curncy": "HK",
        "SGD Curncy": "SG",  "USDSGD Curncy": "SG",
        "AUD Curncy": "AU",  "AUDUSD Curncy": "AU",
        "TWD Curncy": "TW",  "USDTWD Curncy": "TW",
        "INR Curncy": "IN",  "USDINR Curncy": "IN",
        "MYR Curncy": "MY",  "USDMYR Curncy": "MY",
        "IDR Curncy": "ID",  "USDIDR Curncy": "ID",
        "THB Curncy": "TH",  "USDTHB Curncy": "TH",
        "PHP Curncy": "PH",  "USDPHP Curncy": "PH",
        "VND Curncy": "VN",  "USDVND Curncy": "VN",
    }
    # Equity index prefix → country
    _PREFIX_COUNTRY: list[tuple[str, str]] = [
        ("NKY",    "JP"), ("TPX",    "JP"),
        ("KOSPI",  "KR"), ("KOSDAQ", "KR"),
        ("SHCOMP", "CN"), ("SZCOMP", "CN"), ("CSI",    "CN"),
        ("HSI",    "HK"), ("HSCEI",  "HK"),
        ("STI",    "SG"),
        ("AS51",   "AU"),  # ASX 200
        ("TWSE",   "TW"),
        ("SENSEX", "IN"), ("NIFTY",  "IN"),
        ("KLCI",   "MY"),
        ("JCI",    "ID"),
        ("SET",    "TH"),
        ("PSEI",   "PH"),
    ]

    country = _TICKER_COUNTRY.get(symbol)
    if country is None:
        sym_upper = symbol.upper()
        for prefix, cc in _PREFIX_COUNTRY:
            if sym_upper.startswith(prefix):
                country = cc
                break

    if country is None:
        return pd.DatetimeIndex(())

    start_year = pd.Timestamp(start).year
    end_year = pd.Timestamp(end).year
    try:
        hols = country_holidays(country, years=range(start_year, end_year + 1))
        return pd.DatetimeIndex(hols.keys())
    except Exception:
        # Graceful fallback: unknown or unsupported country
        return pd.DatetimeIndex(())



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
