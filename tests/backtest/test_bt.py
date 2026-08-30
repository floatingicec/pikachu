import warnings; warnings.filterwarnings('ignore')
try:
    from src.backtest.portfolio_backtester import PortfolioBacktester
    from src.backtest.backtest_engine import BacktestConfig
    bt = PortfolioBacktester()
    config = BacktestConfig(
        strategy_name='MA_Cross',
        instruments=['EURUSD Curncy'],
        start_date='2020-01-01',
        end_date='2026-07-01',
        initial_capital=10000000.0,
        parameters={'fast_window': 20, 'slow_window': 60}
    )
    res = bt.run_backtest(config)
    print(f'Backtest successful. Sharpe Ratio: {res.get("sharpe", 0):.2f}, Total Return: {res.get("total_return", 0)*100:.2f}%')
except Exception as e:
    print('Failed:', e)
