"""
verify_curve_registry.py — BQL live-verifier for LATAM/CEEMEA curve YCSW tickers.

For every YCSW index in the LATAM and CEEMEA research files, this script
queries Bloomberg Query Language to confirm the curve exists and has at least
one member. Only verified entries are written to `verified_curves.json`.

This is the gatekeeper: no ticker reaches the database unless it passes BQL.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

DEFAULT_LATAM = PROJECT_ROOT / "config" / "data" / "latam_curves.json"
DEFAULT_CEEMEA = PROJECT_ROOT / "config" / "data" / "ceemea_curves.json"
DEFAULT_AUDIT = PROJECT_ROOT / "config" / "data" / "verified_curves.json"


def _extract_records(research_file: Path) -> List[Tuple[str, str, str, str, str, str]]:
    """Yield (region, country, currency, ycsw_ticker, fx_pair, market) tuples from a research file."""
    if not research_file.exists():
        return []
    payload = json.loads(research_file.read_text())
    region = next(iter(payload.keys()))
    out: List[Tuple[str, str, str, str, str, str]] = []
    for country, attrs in payload[region].items():
        currency = country.split(" ")[0]
        ycsw = attrs.get("IRS_Curve", "")
        fx = attrs.get("FX_Pair", "")
        market = attrs.get("Market", "OFFSHORE")
        out.append((region, country, currency, ycsw, fx, market))
    return out


def verify_curves(
    research_files: List[Path],
    bql: Any = None,
) -> Tuple[List[dict], List[Tuple[str, str]]]:
    """Return (verified_records, failed_tickers)."""
    verified: List[dict] = []
    failed: List[Tuple[str, str]] = []

    for research_file in research_files:
        for record in _extract_records(research_file):
            region, country, currency, ycsw, fx, market = record
            if bql is None:
                failed.append((country, ycsw))
                continue

            try:
                df = bql.get(ycsw, ["NAME", "CURVE_TENOR_RATES"])
            except Exception:
                failed.append((country, ycsw))
                continue

            if df is None or df.empty or "value" not in df.columns:
                failed.append((country, ycsw))
                continue

            if len(df) < 1:
                failed.append((country, ycsw))
                continue

            verified.append({
                "region": region,
                "country": country,
                "currency": currency,
                "IRS_Curve": ycsw,
                "FX_Pair": fx,
                "type": market,
                "verified_at": datetime.utcnow().isoformat(timespec="seconds"),
            })

    return verified, failed


def write_verified_curves(records: List[dict], audit_path: Path) -> None:
    payload = {
        "_meta": {
            "generated_by": "verify_curve_registry.py",
            "generated_at": datetime.utcnow().isoformat(timespec="seconds"),
            "total_verified": len(records),
        },
        "curves": records,
    }
    audit_path.write_text(json.dumps(payload, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--latam", type=Path, default=DEFAULT_LATAM)
    parser.add_argument("--ceemea", type=Path, default=DEFAULT_CEEMEA)
    parser.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    parser.add_argument("--offline", action="store_true",
                        help="Skip BQL verification (CI dry-run only)")
    args = parser.parse_args()

    bql = None
    if not args.offline:
        try:
            from src.core.api_bloomberg import get_bql_query
            bql = get_bql_query()
        except Exception as e:
            print(f"FATAL: could not connect to Bloomberg: {e}")
            return 1

    research_files = [args.latam, args.ceemea]
    verified, failed = verify_curves(research_files, bql=bql)

    print(f"Verified: {len(verified)}")
    for v in verified:
        print(f"  [OK]  {v['country']:<28} {v['IRS_Curve']}")
    print(f"Failed:  {len(failed)}")
    for country, ycsw in failed:
        print(f"  [BAD] {country:<28} {ycsw}")

    if failed and not args.offline:
        print("\nRefusing to write audit file: BQL verification did not pass for all tickers.")
        print("Remove failing entries from the research JSON files, then re-run.")
        return 1

    write_verified_curves(verified, args.audit)
    print(f"\nAudit written to {args.audit}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
