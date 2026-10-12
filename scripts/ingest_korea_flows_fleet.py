import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data.korea_flows.sync import sync_korea_flows
from src.data.korea_flows.cache import KOREA_FLOWS_DB
import duckdb

print("=== Ingesting Korea Market Flows (KRX, KOFIA, SEIBRO) ===")
res = sync_korea_flows(force=True)
print(f"Sync result: {res}")

print("\n=== Verification ===")
con = duckdb.connect(str(KOREA_FLOWS_DB), read_only=True)
for t in ["krx_investor_flows", "kofia_retail_flows", "seibro_outbound_flows"]:
    cnt = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    min_d = con.execute(f"SELECT MIN(CAST(date AS VARCHAR)) FROM {t}").fetchone()[0]
    max_d = con.execute(f"SELECT MAX(CAST(date AS VARCHAR)) FROM {t}").fetchone()[0]
    print(f"Table {t:22s}: {cnt:3d} rows, range: {min_d} to {max_d}")
con.close()
