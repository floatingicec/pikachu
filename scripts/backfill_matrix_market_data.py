"""Idempotent Real-Data Bloomberg Backfill Script for the Strategy Matrix engine."""

from __future__ import annotations

import argparse
from datetime import date, timedelta
import logging
from pathlib import Path
import socket
import sys
from typing import Any, Sequence

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import pandas as pd
import sqlalchemy as sa

from src.data import unified_dao
from src.data.access.types import AccessPolicy

logger = logging.getLogger(__name__)


BACKFILL_TARGETS: dict[str, list[str]] = {
    "fx_2w_vols": [
        "USDJPYV2W Curncy",
        "GBPUSDV2W Curncy",
        "USDCNHV2W Curncy",
        "USDKRWV2W Curncy",
        "AUDUSDV2W Curncy",
        "USDCADV2W Curncy",
        "USDCHFV2W Curncy",
    ],
    "fx_smile_wings": [
        "USDKRW25B1M Curncy",
        "USDKRW25B3M Curncy",
        "USDJPY10R1M Curncy",
        "USDJPY10B1M Curncy",
        "GBPUSD10R1M Curncy",
        "GBPUSD10B1M Curncy",
        "USDCNH10R1M Curncy",
        "USDCNH10B1M Curncy",
    ],
    "rates_curves": [
        "BPSWS2 Curncy",
        "BPSWS3 Curncy",
        "BPSWS7 Curncy",
        "BPSWS30 Curncy",
        "ADSW2 Curncy",
        "ADSW5 Curncy",
        "ADSW10 Curncy",
        "JYSOA2 Curncy",
        "JYSOA5 Curncy",
        "JYSOA10 Curncy",
        "SDSOA2 Curncy",
        "SDSOA5 Curncy",
        "SDSOA10 Curncy",
    ],
}


def _is_port_open(host: str = "127.0.0.1", port: int = 8194, timeout: float = 0.2) -> bool:
    """Non-blocking TCP socket probe to verify Bloomberg Desktop API availability."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, ConnectionRefusedError, TimeoutError):
        return False


def _extract_engine(dao_client: Any) -> Any:
    """Safely obtain SQLAlchemy engine from UnifiedDAO components or client attributes."""
    if hasattr(dao_client, "engine") and dao_client.engine is not None:
        return dao_client.engine
    try:
        comps = dao_client._get_components()
        if hasattr(comps, "query") and hasattr(comps.query, "_canonical_store"):
            return getattr(comps.query._canonical_store, "engine", None)
        if hasattr(comps, "admin") and hasattr(comps.admin, "_store"):
            return getattr(comps.admin._store, "_engine", None)
    except Exception:
        pass
    return None


def _query_daily_prices_ranges(engine: Any, symbols: Sequence[str]) -> dict[str, tuple[date, date] | None]:
    """Query MIN(trade_date) and MAX(trade_date) per symbol from daily_prices table."""
    out: dict[str, tuple[date, date] | None] = {s: None for s in symbols}
    if not symbols or engine is None:
        return out
    try:
        placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
        stmt = sa.text(
            f"SELECT symbol, MIN(trade_date), MAX(trade_date) "
            f"FROM daily_prices WHERE symbol IN ({placeholders}) GROUP BY symbol"
        )
        params = {f"s{i}": sym for i, sym in enumerate(symbols)}
        with engine.connect() as conn:
            for row in conn.execute(stmt, params).fetchall():
                sym, min_d, max_d = row[0], row[1], row[2]
                d_min = pd.to_datetime(min_d).date() if pd.notna(min_d) else None
                d_max = pd.to_datetime(max_d).date() if pd.notna(max_d) else None
                if d_min is not None and d_max is not None:
                    out[sym] = (d_min, d_max)
    except Exception as exc:
        logger.warning("Failed querying daily_prices ranges via engine: %s", exc)
    return out


def _query_dao_history_ranges(
    dao_client: Any,
    symbols: Sequence[str],
    start: date,
    end: date,
) -> dict[str, tuple[date, date] | None]:
    """Fallback range discovery using dao_client.market.history."""
    out: dict[str, tuple[date, date] | None] = {s: None for s in symbols}
    if not hasattr(dao_client, "market") or not hasattr(dao_client.market, "history"):
        return out
    try:
        res = dao_client.market.history(
            symbols=tuple(symbols),
            start=start,
            end=end,
            fields=("close_price",),
            policy=AccessPolicy.ANALYSIS,
        )
        df = getattr(res, "data", None)
        if df is not None and not df.empty:
            for sym in symbols:
                series = df[sym] if sym in df.columns else None
                if series is not None and not series.dropna().empty:
                    valid_idx = series.dropna().index
                    min_idx, max_idx = valid_idx.min(), valid_idx.max()
                    d_min = pd.to_datetime(min_idx).date() if pd.notna(min_idx) else None
                    d_max = pd.to_datetime(max_idx).date() if pd.notna(max_idx) else None
                    if d_min is not None and d_max is not None:
                        out[sym] = (d_min, d_max)
    except Exception as exc:
        logger.warning("Failed querying history ranges via dao_client: %s", exc)
    return out


def discover_existing_ranges(
    symbols: Sequence[str],
    dao_client: Any = unified_dao,
    target_start: date | None = None,
    target_end: date | None = None,
) -> dict[str, tuple[date, date] | None]:
    """Discover min and max dates per symbol from database or DAO history."""
    if hasattr(dao_client, "available_ranges") and isinstance(dao_client.available_ranges, dict):
        out: dict[str, tuple[date, date] | None] = {}
        for s in symbols:
            rng = dao_client.available_ranges.get(s)
            if rng is not None:
                d_min = pd.to_datetime(rng[0]).date() if pd.notna(rng[0]) else None
                d_max = pd.to_datetime(rng[1]).date() if pd.notna(rng[1]) else None
                out[s] = (d_min, d_max) if (d_min and d_max) else None
            else:
                out[s] = None
        return out

    engine = _extract_engine(dao_client)
    if engine is not None:
        ranges = _query_daily_prices_ranges(engine, symbols)
        if any(v is not None for v in ranges.values()):
            return ranges

    q_start = target_start or date(2021, 1, 1)
    q_end = target_end or date.today()
    return _query_dao_history_ranges(dao_client, symbols, q_start, q_end)


def plan_backfill_windows(
    available_ranges: dict[str, tuple[date, date] | None],
    target_start: date,
    target_end: date,
) -> list[tuple[str, date, date]]:
    """Plan non-overlapping gap windows for missing series and incomplete date boundaries."""
    t_start = pd.to_datetime(target_start).date()
    t_end = pd.to_datetime(target_end).date()
    if t_start > t_end:
        return []

    planned: list[tuple[str, date, date]] = []
    tol = timedelta(days=2)
    step = timedelta(days=1)

    for sym, rng in available_ranges.items():
        if rng is None:
            planned.append((sym, t_start, t_end))
            continue
        min_d, max_d = rng
        d_min = pd.to_datetime(min_d).date() if pd.notna(min_d) else None
        d_max = pd.to_datetime(max_d).date() if pd.notna(max_d) else None
        if d_min is None or d_max is None:
            planned.append((sym, t_start, t_end))
            continue
        if d_min > t_start + tol:
            gap_end = d_min - step
            if gap_end >= t_start:
                planned.append((sym, t_start, min(gap_end, t_end)))
        if d_max < t_end - tol:
            gap_start = d_max + step
            if gap_start <= t_end:
                planned.append((sym, max(gap_start, t_start), t_end))

    return planned


def _execute_gap_ingest(
    dao_client: Any,
    sym: str,
    gap_start: date,
    gap_end: date,
) -> tuple[int, bool, str | None]:
    """Execute one gap backfill call against dao_client.market.history."""
    policy = AccessPolicy.INGEST
    try:
        res = dao_client.market.history(
            symbols=(sym,),
            start=gap_start,
            end=gap_end,
            policy=policy,
        )
        df = getattr(res, "data", None)
        rows = len(df) if df is not None and not df.empty else 0
        return rows, rows > 0, None
    except Exception as exc:
        logger.warning("DAO history gap ingest failed for %s (%s to %s): %s", sym, gap_start, gap_end, exc)
        return 0, False, str(exc)


def _run_live_backfill(
    dao_client: Any,
    planned: list[tuple[str, date, date]],
    summary: dict[str, Any],
) -> dict[str, Any]:
    """Execute planned backfill windows against upstream provider."""
    ingested_rows = 0
    failed_symbols: list[str] = []
    results: dict[str, Any] = {}

    for sym, gap_start, gap_end in planned:
        rows, ok, err = _execute_gap_ingest(dao_client, sym, gap_start, gap_end)
        if ok:
            ingested_rows += rows
            results[sym] = {"status": "SUCCESS", "rows": rows}
        else:
            failed_symbols.append(sym)
            results[sym] = {"status": "FAILED", "rows": 0, "error": err}

    summary.update({
        "ingested_rows": ingested_rows,
        "failed_symbols": failed_symbols,
        "results": results,
        "status": "COMPLETED" if not failed_symbols else ("PARTIAL" if ingested_rows > 0 else "FAILED"),
    })
    return summary


def run_backfill(
    dry_run: bool = False,
    target_start: date = date(2021, 1, 1),
    target_end: date | None = None,
    dao_client: Any = unified_dao,
) -> dict[str, Any]:
    """Idempotently plan and optionally backfill real Bloomberg data for the Strategy Matrix."""
    effective_end = target_end if target_end is not None else date.today()
    all_symbols = [s for group in BACKFILL_TARGETS.values() for s in group]
    ranges = discover_existing_ranges(all_symbols, dao_client=dao_client, target_start=target_start, target_end=effective_end)
    planned = plan_backfill_windows(ranges, target_start=target_start, target_end=effective_end)

    summary: dict[str, Any] = {
        "dry_run": dry_run,
        "target_start": target_start,
        "target_end": effective_end,
        "planned_windows": planned,
        "total_windows": len(planned),
        "symbols_targeted": len(all_symbols),
        "available_ranges": ranges,
        "status": "DRY_RUN" if dry_run else "PENDING",
    }
    if dry_run:
        return summary

    is_real_dao = dao_client is unified_dao
    if is_real_dao and not _is_port_open(port=8194):
        logger.warning("Bloomberg port 8194 offline: 0 rows ingested (upstream Bloomberg Terminal offline).")
        summary.update({
            "ingested_rows": 0,
            "failed_symbols": [s for s, _, _ in planned],
            "status": "OFFLINE",
            "message": "Bloomberg port 8194 offline/unavailable",
            "results": {},
        })
        return summary

    return _run_live_backfill(dao_client, planned, summary)


def main() -> int:
    """CLI runner for the Bloomberg market data backfill script."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Backfill Strategy Matrix market data from Bloomberg.")
    parser.add_argument("--dry-run", action="store_true", help="Plan windows without calling upstream.")
    parser.add_argument("--start", type=str, default="2021-01-01", help="Target start date (YYYY-MM-DD).")
    parser.add_argument("--end", type=str, default=None, help="Target end date (YYYY-MM-DD).")
    args = parser.parse_args()

    s_date = date.fromisoformat(args.start)
    e_date = date.fromisoformat(args.end) if args.end else date.today()
    print(f"=== Strategy Matrix Bloomberg Backfill (dry_run={args.dry_run}) ===")
    print(f"Target Window: {s_date} -> {e_date}")

    res = run_backfill(dry_run=args.dry_run, target_start=s_date, target_end=e_date, dao_client=unified_dao)
    print(f"Status: {res['status']}")
    print(f"Total planned windows: {res['total_windows']}")
    for sym, w_start, w_end in res["planned_windows"][:10]:
        print(f"  - {sym}: {w_start} -> {w_end}")
    if res["total_windows"] > 10:
        print(f"  ... and {res['total_windows'] - 10} more windows")

    if not args.dry_run:
        print(f"Ingested rows: {res.get('ingested_rows', 0)}")
        if res.get("status") == "OFFLINE":
            print(f"Note: {res.get('message', 'Bloomberg offline')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
