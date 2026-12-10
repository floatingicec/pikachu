# -*- coding: utf-8 -*-
"""
event_playbook.py â€” Macro Event Reaction Analysis Engine

Provides:
  1. Historical economic data release tracking (CPI, NFP, FOMC, etc.)
  2. Event-reaction mapping: How does asset X behave T-N to T+N around releases?
  3. Beat/Miss/In-Line bucketing based on Actual vs Consensus
  4. Fan charts and conditional return distributions
  5. Pre-trade positioning recommendations based on historical patterns

Data boundaries:
  - unified_dao.datasets for point-in-time economic releases and consensus
  - unified_dao.market.history() for canonical reaction-price histories
"""

from __future__ import annotations

import pandas as pd
import numpy as np
import datetime as _dt
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field

from src.data import dao, unified_dao
from src.data.access import AccessPolicy
import logging

logger = logging.getLogger(__name__)

# =============================================================================
# Event Definitions â€” Bloomberg Tickers
# =============================================================================

# Each event maps to:
#   - actual_ticker: Bloomberg ticker for actual release
#   - survey_ticker: Bloomberg ticker for consensus/survey
#   - frequency: "monthly", "quarterly", "8x_year" (FOMC)
#   - country: ISO country code
#   - direction: "higher_better" or "lower_better" (for determining beat/miss)
#   - release_time: The exact local time the event is released
#   - timezone: The timezone of the release time

EVENT_CATALOG: Dict[str, Dict[str, str]] = {
    # â”€â”€ US Events â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    "US CPI MoM": {
        "actual_ticker": "CPI CHNG Index",
        "survey_ticker": "CPI CHNG Index",
        "frequency": "monthly",
        "country": "US",
        "direction": "higher_stronger_usd",
        "release_time": "08:30:00",
        "timezone": "US/Eastern"
    },
    "US Core CPI MoM": {
        "actual_ticker": "CPUPAXFE Index",
        "survey_ticker": "CPUPAXFE Index",
        "frequency": "monthly",
        "country": "US",
        "direction": "higher_stronger_usd",
        "release_time": "08:30:00",
        "timezone": "US/Eastern"
    },
    "US NFP": {
        "actual_ticker": "NFP TCH Index",
        "survey_ticker": "NFP TCH Index",
        "whisper_ticker": "WHI2NFRM Index",
        "prelim_revision_ticker": "NFPPAREV Index",
        "final_revision_ticker": "NFPPFREV Index",
        "frequency": "monthly",
        "country": "US",
        "direction": "higher_stronger_usd",
        "release_time": "08:30:00",
        "timezone": "US/Eastern"
    },
    "US ISM Manufacturing": {
        "actual_ticker": "NAPMPMI Index",
        "survey_ticker": "NAPMPMI Index",
        "frequency": "monthly",
        "country": "US",
        "direction": "higher_stronger_usd",
        "release_time": "10:00:00",
        "timezone": "US/Eastern"
    },
    "US Retail Sales MoM": {
        "actual_ticker": "RSTAMOM Index",
        "survey_ticker": "RSTAMOM Index",
        "frequency": "monthly",
        "country": "US",
        "direction": "higher_stronger_usd",
        "release_time": "08:30:00",
        "timezone": "US/Eastern"
    },
    "FOMC Rate Decision": {
        "actual_ticker": "FDTR Index",
        "survey_ticker": "FDTR Index",
        "frequency": "8x_year",
        "country": "US",
        "direction": "higher_stronger_usd",
        "release_time": "14:00:00",
        "timezone": "US/Eastern"
    },

    # â”€â”€ China Events â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    "CN CPI YoY": {
        "actual_ticker": "CNCPIYOY Index",
        "survey_ticker": "CNCPIYOY Index",
        "indicator_code": "CN_CORE_CPI_YOY",
        "country_code": "CN",
        "frequency": "monthly",
        "country": "CN",
        "direction": "higher_weaker_cny",
        "release_time": "09:30:00",
        "timezone": "Asia/Shanghai"
    },
    "CN PPI YoY": {
        "actual_ticker": "CNPPIYOY Index",
        "survey_ticker": "CNPPIYOY Index",
        "indicator_code": "CN_PPI_RM_YOY",
        "country_code": "CN",
        "frequency": "monthly",
        "country": "CN",
        "direction": "higher_stronger_cny",
        "release_time": "09:30:00",
        "timezone": "Asia/Shanghai"
    },
    "CN M2 YoY": {
        "actual_ticker": "CNMS2YOY Index",
        "survey_ticker": "CNMS2YOY Index",
        "indicator_code": "CN_M2_YOY_PCT",
        "country_code": "CN",
        "frequency": "monthly",
        "country": "CN",
        "direction": "higher_weaker_cny",
        "release_time": "16:00:00",
        "timezone": "Asia/Shanghai"
    },
    "CN Industrial Production YoY": {
        "actual_ticker": "CHVAIOY Index",
        "survey_ticker": "CHVAIOY Index",
        "indicator_code": "CN_IP_YOY_PCT",
        "country_code": "CN",
        "frequency": "monthly",
        "country": "CN",
        "direction": "higher_stronger_cny",
        "release_time": "10:00:00",
        "timezone": "Asia/Shanghai"
    },
    "CN Retail Sales YoY": {
        "actual_ticker": "CNRSCYOY Index",
        "survey_ticker": "CNRSCYOY Index",
        "indicator_code": "CN_RETAIL_YOY_PCT",
        "country_code": "CN",
        "frequency": "monthly",
        "country": "CN",
        "direction": "higher_stronger_cny",
        "release_time": "10:00:00",
        "timezone": "Asia/Shanghai"
    },
    "CN PMI Manufacturing": {
        "actual_ticker": "CPMINDX Index",
        "survey_ticker": "CPMINDX Index",
        "frequency": "monthly",
        "country": "CN",
        "direction": "higher_stronger_cny",
        "release_time": "09:30:00",
        "timezone": "Asia/Shanghai"
    },
    "PBOC MLF Rate": {
        "actual_ticker": "CHMLF1Y Index",
        "survey_ticker": "CHMLF1Y Index",
        "frequency": "monthly",
        "country": "CN",
        "direction": "lower_stronger_cny",
        "release_time": "09:20:00",
        "timezone": "Asia/Shanghai"
    },

    # â”€â”€ Eurozone Events â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    "EU CPI YoY": {
        "actual_ticker": "ECCPEST Index",
        "survey_ticker": "ECCPEST Index",
        "frequency": "monthly",
        "country": "EU",
        "direction": "higher_stronger_eur",
        "release_time": "11:00:00",
        "timezone": "Europe/Berlin"
    },
    "ECB Rate Decision": {
        "actual_ticker": "EURR002W Index",
        "survey_ticker": "EURR002W Index",
        "frequency": "6x_year",
        "country": "EU",
        "direction": "higher_stronger_eur",
        "release_time": "14:15:00",
        "timezone": "Europe/Berlin"
    },

    # â”€â”€ Japan Events â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    "JP CPI YoY": {
        "actual_ticker": "JNCPIYOY Index",
        "survey_ticker": "JNCPIYOY Index",
        "field_actual": "ACTUAL_RELEASE",
        "field_survey": "BN_SURVEY_MEDIAN",
        "frequency": "monthly",
        "country": "JP",
        "direction": "higher_weaker_jpy",
    },
    "BOJ Rate Decision": {
        "actual_ticker": "BOJDTR Index",
        "survey_ticker": "BOJDTR Index",
        "field_actual": "ACTUAL_RELEASE",
        "field_survey": "BN_SURVEY_MEDIAN",
        "frequency": "8x_year",
        "country": "JP",
        "direction": "higher_weaker_jpy",
    },
}

# Default asset tickers to analyze reactions
DEFAULT_REACTION_ASSETS = {
    "USDCNH":    "USDCNH Curncy",
    "EURUSD":    "EURUSD Curncy",
    "USDJPY":    "USDJPY Curncy",
    "GBPUSD":    "GBPUSD Curncy",
    "AUDUSD":    "AUDUSD Curncy",
    "US 10Y":    "USGG10YR Index",
    "US 2Y":     "USGG2YR Index",
    "SPX":       "SPX Index",
    "Gold":      "XAU Curncy",
    "DXY":       "DXY Curncy",
}


# =============================================================================
# Data Classes
# =============================================================================

@dataclass
class EventRelease:
    """A single economic data release."""
    event_name: str
    release_date: _dt.date
    actual_pit: float        # Point-In-Time (Initial) Release from ACTUAL_RELEASE
    actual_revised: float    # Final Revised Release from PX_LAST
    survey: float
    whisper: Optional[float] = None
    preliminary_revision: Optional[float] = None  # NFPPAREV
    final_revision: Optional[float] = None        # NFPPFREV
    surprise: float = 0.0       # actual_pit - survey
    surprise_pct: float = 0.0   # (actual_pit - survey) / |survey| * 100
    bucket: str = "IN_LINE"     # "BEAT", "MISS", "IN_LINE"


@dataclass
class ReleaseDetail:
    """Detailed event reaction path and metric units for a specific release."""
    event_name: str
    asset_name: str
    release_date: _dt.date
    release_price: float
    metric_unit: str  # "bps" or "%"
    t_minus_1_return: float
    t_plus_1_return: float
    reaction_path: pd.Series


def _is_rate_asset(asset_name: str, ticker: str = "") -> bool:
    name_up = asset_name.upper()
    ticker_up = ticker.upper()
    if any(k in name_up for k in ["10Y", "2Y", "3Y", "5Y", "30Y", "YIELD", "RATE", "USGG"]):
        return True
    if any(k in ticker_up for k in ["USGG", "INSO", "SDSOA", "JYSOA", "EUSA", "BPSWS"]):
        return True
    return False

@dataclass
class EventReaction:
    """Asset reaction around a single event release."""
    event_name: str
    release_date: _dt.date
    asset: str
    bucket: str
    returns_before: Dict[int, float]  # {-5: -0.2%, -3: -0.1%, -1: 0.05%}
    returns_after: Dict[int, float]   # {1: 0.3%, 3: 0.5%, 5: 0.1%}


@dataclass
class EventPlaybookResult:
    """Aggregated event reaction analysis."""
    event_name: str
    asset: str
    n_events: int
    n_beats: int
    n_misses: int
    n_inline: int
    avg_return_beat: Dict[int, float]   # {1: avg return on day+1 after beat, ...}
    avg_return_miss: Dict[int, float]
    avg_return_all: Dict[int, float]
    win_rate_beat: float    # % of times asset moved in expected direction on beat
    win_rate_miss: float
    best_horizon: int       # horizon (days) with strongest average reaction
    recommendation: str     # "Pre-position LONG", "Pre-position SHORT", "NO EDGE"


# =============================================================================
# Event Playbook Engine
# =============================================================================

class EventPlaybook:
    """
    Macro Event Reaction Analysis Engine.
    
    Analyzes how assets historically react to economic data releases.
    Buckets releases into Beat/Miss/In-Line and computes conditional
    return distributions for pre-trade positioning.
    
    Usage:
        playbook = EventPlaybook()
        
        # Get historical releases
        releases = playbook.get_releases("US CPI MoM", lookback_years=5)
        
        # Analyze asset reaction
        result = playbook.analyze_reaction("US CPI MoM", "USDCNH", lookback_years=5)
        
        # Get full playbook
        results = playbook.run_playbook("US CPI MoM", assets=["USDCNH", "EURUSD"])
    """


    def get_event_history(self, event_name: str) -> pd.DataFrame:
        """Fetch historical event schedule and synchronized 2026 dates."""
        from src.data.sync_freshness import get_synced_event_history
        return get_synced_event_history(event_name)

    def __init__(self, data_access=None):
        self._data_access = data_access or dao
        self._release_cache: Dict[str, pd.DataFrame] = {}
        self._price_cache: Dict[str, pd.DataFrame] = {}
        self.last_release_source: Dict[str, str] = {}

    @staticmethod
    def _build_releases_from_series(
        event_name: str,
        dates: pd.Series,
        actuals: pd.Series,
        min_date: _dt.date,
    ) -> List[EventRelease]:
        """Build EventRelease rows from canonical observations with causal trailing-3 median proxy."""
        df = pd.DataFrame(
            {
                "release_date": pd.to_datetime(dates, errors="coerce"),
                "actual": pd.to_numeric(actuals, errors="coerce"),
            }
        )
        df = (
            df.dropna(subset=["release_date", "actual"])
            .drop_duplicates("release_date", keep="last")
            .sort_values("release_date")
        )
        if len(df) < 2:
            return []
        df["survey"] = df["actual"].shift(1).rolling(3, min_periods=1).median()
        df = df.dropna(subset=["survey"])
        df = df[df["release_date"].dt.date >= min_date]
        releases: List[EventRelease] = []
        for row in df.itertuples(index=False):
            actual_val = float(row.actual)
            survey_val = float(row.survey)
            surprise = float(actual_val - survey_val)
            surprise_pct = surprise / abs(survey_val) * 100.0 if survey_val != 0 else 0.0
            if abs(surprise_pct) < 5.0:
                bucket = "IN_LINE"
            elif surprise > 0:
                bucket = "BEAT"
            else:
                bucket = "MISS"
            releases.append(
                EventRelease(
                    event_name=event_name,
                    release_date=row.release_date.date(),
                    actual_pit=actual_val,
                    actual_revised=actual_val,
                    survey=survey_val,
                    surprise=surprise,
                    surprise_pct=surprise_pct,
                    bucket=bucket,
                )
            )
        return releases

    def _load_canonical_fallback_releases(
        self,
        event_name: str,
        lookback_years: int,
    ) -> List[EventRelease]:
        """Fallback strictly to canonical macro_indicators or market print changes with causal trailing-3 median."""
        cfg = EVENT_CATALOG.get(event_name, {})
        min_date = (_dt.datetime.now() - _dt.timedelta(days=lookback_years * 365)).date()
        ind_code = cfg.get("indicator_code")
        if ind_code:
            try:
                hist_start = (_dt.datetime.now() - _dt.timedelta(days=lookback_years * 365 + 150)).date()
                ind_frame = self._data_access.datasets.load(
                    "macro.indicators.history",
                    filters={
                        "country_code": cfg.get("country_code", cfg.get("country", "CN")),
                        "start_date": hist_start,
                    },
                ).require_usable()
                if (
                    ind_frame is not None
                    and not ind_frame.empty
                    and {"indicator_code", "report_date", "metric_value"}.issubset(ind_frame.columns)
                ):
                    sub = ind_frame.loc[ind_frame["indicator_code"] == ind_code]
                    releases = self._build_releases_from_series(
                        event_name, sub["report_date"], sub["metric_value"], min_date
                    )
                    if releases:
                        self.last_release_source[event_name] = "canonical_macro_trailing3_proxy"
                        return releases
            except Exception as exc:
                logger.warning("[playbook] Canonical indicator fallback unavailable for %s: %s", event_name, exc)

        ticker = cfg.get("actual_ticker")
        if ticker:
            series = self._fetch_asset_prices(ticker, lookback_years + 1)
            if series is not None and not series.empty:
                distinct = series.loc[series.ne(series.shift(1))].dropna()
                if len(distinct) >= 4:
                    releases = self._build_releases_from_series(
                        event_name,
                        pd.Series(distinct.index),
                        pd.Series(distinct.values),
                        min_date,
                    )
                    if releases:
                        self.last_release_source[event_name] = "canonical_market_trailing3_proxy"
                        return releases

        self.last_release_source[event_name] = "unavailable"
        return []

    def get_releases(self, event_name: str,
                     lookback_years: int = 5) -> List[EventRelease]:
        """
        Fetch historical releases for an economic event.
        Uses the canonical point-in-time release dataset, falling back to canonical
        macro/market observation histories with causal trailing-3 median proxy.
        """
        if event_name not in EVENT_CATALOG:
            logger.info(f"[playbook] Unknown event: {event_name}")
            return []

        cache_key = f"{event_name}_{lookback_years}"
        if cache_key in self._release_cache and isinstance(self._release_cache[cache_key], list):
            return self._release_cache[cache_key]

        start = _dt.datetime.now() - _dt.timedelta(days=lookback_years * 365)
        try:
            frame = self._data_access.datasets.load(
                "macro.event_releases.history",
                filters={
                    "event_name": event_name,
                    "start_date": start.date(),
                },
            ).require_usable()
        except Exception as exc:
            logger.info(
                "[playbook] Canonical PIT release history unavailable for %s (%s); checking canonical fallbacks",
                event_name,
                exc,
            )
            releases = self._load_canonical_fallback_releases(event_name, lookback_years)
            if releases:
                self._release_cache[cache_key] = releases
            return releases

        required = {
            "release_date",
            "actual_pit",
            "actual_revised",
            "survey",
        }
        missing = sorted(required.difference(frame.columns))
        if missing:
            logger.error(
                "[playbook] Canonical releases for %s are missing columns: %s",
                event_name,
                ", ".join(missing),
            )
            return []

        releases = []
        for row in frame.sort_values("release_date").itertuples(index=False):
            actual_pit = pd.to_numeric(getattr(row, "actual_pit"), errors="coerce")
            actual_revised = pd.to_numeric(
                getattr(row, "actual_revised"), errors="coerce"
            )
            survey = pd.to_numeric(getattr(row, "survey"), errors="coerce")
            release_date = pd.to_datetime(
                getattr(row, "release_date"), errors="coerce"
            )
            if any(
                pd.isna(value)
                for value in (actual_pit, actual_revised, survey, release_date)
            ):
                logger.warning(
                    "[playbook] Excluding incomplete release row for %s",
                    event_name,
                )
                continue
            surprise = float(actual_pit - survey)
            surprise_pct = (
                surprise / abs(float(survey)) * 100 if survey != 0 else 0.0
            )
            if abs(surprise_pct) < 5.0:
                bucket = "IN_LINE"
            elif surprise > 0:
                bucket = "BEAT"
            else:
                bucket = "MISS"

            def optional_number(name):
                value = pd.to_numeric(getattr(row, name, None), errors="coerce")
                return None if pd.isna(value) else float(value)

            releases.append(
                EventRelease(
                    event_name=event_name,
                    release_date=release_date.date(),
                    actual_pit=float(actual_pit),
                    actual_revised=float(actual_revised),
                    survey=float(survey),
                    whisper=optional_number("whisper"),
                    preliminary_revision=optional_number(
                        "preliminary_revision"
                    ),
                    final_revision=optional_number("final_revision"),
                    surprise=surprise,
                    surprise_pct=surprise_pct,
                    bucket=bucket,
                )
            )
        self.last_release_source[event_name] = "canonical_pit"
        return releases

    # â”€â”€â”€ Asset Reaction Analysis â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

    def _fetch_asset_prices(self, asset_ticker: str,
                            lookback_years: int = 5) -> pd.Series:
        """Fetch daily prices for an asset."""
        cache_key = f"{asset_ticker}_{lookback_years}"
        if cache_key in self._price_cache:
            return self._price_cache[cache_key]

        start = _dt.datetime.now() - _dt.timedelta(days=lookback_years * 365 + 30)
        end = _dt.datetime.now()

        try:
            now_utc = _dt.datetime.now(_dt.timezone.utc)
            try:
                frame = self._data_access.market.history(
                    symbols=(asset_ticker,),
                    start=start.date(),
                    end=end.date(),
                    fields=("close_price",),
                    policy=AccessPolicy.BACKTEST,
                    knowledge_cutoff=now_utc,
                ).require_usable()
            except TypeError:
                frame = self._data_access.market.history(
                    symbols=(asset_ticker,),
                    start=start.date(),
                    end=end.date(),
                    fields=("close_price",),
                ).require_usable()
        except Exception as exc:
            logger.error(
                "[playbook] Canonical price history unavailable for %s: %s",
                asset_ticker,
                exc,
            )
            return pd.Series(dtype=float)
        # DAO returns pivoted (wide) format; normalise to long/tidy
        if not {"trade_date", "symbol", "close_price"}.issubset(frame.columns):
            from src.data.access import pivoted_to_long
            frame = pivoted_to_long(frame)
        required = {"trade_date", "symbol", "close_price"}
        missing = sorted(required.difference(frame.columns))
        if missing:
            logger.error(
                "[playbook] Canonical price history for %s is missing: %s",
                asset_ticker,
                ", ".join(missing),
            )
            return pd.Series(dtype=float)
        selected = frame.loc[frame["symbol"] == asset_ticker].copy()
        selected["trade_date"] = pd.to_datetime(selected["trade_date"])
        selected["close_price"] = pd.to_numeric(
            selected["close_price"], errors="coerce"
        )
        series = (
            selected.dropna(subset=["trade_date", "close_price"])
            .drop_duplicates("trade_date", keep="last")
            .set_index("trade_date")["close_price"]
            .sort_index()
        )
        self._price_cache[cache_key] = series
        return series

    def get_release_history_table(self, event_name: str, lookback_years: int = 3) -> pd.DataFrame:
        """Get past economic releases in a table format."""
        releases = self.get_releases(event_name, lookback_years=lookback_years)
        rows = []
        for r in releases:
            rows.append({
                "release_id": f"{r.event_name}_{r.release_date}",
                "Release Date": r.release_date,
                "Event": r.event_name,
                "Initial Print (PIT)": r.actual_pit,
                "Revised Actual": r.actual_revised,
                "Survey": r.survey,
                "Whisper": r.whisper,
                "Surprise": r.surprise,
                "Surprise %": r.surprise_pct,
                "Bucket": r.bucket,
            })
        return pd.DataFrame(rows)

    def get_release_detail(
        self,
        event_name: str,
        asset_name: str,
        release_date: _dt.date,
        lookback_years: int = 3,
        horizons: Optional[List[int]] = None,
    ) -> Optional[ReleaseDetail]:
        """Get granular asset reaction path around a specific historical event release."""
        if horizons is None:
            horizons = [-1, 0, 1]
        ticker = DEFAULT_REACTION_ASSETS.get(asset_name, asset_name)
        prices = self._fetch_asset_prices(ticker, lookback_years)
        if prices is None or prices.empty:
            return None
        rd = pd.Timestamp(release_date)
        if rd not in prices.index:
            idx = prices.index.searchsorted(rd)
            if idx >= len(prices.index) or idx == 0:
                return None
            rd = prices.index[idx]
        rd_pos = prices.index.get_loc(rd)
        base_price = float(prices.iloc[rd_pos])
        is_rate = _is_rate_asset(asset_name, ticker)
        unit = "bps" if is_rate else "%"

        reaction_values = {}
        for h in horizons:
            pos = rd_pos + h
            if 0 <= pos < len(prices):
                p = float(prices.iloc[pos])
                if is_rate:
                    val = (p - base_price) * 100.0
                else:
                    val = ((p - base_price) / base_price) * 100.0
                reaction_values[h] = val
            else:
                reaction_values[h] = 0.0

        reaction_path = pd.Series(reaction_values, name="Return")
        t_minus_1 = reaction_values.get(-1, 0.0)
        t_plus_1 = reaction_values.get(1, 0.0)

        return ReleaseDetail(
            event_name=event_name,
            asset_name=asset_name,
            release_date=release_date,
            release_price=base_price,
            metric_unit=unit,
            t_minus_1_return=t_minus_1,
            t_plus_1_return=t_plus_1,
            reaction_path=reaction_path,
        )

    def analyze_reaction(self, event_name: str, asset_name: str,
                         lookback_years: int = 5,
                         horizons: List[int] = None) -> Optional[EventPlaybookResult]:
        """
        Analyze how an asset reacts to a specific event.
        
        Args:
            event_name: Event from EVENT_CATALOG
            asset_name: Key from DEFAULT_REACTION_ASSETS (e.g., "USDCNH")
            lookback_years: How many years of history
            horizons: List of trading day offsets (e.g., [-5, -3, -1, 1, 3, 5, 10])
        
        Returns:
            EventPlaybookResult with conditional return distributions
        """
        if horizons is None:
            horizons = [-5, -3, -1, 1, 3, 5, 10]

        # Get releases
        releases = self.get_releases(event_name, lookback_years)
        if not releases:
            return None

        # Get asset prices
        if asset_name in DEFAULT_REACTION_ASSETS:
            ticker = DEFAULT_REACTION_ASSETS[asset_name]
        else:
            ticker = asset_name
        prices = self._fetch_asset_prices(ticker, lookback_years)
        if prices.empty:
            return None

        # Compute returns around each release date
        beat_returns = {h: [] for h in horizons}
        miss_returns = {h: [] for h in horizons}
        all_returns = {h: [] for h in horizons}

        for release in releases:
            rd = pd.Timestamp(release.release_date)
            if rd not in prices.index:
                # Find nearest trading day
                idx = prices.index.searchsorted(rd)
                if idx >= len(prices.index) or idx == 0:
                    continue
                rd = prices.index[idx]

            rd_pos = prices.index.get_loc(rd)
            base_price = float(prices.iloc[rd_pos])

            for h in horizons:
                target_pos = rd_pos + h
                if 0 <= target_pos < len(prices):
                    target_price = float(prices.iloc[target_pos])
                    ret = (target_price / base_price - 1) * 100  # percentage return
                    all_returns[h].append(ret)

                    if release.bucket == "BEAT":
                        beat_returns[h].append(ret)
                    elif release.bucket == "MISS":
                        miss_returns[h].append(ret)

        # Compute averages
        avg_beat = {h: np.mean(v) if v else 0 for h, v in beat_returns.items()}
        avg_miss = {h: np.mean(v) if v else 0 for h, v in miss_returns.items()}
        avg_all = {h: np.mean(v) if v else 0 for h, v in all_returns.items()}

        # Win rate: % of times return is positive after beat (for positive horizons)
        pos_horizons = [h for h in horizons if h > 0]
        beat_wins = sum(1 for h in pos_horizons for r in beat_returns[h] if r > 0)
        beat_total = sum(len(beat_returns[h]) for h in pos_horizons)
        win_rate_beat = beat_wins / beat_total if beat_total > 0 else 0

        miss_wins = sum(1 for h in pos_horizons for r in miss_returns[h] if r < 0)
        miss_total = sum(len(miss_returns[h]) for h in pos_horizons)
        win_rate_miss = miss_wins / miss_total if miss_total > 0 else 0

        # Best horizon: the one with largest absolute average return
        best_h = max(pos_horizons, key=lambda h: abs(avg_all[h])) if pos_horizons else 1

        # Recommendation
        n_beats = sum(1 for r in releases if r.bucket == "BEAT")
        n_misses = sum(1 for r in releases if r.bucket == "MISS")
        n_inline = sum(1 for r in releases if r.bucket == "IN_LINE")

        if win_rate_beat > 0.65 and abs(avg_beat.get(best_h, 0)) > 0.05:
            recommendation = f"Pre-position LONG {asset_name} into beats (WR: {win_rate_beat:.0%})"
        elif win_rate_miss > 0.65 and abs(avg_miss.get(best_h, 0)) > 0.05:
            recommendation = f"Pre-position SHORT {asset_name} into misses (WR: {win_rate_miss:.0%})"
        else:
            recommendation = "NO CLEAR EDGE â€” Insufficient directional bias"

        return EventPlaybookResult(
            event_name=event_name,
            asset=asset_name,
            n_events=len(releases),
            n_beats=n_beats,
            n_misses=n_misses,
            n_inline=n_inline,
            avg_return_beat=avg_beat,
            avg_return_miss=avg_miss,
            avg_return_all=avg_all,
            win_rate_beat=win_rate_beat,
            win_rate_miss=win_rate_miss,
            best_horizon=best_h,
            recommendation=recommendation,
        )

    def run_playbook(self, event_name: str,
                     assets: List[str] = None,
                     lookback_years: int = 5) -> List[EventPlaybookResult]:
        """
        Run the full playbook: analyze reaction across multiple assets.
        """
        if assets is None:
            assets = list(DEFAULT_REACTION_ASSETS.keys())

        results = []
        for asset in assets:
            result = self.analyze_reaction(event_name, asset, lookback_years)
            if result is not None:
                results.append(result)

        # Sort by |avg return at best horizon| descending
        results.sort(key=lambda r: abs(r.avg_return_all.get(r.best_horizon, 0)), reverse=True)
        return results

    def get_playbook_summary(self, event_name: str,
                             assets: List[str] = None,
                             lookback_years: int = 5) -> pd.DataFrame:
        """Get playbook results as a display-ready DataFrame."""
        results = self.run_playbook(event_name, assets, lookback_years)
        if not results:
            return pd.DataFrame()

        rows = []
        for r in results:
            unit = "bps" if _is_rate_asset(r.asset) else "%"
            rows.append({
                "Asset": r.asset,
                "Move Unit": unit,
                "N Events": r.n_events,
                "Beats": r.n_beats,
                "Misses": r.n_misses,
                "In-Line": r.n_inline,
                "Avg Ret Beat (T+1)": round(r.avg_return_beat.get(1, 0), 3),
                "Avg Ret Miss (T+1)": round(r.avg_return_miss.get(1, 0), 3),
                "Avg Ret Beat (T+5)": round(r.avg_return_beat.get(5, 0), 3),
                "Avg Ret Miss (T+5)": round(r.avg_return_miss.get(5, 0), 3),
                "Win Rate (Beat)": f"{r.win_rate_beat:.0%}",
                "Win Rate (Miss)": f"{r.win_rate_miss:.0%}",
                "Best Horizon": f"T+{r.best_horizon}",
                "Recommendation": r.recommendation,
            })

        return pd.DataFrame(rows)

    def get_reaction_chart_data(self, event_name: str, asset_name: str,
                                lookback_years: int = 5,
                                horizons: List[int] = None) -> Dict[str, pd.DataFrame]:
        """
        Get data for reaction fan chart visualization.
        
        Returns dict with keys:
            - "beat_paths": DataFrame (columns = event dates, index = horizons)
            - "miss_paths": DataFrame
            - "all_paths": DataFrame
            - "avg_beat": Series
            - "avg_miss": Series
        """
        if horizons is None:
            horizons = list(range(-5, 11))

        releases = self.get_releases(event_name, lookback_years)
        if not releases:
            return {}

        if asset_name in DEFAULT_REACTION_ASSETS:
            ticker = DEFAULT_REACTION_ASSETS[asset_name]
        else:
            ticker = asset_name
        prices = self._fetch_asset_prices(ticker, lookback_years)
        if prices.empty:
            return {}

        beat_paths = {}
        miss_paths = {}
        all_paths = {}

        for release in releases:
            rd = pd.Timestamp(release.release_date)
            if rd not in prices.index:
                idx = prices.index.searchsorted(rd)
                if idx >= len(prices.index) or idx == 0:
                    continue
                rd = prices.index[idx]

            rd_pos = prices.index.get_loc(rd)
            base_price = float(prices.iloc[rd_pos])

            path = {}
            for h in horizons:
                target_pos = rd_pos + h
                if 0 <= target_pos < len(prices):
                    target_price = float(prices.iloc[target_pos])
                    path[h] = (target_price / base_price - 1) * 100

            if len(path) > len(horizons) // 2:
                label = str(release.release_date)
                all_paths[label] = path
                if release.bucket == "BEAT":
                    beat_paths[label] = path
                elif release.bucket == "MISS":
                    miss_paths[label] = path

        result = {}
        if all_paths:
            result["all_paths"] = pd.DataFrame(all_paths).T
            result["all_paths"].columns = [str(h) for h in result["all_paths"].columns]
        if beat_paths:
            result["beat_paths"] = pd.DataFrame(beat_paths).T
        if miss_paths:
            result["miss_paths"] = pd.DataFrame(miss_paths).T

        # Average paths
        if beat_paths:
            result["avg_beat"] = pd.DataFrame(beat_paths).mean(axis=1)
        if miss_paths:
            result["avg_miss"] = pd.DataFrame(miss_paths).mean(axis=1)

        return result


# =============================================================================
# Convenience
# =============================================================================

def get_event_playbook() -> EventPlaybook:
    """Get singleton EventPlaybook instance."""
    if not hasattr(get_event_playbook, '_instance'):
        get_event_playbook._instance = EventPlaybook()
    return get_event_playbook._instance


def list_available_events() -> List[str]:
    """List all available event names."""
    return list(EVENT_CATALOG.keys())


def list_available_assets() -> List[str]:
    """List all default reaction assets."""
    return list(DEFAULT_REACTION_ASSETS.keys())


# =============================================================================
# CLI Test
# =============================================================================

if __name__ == "__main__":
    print("=== Event Playbook Test ===")
    playbook = EventPlaybook()

    print(f"\nAvailable events: {list_available_events()}")
    print(f"Available assets: {list_available_assets()}")

    print("\n1. US CPI MoM releases (last 3 years):")
    releases = playbook.get_releases("US CPI MoM", lookback_years=3)
    for r in releases[-5:]:
        print(f"  {r.release_date}: Actual={r.actual:.2f} Survey={r.survey:.2f} "
              f"Surprise={r.surprise:+.2f} â†’ {r.bucket}")

    print("\n2. Reaction analysis: US CPI MoM â†’ USDCNH:")
    result = playbook.analyze_reaction("US CPI MoM", "USDCNH", lookback_years=3)
    if result:
        print(f"  N events: {result.n_events}")
        print(f"  Beats: {result.n_beats}, Misses: {result.n_misses}")
        print(f"  Win Rate (Beat): {result.win_rate_beat:.0%}")
        print(f"  Best Horizon: T+{result.best_horizon}")
        print(f"  Recommendation: {result.recommendation}")

    print("\n3. Full Playbook Summary:")
    summary = playbook.get_playbook_summary("US CPI MoM", ["USDCNH", "EURUSD", "Gold"])
    print(summary)

    print("\n=== Test Complete ===")

