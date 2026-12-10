# -*- coding: utf-8 -*-
"""Backtest data container backed by the unified unified_dao."""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from enum import Enum
from typing import Optional, Dict, List, Union
import warnings
from pathlib import Path

from src.core.cfg_base import agg_dict, default_csv_path
from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy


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
    ):
        """
        Initialize BacktestData
        
        Args:
            symbols: Single symbol or list of symbols to load
        """
        self.symbols = _flatten_and_sanitize_symbols(symbols)
        self._dao = data_access
        self._unified_dao = data_access if hasattr(data_access, 'market') else unified_dao
        self._data: Dict[str, pd.DataFrame] = {}
        self._merged_data: Optional[pd.DataFrame] = None
        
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
    
    def load_from_sql(self,
                      symbols: List[str],
                      start_date: Union[str, datetime],
                      end_date: Union[str, datetime],
                      period: str = "D",
                      simulation_date: Optional[datetime] = None) -> 'BacktestData':
        """
        Load data from SQL database with optional look-ahead gating.
        
        Args:
            symbols: List of SQL table names
            start_date: Start date
            end_date: End date
            period: Data period (D for daily, M for minute)
            simulation_date: Optional constraint to prevent loading future data
            
        Returns:
            Self for chaining
        """
        if simulation_date:
            end = pd.to_datetime(end_date)
            sim_date = pd.to_datetime(simulation_date)
            if end > sim_date:
                raise ValueError(f"Look-ahead detected: Requested end_date {end} is after simulation_date {sim_date}")
        
        return self._load_from_dao(symbols, start_date, end_date, period)

    def _load_from_dao(
        self,
        symbols: List[str],
        start_date: Union[str, datetime],
        end_date: Union[str, datetime],
        period: str,
    ) -> 'BacktestData':
        symbols = _flatten_and_sanitize_symbols(symbols)
        start = pd.to_datetime(start_date).date()
        end = pd.to_datetime(end_date).date()
        frequency = "DAILY" if period.upper() == "D" else period.upper()
        policy_to_use = AccessPolicy.BACKTEST
        frame = self._unified_dao.market.history(
            symbols=tuple(symbols),
            start=start,
            end=end,
            fields=("close_price",),
            frequency=frequency,
            policy=policy_to_use,
        ).require_usable()
        missing = [symbol for symbol in symbols if symbol not in frame.columns]
        if missing:
            raise RuntimeError(
                "Canonical backtest history is incomplete: " + ", ".join(missing)
            )
        for symbol in symbols:
            symbol_frame = frame[[symbol]].rename(
                columns={symbol: OHLCVColumns.CLOSE}
            )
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
            if 'open' in col_lower and 'high' not in col_lower and 'low' not in col_lower:
                col_map[col] = OHLCVColumns.OPEN
            elif 'high' in col_lower:
                col_map[col] = OHLCVColumns.HIGH
            elif 'low' in col_lower:
                col_map[col] = OHLCVColumns.LOW
            elif 'close' in col_lower or 'last' in col_lower or 'price' in col_lower:
                col_map[col] = OHLCVColumns.CLOSE
            elif 'volume' in col_lower or 'vol' in col_lower:
                col_map[col] = OHLCVColumns.VOLUME
            elif 'open_int' in col_lower or 'interest' in col_lower:
                col_map[col] = OHLCVColumns.OPEN_INTEREST
                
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
        """Merge all asset data into single DataFrame with forward fill"""
        if not self._data:
            self._merged_data = pd.DataFrame()
            return
            
        # Get common date range
        all_dates = set()
        for df in self._data.values():
            all_dates.update(df.index)
            
        date_range = sorted(all_dates)
        
        # Create merged DataFrame
        merged = pd.DataFrame(index=date_range)
        
        for symbol, df in self._data.items():
            # Reindex to common dates
            df_reindexed = df.reindex(date_range)
            
            # Add symbol suffix to columns
            for col in df_reindexed.columns:
                merged[f"{symbol}_{col}"] = df_reindexed[col].ffill()
                
        self._merged_data = merged
        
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
    
    def resample(self, freq: str) -> 'BacktestData':
        """
        Resample all data to different frequency
        
        Args:
            freq: Pandas frequency string (D, W, M, etc.)
            
        Returns:
            New BacktestData with resampled data
        """
        new_data = BacktestData(data_access=self._dao)
        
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
        train_data = BacktestData(data_access=self._dao)
        test_data = BacktestData(data_access=self._dao)
        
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
    
    def __init__(self, data: BacktestData, symbols: List[str] = None):
        """
        Initialize DataIterator
        
        Args:
            data: BacktestData object
            symbols: Optional list of symbols to iterate (default: all)
        """
        self.data = data
        self.symbols = symbols or list(data.data.keys())
        
        # Align all data to common index
        self._prepare_aligned_data()
        
        self._index = 0
        self._dates = sorted(self._aligned.index)
        
    def _prepare_aligned_data(self):
        """Prepare aligned data across all symbols"""
        if not self.data.data:
            self._aligned = pd.DataFrame()
            self._aligned_by_symbol = {}
            return
            
        # Get union of all dates
        all_dates = set()
        for df in self.data.data.values():
            all_dates.update(df.index)
            
        # Create aligned DataFrame
        common_index = pd.DatetimeIndex(sorted(all_dates))
        aligned = pd.DataFrame(index=common_index)
        self._aligned_by_symbol = {}
        
        for symbol in self.symbols:
            df = self.data.data.get(symbol)
            if df is None:
                continue

            reindexed = df.reindex(common_index).ffill()
            self._aligned_by_symbol[symbol] = reindexed
                
            for col in df.columns:
                col_name = f"{symbol}_{col}"
                aligned[col_name] = reindexed[col]
                
        self._aligned = aligned.ffill()
        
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

