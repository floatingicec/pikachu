import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine
import json

ENGINE_PIKA = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')

print("=== ALL CURVE_OBJECTS LATEST SHORT RATES ===")
with ENGINE_PIKA.connect() as conn:
    rows = conn.execute(text("""
        SELECT currency, curve_type, bbg_ticker, as_of_date, tenor_rates
        FROM curve_objects
        WHERE (currency, curve_type, as_of_date) IN (
            SELECT currency, curve_type, MAX(as_of_date)
            FROM curve_objects
            GROUP BY currency, curve_type
        )
        ORDER BY currency, curve_type
    """)).fetchall()
    for r in rows:
        rates = json.loads(r[4]) if isinstance(r[4], str) else r[4]
        # find shortest tenor rate
        short_keys = [k for k in ['ON', '1W', '1M', '2M', '3M', '6M', '1Y', '12M', '2Y'] if k in rates]
        short_summary = {k: rates[k] for k in short_keys[:4]}
        print(f"  {r[0]:4s} | {r[1]:12s} ({r[2]:16s}) on {r[3]}: {short_summary}")

print("\n=== FX FORWARD IMPLIED 1M & 3M SHORT RATES (vs USD 3.63%) ===")
# CIP: (F - S)/S * (360/30) = r_base - r_quote
with ENGINE_PIKA.connect() as conn:
    rows = conn.execute(text("""
        SELECT pair, tenor, spot_rate, forward_points, forward_rate, val_date
        FROM riskv.fx_forwards
        WHERE (pair, tenor, val_date) IN (
            SELECT pair, tenor, MAX(val_date)
            FROM riskv.fx_forwards
            WHERE tenor IN ('1M', '3M')
            GROUP BY pair, tenor
        )
        ORDER BY pair, tenor
    """)).fetchall()
    for r in rows:
        pair, tenor, spot, fwd_pts, outright, dt = r
        days = 30 if tenor == '1M' else 90
        # Implied differential
        if spot and spot > 0 and outright:
            diff = ((outright - spot) / spot) * (360 / days) * 100
            print(f"  {pair:7s} {tenor:2s} on {dt}: Spot={spot:.4f}, Outright={outright:.4f} -> Ann. Diff={diff:+.2f}%")
