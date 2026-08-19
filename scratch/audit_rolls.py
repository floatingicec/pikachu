import sys, os
sys.path.insert(0, os.path.abspath("."))
import pandas as pd
from src.data import dao

print("=== Checking Available Roll & Forward Data in DAO ===")
try:
    fwd_res = dao.datasets.load("fx_forwards.snapshot", filters={"pair": "USDKRW"})
    print("fx_forwards.snapshot USDKRW rows:", len(fwd_res.data) if fwd_res.data is not None else 0)
    if fwd_res.data is not None and not fwd_res.data.empty:
        print(fwd_res.data.head(3))
except Exception as e:
    print("fx_forwards.snapshot check:", e)

try:
    carry_res = dao.datasets.load("analytics.fx_carry.history", filters={"start_date": "2026-01-01"})
    print("\nanalytics.fx_carry.history rows:", len(carry_res.data) if carry_res.data is not None else 0)
    if carry_res.data is not None and not carry_res.data.empty:
        print(carry_res.data.tail(3))
except Exception as e:
    print("analytics.fx_carry.history check:", e)

try:
    ndf_res = dao.market.history(symbols=("USDKRW1M Curncy", "KWN+1M Curncy", "KRW Curncy"), start="2026-05-01", end="2026-08-15")
    print("\nMarket History NDF/Outrights rows:", len(ndf_res.data) if ndf_res.data is not None else 0)
    if ndf_res.data is not None and not ndf_res.data.empty:
        print(ndf_res.data.tail(3))
except Exception as e:
    print("Market History NDF check:", e)
