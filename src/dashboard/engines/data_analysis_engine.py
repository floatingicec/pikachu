import pandas as pd
import numpy as np
import logging
from typing import Dict, Any, List, Tuple

logger = logging.getLogger(__name__)

class DataAnalysisEngine:
    """MVC Engine for data analysis operations."""
    
    def generate_sample_data(self) -> pd.DataFrame:
        """Generate dummy market data for testing."""
        dates = pd.date_range(start='2023-01-01', end='2024-12-31', freq='D')
        np.random.seed(42)
        prices = 100 * np.cumprod(1 + np.random.randn(len(dates)) * 0.02)
        df = pd.DataFrame({
            'open_price': prices * 0.99,
            'high_price': prices * 1.02,
            'low_price': prices * 0.98,
            'close_price': prices,
            'volume': np.random.randint(1000000, 10000000, len(dates))
        }, index=dates)
        df.index.name = 'datetime'
        return df

    def run_risk_scoring(self, df: pd.DataFrame, periods: List[int], confidence: float) -> pd.DataFrame:
        from src.data.analytics.risk_metrics import RiskMetrics
        results = {}
        for p in periods:
            # Calculate rolling n-day returns
            rets = df.get('close_price', df.select_dtypes(include='number').iloc[:, 0] if not df.select_dtypes(include='number').empty else df.iloc[:, 0]).pct_change(p).dropna()
            var = RiskMetrics.var_historical(rets, confidence)
            cvar = RiskMetrics.cvar_historical(rets, confidence)
            results[f"{p}D"] = {"VAR": var, "CVAR": cvar}
            
        df_res = pd.DataFrame(results).T
        return df_res
        
    def run_historical_event_analysis(self, df: pd.DataFrame, event_dates: List[str], period: List[int], mode: str) -> pd.DataFrame:
        from src.data.analytics.event_impact import EventImpactAnalysis
        event_list = [pd.to_datetime(d.strip()) for d in event_dates]
        result = EventImpactAnalysis.hist(df, event_list, period=period, mode=mode)
        return result
        
    def run_momentum_analysis(self, df: pd.DataFrame, lb: int, zlb: int, avg: str) -> Tuple[pd.DataFrame, pd.DataFrame]:
        from src.data.analytics.momentum import MomentumAnalytics
        result_css, result_out = MomentumAnalytics.momentum(df, lb=lb, zlb=zlb, avg=avg)
        return result_css
        
    def run_stress_test(self, df: pd.DataFrame, shocks: List[float]) -> pd.DataFrame:
        last_price = df.get('close_price', df.select_dtypes(include='number').iloc[:, 0] if not df.select_dtypes(include='number').empty else df.iloc[:, 0]).iloc[-1]
        results = []
        for shock in shocks:
            loss = last_price * (shock / 100.0)
            results.append({"shock_pct": shock, "loss_amount": loss, "stressed_price": last_price + loss})
        return pd.DataFrame(results)
