import duckdb
import glob

for db_path in glob.glob('*.duckdb'):
    print(f"=== {db_path} ===")
    try:
        conn = duckdb.connect(db_path)
        tables = conn.execute("SHOW TABLES").fetchall()
        print("Tables:", [t[0] for t in tables])
        for t in tables:
            tname = t[0]
            try:
                cols = conn.execute(f"DESCRIBE {tname}").fetchall()
                print(f"  {tname} columns:", [c[0] for c in cols])
                count = conn.execute(f"SELECT COUNT(*) FROM {tname}").fetchone()[0]
                print(f"  {tname} row count:", count)
            except Exception as ex:
                print(f"  Error reading {tname}: {ex}")
        conn.close()
    except Exception as e:
        print("Error:", e)
