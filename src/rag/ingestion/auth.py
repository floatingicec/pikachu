"""
CLI Entrypoint for Institutional Portal Authentication Bootstrap.
Launches interactive Chrome or Microsoft Edge browser window for manual credential entry,
detects successful MFA/SSO session redirects, and persists browser storage state.
"""

import argparse
import sys
from typing import List, Optional

from src.rag.ingestion.portal_auth import PortalAuthManager


def build_parser() -> argparse.ArgumentParser:
    """Builds and returns command line argument parser for portal authentication."""
    parser = argparse.ArgumentParser(
        description="Institutional Dealer Portal Authentication Bootstrap CLI"
    )
    parser.add_argument(
        "--portal",
        choices=["jpmm", "citi", "gs", "bnp", "db", "ms", "ubs", "vanda", "all"],
        required=True,
        help="Target dealer portal ('jpmm', 'citi', 'gs', 'bnp', 'db', 'ms', 'ubs', 'vanda', or 'all')",
    )
    parser.add_argument(
        "--browser",
        choices=["chrome", "msedge"],
        default="chrome",
        help="Browser channel to launch ('chrome' or 'msedge', default: chrome)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=300,
        help="Timeout in seconds for interactive user login (default: 300)",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """CLI execution entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)

    auth_mgr = PortalAuthManager()
    all_portals = ["jpmm", "citi", "gs", "bnp", "db", "ms", "ubs", "vanda"]
    portals = all_portals if args.portal == "all" else [args.portal]

    all_success = True
    for p in portals:
        print(f"\n==================================================")
        print(f"  Launching Interactive Login: {p.upper()} via {args.browser.upper()}")
        print(f"==================================================")
        print(f"Please log in and complete MFA in the browser window.")
        print(f"Timeout: {args.timeout}s\n")

        ok = auth_mgr.launch_interactive_login(
            portal=p,
            browser_choice=args.browser,
            timeout_seconds=args.timeout,
        )
        if ok:
            print(f"[SUCCESS] Session successfully authenticated and stored for {p.upper()}.\n")
        else:
            print(f"[FAILED] Authentication timed out or failed for {p.upper()}.\n")
            all_success = False

    return 0 if all_success else 1


if __name__ == "__main__":
    sys.exit(main())
