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
                series = series.where(series > 0, np.nan)
                valid = series.dropna()
                if len(valid) >= 5:
                    med = float(valid.median())
                    if med > 0:
                        # Mask corrupt scale-jump ticks (>40% log deviation from series median)
                        log_dev = np.abs(np.log(series / med))
                        series = series.where(log_dev <= 0.40, np.nan)
                if ccy in BASE_CCY:
                    usd_rates[ccy] = series  # Already USD per CCY (e.g. 1.08 EUR/USD)
                else:
                    usd_rates[ccy] = 1.0 / series  # Convert USD/CCY -> USD per CCY

        usd_rates['USD'] = 1.0
        return usd_rates.ffill().bfill().dropna(how='all')

    @classmethod
    def compute_basket_series(
        cls,
        usd_rates: pd.DataFrame,
        basket_key: str,
        custom_weights: Optional[Dict[str, float]] = None,
        base_date: Optional[str] = None,
        base_level: float = 100.0,
    ) -> pd.Series:
        """
        Compute geometric effective currency basket:
        Basket_A(t) = base_level * exp( sum( w_j * ln( (X_A/j(t)) / (X_A/j(t0)) ) ) )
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

        # Geometric weighted index normalized to base_level on base_date
        target_base = float(base_level) if base_level and float(base_level) > 0 else 100.0
        log_ratios = np.log(cross_rates.div(t0_rates))
        basket_index = target_base * np.exp((log_ratios * w_norm).sum(axis=1))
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
        fwd_df['fwd_points'] = pd.to_numeric(fwd_df['fwd_points'], errors='coerce')

        tenor_days = {'1W': 7, '1M': 30, '3M': 91, '6M': 182, '12M': 365}
        curve_data = []

        # Derive time-synchronized spot baseline directly from fx_forwards on that quote_date
        # (Spot = Outright - Forward Points) to avoid cross-date distortion with daily_prices
        fwd_df['implied_spot'] = fwd_df['outright'] - fwd_df['fwd_points']
        pair_spots = fwd_df.groupby('pair')['implied_spot'].mean().to_dict()

        # Map currency to USD per CCY spot rate on the forward quote date
        quote_spots: dict[str, float] = {'USD': 1.0}
        for p, s_val in pair_spots.items():
            if pd.isna(s_val) or s_val <= 0:
                continue
            if p.endswith('USD'):
                base = p[:-3]
                quote_spots[base] = float(s_val)
            elif p.startswith('USD'):
                quote = p[3:]
                quote_spots[quote] = 1.0 / float(s_val)
                if quote == 'CNH':
                    quote_spots['CNY'] = 1.0 / float(s_val)

        # Fallback to fetch_spot_rates only if a currency is missing from fx_forwards
        avail_peers = [c for c in weights if c in quote_spots and c != anchor]
        if not avail_peers:
            spot_rates = cls.fetch_spot_rates(lookback_days=10, extra_currencies=list(weights.keys()))
            if not spot_rates.empty:
                for c in weights:
                    if c not in quote_spots and c in spot_rates.columns:
                        quote_spots[c] = float(spot_rates[c].dropna().iloc[-1])
            avail_peers = [c for c in weights if c in quote_spots and c != anchor]

        if anchor not in quote_spots or not avail_peers:
            return {}

        spot_anchor_usd = quote_spots[anchor]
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
                if ccy == 'USD':
                    fwd_ccy_usd = 1.0
                    spot_ccy_usd = 1.0
                else:
                    ccy_pair = f"{ccy}USD" if ccy in BASE_CCY else f"USD{ccy}"
                    if ccy in ('CNY', 'CNH'):
                        ccy_pair = 'USDCNY' if 'USDCNY' in t_slice.index else 'USDCNH'

                    if ccy_pair not in t_slice.index:
                        continue

                    fwd_ccy_outright = float(t_slice.loc[ccy_pair, 'outright'])
                    spot_ccy_usd = quote_spots[ccy]
                    fwd_ccy_usd = fwd_ccy_outright if ccy in BASE_CCY else (1.0 / fwd_ccy_outright)

                # For anchor
                if anchor == 'USD':
                    fwd_anchor_usd = 1.0
                else:
                    anchor_pair = f"{anchor}USD" if anchor in BASE_CCY else f"USD{anchor}"
                    if anchor in ('CNY', 'CNH'):
                        anchor_pair = 'USDCNY' if 'USDCNY' in t_slice.index else 'USDCNH'

                    if anchor_pair in t_slice.index:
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

    @classmethod
    def compute_forward_basket_timeseries(
        cls,
        basket_key: str = 'THB',
        tenor: str = '6M',
        lookback_days: int = 180,
        custom_weights: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """
        Compute historical daily time series of a forward currency basket over a lookback window,
        along with spot basket comparison and range distribution statistics.
        """
        b_info = BASKET_DEFINITIONS.get(basket_key, BASKET_DEFINITIONS['THB'])
        weights = custom_weights or b_info['weights']
        anchor = b_info['anchor_ccy']

        comp = unified_dao._get_components()
        engine = comp.query._canonical_store.engine

        from sqlalchemy import text
        with engine.connect() as conn:
            max_d = conn.execute(text("SELECT MAX(quote_date) FROM fx_forwards")).scalar()
            if not max_d:
                return {}

            rows = conn.execute(text("""
                SELECT quote_date, pair, outright, fwd_points
                FROM fx_forwards
                WHERE tenor = :tenor AND quote_date >= DATE_SUB(:max_d, INTERVAL :days DAY)
                ORDER BY quote_date ASC
            """), {'tenor': tenor, 'max_d': max_d, 'days': int(lookback_days)}).fetchall()

        if not rows:
            return {}

        df = pd.DataFrame(rows, columns=['quote_date', 'pair', 'outright', 'fwd_points'])
        df['outright'] = pd.to_numeric(df['outright'], errors='coerce')
        df['fwd_points'] = pd.to_numeric(df['fwd_points'], errors='coerce')
        df['implied_spot'] = df['outright'] - df['fwd_points']

        piv_fwd = df.pivot(index='quote_date', columns='pair', values='outright')
        piv_spot = df.pivot(index='quote_date', columns='pair', values='implied_spot')

        avail_peers = [c for c in weights if c != anchor]
        w_series = pd.Series({c: float(weights[c]) for c in avail_peers})
        total_w = w_series.sum()
        if total_w <= 0:
            return {}
        w_norm = w_series / total_w

        # Build cross outrights: units of CCY per unit of Anchor
        fwd_cross_df = pd.DataFrame(index=piv_fwd.index)
        spot_cross_df = pd.DataFrame(index=piv_spot.index)

        anchor_fwd_pair = f"{anchor}USD" if anchor in BASE_CCY else f"USD{anchor}"
        if anchor in ('CNY', 'CNH'):
            anchor_fwd_pair = 'USDCNY' if 'USDCNY' in piv_fwd.columns else 'USDCNH'

        if anchor_fwd_pair not in piv_fwd.columns:
            return {}

        # Anchor forward in USD per anchor
        anc_fwd_usd = piv_fwd[anchor_fwd_pair] if anchor in BASE_CCY else (1.0 / piv_fwd[anchor_fwd_pair])
        anc_spot_usd = piv_spot[anchor_fwd_pair] if anchor in BASE_CCY else (1.0 / piv_spot[anchor_fwd_pair])

        valid_ccys = []
        for ccy in avail_peers:
            if ccy == 'USD':
                fwd_cross_df['USD'] = anc_fwd_usd
                spot_cross_df['USD'] = anc_spot_usd
                valid_ccys.append('USD')
                continue

            pair = f"{ccy}USD" if ccy in BASE_CCY else f"USD{ccy}"
            if ccy in ('CNY', 'CNH'):
                pair = 'USDCNY' if 'USDCNY' in piv_fwd.columns else 'USDCNH'

            if pair in piv_fwd.columns and pair in piv_spot.columns:
                ccy_fwd_usd = piv_fwd[pair] if ccy in BASE_CCY else (1.0 / piv_fwd[pair])
                ccy_spot_usd = piv_spot[pair] if ccy in BASE_CCY else (1.0 / piv_spot[pair])
                fwd_cross_df[ccy] = anc_fwd_usd / ccy_fwd_usd
                spot_cross_df[ccy] = anc_spot_usd / ccy_spot_usd
                valid_ccys.append(ccy)

        if not valid_ccys:
            return {}

        w_sub = w_norm[valid_ccys]
        w_sub = w_sub / w_sub.sum()

        # Anchor to 100 on the first date of the window
        base_fwd = fwd_cross_df.iloc[0]
        base_spot = spot_cross_df.iloc[0]

        log_fwd = np.log(fwd_cross_df.div(base_fwd))
        log_spot = np.log(spot_cross_df.div(base_spot))

        fwd_series = 100.0 * np.exp((log_fwd * w_sub).sum(axis=1))
        spot_series = 100.0 * np.exp((log_spot * w_sub).sum(axis=1))

        # Calculate range statistics
        cur_val = float(fwd_series.iloc[-1])
        min_val = float(fwd_series.min())
        max_val = float(fwd_series.max())
        med_val = float(fwd_series.median())
        mean_val = float(fwd_series.mean())
        std_val = float(fwd_series.std()) if len(fwd_series) > 1 else 1.0

        pctile = (fwd_series < cur_val).mean() * 100.0
        z_score = (cur_val - mean_val) / std_val if std_val > 0 else 0.0

        dates_str = [d.strftime('%Y-%m-%d') if hasattr(d, 'strftime') else str(d) for d in fwd_series.index]

        return {
            'basket_key': basket_key,
            'tenor': tenor,
            'dates': dates_str,
            'fwd_series': [round(x, 4) for x in fwd_series.values],
            'spot_series': [round(x, 4) for x in spot_series.values],
            'range_stats': {
                'current': round(cur_val, 2),
                'min': round(min_val, 2),
                'max': round(max_val, 2),
                'median': round(med_val, 2),
                'mean': round(mean_val, 2),
                'std': round(std_val, 2),
                'percentile': round(pctile, 1),
                'z_score': round(z_score, 2),
            },
            'weights': {c: round(float(w_sub[c]), 4) for c in valid_ccys}
        }

    @classmethod
    def generate_forward_basket_trade_idea(
        cls,
        basket_key: str = 'THB',
        tenor: str = '6M',
        lookback_days: int = 180,
        custom_weights: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """
        Synthesize actionable trade recommendation based on forward basket range percentiles,
        z-score deviation, and carry asymmetry.
        """
        ts_data = cls.compute_forward_basket_timeseries(
            basket_key=basket_key,
            tenor=tenor,
            lookback_days=lookback_days,
            custom_weights=custom_weights,
        )
        if not ts_data:
            return {}

        stats = ts_data['range_stats']
        cur = stats['current']
        med = stats['median']
        min_v = stats['min']
        max_v = stats['max']
        z = stats['z_score']
        pct = stats['percentile']

        # Determine directional bias based on range positioning
        if pct <= 25.0 or z <= -1.2:
            direction = "LONG"
            action = f"BUY {basket_key} {tenor} Forward Basket (Deep Value / Mean Reversion)"
            entry = cur
            target = round(med + 0.3 * (max_v - med), 2)
            stop = round(min_v - 0.4 * (cur - min_v if cur > min_v else 0.5), 2)
            reward = abs(target - entry)
            risk = max(abs(entry - stop), 0.2)
            rr_ratio = round(reward / risk, 1)
            bias_text = f"Forward basket is trading at the {pct:.0f}th percentile of its 180D range (Z-Score: {z:+.2f}σ), approaching major range support at {min_v:.2f}."
        elif pct >= 75.0 or z >= 1.2:
            direction = "SHORT"
            action = f"SELL {basket_key} {tenor} Forward Basket (Overbought Fade)"
            entry = cur
            target = round(med - 0.3 * (med - min_v), 2)
            stop = round(max_v + 0.4 * (max_v - cur if max_v > cur else 0.5), 2)
            reward = abs(entry - target)
            risk = max(abs(stop - entry), 0.2)
            rr_ratio = round(reward / risk, 1)
            bias_text = f"Forward basket is stretched to the {pct:.0f}th percentile of its 180D range (Z-Score: {z:+.2f}σ), approaching upper resistance at {max_v:.2f}."
        else:
            direction = "RANGE ACCUMULATE"
            action = f"ACCUMULATE {basket_key} {tenor} on Dips (Neutral Value)"
            entry = cur
            target = round(max_v * 0.98, 2)
            stop = round(min_v * 0.99, 2)
            rr_ratio = 2.5
            bias_text = f"Forward basket is range-bound at the {pct:.0f}th percentile (Z: {z:+.2f}σ), oscillating around the 180D median of {med:.2f}."

        # Constituent forward hedges
        anchor = BASKET_DEFINITIONS.get(basket_key, {}).get('anchor_ccy', basket_key)
        hedges = []
        for ccy, w in ts_data['weights'].items():
            weight_pct = round(w * 100.0, 1)
            if ccy == 'USD':
                cross_pair = f"{anchor}/USD"
                formula = f"{anchor}USD outright"
                anchor_leg = f"{anchor}USD" if anchor in BASE_CCY else f"USD/{anchor}"
                outright_leg = f"{anchor_leg} {tenor} Outright"
                fwd_action = f"Long {anchor} vs Short USD" if direction == "LONG" else f"Short {anchor} vs Long USD"
            else:
                cross_pair = f"{anchor}/{ccy}"
                anchor_leg = f"{anchor}USD" if anchor in BASE_CCY else f"USD/{anchor}"
                ccy_leg = f"{ccy}USD" if ccy in BASE_CCY else f"USD/{ccy}"
                outright_leg = f"{anchor_leg} & {ccy_leg} {tenor} Outrights"
                if ccy in BASE_CCY:
                    formula = f"{anchor}USD / {ccy}USD"
                else:
                    formula = f"{anchor}USD * USD{ccy}"
                fwd_action = f"Long {anchor} vs Short {ccy}" if direction == "LONG" else f"Short {anchor} vs Long {ccy}"

            hedges.append({
                'constituent': ccy,
                'cross_pair': cross_pair,
                'formula': formula,
                'weight_pct': weight_pct,
                'action': fwd_action,
                'outright_leg': outright_leg,
            })

        return {
            'basket_key': basket_key,
            'tenor': tenor,
            'direction': direction,
            'action': action,
            'entry': entry,
            'target': target,
            'stop': stop,
            'risk_reward': f"{rr_ratio} : 1",
            'potential_gain_pct': round(((target / entry) - 1.0) * 100.0 if direction == "LONG" else ((entry - target) / entry) * 100.0, 2),
            'potential_loss_pct': round(((entry - stop) / entry) * 100.0 if direction == "LONG" else ((stop - entry) / entry) * 100.0, 2),
            'rationale': bias_text,
            'hedges': hedges,
            'range_stats': stats,
        }
