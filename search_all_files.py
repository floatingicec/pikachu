import os
import glob
import pandas as pd
import duckdb

# Search for USOSFR10 in text files
print("Searching for USOSFR10 in files...")
for root, dirs, files in os.walk('.'):
    # Skip virtual env and hidden dirs
    dirs[:] = [d for d in dirs if not d.startswith('.')]
    for file in files:
        path = os.path.join(root, file)
        # Check text files
        if file.endswith(('.py', '.json', '.md', '.txt', '.csv')):
            try:
                with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                    content = f.read()
                    if 'USOSFR10' in content:
                        print(f"  [Text] Found in: {path}")
            except Exception:
                pass
        # Check parquet files
        elif file.endswith('.parquet'):
            try:
                # Open with duckdb and check column names
                conn = duckdb.connect()
                cols = conn.execute(f"DESCRIBE SELECT * FROM '{path}'").fetchall()
                col_names = [c[0] for c in cols]
                if any('USOSFR10' in cn for cn in col_names):
                    print(f"  [Parquet Column] Found in: {path}")
                conn.close()
            except Exception:
                pass
print("Search complete.")
