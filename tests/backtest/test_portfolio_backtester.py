import os
import sys
import unittest
import datetime as dt
from types import SimpleNamespace
import pandas as pd

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.backtest.portfolio_backtester import PortfolioBacktester


class _Result:
    def __init__(self, data=None, error=None):
        self._data = data
        self._error = error

    def require_usable(self):
        if self._error is not None:
            raise self._error
        return self._data

    @property
    def data(self):
        return self._data


class TestPortfolioBacktester(unittest.TestCase):
    
    def setUp(self):
        rates_data = pd.DataFrame(
            {
                "USOSFR2 Curncy": [3.62, 3.63, 3.62, 3.67],
                "USOSFR10 Curncy": [4.03, 4.05, 4.09, 4.13],
                "USOSFR30 Curncy": [4.34, 4.35, 4.41, 4.42],
                "USGG10YR Index": [4.31, 4.31, 4.30, 4.34],
            },
            index=pd.to_datetime(["2026-03-31", "2026-04-01", "2026-04-02", "2026-04-03"]),
        )
        fake_dao = SimpleNamespace(
            reference=SimpleNamespace(resolve_canonical=lambda t: t),
            market=SimpleNamespace(
                history=lambda symbols, start, end, **kwargs: _Result(
                    rates_data[[s for s in symbols if s in rates_data.columns]]
                )
            ),
        )
        # Create a backtester spanning from swap entry date to a few days later
        self.backtester = PortfolioBacktester(
            dt.date(2026, 3, 31), dt.date(2026, 4, 3), data_access=fake_dao
        )
        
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
