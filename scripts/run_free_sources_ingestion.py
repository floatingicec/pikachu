"""Governed CLI runner for the 9 Free External Data Sources (`free.*`) via UnifiedDAO."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.data import unified_dao  # noqa: E402
from src.data.access import RefreshRequest  # noqa: E402
from src.data.access.free_sources import FREE_DATASET_IDS  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run governed DAO refresh for free external data sources.")
    parser.add_argument(
        "--datasets",
        nargs="*",
        default=list(FREE_DATASET_IDS),
        help="Subset of free.* dataset IDs to refresh (defaults to all 9).",
    )
    parser.add_argument(
        "--symbols",
        nargs="*",
        default=None,
        help="Optional custom symbol/series/slug list applied to each requested dataset.",
    )
    parser.add_argument("--json-out", type=str, default=None, help="Optional JSON report path.")
    args = parser.parse_args(argv)

    summary: list[dict[str, object]] = []
    for ds in args.datasets:
        req = RefreshRequest(dataset_id=ds, symbols=tuple(args.symbols or ()), force=True)
        res = unified_dao.admin.refresh(req)
        entry = {
            "dataset_id": res.dataset_id,
            "status": res.status,
            "records_updated": res.records_updated,
            "message": res.message,
            "started_at": res.started_at.isoformat() if res.started_at else None,
            "completed_at": res.completed_at.isoformat() if res.completed_at else None,
        }
        summary.append(entry)
        print(f"[{res.status:11s}] {ds:18s} rows={res.records_updated:>8,} | {res.message}")

    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
