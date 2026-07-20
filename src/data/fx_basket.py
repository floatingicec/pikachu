# -*- coding: utf-8 -*-
"""
fx_basket.py — Generic template for custom FX baskets and carry calculation.

Provides the FXBasket class to construct a customized currency basket
against a base currency, compute its index time series, and calculate
the aggregate implied carry.
"""
from __future__ import annotations

import pandas as pd
import numpy as np
import logging
from typing import Dict, List, Optional, Union

# Adjust to point to where load_fx_carry_duckdb and hub are defined
from src.data.s_data_load import load_fx_carry_duckdb
from src.data.s_data_hub import hub

logger = logging.getLogger('fx_basket')


class FXBasket:
    """
    A generic custom FX basket evaluator.
    
    Attributes:
    -----------
    name : str
        Name of the custom basket index.
    base_ccy : str
        The base currency for the basket (e.g., 'USD', 'CNY').
    weights : Union[Dict[str, float], pd.DataFrame]
        Static dictionary of weights or dynamic DataFrame of weights per foreign currency.
    """

    # Currencies conventionally quoted as CCY/USD (Base)
    _BASE_CURRENCIES = {"EUR", "GBP", "AUD", "NZD"}

    def __init__(self, name: str, weights: Union[Dict[str, float], pd.DataFrame], base_ccy: str = "USD"):
        self.name = name
        self.base_ccy = base_ccy.upper()
        
        if isinstance(weights, pd.DataFrame):
            self.weights = weights.rename(columns={str(c): str(c).upper() for c in weights.columns})
            self._is_dynamic = True
            self._currencies = list(self.weights.columns)
        else:
            self.weights = {k.upper(): float(v) for k, v in weights.items()}
            self._is_dynamic = False
            self._currencies = list(self.weights.keys())
        
    def _get_bloomberg_symbol(self, ccy: str) -> str:
        """Map currency against the base currency to its Bloomberg spot ticker."""
        # For simplicity, if base is USD, we follow market convention
        if self.base_ccy == "USD":
            if ccy in self._BASE_CURRENCIES:
                return f"{ccy}USD Curncy"
            else:
                return f"USD{ccy} Curncy"
        elif self.base_ccy == "CNY":
            # For CNY base, Bloomberg tickers are usually USDCNY, EURCNY, etc.
            # But the backend stores USDCNH instead of USDCNY.
            return f"{ccy}{self.base_ccy} Curncy"
        else:
            return f"{ccy}{self.base_ccy} Curncy"
            
    def _get_pair_name(self, ccy: str) -> str:
        """Map currency against the base currency to standard standard Pair name (e.g. EURUSD)."""
        if self.base_ccy == "USD":
            if ccy in self._BASE_CURRENCIES:
                return f"{ccy}USD"
            else:
                return f"USD{ccy}"
        return f"{ccy}{self.base_ccy}"

    def get_index(self, days: int = 365, force_refresh: bool = False) -> pd.Series:
        """
        Compute the historical index level of the basket.
        Uses the CFETS-style normalized weighted methodology.
        """
        symbols = [self._get_bloomberg_symbol(c) for c in self._currencies]
        
        # Fetch prices concurrently from the DataHub
        price_data = hub.get_bulk(symbols, days=days, field="OHLC", force_bbg=force_refresh)
        
        df_prices = pd.DataFrame()
        for ccy in self._currencies:
            sym = self._get_bloomberg_symbol(ccy)
            if sym in price_data and not price_data[sym].empty:
                df_prices[ccy] = price_data[sym]["close_price"]
                
        if df_prices.empty:
            logger.warning(f"Basket {self.name}: No price data retrieved.")
            return pd.Series(dtype=float)
            
        df_prices = df_prices.sort_index().ffill().dropna(how='all')
        
        # Normalize against base date (first available day)
        if df_prices.empty:
            return pd.Series(dtype=float)
            
        base_rates = df_prices.iloc[0]
        
        common = [c for c in df_prices.columns if c in self._currencies]
        df_valid = df_prices[common]
        
        if self._is_dynamic:
            w_valid = self.weights[common].reindex(df_valid.index).ffill().fillna(0.0)
        else:
            weights_series = pd.Series(self.weights)
            w_valid = pd.DataFrame([weights_series[common]] * len(df_valid), index=df_valid.index)
        
        # Determine quote direction adjustments for indexing
        contributions = pd.DataFrame(index=df_valid.index)
        for ccy in common:
            sym = self._get_bloomberg_symbol(ccy)
            if sym.startswith(self.base_ccy):
                contributions[ccy] = (base_rates[ccy] / df_valid[ccy]) * w_valid[ccy]
            else:
                contributions[ccy] = (df_valid[ccy] / base_rates[ccy]) * w_valid[ccy]
                
        index = 100.0 * contributions.sum(axis=1) / w_valid.sum(axis=1)
        index.name = self.name
        return index

    def get_carry(self, lookback_days: int = 365) -> pd.Series:
        """
        Compute the historical implied carry of the basket in basis points (BPS).
        """
        # Load carry data from DuckDB (fx_carry_analysis)
        carry_df = load_fx_carry_duckdb(lookback_days=lookback_days)
        if carry_df.empty:
            logger.warning("No carry data found.")
            return pd.Series(dtype=float, name=f"{self.name}_Carry_BPS")
            
        pivot_carry = carry_df.pivot(index='analysis_date', columns='pair', values='carry_bps')
        pivot_carry = pivot_carry.sort_index().ffill()
        
        basket_carry = pd.Series(0.0, index=pivot_carry.index, name=f"{self.name}_Carry_BPS")
        
        if self._is_dynamic:
            w_carry = self.weights.reindex(pivot_carry.index).ffill().fillna(0.0)
        else:
            w_carry = pd.DataFrame([self.weights] * len(pivot_carry), index=pivot_carry.index)
        
        for ccy in self._currencies:
            pair = self._get_pair_name(ccy)
            if pair in pivot_carry.columns:
                if pair.startswith(self.base_ccy):
                    basket_carry += (-w_carry[ccy]) * pivot_carry[pair]
                else:
                    basket_carry += w_carry[ccy] * pivot_carry[pair]
                    
        return basket_carry

    def get_pnl(self, days: int = 365) -> pd.DataFrame:
        """
        Calculates daily returns (Spot return + Carry return).
        """
        idx = self.get_index(days=days)
        carry = self.get_carry(lookback_days=days)
        
        if idx.empty:
            return pd.DataFrame()
            
        # Spot return
        spot_rtn = idx.pct_change().fillna(0)
        
        # Carry return (carry is in BPS annualized)
        # Convert annualized BPS to daily decimal return: carry_bps / 10000 / 252
        df = pd.DataFrame(index=idx.index)
        df['Spot_Index'] = idx
        df['Spot_Return'] = spot_rtn
        
        # Align carry with spot
        df = df.join(carry, how='left')
        df[f"{self.name}_Carry_BPS"] = df[f"{self.name}_Carry_BPS"].ffill().fillna(0)
        
        df['Carry_Return_Daily'] = df[f"{self.name}_Carry_BPS"] / 10000.0 / 252.0
        df['Total_Return'] = df['Spot_Return'] + df['Carry_Return_Daily']
        df['Cumulative_Total_Return'] = (1 + df['Total_Return']).cumprod()
        
        return df
