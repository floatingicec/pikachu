"""Check field values in daily_prices."""
from sqlalchemy import create_engine, text
from src.core.cfg_base import sql_string

engine = create_engine(f"{sql_string}pikachu_v2")
with engine.connect() as conn:
    result = conn.execute(
        text("SELECT DISTINCT field FROM daily_prices WHERE symbol = 'EURUSD Curncy' AND trade_date >= '2026-01-01' LIMIT 20")
    )
    for row in result:
        print(repr(row[0]))
