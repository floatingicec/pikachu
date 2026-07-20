import sys
import os
import datetime as dt
import pandas as pd

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ""))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.backtest.portfolio_backtester import PortfolioBacktester

# Patch to inject mock data for overlapping dates (2026-07-04 to 2026-07-18)
original_load = PortfolioBacktester._load_ticker_data

def patched_load(self, ticker):
    if not hasattr(self, 'data_cache'):
        self.data_cache = {}
    if ticker not in self.data_cache:
        self.data_cache[ticker] = {}
        
    start = dt.date(2026, 7, 4)
    end = dt.date(2026, 7, 18)
    
    if ticker == 'USDCNH Curncy':
        # Simulated Spot rates starting at 6.79
        rates = [6.790, 6.792, 6.785, 6.770, 6.772, 6.780, 6.781, 6.795, 6.802, 6.810, 6.812, 6.820, 6.825, 6.830, 6.828]
        curr = start
        for r in rates:
            self.data_cache[ticker][curr] = r
            curr += dt.timedelta(days=1)
            
    elif ticker == 'CNH1M Curncy':
        rates = [-140.0] * 15
        curr = start
        for r in rates:
            self.data_cache[ticker][curr] = r
            curr += dt.timedelta(days=1)
            
    elif ticker == 'CNH3M Curncy':
        rates = [-400.0] * 15
        curr = start
        for r in rates:
            self.data_cache[ticker][curr] = r
            curr += dt.timedelta(days=1)
    else:
        original_load(self, ticker)

PortfolioBacktester._load_ticker_data = patched_load

def run():
    end_date = dt.date(2026, 7, 18)
    start_date = dt.date(2026, 7, 4)
    expiry_date = start_date + dt.timedelta(days=31) # Approx 1 month
    
    backtester = PortfolioBacktester(start_date, end_date)
    
    backtester.add_trade('trade_1', 'FX', {
        'contract_rate': 6.79,
        'expiry': expiry_date,
        'notional': 1_500_000.0, # Long $1.5M
        'spot_ticker': 'USDCNH Curncy',
        'p1m_ticker': 'CNH1M Curncy',
        'p3m_ticker': 'CNH3M Curncy',
        'entry_date': start_date
    })
    
    print(f"Running backtest from {start_date} to {end_date} for USDCNH Forward...")
    backtester.run_backtest()
    
    res = backtester.get_aggregated_results()
    df = pd.DataFrame(res)
    if not df.empty:
        df['date'] = pd.to_datetime(df['date'])
        df = df.set_index('date').sort_index()
        
        print("\n=== Backtest Summary ===")
        print(f"Trade: Long $1.5M USDCNH at 6.79")
        print(f"Total PnL over period: ${df['portfolio_pnl'].sum():,.2f}")
        print(f"Current NPV (as of {end_date}): ${df['portfolio_npv'].iloc[-1]:,.2f}")
        print("\nDaily PnL:")
        print(df[['portfolio_npv', 'portfolio_pnl']].to_string())
    else:
        print("No results returned.")

if __name__ == "__main__":
    run()
