from src.data import dao
from datetime import date

ticker = "USDSRI10Y Curncy"
try:
    print(f"Probing {ticker}...")
    res = dao.market.history(symbols=(ticker,), start=date(2026, 8, 25), end=date(2026, 8, 25), fields=('close_price',))
    print("Result:", res)
    if not res.data.empty:
        print("Success! Data found.")
    else:
        print("Result is empty.")
except Exception as e:
    print("Caught error:", e)
