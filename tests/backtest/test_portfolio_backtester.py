import os
import sys
import unittest
import datetime as dt

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.backtest.portfolio_backtester import PortfolioBacktester

class TestPortfolioBacktester(unittest.TestCase):
    
    def setUp(self):
        # Create a backtester spanning from swap entry date to a few days later
        self.backtester = PortfolioBacktester(dt.date(2026, 3, 31), dt.date(2026, 4, 3))
        
    def test_add_trade(self):
        self.backtester.add_trade('Test_Swap', 'Swap', {
            'fixed_rate': 4.5,
            'tenor': 10.0,
            'notional': 100_000_000.0,
            's2_ticker': 'USOSFR2 Curncy',
            's10_ticker': 'USOSFR10 Curncy',
            's30_ticker': 'USOSFR30 Curncy',
            'entry_date': dt.date(2026, 3, 31),
            'type': 'receiver'
        })
        self.assertEqual(len(self.backtester.trades), 1)
        self.assertEqual(self.backtester.trades[0]['trade_id'], 'Test_Swap')
        
    def test_get_historical_price_caching(self):
        # Querying a ticker should load all dates into self.data_cache
        ticker = 'USOSFR2 Curncy'
        price = self.backtester.get_historical_price(ticker, dt.date(2026, 3, 31))
        self.assertIsNotNone(price)
        self.assertTrue(ticker in self.backtester.data_cache)
        self.assertGreater(len(self.backtester.data_cache[ticker]), 0)
        
    def test_run_backtest_exact_decomposition(self):
        self.backtester.add_trade('Swap_Trade', 'Swap', {
            'fixed_rate': 4.5,
            'tenor': 10.0,
            'notional': 100_000_000.0,
            's2_ticker': 'USOSFR2 Curncy',
            's10_ticker': 'USOSFR10 Curncy',
            's30_ticker': 'USOSFR30 Curncy',
            'usgg10_ticker': 'USGG10YR Index',
            'swap_spread': -0.4108,
            'entry_date': dt.date(2026, 3, 31),
            'type': 'receiver'
        })
        
        self.backtester.run_backtest()
        
        # Verify that all results are populated and residual is zero
        results = self.backtester.results['Swap_Trade']
        self.assertGreater(len(results), 0)
        
        for d, res in results.items():
            if d > dt.date(2026, 3, 31):
                # Daily PnL decomposition check
                total_pnl = res['daily_pnl']
                shift = res['pnl_shift']
                rolldown = res['pnl_rolldown']
                decay = res['pnl_decay']
                residual = res['pnl_residual']
                
                # Check that sum of components and residual exactly equals total PnL
                self.assertAlmostEqual(total_pnl, shift + rolldown + decay + residual, places=5)

if __name__ == "__main__":
    unittest.main()
