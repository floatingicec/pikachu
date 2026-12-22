"""
CLI Entrypoint for Institutional Research Harvester Fleet.
Coordinates discovering and downloading research PDFs across dealer portals
and auto-triggering the RAG ingestion pipeline with trace telemetry.
"""

import argparse
import json
import sys
from typing import List, Optional

from src.rag.ingestion.harvest_manager import HarvestManager


def build_parser() -> argparse.ArgumentParser:
    """Builds and returns command line argument parser for research harvesting."""
    parser = argparse.ArgumentParser(
        description="Institutional Research Harvester Fleet CLI"
    )
    parser.add_argument(
        "--portal",
        choices=["jpmm", "citi", "gs", "bnp", "db", "ms", "ubs", "vanda", "all"],
        default="all",
        help="Dealer portal to harvest ('jpmm', 'citi', 'gs', 'bnp', 'db', 'ms', 'ubs', 'vanda', or 'all', default: all)",
    )
    parser.add_argument(
        "--no-ingest",
        action="store_true",
        default=False,
        help="Disable automatic RAG pipeline ingestion after download",
    )
    parser.add_argument(
        "--max-reports",
        type=int,
        default=None,
        help="Maximum reports to download per portal (default: unlimited/configured limit)",
    )
    parser.add_argument(
        "--browser",
        choices=["chrome", "msedge"],
        default="chrome",
        help="Browser channel to use ('chrome' or 'msedge', default: chrome)",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        default=True,
        help="Run browser in headless mode (default: True)",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """CLI execution entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)

    auto_ingest = not args.no_ingest
    manager = HarvestManager()

    if args.portal == "all":
        print(f"[Harvest CLI] Running fleet harvest across all enabled portals...")
        result = manager.run_all(
            auto_ingest=auto_ingest,
            max_reports_per_portal=args.max_reports,
            headless=args.headless,
            browser_choice=args.browser,
        )
    else:
        print(f"[Harvest CLI] Running harvest for portal: {args.portal.upper()}...")
        result = manager.run_harvest(
            portal=args.portal,
            auto_ingest=auto_ingest,
            max_reports=args.max_reports,
            headless=args.headless,
            browser_choice=args.browser,
        )

    print("\n================ Harvest Execution Summary ================")
    print(json.dumps(result, indent=2, default=str))
    print("===========================================================\n")

    return 0 if result.get("status") in ("SUCCESS", "PARTIAL") else 1


if __name__ == "__main__":
    sys.exit(main())
