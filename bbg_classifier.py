# -*- coding: utf-8 -*-
"""
Bloomberg Ticker Classifier

Easiest approach: Use lookup tables + pattern matching
"""

from enum import Enum
from typing import Dict, List, Optional, Tuple
import re


class BBGCategory(Enum):
    """Bloomberg security categories"""
    FX = "FX"           # Curncy
    EQUITY = "Equity"   # Equity, Index
    FIXED_INCOME = "FI" # Govt, Corp, Mtge, Muni, Pfd
    COMMODITY = "CM"    # Comdty
    MULTI = "Multi"     # Unknown/Multiple


# Bloomberg suffix patterns (the part after the ticker)
BBG_SUFFIX_PATTERNS = {
    BBGCategory.FX: [
        'Curncy',     # FX rates
        'CRNCY',      # Currency (alt spelling)
    ],
    BBGCategory.EQUITY: [
        'Equity',     # Stocks
        'Index',      # Indices
        'Index LP',   # Index futures
        'IM',         # Index momentum
    ],
    BBGCategory.FIXED_INCOME: [
        'Govt',       # Government bonds
        'Corp',       # Corporate bonds
        'Mtge',       # Mortgage bonds
        'M-Mkt',      # Money Market
        'Muni',       # Municipal bonds
        'Pfd',        # Preferred shares
    ],
    BBGCategory.COMMODITY: [
        'Comdty',     # Commodities
    ],
}


class BloombergTickerClassifier:
    """
    Simple Bloomberg ticker classifier
    
    Uses:
    1. Direct lookup from known tickers
    2. Suffix pattern matching
    3. Currency code detection
    """
    
    def __init__(self):
        # Known ticker mappings (can be loaded from external source)
        self._ticker_cache: Dict[str, BBGCategory] = {}
        
        # Common FX currency codes
        self._fx_currencies = {
            'USD', 'EUR', 'GBP', 'JPY', 'CHF', 'AUD', 'NZD', 'CAD',
            'CNH', 'CNY', 'HKD', 'SGD', 'KRW', 'THB', 'MYR', 'IDR',
            'PHP', 'VND', 'TWD', 'INR', 'RUB', 'ZAR', 'BRL', 'MXN',
            'SEK', 'NOK', 'DKK', 'PLN', 'TRY', 'ILS', 'BHD', 'AED',
            'SAR', 'EGP', 'PKR', 'BDT', 'LKR', 'MMK', 'KZT', 'GEL',
        }
        
    def classify(self, ticker: str) -> Tuple[BBGCategory, str]:
        """
        Classify a Bloomberg ticker
        
        Args:
            ticker: Bloomberg ticker (e.g., "EURUSD Curncy", "AAPL US Equity")
            
        Returns:
            Tuple of (category, description)
        """
        # Clean the ticker
        ticker_clean = ticker.strip()
        
        # Check cache
        if ticker_clean in self._ticker_cache:
            return self._ticker_cache[ticker_clean], "cached"
            
        # Try suffix pattern matching
        category = self._match_by_suffix(ticker_clean)
        if category:
            self._ticker_cache[ticker_clean] = category
            return category, "suffix_match"
            
        # Try currency pair detection
        category = self._detect_currency_pair(ticker_clean)
        if category:
            self._ticker_cache[ticker_clean] = category
            return category, "currency_pair"
            
        # Try extracting base ticker
        category = self._match_base_ticker(ticker_clean)
        if category:
            self._ticker_cache[ticker_clean] = category
            return category, "base_ticker"
            
        # Default to Unknown
        self._ticker_cache[ticker_clean] = BBGCategory.MULTI
        return BBGCategory.MULTI, "unknown"
        
    def _match_by_suffix(self, ticker: str) -> Optional[BBGCategory]:
        """Match by Bloomberg suffix"""
        for category, suffixes in BBG_SUFFIX_PATTERNS.items():
            for suffix in suffixes:
                if ticker.endswith(' ' + suffix) or ticker.endswith(suffix):
                    return category
        return None
        
    def _detect_currency_pair(self, ticker: str) -> Optional[BBGCategory]:
        """Detect FX currency pairs"""
        # Extract the base ticker (before the space)
        parts = ticker.split()
        if len(parts) >= 1:
            base = parts[0]
            
            # Check if it's a 6-character currency pair (e.g., EURUSD)
            if len(base) == 6:
                c1, c2 = base[:3], base[3:]
                if c1 in self._fx_currencies and c2 in self._fx_currencies:
                    return BBGCategory.FX
                    
            # Check for common currency codes in ticker
            for curr in self._fx_currencies:
                if curr in base and len(base) <= 6:
                    return BBGCategory.FX
                    
        return None
        
    def _match_base_ticker(self, ticker: str) -> Optional[BBGCategory]:
        """Match by known base tickers"""
        # Extract base (first part before space)
        base = ticker.split()[0] if ' ' in ticker else ticker
        
        # Common FX tickers
        fx_tickers = {'DXY', 'EURUSD', 'GBPUSD', 'USDJPY', 'AUDUSD', 'USDCNH',
                     'USDKRW', 'USDSGD', 'USDTHB', 'XAU', 'XAG', 'BBDXY'}
        
        # Common indices
        equity_tickers = {'SPX', 'NDX', 'DJI', 'HSI', 'N225', 'FTSE', 'DAX',
                        'CAC', 'SX5E', 'KOSPI', 'TWII', 'SSEC'}
        
        if base.upper() in fx_tickers:
            return BBGCategory.FX
        if base.upper() in equity_tickers:
            return BBGCategory.EQUITY
            
        return None
        
    def get_category_name(self, ticker: str) -> str:
        """Get category name as string"""
        category, _ = self.classify(ticker)
        return category.value
        
    def is_fx(self, ticker: str) -> bool:
        """Check if ticker is FX"""
        return self.get_category_name(ticker) == "FX"
        
    def is_equity(self, ticker: str) -> bool:
        """Check if ticker is Equity"""
        return self.get_category_name(ticker) == "Equity"
        
    def is_fixed_income(self, ticker: str) -> bool:
        """Check if ticker is Fixed Income"""
        return self.get_category_name(ticker) == "FI"
        
    def is_commodity(self, ticker: str) -> bool:
        """Check if ticker is Commodity"""
        return self.get_category_name(ticker) == "CM"
        
    def batch_classify(self, tickers: List[str]) -> Dict[str, str]:
        """Classify multiple tickers"""
        return {t: self.get_category_name(t) for t in tickers}


# Convenience function
_classifier = BloombergTickerClassifier()


def classify_bbg_ticker(ticker: str) -> str:
    """Classify a Bloomberg ticker (convenience function)"""
    return _classifier.get_category_name(ticker)


def is_bbg_fx(ticker: str) -> bool:
    """Check if Bloomberg ticker is FX"""
    return _classifier.is_fx(ticker)


def is_bbg_equity(ticker: str) -> bool:
    """Check if Bloomberg ticker is Equity"""
    return _classifier.is_equity(ticker)


# Example usage
if __name__ == "__main__":
    test_tickers = [
        "EURUSD Curncy",      # FX
        "AAPL US Equity",     # Equity
        "SPX Index",          # Equity/Index
        "USGG10YR Govt",      # Fixed Income
        "GC1 Comdty",         # Commodity
        "XAU Curncy",         # FX (Gold)
        "DXY Curncy",         # FX (Dollar Index)
        "TY1 Comdty",         # Fixed Income (Treasury Future)
        "KOSPI Index",        # Equity
        "KRW Curncy",         # FX
    ]
    
    print("Bloomberg Ticker Classifier")
    print("="*50)
    
    for t in test_tickers:
        cat, method = _classifier.classify(t)
        print(f"{t:20} -> {cat.value:10} ({method})")
