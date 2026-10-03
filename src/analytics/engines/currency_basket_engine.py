"""
Currency Basket Engine & Implied Forward Curve Calculator.
Calculates geometric effective currency baskets (CFETS, THB, SGD, TWD)
and builds implied forward curves from market forward outrights and points.
Supports custom constituents, customizable user weights, independent base dates,
and dynamic forward tenor selection.
"""

from __future__ import annotations
import numpy as np
import pandas as pd
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple, Any

from src.data import unified_dao
from src.data.access import AccessPolicy
from src.pricing.bfix_engine import BASKET_WEIGHTS

# Official CFETS constituent weights (updated from latest Bloomberg CIX formula)
CFETS_WEIGHTS = dict(BASKET_WEIGHTS)

# Trade-weighted proxy weights for SGD (MAS S$NEER major trade partners)
SGD_NEER_WEIGHTS = {
    'CNY': 0.160, 'USD': 0.140, 'MYR': 0.130, 'EUR': 0.110, 'JPY': 0.085,
    'IDR': 0.070, 'KRW': 0.060, 'TWD': 0.055, 'THB': 0.050, 'GBP': 0.045,
    'AUD': 0.045, 'INR': 0.030, 'VND': 0.020
}

# Trade-weighted proxy weights for THB (Bank of Thailand NEER major partners)
THB_NEER_WEIGHTS = {
    'CNY': 0.220, 'USD': 0.160, 'JPY': 0.140, 'EUR': 0.100, 'MYR': 0.065,
    'SGD': 0.055, 'VND': 0.050, 'KRW': 0.045, 'AUD': 0.040, 'IDR': 0.035,
    'TWD': 0.035, 'GBP': 0.030, 'INR': 0.025
}

# Trade-weighted proxy weights for TWD (CBC Taiwan NEER major partners)
TWD_NEER_WEIGHTS = {
    'CNY': 0.280, 'USD': 0.220, 'EUR': 0.110, 'JPY': 0.100, 'KRW': 0.070,
    'SGD': 0.050, 'MYR': 0.040, 'VND': 0.040, 'THB': 0.035, 'AUD': 0.030,
    'GBP': 0.025
}

BASKET_DEFINITIONS = {
    'CFETS': {'name': 'CFETS RMB Index', 'anchor_ccy': 'CNY', 'weights': CFETS_WEIGHTS},
    'SGD': {'name': 'SGD S$NEER Basket', 'anchor_ccy': 'SGD', 'weights': SGD_NEER_WEIGHTS},
    'THB': {'name': 'THB NEER Basket', 'anchor_ccy': 'THB', 'weights': THB_NEER_WEIGHTS},
    'TWD': {'name': 'TWD NEER Basket', 'anchor_ccy': 'TWD', 'weights': TWD_NEER_WEIGHTS},
}

BASE_CCY = {'EUR', 'GBP', 'AUD', 'NZD'}


class CurrencyBasketEngine:
    """Calculates spot geometric baskets and forward implied term structures."""

    @staticmethod
    def _map_ccy_to_symbol(ccy: str) -> str:
        """Map standard 3-letter currency code to database Bloomberg symbol."""
        if ccy in ('CNY', 'CNH'):
            return 'USDCNH Curncy'
        if ccy in BASE_CCY:
            return f'{ccy}USD Curncy'
        return f'USD{ccy} Curncy'

    @classmethod
    def fetch_spot_rates(
        cls,
        lookback_days: int = 365,
        extra_currencies: Optional[List[str]] = None,
    ) -> pd.DataFrame:
        """Fetch daily close FX rates for basket currencies against USD."""
        all_ccys = set()
        for b_info in BASKET_DEFINITIONS.values():
            all_ccys.add(b_info['anchor_ccy'])
            all_ccys.update(b_info['weights'].keys())

        if extra_currencies:
            all_ccys.update(extra_currencies)

        # Exclude missing currencies that are not tracked in market database
        for missing_ccy in ('AED', 'DKK', 'RUB'):
            all_ccys.discard(missing_ccy)

        symbols = []
        ccy_to_sym = {}
        for ccy in all_ccys:
            if ccy == 'USD':
                continue
            sym = cls._map_ccy_to_symbol(ccy)
            symbols.append(sym)
            ccy_to_sym[ccy] = sym

        res = unified_dao.market.history(
            symbols=tuple(set(symbols)),
            start=date.today() - timedelta(days=lookback_days + 30),
            end=date.today(),
            fields=('close_price',),
            policy=AccessPolicy.ANALYSIS,
        )

        df = getattr(res, 'data', None)
        if df is None or df.empty:
            raise RuntimeError("Market data unavailable from Unified DAO.")

        usd_rates = pd.DataFrame(index=df.index)
        for ccy, sym in ccy_to_sym.items():
            if sym in df.columns:
                series = pd.to_numeric(df[sym], errors='coerce')
                if ccy in BASE_CCY:
                    usd_rates[ccy] = series  # Already USD per CCY (e.g. 1.08 EUR/USD)
                else:
                    usd_rates[ccy] = 1.0 / series.replace(0, np.nan)  # Convert USD/CCY -> USD per CCY

        usd_rates['USD'] = 1.0
        return usd_rates.ffill().dropna(how='all')

    @classmethod
    def compute_basket_series(
        cls,
        usd_rates: pd.DataFrame,
        basket_key: str,
        custom_weights: Optional[Dict[str, float]] = None,
        base_date: Optional[str] = None,
    ) -> pd.Series:
        """
        Compute geometric effective currency basket:
        Basket_A(t) = 100 * exp( sum( w_j * ln( (X_A/j(t)) / (X_A/j(t0)) ) ) )
        where X_A/j is the cross rate of foreign ccy j per 1 unit of A.
        X_A/j = (USD per A) / (USD per j).
        """
        if basket_key not in BASKET_DEFINITIONS:
            raise ValueError(f"Unknown basket: {basket_key}")

        b_info = BASKET_DEFINITIONS[basket_key]
        anchor = b_info['anchor_ccy']
        weights = custom_weights if custom_weights is not None else b_info['weights']

        if anchor not in usd_rates.columns:
            return pd.Series(dtype=float)

        avail_peers = [c for c in weights if c in usd_rates.columns and c != anchor]
        if not avail_peers:
            return pd.Series(dtype=float)

        w_series = pd.Series({c: float(weights[c]) for c in avail_peers})
        total_w = w_series.sum()
        if total_w <= 0:
            return pd.Series(dtype=float)
        w_norm = w_series / total_w

        # Cross rates X_{anchor / j} = (USD per anchor) / (USD per j)
        anchor_usd = usd_rates[anchor]
        cross_rates = pd.DataFrame(index=usd_rates.index)
        for ccy in avail_peers:
            cross_rates[ccy] = anchor_usd / usd_rates[ccy]

        cross_rates = cross_rates.ffill().dropna()
        if cross_rates.empty:
            return pd.Series(dtype=float)

        # Resolve user-specified base date where basket is fixed to 100.0
        if base_date is not None:
            base_date_str = str(base_date).split('T')[0]
            if base_date_str in cross_rates.index:
                t0_rates = cross_rates.loc[base_date_str]
            else:
                # Find closest prior or closest available date
                idx_dates = [str(d).split('T')[0] for d in cross_rates.index]
                prior_dates = [d for d in idx_dates if d <= base_date_str]
                chosen = prior_dates[-1] if prior_dates else idx_dates[0]
                t0_rates = cross_rates.loc[chosen]
        else:
            t0_rates = cross_rates.iloc[0]

        # Geometric weighted index normalized to 100.0 on base_date
        log_ratios = np.log(cross_rates.div(t0_rates))
        basket_index = 100.0 * np.exp((log_ratios * w_norm).sum(axis=1))
        basket_index.name = basket_key
        return basket_index

    @classmethod
    def fetch_basket_forward_curve(
        cls,
        basket_key: str,
        custom_weights: Optional[Dict[str, float]] = None,
        tenors: Tuple[str, ...] = ('1M', '3M', '6M', '12M'),
    ) -> Dict[str, Any]:
        """
        Builds the basket forward curve from market outrights in fx_forwards.
        Forward Basket = Spot Basket * exp( sum( w_j * ln( F_{A/j}(T) / S_{A/j} ) ) )
        Returns spot level, forward levels, forward points, and annualized implied carry.
        """
        if basket_key not in BASKET_DEFINITIONS:
            raise ValueError(f"Unknown basket: {basket_key}")

        b_info = BASKET_DEFINITIONS[basket_key]
        anchor = b_info['anchor_ccy']
        weights = custom_weights if custom_weights is not None else b_info['weights']

        # Load latest forward outrights from MariaDB via DAO connection
        rows = []
        try:
            comp = unified_dao._get_components()
            engine = comp.query._canonical_store.engine

            from sqlalchemy import text
            with engine.connect() as conn:
                rows = conn.execute(text("""
                    SELECT pair, tenor, outright, fwd_points, quote_date
                    FROM fx_forwards
                    WHERE quote_date = (SELECT MAX(quote_date) FROM fx_forwards)
                """)).fetchall()
        except Exception:
            return {}

        if not rows:
            return {}

        fwd_df = pd.DataFrame(rows, columns=['pair', 'tenor', 'outright', 'fwd_points', 'quote_date'])
        fwd_df['outright'] = pd.to_numeric(fwd_df['outright'], errors='coerce')

        tenor_days = {'1W': 7, '1M': 30, '3M': 91, '6M': 182, '12M': 365}
        curve_data = []

        # Spot baseline
        spot_rates = cls.fetch_spot_rates(lookback_days=10, extra_currencies=list(weights.keys()))
        if spot_rates.empty or anchor not in spot_rates.columns:
            return {}

        spot_anchor_usd = float(spot_rates[anchor].dropna().iloc[-1])
        avail_peers = [c for c in weights if c in spot_rates.columns and c != anchor]
        w_series = pd.Series({c: float(weights[c]) for c in avail_peers})
        total_w = w_series.sum()
        if total_w <= 0:
            return {}
        w_norm = w_series / total_w

        spot_basket_level = 100.0  # Normalized reference spot baseline

        for t in tenors:
            if t not in fwd_df['tenor'].values:
                continue

            days = tenor_days.get(t, 90)
            t_slice = fwd_df[fwd_df['tenor'] == t].set_index('pair')

            log_fwd_ratios = []
            valid_weights = []

            for ccy in avail_peers:
                anchor_pair = f"{anchor}USD" if anchor in BASE_CCY else f"USD{anchor}"
                ccy_pair = f"{ccy}USD" if ccy in BASE_CCY else f"USD{ccy}"

                if anchor == 'CNY': anchor_pair = 'USDCNH'
                if ccy == 'CNY': ccy_pair = 'USDCNH'

                if ccy_pair not in t_slice.index:
                    continue

                fwd_ccy_outright = float(t_slice.loc[ccy_pair, 'outright'])
                spot_ccy_usd = float(spot_rates[ccy].dropna().iloc[-1])

                # Convert outright to USD per CCY
                fwd_ccy_usd = fwd_ccy_outright if ccy in BASE_CCY else (1.0 / fwd_ccy_outright)

                # For anchor
                if anchor == 'USD':
                    fwd_anchor_usd = 1.0
                elif anchor_pair in t_slice.index:
                    fwd_anc_out = float(t_slice.loc[anchor_pair, 'outright'])
                    fwd_anchor_usd = fwd_anc_out if anchor in BASE_CCY else (1.0 / fwd_anc_out)
                else:
                    fwd_anchor_usd = spot_anchor_usd

                ratio = (fwd_anchor_usd / fwd_ccy_usd) / (spot_anchor_usd / spot_ccy_usd)
                log_fwd_ratios.append(np.log(ratio) * w_norm[ccy])
                valid_weights.append(w_norm[ccy])

            if not log_fwd_ratios:
                continue

            sum_w = sum(valid_weights)
            weighted_log_drift = sum(log_fwd_ratios) / sum_w if sum_w > 0 else 0.0

            fwd_basket_level = spot_basket_level * np.exp(weighted_log_drift)
            fwd_pts = (fwd_basket_level - spot_basket_level) * 100.0  # pips / index points
            carry_pct_pa = ((fwd_basket_level / spot_basket_level) - 1.0) * (360.0 / days) * 100.0

            curve_data.append({
                'tenor': t,
                'days': days,
                'forward_level': round(fwd_basket_level, 4),
                'forward_points_pips': round(fwd_pts, 2),
                'implied_carry_pa': round(carry_pct_pa, 2),
            })

        return {
            'basket': basket_key,
            'spot_level': spot_basket_level,
            'curve': curve_data,
        }
