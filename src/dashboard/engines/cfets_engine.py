from __future__ import annotations

import pandas as pd
from sqlalchemy import create_engine, text

from src.core.cfg_base import sql_string
from src.pricing.bfix_engine import BASKET_WEIGHTS

class CFETSEngine:
    LOOKBACK_DAYS: int = 365
    CURRENCIES: list[str] = list(BASKET_WEIGHTS.keys())
    BASE_CCY: set[str] = {"EUR", "GBP", "AUD", "NZD"}

    @classmethod
    def _get_symbol_map(cls) -> dict[str, str]:
        symbol_map = {
            ccy: f"{ccy}USD Curncy" if ccy in cls.BASE_CCY else f"USD{ccy} Curncy"
            for ccy in cls.CURRENCIES
        }
        # Override: DB uses USDCNH (offshore), not USDCNY (onshore)
        symbol_map["CNY"] = "USDCNH Curncy"
        # Remove currencies not available in daily_prices
        for _missing in ["AED", "DKK", "RUB"]:
            if _missing in symbol_map:
                del symbol_map[_missing]
        return symbol_map

    @classmethod
    def fetch_raw_prices(cls) -> pd.DataFrame:
        """Fetch all FX spot rates from daily_prices for basket currencies + USDCNH."""
        engine = create_engine(f"{sql_string}pikachu_v2")
        symbols = list(cls._get_symbol_map().values())
        start_date = (pd.Timestamp.today() - pd.DateOffset(days=cls.LOOKBACK_DAYS)).strftime("%Y-%m-%d")

        query = text("""
            SELECT symbol, trade_date, close_price
            FROM daily_prices
            WHERE symbol IN :symbols
              AND field = 'OHLC'
              AND trade_date >= :start_date
        """)

        with engine.connect() as conn:
            df = pd.read_sql(query, conn, params={
                "symbols": tuple(symbols),
                "start_date": start_date,
            })

        if not df.empty:
            df["trade_date"] = pd.to_datetime(df["trade_date"])
            # Convert decimal to float (DB returns decimal.Decimal)
            if "close_price" in df.columns:
                df["close_price"] = pd.to_numeric(df["close_price"], errors="coerce")

        return df

    @classmethod
    def pivot_and_convert(cls, df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Pivot raw data and convert all rates to CNY per foreign currency.

        Returns (rates_cny, pivot_original) where:
        - rates_cny:      dates x currencies, values in CNY per unit of foreign currency
        - pivot_original: dates x symbols, values in original quote terms
        """
        pivot = df.pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="first",
        )
        pivot = pivot.sort_index()

        if "USDCNH Curncy" not in pivot.columns:
            return pd.DataFrame(), pivot

        usdcny = pivot["USDCNH Curncy"]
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

        return rates_cny, pivot

    @classmethod
    def compute_cfets_index(cls, rates_cny: pd.DataFrame) -> pd.Series:
        """Compute implied CFETS index from CNY-denominated rates.

        CFETS = 100 / sum(weight_c * rate_c_today / rate_c_base) * sum(weights)
        """
        weights = pd.Series(BASKET_WEIGHTS)
        # Only use currencies actually present in rates_cny
        common = [c for c in rates_cny.columns if c in weights.index]
        if not common:
            return pd.Series(dtype=float)
        weights = weights[common]
        valid = rates_cny[common].dropna(how="any")
        if valid.empty:
            return pd.Series(dtype=float)

        base = valid.iloc[0]
        contributions = valid.div(base) * weights
        index = 100.0 / contributions.sum(axis=1) * weights.sum()
        index.name = "CFETS Index"
        return index
