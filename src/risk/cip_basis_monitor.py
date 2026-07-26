from __future__ import annotations
"""
cip_basis_monitor.py — Cross-Currency Basis & CIP Deviation Monitor

Computes Covered Interest Parity (CIP) deviations for FX pairs:
    CIP basis = forward-implied yield - actual deposit/swap yield
    
Positive basis = foreign currency funding is cheaper than USD via FX swap
Negative basis = USD funding premium (dollar shortage signal)

Sources:
- Forward points from fx_forwards table
- USD swap rates from ir_swaps or ir_curves
- Foreign swap rates from ir_curves (when available)
"""

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text

from src.core.cfg_base import sql_string

logger = logging.getLogger(__name__)


# Tenors we can compute CIP for (must exist in fx_forwards)
CIP_TENORS = ['1M', '3M', '6M', '12M']
CIP_TENOR_DAYS = {'1M': 30, '3M': 91, '6M': 182, '12M': 365}

# Map pair to deposit/swap rate currency pairs
PAIR_TO_CCY = {
    'EURUSD': ('EUR', 'USD'), 'USDJPY': ('JPY', 'USD'),
    'GBPUSD': ('GBP', 'USD'), 'USDCHF': ('CHF', 'USD'),
    'AUDUSD': ('AUD', 'USD'), 'USDCAD': ('CAD', 'USD'),
    'NZDUSD': ('NZD', 'USD'), 'USDCNH': ('CNH', 'USD'),
    'USDMXN': ('MXN', 'USD'), 'USDSGD': ('SGD', 'USD'),
    'USDINR': ('INR', 'USD'), 'USDKRW': ('KRW', 'USD'),
    'USDTWD': ('TWD', 'USD'), 'USDMYR': ('MYR', 'USD'),
    'USDIDR': ('IDR', 'USD'), 'USDTHB': ('THB', 'USD'),
    'USDPHP': ('PHP', 'USD'), 'EURJPY': ('EUR', 'JPY'),
    'GBPJPY': ('GBP', 'JPY'),
}


@dataclass
class CIPSnapshot:
    """CIP deviation snapshot for one pair/tenor/date."""
    pair: str
    tenor: str
    quote_date: date
    spot: Optional[float]
    fwd_points: Optional[float]
    outright: Optional[float]
    fwd_implied_rate: Optional[float]  # Foreign rate implied by forward
    usd_rate: Optional[float]  # USD deposit/swap rate
    foreign_rate: Optional[float]  # Foreign deposit/swap rate (if available)
    cip_basis_bps: Optional[float]  # CIP deviation in bps
    # cip_basis = fwd_implied_rate - foreign_rate  (if foreign_rate available)
    # or = usd_rate - fwd_implied_rate (if only USD rate)


def load_fx_forwards(pair: str, lookback_days: int = 756) -> pd.DataFrame:
    """Load forward points for a pair."""
    from src.core.db_pool import get_pooled_engine
    ENGINE = get_pooled_engine('pikachu_v2')
    with get_pooled_engine("pikachu_v2", "maria").connect() as conn:
        df = pd.read_sql(text("""
            SELECT quote_date, tenor, fwd_points, outright
            FROM fx_forwards
            WHERE pair = :pair
              AND quote_date >= :start
            ORDER BY quote_date, tenor
        """), conn, params={
            'pair': pair,
            'start': date.today() - timedelta(days=lookback_days),
        })
    return df


def load_spot_from_forwards(pair: str) -> Optional[pd.DataFrame]:
    """Infer spot from the 1D forward (negligible fwd points) or from daily_prices."""
    from src.core.db_pool import get_pooled_engine
    ENGINE = get_pooled_engine('pikachu_v2')
    with get_pooled_engine("pikachu_v2", "maria").connect() as conn:
        # Try daily_prices first
        ccy = pair[:3] if pair.startswith('USD') else pair[3:]
        ticker = f"{ccy} Curncy"
        df = pd.read_sql(text("""
            SELECT trade_date as date, close_price as spot
            FROM daily_prices
            WHERE ticker = :tkr
            ORDER BY trade_date
        """), conn, params={'tkr': ticker})
        if not df.empty:
            return df

    return None


def load_usd_swap_rates() -> pd.DataFrame:
    """Load USD swap rates from ir_swaps."""
    from src.core.db_pool import get_pooled_engine
    ENGINE = get_pooled_engine('pikachu_v2')
    with get_pooled_engine("pikachu_v2", "maria").connect() as conn:
        df = pd.read_sql(text("""
            SELECT quote_date as date, tenor, rate
            FROM ir_swaps
            WHERE ccy = 'USD'
            ORDER BY quote_date, tenor
        """), conn)
    return df


def compute_cip_basis(
    pair: str, lookback_days: int = 756
) -> List[CIPSnapshot]:
    """Compute CIP basis for all tenors of a pair."""
    pairs_data = load_fx_forwards(pair, lookback_days)
    if pairs_data.empty:
        return []

    # Get CCY pair
    ccy_pair = PAIR_TO_CCY.get(pair)
    if not ccy_pair:
        return []
    foreign_ccy, domestic_ccy = ccy_pair

    # Load USD rates (domestic)
    usd_swaps = load_usd_swap_rates()
    if usd_swaps.empty:
        logger.warning(f"No USD swap rates available for CIP basis")
        return []

    snapshots: List[CIPSnapshot] = []

    for tenor in CIP_TENORS:
        tenor_data = pairs_data[pairs_data['tenor'] == tenor]
        if tenor_data.empty:
            continue

        # Get latest for each date
        latest = tenor_data.groupby('quote_date').last().reset_index()

        # Merge with USD swap rates for matching tenors
        usd_tenor_map = {'1M': '1M', '3M': '3M', '6M': '6M', '12M': '1Y'}
        usd_tenor = usd_tenor_map.get(tenor, tenor)
        usd_tenor_data = usd_swaps[usd_swaps['tenor'] == usd_tenor]

        # For each forward date, compute CIP basis
        for _, fwd_row in latest.iterrows():
            qd = fwd_row['quote_date']
            fwd_pts = fwd_row['fwd_points']
            outright = fwd_row['outright']

            # Get USD rate for this date
            usd_match = usd_tenor_data[usd_tenor_data['date'] == qd]
            if usd_match.empty:
                # Try closest date
                usd_match = usd_tenor_data.iloc[-1:] if not usd_tenor_data.empty else pd.DataFrame()

            if usd_match.empty:
                continue

            usd_rate = float(usd_match.iloc[0]['rate']) / 100  # Convert to decimal

            # Compute CIP: fwd_implied_rate = (F/S - 1) * (360/days) in decimal
            # Or: F = S * (1 + r_foreign * d/360) / (1 + r_usd * d/360)
            # Rearranged: r_foreign = ((F/S) * (1 + r_usd * d/360) - 1) * 360/d
            if outright and outright > 0:
                # We need the spot, infer from the relationship:
                # outright ≈ spot + fwd_points (for small fwd points)
                spot_est = outright - fwd_pts if fwd_pts is not None else outright
                if spot_est and spot_est > 0:
                    days = CIP_TENOR_DAYS.get(tenor, 91)
                    fwd_factor = outright / spot_est
                    r_usd_tenor = usd_rate * days / 360
                    fwd_implied_foreign = ((fwd_factor * (1 + r_usd_tenor) - 1) * 360 / days)
                    cip_basis = (fwd_implied_foreign - usd_rate) * 10000  # in bps

                    snapshots.append(CIPSnapshot(
                        pair=pair, tenor=tenor, quote_date=qd,
                        spot=round(spot_est, 5),
                        fwd_points=round(fwd_pts, 5) if fwd_pts else None,
                        outright=round(outright, 5),
                        fwd_implied_rate=round(fwd_implied_foreign * 100, 4),
                        usd_rate=round(usd_rate * 100, 4),
                        foreign_rate=None,  # Would need foreign swap curve
                        cip_basis_bps=round(cip_basis, 2),
                    ))

    return snapshots


def get_all_cip_basis(lookback_days: int = 365) -> pd.DataFrame:
    """Compute CIP basis for all available pairs and tenors."""
    all_rows = []
    for pair in PAIR_TO_CCY:
        try:
            snapshots = compute_cip_basis(pair, lookback_days)
            for s in snapshots:
                all_rows.append({
                    'Pair': s.pair,
                    'Tenor': s.tenor,
                    'Date': s.quote_date,
                    'Spot': s.spot,
                    'Fwd Pts': s.fwd_points,
                    'Outright': s.outright,
                    'Fwd Implied Rate': s.fwd_implied_rate,
                    'USD Rate': s.usd_rate,
                    'CIP Basis (bps)': s.cip_basis_bps,
                })
        except Exception as e:
            logger.warning(f"Error computing CIP for {pair}: {e}")

    return pd.DataFrame(all_rows)


def get_latest_cip_summary() -> pd.DataFrame:
    """Get the latest CIP basis for each pair and tenor."""
    df = get_all_cip_basis(lookback_days=365)
    if df.empty:
        return df

    # Latest date per pair + tenor
    latest = df.loc[df.groupby(['Pair', 'Tenor'])['Date'].idxmax()]
    return latest.sort_values('CIP Basis (bps)')


if __name__ == '__main__':
    df = get_latest_cip_summary()
    if not df.empty:
        print(f"CIP Basis Summary ({df['Date'].max()}):")
        print(df[['Pair', 'Tenor', 'CIP Basis (bps)', 'USD Rate']].to_string(index=False))
    else:
        print("No CIP data available.")
    ENGINE.dispose()
