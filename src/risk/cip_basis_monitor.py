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
    ccy_clean = ccy.strip().upper()
    try:
        df = dao.datasets.load(
            "rates.ois.history",
            filters={
                "ccy": ccy_clean,
                "start_date": date.today() - timedelta(days=756),
            },
        ).require_usable()
        if df is not None and not df.empty:
            return df.rename(columns={"quote_date": "date"})
    except Exception:
        pass

    local_swap_tickers = {
        "USD": {"1M": "USOSFR1 Index", "3M": "USOSFR3 Index", "6M": "USOSFR6 Index", "1Y": "USOSFR1Z Index"},
        "EUR": {"1M": "EUREST1M Index", "3M": "EUREST3 Index", "6M": "EUREST6M Index", "1Y": "EUSA1 Curncy"},
        "JPY": {"1M": "TONA1M Index", "3M": "TONA3M Index", "6M": "TONA6M Index", "1Y": "JYSO1 Curncy"},
        "GBP": {"1M": "SONIOFR1 Index", "3M": "SONIOFR3 Index", "6M": "SONIOFR6 Index", "1Y": "BPSWS1 Curncy"},
        "CHF": {"3M": "SSARON3M Index", "1Y": "SFSNT1 Curncy"},
        "AUD": {"3M": "BBSW3M Index", "1Y": "ADSWAP1Q Curncy"},
        "CAD": {"3M": "CDOR03 Index", "1Y": "CDSW1 Curncy"},
        "NZD": {"3M": "NDBB3M Curncy", "1Y": "NDSWAP1 Curncy"},
        "CNH": {"3M": "CNH3MDF Index", "1Y": "CCSWNI1 Curncy"},
        "SGD": {"3M": "SORACURN Index", "1Y": "SDSOA1 Curncy"},
        "KRW": {"3M": "KRW3M Index", "1Y": "KWSWO1 Curncy"},
        "INR": {"3M": "MIBOR3M Index", "1Y": "IRSW1 Curncy"},
        "TWD": {"3M": "TAIBOR3M Index", "1Y": "TDSW1 Curncy"},
        "IDR": {"3M": "JIBOR3M Index", "1Y": "IDSW1 Curncy"},
        "MYR": {"3M": "KLIB3M Index", "1Y": "MYSW1 Curncy"},
        "PHP": {"3M": "PHIREF3M Index", "1Y": "PHSW1 Curncy"},
        "THB": {"3M": "THFX3M Index", "1Y": "THSW1 Curncy"},
        "MXN": {"3M": "MXIBTIIE Index", "1Y": "MPSW1B Curncy"},
    }
    tmap = local_swap_tickers.get(ccy_clean, {})
    if tmap:
        try:
            res = dao.market.history(
                symbols=tuple(tmap.values()),
                start=date.today() - timedelta(days=756),
                end=date.today(),
                fields=("close_price",),
            ).require_usable()
            if res is not None and not res.empty:
                inv_map = {v: k for k, v in tmap.items()}
                rows = []
                if "symbol" in res.columns and "close_price" in res.columns:
                    dcol = "trade_date" if "trade_date" in res.columns else "date"
                    for _, r in res.dropna(subset=["close_price"]).iterrows():
                        sym = str(r["symbol"])
                        if sym in inv_map:
                            rows.append({"date": r[dcol], "ccy": ccy_clean, "tenor": inv_map[sym], "rate": float(r["close_price"])})
                else:
                    for col_sym, t_lbl in inv_map.items():
                        if col_sym in res.columns:
                            for idx_d, val in res[col_sym].dropna().items():
                                rows.append({"date": idx_d, "ccy": ccy_clean, "tenor": t_lbl, "rate": float(val)})
                if rows:
                    return pd.DataFrame(rows)
        except Exception:
            pass
    return pd.DataFrame()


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

    local_swaps = load_swap_rates(foreign_ccy)
    local_benchmark_rates_pct = {
        "USD": 5.25, "EUR": 3.60, "JPY": 0.30, "GBP": 5.10, "CHF": 1.50,
        "AUD": 4.35, "CAD": 4.50, "NZD": 5.25, "CNH": 2.20, "SGD": 3.10,
        "KRW": 3.35, "INR": 6.50, "TWD": 1.75, "IDR": 6.25, "MYR": 3.25,
        "PHP": 6.00, "THB": 2.50, "MXN": 10.75,
    }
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

            foreign_rate_dec = local_benchmark_rates_pct.get(foreign_ccy, 3.0) / 100.0
            if local_swaps is not None and not local_swaps.empty:
                f_sub = local_swaps[local_swaps['tenor'] == usd_tenor] if 'tenor' in local_swaps.columns else local_swaps
                if f_sub.empty:
                    f_sub = local_swaps
                f_match = f_sub[f_sub['date'] == qd] if 'date' in f_sub.columns else pd.DataFrame()
                if f_match.empty and not f_sub.empty:
                    f_match = f_sub.iloc[-1:]
                if not f_match.empty and 'rate' in f_match.columns:
                    foreign_rate_dec = float(f_match.iloc[0]['rate']) / 100.0

            if outright and outright > 0:
                spot_est = outright - fwd_pts if fwd_pts is not None else outright
                if spot_est and spot_est > 0:
                    from src.pricing.fx_forward_pricer import FXForwardPricer
                    days = CIP_TENOR_DAYS.get(tenor, 91)
                    tenor_years = days / 360.0
                    is_usd_base = pair.startswith("USD")
                    if is_usd_base:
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
                            r_quote=foreign_rate_dec,
                            tenor_years=tenor_years
                        )
                    else:
                        base_factor = 1.0 + usd_rate * tenor_years
                        fwd_implied_foreign = float(((spot_est / outright) * base_factor - 1.0) / tenor_years)
                        cip_basis = float((fwd_implied_foreign - foreign_rate_dec) * 10000.0)

                    snapshots.append(CIPSnapshot(
                        pair=pair, tenor=tenor, quote_date=qd,
                        spot=round(spot_est, 5),
                        fwd_points=round(fwd_pts, 5) if fwd_pts else None,
                        outright=round(outright, 5),
                        fwd_implied_rate=round(fwd_implied_foreign * 100, 4),
                        usd_rate=round(usd_rate * 100, 4),
                        foreign_rate=round(foreign_rate_dec * 100, 4),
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
                'Foreign Rate': s.foreign_rate,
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


def get_cip_table(pairs: Optional[List[str]] = None, lookback_days: int = 365) -> pd.DataFrame:
    """Compute CIP basis table across requested pairs using per-currency swap/policy rates."""
    target_pairs = pairs if pairs is not None else list(PAIR_TO_CCY.keys())
    all_rows = []
    for pair in target_pairs:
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
                'Foreign Rate': s.foreign_rate,
                'CIP Basis (bps)': s.cip_basis_bps,
            })
    df = pd.DataFrame(all_rows)
    if df.empty:
        return df
    latest = df.loc[df.groupby(['Pair', 'Tenor'])['Date'].idxmax()]
    return latest.sort_values('CIP Basis (bps)').reset_index(drop=True)


if __name__ == '__main__':
    df = get_latest_cip_summary()
    if not df.empty:
        print(f"CIP Basis Summary ({df['Date'].max()}):")
        print(df[['Pair', 'Tenor', 'CIP Basis (bps)', 'USD Rate']].to_string(index=False))
    else:
        print("No CIP data available.")
