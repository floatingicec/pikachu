import sys
sys.path.insert(0, 'U:/PythonN')
from sqlalchemy import create_engine, text
engine = create_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')
with engine.connect() as conn:
    rs = conn.execute(text("SELECT COUNT(*) FROM daily_prices"))
    print("Total rows in daily_prices:", rs.scalar())
    rs = conn.execute(text("SELECT COUNT(DISTINCT symbol) FROM daily_prices"))
    print("Unique symbols:", rs.scalar())
    rs = conn.execute(text("SELECT universe_name, COUNT(*) as n FROM universe_tickers GROUP BY universe_name ORDER BY universe_name"))
    print("\nUniverse tickers:")
    for row in rs:
        print("  {:30s} -> {} tickers".format(row[0], row[1]))
    rs = conn.execute(text("SELECT MIN(trade_date), MAX(trade_date) FROM daily_prices"))
    r = rs.fetchone()
    print("\nDate range: {} -> {}".format(r[0], r[1]))
