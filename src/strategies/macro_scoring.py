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

INFLATION_INDICATOR_CODES = frozenset({"CPI_Y", "CPIC_Y", "PPI_Y"})

INFLATION_TARGET_BANDS: Dict[str, Tuple[float, float]] = {
    "US": (2.0, 1.5), "GB": (2.0, 1.5), "DE": (2.0, 1.5), "FR": (2.0, 1.5),
    "IT": (2.0, 1.5), "CA": (2.0, 1.5), "JP": (2.0, 1.5), "KR": (2.0, 1.5),
    "SG": (2.0, 1.5), "TW": (2.0, 1.5), "NZ": (2.0, 1.5), "TH": (2.0, 1.5),
    "AU": (2.5, 1.5), "CN": (2.5, 1.5), "ID": (2.5, 1.5), "MY": (2.5, 1.5),
    "PH": (3.0, 1.5),
    "IN": (4.0, 2.0), "VN": (4.0, 2.0),
}


def score_inflation_target_deviation(value: float, country_code: Optional[str] = None) -> float:
    """Score inflation YoY % against central bank target band (0-100, deflation penalized)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 50.0
    if not np.isfinite(v):
        return 50.0
    target, tol = INFLATION_TARGET_BANDS.get(str(country_code or "").upper(), (2.0, 1.5))
    dev = abs(v - target)
    deflation_penalty = 10.0 if v < 0.0 else 0.0
    raw = 90.0 - 40.0 * (dev / max(tol, 0.5)) - deflation_penalty
    return max(0.0, min(100.0, round(raw, 2)))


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
    "OUTPUT_GAP": True, # Positive output gap indicates above-potential growth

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
    "neutral": 40.0,   # 40 <= score < 60 → neutral
    "bearish": 40.0,   # score < 40 → bearish
}


def _classify_sentiment(score: float) -> str:
    """Classify a 0-100 macro score into bullish / neutral / bearish."""
    if score >= SENTIMENT_THRESHOLDS["bullish"]:
        return "bullish"
    if score < SENTIMENT_THRESHOLDS["neutral"]:
        return "bearish"
    return "neutral"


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

    if std == 0 or pd.isna(std):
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

    # For directionality: None means context-dependent -> neutral 50.0
    if directionality is None:
        return 50.0, "neutral"

    # Compute score
    latest_value = float(z_scores.iloc[-1])
    score = z_to_score(latest_value, bool(directionality))
    sentiment = _classify_sentiment(score)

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
        if str(indicator_code) in INFLATION_INDICATOR_CODES:
            per_cc = [
                score_inflation_target_deviation(float(v), str(cc))
                for cc, v in pd.to_numeric(values, errors="coerce").dropna().items()
            ]
            metric_scores.append(float(np.mean(per_cc)) if per_cc else 50.0)
            continue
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
    sentiment = _classify_sentiment(float(avg_score))

    return round(float(avg_score), 2), sentiment, round(confidence, 2)


def _collect_valid_frames(
    data: Dict[str, pd.DataFrame],
    countries: List[str],
) -> List[pd.DataFrame]:
    """Collect non-empty per-country frames with guaranteed country_code column."""
    frames: List[pd.DataFrame] = []
    for cc in countries:
        df_cc = data.get(cc)
        if df_cc is None or df_cc.empty:
            continue
        tmp = df_cc.copy()
        if "country_code" not in tmp.columns:
            tmp["country_code"] = cc
        frames.append(tmp)
    return frames


def _score_peer_group(grp: pd.DataFrame, ind_code: str) -> List[Tuple[str, float]]:
    """Compute cross-sectional directional 0-100 scores for one (angle, indicator)."""
    code = str(ind_code)
    if code in INFLATION_INDICATOR_CODES:
        return [
            (str(row["country_code"]), score_inflation_target_deviation(float(row["_num_val"]), str(row["country_code"])))
            for _, row in grp.iterrows()
        ]
    direction = METRIC_DIRECTIONALITY.get(code, True)
    if len(grp) < 2 or direction is None:
        return [(str(cc_val), 50.0) for cc_val in grp["country_code"]]
    z_vals = z_score_normalize(grp.set_index("country_code")["_num_val"])
    return [
        (str(cc_val), z_to_score(float(zv), bool(direction)) if pd.notna(zv) else 50.0)
        for cc_val, zv in z_vals.items()
    ]


def _build_peer_scores(
    valid_frames: List[pd.DataFrame],
) -> Dict[Tuple[str, str], List[float]]:
    """Build cross-country latest-observation peer scores keyed by (country, angle)."""
    panel = pd.concat(valid_frames, ignore_index=True)
    val_col = "value" if "value" in panel.columns else "metric_value"
    ind_col = (
        "indicator_code"
        if "indicator_code" in panel.columns
        else ("indicator" if "indicator" in panel.columns else "metric_name")
    )
    date_col = (
        "report_date"
        if "report_date" in panel.columns
        else ("date" if "date" in panel.columns else None)
    )
    if not {"angle", ind_col, val_col}.issubset(panel.columns):
        return {}
    if date_col is not None:
        panel = panel.sort_values(date_col)
    panel["_num_val"] = pd.to_numeric(panel[val_col], errors="coerce")
    latest = (
        panel.dropna(subset=["_num_val"])
        .groupby(["country_code", "angle", ind_col], as_index=False)
        .last()
    )
    peer_scores: Dict[Tuple[str, str], List[float]] = {}
    for (angle, ind_code), grp in latest.groupby(["angle", ind_col]):
        for cc_val, sc in _score_peer_group(grp, str(ind_code)):
            peer_scores.setdefault((cc_val, str(angle)), []).append(sc)
    return peer_scores


def _build_angle_metrics(
    country_code: str,
    angle: str,
    angle_df: pd.DataFrame,
) -> List[dict]:
    """Serialize angle rows into standardized metric dicts."""
    val_col = "value" if "value" in angle_df.columns else "metric_value"
    date_col = (
        "report_date"
        if "report_date" in angle_df.columns
        else ("date" if "date" in angle_df.columns else None)
    )
    name_col = (
        "metric_name"
        if "metric_name" in angle_df.columns
        else ("indicator" if "indicator" in angle_df.columns else "indicator_code")
    )
    return [
        dict(
            country_code=row.get("country_code", country_code),
            angle=angle,
            metric_name=row.get(name_col, ""),
            value=row[val_col],
            report_date=row[date_col] if date_col is not None else date.today(),
            source=row.get("source", "unknown"),
        )
        for _, row in angle_df.iterrows()
    ]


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
        """Compute cross-country peer-normalized scores for all requested countries."""
        eff_weights = DEFAULT_WEIGHTS.copy() if weights is None else weights
        target_countries = list(data.keys()) if countries is None else countries
        self._scores = {}

        valid_frames = _collect_valid_frames(data, target_countries)
        peer_scores = _build_peer_scores(valid_frames) if len(valid_frames) >= 2 else None

        for cc in target_countries:
            if cc not in data:
                continue
            self._scores[cc] = self._compute_country_score(
                cc, data[cc], eff_weights, peer_scores=peer_scores
            )

        self._compute_composite(eff_weights)
        return self._scores

    def _compute_country_score(
        self,
        country_code: str,
        df: pd.DataFrame,
        weights: Dict[str, float],
        peer_scores: Optional[Dict[Tuple[str, str], List[float]]] = None,
    ) -> CountryScore:
        """Compute per-angle scores using cross-sectional peer z-scores when available."""
        cs = CountryScore(
            country_code=country_code,
            report_date=date.today(),
            weights=weights,
        )
        if df is None or df.empty or "angle" not in df.columns:
            return cs

        for angle, angle_df in df.groupby("angle"):
            if angle_df.empty:
                continue
            key = (str(country_code), str(angle))
            if peer_scores is not None and key in peer_scores:
                m_scores = peer_scores[key]
                avg_sc = float(np.mean(m_scores)) if m_scores else 50.0
                score = round(avg_sc, 2)
                sentiment = _classify_sentiment(avg_sc)
                confidence = round(min(1.0, len(m_scores) / 5.0), 2)
            else:
                score, sentiment, confidence = compute_angle_score(angle_df, angle)

            cs.scores[angle] = AngleScore(
                angle=angle,
                score=score,
                confidence=confidence,
                metrics=_build_angle_metrics(country_code, str(angle), angle_df),
                sentiment=sentiment,
            )
        return cs

    def _compute_composite(self, weights: Dict[str, float]):
        """Compute weighted composite scores and derive sentiment from weighted score."""
        for cs in self._scores.values():
            total_weight = 0.0
            weighted_sum = 0.0
            for angle, weight in weights.items():
                if angle in cs.scores:
                    weighted_sum += cs.scores[angle].score * weight
                    total_weight += weight

            cs.composite_score = (
                weighted_sum / total_weight if total_weight > 0 else 50.0
            )
            cs.overall_sentiment = (
                _classify_sentiment(float(cs.composite_score))
                if cs.scores
                else "neutral"
            )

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
        if df.empty:
            return df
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
        if df.empty:
            return df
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


def _extract_fci_components(
    short_rate: Optional[float],
    long_rate: Optional[float],
    credit_spread: Optional[float],
    equity_return: Optional[float],
    fx_appreciation: Optional[float],
    inflation: Optional[float],
    policy_rate: Optional[float],
) -> Dict[str, float]:
    """Convert raw macro inputs to signed easing FCI component values (%)."""
    components: Dict[str, float] = {}
    if policy_rate is not None and inflation is not None:
        components["real_short_rate"] = -(float(policy_rate) - float(inflation))
    elif short_rate is not None and inflation is not None:
        components["real_short_rate"] = -(float(short_rate) - float(inflation))

    if long_rate is not None and inflation is not None:
        components["real_long_rate"] = -(float(long_rate) - float(inflation))

    if credit_spread is not None:
        components["credit_spreads"] = -float(credit_spread) / 100.0
    if equity_return is not None:
        components["equity_return"] = float(equity_return)
    if fx_appreciation is not None:
        components["fx_rate"] = -float(fx_appreciation)
    return components


class GoldmanFCIModel:
    """
    Goldman Sachs Financial Conditions Index model (easing-oriented 0-100 score).

    FCI = -0.20 * real_short_rate
          -0.20 * real_long_rate
          -0.25 * credit_spreads
          +0.25 * equity_return
          -0.10 * fx_appreciation

    Polarity note:
        * Score ``> 50`` → **easing** financial conditions (bullish for risk assets).
        * Score ``< 50`` → **tightening** financial conditions (bearish for risk assets).
        * This is the **opposite polarity** of ``MacroMonitorEngine.get_fci_data()``,
          where positive values (``> 0``) indicate **tighter** financial conditions.

    Trade-weighted FX appreciation TIGHTENS financial conditions (negative sign).
    Each component is normalized along its own time-series mean/std (NEVER across
    heterogeneous components at a single timestamp).
    """

    DEFAULT_COMPONENT_SCALES: Dict[str, Tuple[float, float]] = {
        "real_short_rate": (-1.0, 2.0),
        "real_long_rate": (-1.5, 1.5),
        "credit_spreads": (-1.5, 1.0),
        "equity_return": (0.0, 15.0),
        "fx_rate": (0.0, 5.0),
    }

    def __init__(
        self,
        weights: Optional[Dict[str, float]] = None,
        history_stats: Optional[Dict[str, Tuple[float, float]]] = None,
    ):
        self.weights = weights or GS_FCI_WEIGHTS.copy()
        self.history_stats: Dict[str, Tuple[float, float]] = dict(history_stats or {})

    def fit_history(self, history_df: pd.DataFrame) -> "GoldmanFCIModel":
        """Estimate per-component time-series (mean, std) from a historical DataFrame."""
        if history_df is None or history_df.empty:
            return self
        stats: Dict[str, Tuple[float, float]] = {}
        for comp in GS_FCI_WEIGHTS:
            if comp in history_df.columns:
                ser = pd.to_numeric(history_df[comp], errors="coerce").dropna()
                if len(ser) >= 2:
                    sd = float(ser.std(ddof=1))
                    if sd > 1e-12:
                        stats[comp] = (float(ser.mean()), sd)
        self.history_stats = stats
        return self

    def compute_fci(
        self,
        short_rate: Optional[float] = None,
        long_rate: Optional[float] = None,
        credit_spread: Optional[float] = None,
        equity_return: Optional[float] = None,
        fx_appreciation: Optional[float] = None,
        inflation: Optional[float] = None,
        policy_rate: Optional[float] = None,
        history_df: Optional[pd.DataFrame] = None,
    ) -> Tuple[float, Dict[str, float]]:
        """Compute easing-oriented FCI (0-100) using per-component time-series z-scores."""
        components = _extract_fci_components(
            short_rate=short_rate,
            long_rate=long_rate,
            credit_spread=credit_spread,
            equity_return=equity_return,
            fx_appreciation=fx_appreciation,
            inflation=inflation,
            policy_rate=policy_rate,
        )
        if not components:
            return 50.0, {}

        z_components = self._normalize_components(components, history_df=history_df)
        active_weight = sum(self.weights.get(c, 0.0) for c in z_components)
        fci = 50.0
        if active_weight > 0.0:
            weighted_z = (
                sum(z_components[c] * self.weights.get(c, 0.0) for c in z_components)
                / active_weight
            )
            fci += weighted_z * 25.0

        fci = max(0.0, min(100.0, fci))
        return round(float(fci), 2), components

    def _normalize_components(
        self,
        components: Dict[str, float],
        history_df: Optional[pd.DataFrame] = None,
    ) -> Dict[str, float]:
        """Z-score normalize each component against its own time-series distribution."""
        if not components:
            return {}
        stats = dict(self.history_stats)
        if history_df is not None and not history_df.empty:
            for comp in components:
                if comp in history_df.columns:
                    ser = pd.to_numeric(history_df[comp], errors="coerce").dropna()
                    if len(ser) >= 2:
                        sd = float(ser.std(ddof=1))
                        if sd > 1e-12:
                            stats[comp] = (float(ser.mean()), sd)
        z_out: Dict[str, float] = {}
        for comp, val in components.items():
            mu, sd = stats.get(comp, self.DEFAULT_COMPONENT_SCALES.get(comp, (0.0, 1.0)))
            z_out[comp] = float((val - mu) / sd) if sd > 1e-12 else 0.0
        return z_out

    def get_fci_signal(self, fci_score: float, threshold: float = 5.0) -> str:
        """Get trading signal from easing-oriented FCI score."""
        if fci_score > 50 + threshold:
            return "easing"
        if fci_score < 50 - threshold:
            return "tightening"
        return "neutral"


_FCI_EXACT_MAP: Dict[str, str] = {
    "PC": "policy_rate",
    "POLICY_RATE": "policy_rate",
    "RATE_3M": "short_rate",
    "YIELD_10Y": "long_rate",
    "CPI_Y": "inflation",
    "CPI_YOY": "inflation",
    "CS_BPS": "credit_spread",
    "CS_IG": "credit_spread",
    "CS_HY": "credit_spread",
    "EQUITY_RETURN": "equity_return",
    "FX_EFFECTIVE": "fx_appreciation",
}

_FCI_PATTERN_MAP: Dict[str, str] = {
    "POLICY_RATE": "policy_rate",
    "RATE_3M": "short_rate",
    "YIELD_10Y": "long_rate",
    "CPI_YOY": "inflation",
    "CPI_Y": "inflation",
    "CS_IG": "credit_spread",
    "CS_HY": "credit_spread",
    "CS_BPS": "credit_spread",
    "EQUITY_RETURN": "equity_return",
    "FX_EFFECTIVE": "fx_appreciation",
}


def _map_fci_indicator_row(row: pd.Series) -> Optional[Tuple[str, float]]:
    """Resolve an FCI input row supporting INDICATOR_CODES and descriptive names."""
    raw_ind = row.get("indicator_code")
    if raw_ind is None or pd.isna(raw_ind) or str(raw_ind).strip() == "":
        raw_ind = row.get("indicator", "")
    indicator = str(raw_ind).strip().upper()
    value = row.get("value") if "value" in row.index else row.get("metric_value")
    if not indicator or value is None or pd.isna(value):
        return None
    if indicator in _FCI_EXACT_MAP:
        return (_FCI_EXACT_MAP[indicator], float(value))
    for pattern, key in _FCI_PATTERN_MAP.items():
        if pattern in indicator:
            return (key, float(value))
    return None


def compute_fci_from_dataframe(
    df: pd.DataFrame,
    country_code: str,
    weights: Optional[Dict[str, float]] = None,
) -> Tuple[float, Dict[str, float]]:
    """Compute FCI from a country's macro DataFrame (INDICATOR_CODES or descriptive)."""
    model = GoldmanFCIModel(weights)
    if df is None or df.empty:
        return model.compute_fci()

    values: Dict[str, float] = {}
    for _, row in df.iterrows():
        item = _map_fci_indicator_row(row)
        if item is not None and item[0] not in values:
            values[item[0]] = item[1]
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
                    "value": 50.0 + len(rows) * 0.5,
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
