import pandas as pd
import glob, os

print("=== Checking data/market/ directory ===")
market_files = glob.glob("data/market/*.*")
print(f"data/market files count: {len(market_files)}")
rates_csvs = [f for f in market_files if any(k in os.path.basename(f) for k in ["USGG", "USGGBE", "USSW", "SOFR", "EUSA", "INSO", "GINB", "SORA", "KRW", "IR_"])]
print("Rates CSVs/Excel in data/market:", rates_csvs)

print("\n=== Checking all symbols in daily_prices ===")
df_p = pd.read_parquet("data/parquet/daily_prices.parquet")
symbols = sorted(df_p["symbol"].dropna().unique())
for s in symbols:
    if "Index" in s or "Govt" in s or "Curncy" in s or "IR" in s or "SW" in s or "GB" in s or "BE" in s:
        print(s)
