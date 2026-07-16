"""
cycle_regime_clock.py — Yield Curve Cycle Regime Classifier

Classifies the current yield curve regime for each available currency:
- **Bull Steepener**: Yields falling, curve steepening (rates rally, long end lags)
- **Bear Steepener**: Yields rising, curve steepening (selloff, long end underperforms)
- **Bull Flattener**: Yields falling, curve flattening (rates rally, long end catches up)
- **Bear Flattener**: Yields rising, curve flattening (selloff, short end leads)
- **Inverted**: Short-end yields > long-end yields
- **Normal**: Positive slope within historical norms

Also classifies macro cycle phase:
- **Expansion**: Low unemployment, rising yields, positive slope
- **Peak**: Flat/inverted curve, late cycle
- **Contraction**: Curve steepening from inversion, yields falling
- **Trough**: Very low yields, steep curve, recovery beginning

Derived purely from ir_curves discount factors (no external data needed).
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


# Regime labels
BULL_STEEPER = "Bull Steepener"
BEAR_STEEPER = "Bear Steepener"
BULL_FLATTENER = "Bull Flattener"
BEAR_FLATTENER = "Bear Flattener"
INVERTED = "Inverted"
NORMAL = "Normal"
MIXED = "Mixed"

CYCLE_EXPANSION = "Expansion"
CYCLE_PEAK = "Peak / Late Cycle"
CYCLE_CONTRACTION = "Contraction"
CYCLE_TROUGH = "Trough / Recovery"
CYCLE_UNKNOWN = "Unknown"

# Tenor mapping for curve points
TENOR_MATURITY_MAP = {
    '3M': 0.25, '6M': 0.5, '1Y': 1.0, '2Y': 2.0, '3Y': 3.0,
    '4Y': 4.0, '5Y': 5.0, '6Y': 6.0, '7Y': 7.0, '8Y': 8.0,
    '9Y': 9.0, '10Y': 10.0, '12Y': 12.0, '15Y': 15.0,
    '18Y': 18.0, '20Y': 20.0, '30Y': 30.0,
}


def _tenor_to_years(tenor: str) -> float:
    """Convert tenor label to years for the given tenor."""
    t = tenor.upper().strip()
    if t in TENOR_MATURITY_MAP:
        return TENOR_MATURITY_MAP[t]
    if t.endswith('Y') or t.endswith('YR'):
        return float(t.replace('Y', '').replace('YR', '').strip())
    if t.endswith('M') or t.endswith('MO'):
        return float(t.replace('M', '').replace('MO', '').strip()) / 12
    return 0.0


def discount_to_yield(df: float, years: float) -> float:
    """Convert stored rate to decimal.
    
    NOTE: The ir_curves 'discount_factor' column actually stores
    the swap rate or govt bond yield in percent (e.g., 4.5284 = 4.5284%).
    No conversion needed — just return as-is (already in percent).
    """
    return df


def load_curve_data(
    ccy: str, lookback_days: int = 756
) -> pd.DataFrame:
    """Load discount factors and convert to yields for a currency."""
    from src.core.db_pool import get_pooled_engine
    with get_pooled_engine("pikachu_v2", "maria").connect() as conn:
        query = text("""
            SELECT curve_date as date, tenor, discount_factor
            FROM ir_curves
            WHERE ccy = :ccy
              AND curve_date >= :start
            ORDER BY curve_date, tenor
        """)
        df = pd.read_sql(query, conn, params={
            'ccy': ccy,
            'start': date.today() - timedelta(days=lookback_days),
        })

    if df.empty:
        return df

    # The 'discount_factor' column actually stores rate in percent
    # (populate_ir_fx.py writes swap rates/bond yields here)
    df['years'] = df['tenor'].apply(_tenor_to_years)
    df['yield'] = df['discount_factor']  # Already in percent
    return df


def compute_key_spreads(df: pd.DataFrame) -> pd.DataFrame:
    """Compute 2s10s and 2s5s and 5s10s spreads per date."""
    # Find short and long tenors
    spreads = []
    for d, group in df.groupby('date'):
        group = group.sort_values('years')
        yields_by_year = {row['years']: row['yield'] for _, row in group.iterrows()}

        # Get yields at key maturities (interpolated if needed)
        def get_yield_at(target_year: float) -> Optional[float]:
            years = sorted(yields_by_year.keys())
            if not years:
                return None
            # Exact match
            if target_year in yields_by_year:
                return yields_by_year[target_year]
            return None

        y2 = None
        y5 = None
        y10 = None

        for y, val in yields_by_year.items():
            if 1.5 <= y <= 2.5:
                y2 = val
            elif 4.5 <= y <= 5.5:
                y5 = val
            elif 9.0 <= y <= 11.0:
                y10 = val

        if y2 is not None and y10 is not None:
            spreads.append({
                'date': d,
                'y2': y2,  # already in percent
                'y5': y5 if y5 is not None else None,
                'y10': y10,
                's2s10': (y10 - y2),  # slope in percent
                's2s5': (y5 - y2) if y5 is not None else None,
                's5s10': (y10 - y5) if y5 is not None else None,
            })

    return pd.DataFrame(spreads)


def classify_regime(current_slope: float, prev_slope: float,
                     current_y2: float, prev_y2: float) -> str:
    """Classify yield curve regime from slope and yield level changes."""
    slope_chg = current_slope - prev_slope
    y2_chg = current_y2 - prev_y2

    # Check inversion first
    if current_slope < -0.10:  # More than 10bp inverted
        return INVERTED
    if current_slope < 0:
        return INVERTED

    # Steepening vs flattening
    if slope_chg > 0.05:  # Steepening by >5bp
        if y2_chg > 0:
            return BEAR_STEEPER  # Yields up, curve steeper
        else:
            return BULL_STEEPER  # Yields down, curve steeper
    elif slope_chg < -0.05:  # Flattening by >5bp
        if y2_chg > 0:
            return BEAR_FLATTENER  # Yields up, curve flatter
        else:
            return BULL_FLATTENER  # Yields down, curve flatter
    else:
        # Stable slope
        if abs(current_slope) < 0.5:
            return NORMAL
        return NORMAL


def classify_cycle_phase(regime: str, s2s10: float, s2s10_percentile: float,
                          y2_percentile: float) -> str:
    """Classify macro cycle phase from yield curve shape and levels."""
    if regime in (BEAR_FLATTENER, INVERTED) and y2_percentile > 0.7:
        return CYCLE_PEAK
    elif regime == BULL_STEEPER and s2s10 < 0:
        # Steepening from inversion = recession/contraction
        return CYCLE_CONTRACTION
    elif regime == BULL_STEEPER and s2s10 > 0 and y2_percentile < 0.3:
        return CYCLE_TROUGH
    elif regime == BULL_STEEPER and y2_percentile < 0.5:
        return CYCLE_TROUGH
    elif regime == BULL_FLATTENER and s2s10_percentile > 0.5:
        return CYCLE_EXPANSION
    elif regime == BEAR_STEEPER:
        return CYCLE_EXPANSION
    elif regime == NORMAL and s2s10 > 0 and y2_percentile < 0.6:
        return CYCLE_EXPANSION
    elif regime == INVERTED:
        return CYCLE_PEAK
    else:
        return CYCLE_UNKNOWN


@dataclass
class CycleRegimeSnapshot:
    """Complete cycle regime assessment for one currency at one date."""
    ccy: str
    date: date
    y2: float  # 2Y yield %
    y10: float  # 10Y yield %
    s2s10: float  # 2s10s slope in %
    s2s10_change_1w: float  # 1-week change in slope
    y2_change_1w: float  # 1-week change in 2Y yield
    regime: str  # Bull/Bear Steepener/Flattener/Inverted
    cycle_phase: str  # Expansion/Peak/Contraction/Trough
    s2s10_percentile_1y: float  # Where is the slope vs 1yr range
    y2_percentile_1y: float  # Where is 2Y yield vs 1yr range


def get_current_regime(ccy: str) -> Optional[CycleRegimeSnapshot]:
    """Get the current yield curve regime for a currency."""
    df = load_curve_data(ccy)
    if df.empty:
        return None

    spreads = compute_key_spreads(df)
    if spreads.empty:
        return None

    latest = spreads.iloc[-1]
    latest_date = latest['date']

    # Get previous point for change (1 week ago = ~5 rows back)
    prev = spreads.iloc[-6] if len(spreads) > 6 else spreads.iloc[0]

    # Compute percentiles
    s2s10_pct = (spreads['s2s10'] < latest['s2s10']).mean()
    y2_pct = (spreads['y2'] < latest['y2']).mean()

    # Classify
    regime = classify_regime(
        latest['s2s10'], prev['s2s10'],
        latest['y2'], prev['y2'],
    )
    cycle_phase = classify_cycle_phase(
        regime, latest['s2s10'], s2s10_pct, y2_pct,
    )

    return CycleRegimeSnapshot(
        ccy=ccy,
        date=latest_date,
        y2=round(latest['y2'], 3),
        y10=round(latest['y10'], 3),
        s2s10=round(latest['s2s10'], 3),
        s2s10_change_1w=round(latest['s2s10'] - prev['s2s10'], 3),
        y2_change_1w=round(latest['y2'] - prev['y2'], 3),
        regime=regime,
        cycle_phase=cycle_phase,
        s2s10_percentile_1y=round(s2s10_pct, 2),
        y2_percentile_1y=round(y2_pct, 2),
    )


def get_all_regimes() -> List[CycleRegimeSnapshot]:
    """Get current regime for all available currencies."""
    from src.core.db_pool import get_pooled_engine
    with get_pooled_engine("pikachu_v2", "maria").connect() as conn:
        ccys = conn.execute(
            text("SELECT DISTINCT ccy FROM ir_curves ORDER BY ccy")
        ).fetchall()

    results = []
    for (ccy,) in ccys:
        try:
            snap = get_current_regime(ccy)
            if snap:
                results.append(snap)
        except Exception as e:
            logger.warning(f"Error classifying {ccy}: {e}")

    return results


def get_regime_dataframe() -> pd.DataFrame:
    """Return a DataFrame suitable for dashboard display."""
    regimes = get_all_regimes()
    rows = []
    for r in regimes:
        rows.append({
            'Currency': r.ccy,
            '2Y Yield': f'{r.y2:.2f}%',
            '10Y Yield': f'{r.y10:.2f}%',
            '2s10s': f'{r.s2s10:.2f}%',
            '1W Chg': f'{r.s2s10_change_1w:+.2f}%',
            'Regime': r.regime,
            'Cycle Phase': r.cycle_phase,
            'Slope %ile': f'{r.s2s10_percentile_1y:.0%}',
            '2Y %ile': f'{r.y2_percentile_1y:.0%}',
        })
    return pd.DataFrame(rows)


if __name__ == '__main__':
    df = get_regime_dataframe()
    print(df.to_string(index=False))
    ENGINE.dispose()
