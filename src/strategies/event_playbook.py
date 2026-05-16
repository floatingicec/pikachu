# -*- coding: utf-8 -*-
"""
event_playbook.py — Macro Event Reaction Analysis Engine

Provides:
  1. Historical economic data release tracking (CPI, NFP, FOMC, etc.)
  2. Event-reaction mapping: How does asset X behave T-N to T+N around releases?
  3. Beat/Miss/In-Line bucketing based on Actual vs Consensus
  4. Fan charts and conditional return distributions
  5. Pre-trade positioning recommendations based on historical patterns

Bloomberg Tickers used:
  - Macro surprises via BDH (e.g., CPI MoM, NFP, etc.)
  - Asset prices via bdh() around event dates

Reuses:
  - api_bloomberg.py: bdh(), bdp() for data
  - macro_framework.py: Country/indicator mappings
"""

from __future__ import annotations

import pandas as pd
import numpy as np
import datetime as _dt
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field

import src.core.api_bloomberg as bw
import logging

logger = logging.getLogger(__name__)

# =============================================================================
# Event Definitions — Bloomberg Tickers
# =============================================================================

# Each event maps to:
#   - actual_ticker: Bloomberg ticker for actual release
#   - survey_ticker: Bloomberg ticker for consensus/survey
#   - frequency: "monthly", "quarterly", "8x_year" (FOMC)
#   - country: ISO country code
#   - direction: "higher_better" or "lower_better" (for determining beat/miss)

EVENT_CATALOG: Dict[str, Dict[str, str]] = {
    # ── US Events ─────────────────────────────────────────────────────
    "US CPI MoM": {
        "actual_ticker": "CPI MOM% Index",
        "survey_ticker": "CPI MOM% Index",
        "field_actual": "ACTUAL_RELEASE",
        "field_survey": "BN_SURVEY_MEDIAN",
        "frequency": "monthly",
        "country": "US",
        "direction": "higher_stronger_usd",
    },
    "US Core CPI MoM": {
        "actual_ticker": "CPUPAXFE Index",
        "survey_ticker": "CPUPAXFE Index",
        "field_actual": "ACTUAL_RELEASE",
        "field_survey": "BN_SURVEY_MEDIAN",
        "frequency": "monthly",
        "country": "US",
        "direction": "higher_stronger_usd",
    },
    "US NFP": {
        "actual_ticker": "NFP TCH Index",
        "survey_ticker": "NFP TCH Index",
        "field_actual": "ACTUAL_RELEASE",
        "field_survey": "BN_SURVEY_MEDIAN",
        "frequency": "monthly",
        "country": "US",
        "direction": "higher_stronger_usd",
    },
    "US ISM Manufacturing": {
        "actual_ticker": "NAPMPMI Index",
        "survey_ticker": "NAPMPMI Index",
        "field_actual": "ACTUAL_RELEASE",
        "field_survey": "BN_SURVEY_MEDIAN",
        "frequency": "monthly",
        "country": "US",
        "direction": "higher_stronger_usd",
    },
    "US Retail Sales MoM": {
        "actual_ticker": "RSTAMOM Index",
        "survey_ticker": "RSTAMOM Index",
        "field_actual": "ACTUAL_RELEASE",
        "field_survey": "BN_SURVEY_MEDIAN",
        "frequency": "monthly",
        "country": "US",
        "direction": "higher_stronger_usd",
    },
    "FOMC Rate Decision": {
        "actual_ticker": "FDTR Index",
        "survey_ticker": "FDTR Index",
        "field_actual": "ACTUAL_RELEASE",
        "field_survey": "BN_SURVEY_MEDIAN",
        "frequency": "8x_year",
        "country": "US",
        "direction": "higher_stronger_usd",
    },

    # ── China Events ──────────────────────────────────────────────────
    "CN CPI YoY": {
        "actual_ticker": "CNCPIYOY Index",
        "survey_ticker": "CNCPIYOY Index",
        "field_actual": "ACTUAL_RELEASE",
        "field_survey": "BN_SURVEY_MEDIAN",
        "frequency": "monthly",
        "country": "CN",
        "direction": "higher_weaker_cny",
    },
    "CN PMI Manufacturing": {
        "actual_ticker": "CPMINDX Index",
        "survey_ticker": "CPMINDX Index",
        "field_actual": "ACTUAL_RELEASE",
        "field_survey": "BN_SURVEY_MEDIAN",
        "frequency": "monthly",
        "country": "CN",
        "direction": "higher_stronger_cny",
    },
    "PBOC MLF Rate": {
        "actual_ticker": "PBOCMLF Index",
        "survey_ticker": "PBOCMLF Index",
        "field_actual": "ACTUAL_RELEASE",
        "field_survey": "BN_SURVEY_MEDIAN",
        "frequency": "monthly",
        "country": "CN",
        "direction": "lower_stronger_cny",
    },

    # ── Eurozone Events ───────────────────────────────────────────────
    "EU CPI YoY": {
        "actual_ticker": "ECCPEST Index",
        "survey_ticker": "ECCPEST Index",
        "field_actual": "ACTUAL_RELEASE",
        "field_survey": "BN_SURVEY_MEDIAN",
        "frequency": "monthly",
        "country": "EU",
        "direction": "higher_stronger_eur",
    },
    "ECB Rate Decision": {
        "actual_ticker": "EURR002W Index",
        "survey_ticker": "EURR002W Index",
        "field_actual": "ACTUAL_RELEASE",
        "field_survey": "BN_SURVEY_MEDIAN",
        "frequency": "6x_year",
        "country": "EU",
        "direction": "higher_stronger_eur",
    },

    # ── Japan Events ──────────────────────────────────────────────────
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
    "USDCNH":    "CNH Curncy",
    "EURUSD":    "EUR Curncy",
    "USDJPY":    "JPY Curncy",
    "GBPUSD":    "GBP Curncy",
    "AUDUSD":    "AUD Curncy",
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
    actual: float
    survey: float
    surprise: float       # actual - survey
    surprise_pct: float   # (actual - survey) / |survey| * 100
    bucket: str           # "BEAT", "MISS", "IN_LINE"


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

    def __init__(self):
        self._release_cache: Dict[str, pd.DataFrame] = {}
        self._price_cache: Dict[str, pd.DataFrame] = {}

    # ─── Release Date Fetching ───────────────────────────────────────────

    def get_releases(self, event_name: str,
                     lookback_years: int = 5) -> List[EventRelease]:
        """
        Fetch historical releases for an economic event.
        Uses Bloomberg ECO_RELEASE_DT and ACTUAL_RELEASE fields.
        """
        if event_name not in EVENT_CATALOG:
            logger.info(f"[playbook] Unknown event: {event_name}")
            return []

        info = EVENT_CATALOG[event_name]
        ticker = info["actual_ticker"]
        start = _dt.datetime.now() - _dt.timedelta(days=lookback_years * 365)
        end = _dt.datetime.now()

        try:
            # Fetch actual and survey values as time series
            fields = ["PX_LAST"]
            
            try:
                import duckdb
                con = duckdb.connect("U:/pythonN/riskv.duckdb")
                con.execute("CREATE TABLE IF NOT EXISTS event_indicator_cache (ticker VARCHAR, date DATE, px_last DOUBLE, PRIMARY KEY (ticker, date))")
                q = f"SELECT date, px_last FROM event_indicator_cache WHERE ticker = ? AND date >= ? ORDER BY date"
                cached_df = con.sql(q, [ticker, start.strftime('%Y-%m-%d')]).df().set_index('date')
                if not cached_df.empty and (end.date() - cached_df.index[-1].date()).days <= 3:
                    df = cached_df
                    df.index = pd.to_datetime(df.index)
                else:
                    df = bw.bdh([ticker], fields, start, end)
                    if df is not None and not df.empty:
                        con.execute("DELETE FROM event_indicator_cache WHERE ticker = ?", [ticker])
                        cache_df = pd.DataFrame({'ticker': ticker, 'date': df.index.date, 'px_last': df.iloc[:, 0].astype(float).values})
                        con.execute("INSERT INTO event_indicator_cache SELECT * FROM cache_df")
            except Exception:
                df = bw.bdh([ticker], fields, start, end)

            if df is None or df.empty:
                logger.info(f"[playbook] No data for {event_name}")
                return []

            # For economic indicators, PX_LAST gives the actual release value
            # We need to detect "release days" where the value changes
            series = df.iloc[:, 0].astype(float)
            changes = series.diff().abs()

            # Release days = days where the value changed
            release_mask = changes > 0
            release_dates = series.index[release_mask]

            releases = []
            surprise_threshold = 0.05  # ±0.05 for in-line

            for rd in release_dates:
                actual = float(series.loc[rd])
                # Survey approximation: use the prior value as a crude proxy
                # In production, use BN_SURVEY_MEDIAN via bdp() with ECO date overrides
                idx_pos = series.index.get_loc(rd)
                if idx_pos < 1:
                    continue
                prior = float(series.iloc[idx_pos - 1])
                survey = prior  # Approximation

                surprise = actual - survey
                surprise_pct = (surprise / abs(survey) * 100) if survey != 0 else 0

                # Bucket
                if abs(surprise_pct) < surprise_threshold * 100:
                    bucket = "IN_LINE"
                elif surprise > 0:
                    bucket = "BEAT"
                else:
                    bucket = "MISS"

                releases.append(EventRelease(
                    event_name=event_name,
                    release_date=rd.date() if hasattr(rd, 'date') else rd,
                    actual=actual,
                    survey=survey,
                    surprise=surprise,
                    surprise_pct=surprise_pct,
                    bucket=bucket,
                ))

            return releases

        except Exception as e:
            logger.error(f"[playbook] Error fetching releases for {event_name}: {e}")
            return []

    # ─── Asset Reaction Analysis ─────────────────────────────────────────

    def _fetch_asset_prices(self, asset_ticker: str,
                            lookback_years: int = 5) -> pd.Series:
        """Fetch daily prices for an asset."""
        cache_key = f"{asset_ticker}_{lookback_years}"
        if cache_key in self._price_cache:
            return self._price_cache[cache_key]

        start = _dt.datetime.now() - _dt.timedelta(days=lookback_years * 365 + 30)
        end = _dt.datetime.now()

        try:
            import duckdb
            con = duckdb.connect("U:/pythonN/riskv.duckdb")
            con.execute("CREATE TABLE IF NOT EXISTS event_price_cache (ticker VARCHAR, date DATE, px_last DOUBLE, PRIMARY KEY (ticker, date))")
            q = f"SELECT date, px_last FROM event_price_cache WHERE ticker = ? AND date >= ? ORDER BY date"
            cached_df = con.sql(q, [asset_ticker, start.strftime('%Y-%m-%d')]).df().set_index('date')
            if not cached_df.empty and (end.date() - cached_df.index[-1].date()).days <= 3:
                series = cached_df['px_last'].astype(float)
                series.index = pd.to_datetime(series.index)
                self._price_cache[cache_key] = series
                return series
        except Exception:
            pass

        df = bw.bdh([asset_ticker], "PX_LAST", start, end)
        if df is None or df.empty:
            return pd.Series(dtype=float)

        series = df.iloc[:, 0].astype(float)
        
        try:
            import duckdb
            con = duckdb.connect("U:/pythonN/riskv.duckdb")
                    con.execute("DELETE FROM event_price_cache WHERE ticker = ?", [asset_ticker])
            cache_df = pd.DataFrame({'ticker': asset_ticker, 'date': series.index.date, 'px_last': series.values})
            con.execute("INSERT INTO event_price_cache SELECT * FROM cache_df")
        except Exception:
            pass
            
        self._price_cache[cache_key] = series
        return series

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
            recommendation = "NO CLEAR EDGE — Insufficient directional bias"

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
            rows.append({
                "Asset": r.asset,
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
              f"Surprise={r.surprise:+.2f} → {r.bucket}")

    print("\n2. Reaction analysis: US CPI MoM → USDCNH:")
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
