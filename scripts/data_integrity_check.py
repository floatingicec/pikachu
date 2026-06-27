"""
data_integrity_check.py — Standalone data integrity audit for the datahub.

Runs six checks against the universe configuration, the curve registry, the
database state, and the FX forward/vol engine. Prints a single report and
exits with code 0 (all PASS/WARN) or 1 (any FAIL).

Usage:
    C:\\Users\\carso\\anaconda3\\envs\\antig\\python.exe scripts/data_integrity_check.py
"""
from __future__ import annotations

import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import List, Literal

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

Status = Literal["PASS", "FAIL", "WARN"]


@dataclass
class CheckResult:
    """One integrity check outcome."""
    name: str
    status: Status
    details: List[str] = field(default_factory=list)


class Report:
    """Collects CheckResults and prints a final summary table."""

    def __init__(self) -> None:
        self.results: List[CheckResult] = []

    def add(self, result: CheckResult) -> None:
        self.results.append(result)

    def exit_code(self) -> int:
        return 1 if any(r.status == "FAIL" for r in self.results) else 0

    def print(self) -> None:
        today = date.today().isoformat()
        print(f"\nDATA INTEGRITY CHECK REPORT — {today}")
        print("=" * 70)
        header = f"{'#':<3} {'CHECK':<40} {'STATUS':<7} DETAILS"
        print(header)
        print("-" * 70)
        for i, r in enumerate(self.results, start=1):
            detail = "; ".join(r.details) if r.details else ""
            print(f"{i:<3} {r.name:<40} {r.status:<7} {detail}")
        print("=" * 70)

    def print_summary(self) -> None:
        print(self.summary_line())

    def summary_line(self) -> str:
        n_pass = sum(1 for r in self.results if r.status == "PASS")
        n_warn = sum(1 for r in self.results if r.status == "WARN")
        n_fail = sum(1 for r in self.results if r.status == "FAIL")
        return f"Summary: {n_pass} PASS, {n_warn} WARN, {n_fail} FAIL → exit code {self.exit_code()}"


def main() -> int:
    """Stub entry point — will be filled in by later tasks."""
    rep = Report()
    rep.print()
    rep.print_summary()
    return rep.exit_code()


if __name__ == "__main__":
    sys.exit(main())
