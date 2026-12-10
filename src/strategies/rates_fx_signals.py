import pandas as pd
import numpy as np
import datetime as dt
from typing import Dict, List, Optional, Tuple
import logging

from src.data.access.types import DataStatus


logger = logging.getLogger(__name__)

# Base universes based on the image provided
ASIAN_CCYS = ["HKD", "SGD", "KRW", "THB", "MYR", "TWD", "INR", "PHP", "IDR", "CNH"]

# Currencies quoted as CCY/USD (base = local currency). All ASIAN_CCYS above are USD/CCY.
CCY_USD_QUOTED = {"EUR", "GBP", "AUD", "NZD"}

# Map currency to spot FX ticker in daily_prices
SPOT_TICKERS = {
    "HKD": "HKD Curncy",
    "SGD": "SGD Curncy",
    "KRW": "KRW Curncy",
    "THB": "THB Curncy",
    "MYR": "MYR Curncy",
    "TWD": "TWD Curncy",
    "INR": "INR Curncy",
    "PHP": "PHP Curncy",
    "IDR": "IDR Curncy",
    "CNH": "CNH Curncy",
}

# Map currency to swap / yield ticker in daily_prices
YIELD_TICKERS = {
    "HKD": "HDSW5 Curncy",
    "SGD": "SDSOA5 Curncy",
    "KRW": "KWSW5 Curncy",
    "THB": "THBOS5 Curncy",
    "MYR": "MYSW5 Curncy",
    "TWD": "NTSW5 Curncy",
    "INR": "INSO5 Curncy",
    "PHP": "PSSW5 Curncy",
    "IDR": "IESW5 Curncy",
    "CNH": "CCSWNI5 Curncy",
}

# Map currency to macro country code
COUNTRY_CODES = {
    "HKD": "HK",
    "SGD": "SG",
    "KRW": "KR",
    "THB": "TH",
    "MYR": "MY",
    "TWD": "TW",
    "INR": "IN",
    "PHP": "PH",
    "IDR": "ID",
    "CNH": "CN",
}

class RatesFXSignalModel:
    """
    Composite systematic quantitative signal model for IRS and FX.
    Computes absolute levels, 1-week changes, and 1-month changes using 
    live MariaDB daily pricing and DuckDB macroeconomic indicator tables.
    """
    def __init__(self, use_mock_data: bool = False, max_cache_entries: int = 128):
        self.ccys = ASIAN_CCYS
        self.use_mock_data = use_mock_data
        self._max_cache_entries = max(16, int(max_cache_entries))
        self._price_cache: Dict[Tuple[str, dt.date], pd.Series] = {}
        self._macro_cache: Dict[Tuple[str, str, Optional[dt.date]], Optional[float]] = {}
        self.data_status: DataStatus = DataStatus.VALID

    def clear_cache(self) -> None:
        """Clear bounded in-memory price and macro score caches."""
        self._price_cache.clear()
        self._macro_cache.clear()

    def _put_bounded(self, cache: dict, key, value) -> None:
        if len(cache) >= self._max_cache_entries and key not in cache:
            oldest_key = next(iter(cache))
            cache.pop(oldest_key, None)
        cache[key] = value

    def _load_prices(self, symbol: str) -> pd.Series:
        """Load price series from daily_prices database or historical market cache."""
        from src.data import unified_dao

        # Normalize ticker to canonical form
        clean_sym = symbol
        if clean_sym.startswith("USGG") and clean_sym.endswith("Curncy"):
            clean_sym = clean_sym.replace("Curncy", "Index")

        today = dt.date.today()
        cache_key = (clean_sym, today)
        if cache_key in self._price_cache:
            return self._price_cache[cache_key]

        try:
            res = unified_dao.market.history(
                symbols=(clean_sym,),
                start=today - dt.timedelta(days=365 * 2),
                end=today,
                fields=("close_price",),
            )
            df = res.data if res.data is not None and not res.data.empty else None
            if df is None:
                df = res.require_usable()
        except Exception:
            return pd.Series(dtype=float)

        if df is None or df.empty:
            return pd.Series(dtype=float)

        if clean_sym in df.columns:
            series = df[clean_sym].sort_index()
        elif "close_price" in df.columns and "trade_date" in df.columns:
            series = df.set_index("trade_date")["close_price"].sort_index()
        elif "close_price" in df.columns:
            series = df["close_price"].sort_index()
        else:
            series = df.iloc[:, 0].sort_index()
        series = pd.to_numeric(series, errors="coerce").dropna()
        if not series.empty:
            self._put_bounded(self._price_cache, cache_key, series)
        return series

    def _load_macro_score(
        self,
        country: str,
        score_type: str = "COMPOSITE_SCORE",
        as_of_date: Optional[dt.datetime] = None,
    ) -> Optional[float]:
        """Load latest macro score from DuckDB up to as_of_date.

        Zero-Mock Policy: never substitute hardcoded benchmark scores; returns None
        and marks data_status unavailable/degraded when the DAO table is unpopulated.
        """
        from src.data import unified_dao

        end_date = (
            as_of_date.date()
            if as_of_date is not None and hasattr(as_of_date, "date")
            else as_of_date
        )
        cache_key = (str(country).upper(), str(score_type).lower(), end_date)
        if cache_key in self._macro_cache:
            return self._macro_cache[cache_key]

        try:
            df = unified_dao.datasets.load(
                "macro.scores.latest",
                filters={"country_code": country, "end_date": end_date},
            ).data
            if df is not None and not df.empty:
                column = score_type.lower()
                if column in df.columns and pd.notna(df[column].iloc[0]):
                    val = float(df[column].iloc[0])
                    self._put_bounded(self._macro_cache, cache_key, val)
                    return val
        except Exception as exc:
            logger.debug("Macro score load failed for %s (%s): %s", country, score_type, exc)

        return None

    def _calculate_momentum(self, series: pd.Series, short_window: int = 20, long_window: int = 252) -> float:
        """Helper to calculate rolling standard momentum score."""
        if series.empty or len(series) < short_window + 10:
            return 0.0
        try:
            ma_short = series.rolling(short_window).mean()
            ma_long = series.rolling(long_window).mean()
            std_long = series.rolling(long_window).std()
            
            diff = ma_short - ma_long
            z = diff / std_long
            z_clean = z.dropna()
            if not z_clean.empty:
                latest = z_clean.iloc[-1]
                if pd.notna(latest):
                    # Scale to [-0.4, 0.4] bounds
                    return float(np.clip(latest / 5.0, -0.4, 0.4))
        except Exception:
            pass
        return 0.0

    def _calculate_cross_asset(self, as_of_date: dt.datetime) -> float:
        """Compute global cross-asset risk-on momentum proxy up to as_of_date."""
        try:
            es = self._load_prices("ES1 Index").loc[:as_of_date]
            gold = self._load_prices("GC1 Comdty").loc[:as_of_date]
            dxy = self._load_prices("DXY Curncy").loc[:as_of_date]

            es_m = self._calculate_momentum(es, 20, 252)
            gold_m = self._calculate_momentum(gold, 20, 252)
            dxy_m = self._calculate_momentum(dxy, 20, 252)

            score = (es_m - dxy_m + gold_m) / 3.0
            return float(np.clip(score, -0.3, 0.3))
        except Exception:
            return 0.0

    def _calculate_irs_scores(self, as_of_date: dt.datetime) -> pd.DataFrame:
        """Compute IRS scores vector at a specific datetime (+ = Receive rates / Long duration)."""
        cols = ["Momentum", "Cross Asset Momentum", "Cross Section Carry", "Economic Momentum"]

        # Load matched 5Y US Treasury benchmark (matches 5Y YIELD_TICKERS)
        us_5y = self._load_prices("USGG5YR Index").loc[:as_of_date]
        us_5y_val = float(us_5y.dropna().iloc[-1]) if not us_5y.dropna().empty else None

        cam = self._calculate_cross_asset(as_of_date)
        any_live = False
        any_missing = False
        ir_data = []
        for ccy in self.ccys:
            yield_ticker = YIELD_TICKERS[ccy]
            yield_series = self._load_prices(yield_ticker).loc[:as_of_date]
            has_yield = not yield_series.dropna().empty

            # 1. Momentum: negate yield momentum so falling yields -> + (Receive rates / Long bond)
            if has_yield and len(yield_series.dropna()) >= 30:
                mom = -self._calculate_momentum(yield_series, 20, 252)
                any_live = True
            else:
                mom = np.nan
                any_missing = True

            # 2. Cross Asset Momentum
            cam_val = cam if has_yield else np.nan

            # 3. Carry: matched 5Y local swap minus 5Y UST (+ = Receive higher local yield)
            if has_yield and us_5y_val is not None:
                latest_yield = float(yield_series.dropna().iloc[-1])
                carry_spread = latest_yield - us_5y_val
                carry = float(np.clip(carry_spread / 10.0, -0.4, 0.4))
                any_live = True
            else:
                carry = np.nan
                any_missing = True

            # 4. Economic Momentum (fail closed to NaN if DAO macro table unpopulated)
            country = COUNTRY_CODES[ccy]
            macro_raw = self._load_macro_score(country, "COMPOSITE_SCORE", as_of_date)
            if macro_raw is not None:
                # Weaker macro -> lower future rates -> + Receive rates
                macro = float(np.clip((50.0 - macro_raw) / 100.0, -0.4, 0.4))
                any_live = True
            else:
                macro = np.nan
                any_missing = True

            ir_data.append([mom, cam_val, carry, macro])

        df = pd.DataFrame(ir_data, index=self.ccys, columns=cols)
        if not any_live:
            self.data_status = DataStatus.UNAVAILABLE
        elif any_missing:
            self.data_status = DataStatus.DEGRADED
        else:
            self.data_status = DataStatus.VALID
        df.attrs["data_status"] = self.data_status.value
        return df

    def get_irs_signals(self) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """
        Calculates the IRS signal pillars.
        Returns:
            ir_agg (pd.DataFrame): Absolute current scores
            ir1w (pd.DataFrame): 1-week change in scores
            ir1m (pd.DataFrame): 1-month change in scores
        """
        us_5y = self._load_prices("USGG5YR Index")
        latest_date = us_5y.index[-1] if not us_5y.empty else dt.datetime.now()
        if hasattr(latest_date, 'tzinfo') and latest_date.tzinfo is not None:
            latest_date = latest_date.replace(tzinfo=None)

        ir_agg = self._calculate_irs_scores(latest_date)
        ir_agg["Total Score"] = ir_agg.sum(axis=1, min_count=1)

        # 1-week change
        date_1w = latest_date - dt.timedelta(days=7)
        ir_1w_score = self._calculate_irs_scores(date_1w)
        ir1w = ir_agg.drop(columns=["Total Score"]) - ir_1w_score
        ir1w["Total Score"] = ir1w.sum(axis=1, min_count=1)

        # 1-month change
        date_1m = latest_date - dt.timedelta(days=30)
        ir_1m_score = self._calculate_irs_scores(date_1m)
        ir1m = ir_agg.drop(columns=["Total Score"]) - ir_1m_score
        ir1m["Total Score"] = ir1m.sum(axis=1, min_count=1)

        ir_agg.attrs["data_status"] = self.data_status.value
        return ir_agg, ir1w, ir1m

    def _calculate_fx_scores(self, as_of_date: dt.datetime) -> pd.DataFrame:
        """Compute FX scores vector at a specific datetime (+ = Long local FX across all 4 pillars)."""
        cols = ["Momentum", "Cross Section Value", "Economic Momentum", "Cross Section Carry"]

        # Align US benchmark tenor to 5Y to match 5Y local YIELD_TICKERS (no 5Y-vs-2Y mismatch)
        us_5y = self._load_prices("USGG5YR Index").loc[:as_of_date]
        us_5y_val = float(us_5y.dropna().iloc[-1]) if not us_5y.dropna().empty else None

        cpi_us = self._load_macro_score("US", "CPI_SCORE", as_of_date)

        any_live = False
        any_missing = False
        fx_data = []
        for ccy in self.ccys:
            spot_ticker = SPOT_TICKERS[ccy]
            spot_series = self._load_prices(spot_ticker).loc[:as_of_date].dropna()
            yield_ticker = YIELD_TICKERS[ccy]
            yield_series = self._load_prices(yield_ticker).loc[:as_of_date].dropna()
            is_usd_base = ccy not in CCY_USD_QUOTED

            # 1. Momentum: for USD/CCY pairs, rising spot = weaker local FX, so negate
            #    so that + = Long local FX (local FX appreciating) across all 4 pillars.
            if len(spot_series) >= 30:
                raw_mom = self._calculate_momentum(spot_series, 20, 252)
                mom = -raw_mom if is_usd_base else raw_mom
                any_live = True
            else:
                mom = np.nan
                any_missing = True

            # 2. Value (PPP): higher USD/CCY vs 1Y avg = undervalued/cheap local FX (+ Long local FX).
            #    Adjust using bounded additive CPI score differential (NOT raw cpi_us / cpi_local ratio,
            #    since CPI_SCORE is a 0-100 score that blows up near 0).
            country = COUNTRY_CODES[ccy]
            cpi_local = self._load_macro_score(country, "CPI_SCORE", as_of_date)
            if len(spot_series) >= 252:
                latest_spot = float(spot_series.iloc[-1])
                avg_spot = float(spot_series.rolling(252).mean().dropna().iloc[-1])
                if avg_spot > 0.0:
                    spot_dev = (latest_spot / avg_spot) - 1.0
                    if not is_usd_base:
                        spot_dev = -spot_dev
                    cpi_adj = (
                        ((cpi_us - cpi_local) / 100.0) * 0.10
                        if (cpi_us is not None and cpi_local is not None)
                        else 0.0
                    )
                    val = float(np.clip((spot_dev + cpi_adj) * 2.0, -0.4, 0.4))
                    any_live = True
                else:
                    val = np.nan
                    any_missing = True
            else:
                val = np.nan
                any_missing = True

            # 3. Economic Momentum (+ = stronger local macro = Long local FX)
            macro_raw = self._load_macro_score(country, "COMPOSITE_SCORE", as_of_date)
            if macro_raw is not None:
                macro = float(np.clip((macro_raw - 50.0) / 100.0, -0.4, 0.4))
                any_live = True
            else:
                macro = np.nan
                any_missing = True

            # 4. Carry: matched 5Y local swap minus 5Y UST (+ = higher local yield = Long local FX)
            if not yield_series.empty and us_5y_val is not None:
                latest_yield = float(yield_series.iloc[-1])
                carry_spread = latest_yield - us_5y_val
                carry = float(np.clip(carry_spread / 10.0, -0.4, 0.4))
                any_live = True
            else:
                carry = np.nan
                any_missing = True

            fx_data.append([mom, val, macro, carry])

        df = pd.DataFrame(fx_data, index=self.ccys, columns=cols)
        if not any_live:
            self.data_status = DataStatus.UNAVAILABLE
        elif any_missing:
            self.data_status = DataStatus.DEGRADED
        else:
            self.data_status = DataStatus.VALID
        df.attrs["data_status"] = self.data_status.value
        return df

    def get_fx_signals(self) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """
        Calculates the FX signal pillars.
        Returns:
            df_agg_fx (pd.DataFrame): Absolute current scores
            fx1w (pd.DataFrame): 1-week change in scores
        """
        us_5y = self._load_prices("USGG5YR Index")
        latest_date = us_5y.index[-1] if not us_5y.empty else dt.datetime.now()
        if hasattr(latest_date, 'tzinfo') and latest_date.tzinfo is not None:
            latest_date = latest_date.replace(tzinfo=None)

        df_agg_fx = self._calculate_fx_scores(latest_date)
        df_agg_fx["Total Score"] = df_agg_fx.sum(axis=1, min_count=1)

        # 1-week change
        date_1w = latest_date - dt.timedelta(days=7)
        fx_1w_score = self._calculate_fx_scores(date_1w)
        fx1w = df_agg_fx.drop(columns=["Total Score"]) - fx_1w_score
        fx1w["Total Score"] = fx1w.sum(axis=1, min_count=1)

        df_agg_fx.attrs["data_status"] = self.data_status.value
        return df_agg_fx, fx1w

# Singleton instance for easy import - initialized with live data calculations
rates_fx_model = RatesFXSignalModel(use_mock_data=False)
