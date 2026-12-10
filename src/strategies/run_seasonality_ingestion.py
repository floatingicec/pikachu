"""
Batch ingestion script for Seasonality Briefing Data Mart.
Scans configured universes across 7, 14, and 30 day windows and caches
active/upcoming seasonal signals for instant UI briefing availability.
"""
import os
import sys
from pathlib import Path

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pandas as pd
from src.dash_app.utils import _load_universes
from src.strategies.seasonality_scanner import SeasonalityScanner

def run_ingestion():
    scanner = SeasonalityScanner()
    universes = _load_universes()
    print("Universes available:", list(universes.keys()) if universes else [])

    all_tickers = []
    for uni, tickers in (universes or {}).items():
        for t in tickers:
            if not t.startswith("[custom]") and t not in all_tickers:
                all_tickers.append(t)

    if not all_tickers:
        all_tickers = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "SPX", "GOLD"]

    print(f"Executing seasonality scan for {len(all_tickers)} tickers on windows [7, 14, 30]d...")
    df = scanner.scan_market(all_tickers, [7, 14, 30], min_hit_rate=0.55, min_years=2)

    cache_dir = Path("data/cache_parquet")
    cache_dir.mkdir(parents=True, exist_ok=True)
    out_file = cache_dir / "seasonality_scanner_results.parquet"

    if df is not None and not df.empty:
        df.to_parquet(out_file)
        print(f"Successfully generated Data Mart cache: {out_file} ({len(df)} signals)")
        print(df[["Ticker", "Dir", "window_days", "Hit%", "Sharpe", "Status"]].head(10))
    else:
        print("No seasonal signals met the criteria.")

if __name__ == "__main__":
    run_ingestion()
