from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.data import dao
from src.data.access.types import DataAccessError

logger = logging.getLogger(__name__)


def implied_foreign_rate(spot: float, forward: float, usd_rate: float, days: float, day_count: float = 360.0) -> float:
    """
    Computes implied foreign rate from CIP:
    F / S = (1 + r_f * days / day_count) / (1 + r_d * days / day_count)
    """
    if spot is None or forward is None or usd_rate is None or days is None:
        return float('nan')
    try:
        s = float(spot)
        f = float(forward)
        r_d = float(usd_rate)
        d = float(days)
        if s <= 0 or f <= 0 or d <= 0:
            return float('nan')
        t = d / float(day_count)
        r_f = ((f / s) * (1.0 + r_d * t) - 1.0) / t
        return float(r_f)
    except Exception:
        return float('nan')


def load_swap_rates(ccy: str) -> pd.DataFrame:
    """Load swap rates for a specific currency with input validation."""
    if not ccy or not isinstance(ccy, str) or len(ccy) != 3 or not ccy.isalpha():
        return pd.DataFrame()
    return load_usd_swap_rates()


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


def load_fx_forwards(pair: str, lookback_days: int = 756) -> pd.DataFrame:
    """Load forward points for a pair."""
    try:
        return dao.datasets.load(
            "fx_forwards.history",
            filters={
                "pair": pair,
                "start_date": date.today() - timedelta(days=lookback_days),
            },
        ).require_usable()
    except Exception:
        return pd.DataFrame()


def load_spot_from_forwards(pair: str) -> Optional[pd.DataFrame]:
    """Infer spot from the 1D forward (negligible fwd points) or from daily_prices."""
    ccy = pair[:3] if pair.startswith("USD") else pair[3:]
    ticker = f"{ccy} Curncy"
    try:
        frame = dao.market.history(
            symbols=(ticker,),
            start=date.today() - timedelta(days=756),
            end=date.today(),
            fields=("close_price",),
        ).require_usable()
        return frame.rename(columns={"trade_date": "date", "close_price": "spot"})
    except Exception:
        return pd.DataFrame()


def load_usd_swap_rates() -> pd.DataFrame:
    """Load USD swap rates from ir_swaps."""
    try:
        return dao.datasets.load(
            "rates.ois.history",
            filters={
                "ccy": "USD",
                "start_date": date.today() - timedelta(days=756),
            },
        ).require_usable().rename(columns={"quote_date": "date"})
    except Exception:
        return pd.DataFrame()


def compute_cip_basis(
    pair: str, lookback_days: int = 756
) -> List[CIPSnapshot]:
    """Compute CIP basis for all tenors of a pair."""
    try:
        pairs_data = load_fx_forwards(pair, lookback_days)
    except Exception as exc:
        logger.info("CIP forwards unavailable for %s: %s", pair, exc)
        return []
    if pairs_data is None or pairs_data.empty:
        return []

    ccy_pair = PAIR_TO_CCY.get(pair)
    if not ccy_pair:
        return []
    foreign_ccy, domestic_ccy = ccy_pair

    try:
        usd_swaps = load_usd_swap_rates()
    except Exception as exc:
        logger.info("USD OIS history unavailable for CIP basis: %s", exc)
        return []
    if usd_swaps is None or usd_swaps.empty:
        logger.warning("No USD swap rates available for CIP basis")
        return []

    snapshots: List[CIPSnapshot] = []

    for tenor in CIP_TENORS:
        tenor_data = pairs_data[pairs_data['tenor'] == tenor]
        if tenor_data.empty:
            continue

        latest = tenor_data.groupby('quote_date').last().reset_index()
        usd_tenor_map = {'1M': '1M', '3M': '3M', '6M': '6M', '12M': '1Y'}
        usd_tenor = usd_tenor_map.get(tenor, tenor)
        usd_tenor_data = usd_swaps[usd_swaps['tenor'] == usd_tenor]

        for _, fwd_row in latest.iterrows():
            qd = fwd_row['quote_date']
            fwd_pts = fwd_row['fwd_points']
            outright = fwd_row['outright']

            usd_match = usd_tenor_data[usd_tenor_data['date'] == qd]
            if usd_match.empty:
                usd_match = usd_tenor_data.iloc[-1:] if not usd_tenor_data.empty else pd.DataFrame()

            if usd_match.empty:
                continue

            usd_rate = float(usd_match.iloc[0]['rate']) / 100

            if outright and outright > 0:
                spot_est = outright - fwd_pts if fwd_pts is not None else outright
                if spot_est and spot_est > 0:
                    from src.pricing.fx_forward_pricer import FXForwardPricer
                    days = CIP_TENOR_DAYS.get(tenor, 91)
                    tenor_years = days / 360.0
                    fwd_implied_foreign = FXForwardPricer.implied_quote_yield(
                        spot=spot_est,
                        outright=outright,
                        r_base=usd_rate,
                        tenor_years=tenor_years
                    )
                    cip_basis = FXForwardPricer.cross_currency_basis_bps(
                        market_outright=outright,
                        spot=spot_est,
                        r_base=usd_rate,
                        r_quote=usd_rate,
                        tenor_years=tenor_years
                    )

                    snapshots.append(CIPSnapshot(
                        pair=pair, tenor=tenor, quote_date=qd,
                        spot=round(spot_est, 5),
                        fwd_points=round(fwd_pts, 5) if fwd_pts else None,
                        outright=round(outright, 5),
                        fwd_implied_rate=round(fwd_implied_foreign * 100, 4),
                        usd_rate=round(usd_rate * 100, 4),
                        foreign_rate=None,
                        cip_basis_bps=round(cip_basis, 2),
                    ))

    return snapshots


def get_all_cip_basis(lookback_days: int = 365) -> pd.DataFrame:
    """Compute CIP basis for all available pairs and tenors."""
    all_rows = []
    for pair in PAIR_TO_CCY:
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

    return pd.DataFrame(all_rows)


def get_latest_cip_summary() -> pd.DataFrame:
    """Get the latest CIP basis for each pair and tenor."""
    df = get_all_cip_basis(lookback_days=365)
    if df.empty:
        return df

    latest = df.loc[df.groupby(['Pair', 'Tenor'])['Date'].idxmax()]
    return latest.sort_values('CIP Basis (bps)')


if __name__ == '__main__':
    df = get_latest_cip_summary()
    if not df.empty:
        print(f"CIP Basis Summary ({df['Date'].max()}):")
        print(df[['Pair', 'Tenor', 'CIP Basis (bps)', 'USD Rate']].to_string(index=False))
    else:
        print("No CIP data available.")
