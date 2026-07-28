# -*- coding: utf-8 -*-
"""
macro_runner.py — Pikachu Macro Framework Runner

Ties together:
  1. Data fetching (macro_data_fetcher)
  2. Scoring (macro_scoring)
  3. Storage (macro_storage)

Usage:
    from macro_runner import MacroRunner

    runner = MacroRunner()
    results = runner.run_full_pipeline()  # Fetch + Score + Save
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Dict, List, Optional, Tuple

import pandas as pd

from src.data import dao
from src.strategies.macro_framework import COUNTRY_INFO, DEFAULT_WEIGHTS
from src.data.macro_data_fetcher import MacroDataCollector, fetch_macro_data
from src.strategies.macro_scoring import MacroScoringEngine, compute_all_scores
from src.data.macro_storage import (
    init_all_schemas,
    save_all,
    load_scores_duckdb,
    load_macro_data_duckdb,
)

logger = logging.getLogger(__name__)

# Try to import ticker map
try:
    from src.strategies.macro_tickers import BBG_ECST_TICKERS, MACRO_COUNTRIES_LIST
    DEFAULT_COUNTRIES = MACRO_COUNTRIES_LIST
except ImportError:
    BBG_ECST_TICKERS = {}
    DEFAULT_COUNTRIES = ["CN", "KR", "US", "SG", "TH"]


# =============================================================================
# Macro Runner
# =============================================================================

class MacroRunner:
    """
    Main runner for the macro framework pipeline.

    Usage:
        runner = MacroRunner()
        runner.run_full_pipeline()  # Fetch + Score + Save

        # Or step by step:
        runner.fetch_data()
        runner.compute_scores()
        runner.save()
    """

    def __init__(
        self,
        countries: Optional[List[str]] = None,
        weights: Optional[Dict[str, float]] = None,
        lookback_years: int = 10,
    ):
        self.countries = countries or DEFAULT_COUNTRIES
        self.weights = weights or DEFAULT_WEIGHTS.copy()
        self.lookback_years = lookback_years

        self._raw_data: Dict[str, pd.DataFrame] = {}
        self._scores: Dict[str, "CountryScore"] = {}
        self._scores_df: Optional[pd.DataFrame] = None
        self._last_run: Optional[datetime] = None

    def fetch_data(self) -> Dict[str, pd.DataFrame]:
        """Fetch raw macro data from Bloomberg (primary) and free APIs."""
        logger.info(f"Fetching macro data for {self.countries}...")
        collector = MacroDataCollector(self.countries, bbg_ticker_map=BBG_ECST_TICKERS)
        self._raw_data = collector.fetch_all(lookback_years=self.lookback_years)
        logger.info(f"Fetched data for {len(self._raw_data)} countries")
        return self._raw_data

    def compute_scores(self) -> Dict[str, "CountryScore"]:
        """Compute macro scores from raw data."""
        if not self._raw_data:
            logger.warning("No raw data — run fetch_data() first")
            return {}

        logger.info("Computing macro scores...")
        engine = MacroScoringEngine()
        self._scores = engine.compute_scores(
            self._raw_data,
            weights=self.weights,
            countries=self.countries,
        )
        self._scores_df = engine.get_scores_dataframe()
        logger.info("Scores computed")
        return self._scores

    def save(
        self,
        sync_to_maria: bool = False,
    ) -> Dict[str, int]:
        """Save scores to DuckDB (and optionally MariaDB)."""
        if not self._scores:
            logger.warning("No scores to save — run compute_scores() first")
            return {}

        # Convert scores to dicts
        scores_list = [
            cs.to_dict() for cs in self._scores.values()
        ]

        results = save_all(
            data=self._raw_data,
            scores=scores_list,
            sync_to_maria=sync_to_maria,
        )
        logger.info(f"Saved: {results}")
        return results

    def run_full_pipeline(
        self,
        sync_to_maria: bool = False,
    ) -> Tuple[Dict[str, "CountryScore"], pd.DataFrame]:
        """
        Run the full pipeline: fetch + score + save.

        Args:
            sync_to_maria: Whether to also backup to MariaDB

        Returns:
            (scores_dict, scores_dataframe)
        """
        self.fetch_data()
        self.compute_scores()
        self.save(sync_to_maria=sync_to_maria)
        self._last_run = datetime.now()
        return self._scores, self._scores_df

    def get_rankings(self) -> pd.DataFrame:
        """Get composite score rankings."""
        if self._scores_df is None:
            return pd.DataFrame()
        return self._scores_df[[
            "country_code", "country_name", "composite_score", "overall_sentiment"
        ]].sort_values("composite_score", ascending=False)

    def get_angle_ranking(self, angle: str) -> pd.DataFrame:
        """Get rankings for a specific angle."""
        if self._scores_df is None:
            return pd.DataFrame()

        angle_col = f"{angle}_score"
        if angle_col not in self._scores_df.columns:
            return pd.DataFrame()

        df = self._scores_df[[
            "country_code", "country_name", angle_col, f"{angle}_sentiment"
        ]].copy()
        df.columns = ["country_code", "country_name", "score", "sentiment"]
        df = df.sort_values("score", ascending=False)
        df["rank"] = range(1, len(df) + 1)
        return df[["rank", "country_code", "country_name", "score", "sentiment"]]

    def get_top_countries(
        self,
        n: int = 3,
        by_angle: Optional[str] = None,
    ) -> List[str]:
        """Get top N countries."""
        if by_angle:
            df = self.get_angle_ranking(by_angle)
            return df.head(n)["country_code"].tolist()
        else:
            return self.get_rankings().head(n)["country_code"].tolist()

    @property
    def scores(self) -> Dict[str, "CountryScore"]:
        return self._scores

    @property
    def scores_dataframe(self) -> pd.DataFrame:
        return self._scores_df

    @property
    def last_run(self) -> Optional[datetime]:
        return self._last_run


# =============================================================================
# Convenience Functions
# =============================================================================

def run_macro_framework(
    countries: Optional[List[str]] = None,
    sync_to_maria: bool = False,
) -> Tuple[Dict[str, "CountryScore"], pd.DataFrame]:
    """
    Run the full macro framework pipeline.

    Usage:
        scores, df = run_macro_framework()
    """
    runner = MacroRunner(countries=countries)
    return runner.run_full_pipeline(sync_to_maria=sync_to_maria)


def load_cached_scores(
    countries: Optional[List[str]] = None,
    *,
    data_access=None,
) -> pd.DataFrame:
    """
    Load the latest governed scores through the unified DAO.

    Returns latest scores for given countries (or all if not specified).
    """
    access = data_access or dao
    selected = countries or DEFAULT_COUNTRIES
    try:
        frame = access.datasets.load(
            "macro.scores.latest_all",
            filters={},
        ).require_usable()
    except Exception as exc:
        logger.warning("Governed macro scores are unavailable: %s", exc)
        return pd.DataFrame()
    required = {"country_code", "report_date", "composite_score"}
    missing = sorted(required.difference(frame.columns))
    if missing:
        logger.warning(
            "Governed macro scores are missing columns: %s", ", ".join(missing)
        )
        return pd.DataFrame()
    return frame.loc[frame["country_code"].isin(selected)].reset_index(drop=True)


def load_cached_data(
    countries: Optional[List[str]] = None,
    angles: Optional[List[str]] = None,
) -> Dict[str, pd.DataFrame]:
    """
    Load cached raw data from DuckDB.
    """
    df = load_macro_data_duckdb(countries=countries, angles=angles)
    result = {}
    for cc, group in df.groupby("country_code"):
        result[cc] = group
    return result


# =============================================================================
# CLI Test
# =============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    print("=== Macro Framework Runner Test ===")

    # Initialize schemas
    print("\n1. Initializing storage schemas...")
    init_all_schemas()

    # Run pipeline
    print("\n2. Running full pipeline...")
    runner = MacroRunner()
    scores, df = runner.run_full_pipeline()

    print(f"\nScores computed for {len(scores)} countries")

    # Display rankings
    print("\nComposite Rankings:")
    rankings = runner.get_rankings()
    print(rankings.to_string(index=False))

    # Display BOP rankings
    print("\nBOP Rankings:")
    bop = runner.get_angle_ranking("bop")
    print(bop.to_string(index=False))

    print(f"\nLast run: {runner.last_run}")
