"""Standalone Low-CPU Smart DAO v2 Sync Worker & CLI.

Runs independently of ``pikachu_dash.py`` (or alongside it with
``PIKACHU_DAO_WATCHDOG_ENABLED=0``) to keep Hot-Set symbols, OIS/IRS/Sovereign
curves, and CB policy snapshots fresh with near-zero idle CPU.

Usage:
    python scripts/dao_sync_worker.py --status
    python scripts/dao_sync_worker.py --once
    python scripts/dao_sync_worker.py --drain-swr
    python scripts/dao_sync_worker.py --close ASIA
    python scripts/dao_sync_worker.py --daemon --interval 60
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _resolve_sync_engine():
    """Retrieve the configured SmartDAOSyncEngine from the Unified DAO graph."""
    from src.data import unified_dao

    adm = unified_dao.admin._get_admin() if hasattr(unified_dao.admin, "_get_admin") else unified_dao.admin
    wd = getattr(adm, "_watchdog", None)
    engine = getattr(wd, "_smart_sync", None) if wd is not None else None
    if engine is None:
        raise RuntimeError(
            "SmartDAOSyncEngine is disabled or unavailable (check PIKACHU_DAO_SMART_SYNC_ENABLED)."
        )
    return engine


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Pikachu Smart DAO v2 Sync Worker")
    p.add_argument("--status", action="store_true", help="Print Smart DAO telemetry JSON and exit.")
    p.add_argument("--once", action="store_true", help="Run one smart tick (SWR drain + due close windows).")
    p.add_argument("--drain-swr", action="store_true", help="Drain pending Stale-While-Revalidate queue once.")
    p.add_argument("--close", type=str, default=None, help="Force a specific close window (ASIA, EUROPE, US, WEEKLY_COT).")
    p.add_argument("--refresh-views", action="store_true", help="Recompute and persist Pillar B materialized analytics views.")
    p.add_argument("--refresh-risk", action="store_true", help="Compute and persist Pillar C daily portfolio risk_metrics.")
    p.add_argument("--daemon", action="store_true", help="Run low-CPU background loop waking every --interval seconds.")
    p.add_argument("--interval", type=float, default=60.0, help="Sleep seconds between lightweight ticks in --daemon mode.")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.refresh_views or args.refresh_risk:
        out: dict = {}
        if args.refresh_views:
            from src.data.access.materialized_views import refresh_materialized_views
            out["materialized_views"] = refresh_materialized_views()
        if args.refresh_risk:
            from src.risk.portfolio_risk_ledger import refresh_all_portfolio_risk_metrics
            out["risk_ledger"] = refresh_all_portfolio_risk_metrics()
        print(json.dumps(out, indent=2, default=str))
        return 0
    engine = _resolve_sync_engine()

    if args.close:
        out = engine.run_due_close_windows(force_window=args.close)
        print(json.dumps(out, indent=2, default=str))
        return 0
    if args.drain_swr:
        out = engine.drain_swr_queue()
        print(json.dumps(out, indent=2, default=str))
        return 0
    if args.once:
        out = engine.tick()
        print(json.dumps(out, indent=2, default=str))
        return 0
    if args.daemon:
        sleep_s = max(10.0, float(args.interval))
        print(f"Smart DAO v2 daemon started (tick interval={sleep_s:.0f}s)...", flush=True)
        try:
            while True:
                res = engine.tick()
                if res.get("status") != "IDLE":
                    print(json.dumps(res, default=str), flush=True)
                time.sleep(sleep_s)
        except KeyboardInterrupt:
            print("Smart DAO v2 daemon stopped.", flush=True)
            return 0

    print(json.dumps(engine.status_snapshot(), indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
