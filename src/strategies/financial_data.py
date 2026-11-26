"""
Financial Data Infrastructure - Entity-Repository-View Architecture

A clean architecture for financial variables with:
- Entity Layer: Pure data classes with type hints
- Repository Layer: Data access abstraction (Bloomberg, SQL, Wind, CSV)
- Cache Layer: TTL-based caching with lazy loading
- Feature Layer: Computed features with dependency tracking

Usage:
    from financial_data import FinancialVariable, BloombergRepo, SQLRepo
    
    # Load data
    var = FinancialVariable("USD_CNH", repository=BloombergRepo())
    var.load()
    
    # Compute features
    var.feat("SMA20")
    var.feat("returns")
    
    # Access
    print(var.data.tail())
"""

import pandas as pd
import numpy as np
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, date
from typing import Optional, List, Dict, Any, Tuple, Union, Protocol, TypeVar, Generic
from abc import ABC, abstractmethod
from enum import Enum
import hashlib
import pickle
import threading
import warnings
from functools import lru_cache
import re

from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy

logger = logging.getLogger(__name__)


# =============================================================================
# Entity Layer - Pure Data Classes
# =============================================================================

class AssetClass(Enum):
    FX = "fx"
    RATES = "rates"
    EQUITY = "equity"
    COMMODITY = "commodity"
    CRYPTO = "crypto"
    CREDIT = "credit"


class DataSource(Enum):
    BLOOMBERG = "bloomberg"
    WIND = "wind"
    SQL = "sql"
    CSV = "csv"
    BQL = "bql"
    SAMPLE = "sample"


@dataclass(frozen=True)
class Ticker:
    """Immutable ticker identifier"""
    symbol: str
    asset_class: AssetClass
    source: DataSource = DataSource.BLOOMBERG
    
    def __str__(self) -> str:
        return self.symbol
    
    @property
    def cache_key(self) -> str:
        return f"{self.source.value}:{self.symbol}"


@dataclass
class OHLCVData:
    """OHLCV price data"""
    open: pd.Series
    high: pd.Series
    low: pd.Series
    close: pd.Series
    volume: pd.Series
    index: pd.DatetimeIndex
    
    @classmethod
    def from_dataframe(cls, df: pd.DataFrame) -> "OHLCVData":
        """Create from DataFrame with standard columns"""
        return cls(
            open=df.get("open", df.get("Open", df.iloc[:,0])),
            high=df.get("high", df.get("High", df.iloc[:,1])),
            low=df.get("low", df.get("Low", df.iloc[:,2])),
            close=df.get("close", df.get("Close", df.iloc[:,3])),
            volume=df.get("volume", df.get("Volume", df.iloc[:,4])),
            index=df.index
        )
    
    def to_dataframe(self) -> pd.DataFrame:
        return pd.DataFrame({
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume
        }, index=self.index)


@dataclass
class TimeSeries:
    """Generic time series container"""
    values: pd.Series
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    @property
    def last_value(self) -> Optional[float]:
        return self.values.dropna().iloc[-1] if len(self.values.dropna()) > 0 else None
    
    @property
    def first_value(self) -> Optional[float]:
        return self.values.dropna().iloc[0] if len(self.values.dropna()) > 0 else None
    
    @property
    def date_range(self) -> Tuple[datetime, datetime]:
        return (self.values.index[0], self.values.index[-1])


@dataclass
class FeatureResult:
    """Result of a feature computation"""
    name: str
    values: pd.Series
    dependencies: List[str] = field(default_factory=list)
    computation_time_ms: float = 0.0
    
    def to_series(self) -> pd.Series:
        return self.values.copy()


# =============================================================================
# Repository Layer - Data Access Abstraction
# =============================================================================

class DataRepository(ABC):
    """Abstract base class for data repositories"""
    
    @abstractmethod
    def fetch(self, ticker: Ticker, start: datetime, end: datetime, 
              period: str = "D") -> pd.DataFrame:
        """Fetch time series data"""
        pass
    
    @abstractmethod
    def fetch_field(self, ticker: Ticker, field: str, 
                    start: datetime, end: datetime, period: str = "D") -> pd.Series:
        """Fetch a specific field"""
        pass
    
    @abstractmethod
    def is_available(self, ticker: Ticker) -> bool:
        """Check if ticker is available in this repository"""
        pass


class UnifiedDAORepository(DataRepository):
    """Canonical repository backed only by the public unified unified_dao."""

    _OHLCV_FIELDS = (
        "open_price",
        "high_price",
        "low_price",
        "close_price",
        "volume",
    )
    _OUTPUT_NAMES = {
        "open_price": "open",
        "high_price": "high",
        "low_price": "low",
        "close_price": "close",
        "volume": "volume",
    }
    _FIELD_ALIASES = {
        "open": "open_price",
        "px_open": "open_price",
        "open_price": "open_price",
        "high": "high_price",
        "px_high": "high_price",
        "high_price": "high_price",
        "low": "low_price",
        "px_low": "low_price",
        "low_price": "low_price",
        "close": "close_price",
        "last": "close_price",
        "px_last": "close_price",
        "close_price": "close_price",
        "volume": "volume",
        "px_volume": "volume",
    }

    def __init__(self, *, data_access=dao):
        self._dao = data_access
        self._unified_dao = getattr(data_access, "_unified_dao", data_access)

    def fetch(
        self,
        ticker: Ticker,
        start: datetime,
        end: datetime,
        period: str = "D",
    ) -> pd.DataFrame:
        self._require_daily(period)
        frame = self._unified_dao.market.history(
            symbols=(ticker.symbol,),
            start=start,
            end=end,
            fields=self._OHLCV_FIELDS,
            policy=AccessPolicy.ANALYSIS,
        ).require_usable()
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            raise RuntimeError(
                f"Canonical OHLCV history is empty for {ticker.symbol}"
            )
        try:
            symbol_frame = frame.xs(
                ticker.symbol,
                axis=1,
                level="symbol",
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError(
                f"Canonical OHLCV history is malformed for {ticker.symbol}"
            ) from exc
        missing = [
            field for field in self._OHLCV_FIELDS
            if field not in symbol_frame.columns
        ]
        if missing:
            raise RuntimeError(
                f"Canonical OHLCV history is incomplete for {ticker.symbol}: "
                + ", ".join(missing)
            )
        values = (
            symbol_frame.loc[:, self._OHLCV_FIELDS]
            .apply(pd.to_numeric, errors="coerce")
            .rename(columns=self._OUTPUT_NAMES)
            .sort_index()
            .dropna()
        )
        if values.empty:
            raise RuntimeError(
                f"Canonical OHLCV history has no complete rows for {ticker.symbol}"
            )
        values.index = pd.to_datetime(values.index)
        return values

    def fetch_field(
        self,
        ticker: Ticker,
        field: str,
        start: datetime,
        end: datetime,
        period: str = "D",
    ) -> pd.Series:
        self._require_daily(period)
        try:
            canonical_field = self._FIELD_ALIASES[field.strip().lower()]
        except KeyError as exc:
            raise ValueError(f"Unsupported canonical market field: {field}") from exc
        frame = self._unified_dao.market.history(
            symbols=(ticker.symbol,),
            start=start,
            end=end,
            fields=(canonical_field,),
            policy=AccessPolicy.ANALYSIS,
        ).require_usable()
        if (
            not isinstance(frame, pd.DataFrame)
            or frame.empty
            or ticker.symbol not in frame.columns
        ):
            raise RuntimeError(
                f"Canonical {canonical_field} history is unavailable for "
                f"{ticker.symbol}"
            )
        series = pd.to_numeric(
            frame[ticker.symbol],
            errors="coerce",
        ).dropna().sort_index()
        if series.empty:
            raise RuntimeError(
                f"Canonical {canonical_field} history is empty for {ticker.symbol}"
            )
        series.index = pd.to_datetime(series.index)
        series.name = self._OUTPUT_NAMES[canonical_field]
        return series

    def is_available(self, ticker: Ticker) -> bool:
        return bool(ticker.symbol.strip())

    @staticmethod
    def _require_daily(period: str) -> None:
        if period.strip().upper() not in {"D", "1D", "DAILY"}:
            raise ValueError(
                f"UnifiedDAORepository supports daily history, not {period!r}"
            )


class BloombergRepository(UnifiedDAORepository):
    """Compatibility name; all access is governed by the unified unified_dao."""

    def __init__(self, cache_dir: str = None, *, data_access=dao):
        self.cache_dir = cache_dir
        super().__init__(data_access=data_access)


class SQLRepository(UnifiedDAORepository):
    """Compatibility name; all access is governed by the unified unified_dao."""

    def __init__(self, connection_string: str = None, *, data_access=dao):
        self.connection_string = connection_string
        super().__init__(data_access=data_access)


class CSVRepository(UnifiedDAORepository):
    """Compatibility name; local files must first be ingested into the unified_dao."""

    def __init__(self, base_path: str = "./csv", *, data_access=dao):
        self.base_path = base_path
        super().__init__(data_access=data_access)


class CompositeRepository(DataRepository):
    """Composite repository that tries multiple sources in order"""
    
    def __init__(self, repositories: List[DataRepository], use_cache: bool = True):
        self.repositories = repositories
        self.use_cache = use_cache
        self._cache: Dict[str, pd.DataFrame] = {}
        self._cache_times: Dict[str, datetime] = {}
        self._cache_ttl = timedelta(minutes=15)
    
    def fetch(self, ticker: Ticker, start: datetime, end: datetime,
              period: str = "D") -> pd.DataFrame:
        """Try each repository until one succeeds"""
        cache_key = f"{ticker.cache_key}:{start}:{end}:{period}"
        
        if self.use_cache and cache_key in self._cache:
            if datetime.now() - self._cache_times[cache_key] < self._cache_ttl:
                return self._cache[cache_key]
        
        for repo in self.repositories:
            if repo.is_available(ticker):
                df = repo.fetch(ticker, start, end, period)
                if not df.empty:
                    if self.use_cache:
                        self._cache[cache_key] = df
                        self._cache_times[cache_key] = datetime.now()
                    return df
        
        return pd.DataFrame()
    
    def fetch_field(self, ticker: Ticker, field: str,
                    start: datetime, end: datetime, period: str = "D") -> pd.Series:
        """Try each repository until one succeeds"""
        for repo in self.repositories:
            if repo.is_available(ticker):
                series = repo.fetch_field(ticker, field, start, end, period)
                if not series.empty:
                    return series
        return pd.Series()
    
    def is_available(self, ticker: Ticker) -> bool:
        return any(repo.is_available(ticker) for repo in self.repositories)
    
    def clear_cache(self):
        self._cache.clear()
        self._cache_times.clear()


# =============================================================================
# Cache Layer - TTL-based with Lazy Loading
# =============================================================================

class FeatureCache:
    """Thread-safe feature cache with TTL"""
    
    def __init__(self, max_size: int = 1000, default_ttl_minutes: int = 60):
        self._cache: Dict[str, Tuple[pd.Series, datetime]] = {}
        self._lock = threading.RLock()
        self.max_size = max_size
        self.default_ttl = timedelta(minutes=default_ttl_minutes)
    
    def _make_key(self, entity_id: str, feature_name: str, params: Tuple) -> str:
        """Generate cache key"""
        key_str = f"{entity_id}:{feature_name}:{params}"
        return hashlib.md5(key_str.encode()).hexdigest()
    
    def get(self, entity_id: str, feature_name: str, 
            params: Tuple = ()) -> Optional[pd.Series]:
        """Get cached feature if not expired"""
        key = self._make_key(entity_id, feature_name, params)
        with self._lock:
            if key in self._cache:
                value, cached_time = self._cache[key]
                if datetime.now() - cached_time < self.default_ttl:
                    return value.copy()
                else:
                    del self._cache[key]
        return None
    
    def set(self, entity_id: str, feature_name: str,
            params: Tuple, value: pd.Series):
        """Cache a feature value"""
        key = self._make_key(entity_id, feature_name, params)
        with self._lock:
            if len(self._cache) >= self.max_size:
                oldest_key = min(self._cache.keys(), 
                               key=lambda k: self._cache[k][1])
                del self._cache[oldest_key]
            self._cache[key] = (value.copy(), datetime.now())
    
    def invalidate(self, entity_id: str = None):
        """Invalidate cache for entity or all"""
        with self._lock:
            if entity_id is None:
                self._cache.clear()
            else:
                keys_to_delete = [k for k in self._cache.keys() 
                                if k.startswith(entity_id)]
                for k in keys_to_delete:
                    del self._cache[k]
    
    def size(self) -> int:
        return len(self._cache)


# Global feature cache instance
_global_feature_cache = FeatureCache()


# =============================================================================
# Feature Registry - Computed Features
# =============================================================================

class FeatureRegistry:
    """Registry for feature computation functions"""
    
    _instance = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._features = {}
            cls._instance._lock = threading.RLock()
        return cls._instance
    
    def register(self, name: str, func, dependencies: List[str] = None):
        """Register a feature computation function"""
        with self._lock:
            self._features[name] = {
                "func": func,
                "dependencies": dependencies or []
            }
    
    def get(self, name: str) -> Optional[Dict]:
        return self._features.get(name)
    
    def list_features(self) -> List[str]:
        return list(self._features.keys())
    
    def compute(self, name: str, data: pd.DataFrame, 
                params: Tuple = (), **kwargs) -> Optional[pd.Series]:
        """Compute a feature"""
        if name not in self._features:
            warnings.warn(f"Feature '{name}' not registered")
            return None
        
        info = self._features[name]
        try:
            result = info["func"](data, *params, **kwargs)
            return result
        except Exception as e:
            warnings.warn(f"Feature computation error for '{name}': {e}")
            return None


# Register default features
def _register_default_features():
    registry = FeatureRegistry()
    
    # Simple features
    registry.register("close", lambda df, **k: df["close"])
    registry.register("returns", lambda df, period=1, **k: df["close"].pct_change(period).round(4))
    registry.register("log_returns", lambda df, **k: np.log(df["close"]/df["close"].shift(1)).round(4))
    registry.register("diff", lambda df, period=1, **k: df["close"].diff(period).round(4))
    
    # Rolling features
    registry.register("sma", lambda df, window=20, **k: df["close"].rolling(window).mean().round(4),
                     dependencies=["close"])
    registry.register("ema", lambda df, window=20, **k: df["close"].ewm(span=window).mean().round(4),
                     dependencies=["close"])
    registry.register("stddev", lambda df, window=20, **k: df["close"].rolling(window).std().round(4),
                     dependencies=["close"])
    
    # Z-score
    registry.register("zscore", lambda df, window=20, **k: (
        (df["close"] - df["close"].rolling(window).mean()) / 
        df["close"].rolling(window).std()
    ).round(4), dependencies=["close"])
    
    # Momentum
    registry.register("momentum", lambda df, window=10, **k: df["close"].pct_change(window).round(4),
                     dependencies=["close"])
    registry.register("roc", lambda df, window=10, **k: (
        (df["close"] - df["close"].shift(window)) / df["close"].shift(window) * 100
    ).round(4), dependencies=["close"])
    
    # Bollinger Bands
    registry.register("bb_upper", lambda df, window=20, num_std=2, **k: 
                     df["close"].rolling(window).mean() + num_std * df["close"].rolling(window).std(),
                     dependencies=["close"])
    registry.register("bb_lower", lambda df, window=20, num_std=2, **k: 
                     df["close"].rolling(window).mean() - num_std * df["close"].rolling(window).std(),
                     dependencies=["close"])


# =============================================================================
# Financial Variable Entity
# =============================================================================

class FinancialVariable:
    """
    Main entity class for financial time series.
    
    Follows Entity-Repository-View pattern:
    - Entity: Pure data holder (data, features)
    - Repository: Data loading abstraction
    - View: Cached/lazy access to computed features
    """
    
    def __init__(
        self,
        symbol: str,
        asset_class: AssetClass = AssetClass.FX,
        repository: DataRepository = None,
        cache: FeatureCache = None,
        period: str = "D",
        days: int = 730
    ):
        self.symbol = symbol
        self.asset_class = asset_class
        self.ticker = Ticker(symbol=symbol, asset_class=asset_class)
        self.repository = repository or UnifiedDAORepository()
        self.cache = cache or _global_feature_cache
        self.period = period
        self.days = days
        
        # Data storage
        self._raw_data: pd.DataFrame = pd.DataFrame()
        self._features: Dict[str, pd.Series] = {}
        self._metadata: Dict[str, Any] = {}
        
        # Time range
        self.end_time = datetime.now()
        self.start_time = self.end_time - timedelta(days=days)
        
        # State
        self._is_loaded = False
        self._is_modified = False
    
    @property
    def data(self) -> pd.DataFrame:
        """Get raw price data"""
        return self._raw_data
    
    @property
    def close(self) -> pd.Series:
        """Get close price series"""
        return self._raw_data.get("close", pd.Series())
    
    @property
    def is_loaded(self) -> bool:
        return self._is_loaded
    
    def load(self, start: datetime = None, end: datetime = None) -> "FinancialVariable":
        """Load data from repository"""
        if start is not None:
            self.start_time = start
        if end is not None:
            self.end_time = end
        
        self._raw_data = self.repository.fetch(
            self.ticker, self.start_time, self.end_time, self.period
        )
        
        if not self._raw_data.empty:
            self._normalize_columns()
            self._is_loaded = True
            # Invalidate cache on new data load
            self.cache.invalidate(str(id(self)))
        
        return self
    
    def _normalize_columns(self):
        """Normalize column names to lowercase"""
        if not self._raw_data.empty:
            self._raw_data.columns = [c.lower() for c in self._raw_data.columns]
    
    def feat(self, feature_spec: str, *args, **kwargs) -> pd.Series:
        """
        Compute or retrieve a feature.
        
        Syntax:
            var.feat("SMA20") - 20-day SMA
            var.feat("returns", period=5) - 5-day returns
            var.feat("close") - raw close price
        """
        # Parse feature specification
        feature_name, params = self._parse_feature_spec(feature_spec)
        
        # Check cache first
        cache_key = (feature_name, params, tuple(sorted(kwargs.items())))
        cached = self.cache.get(str(id(self)), feature_name, (params, tuple(sorted(kwargs.items()))))
        if cached is not None:
            return cached
        
        # Compute feature
        if not self._is_loaded:
            self.load()
        
        registry = FeatureRegistry()
        result = registry.compute(feature_name, self._raw_data, params, **kwargs)
        
        if result is not None and not result.empty:
            # Handle parameter suffix (e.g., SMA20 -> feature="sma", params=(20,))
            display_name = feature_spec if args or kwargs else feature_name
            self._features[display_name] = result
            self.cache.set(str(id(self)), feature_name, 
                          (params, tuple(sorted(kwargs.items()))), result)
            return result
        
        return pd.Series()
    
    def _parse_feature_spec(self, spec: str) -> Tuple[str, Tuple]:
        """Parse feature specification like 'SMA20' -> ('sma', (20,))"""
        match = re.match(r'^([a-zA-Z]+)(\d*)$', spec)
        if match:
            feature = match.group(1).lower()
            params = (int(match.group(2)),) if match.group(2) else ()
            return feature, params
        return spec.lower(), ()
    
    def feat_names(self) -> List[str]:
        """List available feature names"""
        return list(self._features.keys())
    
    def last_value(self, feature: str = None) -> Optional[float]:
        """Get last value of feature or close price"""
        if feature:
            if feature in self._features:
                return self._features[feature].dropna().iloc[-1] if len(self._features[feature].dropna()) > 0 else None
            series = self.feat(feature)
            return series.dropna().iloc[-1] if len(series.dropna()) > 0 else None
        return self.close.dropna().iloc[-1] if len(self.close.dropna()) > 0 else None
    
    def update(self) -> "FinancialVariable":
        """Refresh data from repository"""
        self.end_time = datetime.now()
        return self.load()
    
    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dictionary"""
        return {
            "symbol": self.symbol,
            "asset_class": self.asset_class.value,
            "period": self.period,
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat(),
            "rows": len(self._raw_data),
            "features": list(self._features.keys()),
            "last_close": self.last_value()
        }
    
    def summary(self) -> pd.DataFrame:
        """Get summary statistics"""
        if self._raw_data.empty:
            return pd.DataFrame()
        return self._raw_data.describe()
    
    def __repr__(self) -> str:
        loaded = "loaded" if self._is_loaded else "not loaded"
        rows = len(self._raw_data)
        last = self.last_value()
        return f"FinancialVariable({self.symbol}, {self.period}, {rows} rows, last={last:.4f}, {loaded})"


# =============================================================================
# Variable Container - Portfolio/Universe of Variables
# =============================================================================

class VariableContainer:
    """
    Container for managing multiple financial variables.
    Provides batch operations and cross-sectional access.
    """
    
    def __init__(self):
        self._variables: Dict[str, FinancialVariable] = {}
        self._lock = threading.RLock()
    
    def add(self, symbol: str, asset_class: AssetClass = AssetClass.FX,
            repository: DataRepository = None, **kwargs) -> FinancialVariable:
        """Add a variable to the container"""
        with self._lock:
            var = FinancialVariable(symbol, asset_class, repository, **kwargs)
            self._variables[symbol] = var
            return var
    
    def get(self, symbol: str) -> Optional[FinancialVariable]:
        """Get a variable by symbol"""
        return self._variables.get(symbol)
    
    def load_all(self, symbols: List[str] = None) -> "VariableContainer":
        """Load all or specified variables"""
        symbols = symbols or list(self._variables.keys())
        for symbol in symbols:
            var = self._variables.get(symbol)
            if var and not var.is_loaded:
                var.load()
        return self
    
    def load_parallel(self, symbols: List[str] = None, max_workers: int = 4):
        """Load variables in parallel"""
        import concurrent.futures
        
        symbols = symbols or list(self._variables.keys())
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(self._variables[s].load): s 
                for s in symbols if s in self._variables
            }
            for future in concurrent.futures.as_completed(futures):
                symbol = futures[future]
                try:
                    future.result()
                except Exception as e:
                    warnings.warn(f"Error loading {symbol}: {e}")
        return self
    
    def get_prices(self, symbols: List[str] = None) -> pd.DataFrame:
        """Get close prices for all variables as DataFrame"""
        symbols = symbols or list(self._variables.keys())
        data = {}
        for symbol in symbols:
            var = self._variables.get(symbol)
            if var and var.is_loaded:
                data[symbol] = var.close
        return pd.DataFrame(data)
    
    def get_returns(self, symbols: List[str] = None) -> pd.DataFrame:
        """Get returns for all variables"""
        prices = self.get_prices(symbols)
        return prices.pct_change()
    
    def correlation_matrix(self, symbols: List[str] = None) -> pd.DataFrame:
        """Compute return correlation matrix"""
        returns = self.get_returns(symbols)
        return returns.corr()
    
    def __len__(self) -> int:
        return len(self._variables)
    
    def __contains__(self, symbol: str) -> bool:
        return symbol in self._variables
    
    def __getitem__(self, symbol: str) -> FinancialVariable:
        return self._variables[symbol]
    
    def symbols(self) -> List[str]:
        return list(self._variables.keys())


# =============================================================================
# Initialize Default Features
# =============================================================================

_register_default_features()


# =============================================================================
# Example Usage
# =============================================================================

if __name__ == "__main__":
    # Example usage
    
    # Create repository
    repo = UnifiedDAORepository()
    
    # Create variable
    var = FinancialVariable(
        symbol="USD_CNH",
        asset_class=AssetClass.FX,
        repository=repo,
        period="D",
        days=365
    )
    
    # Load and compute features
    var.load()
    var.feat("SMA20")
    var.feat("returns", period=5)
    var.feat("zscore", window=30)
    
    print(var)
    print(f"Last close: {var.last_value()}")
    print(f"Features: {var.feat_names()}")
    
    # Create container for multiple variables
    container = VariableContainer()
    container.add("USD_CNH", AssetClass.FX)
    container.add("EUR_USD", AssetClass.FX)
    container.add("US10Y_bps", AssetClass.RATES)
    
    # Load all in parallel
    container.load_parallel()
    
    # Get correlation matrix
    corr = container.correlation_matrix()
    print(corr)

