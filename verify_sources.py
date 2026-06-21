import sys
sys.path.insert(0, 'U:/PythonN')
from sqlalchemy import create_engine, text
engine = create_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')
with engine.connect() as conn:
    rs = conn.execute(text("SELECT COUNT(*), COUNT(DISTINCT symbol) FROM daily_prices"))
    print("Total rows / unique symbols:", rs.fetchone())
    rs = conn.execute(text("SELECT source, COUNT(*) FROM daily_prices GROUP BY source"))
    print("\nRows by source:")
    for r in rs:
        print("  {:<15s} {:,}".format(r[0] or 'NULL', r[1]))
    rs = conn.execute(text("""SELECT symbol, COUNT(*) as n, MIN(trade_date), MAX(trade_date)
                              FROM daily_prices
                              WHERE source = 'WIND'
                              GROUP BY symbol ORDER BY symbol"""))
    print("\nWind-sourced symbols:")
    for r in rs:
        print("  {:<28s} {:>5} rows  {} to {}".format(r[0], r[1], r[2], r[3]))
