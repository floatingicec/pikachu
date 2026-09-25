import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data import dao
comps = dao._get_components()
engine = comps.query._canonical_store.engine
import pandas as pd

df = pd.read_sql("SELECT trade_date, symbol, close_price, volume FROM daily_prices WHERE symbol = 'equity.korea.flows' ORDER BY trade_date", engine)
print("=== All 21 rows of equity.korea.flows ===")
print(df.to_string())

# Also check date range of KOSPI Index from 2026-08-28 to 2026-09-25
df_dates = pd.read_sql("SELECT DISTINCT trade_date FROM daily_prices WHERE trade_date >= '2026-08-28' AND trade_date <= '2026-09-25' ORDER BY trade_date", engine)
print("\n=== Business trade dates from Aug 28 to Sep 25 in daily_prices ===")
print(df_dates.to_string())
