import os
import sys

# Add project to path
sys.path.insert(0, 'U:/PythonN')

if "DB_PASSWORD" not in os.environ:
    os.environ["DB_PASSWORD"] = ""
if "DB_USER" not in os.environ:
    os.environ["DB_USER"] = ""
os.environ["DB_SERVER"] = "nas-cy"
os.environ["DB_PORT"] = "3307"

from src.data.s_sql import engine
from sqlalchemy import text

with engine.connect() as conn:
    # Find LLM-related tables
    result = conn.execute(text("SHOW TABLES LIKE '%llm%'"))
    tables = [row[0] for row in result]

    if not tables:
        # Try alternative names
        result = conn.execute(text("SHOW TABLES LIKE '%api%log%'"))
        tables = [row[0] for row in result]

    print("Tables found:", tables)

    for tbl in tables:
        count_result = conn.execute(
            text(f"SELECT COUNT(*) FROM `{tbl}` WHERE created_at >= NOW() - INTERVAL 24 HOUR")
        )
        count = count_result.fetchone()[0]
        print(f"Requests in last 24h from {tbl}: {count}")

        # Also show total
        total_result = conn.execute(text(f"SELECT COUNT(*) FROM `{tbl}`"))
        total = total_result.fetchone()[0]
        print(f"Total requests in {tbl}: {total}")
