# -*- coding: utf-8 -*-
"""Backtest data container backed by the unified unified_dao."""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta, timezone
from enum import Enum
import inspect
from typing import Optional, Dict, List, Union
import warnings
from pathlib import Path

from src.core.cfg_base import agg_dict, default_csv_path
from src.data import dao, unified_dao
from src.data.access.context import get_current_context
from src.data.access.storage.intraday_parquet import (
    IntradayBarStore,
    is_intraday_period,
    normalize_bar_size,
)
from src.data.access.types import AccessPolicy
from src.backtest.pit_clock import (
    DecisionClock,
    align_cross_tz_panel,
    infer_market_close,
)


_OHLCV_FIELDS = ("open_price", "high_price", "low_price", "close_price", "volume")


class DataSource(Enum):
    """Data source types"""
    BLOOMBERG = "bloomberg"
    SQL = "sql"
    WIND = "wind"
    CSV = "csv"
    DATAFRAME = "dataframe"
    YFINANCE = "yfinance"


class OHLCVColumns:
    """Standard OHLCV column names"""
    DATETIME = 'datetime'
    OPEN = 'open_price'
    HIGH = 'high_price'
    LOW = 'low_price'
    CLOSE = 'close_price'
    VOLUME = 'volume'
    OPEN_INTEREST = 'open_interest'


def _flatten_and_sanitize_symbols(symbols: object) -> list[str]:
    """Ensure symbols is a flat list of non-empty strings."""
    if symbols is None:
        return []
    if isinstance(symbols, str):
        return [symbols.strip()] if symbols.strip() else []
    result = []
    if isinstance(symbols, (list, tuple, set)):
        for item in symbols:
            if isinstance(item, (list, tuple, set)):
                result.extend(_flatten_and_sanitize_symbols(item))
            elif item is not None and str(item).strip():
                result.append(str(item).strip())
    else:
        s = str(symbols).strip()
        if s:
            result.append(s)
    return list(dict.fromkeys(result))


def _resolve_utc_cutoff(
    end_date: Union[str, datetime, None],
    simulation_date: Optional[datetime],
    knowledge_cutoff: Optional[datetime],
    snapshot_id: Optional[str],
) -> Optional[datetime]:
    """Derive a timezone-aware UTC PIT cutoff unless pinned by snapshot_id."""
    if knowledge_cutoff is not None:
        return (
            knowledge_cutoff.replace(tzinfo=timezone.utc)
            if knowledge_cutoff.tzinfo is None or knowledge_cutoff.utcoffset() is None
            else knowledge_cutoff.astimezone(timezone.utc)
        )
    if snapshot_id is not None:
        return None
    if simulation_date is not None:
        if isinstance(simulation_date, datetime) and (
            simulation_date.hour
            or simulation_date.minute
            or simulation_date.second
            or simulation_date.tzinfo is not None
        ):
            return (
                simulation_date.replace(tzinfo=timezone.utc)
                if simulation_date.tzinfo is None
                else simulation_date.astimezone(timezone.utc)
            )
        d = pd.to_datetime(simulation_date).date()
        return datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=timezone.utc)
    if end_date is not None:
        d = pd.to_datetime(end_date).date()
        return datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=timezone.utc)
    return None


def _invoke_market_history(market_api: object, kwargs: dict[str, object]) -> object:
    """Invoke ``market.history`` while preserving compatibility with narrow signatures."""
    history_fn = getattr(market_api, "history")
    try:
        return history_fn(**kwargs)
    except TypeError:
        params = inspect.signature(history_fn).parameters
        if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
            raise
        filtered = {k: v for k, v in kwargs.items() if k in params}
        return history_fn(**filtered)


def _extract_symbol_frame(frame: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """Extract per-symbol OHLCV (or close-only) frame from wide or MultiIndex history."""
    if isinstance(frame.columns, pd.MultiIndex):
        symbol_df = frame[symbol].copy()
        keep_cols = [
            col
            for col in symbol_df.columns
            if col == OHLCVColumns.CLOSE or not symbol_df[col].isna().all()
        ]
        return symbol_df[keep_cols]
    return frame[[symbol]].rename(columns={symbol: OHLCVColumns.CLOSE})


def _to_utc_timestamp(value: Union[str, datetime]) -> pd.Timestamp:
    """Normalize a date/datetime-like input into a UTC-aware pandas Timestamp."""
    ts = pd.to_datetime(value)
    if ts.tzinfo is None:
        return ts.tz_localize("UTC")
    return ts.tz_convert("UTC")


def _align_symbol_frame(
    symbol: str,
    reindexed: pd.DataFrame,
    decision_clock: Optional[DecisionClock],
    max_stale_days: int,
) -> tuple[pd.DataFrame, int]:
    """Apply causal cross-TZ lag (when configured) and bounded forward-fill."""
    if decision_clock is not None:
        spec = infer_market_close(symbol)
        close_map = {str(col): spec for col in reindexed.columns}
        aligned_sym, col_lags = align_cross_tz_panel(
            reindexed,
            decision_clock,
            symbol_close_map=close_map,
            max_stale_days=max_stale_days,
        )
        return aligned_sym, max(col_lags.values(), default=0)
    if max_stale_days > 0:
        return reindexed.ffill(limit=max_stale_days), 0
    return reindexed, 0


class BacktestData:
    """
    Data container for backtesting with multiple asset support
    
    Handles data loading from various sources and provides
    unified interface for the backtesting engine
    """
    
    def __init__(
        self,
        symbols: Union[str, List[str]] = None,
        *,
        data_access=dao,
        intraday_store: Optional[IntradayBarStore] = None,
        decision_clock: Optional[DecisionClock] = None,
        max_stale_days: int = 3,
    ):
        """
        Initialize BacktestData
        
        Args:
            symbols: Single symbol or list of symbols to load
        """
        if max_stale_days < 0:
            raise ValueError(f"max_stale_days must be >= 0, got {max_stale_days}")
        self.symbols = _flatten_and_sanitize_symbols(symbols)
        self._dao = data_access
        self._unified_dao = data_access if hasattr(data_access, 'market') else unified_dao
        self._intraday_store: Optional[IntradayBarStore] = intraday_store
        self._data: Dict[str, pd.DataFrame] = {}
        self._merged_data: Optional[pd.DataFrame] = None
        self._bar_size: Optional[str] = None
        self._asset_class: str = "fx"
        self.data_snapshot_ids: list[str] = []
        self.data_grading: int = 1
        self.data_status: str = "VALID"
        self.degraded_datasets: list[str] = []
        self.is_curve_proxy: bool = False
        self.pit_warnings: list[str] = []
        self.knowledge_cutoff: Optional[datetime] = None
        self.decision_clock: Optional[DecisionClock] = decision_clock
        self.max_stale_days: int = max_stale_days
        
    @property
    def data(self) -> Dict[str, pd.DataFrame]:
        """Get raw data dictionary"""
        return self._data
    
    @property
    def merged(self) -> pd.DataFrame:
        """Get merged multi-asset data"""
        if self._merged_data is None:
            self._merge_data()
        return self._merged_data
    
    def load_from_bbg(self, 
                      symbols: List[str],
                      start_date: Union[str, datetime],
                      end_date: Union[str, datetime],
                      period: str = "D",
                      fields: Optional[List[str]] = None) -> 'BacktestData':
        """
        Load data from Bloomberg
        
        Args:
            symbols: List of Bloomberg tickers
            start_date: Start date
            end_date: End date
            period: Data period (D, M, etc.)
            fields: Fields to retrieve
            
        Returns:
            Self for chaining
        """
        return self._load_from_dao(symbols, start_date, end_date, period)
    
    def load_from_sql(
        self,
        symbols: List[str],
        start_date: Union[str, datetime],
        end_date: Union[str, datetime],
        period: str = "D",
        simulation_date: Optional[datetime] = None,
        knowledge_cutoff: Optional[datetime] = None,
        snapshot_id: Optional[str] = None,
        include_ohlcv: bool = True,
        decision_clock: Optional[DecisionClock] = None,
        *,
        target_timezone: Optional[str] = None,
        asset_class: str = "fx",
    ) -> 'BacktestData':
        """
        Load data from SQL/Parquet storage with optional look-ahead gating.
        """
        if simulation_date is not None:
            end = _to_utc_timestamp(end_date)
            sim_date = _to_utc_timestamp(simulation_date)
            if end > sim_date:
                raise ValueError(
                    f"Look-ahead detected: Requested end_date {end} is after simulation_date {sim_date}"
                )

        if is_intraday_period(period):
            return self.load_from_intraday(
                symbols=symbols,
                start_date=start_date,
                end_date=end_date,
                bar_size=period,
                simulation_date=simulation_date,
                target_timezone=target_timezone,
                asset_class=asset_class,
            )

        self._asset_class = asset_class
        return self._load_from_dao(
            symbols,
            start_date,
            end_date,
            period,
            simulation_date=simulation_date,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
            include_ohlcv=include_ohlcv,
            decision_clock=decision_clock,
        )

    def load_from_intraday(
        self,
        symbols: List[str],
        start_date: Union[str, datetime],
        end_date: Union[str, datetime],
        *,
        bar_size: Union[str, int] = "15m",
        simulation_date: Optional[datetime] = None,
        as_of: Optional[datetime] = None,
        target_timezone: Optional[str] = None,
        asset_class: str = "fx",
        fallback_to_sql: bool = True,
    ) -> 'BacktestData':
        """Load intraday OHLCV bars from partitioned Parquet (with optional MariaDB fallback)."""
        symbols = _flatten_and_sanitize_symbols(symbols)
        if simulation_date is not None:
            end_chk = _to_utc_timestamp(end_date)
            sim_chk = _to_utc_timestamp(simulation_date)
            if end_chk > sim_chk:
                raise ValueError(
                    f"Look-ahead detected: Requested end_date {end_chk} is after simulation_date {sim_chk}"
                )

        norm_bar = normalize_bar_size(bar_size)
        store = self._intraday_store if self._intraday_store is not None else IntradayBarStore()
        loaded = store.read_bars(
            symbols,
            start=start_date,
            end=end_date,
            bar_size=norm_bar,
            simulation_date=simulation_date,
            as_of=as_of,
            target_timezone=target_timezone,
        )

        missing = [s for s in symbols if s not in loaded or loaded[s].empty]
        if missing and fallback_to_sql and hasattr(self._unified_dao, "market") and hasattr(self._unified_dao.market, "intraday_bars"):
            eff_end = min(pd.to_datetime(end_date), pd.to_datetime(simulation_date)) if simulation_date is not None else pd.to_datetime(end_date)
            start_str = pd.to_datetime(start_date).strftime("%Y-%m-%d %H:%M:%S")
            end_str = eff_end.strftime("%Y-%m-%d 23:59:59")
            bar_mins = int(str(norm_bar).rstrip("m")) if str(norm_bar).rstrip("m").isdigit() else 15
            tz_name = str(target_timezone) if target_timezone else "Asia/Singapore"
            for sym in list(missing):
                try:
                    res = self._unified_dao.market.intraday_bars(
                        sym,
                        start_str,
                        end_str,
                        bar_size=bar_mins,
                        timezone=tz_name,
                        allow_ingest=False,
                        policy=AccessPolicy.BACKTEST,
                    )
                    q = getattr(res, "data", None)
                except Exception:
                    q = None
                if isinstance(q, pd.DataFrame) and not q.empty:
                    q = q.copy()
                    if "trade_time" in q.columns:
                        q["trade_time"] = pd.to_datetime(q["trade_time"])
                        q = q.set_index("trade_time")
                    else:
                        q.index = pd.to_datetime(q.index)
                    q.attrs["bar_size"] = norm_bar
                    q.attrs["data_source"] = f"UnifiedDAO: intraday_bars ({getattr(res, 'source', 'canonical')})"
                    loaded[sym] = q

        still_missing = [s for s in symbols if s not in loaded or loaded[s].empty]
        if still_missing:
            raise RuntimeError(
                f"Intraday bar history ({norm_bar}) unavailable for: " + ", ".join(still_missing)
            )

        ohlcv_cols = ["open_price", "high_price", "low_price", "close_price", "volume"]
        for sym in symbols:
            raw_df = loaded[sym]
            keep = [c for c in ohlcv_cols if c in raw_df.columns]
            std = self._standardize_columns(raw_df[keep]).dropna(subset=[OHLCVColumns.CLOSE])
            std.attrs["bar_size"] = norm_bar
            std.attrs["asset_class"] = asset_class
            std.attrs["data_source"] = raw_df.attrs.get(
                "data_source", f"IntradayBarStore (Parquet: bar_size={norm_bar})"
            )
            self._data[sym] = std
            if sym not in self.symbols:
                self.symbols.append(sym)
        self._bar_size = norm_bar
        self._asset_class = asset_class
        self._merged_data = None
        return self

    def _record_pit_metadata(
        self, res: object, ctx: object, dataset_name: str = "market.daily_prices"
    ) -> None:
        self._record_snapshot_id(res, ctx)
        raw_status = getattr(res, "status", None)
        status_str = str(getattr(raw_status, "value", raw_status) or "").upper()
        raw_grading = getattr(res, "pit_grading", None)
        warn_codes: list[str] = []
        for w in getattr(res, "warnings", ()) or ():
            code = str(getattr(w, "code", w) or "").strip()
            w_str = str(w)
            if "CURVE_PROXY" in code or "CURVE_PROXY" in w_str:
                self.is_curve_proxy = True
            if code:
                warn_codes.append(code)
                if code not in self.pit_warnings:
                    self.pit_warnings.append(code)
        is_degraded = (
            status_str == "DEGRADED"
            or (raw_grading is not None and int(raw_grading) >= 2)
            or "REVISED_PROXY_LAG_SHIFTED" in warn_codes
        )
        if is_degraded:
            self.data_grading = max(self.data_grading, int(raw_grading) if raw_grading is not None else 2)
            self.data_status = "DEGRADED"
            if dataset_name not in self.degraded_datasets:
                self.degraded_datasets.append(dataset_name)

    def _record_snapshot_id(self, res: object, ctx: object) -> None:
        snap = getattr(res, "snapshot_id", None)
        if snap:
            snap_str = str(snap)
            if snap_str not in self.data_snapshot_ids:
                self.data_snapshot_ids.append(snap_str)
            if ctx is not None and "market.daily_prices" not in ctx.resolved_snapshots:
                ctx.resolved_snapshots["market.daily_prices"] = snap_str

    def _store_loaded_symbols(self, symbols: list[str], frame: pd.DataFrame) -> None:
        is_multi = isinstance(frame.columns, pd.MultiIndex)
        available = set(frame.columns.get_level_values(0)) if is_multi else set(frame.columns)
        missing = [symbol for symbol in symbols if symbol not in available]
        if missing:
            raise RuntimeError(
                "Canonical backtest history is incomplete: " + ", ".join(missing)
            )
        for symbol in symbols:
            symbol_frame = _extract_symbol_frame(frame, symbol)
            symbol_frame = self._standardize_columns(symbol_frame).dropna(
                subset=[OHLCVColumns.CLOSE]
            )
            if symbol_frame.empty:
                raise RuntimeError(
                    f"Canonical backtest history has no observations for {symbol}"
                )
            self._data[symbol] = symbol_frame
            if symbol not in self.symbols:
                self.symbols.append(symbol)
        self._merged_data = None

    def _load_from_dao(
        self,
        symbols: List[str],
        start_date: Union[str, datetime],
        end_date: Union[str, datetime],
        period: str,
        *,
        simulation_date: Optional[datetime] = None,
        knowledge_cutoff: Optional[datetime] = None,
        snapshot_id: Optional[str] = None,
        include_ohlcv: bool = True,
        decision_clock: Optional[DecisionClock] = None,
    ) -> 'BacktestData':
        if decision_clock is not None:
            self.decision_clock = decision_clock
        symbols = _flatten_and_sanitize_symbols(symbols)
        ctx = get_current_context()
        eff_snapshot = snapshot_id or (
            ctx.requested_snapshots.get("market.daily_prices") if ctx else None
        )
        eff_cutoff = (
            knowledge_cutoff
            if knowledge_cutoff is not None
            else (ctx.knowledge_cutoff if ctx else None)
        )
        eff_cutoff = _resolve_utc_cutoff(end_date, simulation_date, eff_cutoff, eff_snapshot)
        kwargs: dict[str, object] = {
            "symbols": tuple(symbols),
            "start": pd.to_datetime(start_date).date(),
            "end": pd.to_datetime(end_date).date(),
            "fields": _OHLCV_FIELDS if include_ohlcv else (OHLCVColumns.CLOSE,),
            "frequency": "DAILY" if period.upper() == "D" else period.upper(),
            "policy": AccessPolicy.BACKTEST,
        }
        if eff_cutoff is not None:
            kwargs["knowledge_cutoff"] = eff_cutoff
            self.knowledge_cutoff = eff_cutoff
        if eff_snapshot is not None:
            kwargs["snapshot_id"] = eff_snapshot
        res = _invoke_market_history(self._unified_dao.market, kwargs)
        self._record_pit_metadata(res, ctx, "market.daily_prices")
        frame = res.require_usable() if hasattr(res, "require_usable") else getattr(res, "data", None)
        self._store_loaded_symbols(symbols, frame)
        return self
    
    def load_from_csv(self,
                     symbols: List[str],
                     csv_path: str = None) -> 'BacktestData':
        """
        Load data from CSV files
        
        Args:
            symbols: List of CSV filenames (without extension)
            csv_path: Path to CSV directory
            
        Returns:
            Self for chaining
        """
        if csv_path is None:
            csv_path = default_csv_path
            
        for symbol in symbols:
            try:
                source = Path(csv_path) / f"{symbol}.csv"
                df = pd.read_csv(source)
                if df is not None and not df.empty:
                    df = self._standardize_columns(df)
                    self._data[symbol] = df
                    if symbol not in self.symbols:
                        self.symbols.append(symbol)
            except Exception as e:
                warnings.warn(f"Failed to load {symbol}: {e}")
                
        return self
    
    def load_from_dataframe(self,
                           data: pd.DataFrame,
                           symbol: str = "ASSET") -> 'BacktestData':
        """
        Load data from pandas DataFrame
        
        Args:
            data: DataFrame with OHLCV data
            symbol: Symbol/asset name
            
        Returns:
            Self for chaining
        """
        df = data.copy()
        df = self._standardize_columns(df)
        self._data[symbol] = df
        if symbol not in self.symbols:
            self.symbols.append(symbol)
            
        return self
    
    def load_from_dict(self,
                      data_dict: Dict[str, pd.DataFrame]) -> 'BacktestData':
        """
        Load multiple assets from dictionary
        
        Args:
            data_dict: Dictionary mapping symbols to DataFrames
            
        Returns:
            Self for chaining
        """
        for symbol, df in data_dict.items():
            df = self._standardize_columns(df)
            self._data[symbol] = df
            if symbol not in self.symbols:
                self.symbols.append(symbol)
                
        return self
    
    def _standardize_columns(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Standardize column names to internal format
        
        Args:
            df: Input DataFrame
            
        Returns:
            DataFrame with standardized columns
        """
        df = df.copy()
        
        # Create column mapping (case-insensitive)
        col_map = {}
        for col in df.columns:
            col_lower = col.lower()
            if 'open_int' in col_lower or 'interest' in col_lower:
                col_map[col] = OHLCVColumns.OPEN_INTEREST
            elif 'open' in col_lower and 'high' not in col_lower and 'low' not in col_lower:
                col_map[col] = OHLCVColumns.OPEN
            elif 'high' in col_lower:
                col_map[col] = OHLCVColumns.HIGH
            elif 'low' in col_lower:
                col_map[col] = OHLCVColumns.LOW
            elif 'close' in col_lower or 'last' in col_lower or 'price' in col_lower:
                col_map[col] = OHLCVColumns.CLOSE
            elif 'volume' in col_lower or 'vol' in col_lower:
                col_map[col] = OHLCVColumns.VOLUME
                
        if col_map:
            df = df.rename(columns=col_map)
            
        # Ensure required columns exist
        required = [OHLCVColumns.CLOSE]
        for col in required:
            if col not in df.columns:
                df[col] = np.nan
                
        # Ensure datetime index
        if not isinstance(df.index, pd.DatetimeIndex):
            if OHLCVColumns.DATETIME in df.columns:
                df[OHLCVColumns.DATETIME] = pd.to_datetime(df[OHLCVColumns.DATETIME])
                df = df.set_index(OHLCVColumns.DATETIME)
            elif 'date' in df.columns:
                df['date'] = pd.to_datetime(df['date'])
                df = df.set_index('date')
                
        df.index = pd.to_datetime(df.index)
        df.index.name = OHLCVColumns.DATETIME
        
        return df
    
    def _merge_data(self):
        """Merge all asset data with bounded ffill and optional cross-TZ alignment."""
        if not self._data:
            self._merged_data = pd.DataFrame()
            return

        all_dates = set()
        for df in self._data.values():
            all_dates.update(df.index)

        date_range = pd.DatetimeIndex(sorted(all_dates))
        merged_cols: dict[str, pd.Series] = {}

        for symbol, df in self._data.items():
            aligned_sym, _ = _align_symbol_frame(
                symbol,
                df.reindex(date_range),
                self.decision_clock,
                self.max_stale_days,
            )
            for col in aligned_sym.columns:
                merged_cols[f"{symbol}_{col}"] = aligned_sym[col]

        self._merged_data = pd.DataFrame(merged_cols, index=date_range)
        
    def get_symbol_data(self, symbol: str) -> pd.DataFrame:
        """Get data for specific symbol"""
        return self._data.get(symbol, pd.DataFrame())
    
    def get_returns(self, symbol: str = None) -> pd.DataFrame:
        """
        Calculate returns for all symbols or specific symbol
        
        Args:
            symbol: Optional specific symbol
            
        Returns:
            DataFrame of returns
        """
        if symbol:
            df = self.get_symbol_data(symbol)
            if df.empty or OHLCVColumns.CLOSE not in df.columns:
                return pd.DataFrame()
            returns = df[OHLCVColumns.CLOSE].pct_change()
            return returns
            
        # All symbols
        returns_dict = {}
        for sym, df in self._data.items():
            if OHLCVColumns.CLOSE in df.columns:
                returns_dict[sym] = df[OHLCVColumns.CLOSE].pct_change()
                
        return pd.DataFrame(returns_dict)
    
    def get_merged_returns(self) -> pd.DataFrame:
        """Get returns from merged data"""
        if self._merged_data is None:
            self._merge_data()
            
        if self._merged_data.empty:
            return pd.DataFrame()
            
        # Find close price columns
        close_cols = [c for c in self._merged_data.columns 
                     if c.endswith('_' + OHLCVColumns.CLOSE)]
        
        returns = pd.DataFrame(index=self._merged_data.index)
        for col in close_cols:
            symbol = col.replace('_' + OHLCVColumns.CLOSE, '')
            returns[symbol] = self._merged_data[col].pct_change()
            
        return returns
    
    def _spawn_derived_container(self) -> 'BacktestData':
        child = BacktestData(
            data_access=self._dao,
            decision_clock=self.decision_clock,
            max_stale_days=self.max_stale_days,
        )
        child.data_snapshot_ids = list(self.data_snapshot_ids)
        return child

    def resample(self, freq: str) -> 'BacktestData':
        """
        Resample all data to different frequency
        
        Args:
            freq: Pandas frequency string (D, W, M, etc.)
            
        Returns:
            New BacktestData with resampled data
        """
        new_data = self._spawn_derived_container()
        
        for symbol, df in self._data.items():
            resampled = df.resample(freq).agg(agg_dict)
            new_data._data[symbol] = resampled.dropna()
            new_data.symbols.append(symbol)
            
        return new_data
    
    def split_train_test(self, test_size: float = 0.2) -> tuple:
        """
        Split data into train and test sets
        
        Args:
            test_size: Proportion of test data (0-1)
            
        Returns:
            Tuple of (train_data, test_data)
        """
        train_data = self._spawn_derived_container()
        test_data = self._spawn_derived_container()
        
        for symbol, df in self._data.items():
            split_idx = int(len(df) * (1 - test_size))
            train_data._data[symbol] = df.iloc[:split_idx].copy()
            test_data._data[symbol] = df.iloc[split_idx:].copy()
            train_data.symbols.append(symbol)
            test_data.symbols.append(symbol)
            
        return train_data, test_data
    
    def __len__(self) -> int:
        """Get number of data points (minimum across all assets)"""
        if not self._data:
            return 0
        return min(len(df) for df in self._data.values())
    
    def __repr__(self) -> str:
        return f"BacktestData(symbols={self.symbols}, records={len(self)})"


class DataIterator:
    """
    Iterator for stepping through backtest data
    
    Provides event-driven access to data for the backtesting engine
    """
    
    def __init__(
        self,
        data: BacktestData,
        symbols: List[str] = None,
        *,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        max_stale_days: Optional[int] = None,
        decision_clock: Optional[DecisionClock] = None,
    ):
        """
        Initialize DataIterator
        
        Args:
            data: BacktestData object
            symbols: Optional list of symbols to iterate (default: all)
            start_date: Optional inclusive lower bound for iteration dates
            end_date: Optional inclusive upper bound for iteration dates
            max_stale_days: Maximum forward-fill gap in bars (default: data.max_stale_days or 3)
            decision_clock: Optional DecisionClock for cross-TZ alignment
        """
        eff_stale = getattr(data, "max_stale_days", 3) if max_stale_days is None else max_stale_days
        if eff_stale < 0:
            raise ValueError(f"max_stale_days must be >= 0, got {eff_stale}")
        self.data = data
        self.symbols = symbols or list(data.data.keys())
        self.max_stale_days = eff_stale
        self.decision_clock = (
            decision_clock
            if decision_clock is not None
            else getattr(data, "decision_clock", None)
        )
        self.lag_report: dict[str, int] = {}

        # Align all data to common index
        self._prepare_aligned_data()

        self._index = 0
        dates = sorted(self._aligned.index)
        if start_date is not None:
            start_ts = pd.Timestamp(start_date)
            dates = [d for d in dates if pd.Timestamp(d) >= start_ts]
        if end_date is not None:
            end_ts = pd.Timestamp(end_date)
            dates = [d for d in dates if pd.Timestamp(d) <= end_ts]
        self._dates = dates

    def _align_symbol_frame(self, symbol: str, reindexed: pd.DataFrame) -> pd.DataFrame:
        """Apply causal cross-TZ lag (when configured) and bounded forward-fill."""
        aligned_sym, lag = _align_symbol_frame(
            symbol,
            reindexed,
            self.decision_clock,
            self.max_stale_days,
        )
        self.lag_report[symbol] = lag
        return aligned_sym

    def _prepare_aligned_data(self):
        """Prepare aligned data across all symbols with bounded ffill."""
        if not self.data.data:
            self._aligned = pd.DataFrame()
            self._aligned_by_symbol = {}
            self.lag_report = {}
            return

        all_dates = set()
        for df in self.data.data.values():
            all_dates.update(df.index)

        common_index = pd.DatetimeIndex(sorted(all_dates))
        aligned_cols: dict[str, pd.Series] = {}
        self._aligned_by_symbol = {}
        self.lag_report = {}

        for symbol in self.symbols:
            df = self.data.data.get(symbol)
            if df is None:
                continue

            reindexed = self._align_symbol_frame(symbol, df.reindex(common_index))
            self._aligned_by_symbol[symbol] = reindexed

            for col in reindexed.columns:
                aligned_cols[f"{symbol}_{col}"] = reindexed[col]

        self._aligned = pd.DataFrame(aligned_cols, index=common_index)
        
    @property
    def current_date(self) -> Optional[datetime]:
        """Get current date"""
        if self._index < len(self._dates):
            return self._dates[self._index]
        return None
    
    @property
    def current_data(self) -> pd.DataFrame:
        """Get current bar data for all symbols"""
        if self._index >= len(self._dates):
            return pd.DataFrame()
            
        date = self._dates[self._index]
        return self._aligned.loc[:date].iloc[-1:].copy()
    
    def __iter__(self):
        self._index = 0
        return self
    
    def __next__(self) -> tuple:
        """Get next bar: (date, data_dict)"""
        if self._index >= len(self._dates):
            raise StopIteration
            
        date = self._dates[self._index]
        bar_data = {}
        
        for symbol in self.symbols:
            df = self._aligned_by_symbol.get(symbol)
            if df is None or df.empty:
                continue

            if date not in df.index:
                continue
            row = df.loc[date]
            if isinstance(row, pd.DataFrame):
                row = row.iloc[-1]
            if row.isna().all():
                continue
            bar = row.to_dict()
            bar['datetime'] = date
            bar_data[symbol] = bar
            
        self._index += 1
        return date, bar_data
    
    def __len__(self) -> int:
        return len(self._dates)
    
    def reset(self):
        """Reset iterator to beginning"""
        self._index = 0

