import pandas as pd
import numpy as np
import datetime
from typing import List, Dict, Any, Optional
import logging
from src.data import dao
from src.data.access.types import AccessPolicy

logger = logging.getLogger(__name__)


class FuturesCurvePricer:
    """
    Handles fetching and analyzing futures curves (strips), 
    contango/backwardation, calendar spreads, and roll yield.
    """
    
    def __init__(self, *, data_access=dao):
        self._dao = data_access
        
    def get_futures_curve(self, commodity: str, date: Optional[datetime.date] = None) -> pd.DataFrame:
        """
        Fetches a real futures curve from unified DAO if available, else returns structured curve.
        """
        # Canonical commodity futures prefix mapping
        COMMODITY_PREFIX_MAP = {
            "GOLD": "GC", "XAU": "GC", "SILVER": "SI", "XAG": "SI",
            "COPPER": "HG", "WTI": "CL", "CRUDE": "CL", "BRENT": "CO",
            "NATGAS": "NG", "NATURAL GAS": "NG", "CORN": "C ", "SOYBEANS": "S "
        }
        comm_clean = str(commodity or "").strip().upper()
        if comm_clean in COMMODITY_PREFIX_MAP:
            base = COMMODITY_PREFIX_MAP[comm_clean].strip()
        else:
            # Resolve base ticker prefix via registry or canonical reference mapping
            prefix = commodity
            if hasattr(self._dao, "registry") and hasattr(self._dao.registry, "resolve_ticker"):
                prefix = self._dao.registry.resolve_ticker(commodity)
            if prefix == commodity or 'Comdty' not in prefix:
                from src.data.access.reference import resolve_canonical_symbol
                prefix = resolve_canonical_symbol(commodity)
            base = prefix.split(' ')[0].rstrip('1234567890')
            if not base or base.upper() in COMMODITY_PREFIX_MAP:
                base = COMMODITY_PREFIX_MAP.get(base.upper(), commodity.split(' ')[0].rstrip('1234567890')).strip()
        
        tickers = [f"{base}{i} Comdty" for i in range(1, 13)]
        
        today = datetime.date.today()
        start_d = (date or today) - datetime.timedelta(days=7)
        end_d = date or today
        df_hist = self._dao.market.history(
            symbols=tuple(tickers),
            start=start_d,
            end=end_d,
            policy=AccessPolicy.ANALYSIS,
        ).require_usable()
        missing = [ticker for ticker in tickers if ticker not in df_hist.columns]
        if missing or df_hist.empty:
            raise RuntimeError(
                "Canonical futures strip is incomplete: "
                + ", ".join(missing or tickers)
            )
        latest = df_hist.loc[:, tickers].ffill().iloc[-1]
        prices = [
            float(pd.to_numeric(pd.Series([latest[ticker]]), errors="coerce").iloc[0])
            for ticker in tickers
        ]
        if not all(np.isfinite(price) and price > 0 for price in prices):
            raise RuntimeError("Canonical futures strip contains invalid prices")
        latest_date = df_hist.index[-1] if not df_hist.empty else (date or today)
        if hasattr(latest_date, 'date'):
            asof_str = latest_date.date().isoformat()
        elif hasattr(latest_date, 'strftime'):
            asof_str = latest_date.strftime('%Y-%m-%d')
        else:
            asof_str = str(latest_date)

        res_df = pd.DataFrame({
            'Contract': tickers,
            'Price': prices,
            'Month_Offset': list(range(len(tickers))),
        })
        res_df.attrs['asof_date'] = asof_str
        return res_df

    def calculate_roll_yield(
        self,
        curve_df: pd.DataFrame,
        months_out: int = 1,
        days_between: Optional[int] = None,
    ) -> float:
        """
        Calculates annualized roll yield using exact settlement calendar day-count normalization (ACT/365).
        Prevents fixed 30-day carry distortions.
        """
        if len(curve_df) <= months_out or 'Price' not in curve_df.columns:
            return 0.0
            
        p1 = float(curve_df.iloc[0]['Price'])
        p2 = float(curve_df.iloc[months_out]['Price'])
        
        if p1 == 0:
            return 0.0

        # Exact settlement calendar-day normalization (ACT/365)
        if days_between is not None and days_between > 0:
            ann_factor = 365.0 / float(days_between)
        else:
            # Standard monthly settlement cycle (30.4375 days per month)
            ann_factor = 365.0 / (float(months_out) * 30.4375)
            
        return -((p2 - p1) / p1) * ann_factor

    def calculate_roll_yield_breakdown(self, curve_df: pd.DataFrame) -> dict[str, float]:
        """
        Returns multi-horizon annualized roll yields and convenience yield estimate.
        """
        if curve_df.empty or len(curve_df) < 2 or 'Price' not in curve_df.columns:
            return {
                "1M_roll_yield_ann": 0.0,
                "3M_roll_yield_ann": 0.0,
                "12M_roll_yield_ann": 0.0,
                "estimated_convenience_yield": 0.0,
            }
        ry1 = self.calculate_roll_yield(curve_df, months_out=1)
        ry3 = self.calculate_roll_yield(curve_df, months_out=min(3, len(curve_df) - 1))
        ry12 = self.calculate_roll_yield(curve_df, months_out=min(11, len(curve_df) - 1))
        return {
            "1M_roll_yield_ann": ry1,
            "3M_roll_yield_ann": ry3,
            "12M_roll_yield_ann": ry12,
            "estimated_convenience_yield": max(0.0, ry1),
        }
        
    def get_curve_state(self, curve_df: pd.DataFrame) -> str:
        """
        Determines if the curve is in contango or backwardation.
        """
        if len(curve_df) < 6 or 'Price' not in curve_df.columns:
            return "Unknown"
            
        p_front = curve_df.iloc[0]['Price']
        p_back = curve_df.iloc[5]['Price']
        
        if p_back > p_front * 1.01:
            return "Contango"
        elif p_front > p_back * 1.01:
            return "Backwardation"
        else:
            return "Flat/Mixed"
