import time
from sqlalchemy import create_engine, text
from src.core.cfg_base import sql_string
import pandas as pd

engine = create_engine(f"{sql_string}pikachu_v2")
symbols = ("USDCNH Curncy", "EURUSD Curncy", "USDJPY Curncy", "GBPUSD Curncy")
start_date = "2024-06-01"

t0 = time.time()
with engine.connect() as conn:
    df = pd.read_sql(
        text("SELECT symbol, trade_date, close_price FROM daily_prices "
             "WHERE symbol IN :symbols AND field LIKE '%OHLC%' "
             "AND trade_date >= :start_date ORDER BY trade_date, symbol"),
        conn, params={"symbols": symbols, "start_date": start_date}
    )
print(f"Query took {time.time()-t0:.1f}s, rows={len(df)}")
print(f"Columns: {list(df.columns)}")
print(f"Dtypes:\n{df.dtypes}")
print(df.head(3))
