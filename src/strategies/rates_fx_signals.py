import pandas as pd
import numpy as np
import datetime as dt
from typing import Dict, List, Optional, Tuple
import logging

logger = logging.getLogger(__name__)

# Base universes based on the image provided
ASIAN_CCYS = ["HKD", "SGD", "KRW", "THB", "MYR", "TWD", "INR", "PHP", "IDR", "CNH"]

class RatesFXSignalModel:
    """
    Composite systematic quantitative signal model for IRS and FX.
    Replicates the 4-pillar multi-factor model structure for absolute levels,
    1-week changes, and 1-month changes.
    """
    def __init__(self, use_mock_data: bool = True):
        self.ccys = ASIAN_CCYS
        self.use_mock_data = use_mock_data
        
    def _generate_mock_scores(self, num_rows: int, num_cols: int, scale: float = 0.3, step: float = 0.1) -> np.ndarray:
        """Generate discretized mock scores (e.g. -0.3 to +0.3 in 0.1 increments)."""
        # Generate random integers between -3 and 3
        raw = np.random.randint(-3, 4, size=(num_rows, num_cols))
        # Scale to the requested step size
        return raw * step
        
    def get_irs_signals(self) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """
        Calculates the IRS signal pillars.
        Returns:
            ir_agg (pd.DataFrame): Absolute current scores
            ir1w (pd.DataFrame): 1-week change in scores
            ir1m (pd.DataFrame): 1-month change in scores
        """
        cols = ["Momentum", "Cross Asset Momentum", "Cross Section Carry", "Economic Momentum"]
        
        if self.use_mock_data:
            # Generate current scores
            scores_current = self._generate_mock_scores(len(self.ccys), len(cols), scale=0.3, step=0.1)
            ir_agg = pd.DataFrame(scores_current, index=self.ccys, columns=cols)
            ir_agg["Total Score"] = ir_agg.sum(axis=1)
            
            # Generate 1W diffs (usually smaller magnitude)
            scores_1w = self._generate_mock_scores(len(self.ccys), len(cols), scale=0.2, step=0.1)
            ir1w = pd.DataFrame(scores_1w, index=self.ccys, columns=cols)
            ir1w["Total Score"] = ir1w.sum(axis=1)
            
            # Generate 1M diffs
            scores_1m = self._generate_mock_scores(len(self.ccys), len(cols), scale=0.4, step=0.1)
            ir1m = pd.DataFrame(scores_1m, index=self.ccys, columns=cols)
            ir1m["Total Score"] = ir1m.sum(axis=1)
            
            return ir_agg, ir1w, ir1m

        # TODO: Implement real data fetching here via sdl.load_sql / api_bloomberg
        # and real z-score percentile logic. For now, we return mock data 
        # to ensure the dashboard tab can be successfully developed and rendered.
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    def get_fx_signals(self) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """
        Calculates the FX signal pillars.
        Returns:
            df_agg_fx (pd.DataFrame): Absolute current scores
            fx1w (pd.DataFrame): 1-week change in scores
        """
        cols = ["Momentum", "Cross Section Value", "Economic Momentum", "Cross Section Carry"]
        
        if self.use_mock_data:
            # FX signals typically have a larger absolute scale, e.g., sum of multiple z-scores
            # from -4 to +4 according to the model structure.
            scores_current = np.random.uniform(-1.5, 1.5, size=(len(self.ccys), len(cols)))
            df_agg_fx = pd.DataFrame(scores_current, index=self.ccys, columns=cols)
            df_agg_fx["Total Score"] = df_agg_fx.sum(axis=1)
            
            # 1W diffs
            scores_1w = np.random.uniform(-0.5, 0.5, size=(len(self.ccys), len(cols)))
            fx1w = pd.DataFrame(scores_1w, index=self.ccys, columns=cols)
            fx1w["Total Score"] = fx1w.sum(axis=1)
            
            return df_agg_fx, fx1w

        # TODO: Implement real data fetching logic
        return pd.DataFrame(), pd.DataFrame()

# Singleton instance for easy import
rates_fx_model = RatesFXSignalModel(use_mock_data=True)
