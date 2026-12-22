"""
CLI Entrypoint for Teaching Portal Navigation Recipes.
Launches headed Chrome, passively records redacted XHR feeds and PDF downloads while
the analyst navigates to a portal's research feed and downloads 1-2 PDFs, then compiles
and saves ``config/harvester_recipes/<portal>.yaml``.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from src.rag.ingestion.harvesters.session_recorder import teach_portal_navigation


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Record portal navigation and compile a deterministic harvester recipe YAML"
    )
    parser.add_argument(
        "--portal",
        choices=["jpmm", "citi", "gs", "bnp", "db", "ms", "ubs", "vanda"],
        required=True,
        help="Target dealer portal to teach",
    )
    parser.add_argument(
        "--browser",
        choices=["chrome", "msedge"],
        default="chrome",
        help="Browser channel to launch (default: chrome)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=300,
        help="Max recording window in seconds before auto-closing (default: 300)",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    print(f"\n[Teach Mode] Launching {args.browser.upper()} for {args.portal.upper()}...")
    print("Navigate to the research feed, download 1-2 PDFs, then close the browser window.\n")
    result = teach_portal_navigation(
        portal=args.portal,
        browser_choice=args.browser,
        timeout_seconds=args.timeout,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
