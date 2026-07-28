import glob
import os
import duckdb

conn = duckdb.connect()
files = glob.glob('cache/tickers/*.parquet')
print(f"Scanning {len(files)} parquet files for column names containing 'USOSFR10'...")
found = []
for f in files:
    try:
        cols = conn.execute(f"DESCRIBE SELECT * FROM '{f}'").fetchall()
        col_names = [c[0] for c in cols]
        for cn in col_names:
            if 'USOSFR10' in cn or 'USOSFR' in cn:
                found.append((os.path.basename(f), cn))
    except Exception as e:
        pass
conn.close()

print("Found columns:")
for f, cn in found:
    print(f"  File: {f}, Column: {cn}")
