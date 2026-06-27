import sys
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Literal

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from scripts.data_integrity_check import CheckResult, Report  # noqa: E402

Status = Literal["PASS", "FAIL", "WARN"]


def test_check_result_creation() -> None:
    r = CheckResult(name="x", status="PASS", details=["ok"])
    assert r.name == "x"
    assert r.status == "PASS"
    assert r.details == ["ok"]


def test_report_exit_code_all_pass() -> None:
    rep = Report()
    rep.add(CheckResult("a", "PASS", []))
    rep.add(CheckResult("b", "PASS", []))
    assert rep.exit_code() == 0


def test_report_exit_code_with_warn() -> None:
    rep = Report()
    rep.add(CheckResult("a", "PASS", []))
    rep.add(CheckResult("b", "WARN", ["x"]))
    assert rep.exit_code() == 0  # WARN does not fail


def test_report_exit_code_with_fail() -> None:
    rep = Report()
    rep.add(CheckResult("a", "PASS", []))
    rep.add(CheckResult("b", "FAIL", ["y"]))
    assert rep.exit_code() == 1


def test_report_print_includes_all_checks(capsys) -> None:
    rep = Report()
    rep.add(CheckResult("Check A", "PASS", ["detail a"]))
    rep.add(CheckResult("Check B", "FAIL", ["detail b"]))
    rep.print()
    out = capsys.readouterr().out
    assert "Check A" in out
    assert "Check B" in out
    assert "PASS" in out
    assert "FAIL" in out


def test_report_summary_counts() -> None:
    rep = Report()
    rep.add(CheckResult("a", "PASS", []))
    rep.add(CheckResult("b", "PASS", []))
    rep.add(CheckResult("c", "WARN", []))
    rep.add(CheckResult("d", "FAIL", []))
    rep.print_summary()
    out_lines = rep.summary_line()
    assert "2 PASS" in out_lines
    assert "1 WARN" in out_lines
    assert "1 FAIL" in out_lines
