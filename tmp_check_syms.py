from sqlalchemy import create_engine, text
from src.core.cfg_base import sql_string
engine = create_engine(f"{sql_string}pikachu_v2")
with engine.connect() as conn:
    result = conn.execute(text("SELECT DISTINCT symbol FROM daily_prices WHERE field LIKE '%OHLC%' LIMIT 30"))
    for row in result:
        print(row[0])
