import pandas as pd
import numpy as np
import datetime
from typing import List, Dict, Any, Optional
import logging
from src.data import dao
from src.data.access.types import AccessPolicy

logger = logging.getLogger(__name__)


class CommoditySpreadPricer:
    """
    Calculates various commodity spreads (crack, crush, spark, ratios).
    """
    
    def __init__(self, *, data_access=dao):
        self._dao = data_access
        
    def get_historical_spread(self, spread_type: str, days: int = 252) -> pd.DataFrame:
        """
        Fetches historical spreads via unified DAO.
        Types: 'Crack' (Oil), 'Crush' (Soybeans), 'Spark' (Power/Gas), 'Au/Ag' (Gold/Silver), 'Brent/WTI'
        """
        start_date = datetime.date.today() - datetime.timedelta(days=days)
        end_date = datetime.date.today()
        
        direct_tickers = {
            "Crack": ("CRK321M1 Index",),
            "Spark": ("SPSPM1 Index",),
            "Au/Ag": ("XAUXAG Curncy",),
            "Brent/WTI": ("CO1 Comdty", "CL1 Comdty"),
            "Crush": ("SM1 Comdty", "BO1 Comdty", "S 1 Comdty"),
        }
        try:
            tickers = direct_tickers[spread_type]
        except KeyError as exc:
            raise ValueError(f"Unsupported commodity spread: {spread_type}") from exc
        try:
            res = self._dao.market.history(
                symbols=tickers,
                start=start_date,
                end=end_date,
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=datetime.datetime.now(datetime.timezone.utc),
            )
            history = res.data if getattr(res, "data", None) is not None and not res.data.empty else res.require_usable()
        except TypeError:
            history = self._dao.market.history(
                symbols=tickers,
                start=start_date,
                end=end_date,
                policy=AccessPolicy.ANALYSIS,
            ).require_usable()
        missing = [ticker for ticker in tickers if ticker not in history.columns]
        if missing or history.empty:
            raise RuntimeError(
                f"Canonical {spread_type} spread inputs are incomplete: "
                + ", ".join(missing or tickers)
            )
        values = history.loc[:, tickers].apply(pd.to_numeric, errors="coerce")
        if spread_type == "Brent/WTI":
            spread = values["CO1 Comdty"] - values["CL1 Comdty"]
        elif spread_type == "Crush":
            spread = (
                values["SM1 Comdty"] * 2.2
                + values["BO1 Comdty"] * 11
                - values["S 1 Comdty"]
            )
        else:
            spread = values[tickers[0]]
        df = pd.DataFrame({"Spread_Value": spread}).dropna()
        if len(df) < 20:
            raise RuntimeError(
                f"Canonical {spread_type} spread history has fewer than 20 observations"
            )

        df.index.name = 'Date'
        df['MA_20'] = df['Spread_Value'].rolling(window=20, min_periods=20).mean()
        df['MA_50'] = df['Spread_Value'].rolling(window=50, min_periods=20).mean()
        mean_val = df['Spread_Value'].mean()
        std_val = df['Spread_Value'].std()
        if not np.isfinite(std_val) or std_val <= 0:
            raise RuntimeError(
                f"Canonical {spread_type} spread history has zero variance"
            )
        df['Z_Score'] = (df['Spread_Value'] - mean_val) / std_val
        return df
