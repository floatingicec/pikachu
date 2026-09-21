import sqlite3
import os

# Database path (inferred from previous file listing)
db_path = r'C:\Users\carso\AppData\Local\OpenAI\Codex\.runtime\unified_data\dashboard.sqlite'
# Make sure the directory exists
os.makedirs(os.path.dirname(db_path), exist_ok=True)

conn = sqlite3.connect(db_path)
cursor = conn.cursor()

# Define the missing table
create_sql = """
CREATE TABLE IF NOT EXISTS daily_prices (
    symbol TEXT,
    field TEXT,
    trade_date DATE,
    open_price REAL,
    high_price REAL,
    low_price REAL,
    close_price REAL,
    sett_price REAL,
    volume REAL,
    dataset_version TEXT,
    provider_timestamp DATETIME,
    available_at DATETIME,
    ingested_at DATETIME,
    is_manual_override INTEGER
);
"""

cursor.execute(create_sql)
conn.commit()
print("Table 'daily_prices' verified/created.")
conn.close()