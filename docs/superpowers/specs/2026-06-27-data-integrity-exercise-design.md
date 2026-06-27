# Data Integrity Exercise — Design

**Date:** 2026-06-27
**Status:** Draft for review
**Author:** Lead Orchestrator (brainstorming session with user)

---

## Goal

A standalone audit script that answers six specific data-integrity questions
about the datahub, the universe configuration, the curve registry, the FX
forward engine, and the database state. Output is a single human-readable
report plus a non-zero exit code when any check fails.

The exercise covers **25 countries** — the 12 in `asia_curves.json` + the 6 in
`latam_curves.json` + the 7 in `ceemea_curves.json` — and mirrors the 25
USD-pairs in `src/pricing/fx_carry_tickers.FX_TICKERS`.

---

## Architecture

A single script `scripts/data_integrity_check.py` with:

- A `CheckResult` dataclass: `name: str`, `status: Literal["PASS","FAIL","WARN"]`, `details: list[str]`
- A `Report` collector holding a list of `CheckResult`s with a `print()` method
- One function per check. Each function:
  1. Loads whatever config/DB data it needs
  2. Returns **one** `CheckResult`
  3. Never prints — the `Report` handles all output
- `main()` calls all checks, prints the report, exits `0` if all `PASS`/`WARN`, `1` if any `FAIL`

No external network calls beyond what the project already does (SQL via
sqlalchemy, Bloomberg via `src.core.api_bloomberg`).

---

## The six checks

### Check 1 — Universe membership (25 currencies)

For each of the 25 countries in the curve configs, assert its Curncy ticker
(e.g. `BRL Curncy`) appears in **at least one** universe in
`config/data/universes.json`.

- **PASS** — all 25 found
- **FAIL** — list missing tickers

The Curncy ticker is derived from the country label, e.g. `BRL (Brazil)` →
`BRL Curncy`.

### Check 2 — Universe tickers valid

For each ticker in each existing universe, query `bdp(ticker, "NAME")` and
assert the response is non-empty (Bloomberg recognizes the security).

- **PASS** — all universe tickers recognized
- **WARN** — ticker returns no NAME (might be intentionally inactive)

### Check 3 — DB persistence (`daily_prices`)

For each of the 25 countries, assert the corresponding FX Curncy ticker has
at least one row in `daily_prices` within the last 30 days.

- **PASS** — all 25 have recent data
- **FAIL** — list tickers with no recent rows

### Check 4 — Default IRS curve per country

For each of the 25 countries, assert `curve_objects` has at least one row
with the country's YCSW ticker and `source='bql_verified'`.

- **PASS** — all 25 have a verified curve
- **FAIL** — list countries without a verified curve (e.g. ARS today, since
  it has no data and the loader skipped it)

### Check 5 — FX forwards saved

For each of the 25 country pairs (e.g. `USDBRL`), query `fx_forwards` and
assert at least 5 distinct tenors are present and the latest row is within
30 days.

- **PASS** — all 25 pairs have ≥5 tenors and recent data
- **FAIL** — list failing pairs and reasons

### Check 6 — Asian FX forward/vol engine smoke test (12 countries)

For each of the 12 Asian country pairs, instantiate
`ForwardScanner(ccy_pair=pair)` from `src.strategies.fwdscanner` and call
`run_analysis()`. Assert it returns a non-empty DataFrame.

- **PASS** — all 12 Asian pairs return data
- **FAIL** — list pairs that errored or returned empty

---

## Data flow

```
main()
  └─> runs each check in order
        ├─ check_universe_membership    → reads curve configs + universes.json
        ├─ check_universe_tickers_valid → reads universes.json + Bloomberg
        ├─ check_db_persistence         → SQL (daily_prices)
        ├─ check_default_irs_curve      → SQL (curve_objects)
        ├─ check_fx_forwards_saved      → SQL (fx_forwards)
        └─ check_asian_engine_runs      → ForwardScanner → Bloomberg + SQL
  └─> Report.print()         → formatted table to stdout
  └─> sys.exit(0 or 1)
```

Each check is self-contained — no shared state, no mutation. If check 1
fails, checks 2–6 still run so the operator gets a complete report.

---

## Output format

A single table printed to stdout:

```
DATA INTEGRITY CHECK REPORT — 2026-06-27
══════════════════════════════════════════════════════════════════════
#  CHECK                              STATUS   DETAILS
──────────────────────────────────────────────────────────────────────
1  Universe membership (25 ccy)        PASS     25/25 currencies in ≥1 universe
2  Universe tickers valid              WARN     2 tickers return no NAME
3  DB persistence (daily_prices)       FAIL     BRL, ARS: no rows in last 30d
4  Default IRS curve (25 ccy)          FAIL     ARS: no bql_verified row
5  FX forwards saved (25 pairs)        PASS     25/25 have ≥5 tenors
6  Asian FX engine smoke test (12)     PASS     12/12 return data
══════════════════════════════════════════════════════════════════════
Summary: 4 PASS, 1 WARN, 2 FAIL → exit code 1
```

---

## Error handling

- **Bloomberg or SQL unreachable** at script start → print a clear error and
  exit with code 2 (do not run any checks).
- **A check raises an exception** → that check's result becomes `FAIL` with
  the exception message; other checks still run.
- **Bloomberg returns empty for one ticker** in check 2 → that ticker is
  `WARN`, not `FAIL` (it might be intentionally inactive).

---

## Out of scope (explicit non-goals)

- No automated tests for the script itself in this iteration. The script IS
  the test — it is meant to be run by a human. If we want CI later, we can
  extract checks into a package and add pytest wrappers.
- No mutation of any config file, DB row, or dashboard state. The script
  is read-only.
- No remediation. If a check fails, the report tells the operator what to
  fix; the script does not attempt to fix it.
- No CI integration. The script is invoked manually by the operator.

---

## Key files

- `config/data/universes.json` — read for checks 1 and 2
- `config/data/asia_curves.json`, `latam_curves.json`, `ceemea_curves.json` —
  read for the 25-country authoritative set used in checks 1, 3, 4, 5, 6
- `src/strategies/fwdscanner.py` — used in check 6
- `src/core/api_bloomberg.py` — Bloomberg access for checks 2 and 6
- `src/core/cfg_base.py` — `sql_string` for DB access in checks 3, 4, 5

---

## Open questions

None. The scope, output format, and check definitions are settled.

---

## Implementation notes

The implementation will use these existing helpers (no new infrastructure):

- **Loading curve configs:** `json.loads(Path("config/data/asia_curves.json").read_text())` — same pattern as `extract_curve_registry.py`
- **Loading universes:** same `json.loads` on `config/data/universes.json`
- **Curncy ticker derivation:** `country.split(" ")[0] + " Curncy"` — same pattern used in `verify_curve_registry.py`
- **Bloomberg NAME query:** `src.core.api_bloomberg.bdp(ticker, "NAME")` (used by `vol_analyzer.py` and others)
- **ForwardScanner:** `from src.strategies.fwdscanner import ForwardScanner` then `ForwardScanner(ccy_pair=pair).run_analysis()`
- **SQL access:** `sqlalchemy.create_engine(f"{sql_string}pikachu_v2", pool_pre_ping=True)` + `text(...)` queries against `daily_prices`, `curve_objects`, `fx_forwards`

Constants used by multiple checks:
- `RECENCY_DAYS = 30`
- `MIN_FORWARD_TENORS = 5`
