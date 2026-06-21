import pandas as pd
import pytest
from unittest.mock import patch, MagicMock
from src.strategies.signal_base import Signal

# Import the module to trigger dynamic generation
import src.strategies.implementations.csmom as csmom_module

class TestCSMOMDynamicGeneration:
    def test_dynamic_classes_created(self):
        """Ensure classes like CSMOM_G10_FX are injected into the module."""
        # Find any class starting with CSMOM_
        csmom_classes = [
            getattr(csmom_module, name) 
            for name in dir(csmom_module) 
            if name.startswith("CSMOM_") and type(getattr(csmom_module, name)) == type
        ]
        assert len(csmom_classes) > 0, "No dynamic CSMOM classes found."
        
        # Instantiate the first one found
        strategy = csmom_classes[0]()
        assert strategy.name.startswith("csmom_")
        assert hasattr(strategy, "universe_assets")

class TestCSMOMSignalGeneration:
    @patch('src.strategies.implementations.csmom.MomentumAnalytics')
    def test_generate_returns_none_if_not_in_universe(self, mock_analytics):
        # Create a mock instance
        strategy = csmom_module._make_csmom_class("TEST_UNI", ["A", "B"])()
        
        # Evaluate an asset not in ["A", "B"]
        res = strategy.generate("C")
        assert res is None

    @patch.object(csmom_module.BaseStrategy, 'load_data')
    @patch('src.strategies.implementations.csmom.MomentumAnalytics')
    def test_generate_long_signal(self, mock_analytics, mock_load):
        strategy = csmom_module._make_csmom_class("TEST_UNI", ["A", "B"])()
        
        # Mock load_data to return a dummy dataframe
        mock_load.return_value = pd.DataFrame({'close': [100]*1200}, index=pd.date_range("2020-01-01", periods=1200))
        
        # Mock the momentum analytics output
        # Returns: df_css, list_of_dfs
        df_css = pd.DataFrame({'csZ_0': [1.5], 'csZ_1': [-1.5]}, index=pd.date_range("2023-05-01", periods=1))
        df_out = [pd.DataFrame({'aggSZ': [2.0]}), pd.DataFrame({'aggSZ': [-2.0]})]
        mock_analytics.momentum.return_value = (df_css, df_out)
        
        # Generate for asset "A" (index 0)
        signal = strategy.generate("A")
        
        assert isinstance(signal, Signal)
        assert signal.direction == "long"
        assert signal.strategy == "csmom_test_uni"
        assert signal.confidence == 1.0
        assert signal.meta["csZ"] == 1.5

    @patch.object(csmom_module.BaseStrategy, 'load_data')
    @patch('src.strategies.implementations.csmom.MomentumAnalytics')
    def test_generate_short_signal(self, mock_analytics, mock_load):
        strategy = csmom_module._make_csmom_class("TEST_UNI", ["A", "B"])()
        mock_load.return_value = pd.DataFrame({'close': [100]*1200}, index=pd.date_range("2020-01-01", periods=1200))
        
        # Asset "B" is index 1, its csZ is -1.5
        df_css = pd.DataFrame({'csZ_0': [1.5], 'csZ_1': [-1.5]}, index=pd.date_range("2023-05-01", periods=1))
        mock_analytics.momentum.return_value = (df_css, [pd.DataFrame(), pd.DataFrame()])
        
        signal = strategy.generate("B")
        assert signal.direction == "short"
        assert signal.confidence == 1.0
        assert signal.meta["csZ"] == -1.5