import pytest
import pandas as pd
from datetime import datetime
from src.backtest.engine import BacktestEngine
from src.backtest.data import BacktestData

def test_backtest_look_ahead_bias():
    # Setup mocked data: last date is 2023-01-05
    dates = pd.date_range(start="2023-01-01", end="2023-01-05")
    data_df = pd.DataFrame({'close_price': [100.0] * 5}, index=dates)
    
    mock_data = BacktestData()
    mock_data.load_from_dataframe(data_df, symbol='SPY')

    # Strategy that does nothing, just for initialization
    from src.backtest.strategy import Strategy
    class MockStrategy(Strategy):
        def __init__(self, name):
            self.name = name
            self.parameters = {}
        def generate_signals(self, data=None): return None
        def on_bar(self, bar, symbol): return None

    engine = BacktestEngine(data=mock_data, strategy=MockStrategy(name="Mock"))

    # Request backtest extending to 2023-01-10
    start_date = datetime(2023, 1, 1)
    end_date = datetime(2023, 1, 10)

    # Should raise ValueError because end_date > 2023-01-05
    with pytest.raises(ValueError, match="Backtest end date.*beyond available data"):
        engine.run(start_date=start_date, end_date=end_date)
