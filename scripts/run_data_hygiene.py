"""One-time / periodic canonical data hygiene script (dry-run by default).

Safely cleans verified data anomalies in ``pikachu_v2``:
1. Strips genuinely corrupt futures-price-as-rate points (>50 or <-5 on non-Basis
   curves, e.g. ``EUR-3m`` 2026-07-10 having ``97.395..97.285``) while leaving
   valid XCCY Basis/CCS curves untouched.
2. Marks open ``MISSING_EXPECTED_OBSERVATION`` alerts for non-daily monthly/quarterly
   macro symbols (e.g. ``ACPMTRNY Index``) as resolved in ``data_quality_issues``.

Usage:
    python scripts/run_data_hygiene.py          # dry-run audit only
    python scripts/run_data_hygiene.py --apply  # apply verified cleanups
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

from sqlalchemy import text

_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _audit_corrupt_curves(conn: Any, apply: bool) -> list[dict[str, Any]]:
    from src.data.access.smart_sync import validate_curve_tenor_rates

    rows = conn.execute(
        text(
            "SELECT c.id, c.curve_key, c.curve_type, c.as_of_date, c.tenor_rates "
            "FROM curve_objects c "
            "JOIN (SELECT curve_key, MAX(as_of_date) mx FROM curve_objects GROUP BY curve_key) m "
            "  ON c.curve_key = m.curve_key AND c.as_of_date = m.mx"
        )
    ).fetchall()
    actions: list[dict[str, Any]] = []
    for cid, ck, ctype, dt_val, raw_json in rows:
        parsed = json.loads(raw_json) if isinstance(raw_json, str) else (raw_json or {})
        if not isinstance(parsed, dict):
            continue
        clean, dropped = validate_curve_tenor_rates(parsed, curve_type=str(ctype or ""))
        if not dropped:
            continue
        actions.append({
            "id": int(cid), "curve_key": str(ck), "curve_type": str(ctype or ""),
            "as_of_date": str(dt_val), "dropped": dropped, "remaining_tenors": len(clean),
        })
        if apply and clean:
            conn.execute(
                text("UPDATE curve_objects SET tenor_rates = :tr WHERE id = :cid"),
                {"tr": json.dumps(clean, allow_nan=False), "cid": int(cid)},
            )
    return actions


def _resolve_non_daily_macro_alerts(conn: Any, apply: bool) -> dict[str, Any]:
    from src.data.access.watchdog import is_non_daily_symbol

    rows = conn.execute(
        text(
            "SELECT issue_id, symbols_json FROM data_quality_issues "
            "WHERE resolved_at IS NULL AND code = 'MISSING_EXPECTED_OBSERVATION'"
        )
    ).fetchall()
    targets: list[str] = []
    matched_syms: list[str] = []
    for issue_id, sym_json in rows:
        try:
            syms = json.loads(str(sym_json or "[]"))
        except Exception:
            syms = []
        if syms and all(is_non_daily_symbol(str(s)) for s in syms):
            targets.append(str(issue_id))
            matched_syms.extend(str(s) for s in syms)
    if apply and targets:
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")
        for iid in targets:
            conn.execute(
                text("UPDATE data_quality_issues SET resolved_at = :ts WHERE issue_id = :iid"),
                {"ts": now_str, "iid": iid},
            )
    return {"matched_open_alerts": len(targets), "symbols": sorted(set(matched_syms))}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Pikachu Canonical Data Hygiene Utility")
    p.add_argument("--apply", action="store_true", help="Apply verified cleanups (default is dry-run).")
    args = p.parse_args(argv)
    from src.data import dao

    with dao.canonical_transaction() as conn:
        curves = _audit_corrupt_curves(conn, apply=args.apply)
        alerts = _resolve_non_daily_macro_alerts(conn, apply=args.apply)
    report = {"mode": "APPLY" if args.apply else "DRY_RUN", "corrupt_curves": curves, "non_daily_alerts": alerts}
    print(json.dumps(report, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
