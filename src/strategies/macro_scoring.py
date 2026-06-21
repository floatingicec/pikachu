# -*- coding: utf-8 -*-
"""
macro_scoring.py — Pikachu Macro Scoring Engine

Z-score normalization and composite scoring for the 9-angle macro framework.

Methodology:
  1. For each angle, collect all metrics across countries
  2. Z-score normalize within peer group (cross-country comparison)
  3. Map z-score to 0-100 score (z=0 → 50, z=±2 → 0/100)
  4. Apply directional adjustment based on whether higher is better
  5. Compute weighted composite score
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.strategies.macro_framework import (
    DEFAULT_WEIGHTS,
    CountryScore,
    AngleScore,
    MacroFramework,
    MacroFrameworkConfig,
    COUNTRY_INFO,
)

logger = logging.getLogger(__name__)

# =============================================================================
# Directionality: Which direction is "good" for each metric?
# Using IMF abbreviated indicator codes
# =============================================================================

# True = higher value is better (bullish)
# False = lower value is better (bearish)
# None = context dependent (score as neutral = 50)

METRIC_DIRECTIONALITY: Dict[str, bool] = {
    # Balance of Payments / Current Account
    "CA_GDP": True,      # CA surplus is good
    "RES_TOTAL": True,   # More reserves is better
    "RES_M": True,       # More months of import cover is better
    "CA_BAL": True,     # CA Balance surplus is good

    # Inflation
    "CPI_Y": None,       # Context: moderate inflation vs deflation
    "PPI_Y": None,      # Context: moderate inflation vs deflation
    "CPIC_Y": None,     # Core CPI

    # Growth
    "NGDP_R_K": True,   # Real GDP growth
    "PMI_M": True,      # Above 50 = expansion
    "IND_R_K": True,    # Industrial production growth

    # Financial Condition Index
    "CS_BPS": False,    # Lower credit spread is better
    "EQ_VOL": False,    # Lower volatility is better
    "EQ_IDX": True,     # Higher equity markets = better sentiment

    # Monetary Policy
    "PC": None,         # Context dependent
    "RREAL": True,      # Positive real rate is good
    "RD_US": None,      # Context dependent (currency perspective)

    # Government Finance Statistics
    "GGXWDG_NGDP": False,  # Lower debt is better
    "GGXCLB_NGDP": True,   # Surplus is better
    "SPREAD_SOV": False,    # Lower sovereign spread is better

    # Terms of Trade
    "TT_PI": True,      # Higher = improving
    "X_COMM": None,     # Context dependent
    "M_EN": False,      # Lower energy dependence is better

    # Capital Account / Flows
    "FDI_KA": True,     # FDI inflows are good
    "PF_KA": True,      # Portfolio inflows indicate confidence
    "RES_A": True,      # Higher reserves adequacy is good

    # World Governance Indicators
    "WGI_PV": True,    # Higher political stability is good
    "WGI_PU": False,    # Lower policy uncertainty is better
}


# =============================================================================
# Sentiment Thresholds
# =============================================================================

SENTIMENT_THRESHOLDS = {
    "bullish": 60.0,   # score >= 60 → bullish
    "neutral": 40.0,    # 40 <= score < 60 → neutral
    "bearish": 0.0,    # score < 40 → bearish
}


# =============================================================================
# Scoring Functions
# =============================================================================

def z_score_normalize(series: pd.Series) -> pd.Series:
    """
    Z-score normalize a series.

    Returns:
        Series with z-scores
    """
    mean = series.mean()
    std = series.std()

    if std == 0:
        return pd.Series(0.0, index=series.index)

    return (series - mean) / std


def z_to_score(z: float, higher_is_better: bool = True) -> float:
    """
    Convert z-score to 0-100 score.

    Args:
        z: Z-score
        higher_is_better: If True, higher z → higher score

    Returns:
        Score from 0 to 100
    """
    if not higher_is_better:
        z = -z  # Flip direction

    # Scale: z=0 → 50, z=±2 → 0/100
    raw_score = 50.0 + z * 25

    # Clamp to 0-100
    return max(0.0, min(100.0, raw_score))


def compute_metric_score(
    values: pd.Series,
    directionality: Optional[bool] = None,
) -> Tuple[float, str]:
    """
    Compute score for a metric given cross-country values.

    Args:
        values: Series of values across countries
        directionality: True=higher is better, False=lower is better, None=auto

    Returns:
        (score, sentiment)
    """
    if values.empty or values.isna().all():
        return 50.0, "neutral"

    # If only one value, return neutral
    if len(values.dropna()) < 2:
        return 50.0, "neutral"

    # Z-score normalize
    z_scores = z_score_normalize(values.dropna())

    # For directionality, use most common or infer
    if directionality is None:
        # Default: higher is better
        directionality = True

    # Compute score
    latest_value = z_scores.iloc[-1]
    score = z_to_score(latest_value, directionality)

    # Determine sentiment
    if score >= SENTIMENT_THRESHOLDS["bullish"]:
        sentiment = "bullish"
    elif score < SENTIMENT_THRESHOLDS["bearish"]:
        sentiment = "bearish"
    else:
        sentiment = "neutral"

    return round(score, 2), sentiment


def compute_angle_score(
    df: pd.DataFrame,
    angle: str,
) -> Tuple[float, str, float]:
    """
    Compute aggregate score for an angle across all metrics.

    Args:
        df: DataFrame with columns: country_code, indicator_code, metric_name, value
        angle: The macro angle

    Returns:
        (score, sentiment, confidence)
    """
    if df.empty:
        return 50.0, "neutral", 0.0

    # Group by indicator_code and compute score
    metric_scores = []
    group_col = "indicator" if "indicator" in df.columns else "indicator_code"
    for indicator_code, group in df.groupby(group_col):
        val_col = "value" if "value" in group.columns else "metric_value"
        values = group.set_index("country_code")[val_col]
        direction = METRIC_DIRECTIONALITY.get(indicator_code, True)
        score, _ = compute_metric_score(values, direction)
        metric_scores.append(score)

    if not metric_scores:
        return 50.0, "neutral", 0.0

    # Average across metrics (simple average)
    avg_score = np.mean(metric_scores)

    # Confidence based on data coverage
    confidence = min(1.0, len(metric_scores) / 5)  # 5+ metrics = full confidence

    # Sentiment
    if avg_score >= SENTIMENT_THRESHOLDS["bullish"]:
        sentiment = "bullish"
    elif avg_score < SENTIMENT_THRESHOLDS["bearish"]:
        sentiment = "bearish"
    else:
        sentiment = "neutral"

    return round(avg_score, 2), sentiment, round(confidence, 2)


# =============================================================================
# Macro Scoring Engine
# =============================================================================

class MacroScoringEngine:
    """
    Scoring engine for the 9-angle macro framework.

    Usage:
        engine = MacroScoringEngine()
        scores = engine.compute_scores(raw_data, weights=DEFAULT_WEIGHTS)
    """

    def __init__(self):
        self._scores: Dict[str, CountryScore] = {}

    def compute_scores(
        self,
        data: Dict[str, pd.DataFrame],
        weights: Optional[Dict[str, float]] = None,
        countries: Optional[List[str]] = None,
    ) -> Dict[str, CountryScore]:
        """
        Compute scores for all countries.

        Args:
            data: Dict mapping country_code to DataFrame with raw macro data
            weights: Optional override for default weights
            countries: List of country codes to process

        Returns:
            Dict mapping country_code to CountryScore
        """
        if weights is None:
            weights = DEFAULT_WEIGHTS.copy()

        if countries is None:
            countries = list(data.keys())

        self._scores = {}

        for cc in countries:
            if cc not in data:
                continue

            df = data[cc]
            cs = self._compute_country_score(cc, df, weights)
            self._scores[cc] = cs

        self._compute_composite(weights)
        return self._scores

    def _compute_country_score(
        self,
        country_code: str,
        df: pd.DataFrame,
        weights: Dict[str, float],
    ) -> CountryScore:
        """Compute per-angle scores for a country."""
        cs = CountryScore(
            country_code=country_code,
            report_date=date.today(),
            weights=weights,
        )

        # Group by angle
        for angle, angle_df in df.groupby("angle"):
            if angle_df.empty:
                continue

            score, sentiment, confidence = compute_angle_score(angle_df, angle)

            # Create metrics list
            val_col = "value" if "value" in angle_df.columns else "metric_value"
            date_col = "report_date" if "report_date" in angle_df.columns else "date"
            name_col = "metric_name" if "metric_name" in angle_df.columns else "indicator"
            metrics = [
                dict(
                    country_code=row["country_code"],
                    angle=angle,
                    metric_name=row[name_col],
                    value=row[val_col],
                    report_date=row[date_col],
                    source=row.get("source", "unknown"),
                )
                for _, row in angle_df.iterrows()
            ]

            cs.scores[angle] = AngleScore(
                angle=angle,
                score=score,
                confidence=confidence,
                metrics=metrics,
                sentiment=sentiment,
            )

        return cs

    def _compute_composite(self, weights: Dict[str, float]):
        """Compute weighted composite scores."""
        for cc, cs in self._scores.items():
            total_weight = 0.0
            weighted_sum = 0.0

            for angle, weight in weights.items():
                if angle in cs.scores:
                    score = cs.scores[angle]
                    weighted_sum += score.score * weight
                    total_weight += weight

            if total_weight > 0:
                cs.composite_score = weighted_sum / total_weight
            else:
                cs.composite_score = 50.0

            # Overall sentiment based on scores
            all_scores = [s.score for s in cs.scores.values()]
            if all_scores:
                avg = np.mean(all_scores)
                if avg >= SENTIMENT_THRESHOLDS["bullish"]:
                    cs.overall_sentiment = "bullish"
                elif avg < SENTIMENT_THRESHOLDS["bearish"]:
                    cs.overall_sentiment = "bearish"
                else:
                    cs.overall_sentiment = "neutral"

    def get_scores_dataframe(self) -> pd.DataFrame:
        """Get all scores as a DataFrame."""
        rows = []
        for cc, cs in self._scores.items():
            row = {
                "country_code": cc,
                "country_name": COUNTRY_INFO.get(cc, {}).get("name", cc),
                "currency": COUNTRY_INFO.get(cc, {}).get("currency", ""),
                "report_date": cs.report_date,
                "composite_score": round(cs.composite_score, 2),
                "overall_sentiment": cs.overall_sentiment,
            }

            # Add per-angle scores
            for angle, score in cs.scores.items():
                row[f"{angle}_score"] = score.score
                row[f"{angle}_sentiment"] = score.sentiment
                row[f"{angle}_confidence"] = score.confidence

            rows.append(row)

        df = pd.DataFrame(rows)
        df = df.sort_values("composite_score", ascending=False)
        return df

    def get_angle_ranking(self, angle: str) -> pd.DataFrame:
        """Get ranking of countries by specific angle score."""
        rows = []
        for cc, cs in self._scores.items():
            if angle in cs.scores:
                s = cs.scores[angle]
                rows.append({
                    "rank": 0,
                    "country_code": cc,
                    "country_name": COUNTRY_INFO.get(cc, {}).get("name", cc),
                    "score": s.score,
                    "sentiment": s.sentiment,
                    "confidence": s.confidence,
                })

        df = pd.DataFrame(rows)
        df = df.sort_values("score", ascending=False)
        df["rank"] = range(1, len(df) + 1)
        return df[["rank", "country_code", "country_name", "score", "sentiment", "confidence"]]

    def get_top_countries(self, n: int = 3, by_angle: Optional[str] = None) -> List[str]:
        """Get top N countries by score."""
        if by_angle:
            df = self.get_angle_ranking(by_angle)
            return df.head(n)["country_code"].tolist()
        else:
            df = self.get_scores_dataframe()
            return df.head(n)["country_code"].tolist()


# =============================================================================
# Convenience Functions
# =============================================================================

def compute_all_scores(
    data: Dict[str, pd.DataFrame],
    weights: Optional[Dict[str, float]] = None,
) -> Dict[str, CountryScore]:
    """
    Compute all macro scores given raw data.

    Usage:
from src.data.macro_data_fetcher import fetch_macro_data
from src.strategies.macro_scoring import compute_all_scores

        data = fetch_macro_data(["CN", "KR", "US", "SG", "TH"])
        scores = compute_all_scores(data)
    """
    engine = MacroScoringEngine()
    return engine.compute_scores(data, weights=weights)


def get_composite_rankings(scores: Dict[str, CountryScore]) -> pd.DataFrame:
    """Get composite score rankings."""
    rows = []
    for cc, cs in scores.items():
        rows.append({
            "country_code": cc,
            "country_name": COUNTRY_INFO.get(cc, {}).get("name", cc),
            "composite_score": cs.composite_score,
            "sentiment": cs.overall_sentiment,
        })

    df = pd.DataFrame(rows)
    df = df.sort_values("composite_score", ascending=False)
    return df


# =============================================================================
# Goldman Sachs Financial Conditions Index (FCI) Model
# =============================================================================

GS_FCI_WEIGHTS = {
    "real_short_rate": 0.20,
    "real_long_rate": 0.20,
    "credit_spreads": 0.25,
    "equity_return": 0.25,
    "fx_rate": 0.10,
}


class GoldmanFCIModel:
    """
    Goldman Sachs Financial Conditions Index model.

    FCI = -0.20 * real_short_rate
          -0.20 * real_long_rate
          -0.25 * credit_spreads
          +0.25 * equity_return
          +0.10 * fx_rate

    Positive FCI change → easing financial conditions (bullish for risk assets)
    Negative FCI change → tightening financial conditions (bearish for risk assets)

    Components are normalized to z-scores before weighting.
    """

    def __init__(self, weights: Optional[Dict[str, float]] = None):
        self.weights = weights or GS_FCI_WEIGHTS.copy()

    def compute_fci(
        self,
        short_rate: Optional[float] = None,
        long_rate: Optional[float] = None,
        credit_spread: Optional[float] = None,
        equity_return: Optional[float] = None,
        fx_appreciation: Optional[float] = None,
        inflation: Optional[float] = None,
        policy_rate: Optional[float] = None,
    ) -> Tuple[float, Dict[str, float]]:
        """
        Compute FCI from raw inputs.

        Args:
            short_rate: 3-month interest rate (annualized)
            long_rate: 10-year bond yield (annualized)
            credit_spread: IG or HY credit spread (bps)
            equity_return: Real equity return (%)
            fx_appreciation: Trade-weighted FX appreciation (%)
            inflation: CPI inflation (%)
            policy_rate: Central bank policy rate (%)

        Returns:
            (fci_score, component_dict)
        """
        components = {}

        # Real short rate = policy rate - inflation
        if policy_rate is not None and inflation is not None:
            real_short = policy_rate - inflation
        elif short_rate is not None and inflation is not None:
            real_short = short_rate - inflation
        else:
            real_short = 0.0

        # Real long rate = 10Y yield - inflation
        if long_rate is not None and inflation is not None:
            real_long = long_rate - inflation
        else:
            real_long = 0.0

        # Score real rates (lower is better for FCI)
        if real_short != 0:
            components["real_short_rate"] = -real_short
        if real_long != 0:
            components["real_long_rate"] = -real_long

        # Credit spreads (lower is better)
        if credit_spread is not None:
            components["credit_spreads"] = -credit_spread / 100.0  # Convert bps to %

        # Equity return (higher is better)
        if equity_return is not None:
            components["equity_return"] = equity_return

        # FX appreciation (higher is better for currency)
        if fx_appreciation is not None:
            components["fx_rate"] = fx_appreciation

        if not components:
            return 50.0, {}

        # Normalize to z-scores
        z_components = self._normalize_components(components)

        # Compute weighted FCI
        fci = 50.0  # Neutral baseline
        for comp, z_score in z_components.items():
            weight = self.weights.get(comp, 0.0)
            fci += z_score * weight * 25  # Scale: ±2 z → ±25 pts

        fci = max(0.0, min(100.0, fci))
        return round(fci, 2), components

    def _normalize_components(self, components: Dict[str, float]) -> Dict[str, float]:
        """Z-score normalize components."""
        if not components:
            return {}

        values = np.array(list(components.values()))
        mean = np.mean(values)
        std = np.std(values)

        if std == 0:
            return {k: 0.0 for k in components}

        z_scores = (values - mean) / std
        return {k: z for k, z in zip(components.keys(), z_scores)}

    def get_fci_signal(self, fci_score: float, threshold: float = 5.0) -> str:
        """
        Get trading signal from FCI score.

        Args:
            fci_score: Current FCI score
            threshold: Change threshold for signal

        Returns:
            "easing", "tightening", or "neutral"
        """
        if fci_score > 50 + threshold:
            return "easing"
        elif fci_score < 50 - threshold:
            return "tightening"
        else:
            return "neutral"


def compute_fci_from_dataframe(
    df: pd.DataFrame,
    country_code: str,
    weights: Optional[Dict[str, float]] = None,
) -> Tuple[float, Dict[str, float]]:
    """
    Compute FCI from a country's macro DataFrame.

    Looks for relevant indicators in the DataFrame.

    Args:
        df: DataFrame with columns: indicator, value
        country_code: Country code
        weights: Optional FCI weights override

    Returns:
        (fci_score, components)
    """
    model = GoldmanFCIModel(weights)

    # Extract relevant values from DataFrame
    indicator_map = {
        "RATE_3M": "short_rate",
        "YIELD_10Y": "long_rate",
        "CPI_YOY": "inflation",
        "RATE_3M": "policy_rate",
        "CS_IG": "credit_spread",
        "CS_HY": "credit_spread",
        "EQUITY_RETURN": "equity_return",
        "FX_EFFECTIVE": "fx_appreciation",
    }

    def _map_indicator(row):
        indicator = str(row.get("indicator", "")).upper()
        value = row.get("value")
        if value is None or pd.isna(value):
            return None
        for pattern, key in indicator_map.items():
            if pattern in indicator:
                return (key, float(value))
        return None

    mapped = df.apply(_map_indicator, axis=1).dropna().tolist()
    values = {}
    for item in mapped:
        if item is not None:
            key, val = item
            if key not in values:
                values[key] = val

    return model.compute_fci(**values)


# =============================================================================
# CLI Test
# =============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    print("=== Macro Scoring Engine Test ===")

    # Create sample data
    import numpy as np
    from datetime import date

    sample_data = {}
    countries = ["CN", "KR", "US", "SG", "TH"]
    angles = ["bop", "inflation", "growth", "financial", "monetary",
               "fiscal", "tot", "capital_flows", "political"]

    for cc in countries:
        rows = []
        for angle in angles:
            for metric in ["metric_a", "metric_b"]:
                rows.append({
                    "country_code": cc,
                    "report_date": date.today(),
                    "angle": angle,
                    "metric_name": metric,
                    "value": np.random.randn() * 10 + 50,
                    "source": "test",
                })
        sample_data[cc] = pd.DataFrame(rows)

    print(f"\nSample data: {len(sample_data)} countries")

    # Compute scores
    engine = MacroScoringEngine()
    scores = engine.compute_scores(sample_data)

    print(f"\nComputed {len(scores)} country scores")

    # Display rankings
    df = engine.get_scores_dataframe()
    print("\nComposite Rankings:")
    print(df[["country_code", "country_name", "composite_score", "overall_sentiment"]])

    # Display BOP rankings
    print("\nBOP Angle Rankings:")
    bop_df = engine.get_angle_ranking("bop")
    print(bop_df)
