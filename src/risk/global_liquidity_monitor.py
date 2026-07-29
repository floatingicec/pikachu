from __future__ import annotations
"""
global_liquidity_monitor.py — G4 Central Bank Liquidity & Policy Momentum Tracker

Extends cb_policy_monitor.py by adding:
  1. G4 (USD, EUR, JPY, GBP, CNY) policy rate momentum
  2. Real rate momentum and cross-currency comparison
  3. Global liquidity score (0-100)
  4. Central bank communication sentiment aggregation

Data sources (same as cb_policy_monitor):
  - ir_curves: government bond yields per currency
  - daily_prices: breakeven inflation rates (USD)
  - central_bank_nlp: hawkish/dovish communication sentiment
"""

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.data import dao
from src.data.access.types import DataUnavailableError, DataWarning
from src.risk.cb_policy_monitor import fetch_breakeven_rates

logger = logging.getLogger(__name__)

# G4 + China
G4_CCYS: List[str] = ["USD", "EUR", "JPY", "GBP", "CNY"]

# Scoring thresholds
EASING_COUNT_PTS: float = 6.25   # 25 pts / 4 CBs
REAL_RATE_LOW_PTS: float = 25.0   # negative real rates → accommodative
REAL_RATE_MID_PTS: float = 15.0   # 0-1% real rates
REAL_RATE_HIGH_PTS: float = 5.0   # >1% real rates → restrictive
SLOPE_STEEP_PTS: float = 25.0     # avg slope > 100bp → growth expected
MAX_TOTAL: float = 100.0


@dataclass
class LiquiditySnapshot:
    """Complete global liquidity assessment at one point in time.

    Attributes:
        score: Global liquidity score 0-100 (higher = more accommodative).
        label: Text classification of the liquidity regime.
        color: Hex color for dashboard display.
        g4_stances: Dict mapping ccy → "Tightening" / "On Hold" / "Easing" / "Unknown".
        real_rates: Dict mapping ccy → estimated real rate %.
        yield_slopes: Dict mapping ccy → 2s10s slope %.
        policy_momentum: Dict mapping ccy → "Tightening" / "On Hold" / "Easing".
        cb_sentiment_score: Aggregate hawkish-dovish score (positive = dovish).
        dominant_theme: Readable description of the liquidity regime.
        as_of: Snapshot date.
    """
    score: float
    label: str
    color: str
    g4_stances: Dict[str, str] = field(default_factory=dict)
    real_rates: Dict[str, float] = field(default_factory=dict)
    yield_slopes: Dict[str, float] = field(default_factory=dict)
    policy_momentum: Dict[str, str] = field(default_factory=dict)
    cb_sentiment_score: float = 0.0
    dominant_theme: str = ""
    as_of: date = field(default_factory=date.today)
    warnings: Tuple[str, ...] = ()


# ── Data Fetching ────────────────────────────────────────────────────────────

def _fetch_yields(ccys: Optional[List[str]] = None, days: int = 180) -> pd.DataFrame:
    """Fetch 2Y and 10Y yields for given currencies from ir_curves.

    Returns DataFrame with columns: date, ccy, y2, y10, s2s10.
    """
    if ccys is None:
        ccys = G4_CCYS
    start = date.today() - timedelta(days=days)
    frame = dao.datasets.load(
        "rates.government_yields.history",
        filters={"start_date": start},
    ).require_usable()
    frame = frame[frame["ccy"].isin(ccys)]
    missing_ccys = sorted(set(ccys) - set(frame["ccy"].astype(str)))
    if missing_ccys:
        raise DataUnavailableError(
            (
                DataWarning(
                    code="MISSING_GOVERNMENT_YIELD_CURRENCY",
                    message="Government-yield history is incomplete.",
                    severity="critical",
                    details={"missing_currencies": tuple(missing_ccys)},
                ),
            )
        )
    df2 = frame[frame["tenor"] == "2Y"][
        ["curve_date", "ccy", "discount_factor"]
    ].copy()
    df10 = frame[frame["tenor"] == "10Y"][
        ["curve_date", "ccy", "discount_factor"]
    ].copy()

    if df2.empty or df10.empty:
        return pd.DataFrame()

    df2.rename(columns={"discount_factor": "y2"}, inplace=True)
    df10.rename(columns={"discount_factor": "y10"}, inplace=True)

    merged = df2.merge(df10, on=["curve_date", "ccy"], how="inner")
    if merged.empty:
        return pd.DataFrame()

    merged["s2s10"] = merged["y10"] - merged["y2"]
    merged.rename(columns={"curve_date": "date"}, inplace=True)
    return merged[["date", "ccy", "y2", "y10", "s2s10"]].dropna()


# ── Classification ───────────────────────────────────────────────────────────

def classify_cb_stance(
    current_y2: float,
    y2_history: pd.Series,
    months: int = 3,
) -> str:
    """Classify central bank stance from 2Y yield momentum.

    Uses 3-month change in 2Y yield as a proxy for policy direction.
    Thresholds: > 25bp change → tightening/easing, else → on hold.

    Args:
        current_y2: Current 2Y yield in percent.
        y2_history: Historical series of 2Y yields (for 3-month lookback).
        months: Number of months (~21 trading days each) to look back.

    Returns:
        "Tightening", "Easing", or "On Hold".
    """
    if y2_history.empty:
        return "Unknown"
    lookback = min(months * 21, len(y2_history) - 1)
    if lookback < 20:
        return "Unknown"
    prior_y2 = float(y2_history.iloc[-lookback])
    change = current_y2 - prior_y2
    if change > 0.25:
        return "Tightening"
    if change < -0.25:
        return "Easing"
    return "On Hold"


def _real_rate_pts(real_rate: float) -> float:
    """Points contribution from real rate level.

    Negative real rates → accommodative (25 pts).
    0-1% real rates → mildly accommodative (15 pts).
    >1% real rates → restrictive (5 pts).
    """
    if real_rate <= 0.0:
        return REAL_RATE_LOW_PTS
    if real_rate <= 1.0:
        return REAL_RATE_MID_PTS
    return REAL_RATE_HIGH_PTS


def _dominant_theme(score: float) -> str:
    """Map score to a readable theme."""
    if score > 70:
        return "Global Easing Cycle — Risk Assets Favored"
    if score > 50:
        return "Neutral/Divergent — Country Selection Key"
    if score > 30:
        return "Tightening Bias — Carry Compression Risk"
    return "Coordinated Tightening — Reduce Duration"


# ── Main Engine ──────────────────────────────────────────────────────────────

def get_liquidity_snapshot() -> LiquiditySnapshot:
    """Collect all liquidity signals and produce a single snapshot.

    Returns:
        Fully populated LiquiditySnapshot (graceful degradation on failures).
    """
    yields = _fetch_yields(ccys=G4_CCYS)

    # Latest date available
    latest_date = yields["date"].max()

    # Compute stances and slopes per currency
    g4_stances: Dict[str, str] = {}
    policy_momentum: Dict[str, str] = {}
    real_rates: Dict[str, float] = {}
    yield_slopes: Dict[str, float] = {}
    slope_sum = 0.0
    slope_count = 0
    ease_count = 0

    # Fetch USD breakevens for real rate
    be_df = fetch_breakeven_rates(days=180)
    if "2Y" not in be_df.columns or be_df["2Y"].dropna().empty:
        raise ValueError("USD 2Y breakeven history is required for liquidity scoring")
    usd_be_2y = float(be_df["2Y"].dropna().iloc[-1])

    for ccy in G4_CCYS:
        ccy_data = yields[yields["ccy"] == ccy].sort_values("date")
        if ccy_data.empty:
            g4_stances[ccy] = "Unknown"
            continue

        latest = ccy_data.iloc[-1]
        y2 = float(latest["y2"])
        y10 = float(latest["y10"])
        s2s10 = y10 - y2
        yield_slopes[ccy] = round(s2s10, 2)
        slope_sum += s2s10
        slope_count += 1

        # Only compute a real rate where matching inflation data is observed.
        if ccy == "USD":
            real_rates[ccy] = round(y2 - usd_be_2y, 2)

        # Policy stance from 2Y momentum
        stance = classify_cb_stance(y2, ccy_data["y2"])
        g4_stances[ccy] = stance
        policy_momentum[ccy] = stance
        if stance == "Easing":
            ease_count += 1

    # ── Score computation ─────────────────────────────────────────────────
    score = 0.0

    # a) G4 Policy Easing Count (0-25 pts)
    score += 25.0 * ease_count / max(len(g4_stances), 1)

    # b) Real Rate Level (0-25 pts)
    score += _real_rate_pts(real_rates["USD"])

    # c) USD Real Rate vs Peers (0-25 pts)
    # Cross-currency real-rate comparison is excluded until matching
    # inflation datasets exist for every currency.

    # d) Yield Curve Slope (0-25 pts)
    avg_slope = slope_sum / max(slope_count, 1)
    if avg_slope > 1.0:
        score += SLOPE_STEEP_PTS
    elif avg_slope > 0.5:
        score += 15.0
    else:
        score += 5.0

    score = min(MAX_TOTAL, max(0.0, score))

    # e) CB Sentiment (bonus/penalty up to ±5)
    score = score / 75.0 * MAX_TOTAL
    sentiment = float("nan")
    data_warnings = (
        "Cross-currency real rates excluded because matching inflation data is unavailable.",
        "Central-bank communication sentiment excluded until a versioned dataset is available.",
    )
    score = min(MAX_TOTAL, max(0.0, score))

    # ── Classification ────────────────────────────────────────────────────
    theme = _dominant_theme(score)
    if score >= 70:
        label, color = "Accommodative", "#00c853"
    elif score >= 50:
        label, color = "Neutral", "#ffa000"
    elif score >= 30:
        label, color = "Tightening", "#ff6b35"
    else:
        label, color = "Restrictive", "#ff1744"

    return LiquiditySnapshot(
        score=round(score, 1),
        label=label,
        color=color,
        g4_stances=g4_stances,
        real_rates=real_rates,
        yield_slopes=yield_slopes,
        policy_momentum=policy_momentum,
        cb_sentiment_score=round(sentiment, 2),
        dominant_theme=theme,
        as_of=pd.to_datetime(latest_date).date(),
        warnings=data_warnings,
    )


def get_liquidity_dataframe() -> pd.DataFrame:
    """Return current liquidity snapshot as a single-row DataFrame."""
    snap = get_liquidity_snapshot()
    return pd.DataFrame([{
        "Score": snap.score,
        "Label": snap.label,
        "Theme": snap.dominant_theme,
        "USD": snap.g4_stances.get("USD", "?"),
        "EUR": snap.g4_stances.get("EUR", "?"),
        "JPY": snap.g4_stances.get("JPY", "?"),
        "GBP": snap.g4_stances.get("GBP", "?"),
        "CNY": snap.g4_stances.get("CNY", "?"),
        "Avg Real Rate": f'{np.mean(list(snap.real_rates.values())):.1f}%' if snap.real_rates else "N/A",
        "Avg Slope": f'{np.mean(list(snap.yield_slopes.values())):.1f}%' if snap.yield_slopes else "N/A",
        "CB Sentiment": snap.cb_sentiment_score,
        "Warnings": "; ".join(snap.warnings),
    }])
