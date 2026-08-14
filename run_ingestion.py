import sys
import os
import json
from pathlib import Path
sys.path.insert(0, r"u:\PythonN")

import argparse
import traceback
import pandas as pd
from src.data import dao
from src.data.access import RefreshRequest

DATASETS = [
    "market.daily_prices",
    "macro.indicators",
    "pricing.swaption_vol_cube",
    "curves.ir_curves",
    "bonds.issuance.calendar",
    "commodity.futures_curves",
    "analytics.fx_carry.history",
    "equity.korea.flows",
]

def load_universe_symbols() -> tuple[str, ...]:
    for candidate in (Path("json/universes.json"), Path("config/data/universes.json")):
        if candidate.is_file():
            try:
                with open(candidate, "r", encoding="utf-8") as f:
                    u_data = json.load(f)
                collected = []
                for group_syms in u_data.values():
                    if isinstance(group_syms, list):
                        collected.extend(group_syms)
                return tuple(dict.fromkeys(collected))
            except Exception:
                pass
    return ()

def main():
    parser = argparse.ArgumentParser(description="Institutional Market Data Ingestion & Refresh Utility")
    parser.add_argument("--file", type=str, help="Path to CSV/Excel file to ingest into canonical store")
    parser.add_argument("--dataset", type=str, help="Specific dataset ID to refresh")
    parser.add_argument("--symbols", type=str, help="Comma-separated symbols to refresh")
    parser.add_argument("--force", action="store_true", help="Force refresh bypassing SLA cache")
    args = parser.parse_args()

    if args.file:
        print(f"=== Ingesting Market Data File: {args.file} ===")
        if not os.path.exists(args.file):
            print(f"Error: File not found: {args.file}")
            sys.exit(1)
        try:
            df = pd.read_csv(args.file) if args.file.endswith(".csv") else pd.read_excel(args.file)
            print(f"Loaded {len(df)} rows from {args.file}.")
            # Write to canonical market store if columns match
            if {"symbol", "trade_date"}.issubset(df.columns):
                store = dao._get_components().query._canonical_store
                from src.data.access.storage.base import CanonicalBatch
                from src.data.access.requests import HistoryRequest
                from datetime import date
                symbols = tuple(df["symbol"].unique())
                req = HistoryRequest(symbols=symbols, start=date(2020, 1, 1), end=date.today())
                batch = CanonicalBatch(
                    request=req,
                    frame=df,
                    source="file_ingest",
                    contract_version=1,
                    dataset_version=f"file_ingest_{int(pd.Timestamp.now().timestamp())}",
                )
                store.publish_version(batch)
                print(f"Successfully published {len(df)} rows to canonical store for {len(symbols)} symbols.")
        except Exception as e:
            print(f"Error ingesting file {args.file}: {e}")
            traceback.print_exc(limit=3)
        return

    universe_symbols = tuple(args.symbols.split(",")) if args.symbols else load_universe_symbols()
    target_datasets = [args.dataset] if args.dataset else DATASETS
    for ds in target_datasets:
        print(f"=== Refreshing Dataset: {ds} ===")
        try:
            syms = universe_symbols if ds in {"market.daily_prices", "pikachu_v2.daily_prices"} else ()
            res = dao.admin.refresh(RefreshRequest(dataset_id=ds, symbols=syms, force=args.force or True))
            print(f"Status: {getattr(res, 'status', 'COMPLETED')}")
            if hasattr(res, 'message') and res.message:
                print(f"  Message: {res.message}")
        except Exception as e:
            print(f"Exception while refreshing {ds}: {e}")
            traceback.print_exc(limit=3)
        print("\n")

if __name__ == '__main__':
    main()
