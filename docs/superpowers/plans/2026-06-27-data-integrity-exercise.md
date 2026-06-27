# Data Integrity Exercise Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `scripts/data_integrity_check.py` — a standalone audit script that runs six data-integrity checks against the datahub (universe membership, universe ticker validity, DB persistence, default IRS curve per country, FX forwards saved, Asian FX engine smoke test) and prints a single report.

**Architecture:** A single file with a `CheckResult` dataclass, a `Report` collector, and one function per check. Each check returns a `CheckResult`; `main()` orchestrates and prints. Pure-logic helpers (`Report`, country loader) are TDD'd; integration checks are verified by running the full script.

**Tech Stack:** Python 3.10, `sqlalchemy`, `pandas`, `src.core.api_bloomberg`, `src.strategies.fwdscanner`, `src.core.cfg_base`.

---

## File Structure

- **Create:** `scripts/data_integrity_check.py` — the audit script (~400 lines)
- **Create:** `tests/test_data_integrity_helpers.py` — unit tests for the pure-logic helpers

The script is the integration test. The unit-test file covers only the pieces that don't require Bloomberg or SQL.

---

## Task 1: Create the `CheckResult` and `Report` dataclasses with tests

**Files:**
- Create: `tests/test_data_integrity_helpers.py`
- Create: `scripts/data_integrity_check.py`

- [ ] **Step 1: Write the failing test for `CheckResult` and `Report`**

Create `tests/test_data_integrity_helpers.py` with the following content:

```python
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
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/test_data_integrity_helpers.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'scripts.data_integrity_check'`

- [ ] **Step 3: Implement the dataclasses in `scripts/data_integrity_check.py`**

Create `scripts/data_integrity_check.py` with this initial content (we'll add the rest of the script in later tasks):

```python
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
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/test_data_integrity_helpers.py -v`
Expected: PASS (6 tests)

- [ ] **Step 5: Commit**

```bash
git add scripts/data_integrity_check.py tests/test_data_integrity_helpers.py
git commit -m "feat(tools): add CheckResult/Report dataclasses for integrity audit"
```

---

## Task 2: Implement `load_authoritative_countries` with tests

**Files:**
- Modify: `scripts/data_integrity_check.py` — add `load_authoritative_countries`
- Modify: `tests/test_data_integrity_helpers.py` — add tests

- [ ] **Step 1: Add failing tests for the country loader**

Append to `tests/test_data_integrity_helpers.py`:

```python
from scripts.data_integrity_check import load_authoritative_countries  # noqa: E402


def _write_json(path: Path, payload: dict) -> None:
    import json
    path.write_text(json.dumps(payload))


def test_load_authoritative_countries_merges_three_regions(tmp_path: Path) -> None:
    asia = tmp_path / "asia.json"
    latam = tmp_path / "latam.json"
    ceemea = tmp_path / "ceemea.json"
    _write_json(asia, {"ASIA_MACRO_CURVES": {
        "CNH (Offshore China)": {"IRS_Curve": "YCSW0368 Index", "FX_Pair": "USDCNH", "Market": "OFFSHORE"},
    }})
    _write_json(latam, {"LATAM_MACRO_CURVES": {
        "BRL (Brazil)": {"IRS_Curve": "YCSW0387 Index", "FX_Pair": "USDBRL", "Market": "OFFSHORE"},
    }})
    _write_json(ceemea, {"CEEMEA_MACRO_CURVES": {
        "CZK (Czech Republic)": {"IRS_Curve": "YCSW0037 Index", "FX_Pair": "USDCZK", "Market": "OFFSHORE"},
    }})

    countries = load_authoritative_countries(
        asia_path=asia, latam_path=latam, ceemea_path=ceemea
    )
    assert len(countries) == 3
    ccys = {c["currency"] for c in countries}
    assert ccys == {"CNH", "BRL", "CZK"}
    brl = next(c for c in countries if c["currency"] == "BRL")
    assert brl["country"] == "BRL (Brazil)"
    assert brl["ycsw"] == "YCSW0387 Index"
    assert brl["fx_pair"] == "USDBRL"
    assert brl["region"] == "LATAM"
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/test_data_integrity_helpers.py::test_load_authoritative_countries_merges_three_regions -v`
Expected: FAIL with `ImportError: cannot import name 'load_authoritative_countries'`

- [ ] **Step 3: Implement `load_authoritative_countries`**

Add this to `scripts/data_integrity_check.py` (right above the `Report` class):

```python
import json


@dataclass
class CountryRecord:
    """One country's authoritative mapping derived from the curve configs."""
    region: str           # "ASIA" | "LATAM" | "CEEMEA"
    country: str          # e.g. "BRL (Brazil)"
    currency: str         # e.g. "BRL"
    curncy_ticker: str    # e.g. "BRL Curncy"
    fx_pair: str          # e.g. "USDBRL"
    ycsw: str             # e.g. "YCSW0387 Index"
    market: str           # e.g. "OFFSHORE" or "ONSHORE"


def _curncy_ticker(currency: str) -> str:
    return f"{currency} Curncy"


def _load_region(
    config_path: Path,
    group_key: str,
    region: str,
) -> List[CountryRecord]:
    if not config_path.exists():
        return []
    payload = json.loads(config_path.read_text())
    out: List[CountryRecord] = []
    for country, attrs in payload.get(group_key, {}).items():
        currency = country.split(" ")[0]
        out.append(
            CountryRecord(
                region=region,
                country=country,
                currency=currency,
                curncy_ticker=_curncy_ticker(currency),
                fx_pair=attrs.get("FX_Pair", ""),
                ycsw=attrs.get("IRS_Curve", ""),
                market=attrs.get("Market", "OFFSHORE"),
            )
        )
    return out


def load_authoritative_countries(
    asia_path: Path = PROJECT_ROOT / "config" / "data" / "asia_curves.json",
    latam_path: Path = PROJECT_ROOT / "config" / "data" / "latam_curves.json",
    ceemea_path: Path = PROJECT_ROOT / "config" / "data" / "ceemea_curves.json",
) -> List[CountryRecord]:
    """Merge the three regional curve configs into one list of 25 country records."""
    return (
        _load_region(asia_path, "ASIA_MACRO_CURVES", "ASIA")
        + _load_region(latam_path, "LATAM_MACRO_CURVES", "LATAM")
        + _load_region(ceemea_path, "CEEMEA_MACRO_CURVES", "CEEMEA")
    )
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/test_data_integrity_helpers.py -v`
Expected: PASS (7 tests)

- [ ] **Step 5: Commit**

```bash
git add scripts/data_integrity_check.py tests/test_data_integrity_helpers.py
git commit -m "feat(tools): add load_authoritative_countries helper"
```

---

## Task 3: Implement `check_universe_membership` (Check 1)

**Files:**
- Modify: `scripts/data_integrity_check.py` — add `check_universe_membership`

- [ ] **Step 1: Implement the check function**

Add this to `scripts/data_integrity_check.py` (below the `load_authoritative_countries` function):

```python
UNIVERSES_PATH = PROJECT_ROOT / "config" / "data" / "universes.json"


def _load_universes(path: Path = UNIVERSES_PATH) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def check_universe_membership(
    countries: List[CountryRecord] | None = None,
    universes_path: Path = UNIVERSES_PATH,
) -> CheckResult:
    """Check 1: every country's Curncy ticker is in at least one universe."""
    countries = countries or load_authoritative_countries()
    universes = _load_universes(universes_path)
    all_tickers = {t for tix in universes.values() for t in tix}
    missing = [c.curncy_ticker for c in countries if c.curncy_ticker not in all_tickers]
    if missing:
        return CheckResult(
            name="Universe membership (25 ccy)",
            status="FAIL",
            details=[f"missing in any universe: {', '.join(missing)}"],
        )
    return CheckResult(
        name="Universe membership (25 ccy)",
        status="PASS",
        details=[f"{len(countries)}/{len(countries)} currencies in ≥1 universe"],
    )
```

- [ ] **Step 2: Smoke-test by running a quick check**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -c "import sys; sys.path.insert(0, r'\\192.168.8.113\Prive\PythonN'); from scripts.data_integrity_check import check_universe_membership, Report; r = Report(); r.add(check_universe_membership()); r.print()"`
Expected: The function returns a `CheckResult` and the report shows either PASS or FAIL with the list of missing Curncy tickers (likely BRL, MXN, CLP, COP, PEN, ARS, CZK, PLN, HUF, ZAR, TRY, ILS, RON since none of these are currently in any universe).

- [ ] **Step 3: Commit**

```bash
git add scripts/data_integrity_check.py
git commit -m "feat(tools): add check_universe_membership"
```

---

## Task 4: Implement `check_universe_tickers_valid` (Check 2)

**Files:**
- Modify: `scripts/data_integrity_check.py` — add `check_universe_tickers_valid`

- [ ] **Step 1: Implement the check function**

Add this to `scripts/data_integrity_check.py`:

```python
def check_universe_tickers_valid(
    universes_path: Path = UNIVERSES_PATH,
) -> CheckResult:
    """Check 2: every ticker in every universe is recognized by Bloomberg."""
    universes = _load_universes(universes_path)
    all_tickers = sorted({t for tix in universes.values() for t in tix})
    if not all_tickers:
        return CheckResult(
            name="Universe tickers valid",
            status="WARN",
            details=["no tickers found in universes.json"],
        )

    try:
        from src.core.api_bloomberg import bdp
    except Exception as e:
        return CheckResult(
            name="Universe tickers valid",
            status="FAIL",
            details=[f"could not import api_bloomberg: {e}"],
        )

    unrecognized: List[str] = []
    for ticker in all_tickers:
        try:
            df = bdp(ticker, "NAME")
        except Exception as e:
            unrecognized.append(f"{ticker} (error: {e})")
            continue
        if df is None or df.empty:
            unrecognized.append(f"{ticker} (empty)")
            continue
        # bdp returns a DataFrame; check for a non-null NAME
        name_value = df.iloc[0, 0] if df.shape[0] > 0 else None
        if name_value is None or (isinstance(name_value, float) and pd.isna(name_value)):
            unrecognized.append(f"{ticker} (no NAME)")

    if unrecognized:
        return CheckResult(
            name="Universe tickers valid",
            status="WARN",
            details=[f"{len(unrecognized)} tickers unrecognized: {', '.join(unrecognized[:5])}"],
        )
    return CheckResult(
        name="Universe tickers valid",
        status="PASS",
        details=[f"{len(all_tickers)}/{len(all_tickers)} tickers recognized"],
    )
```

- [ ] **Step 2: Add `pandas` import if not present**

Ensure the top of `scripts/data_integrity_check.py` includes:

```python
import pandas as pd
```

Add it if missing.

- [ ] **Step 3: Smoke-test by running the check**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -c "import sys; sys.path.insert(0, r'\\192.168.8.113\Prive\PythonN'); from scripts.data_integrity_check import check_universe_tickers_valid, Report; r = Report(); r.add(check_universe_tickers_valid()); r.print()"`
Expected: CheckResult is returned, with status PASS or WARN depending on what `bdp` returns for each ticker.

- [ ] **Step 4: Commit**

```bash
git add scripts/data_integrity_check.py
git commit -m "feat(tools): add check_universe_tickers_valid"
```

---

## Task 5: Implement `check_db_persistence` (Check 3)

**Files:**
- Modify: `scripts/data_integrity_check.py` — add `check_db_persistence`

- [ ] **Step 1: Implement the check function**

Add this to `scripts/data_integrity_check.py`:

```python
RECENCY_DAYS = 30


def _make_engine():
    from sqlalchemy import create_engine
    from src.core.cfg_base import sql_string
    return create_engine(
        f"{sql_string}pikachu_v2",
        pool_pre_ping=True,
        pool_recycle=3600,
    )


def check_db_persistence(
    countries: List[CountryRecord] | None = None,
    recency_days: int = RECENCY_DAYS,
) -> CheckResult:
    """Check 3: each country's Curncy ticker has rows in daily_prices within `recency_days`."""
    countries = countries or load_authoritative_countries()
    engine = _make_engine()
    from sqlalchemy import text

    cutoff = (date.today() - pd.Timedelta(days=recency_days)).isoformat()
    stale: List[str] = []
    try:
        with engine.connect() as conn:
            for c in countries:
                row = conn.execute(
                    text(
                        "SELECT MAX(date) FROM daily_prices "
                        "WHERE ticker = :t AND date >= :cutoff"
                    ),
                    {"t": c.curncy_ticker, "cutoff": cutoff},
                ).fetchone()
                latest = row[0] if row else None
                if latest is None:
                    stale.append(f"{c.curncy_ticker} (no rows since {cutoff})")
    except Exception as e:
        return CheckResult(
            name=f"DB persistence (daily_prices, last {recency_days}d)",
            status="FAIL",
            details=[f"SQL error: {e}"],
        )

    if stale:
        return CheckResult(
            name=f"DB persistence (daily_prices, last {recency_days}d)",
            status="FAIL",
            details=[f"{len(stale)}/{len(countries)} stale: {', '.join(stale[:5])}"],
        )
    return CheckResult(
        name=f"DB persistence (daily_prices, last {recency_days}d)",
        status="PASS",
        details=[f"{len(countries)}/{len(countries)} currencies have recent data"],
    )
```

- [ ] **Step 2: Smoke-test by running the check**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -c "import sys; sys.path.insert(0, r'\\192.168.8.113\Prive\PythonN'); from scripts.data_integrity_check import check_db_persistence, Report; r = Report(); r.add(check_db_persistence()); r.print()"`
Expected: A CheckResult is returned. Likely FAIL since LATAM/CEEMEA currencies are not currently in `daily_prices`.

- [ ] **Step 3: Commit**

```bash
git add scripts/data_integrity_check.py
git commit -m "feat(tools): add check_db_persistence"
```

---

## Task 6: Implement `check_default_irs_curve` (Check 4)

**Files:**
- Modify: `scripts/data_integrity_check.py` — add `check_default_irs_curve`

- [ ] **Step 1: Implement the check function**

Add this to `scripts/data_integrity_check.py`:

```python
def check_default_irs_curve(
    countries: List[CountryRecord] | None = None,
) -> CheckResult:
    """Check 4: every country has at least one bql_verified row in curve_objects."""
    countries = countries or load_authoritative_countries()
    engine = _make_engine()
    from sqlalchemy import text

    missing: List[str] = []
    try:
        with engine.connect() as conn:
            for c in countries:
                row = conn.execute(
                    text(
                        "SELECT COUNT(*) FROM curve_objects "
                        "WHERE bbg_ticker = :t AND source = 'bql_verified'"
                    ),
                    {"t": c.ycsw},
                ).fetchone()
                count = row[0] if row else 0
                if count == 0:
                    missing.append(f"{c.currency} ({c.ycsw})")
    except Exception as e:
        return CheckResult(
            name="Default IRS curve (25 ccy)",
            status="FAIL",
            details=[f"SQL error: {e}"],
        )

    if missing:
        return CheckResult(
            name="Default IRS curve (25 ccy)",
            status="FAIL",
            details=[f"missing: {', '.join(missing)}"],
        )
    return CheckResult(
        name="Default IRS curve (25 ccy)",
        status="PASS",
        details=[f"{len(countries)}/{len(countries)} countries have a verified curve"],
    )
```

- [ ] **Step 2: Smoke-test by running the check**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -c "import sys; sys.path.insert(0, r'\\192.168.8.113\Prive\PythonN'); from scripts.data_integrity_check import check_default_irs_curve, Report; r = Report(); r.add(check_default_irs_curve()); r.print()"`
Expected: CheckResult with status FAIL listing ARS (the only country without data, per the previous loader run).

- [ ] **Step 3: Commit**

```bash
git add scripts/data_integrity_check.py
git commit -m "feat(tools): add check_default_irs_curve"
```

---

## Task 7: Implement `check_fx_forwards_saved` (Check 5)

**Files:**
- Modify: `scripts/data_integrity_check.py` — add `check_fx_forwards_saved`

- [ ] **Step 1: Implement the check function**

Add this to `scripts/data_integrity_check.py`:

```python
MIN_FORWARD_TENORS = 5


def check_fx_forwards_saved(
    countries: List[CountryRecord] | None = None,
    recency_days: int = RECENCY_DAYS,
    min_tenors: int = MIN_FORWARD_TENORS,
) -> CheckResult:
    """Check 5: each pair has ≥ min_tenors in fx_forwards and recent data."""
    countries = countries or load_authoritative_countries()
    engine = _make_engine()
    from sqlalchemy import text

    cutoff = (date.today() - pd.Timedelta(days=recency_days)).isoformat()
    failing: List[str] = []
    try:
        with engine.connect() as conn:
            for c in countries:
                rows = conn.execute(
                    text(
                        "SELECT tenor, MAX(val_date) AS latest "
                        "FROM fx_forwards WHERE pair = :p "
                        "GROUP BY tenor"
                    ),
                    {"p": c.fx_pair},
                ).fetchall()
                tenors = {r[0] for r in rows}
                latest_dates = [r[1] for r in rows if r[1] is not None]
                latest = max(latest_dates) if latest_dates else None
                reasons = []
                if len(tenors) < min_tenors:
                    reasons.append(f"only {len(tenors)} tenors")
                if latest is None or latest.isoformat() < cutoff:
                    reasons.append(f"latest={latest}")
                if reasons:
                    failing.append(f"{c.fx_pair} ({'; '.join(reasons)})")
    except Exception as e:
        return CheckResult(
            name=f"FX forwards saved (25 pairs, ≥{min_tenors} tenors)",
            status="FAIL",
            details=[f"SQL error: {e}"],
        )

    if failing:
        return CheckResult(
            name=f"FX forwards saved (25 pairs, ≥{min_tenors} tenors)",
            status="FAIL",
            details=[f"{len(failing)}/{len(countries)} failing: {', '.join(failing[:5])}"],
        )
    return CheckResult(
        name=f"FX forwards saved (25 pairs, ≥{min_tenors} tenors)",
        status="PASS",
        details=[f"{len(countries)}/{len(countries)} pairs have ≥{min_tenors} tenors and recent data"],
    )
```

- [ ] **Step 2: Smoke-test by running the check**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -c "import sys; sys.path.insert(0, r'\\192.168.8.113\Prive\PythonN'); from scripts.data_integrity_check import check_fx_forwards_saved, Report; r = Report(); r.add(check_fx_forwards_saved()); r.print()"`
Expected: A CheckResult with status PASS or FAIL depending on current DB state.

- [ ] **Step 3: Commit**

```bash
git add scripts/data_integrity_check.py
git commit -m "feat(tools): add check_fx_forwards_saved"
```

---

## Task 8: Implement `check_asian_engine_runs` (Check 6)

**Files:**
- Modify: `scripts/data_integrity_check.py` — add `check_asian_engine_runs`

- [ ] **Step 1: Implement the check function**

Add this to `scripts/data_integrity_check.py`:

```python
def check_asian_engine_runs(
    countries: List[CountryRecord] | None = None,
) -> CheckResult:
    """Check 6: ForwardScanner returns non-empty data for each Asian pair."""
    countries = countries or load_authoritative_countries()
    asian = [c for c in countries if c.region == "ASIA"]
    if not asian:
        return CheckResult(
            name="Asian FX engine smoke test",
            status="WARN",
            details=["no ASIA currencies in curve configs"],
        )

    try:
        from src.strategies.fwdscanner import ForwardScanner
    except Exception as e:
        return CheckResult(
            name="Asian FX engine smoke test",
            status="FAIL",
            details=[f"could not import ForwardScanner: {e}"],
        )

    failing: List[str] = []
    for c in asian:
        try:
            scanner = ForwardScanner(ccy_pair=c.fx_pair)
            df = scanner.run_analysis()
            if df is None or df.empty:
                failing.append(f"{c.fx_pair} (empty result)")
        except Exception as e:
            failing.append(f"{c.fx_pair} (error: {type(e).__name__}: {e})")

    if failing:
        return CheckResult(
            name="Asian FX engine smoke test",
            status="FAIL",
            details=[f"{len(failing)}/{len(asian)} failing: {', '.join(failing[:5])}"],
        )
    return CheckResult(
        name="Asian FX engine smoke test",
        status="PASS",
        details=[f"{len(asian)}/{len(asian)} Asian pairs return data"],
    )
```

- [ ] **Step 2: Smoke-test by running the check**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -c "import sys; sys.path.insert(0, r'\\192.168.8.113\Prive\PythonN'); from scripts.data_integrity_check import check_asian_engine_runs, Report; r = Report(); r.add(check_asian_engine_runs()); r.print()"`
Expected: A CheckResult, likely PASS or FAIL depending on whether ForwardScanner can connect to Bloomberg and produce data for each Asian pair.

- [ ] **Step 3: Commit**

```bash
git add scripts/data_integrity_check.py
git commit -m "feat(tools): add check_asian_engine_runs"
```

---

## Task 9: Wire up `main()` to run all six checks

**Files:**
- Modify: `scripts/data_integrity_check.py` — replace the stub `main()`

- [ ] **Step 1: Replace `main()` with the full orchestrator**

Find the existing `main()` in `scripts/data_integrity_check.py` and replace it with:

```python
ALL_CHECKS = [
    check_universe_membership,
    check_universe_tickers_valid,
    check_db_persistence,
    check_default_irs_curve,
    check_fx_forwards_saved,
    check_asian_engine_runs,
]


def main() -> int:
    """Run all six integrity checks and print the report."""
    countries = load_authoritative_countries()
    rep = Report()
    for check in ALL_CHECKS:
        try:
            result = check(countries=countries)
        except Exception as e:
            result = CheckResult(
                name=check.__name__.replace("check_", "").replace("_", " "),
                status="FAIL",
                details=[f"unhandled exception: {type(e).__name__}: {e}"],
            )
        rep.add(result)
    rep.print()
    rep.print_summary()
    return rep.exit_code()
```

- [ ] **Step 2: Run the full script end-to-end**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe scripts/data_integrity_check.py`
Expected: A formatted report listing all six checks with their statuses and details. Exit code is 0 if all PASS/WARN, 1 if any FAIL.

- [ ] **Step 3: Verify the unit tests still pass**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/test_data_integrity_helpers.py -v`
Expected: PASS (7 tests)

- [ ] **Step 4: Commit**

```bash
git add scripts/data_integrity_check.py
git commit -m "feat(tools): wire up main() to run all six integrity checks"
```

---

## Task 10: Run the full pipeline and commit any remaining changes

**Files:**
- Possibly modify: `scripts/data_integrity_check.py` — small output tweaks if needed

- [ ] **Step 1: Run the script one final time**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe scripts/data_integrity_check.py`
Expected: Report prints cleanly with all six checks.

- [ ] **Step 2: Run unit tests one final time**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/test_data_integrity_helpers.py -v`
Expected: PASS (7 tests)

- [ ] **Step 3: Commit any remaining changes**

```bash
git add scripts/data_integrity_check.py
git commit -m "feat(tools): finalize data integrity audit script" --allow-empty
```

(Use `--allow-empty` if there are no further changes; the message is just a marker.)

---

## Self-Review Checklist (for the engineer)

After completing all tasks, verify:

1. **Spec coverage:**
   - Check 1 (universe membership) → Task 3 ✓
   - Check 2 (universe tickers valid) → Task 4 ✓
   - Check 3 (DB persistence) → Task 5 ✓
   - Check 4 (default IRS curve) → Task 6 ✓
   - Check 5 (FX forwards saved) → Task 7 ✓
   - Check 6 (Asian engine smoke test) → Task 8 ✓
   - Report dataclass and formatting → Task 1 ✓
   - 25-country authoritative set → Task 2 ✓
   - Orchestrator and exit code → Task 9 ✓
   - End-to-end run → Task 10 ✓

2. **Placeholder scan:** No TBDs. Every step has exact file paths and exact code.

3. **Type consistency:** `CheckResult`, `Report`, `CountryRecord`, `load_authoritative_countries`, and the six `check_*` functions are used consistently across all tasks.
