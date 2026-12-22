# -*- coding: utf-8 -*-
"""Delta-refresh canonical MariaDB ``minute_prices`` intraday FX bars from Bloomberg.

Usage:
    python scripts/sync_intraday_minute_prices.py
    python scripts/sync_intraday_minute_prices.py --symbols "EURUSD Curncy,USDJPY Curncy" --days 30
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.analytics.engines.fx_microstructure_engine import (
    DEFAULT_INTRADAY_FX_SYMBOLS,
    refresh_intraday_minute_prices,
)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description="Delta-sync 15m FX intraday bars into MariaDB minute_prices.")
    parser.add_argument("--symbols", type=str, default="", help="Comma-separated Bloomberg symbols (defaults to full FX universe).")
    parser.add_argument("--barsize", type=int, default=15, help="Intraday bar size in minutes (default: 15).")
    parser.add_argument("--days", type=int, default=30, help="Default backfill window in days for new symbols.")
    args = parser.parse_args()

    symbols = (
        [s.strip() for s in args.symbols.split(",") if s.strip()]
        if args.symbols.strip()
        else list(DEFAULT_INTRADAY_FX_SYMBOLS)
    )
    res = refresh_intraday_minute_prices(
        symbols,
        barsize=args.barsize,
        default_backfill_days=args.days,
        force=True,
    )
    print(f"Intraday sync finished: {res['updated_rows']:,} bars upserted across {len(res['symbols'])} symbols.")
    for sym, cnt in sorted(res["symbols"].items()):
        print(f"  {sym:16s}: {cnt:,} bars")
    if res["errors"]:
        print("Errors:")
        for sym, err in sorted(res["errors"].items()):
            print(f"  {sym:16s}: {err}")
    return 0 if res["updated_rows"] > 0 or not res["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
