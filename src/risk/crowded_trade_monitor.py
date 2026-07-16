"""
crowded_trade_monitor.py — Crowded Trade Detection & Positioning Proxy

Provides a non-Bloomberg proxy for crowded trade detection using available data:
1. FX Carry Z-scores (from fx_carry_analysis) — when carry z-score > 2.0 or < -2.0
2. Vol percentile extremes (from vol_analyzer) — when vol is at 5th or 95th percentile
3. Forward bias extremes (from fx_forwards) — when forward discount is stretched
4. Composite crowding score combining all signals

When Bloomberg reconnects, CFTC COT data from positioning_engine.py will supplement this.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text

from src.core.cfg_base import sql_string

logger = logging.getLogger(__name__)


# Z-score thresholds for flagging
CARRY_Z_THRESHOLD = 2.0  # |z| > 2.0 = crowded
FWD_Z_THRESHOLD = 2.0
BASIS_Z_THRESHOLD = 2.0
VOL_PERCENTILE_HIGH = 0.90  # Above 90th percentile = extreme
VOL_PERCENTILE_LOW = 0.10  # Below 10th percentile = compressed

# Known FX pairs in the carry analysis
FX_PAIRS = [
    "EURUSD", "USDJPY", "GBPUSD", "USDCHF", "AUDUSD", "USDCAD",
    "NZDUSD", "USDCNH", "USDMXN", "USDSGD", "USDINR",
    "USDKRW", "USDTWD", "USDMYR", "USDIDR", "USDTHB",
    "USDPHP", "EURJPY", "GBPJPY",
]


@dataclass
class CrowdingSignal:
    """A single crowding signal for one pair."""
    pair: str
    signal_type: str  # 'carry_z', 'fwd_z', 'basis_z', 'vol_percentile'
    value: float
    threshold: float
    direction: str  # 'overbought', 'oversold', 'normal'
    as_of_date: date
    source: str


@dataclass
class CrowdingScore:
    """Composite crowding assessment for one pair."""
    pair: str
    composite_score: float  # 0-100, higher = more crowded
    signals: List[CrowdingSignal]
    as_of_date: date
    label: str  # 'Extreme Long', 'Extreme Short', 'Moderate', 'Normal'


def _safe_z(val: Optional[float]) -> float:
    """Return 0 if None."""
    return val if val is not None else 0.0


def fetch_carry_z_scores(as_of: Optional[date] = None) -> pd.DataFrame:
    """Fetch latest carry/fwd/basis z-scores from fx_carry_analysis."""
    if as_of is None:
        as_of = date.today()

    from src.core.db_pool import get_pooled_engine
    with get_pooled_engine("pikachu_v2", "maria").connect() as conn:
        df = pd.read_sql(text("""
            SELECT pair, analysis_date, carry_zscore, fwd_zscore, basis_zscore
            FROM fx_carry_analysis
            WHERE analysis_date <= :ad
              AND analysis_date >= :ad - INTERVAL 7 DAY
            ORDER BY pair, analysis_date DESC
        """), conn, params={'ad': as_of})

    if df.empty:
        return pd.DataFrame()

    # Take most recent per pair
    return df.groupby('pair').first().reset_index()


def compute_vol_percentiles(
    pairs: List[str],
    lookback_days: int = 756,
) -> Dict[str, float]:
    """Estimate vol percentile as crowding proxy.
    
    When vol is extremely low, carry trades are most crowded and vulnerable
    to a vol shock. Uses daily_prices with symbol/field structure.
    """
    result = {}
    from src.core.db_pool import get_pooled_engine
    with get_pooled_engine("pikachu_v2", "maria").connect() as conn:
        for pair in pairs:
            ccy = pair[:3] if pair.startswith('USD') else pair[3:]
            symbol = f"{ccy} Curncy"
            if pair == 'EURJPY':
                symbol = 'EURJPY Curncy'
            elif pair == 'GBPJPY':
                symbol = 'GBPJPY Curncy'

            df = pd.read_sql(text("""
                SELECT trade_date, close_price
                FROM daily_prices
                WHERE symbol = :sym
                  AND field LIKE 'OHLC%'
                  AND trade_date >= :start
                ORDER BY trade_date
            """), conn, params={
                'sym': symbol,
                'start': date.today() - timedelta(days=lookback_days),
            })
            if df.empty:
                continue
            df["close_price"] = pd.to_numeric(df["close_price"], errors="coerce")
            df['return'] = df['close_price'].pct_change().dropna()
            if len(df['return']) < 60:
                continue
            current_vol = df['return'].tail(21).std() * np.sqrt(252)
            hist_vols = df['return'].rolling(21).std().dropna() * np.sqrt(252)
            if len(hist_vols) > 20:
                percentile = (hist_vols < current_vol).mean()
                result[pair] = float(percentile)
    return result


def compute_crowding_scores(as_of: Optional[date] = None) -> List[CrowdingScore]:
    """Compute composite crowding scores for all FX pairs."""
    if as_of is None:
        as_of = date.today()

    carry_df = fetch_carry_z_scores(as_of)
    vol_percentiles = compute_vol_percentiles(FX_PAIRS)

    scores: List[CrowdingScore] = []

    for pair in FX_PAIRS:
        signals: List[CrowdingSignal] = []
        signal_values: List[float] = []

        # 1. Carry z-score signal
        if not carry_df.empty:
            match = carry_df[carry_df['pair'] == pair]
            if not match.empty:
                row = match.iloc[0]
                cz = _safe_z(row.get('carry_zscore'))
                fz = _safe_z(row.get('fwd_zscore'))
                bz = _safe_z(row.get('basis_zscore'))

                if abs(cz) > CARRY_Z_THRESHOLD:
                    direction = 'overbought' if cz > 0 else 'oversold'
                    signals.append(CrowdingSignal(
                        pair=pair, signal_type='carry_z', value=cz,
                        threshold=CARRY_Z_THRESHOLD, direction=direction,
                        as_of_date=as_of, source='fx_carry_analysis',
                    ))
                    signal_values.append(abs(cz) / CARRY_Z_THRESHOLD)

                if abs(fz) > FWD_Z_THRESHOLD:
                    direction = 'overbought' if fz > 0 else 'oversold'
                    signals.append(CrowdingSignal(
                        pair=pair, signal_type='fwd_z', value=fz,
                        threshold=FWD_Z_THRESHOLD, direction=direction,
                        as_of_date=as_of, source='fx_carry_analysis',
                    ))
                    signal_values.append(abs(fz) / FWD_Z_THRESHOLD)

        # 2. Vol percentile signal
        if pair in vol_percentiles:
            vp = vol_percentiles[pair]
            if vp >= VOL_PERCENTILE_HIGH:
                signals.append(CrowdingSignal(
                    pair=pair, signal_type='vol_percentile', value=vp,
                    threshold=VOL_PERCENTILE_HIGH, direction='oversold',
                    as_of_date=as_of, source='daily_prices',
                ))
                signal_values.append((vp - VOL_PERCENTILE_HIGH) / (1 - VOL_PERCENTILE_HIGH))
            elif vp <= VOL_PERCENTILE_LOW:
                signals.append(CrowdingSignal(
                    pair=pair, signal_type='vol_percentile', value=vp,
                    threshold=VOL_PERCENTILE_LOW, direction='overbought',
                    as_of_date=as_of, source='daily_prices',
                ))
                signal_values.append((VOL_PERCENTILE_LOW - vp) / VOL_PERCENTILE_LOW)

        # 3. Composite score
        if signal_values:
            composite = min(100.0, np.mean(signal_values) * 50)
        else:
            composite = 0.0

        # Determine label
        if composite >= 70:
            label = 'Extreme Long' if any(
                s.direction == 'overbought' for s in signals
            ) else 'Extreme Short'
        elif composite >= 40:
            label = 'Moderate Crowding'
        else:
            label = 'Normal'

        scores.append(CrowdingScore(
            pair=pair, composite_score=round(composite, 1),
            signals=signals, as_of_date=as_of, label=label,
        ))

    return sorted(scores, key=lambda s: s.composite_score, reverse=True)


def get_crowded_trade_dataframe(as_of: Optional[date] = None) -> pd.DataFrame:
    """Return a DataFrame suitable for dashboard display."""
    scores = compute_crowding_scores(as_of)
    rows = []
    for s in scores:
        signal_types = ', '.join(sig.signal_type for sig in s.signals) if s.signals else '-'
        directions = ', '.join(sig.direction for sig in s.signals) if s.signals else '-'
        rows.append({
            'Pair': s.pair,
            'Crowding Score': s.composite_score,
            'Label': s.label,
            'Active Signals': signal_types,
            'Direction': directions,
            'Signal Count': len(s.signals),
        })
    return pd.DataFrame(rows)


if __name__ == '__main__':
    df = get_crowded_trade_dataframe()
    print(df.to_string(index=False))
    ENGINE.dispose()
