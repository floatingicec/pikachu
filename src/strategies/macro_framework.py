# -*- coding: utf-8 -*-
"""
macro_framework.py — Pikachu Macro Analysis Framework

9-angle country scoring system for cross-asset macro trading.

Angles:
  1. Balance of Payments (BOP)         — weight: 25%
  2. Inflation                        — weight: 15%
  3. Growth                           — weight: 15%
  4. Financial Condition              — weight: 15%
  5. Monetary Policy                 — weight: 10%
  6. Fiscal Position                 — weight:  5%
  7. Terms of Trade                 — weight:  5%
  8. Capital Flows                   — weight:  5%
  9. Political Risk                  — weight:  5%

Countries (19):
  Asia (13, incl. JP): CN, KR, SG, TH, JP, AU, NZ, IN, ID, MY, PH, VN, TW
  Other G7 (6):        US, GB, DE, FR, IT, CA

Author: Pikachu
"""

from __future__ import annotations

import logging
import pandas as pd
import numpy as np
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from datetime import date, datetime
from enum import Enum
import json

logger = logging.getLogger(__name__)


# =============================================================================
# Country Definitions
# =============================================================================

class CountryCode(Enum):
    # === Asia (13) ===
    CN = "CN"  # China
    KR = "KR"  # South Korea
    SG = "SG"  # Singapore
    TH = "TH"  # Thailand
    JP = "JP"  # Japan
    AU = "AU"  # Australia
    NZ = "NZ"  # New Zealand
    IN = "IN"  # India
    ID = "ID"  # Indonesia
    MY = "MY"  # Malaysia
    PH = "PH"  # Philippines
    VN = "VN"  # Vietnam
    TW = "TW"  # Taiwan
    # === Other G7 (6, excl. JP in Asia) ===
    US = "US"  # United States
    GB = "GB"  # United Kingdom
    DE = "DE"  # Germany
    FR = "FR"  # France
    IT = "IT"  # Italy
    CA = "CA"  # Canada


COUNTRY_INFO: Dict[str, Dict] = {
    # === Asia (13) ===
    "CN": {
        "name": "China",
        "currency": "CNH",
        "bbg_ticker": "CNH Curncy",
        "region": "Asia",
        "world_bank_code": "CHN",
        "imf_code": "CHN",
    },
    "KR": {
        "name": "South Korea",
        "currency": "KRW",
        "bbg_ticker": "KRW Curncy",
        "region": "Asia",
        "world_bank_code": "KOR",
        "imf_code": "KOR",
    },
    "SG": {
        "name": "Singapore",
        "currency": "SGD",
        "bbg_ticker": "SGD Curncy",
        "region": "Asia",
        "world_bank_code": "SGP",
        "imf_code": "SGP",
    },
    "TH": {
        "name": "Thailand",
        "currency": "THB",
        "bbg_ticker": "THB Curncy",
        "region": "Asia",
        "world_bank_code": "THA",
        "imf_code": "THA",
    },
    "JP": {
        "name": "Japan",
        "currency": "JPY",
        "bbg_ticker": "JPY Curncy",
        "region": "Asia",
        "world_bank_code": "JPN",
        "imf_code": "JPN",
    },
    "AU": {
        "name": "Australia",
        "currency": "AUD",
        "bbg_ticker": "AUD Curncy",
        "region": "Asia",
        "world_bank_code": "AUS",
        "imf_code": "AUS",
    },
    "NZ": {
        "name": "New Zealand",
        "currency": "NZD",
        "bbg_ticker": "NZD Curncy",
        "region": "Asia",
        "world_bank_code": "NZL",
        "imf_code": "NZL",
    },
    "IN": {
        "name": "India",
        "currency": "INR",
        "bbg_ticker": "INR Curncy",
        "region": "Asia",
        "world_bank_code": "IND",
        "imf_code": "IND",
    },
    "ID": {
        "name": "Indonesia",
        "currency": "IDR",
        "bbg_ticker": "IDR Curncy",
        "region": "Asia",
        "world_bank_code": "IDN",
        "imf_code": "IDN",
    },
    "MY": {
        "name": "Malaysia",
        "currency": "MYR",
        "bbg_ticker": "MYR Curncy",
        "region": "Asia",
        "world_bank_code": "MYS",
        "imf_code": "MYS",
    },
    "PH": {
        "name": "Philippines",
        "currency": "PHP",
        "bbg_ticker": "PHP Curncy",
        "region": "Asia",
        "world_bank_code": "PHL",
        "imf_code": "PHL",
    },
    "VN": {
        "name": "Vietnam",
        "currency": "VND",
        "bbg_ticker": "VND Curncy",
        "region": "Asia",
        "world_bank_code": "VNM",
        "imf_code": "VNM",
    },
    "TW": {
        "name": "Taiwan",
        "currency": "TWD",
        "bbg_ticker": "TWD Curncy",
        "region": "Asia",
        "world_bank_code": "TWN",
        "imf_code": "TWN",
    },
    # === Other G7 (6, excl. JP in Asia) ===
    "US": {
        "name": "United States",
        "currency": "USD",
        "bbg_ticker": "DXY Index",
        "region": "G7",
        "world_bank_code": "USA",
        "imf_code": "USA",
    },
    "GB": {
        "name": "United Kingdom",
        "currency": "GBP",
        "bbg_ticker": "GBP Curncy",
        "region": "G7",
        "world_bank_code": "GBR",
        "imf_code": "GBR",
    },
    "DE": {
        "name": "Germany",
        "currency": "EUR",
        "bbg_ticker": "EURUSD Curncy",
        "region": "G7",
        "world_bank_code": "DEU",
        "imf_code": "DEU",
    },
    "FR": {
        "name": "France",
        "currency": "EUR",
        "bbg_ticker": "EURUSD Curncy",
        "region": "G7",
        "world_bank_code": "FRA",
        "imf_code": "FRA",
    },
    "IT": {
        "name": "Italy",
        "currency": "EUR",
        "bbg_ticker": "EURUSD Curncy",
        "region": "G7",
        "world_bank_code": "ITA",
        "imf_code": "ITA",
    },
    "CA": {
        "name": "Canada",
        "currency": "CAD",
        "bbg_ticker": "CAD Curncy",
        "region": "G7",
        "world_bank_code": "CAN",
        "imf_code": "CAN",
    },
}


# =============================================================================
# Angle Definitions (IMF Abbreviated Codes)
# =============================================================================

class MacroAngle(Enum):
    CA = "CA"           # Current Account / Balance of Payments
    CPI = "CPI"         # Inflation
    GROWTH = "GROWTH"   # Growth
    FCI = "FCI"         # Financial Condition Index
    MON = "MON"          # Monetary Policy
    GFS = "GFS"         # Government Finance Statistics
    TOT = "TOT"         # Terms of Trade
    KA = "KA"           # Capital Account / Flows
    WGI = "WGI"         # World Governance Indicators


ANGLE_INFO: Dict[str, Dict] = {
    "CA": {
        "name": "Balance of Payments",
        "weight": 0.25,
        "description": "Current account health, reserves adequacy, CA trend",
    },
    "CPI": {
        "name": "Inflation",
        "weight": 0.15,
        "description": "CPI dynamics, central bank credibility, real rates",
    },
    "GROWTH": {
        "name": "Growth",
        "weight": 0.15,
        "description": "GDP growth, PMI momentum, industrial production",
    },
    "FCI": {
        "name": "Financial Condition",
        "weight": 0.15,
        "description": "Credit spreads, equity markets, banking stress",
    },
    "MON": {
        "name": "Monetary Policy",
        "weight": 0.10,
        "description": "Rate differential vs US, real rates, policy divergence",
    },
    "GFS": {
        "name": "Fiscal Position",
        "weight": 0.05,
        "description": "Debt/GDP, deficit dynamics, sovereign spreads",
    },
    "TOT": {
        "name": "Terms of Trade",
        "weight": 0.05,
        "description": "Export composition, commodity exposure",
    },
    "KA": {
        "name": "Capital Flows",
        "weight": 0.05,
        "description": "Hot money, reserve adequacy, currency regime",
    },
    "WGI": {
        "name": "Political Risk",
        "weight": 0.05,
        "description": "Policy uncertainty, geopolitical risk",
    },
}


# =============================================================================
# Indicator Codes (IMF Abbreviated)
# =============================================================================

INDICATOR_CODES: Dict[str, Dict] = {
    # Balance of Payments / Current Account
    "CA_GDP": {"name": "Current Account % GDP", "direction": True, "angle": "CA"},
    "RES_TOTAL": {"name": "Total Reserves (USD)", "direction": True, "angle": "CA"},
    "RES_M": {"name": "Reserves Months Imports", "direction": True, "angle": "CA"},
    "CA_BAL": {"name": "CA Balance (BoP)", "direction": True, "angle": "CA"},

    # Inflation
    "CPI_Y": {"name": "CPI Annual %", "direction": None, "angle": "CPI"},
    "PPI_Y": {"name": "PPI Annual %", "direction": None, "angle": "CPI"},
    "CPIC_Y": {"name": "Core CPI Annual %", "direction": None, "angle": "CPI"},

    # Growth
    "NGDP_R_K": {"name": "Real GDP Growth %", "direction": True, "angle": "GROWTH"},
    "PMI_M": {"name": "PMI Manufacturing", "direction": True, "angle": "GROWTH"},
    "IND_R_K": {"name": "Industrial Production Growth %", "direction": True, "angle": "GROWTH"},
    "OUTPUT_GAP": {"name": "Output Gap %", "direction": True, "angle": "GROWTH"},

    # Financial Condition Index
    "CS_BPS": {"name": "Credit Spread bps", "direction": False, "angle": "FCI"},
    "EQ_VOL": {"name": "Equity Volatility", "direction": False, "angle": "FCI"},
    "EQ_IDX": {"name": "Equity Index Level", "direction": True, "angle": "FCI"},

    # Monetary Policy
    "PC": {"name": "Policy Rate %", "direction": None, "angle": "MON"},
    "RREAL": {"name": "Real Interest Rate %", "direction": True, "angle": "MON"},
    "RD_US": {"name": "Rate Differential vs US", "direction": None, "angle": "MON"},

    # Government Finance Statistics
    "GGXWDG_NGDP": {"name": "Govt Debt % GDP", "direction": False, "angle": "GFS"},
    "GGXCLB_NGDP": {"name": "Fiscal Balance % GDP", "direction": True, "angle": "GFS"},
    "SPREAD_SOV": {"name": "Sovereign Spread bps", "direction": False, "angle": "GFS"},

    # Terms of Trade
    "TT_PI": {"name": "Terms of Trade Index", "direction": True, "angle": "TOT"},
    "X_COMM": {"name": "Commodity Export Share", "direction": None, "angle": "TOT"},
    "M_EN": {"name": "Energy Import Dependence", "direction": False, "angle": "TOT"},

    # Capital Account / Flows
    "FDI_KA": {"name": "FDI Inflows % GDP", "direction": True, "angle": "KA"},
    "PF_KA": {"name": "Portfolio Flows % GDP", "direction": True, "angle": "KA"},
    "RES_A": {"name": "Reserves Adequacy Ratio", "direction": True, "angle": "KA"},

    # World Governance Indicators
    "WGI_PV": {"name": "Political Stability", "direction": True, "angle": "WGI"},
    "WGI_PU": {"name": "Policy Uncertainty", "direction": False, "angle": "WGI"},
}


# =============================================================================
# Default Weights (BOP Prioritized) — keys match ANGLE_INFO
# =============================================================================

DEFAULT_WEIGHTS: Dict[str, float] = {
    "CA":        0.25,
    "CPI":       0.15,
    "GROWTH":    0.15,
    "FCI":       0.15,
    "MON":       0.10,
    "GFS":       0.05,
    "TOT":       0.05,
    "KA":        0.05,
    "WGI":       0.05,
}


# =============================================================================
# Data Classes
# =============================================================================

@dataclass
class MacroMetric:
    """A single macro metric value."""
    country_code: str
    angle: str              # abbreviated angle code (CA, CPI, GROWTH, etc.)
    indicator_code: str    # abbreviated indicator code (CA_GDP, CPI_Y, etc.)
    metric_name: str        # display name
    value: float
    report_date: date
    source: str = "unknown"
    unit: str = ""


@dataclass
class AngleScore:
    """Score for a single macro angle."""
    angle: str
    score: float          # 0-100
    confidence: float     # 0-1, data quality indicator
    metrics: List[MacroMetric] = field(default_factory=list)
    sentiment: str = "neutral"  # bullish, neutral, bearish


@dataclass
class CountryScore:
    """Complete macro score for a single country."""
    country_code: str
    report_date: date
    scores: Dict[str, AngleScore] = field(default_factory=dict)
    composite_score: float = 50.0
    overall_sentiment: str = "neutral"
    weights: Dict[str, float] = field(default_factory=lambda: DEFAULT_WEIGHTS.copy())

    def to_dict(self) -> dict:
        return {
            "country_code": self.country_code,
            "report_date": self.report_date.isoformat(),
            "composite_score": round(self.composite_score, 2),
            "overall_sentiment": self.overall_sentiment,
            "angles": {
                angle: {
                    "score": round(score.score, 2),
                    "sentiment": score.sentiment,
                    "confidence": round(score.confidence, 2),
                }
                for angle, score in self.scores.items()
            },
        }


@dataclass
class MacroFrameworkConfig:
    """Configuration for the macro framework."""
    countries: List[str] = field(default_factory=lambda: list(COUNTRY_INFO.keys()))
    weights: Dict[str, float] = field(default_factory=lambda: DEFAULT_WEIGHTS.copy())
    lookback_days: int = 252
    min_confidence: float = 0.5
    min_indicators_per_angle: int = 3


def _classify_angle_sentiment(score: float) -> str:
    """Classify a 0-100 macro score into bullish, bearish, or neutral."""
    if score >= 60.0:
        return "bullish"
    if score < 40.0:
        return "bearish"
    return "neutral"


def _score_indicator_series(grp: pd.DataFrame, ind_code: object) -> Optional[float]:
    """Compute a single indicator's directional 0-100 time-series z-score."""
    date_col = (
        "report_date"
        if "report_date" in grp.columns
        else ("date" if "date" in grp.columns else None)
    )
    ordered = grp.sort_values(date_col) if date_col is not None else grp
    g_vals = pd.to_numeric(ordered["value"], errors="coerce").dropna()
    if g_vals.empty:
        return None
    code_str = str(ind_code)
    if code_str in ("CPI_Y", "CPIC_Y", "PPI_Y"):
        from src.strategies.macro_scoring import score_inflation_target_deviation
        cc = str(ordered["country_code"].iloc[-1]) if "country_code" in ordered.columns and not ordered.empty else None
        return score_inflation_target_deviation(float(g_vals.iloc[-1]), cc)
    meta = INDICATOR_CODES.get(code_str)
    direction = meta["direction"] if meta is not None else True
    if direction is None:
        return 50.0
    g_std = g_vals.std()
    if len(g_vals) < 2 or g_std == 0 or pd.isna(g_std):
        return 50.0
    z = float((g_vals.iloc[-1] - g_vals.mean()) / g_std)
    if direction is False:
        z = -z
    raw = 50.0 + z * 25.0 if pd.notna(z) else 50.0
    return max(0.0, min(100.0, raw))


def _build_macro_metrics(df: pd.DataFrame, angle: str) -> List[MacroMetric]:
    """Construct MacroMetric dataclass rows with resolved indicator_code."""
    has_ind_code = "indicator_code" in df.columns
    has_ind = "indicator" in df.columns
    metrics: List[MacroMetric] = []
    for i in range(len(df)):
        row = df.iloc[i]
        if has_ind_code and pd.notna(row["indicator_code"]):
            resolved_code = row["indicator_code"]
        elif has_ind and pd.notna(row["indicator"]):
            resolved_code = row["indicator"]
        else:
            resolved_code = row.get("metric_name", "")
        metrics.append(
            MacroMetric(
                country_code=row["country_code"],
                angle=angle,
                indicator_code=str(resolved_code),
                metric_name=row["metric_name"],
                value=row["value"],
                report_date=row["report_date"],
                source=row.get("source", "unknown"),
            )
        )
    return metrics


# =============================================================================
# Macro Framework Class
# =============================================================================

class MacroFramework:
    """
    Main framework class for computing country macro scores.

    Usage:
        framework = MacroFramework()
        scores = framework.compute_all_scores()
        df = framework.get_scores_dataframe(scores)
    """

    def __init__(self, config: Optional[MacroFrameworkConfig] = None):
        self.config = config or MacroFrameworkConfig()
        self._scores: Dict[str, CountryScore] = {}

    def compute_all_scores(
        self,
        data: Dict[str, pd.DataFrame],
    ) -> Dict[str, CountryScore]:
        """
        Compute scores for all countries given raw macro data.

        Args:
            data: Dict mapping country_code to DataFrame with columns:
                  angle, metric_name, value, report_date, source

        Returns:
            Dict mapping country_code to CountryScore
        """
        self._scores = {}

        for cc in self.config.countries:
            country_df = data.get(cc, pd.DataFrame())
            if country_df.empty:
                continue

            cs = self._compute_country_score(cc, country_df)
            self._scores[cc] = cs

        self._compute_composite_scores()
        return self._scores

    def _compute_country_score(
        self,
        country_code: str,
        df: pd.DataFrame,
    ) -> CountryScore:
        """Compute per-angle scores for a single country."""
        cs = CountryScore(
            country_code=country_code,
            report_date=date.today(),
            weights=self.config.weights.copy(),
        )

        for angle in MacroAngle:
            angle_df = df[df["angle"] == angle.value]
            if angle_df.empty:
                continue

            score = self._compute_angle_score(angle.value, angle_df)
            cs.scores[angle.value] = score

        return cs

    def _compute_angle_score(
        self,
        angle: str,
        df: pd.DataFrame,
    ) -> AngleScore:
        """Compute score for a single angle using per-indicator directional z-scores."""
        values = pd.to_numeric(df["value"], errors="coerce").dropna()
        if len(values) == 0:
            return AngleScore(angle=angle, score=50.0, confidence=0.0)

        ind_col = (
            "indicator_code"
            if "indicator_code" in df.columns
            else ("indicator" if "indicator" in df.columns else None)
        )
        indicator_scores: List[float] = []
        if ind_col is not None:
            for ind_code, grp in df.groupby(ind_col):
                ind_sc = _score_indicator_series(grp, ind_code)
                if ind_sc is not None:
                    indicator_scores.append(ind_sc)

        if indicator_scores:
            raw_score = float(np.mean(indicator_scores))
            n_indicators = len(indicator_scores)
        else:
            std = values.std()
            if std == 0 or pd.isna(std):
                raw_score = 50.0
            else:
                z = float((values.iloc[-1] - values.mean()) / std)
                raw_score = 50.0 + z * 25.0 if pd.notna(z) else 50.0
            n_indicators = len(values)

        score = max(0.0, min(100.0, float(raw_score)))
        sentiment = _classify_angle_sentiment(score)
        divisor = max(1, int(getattr(self.config, "min_indicators_per_angle", 3)))
        confidence = min(1.0, n_indicators / float(divisor))
        return AngleScore(
            angle=angle,
            score=score,
            confidence=confidence,
            metrics=_build_macro_metrics(df, angle),
            sentiment=sentiment,
        )

    def _compute_composite_scores(self):
        """Compute weighted composite scores and sentiment for all countries."""
        for cs in self._scores.values():
            total_weight = 0.0
            weighted_sum = 0.0
            for angle, weight in self.config.weights.items():
                if angle in cs.scores:
                    weighted_sum += cs.scores[angle].score * weight
                    total_weight += weight

            cs.composite_score = (
                weighted_sum / total_weight if total_weight > 0 else 50.0
            )
            cs.overall_sentiment = (
                _classify_angle_sentiment(float(cs.composite_score))
                if cs.scores
                else "neutral"
            )

    def get_scores_dataframe(self) -> pd.DataFrame:
        """Return all scores as a DataFrame."""
        rows = []
        for cc, cs in self._scores.items():
            row = {
                "country_code": cc,
                "country_name": COUNTRY_INFO.get(cc, {}).get("name", cc),
                "report_date": cs.report_date,
                "composite_score": cs.composite_score,
                "overall_sentiment": cs.overall_sentiment,
            }
            for angle, score in cs.scores.items():
                row[f"{angle}_score"] = score.score
                row[f"{angle}_sentiment"] = score.sentiment

            rows.append(row)

        df = pd.DataFrame(rows)
        return df

    def get_angle_comparison(self, angle: str) -> pd.DataFrame:
        """Get comparison table for a specific angle across countries."""
        rows = []
        for cc, cs in self._scores.items():
            if angle in cs.scores:
                s = cs.scores[angle]
                rows.append({
                    "country_code": cc,
                    "country_name": COUNTRY_INFO.get(cc, {}).get("name", cc),
                    "score": s.score,
                    "sentiment": s.sentiment,
                    "confidence": s.confidence,
                })

        df = pd.DataFrame(rows)
        df = df.sort_values("score", ascending=False)
        return df

    def get_top_countries(self, n: int = 3, by_angle: Optional[str] = None) -> List[str]:
        """Get top N countries by composite score or specific angle."""
        if by_angle:
            df = self.get_angle_comparison(by_angle)
            return df.head(n)["country_code"].tolist()
        else:
            df = self.get_scores_dataframe()
            df = df.sort_values("composite_score", ascending=False)
            return df.head(n)["country_code"].tolist()


# =============================================================================
# Convenience Functions
# =============================================================================

def get_country_info(country_code: str) -> Dict:
    """Get country metadata."""
    return COUNTRY_INFO.get(country_code, {})


def get_angle_info(angle: str) -> Dict:
    """Get angle metadata."""
    return ANGLE_INFO.get(angle, {})


def get_indicator_info(indicator_code: str) -> Dict:
    """Get indicator metadata."""
    return INDICATOR_CODES.get(indicator_code, {})


def get_angle_display_name(angle: str) -> str:
    """Get display name for an angle code."""
    return ANGLE_INFO.get(angle, {}).get("name", angle)


ANGLE_DISPLAY_NAMES: Dict[str, str] = {
    "CA": "Balance of Payments",
    "CPI": "Inflation",
    "GROWTH": "Growth",
    "FCI": "Financial Condition",
    "MON": "Monetary Policy",
    "GFS": "Fiscal Position",
    "TOT": "Terms of Trade",
    "KA": "Capital Flows",
    "WGI": "Political Risk",
}


def create_framework(
    countries: Optional[List[str]] = None,
    weights: Optional[Dict[str, float]] = None,
) -> MacroFramework:
    """Create a configured MacroFramework instance."""
    config = MacroFrameworkConfig(
        countries=countries or list(COUNTRY_INFO.keys()),
        weights=weights or DEFAULT_WEIGHTS.copy(),
    )
    return MacroFramework(config)


# =============================================================================
# CLI Test
# =============================================================================

if __name__ == "__main__":
    print("=== Macro Framework Test ===")
    print(f"Countries: {list(COUNTRY_INFO.keys())}")
    print(f"Angles: {[a.value for a in MacroAngle]}")
    print(f"Default weights sum: {sum(DEFAULT_WEIGHTS.values())}")

    # Create sample data with consistent 18-row length and canonical angle codes
    sample_angles = ["CA", "CPI", "GROWTH", "FCI", "MON", "GFS", "TOT", "KA", "WGI"] * 2
    sample_codes = [
        "CA_GDP", "CPI_Y", "NGDP_R_K", "CS_BPS", "RREAL",
        "GGXCLB_NGDP", "TT_PI", "FDI_KA", "WGI_PV",
    ] * 2
    sample_data = {}
    for cc in ["CN", "KR", "US", "SG", "TH"]:
        sample_data[cc] = pd.DataFrame({
            "country_code": [cc] * 18,
            "angle": sample_angles,
            "indicator_code": sample_codes,
            "metric_name": [INDICATOR_CODES[c]["name"] for c in sample_codes],
            "value": [50.0 + (i % 7) * 2.0 for i in range(18)],
            "report_date": [date.today()] * 18,
            "source": ["test"] * 18,
        })

    # Compute scores
    framework = create_framework()
    scores = framework.compute_all_scores(sample_data)

    print(f"\nComputed scores for {len(scores)} countries")
    df = framework.get_scores_dataframe()
    print(df[["country_code", "composite_score", "overall_sentiment"]])
