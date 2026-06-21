import time
import pandas as pd
import numpy as np
from sqlalchemy import create_engine, text

# Create an in-memory SQLite database
engine = create_engine("sqlite:///:memory:")

print("Generating 100,000 rows of dummy market data...")
dates = pd.date_range("2020-01-01", periods=100000, freq="min")
df_dummy = pd.DataFrame({
    "datetime": dates,
    "open_price": np.random.uniform(100, 200, 100000),
    "high_price": np.random.uniform(100, 200, 100000),
    "low_price": np.random.uniform(100, 200, 100000),
    "close_price": np.random.uniform(100, 200, 100000),
    "volume": np.random.randint(1000, 10000, 100000)
})

# Insert into SQLite
df_dummy.to_sql("daily_prices", engine, index=False)

query = text("SELECT * FROM daily_prices")

print("\n--- Benchmarking ---")

# Method 1: pd.read_sql (Old Way)
t0 = time.time()
with engine.connect() as conn:
    df1 = pd.read_sql(query, conn)
t1 = time.time()
time_read_sql = t1 - t0
print(f"Old Way (pd.read_sql):           {time_read_sql:.4f} seconds | shape: {df1.shape}")

# Method 2: fetchall + DataFrame (New Way)
t0 = time.time()
with engine.connect() as conn:
    res = conn.execute(query)
    df2 = pd.DataFrame(res.fetchall(), columns=res.keys())
t1 = time.time()
time_fetchall = t1 - t0
print(f"New Way (fetchall + DataFrame):  {time_fetchall:.4f} seconds | shape: {df2.shape}")

speedup = time_read_sql / time_fetchall
print(f"\nSpeed Improvement: {speedup:.2f}x faster")
engine.dispose()
