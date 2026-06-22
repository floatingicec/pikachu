# -*- coding: utf-8 -*-
"""
Core dataclasses, definitions, and base strategy for the Signal Engine.
"""

from __future__ import annotations

import logging
import uuid
import pandas as pd
from datetime import datetime
from dataclasses import dataclass, field, asdict
from typing import Optional, List, Dict

logger = logging.getLogger(__name__)

# =============================================================================
# Data Classes
# =============================================================================

@dataclass
class Signal:
    """A single trading signal."""
    signal_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime = field(default_factory=datetime.now)
    asset: str = ""
    direction: str = "neutral"  # long | short | neutral
    strategy: str = ""
    confidence: float = 0.0     # 0-1
    entry_price: float = 0.0
    target_price: float = 0.0
    stop_price: float = 0.0
    rationale: str = ""
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        d['timestamp'] = self.timestamp.isoformat()
        return d

# =============================================================================
# Universe Definitions
# =============================================================================

UNIVERSES = {
    "G10 FX": [
        "EURUSD", "USDJPY", "GBPUSD", "AUDUSD", "NZDUSD",
        "USDCAD", "USDCHF", "USDSGD", "USDHKD", "USDKRW"
    ],
    "Asia Equities": [
        "HSI Index", "NKY Index", "KOSPI Index", "ASX200 Index", "SPX Index"
    ],
    "Commodities": [
        "XAUUSD", "XAGUSD", "CL1 Comdty"
    ],
    "EM Asia FX": [
        "USDCNY", "USDINR", "USDIDR", "USDMYR", "USDTHB", "USDPHP"
    ],
    "Asian FX": [
        "USDCNH", "USDJPY", "USDKRW", "USDTWD", "USDSGD", "USDINR", "USDIDR", "USDPHP", "USDTHB", "USDMYR"
    ],
    "Asia 2 year rates": [
        "JYGG2YR", "CNGG2YR", "KRGG2YR", "SIGG2YR", "HKGG2YR", "INYG2YR"
    ],
    "Asia 5 year rates": [
        "JYGG5YR", "CNGG5YR", "KRGG5YR", "SIGG5YR", "HKGG5YR", "INYG5YR"
    ],
    "Asia 10 year rates": [
        "JYGG10YR", "CNGG10YR", "KRGG10YR", "SIGG10YR", "HKGG10YR", "INYG10YR"
    ],
    "Asia 5yr asset swaps": [
        "CYSW5", "JYSW5", "KWSW5", "SFSW5", "HKSW5", "TWSW5"
    ]
}

BBG_TICKERS = {
    "EURUSD": "EURUSD Curncy",
    "USDJPY": "USDJPY Curncy",
    "GBPUSD": "GBPUSD Curncy",
    "AUDUSD": "AUDUSD Curncy",
    "NZDUSD": "NZDUSD Curncy",
    "USDCAD": "USDCAD Curncy",
    "USDCHF": "USDCHF Curncy",
    "USDSGD": "USDSGD Curncy",
    "USDHKD": "USDHKD Curncy",
    "USDKRW": "USDKRW Curncy",
    "HSI Index": "HSI Index",
    "NKY Index": "NKY Index",
    "KOSPI Index": "KOSPI Index",
    "ASX200 Index": "ASX200 Index",
    "SPX Index": "SPX Index",
    "XAUUSD": "XAUUSD Curncy",
    "XAGUSD": "XAGUSD Curncy",
    "CL1 Comdty": "CL1 Comdty",
    "USDCNY": "USDCNY Curncy",
    "USDINR": "USDINR Curncy",
    "USDIDR": "USDIDR Curncy",
    "USDMYR": "USDMYR Curncy",
    "USDTHB": "USDTHB Curncy",
    "USDPHP": "USDPHP Curncy",
    "USDCNH": "USDCNH Curncy",
    "USDTWD": "USDTWD Curncy",
    "JYGG2YR": "JYGG2YR Index",
    "CNGG2YR": "CNGG2YR Index",
    "KRGG2YR": "KRGG2YR Index",
    "SIGG2YR": "SIGG2YR Index",
    "HKGG2YR": "HKGG2YR Index",
    "INYG2YR": "INYG2YR Index",
    "JYGG5YR": "JYGG5YR Index",
    "CNGG5YR": "CNGG5YR Index",
    "KRGG5YR": "KRGG5YR Index",
    "SIGG5YR": "SIGG5YR Index",
    "HKGG5YR": "HKGG5YR Index",
    "INYG5YR": "INYG5YR Index",
    "JYGG10YR": "JYGG10YR Index",
    "CNGG10YR": "CNGG10YR Index",
    "KRGG10YR": "KRGG10YR Index",
    "SIGG10YR": "SIGG10YR Index",
    "HKGG10YR": "HKGG10YR Index",
    "INYG10YR": "INYG10YR Index",
    "CYSW5": "CYSW5 Curncy",
    "JYSW5": "JYSW5 Curncy",
    "KWSW5": "KWSW5 Curncy",
    "SFSW5": "SFSW5 Curncy",
    "HKSW5": "HKSW5 Curncy",
    "TWSW5": "TWSW5 Curncy"
}

# =============================================================================
# Base Strategy Class
# =============================================================================

def load_price_series(asset: str, days: int = 300) -> Optional[pd.DataFrame]:
    """
    Load OHLC price series for a given asset using c_vari.
    Returns DataFrame with datetime index and close_price column.
    """
    try:
        from src.pricing.c_vari import c_vari
        ticker = BBG_TICKERS.get(asset, asset)
        cv = c_vari(v=ticker, days1=days)
        df = cv.df_raw
        if df is None or df.empty:
            return None
        if isinstance(df, pd.DataFrame):
            if 'close' in df.columns:
                df = df[['close']].copy()
            elif 'close_price' in df.columns:
                df = df[['close_price']].copy()
                df.columns = ['close']
            elif 'PX_LAST' in df.columns:
                df = df[['PX_LAST']].copy()
                df.columns = ['close']
            else:
                num_col = [c for c in df.columns if c not in ['datetime', 'index']][0]
                df = df[[num_col]].copy()
                df.columns = ['close']
            return df
        return None
    except Exception as e:
        return None

class BaseStrategy:
    """Base class for all signal strategies."""
    name: str = "base"
    required_days: int = 300  # minimum history needed

    def generate(self, asset: str) -> Optional[Signal]:
        """
        Generate a signal for the given asset.
        Returns Signal or None if no signal triggered.
        """
        raise NotImplementedError

    def load_data(self, asset: str, days: int = None) -> Optional[pd.DataFrame]:
        """Load price data for the strategy."""
        d = days or self.required_days
        return load_price_series(asset, days=d)

    def validate(self, signal: Signal) -> bool:
        """Validate that a signal meets minimum quality thresholds."""
        return (
            signal.confidence >= 0.5 and
            signal.direction in ('long', 'short') and
            signal.entry_price > 0 and
            (signal.target_price > 0 or signal.stop_price > 0)
        )
