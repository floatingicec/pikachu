# -*- coding: utf-8 -*-
"""Non-destructive migration: archive MariaDB ``minute_prices`` into partitioned Parquet.

Preserves all existing rows in MariaDB ``minute_prices`` so UI tabs continue to
work seamlessly, adds optional metadata columns (``bar_size``, ``timezone``,
``available_at``) if missing, and writes Hive-partitioned Parquet files under
``<raw_root>/intraday/bars/bar_size=<bar_size>/symbol=<SYM>/year=<YYYY>/month=<MM>/part-0.parquet``.

Usage:
    python scripts/migrate_minute_prices_to_parquet.py
    python scripts/migrate_minute_prices_to_parquet.py --bar-size 15m --timezone Asia/Singapore
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import pandas as pd
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.data.access.bootstrap import build_default_components
from src.data.access.storage.intraday_parquet import (
    IntradayBarStore,
    ensure_minute_prices_columns,
    normalize_bar_size,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Export MariaDB minute_prices to partitioned Parquet.")
    parser.add_argument("--bar-size", default="15m", help="Bar size partition label (default: 15m).")
    parser.add_argument("--timezone", default="Asia/Singapore", help="Timezone of legacy naive trade_time values.")
    parser.add_argument("--source", default="bloomberg", help="Source label for migrated rows.")
    parser.add_argument("--skip-alter", action="store_true", help="Skip adding metadata columns to MariaDB.")
    args = parser.parse_args()

    bar_size = normalize_bar_size(args.bar_size)
    comps = build_default_components()
    engine = comps.datasets._repository._engine
    store = IntradayBarStore()

    if not args.skip_alter:
        added = ensure_minute_prices_columns(engine)
        if added:
            print(f"Added metadata columns to MariaDB minute_prices: {added}")
        else:
            print("MariaDB minute_prices metadata columns already present.")

    with engine.connect() as conn:
        syms = [
            r[0]
            for r in conn.execute(text("SELECT DISTINCT symbol FROM minute_prices ORDER BY symbol")).fetchall()
        ]
        sql_rows = conn.execute(text("SELECT COUNT(*) FROM minute_prices")).scalar() or 0
        print(f"Found {sql_rows:,} rows across {len(syms)} symbols in MariaDB minute_prices.")

        total_written = 0
        total_parts = 0
        for sym in syms:
            df = pd.read_sql(
                text(
                    """
                    SELECT trade_time, open_price, high_price, low_price, close_price, volume
                    FROM minute_prices
                    WHERE symbol = :sym
                    ORDER BY trade_time
                    """
                ),
                conn,
                params={"sym": sym},
            )
            if df.empty:
                continue
            # Legacy backfill sets available_at = trade_time (explicitly tagged as bloomberg).
            avail = pd.to_datetime(df["trade_time"]).dt.tz_localize(
                args.timezone, ambiguous="NaT", nonexistent="shift_forward"
            ).dt.tz_convert("UTC")
            df["available_at"] = avail
            res = store.write_bars(
                sym,
                df,
                bar_size=bar_size,
                tz_name=args.timezone,
                source=args.source,
            )
            total_written += res["rows_written"]
            total_parts += res["partitions"]
            print(f"  {sym:18s}: {res['rows_written']:6,} bars -> {res['partitions']} partitions")

    print("\n=== Parquet Store Summary ===")
    for entry in store.summary():
        print(f"  {entry}")
    print(f"Total written: {total_written:,} rows across {total_parts} partitions (MariaDB rows={sql_rows:,}).")
    print(f"Parquet root: {store.root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
