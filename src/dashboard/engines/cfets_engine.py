from __future__ import annotations

def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    if hasattr(res, 'require_usable'):
        try:
            return res.require_usable()
        except Exception:
            return pd.DataFrame()
    return pd.DataFrame()


import pandas as pd
from datetime import date, timedelta
from src.data import dao
from src.pricing.bfix_engine import BASKET_WEIGHTS

class CFETSEngine:
    LOOKBACK_DAYS: int = 365
    CURRENCIES: list[str] = list(BASKET_WEIGHTS.keys())
    BASE_CCY: set[str] = {'EUR', 'GBP', 'AUD', 'NZD'}

    @classmethod
    def _get_symbol_map(cls) -> dict[str, str]:
        symbol_map = {ccy: f'{ccy}USD Curncy' if ccy in cls.BASE_CCY else f'USD{ccy} Curncy' for ccy in cls.CURRENCIES}
        symbol_map['CNY'] = 'USDCNH Curncy'
        for _missing in ['AED', 'DKK', 'RUB']:
            if _missing in symbol_map:
                del symbol_map[_missing]
        return symbol_map

    @classmethod
    def fetch_raw_prices(cls) -> pd.DataFrame:
        """Fetch all FX spot rates from daily_prices for basket currencies + USDCNH."""
        symbols = list(cls._get_symbol_map().values())
        df = _safe_data(dao.market.history(symbols=tuple(symbols), start=date.today() - timedelta(days=cls.LOOKBACK_DAYS), end=date.today(), fields=('close_price',))).copy()
        df.index.name = 'trade_date'
        df = df.reset_index().melt(id_vars=['trade_date'], var_name='symbol', value_name='close_price')
        df['close_price'] = pd.to_numeric(df['close_price'], errors='coerce')
        return df
    @classmethod
    def pivot_and_convert(cls, df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Pivot raw data and convert all rates to CNY per foreign currency.

        Returns (rates_cny, pivot_original) where:
        - rates_cny:      dates x currencies, values in CNY per unit of foreign currency
        - pivot_original: dates x symbols, values in original quote terms
        """
        pivot = df.pivot_table(index='trade_date', columns='symbol', values='close_price', aggfunc='first')
        pivot = pivot.sort_index()
        if 'USDCNH Curncy' not in pivot.columns:
            return (pd.DataFrame(), pivot)
        usdcny = pivot['USDCNH Curncy']
        rates_cny = pd.DataFrame(index=pivot.index)
        symbol_map = cls._get_symbol_map()
        for ccy in symbol_map:
            symbol = symbol_map[ccy]
            if symbol not in pivot.columns:
                continue
            if ccy in cls.BASE_CCY:
                rates_cny[ccy] = pivot[symbol] * usdcny
            else:
                rates_cny[ccy] = usdcny / pivot[symbol]
        return (rates_cny, pivot)
    BASE_INDEX_2024: float = 99.54
    BASE_RATES_2024: dict[str, float] = {'EUR': 7.597662, 'JPY': 0.046679, 'GBP': 9.184116, 'AUD': 4.540693, 'NZD': 4.104821, 'SGD': 5.372996, 'CHF': 8.086731, 'CAD': 5.101432, 'KRW': 0.00497, 'ZAR': 0.389419, 'SAR': 1.953856, 'HUF': 0.018462, 'PLN': 1.776473, 'SEK': 0.662786, 'NOK': 0.644439, 'TRY': 0.207551, 'MXN': 0.352323, 'THB': 0.214553, 'MYR': 1.640781, 'CNY': 1.0}

    @classmethod
    def compute_cfets_index(cls, rates_cny: pd.DataFrame) -> pd.Series:
        """Compute implied CFETS index anchored to benchmark reference rates."""
        if rates_cny.empty:
            return pd.Series(dtype=float)
        rates_clean = rates_cny.ffill()
        import numpy as np
        weights = pd.Series(BASKET_WEIGHTS)
        common = [c for c in rates_clean.columns if c in weights.index]
        if not common:
            return pd.Series(dtype=float)
        weights = weights[common]
        weights = weights / weights.sum()
        ref_date = '2024-12-31'
        if ref_date in rates_clean.index:
            base_rates = rates_clean.loc[ref_date, common]
            base_level = cls.BASE_INDEX_2024
        else:
            base_rates = pd.Series({c: cls.BASE_RATES_2024.get(c, rates_clean[c].dropna().iloc[0]) for c in common})
            base_level = cls.BASE_INDEX_2024
        log_ratio = np.log(rates_clean[common].rdiv(base_rates))
        index = base_level * np.exp((log_ratio * weights).sum(axis=1))
        index.name = 'CFETS Index'
        return index
