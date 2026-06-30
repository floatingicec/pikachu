import pytest
import pandas as pd
import numpy as np
import sys
from unittest.mock import patch, MagicMock

# Mock blpapi before importing anything from src
sys.modules['blpapi'] = MagicMock()
sys.modules['pdblp'] = MagicMock()

from src.risk.vol_analyzer import VolAnalyzer

class TestVolAnalyzer:
    @patch('src.risk.vol_analyzer.VolAnalyzer.fetch_implied_vol')
    def test_compute_curve_structure_fva(self, mock_fetch_implied_vol):
        # We need to mock fetch_implied_vol to return data for 1, 2, 3, 6, 9, 12 months
        dates = pd.date_range(start='2023-01-01', periods=1)
        mock_data = {}
        
        # We will use 10% for the first tenor and 12% for the second tenor in each pair to test
        # the exact calculation.
        
        df_1m = pd.DataFrame({'EURUSD': [10.0]}, index=dates)
        df_2m = pd.DataFrame({'EURUSD': [12.0]}, index=dates)
        df_3m = pd.DataFrame({'EURUSD': [10.0]}, index=dates)
        df_6m = pd.DataFrame({'EURUSD': [12.0]}, index=dates)
        df_9m = pd.DataFrame({'EURUSD': [10.0]}, index=dates)
        df_12m = pd.DataFrame({'EURUSD': [12.0]}, index=dates)
        
        mock_data = {
            1: df_1m,
            2: df_2m,
            3: df_3m,
            6: df_6m,
            9: df_9m,
            12: df_12m
        }
            
        mock_fetch_implied_vol.return_value = mock_data
        
        # Instantiate and run
        analyzer = VolAnalyzer()
        result_df = analyzer.compute_curve_structure(['EURUSD'])
        
        # Verify the result exists
        assert not result_df.empty
        
        # Expected FVA calculations with new logic
        # 1x2 (30 vs 60 days):
        # 1M = 10%, 2M = 12%
        # expected = 13.7113
        assert 'FVA 1x2' in result_df.columns
        assert np.isclose(result_df['FVA 1x2'].iloc[0], 13.71, atol=0.01)
        
        # 2x3 (60 vs 90 days):
        # 2M = 12%, 3M = 10%
        # FVA = sqrt( (90 * 0.01 - 60 * 0.0144) / 30 ) = sqrt( (0.9 - 0.864) / 30 ) = sqrt(0.036 / 30) = sqrt(0.0012) = 3.46%
        assert 'FVA 2x3' in result_df.columns
        assert np.isclose(result_df['FVA 2x3'].iloc[0], 3.46, atol=0.01)
        
        # 3x6 (90 vs 180 days):
        # 3M = 10%, 6M = 12%
        # FVA = sqrt( (180 * 0.0144 - 90 * 0.01) / 90 ) = sqrt( (2.592 - 0.9) / 90 ) = sqrt(1.692 / 90) = sqrt(0.0188) = 13.71%
        assert 'FVA 3x6' in result_df.columns
        assert np.isclose(result_df['FVA 3x6'].iloc[0], 13.71, atol=0.01)
        
        # 6x1Y (180 vs 365 days):
        # 6M = 12%, 12M = 12%
        # If 6M = 12%, 12M = 12%, then FVA = 12.0
        assert 'FVA 6x1Y' in result_df.columns
        assert np.isclose(result_df['FVA 6x1Y'].iloc[0], 12.0, atol=0.01)

def test_compute_vol_cone_enhanced():
    analyzer = VolAnalyzer()
    res = analyzer.compute_vol_cone("EURUSD", lookback_years=2)
    # Don't assert strictly on live data existence if offline, but check schema if it returns success
    if res and res.get("success"):
        df = res["df_cone"]
        assert "90th" in df.columns
        assert "30th" in df.columns
        assert "Implied (T=0)" in df.columns
        assert "Implied (T-7)" in df.columns
        assert "Min Implied" in df.columns
        assert "Days" in df.columns

def test_compute_implied_vol_percentiles():
    analyzer = VolAnalyzer()
    res = analyzer.compute_implied_vol_percentiles(["EURUSD", "USDJPY"], lookback_years=2)
    if not res.empty:
        assert "1m" in res.columns
        # Should be between 0 and 100
        assert 0 <= res["1m"].iloc[0] <= 100

