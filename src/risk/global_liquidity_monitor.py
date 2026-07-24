from __future__ import annotations
from src.core.db_pool import get_pooled_engine
ENGINE = get_pooled_engine('pikachu_v2')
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
from sqlalchemy import text

from src.risk.cb_policy_monitor import fetch_breakeven_rates
from src.core.db_pool import get_pooled_engine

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


# ── Data Fetching ────────────────────────────────────────────────────────────

def _fetch_yields(ccys: Optional[List[str]] = None, days: int = 180) -> pd.DataFrame:
    """Fetch 2Y and 10Y yields for given currencies from ir_curves.

    Returns DataFrame with columns: date, ccy, y2, y10, s2s10.
    """
    if ccys is None:
        ccys = G4_CCYS
    start = date.today() - timedelta(days=days)
    with ENGINE.connect() as conn:
        # Fetch 2Y yields
        q2y = text("""
            SELECT curve_date, ccy, discount_factor
            FROM ir_curves
            WHERE tenor = '2Y' AND ccy IN :ccys AND curve_date >= :start
            ORDER BY curve_date, ccy
        """)
        df2 = pd.read_sql(q2y, conn, params={"ccys": tuple(ccys), "start": start})
        # Fetch 10Y yields
        q10 = text("""
            SELECT curve_date, ccy, discount_factor
            FROM ir_curves
            WHERE tenor = '10Y' AND ccy IN :ccys AND curve_date >= :start
            ORDER BY curve_date, ccy
        """)
        df10 = pd.read_sql(q10, conn, params={"ccys": tuple(ccys), "start": start})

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


def _fetch_cb_sentiment() -> float:
    """Aggregate central bank communication sentiment.

    Positive = dovish (more liquidity), negative = hawkish (less liquidity).
    Returns 0.0 when data is unavailable.
    """
    try:
        from src.strategies.central_bank_nlp import get_central_bank_sentiment
        df = get_central_bank_sentiment()
        if df.empty or "score" not in df.columns:
            return 0.0
        scores = df["score"].dropna()
        if scores.empty:
            return 0.0
        return float(scores.mean())
    except Exception as exc:
        logger.warning(f"CB sentiment fetch failed: {exc}")
        return 0.0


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
    if yields.empty:
        return LiquiditySnapshot(
            score=50.0, label="Unknown (No Data)", color="#78909c",
            as_of=date.today(),
        )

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
    real_rate_sum = 0.0
    real_rate_count = 0

    # Fetch USD breakevens for real rate
    be_df = fetch_breakeven_rates(days=180)
    # Approximate real rate for other currencies: nominal - 2% (assumed neutral)
    usd_be_2y = 2.0  # fallback
    if not be_df.empty and "2Y" in be_df.columns:
        usd_be_2y = float(be_df["2Y"].dropna().iloc[-1]) if not be_df["2Y"].dropna().empty else 2.0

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

        # Real rate
        if ccy == "USD":
            real_rate = y2 - usd_be_2y
        else:
            real_rate = y2 - 2.0  # assumed neutral inflation
        real_rates[ccy] = round(real_rate, 2)
        real_rate_sum += real_rate
        real_rate_count += 1

        # Policy stance from 2Y momentum
        stance = classify_cb_stance(y2, ccy_data["y2"])
        g4_stances[ccy] = stance
        policy_momentum[ccy] = stance
        if stance == "Easing":
            ease_count += 1

    # ── Score computation ─────────────────────────────────────────────────
    score = 0.0

    # a) G4 Policy Easing Count (0-25 pts)
    score += ease_count * EASING_COUNT_PTS

    # b) Real Rate Level (0-25 pts)
    avg_real = real_rate_sum / max(real_rate_count, 1)
    score += _real_rate_pts(avg_real)

    # c) USD Real Rate vs Peers (0-25 pts)
    usd_real = real_rates.get("USD", 2.0)
    peer_real = np.mean([v for c, v in real_rates.items() if c != "USD"]) if len(real_rates) > 1 else 2.0
    if usd_real < peer_real:
        score += 25.0  # USD not dominant → accommodative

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
    sentiment = _fetch_cb_sentiment()
    score += np.clip(sentiment * 5, -5, 5)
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
        as_of=latest_date if isinstance(latest_date, date) else date.today(),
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
    }])
