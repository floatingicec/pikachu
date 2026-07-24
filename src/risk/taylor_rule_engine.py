"""
Taylor Rule engine for computing implied policy rates across various countries.

This module provides the TaylorRuleEngine class, which computes the implied
nominal policy rate for 19 different countries using the classic Taylor Rule
and its variants.
"""

from __future__ import annotations

import os
import logging
import datetime
import functools
from typing import Dict, Any, List, Optional
import pandas as pd
import numpy as np
import requests

logger = logging.getLogger(__name__)

TAYLOR_COUNTRY_CONFIG = {
    'US': {
        'name': 'United States', 'cb_name': 'Federal Reserve', 'currency': 'USD',
        'inflation_target': 2.0, 'neutral_real_rate': 0.5, 'region': 'G7',
        'fred_cpi_series': 'CPIAUCSL', 'fred_gdp_series': 'GDPC1', 'fred_policy_rate_series': 'DFF',
        'fallback_cpi': 3.0, 'fallback_gdp_growth': 2.0, 'fallback_policy_rate': 3.63, 'fallback_output_gap': -0.3
    },
    'CN': {
        'name': 'China', 'cb_name': 'PBOC', 'currency': 'CNY',
        'inflation_target': 3.0, 'neutral_real_rate': 1.0, 'region': 'Asia',
        'fred_cpi_series': 'CHNCPIALLMINMEI', 'fred_gdp_series': 'CHNGDPDEFAULTQ', 'fred_policy_rate_series': None,
        'fallback_cpi': 0.5, 'fallback_gdp_growth': 5.0, 'fallback_policy_rate': 3.10, 'fallback_output_gap': -1.5
    },
    'JP': {
        'name': 'Japan', 'cb_name': 'Bank of Japan', 'currency': 'JPY',
        'inflation_target': 2.0, 'neutral_real_rate': -0.5, 'region': 'G7',
        'fred_cpi_series': 'JPNCPIALLMINMEI', 'fred_gdp_series': 'JPNGDPDEFQISMEI', 'fred_policy_rate_series': 'INTDSRJPM193N',
        'fallback_cpi': 3.0, 'fallback_gdp_growth': 1.0, 'fallback_policy_rate': 0.50, 'fallback_output_gap': -1.0
    },
    'KR': {
        'name': 'South Korea', 'cb_name': 'Bank of Korea', 'currency': 'KRW',
        'inflation_target': 2.0, 'neutral_real_rate': 0.5, 'region': 'Asia',
        'fred_cpi_series': 'KORCPIALLMINMEI', 'fred_gdp_series': 'KORGDPEXPFRQMEI', 'fred_policy_rate_series': 'INTDSRKRM193N',
        'fallback_cpi': 2.5, 'fallback_gdp_growth': 2.0, 'fallback_policy_rate': 2.75, 'fallback_output_gap': -0.5
    },
    'SG': {
        'name': 'Singapore', 'cb_name': 'MAS', 'currency': 'SGD',
        'inflation_target': 2.0, 'neutral_real_rate': 1.0, 'region': 'Asia',
        'fred_cpi_series': 'SGPCPIYOY', 'fred_gdp_series': 'SGPGDPQOISMEI', 'fred_policy_rate_series': None,
        'fallback_cpi': 2.5, 'fallback_gdp_growth': 2.5, 'fallback_policy_rate': 3.50, 'fallback_output_gap': 0.0
    },
    'TH': {
        'name': 'Thailand', 'cb_name': 'Bank of Thailand', 'currency': 'THB',
        'inflation_target': 2.0, 'neutral_real_rate': 1.0, 'region': 'Asia',
        'fred_cpi_series': 'THACPIALLMINMEI', 'fred_gdp_series': 'THAGDPQOISMEI', 'fred_policy_rate_series': None,
        'fallback_cpi': 1.5, 'fallback_gdp_growth': 2.5, 'fallback_policy_rate': 2.25, 'fallback_output_gap': -0.5
    },
    'AU': {
        'name': 'Australia', 'cb_name': 'RBA', 'currency': 'AUD',
        'inflation_target': 2.5, 'neutral_real_rate': 0.5, 'region': 'Asia',
        'fred_cpi_series': 'AUSCPIALLMINMEI', 'fred_gdp_series': 'AUSGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01AUM156N',
        'fallback_cpi': 3.5, 'fallback_gdp_growth': 1.5, 'fallback_policy_rate': 4.10, 'fallback_output_gap': -0.3
    },
    'NZ': {
        'name': 'New Zealand', 'cb_name': 'RBNZ', 'currency': 'NZD',
        'inflation_target': 2.0, 'neutral_real_rate': 0.5, 'region': 'Asia',
        'fred_cpi_series': 'NZLCPIALLQINMEI', 'fred_gdp_series': 'NZLGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01NZM156N',
        'fallback_cpi': 3.0, 'fallback_gdp_growth': 1.0, 'fallback_policy_rate': 4.75, 'fallback_output_gap': -0.5
    },
    'IN': {
        'name': 'India', 'cb_name': 'RBI', 'currency': 'INR',
        'inflation_target': 4.0, 'neutral_real_rate': 1.0, 'region': 'Asia',
        'fred_cpi_series': 'INDCPIALLMINMEI', 'fred_gdp_series': None, 'fred_policy_rate_series': 'INTDSRINM193N',
        'fallback_cpi': 5.0, 'fallback_gdp_growth': 6.5, 'fallback_policy_rate': 6.00, 'fallback_output_gap': 0.5
    },
    'ID': {
        'name': 'Indonesia', 'cb_name': 'Bank Indonesia', 'currency': 'IDR',
        'inflation_target': 3.0, 'neutral_real_rate': 1.5, 'region': 'Asia',
        'fred_cpi_series': 'IDNCPIALLMINMEI', 'fred_gdp_series': None, 'fred_policy_rate_series': 'INTDSRIDM193N',
        'fallback_cpi': 3.0, 'fallback_gdp_growth': 5.0, 'fallback_policy_rate': 5.50, 'fallback_output_gap': 0.0
    },
    'MY': {
        'name': 'Malaysia', 'cb_name': 'Bank Negara Malaysia', 'currency': 'MYR',
        'inflation_target': 2.0, 'neutral_real_rate': 1.0, 'region': 'Asia',
        'fred_cpi_series': 'MYSNTL01IXOBM119N', 'fred_gdp_series': None, 'fred_policy_rate_series': 'INTDSRMYM193N',
        'fallback_cpi': 2.0, 'fallback_gdp_growth': 4.0, 'fallback_policy_rate': 3.00, 'fallback_output_gap': 0.0
    },
    'PH': {
        'name': 'Philippines', 'cb_name': 'BSP', 'currency': 'PHP',
        'inflation_target': 3.0, 'neutral_real_rate': 1.5, 'region': 'Asia',
        'fred_cpi_series': 'PHLCPIALLMINMEI', 'fred_gdp_series': None, 'fred_policy_rate_series': 'INTDSRPHM193N',
        'fallback_cpi': 4.0, 'fallback_gdp_growth': 5.5, 'fallback_policy_rate': 6.25, 'fallback_output_gap': 0.0
    },
    'VN': {
        'name': 'Vietnam', 'cb_name': 'SBV', 'currency': 'VND',
        'inflation_target': 4.0, 'neutral_real_rate': 2.0, 'region': 'Asia',
        'fred_cpi_series': None, 'fred_gdp_series': None, 'fred_policy_rate_series': None,
        'fallback_cpi': 3.5, 'fallback_gdp_growth': 6.0, 'fallback_policy_rate': 4.50, 'fallback_output_gap': 0.0
    },
    'TW': {
        'name': 'Taiwan', 'cb_name': 'CBC', 'currency': 'TWD',
        'inflation_target': 2.0, 'neutral_real_rate': 1.0, 'region': 'Asia',
        'fred_cpi_series': None, 'fred_gdp_series': None, 'fred_policy_rate_series': None,
        'fallback_cpi': 2.0, 'fallback_gdp_growth': 3.0, 'fallback_policy_rate': 1.875, 'fallback_output_gap': 0.0
    },
    'GB': {
        'name': 'United Kingdom', 'cb_name': 'Bank of England', 'currency': 'GBP',
        'inflation_target': 2.0, 'neutral_real_rate': 0.5, 'region': 'G7',
        'fred_cpi_series': 'GBRCPIALLMINMEI', 'fred_gdp_series': 'UKNGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01GBM156N',
        'fallback_cpi': 3.0, 'fallback_gdp_growth': 0.8, 'fallback_policy_rate': 4.50, 'fallback_output_gap': -0.5
    },
    'DE': {
        'name': 'Germany', 'cb_name': 'Bundesbank / ECB', 'currency': 'EUR',
        'inflation_target': 2.0, 'neutral_real_rate': -0.5, 'region': 'G7',
        'fred_cpi_series': 'DEUCPIALLMINMEI', 'fred_gdp_series': 'DEUGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01DEM156N',
        'fallback_cpi': 2.5, 'fallback_gdp_growth': -0.2, 'fallback_policy_rate': 3.50, 'fallback_output_gap': -1.5
    },
    'FR': {
        'name': 'France', 'cb_name': 'Banque de France / ECB', 'currency': 'EUR',
        'inflation_target': 2.0, 'neutral_real_rate': -0.5, 'region': 'G7',
        'fred_cpi_series': 'FRACPIALLMINMEI', 'fred_gdp_series': 'FRAGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01FRM156N',
        'fallback_cpi': 2.6, 'fallback_gdp_growth': 0.5, 'fallback_policy_rate': 3.50, 'fallback_output_gap': -0.8
    },
    'IT': {
        'name': 'Italy', 'cb_name': 'Banca d\'Italia / ECB', 'currency': 'EUR',
        'inflation_target': 2.0, 'neutral_real_rate': -0.5, 'region': 'G7',
        'fred_cpi_series': 'ITACPIALLMINMEI', 'fred_gdp_series': 'ITAGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01ITM156N',
        'fallback_cpi': 2.0, 'fallback_gdp_growth': 0.3, 'fallback_policy_rate': 3.50, 'fallback_output_gap': -1.0
    },
    'CA': {
        'name': 'Canada', 'cb_name': 'Bank of Canada', 'currency': 'CAD',
        'inflation_target': 2.0, 'neutral_real_rate': 0.5, 'region': 'G7',
        'fred_cpi_series': 'CANCPIALLMINMEI', 'fred_gdp_series': 'CANGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01CAM156N',
        'fallback_cpi': 2.8, 'fallback_gdp_growth': 1.2, 'fallback_policy_rate': 4.00, 'fallback_output_gap': -0.5
    },
}

class TaylorRuleEngine:
    """
    Taylor Rule engine for computing implied policy rates.

    Variants:
    - classic (1993): alpha = 0.5, beta = 0.5
    - modified: alpha = 0.5, beta = 1.0 (more weight on output gap)
    - balanced: alpha = 1.0, beta = 1.0
    """

    VARIANTS = {
        'classic': {'alpha': 0.5, 'beta': 0.5},
        'modified': {'alpha': 0.5, 'beta': 1.0},
        'balanced': {'alpha': 1.0, 'beta': 1.0},
    }

    STANCE_LABELS = [
        (2.0, 'Significantly Loose', '#ff1744'),
        (0.5, 'Moderately Loose', '#ffa000'),
        (-0.5, 'Near Neutral', '#00c853'),
        (-2.0, 'Moderately Tight', '#2979ff'),
        (float('-inf'), 'Significantly Tight', '#7c4dff'),
    ]

    def __init__(self, fred_api_key: str = '', allow_negative: bool = True) -> None:
        """Initialize the Taylor Rule engine.

        Args:
            fred_api_key: FRED API key. Falls back to FRED_API_KEY env var.
            allow_negative: If False, floor Taylor rate at 0% (classic ZLB).
        """
        self.fred_api_key = fred_api_key or os.getenv('FRED_API_KEY', '')
        self.allow_negative = allow_negative
        self._fred_cache: Dict[str, pd.Series] = {}

    # ── Data fetching ───────────────────────────────────────────────

    def _fetch_latest_fred(self, series_id: Optional[str]) -> Optional[float]:
        """Fetch the most recent observation from FRED for a single series."""
        if not self.fred_api_key or not series_id:
            return None

        # In-memory cache to avoid repeat HTTP calls within one session
        cache_key = f"latest_{series_id}"
        if cache_key in self._fred_cache:
            cached = self._fred_cache[cache_key]
            return float(cached.iloc[-1]) if not cached.empty else None

        series = self._fetch_fred_series(series_id)
        self._fred_cache[cache_key] = series
        if series.empty:
            return None
        return float(series.iloc[-1])

    def _fetch_country_data(self, country_code: str) -> Dict[str, Any]:
        """Fetch macroeconomic data for a country.

        Tries FRED first (if API key is set and series exist), then
        falls back to hardcoded values from TAYLOR_COUNTRY_CONFIG.
        """
        config = TAYLOR_COUNTRY_CONFIG.get(country_code)
        if not config:
            raise ValueError(f"Unknown country code: {country_code}")

        data_source = 'fallback'
        inflation = config['fallback_cpi']
        output_gap = config['fallback_output_gap']
        actual_rate = config['fallback_policy_rate']

        if self.fred_api_key:
            live_cpi = self._fetch_latest_fred(config['fred_cpi_series'])
            live_rate = self._fetch_latest_fred(config['fred_policy_rate_series'])

            if live_cpi is not None:
                # If CPI series is an index (mean > 50), compute YoY %
                if live_cpi > 50:
                    cpi_series = self._fred_cache.get(f"latest_{config['fred_cpi_series']}", pd.Series(dtype=float))
                    if len(cpi_series) >= 13:
                        live_cpi = (cpi_series.iloc[-1] / cpi_series.iloc[-13] - 1) * 100
                    else:
                        live_cpi = None

            if live_cpi is not None:
                inflation = live_cpi
                data_source = 'fred'
            if live_rate is not None:
                actual_rate = live_rate

        return {
            'inflation': inflation,
            'output_gap': output_gap,
            'actual_rate': actual_rate,
            'data_source': data_source,
        }

    # ── Core computation ────────────────────────────────────────────

    @staticmethod
    def classify_stance(gap: float) -> tuple:
        """Classify the policy stance based on Taylor gap.

        Returns (label, color) tuple.
        """
        for threshold, label, color in TaylorRuleEngine.STANCE_LABELS:
            if gap >= threshold:
                return label, color
        return 'Unknown', '#78909c'

    def compute_taylor_rate(self, country_code: str, variant: str = 'classic') -> Dict[str, Any]:
        """
        Compute Taylor Rule implied rate for a single country.

        Returns dict with: country, cb_name, taylor_rate, actual_rate, gap,
        inflation, inflation_target, output_gap, neutral_rate, variant,
        stance, stance_color, data_source
        """
        if variant not in self.VARIANTS:
            raise ValueError(f"Unknown variant: {variant}")

        config = TAYLOR_COUNTRY_CONFIG.get(country_code)
        if not config:
            raise ValueError(f"Unknown country code: {country_code}")

        data = self._fetch_country_data(country_code)
        alpha = self.VARIANTS[variant]['alpha']
        beta = self.VARIANTS[variant]['beta']

        pi = data['inflation']
        pi_star = config['inflation_target']
        r_star = config['neutral_real_rate']
        y = data['output_gap']

        # Taylor rule formula: i = r* + pi + alpha * (pi - pi_star) + beta * y
        implied_rate = r_star + pi + alpha * (pi - pi_star) + beta * y

        if not self.allow_negative:
            implied_rate = max(0.0, implied_rate)

        actual_rate = data['actual_rate']
        gap = round(implied_rate - actual_rate, 2)
        stance, stance_color = self.classify_stance(gap)

        return {
            'country': country_code,
            'name': config['name'],
            'cb_name': config['cb_name'],
            'currency': config['currency'],
            'taylor_rate': round(implied_rate, 2),
            'actual_rate': round(actual_rate, 2),
            'gap': gap,
            'inflation': round(pi, 2),
            'inflation_target': pi_star,
            'output_gap': y,
            'neutral_rate': r_star,
            'variant': variant,
            'stance': stance,
            'stance_color': stance_color,
            'data_source': data.get('data_source', 'fallback'),
        }

    def compute_all_countries(self, variant: str = 'classic', region: Optional[str] = None) -> pd.DataFrame:
        """
        Compute Taylor Rule for all countries. Returns DataFrame.
        If region='Asia' or 'G7', filter accordingly.
        """
        results = []
        for code, config in TAYLOR_COUNTRY_CONFIG.items():
            if region and config['region'] != region:
                continue
            try:
                res = self.compute_taylor_rate(code, variant)
                results.append(res)
            except Exception as e:
                logger.warning(f"Skipping {code} in Taylor computation: {e}")

        return pd.DataFrame(results)

    def compare_variants(self, country_code: str) -> pd.DataFrame:
        """Compare all Taylor Rule variants for a single country.

        Returns DataFrame with columns: variant, label, taylor_rate,
        actual_rate, gap, stance.
        """
        variant_labels = {
            'classic': 'Classic (1993)',
            'modified': 'Modified (dovish)',
            'balanced': 'Balanced Approach',
        }
        rows = []
        for v_key, v_label in variant_labels.items():
            res = self.compute_taylor_rate(country_code, v_key)
            rows.append({
                'variant': v_key,
                'label': v_label,
                'taylor_rate': res['taylor_rate'],
                'actual_rate': res['actual_rate'],
                'gap': res['gap'],
                'stance': res['stance'],
            })
        return pd.DataFrame(rows)

    def _fetch_fred_series(self, series_id: str) -> pd.Series:
        """Helper to fetch a single series from FRED API (with session cache)."""
        if not self.fred_api_key or not series_id:
            return pd.Series(dtype=float)

        # Check in-memory cache first
        if series_id in self._fred_cache:
            return self._fred_cache[series_id]

        url = "https://api.stlouisfed.org/fred/series/observations"
        params = {
            'series_id': series_id,
            'api_key': self.fred_api_key,
            'file_type': 'json',
            'observation_start': (datetime.date.today() - datetime.timedelta(days=365*10)).strftime('%Y-%m-%d')
        }
        try:
            resp = requests.get(url, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            if 'observations' not in data:
                result = pd.Series(dtype=float)
                self._fred_cache[series_id] = result
                return result

            obs = data['observations']
            df = pd.DataFrame(obs)
            df['date'] = pd.to_datetime(df['date'])
            # Exclude '.' values
            df = df[df['value'] != '.']
            df['value'] = df['value'].astype(float)
            result = df.set_index('date')['value']
            self._fred_cache[series_id] = result
            return result
        except Exception as e:
            logger.warning(f"Error fetching FRED series {series_id}: {e}")
            return pd.Series(dtype=float)

    def get_historical_taylor(self, country_code: str, years: int = 5, variant: str = 'classic') -> pd.DataFrame:
        """
        Return monthly time series of Taylor rate vs actual rate.
        Only works for countries with FRED data.
        Returns DataFrame with columns: date, taylor_rate, actual_rate, gap
        """
        config = TAYLOR_COUNTRY_CONFIG.get(country_code)
        if not config:
            raise ValueError(f"Unknown country code: {country_code}")

        cpi_series = config['fred_cpi_series']
        gdp_series = config['fred_gdp_series']
        policy_series = config['fred_policy_rate_series']
        
        if not (cpi_series and gdp_series and policy_series) or not self.fred_api_key:
            return pd.DataFrame()

        cpi_data = self._fetch_fred_series(cpi_series)
        gdp_data = self._fetch_fred_series(gdp_series)
        policy_data = self._fetch_fred_series(policy_series)
        
        if cpi_data.empty or gdp_data.empty or policy_data.empty:
            return pd.DataFrame()

        # Resample to monthly and forward fill
        df = pd.DataFrame({'cpi': cpi_data, 'gdp': gdp_data, 'actual_rate': policy_data})
        df = df.resample('ME').ffill().dropna()
        
        # Approximate YoY CPI if the series is an index
        if df['cpi'].mean() > 50: 
            df['inflation'] = df['cpi'].pct_change(12) * 100
        else:
            df['inflation'] = df['cpi']
            
        # Approximate GDP YoY growth and output gap (assuming 2% potential growth)
        if df['gdp'].mean() > 50:
            df['gdp_growth'] = df['gdp'].pct_change(12) * 100
        else:
            df['gdp_growth'] = df['gdp']
            
        potential_growth = 2.0 if config['region'] == 'G7' else 4.0
        df['output_gap'] = df['gdp_growth'] - potential_growth
        
        df = df.dropna()
        
        alpha = self.VARIANTS[variant]['alpha']
        beta = self.VARIANTS[variant]['beta']
        pi_star = config['inflation_target']
        r_star = config['neutral_real_rate']
        
        df['taylor_rate'] = r_star + df['inflation'] + alpha * (df['inflation'] - pi_star) + beta * df['output_gap']
        if not self.allow_negative:
            df['taylor_rate'] = df['taylor_rate'].clip(lower=0.0)
        df['gap'] = df['taylor_rate'] - df['actual_rate']
        
        cutoff_date = pd.Timestamp.today() - pd.DateOffset(years=years)
        df = df[df.index >= cutoff_date]
        
        return df[['taylor_rate', 'actual_rate', 'gap']].reset_index()

    def sensitivity_analysis(self, country_code: str, variant: str = 'classic') -> pd.DataFrame:
        """
        Compute sensitivity of Taylor rate to parameter changes.
        Varies r* by ±50bps and π* by ±100bps.
        Returns DataFrame with: parameter, change, taylor_rate, gap
        """
        base_res = self.compute_taylor_rate(country_code, variant)
        config = TAYLOR_COUNTRY_CONFIG[country_code]
        data = self._fetch_country_data(country_code)
        
        alpha = self.VARIANTS[variant]['alpha']
        beta = self.VARIANTS[variant]['beta']
        pi = data['inflation']
        y = data['output_gap']
        actual_rate = data['actual_rate']
        
        scenarios = [
            ('neutral_real_rate', -0.5),
            ('neutral_real_rate', +0.5),
            ('inflation_target', -1.0),
            ('inflation_target', +1.0)
        ]
        
        results = []
        for param, change in scenarios:
            r_star = config['neutral_real_rate']
            pi_star = config['inflation_target']
            
            if param == 'neutral_real_rate':
                r_star += change
            elif param == 'inflation_target':
                pi_star += change
                
            implied_rate = r_star + pi + alpha * (pi - pi_star) + beta * y
            implied_rate = max(0.0, implied_rate)
            
            results.append({
                'parameter': param,
                'change': change,
                'taylor_rate': round(implied_rate, 2),
                'gap': round(implied_rate - actual_rate, 2)
            })
            
        return pd.DataFrame(results)
