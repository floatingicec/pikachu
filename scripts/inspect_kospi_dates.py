import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data import dao
comps = dao._get_components()
engine = comps.query._canonical_store.engine
import pandas as pd

df_kospi = pd.read_sql("""
    SELECT trade_date, close_price, volume 
    FROM daily_prices 
    WHERE symbol = 'KOSPI Index' 
      AND trade_date >= '2026-08-28' 
      AND trade_date <= '2026-09-25'
    GROUP BY trade_date
    ORDER BY trade_date
""", engine)

print("KOSPI Index daily price and volume:")
print(df_kospi)
