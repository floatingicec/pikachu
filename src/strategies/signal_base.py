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
        "JYSOA2", "CCSWNI2", "KWSW2", "SDSOA2", "HDSW2", "THBOS2"
    ],
    "Asia 5 year rates": [
        "JYSOA5", "CCSWNI5", "KWSW5", "SDSOA5", "HDSW5", "THBOS5"
    ],
    "Asia 10 year rates": [
        "JYSOA10", "CCSWNI10", "KWSW10", "SDSOA10", "HDSW10", "THBOS10"
    ],
    "Asia 5yr asset swaps": [
        "JYSOA5", "CCSWNI5", "KWSW5", "SDSOA5", "HDSW5", "THBOS5"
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
    "JYSOA2": "JYSOA2 Curncy",
    "CCSWNI2": "CCSWNI2 Curncy",
    "KWSW2": "KWSW2 Curncy",
    "SDSOA2": "SDSOA2 Curncy",
    "HDSW2": "HDSW2 Curncy",
    "THBOS2": "THBOS2 Curncy",
    "JYSOA5": "JYSOA5 Curncy",
    "CCSWNI5": "CCSWNI5 Curncy",
    "KWSW5": "KWSW5 Curncy",
    "SDSOA5": "SDSOA5 Curncy",
    "HDSW5": "HDSW5 Curncy",
    "THBOS5": "THBOS5 Curncy",
    "JYSOA10": "JYSOA10 Curncy",
    "CCSWNI10": "CCSWNI10 Curncy",
    "KWSW10": "KWSW10 Curncy",
    "SDSOA10": "SDSOA10 Curncy",
    "HDSW10": "HDSW10 Curncy",
    "THBOS10": "THBOS10 Curncy"
}

# =============================================================================
# Base Strategy Class
# =============================================================================

def load_price_series(asset: str, days: int = 300) -> Optional[pd.DataFrame]:
    """
    Load the daily close series for ``asset`` through the unified DAO.

    Returns a DataFrame indexed by date with a single ``close`` column, or ``None``
    when the governed dataset is unavailable.  Failures are logged together with the
    DAO status and are never masked by a silent ``except`` clause.
    """
    from datetime import date, timedelta

    from src.data import dao as unified_dao
    from src.data.access.types import DataAccessError, DataStatus

    ticker = BBG_TICKERS.get(asset, asset)
    end = date.today()
    start = end - timedelta(days=max(int(days), 30))
    try:
        result = unified_dao.market.history(
            symbols=(ticker,), start=start, end=end, fields=("close_price",)
        )
    except DataAccessError as exc:
        logger.warning("load_price_series(%s): DAO reports unusable data: %s", ticker, exc)
        return None
    except Exception:
        logger.exception("load_price_series(%s): unexpected DAO failure", ticker)
        return None

    frame = getattr(result, "data", None)
    status = getattr(result, "status", None)
    if status is DataStatus.UNAVAILABLE or frame is None or len(frame) == 0:
        reasons = "; ".join(w.message for w in (getattr(result, "warnings", ()) or ()))
        logger.warning("load_price_series(%s): status=%s %s", ticker, status, reasons)
        return None

    df = pd.DataFrame(frame).copy()
    for column in ("close_price", "close", "PX_LAST"):
        if column in df.columns:
            values = df[column]
            break
    else:
        numeric = [c for c in df.columns if c not in ("trade_date", "symbol", "datetime", "date")]
        if not numeric:
            logger.warning("load_price_series(%s): no price column in %s", ticker, list(df.columns))
            return None
        values = df[numeric[0]]

    if "trade_date" in df.columns:
        index = pd.to_datetime(df["trade_date"], errors="coerce")
    else:
        index = pd.to_datetime(df.index, errors="coerce")
    series = pd.to_numeric(pd.Series(values.to_numpy(), index=index), errors="coerce").dropna()
    if series.empty:
        logger.warning("load_price_series(%s): price column contains no usable observations", ticker)
        return None
    out = series.sort_index().rename("close").to_frame()
    out.index.name = "date"
    return out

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
