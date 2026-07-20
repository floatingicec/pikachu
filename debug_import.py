import sys
import os

print("1. Python started", flush=True)
PROJECT_ROOT = os.path.abspath(".")
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

print("2. Importing dt...", flush=True)
import datetime as dt
print("3. Importing re...", flush=True)
import re
print("4. Importing src.backtest.portfolio_backtester...", flush=True)
from src.backtest.portfolio_backtester import PortfolioBacktester
print("5. Backtester imported successfully!", flush=True)

print("6. Importing src.dashboard.engines.portfolio_engine...", flush=True)
os.environ["DB_QUERY_TIMEOUT_MS"] = "500"
from src.dashboard.engines.portfolio_engine import parse_swap_ticker
print("7. parse_swap_ticker imported successfully!", flush=True)
