# -*- coding: utf-8 -*-
"""Explicit decision-clock, cross-timezone alignment, and PIT invariance helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import re
from typing import Callable, Mapping, Optional
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

_REF_DATE = date(2025, 1, 15)
_TOKEN_SPLIT = re.compile(r"[\s/._-]+")


def _validate_clock_fields(hour: int, minute: int, tz_name: str) -> ZoneInfo:
    if not (0 <= hour <= 23):
        raise ValueError(f"hour must be in 0..23, got {hour}")
    if not (0 <= minute <= 59):
        raise ValueError(f"minute must be in 0..59, got {minute}")
    try:
        return ZoneInfo(tz_name)
    except Exception as exc:
        raise ValueError(f"invalid timezone name: {tz_name!r}") from exc


def _to_utc(trade_date: date, hour: int, minute: int, tz_name: str) -> datetime:
    d = trade_date.date() if isinstance(trade_date, datetime) else trade_date
    local_dt = datetime(d.year, d.month, d.day, hour, minute, tzinfo=ZoneInfo(tz_name))
    return local_dt.astimezone(timezone.utc)


@dataclass(frozen=True)
class DecisionClock:
    """Explicit point-in-time decision cutoff clock in a market timezone."""

    name: str
    hour: int
    minute: int
    tz_name: str

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("DecisionClock name must be non-empty")
        _validate_clock_fields(self.hour, self.minute, self.tz_name)

    def cutoff_utc(self, trade_date: date) -> datetime:
        """Return timezone-aware UTC cutoff timestamp for ``trade_date``."""
        return _to_utc(trade_date, self.hour, self.minute, self.tz_name)


@dataclass(frozen=True)
class MarketCloseSpec:
    """Native market close timezone and local wall-clock close time."""

    tz_name: str
    close_hour: int
    close_minute: int

    def __post_init__(self) -> None:
        _validate_clock_fields(self.close_hour, self.close_minute, self.tz_name)

    def close_utc(self, trade_date: date) -> datetime:
        """Return timezone-aware UTC market close timestamp for ``trade_date``."""
        return _to_utc(trade_date, self.close_hour, self.close_minute, self.tz_name)


CLOCK_ASIA_CLOSE = DecisionClock("ASIA_CLOSE", 16, 0, "Asia/Hong_Kong")
CLOCK_LONDON_CLOSE = DecisionClock("LONDON_CLOSE", 16, 0, "Europe/London")
CLOCK_NY_CLOSE = DecisionClock("NY_CLOSE", 17, 0, "America/New_York")

CLOCK_PRESETS: dict[str, DecisionClock] = {
    "ASIA_CLOSE": CLOCK_ASIA_CLOSE,
    "LONDON_CLOSE": CLOCK_LONDON_CLOSE,
    "NY_CLOSE": CLOCK_NY_CLOSE,
}

_TOKYO_CLOSE = MarketCloseSpec("Asia/Tokyo", 15, 0)
_SEOUL_CLOSE = MarketCloseSpec("Asia/Seoul", 15, 30)
_HK_CLOSE = MarketCloseSpec("Asia/Hong_Kong", 16, 0)
_SG_CLOSE = MarketCloseSpec("Asia/Singapore", 17, 0)
_LONDON_CLOSE = MarketCloseSpec("Europe/London", 16, 0)
_NY_CLOSE = MarketCloseSpec("America/New_York", 17, 0)

_PREFIX_CLOSE_RULES: tuple[tuple[tuple[str, ...], MarketCloseSpec], ...] = (
    (("NKY", "TPX", "NK1", "JPY"), _TOKYO_CLOSE),
    (("KOSPI", "KS200", "KRW", "KWN"), _SEOUL_CLOSE),
    (("HI1", "HSI", "HSCEI", "HSTECH", "HKD", "CNH", "CNY", "CNRR"), _HK_CLOSE),
    (("STI", "SGD", "SORA", "THB", "THOR"), _SG_CLOSE),
    (("EUR", "GBP", "FTSE", "SX5E", "UKX", "DAX"), _LONDON_CLOSE),
    (("SPY", "SPX", "ES1", "USOSFR", "DGS", "VIX", "USD"), _NY_CLOSE),
)

_EXCHANGE_CODE_CLOSES: dict[str, MarketCloseSpec] = {
    "JP": _TOKYO_CLOSE,
    "JT": _TOKYO_CLOSE,
    "KS": _SEOUL_CLOSE,
    "KP": _SEOUL_CLOSE,
    "HK": _HK_CLOSE,
    "CH": _HK_CLOSE,
    "C1": _HK_CLOSE,
    "SP": _SG_CLOSE,
    "TB": _SG_CLOSE,
    "LN": _LONDON_CLOSE,
    "GR": _LONDON_CLOSE,
    "FP": _LONDON_CLOSE,
    "US": _NY_CLOSE,
}


def infer_market_close(symbol: str) -> MarketCloseSpec:
    """Deterministically map a ticker or series identifier to its market close spec."""
    tokens = [tok for tok in _TOKEN_SPLIT.split(symbol.strip().upper()) if tok]
    if not tokens:
        return _NY_CLOSE
    for token in tokens[1:]:
        if token in _EXCHANGE_CODE_CLOSES:
            return _EXCHANGE_CODE_CLOSES[token]
    head = tokens[0]
    for prefixes, spec in _PREFIX_CLOSE_RULES:
        if any(head.startswith(prefix) for prefix in prefixes):
            return spec
    if head in _EXCHANGE_CODE_CLOSES:
        return _EXCHANGE_CODE_CLOSES[head]
    for token in tokens[1:]:
        for prefixes, spec in _PREFIX_CLOSE_RULES:
            if any(token.startswith(prefix) for prefix in prefixes):
                return spec
    return _NY_CLOSE


def needs_cross_tz_lag(
    symbol: str,
    decision_clock: DecisionClock,
    *,
    ref_date: date = _REF_DATE,
    close_spec: Optional[MarketCloseSpec] = None,
) -> bool:
    """Return True iff the instrument closes strictly after ``decision_clock`` on ``ref_date``."""
    spec = close_spec if close_spec is not None else infer_market_close(symbol)
    return spec.close_utc(ref_date) > decision_clock.cutoff_utc(ref_date)


def align_cross_tz_panel(
    df: pd.DataFrame,
    decision_clock: DecisionClock,
    *,
    symbol_close_map: Optional[Mapping[str, MarketCloseSpec]] = None,
    max_stale_days: int = 3,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Lag instruments closing after ``decision_clock`` by 1 bar and apply bounded ffill."""
    if max_stale_days < 0:
        raise ValueError(f"max_stale_days must be >= 0, got {max_stale_days}")
    aligned_cols: dict[object, pd.Series] = {}
    lag_report: dict[str, int] = {}
    for col in df.columns:
        key = str(col)
        spec = None
        if symbol_close_map is not None:
            spec = symbol_close_map.get(col) or symbol_close_map.get(key)
        lag = 1 if needs_cross_tz_lag(key, decision_clock, close_spec=spec) else 0
        series = df[col].shift(1) if lag else df[col].copy()
        if max_stale_days > 0:
            series = series.ffill(limit=max_stale_days)
        aligned_cols[col] = series
        lag_report[key] = lag
    aligned = pd.DataFrame(aligned_cols, index=df.index)
    return aligned, lag_report


def assert_pit_invariance(
    fn: Callable[[pd.DataFrame], pd.Series],
    df: pd.DataFrame,
    probe_idx: int,
    *,
    shock: float = 5.0,
    atol: float = 1e-12,
) -> None:
    """Assert that shocking ``df.iloc[probe_idx + 1:]`` leaves ``fn(df).iloc[:probe_idx + 1]`` invariant."""
    if not (0 <= probe_idx < len(df) - 1):
        raise ValueError(f"probe_idx must be in 0..{len(df) - 2}, got {probe_idx}")
    base = fn(df)
    df_shocked = df.copy(deep=True)
    for col in df_shocked.select_dtypes(include=[np.number]).columns:
        vals = df_shocked[col].to_numpy(dtype=float, copy=True)
        vals[probe_idx + 1 :] = vals[probe_idx + 1 :] + shock
        df_shocked[col] = vals
    shocked = fn(df_shocked)
    base_arr = np.asarray(base.iloc[: probe_idx + 1], dtype=float)
    shocked_arr = np.asarray(shocked.iloc[: probe_idx + 1], dtype=float)
    if not np.allclose(base_arr, shocked_arr, atol=atol, rtol=0.0, equal_nan=True):
        raise AssertionError(
            f"PIT look-ahead detected at or before probe_idx={probe_idx}"
        )
