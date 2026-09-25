import warnings; warnings.filterwarnings('ignore')
import sys
import os
sys.path.append(os.getcwd())

try:
    from src.backtest.portfolio_backtester import PortfolioBacktester
    # Check if there is a config class or if engine.py handles it
    from src.backtest.engine import BacktestEngine
    
    # Simple check for what Backtester expects
    bt = PortfolioBacktester()
    # Mocking the configuration if not found
    config = {'strategy_name': 'MA_Cross', 'symbols': ['EURUSD Curncy']}
    
    print('Backtester initialized successfully')
except Exception as e:
    print('Failed:', e)
