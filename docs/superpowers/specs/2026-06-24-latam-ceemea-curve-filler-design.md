# Verified LATAM/CEEMEA Curve & Ticker Filler

## Purpose

The current `curve_objects` table in the `pikachu_v2` database contains 20 Asia/Europe/Oceania curves but is **missing LATAM (Latin America) and CEEMEA (Central/Eastern Europe, Middle East, Africa) interest-rate curves**. This means the dashboard's `Curve Browser` cannot display yield-curve data for these regions.

The earlier mistake that introduced hallucinated tickers (e.g. `JYYS2 Curncy`) demonstrated that blind ticker guessing produces invalid Bloomberg references. This design prevents that by enforcing a **BQL live verification step** before any ticker is allowed to enter the configuration.

## Architecture

A three-layer verification model that separates intent (research file), validation (BQL live check), and persistence (SQL table). No ticker reaches SQL unless it has been confirmed valid by Bloomberg Query Language at runtime.

```
config/data/{latam,ceemea}_curves.json      ← Research: "what we believe"
                ↓
scripts/verify_curve_registry.py            ← Validation: BQL confirms it exists
                ↓
config/data/verified_curves.json            ← Audit: only verified entries
                ↓
scripts/populate_verified_curves.py         ← Persistence: SQL insert (idempotent)
                ↓
SQL: curve_objects table                    ← Truth: "what's loaded"
```

## Components

### 1. `config/data/latam_curves.json`
Country → curve mapping mirroring the existing `asia_curves.json` shape.

Schema:
```json
{
  "LATAM_MACRO_CURVES": {
    "BRL (Brazil)": {
      "IRS_Curve": "YCSW0XXX Index",
      "FX_Pair": "USDBRL",
      "Market": "OFFSHORE"
    }
  }
}
```

Countries to include (initial scope):
* **BRL** Brazil
* **MXN** Mexico
* **CLP** Chile
* **COP** Colombia
* **PEN** Peru
* **ARS** Argentina

### 2. `config/data/ceemea_curves.json`
Same shape as LATAM, covering:
* **CZK** Czech Republic
* **PLN** Poland
* **HUF** Hungary
* **ZAR** South Africa
* **TRY** Turkey
* **ILS** Israel
* **RON** Romania

### 3. `scripts/verify_curve_registry.py`
BQL live-checker. For each YCSW index in both files:
1. Connects to Bloomberg via `get_bql_query()` from `src.core.api_bloomberg`.
2. Executes `get(NAME, CURVE_TENOR_RATES) for(YCSW0XXX Index)`.
3. Asserts that `CURVE_TENOR_RATES` returns ≥ 1 tenor.
4. Writes a JSON audit log to `config/data/verified_curves.json` containing only the entries that passed.
5. Exits 0 (all verified) or 1 (any failed) — script does **not** proceed with population on failure.

CLI flag: `--offline` skips BQL and trusts the JSON (used only for CI dry-runs).

### 4. `scripts/populate_verified_curves.py`
Idempotent loader. Reads `verified_curves.json`, fetches the latest snapshot for each curve via `bw.bulkref()`, and upserts into `curve_objects` keyed on `(curve_id, as_of_date, source)`. Uses parameterized queries.

Curve ID resolution: matches the `currency` and `type` fields in `curve_registry.json` against the new LATAM/CEEMEA entries. If a curve is not yet registered, the loader adds it to `curve_registry.json` before inserting.

### 5. Tests
* `tests/test_verify_curve_registry.py`: mocks BQL, asserts pass/fail paths.
* `tests/test_populate_verified_curves.py`: mocks DB + BQL, asserts SQL is parameterized and idempotent.

## Data Flow

1. User edits the two JSON research files.
2. User runs `python scripts/verify_curve_registry.py`.
3. Verifier writes `verified_curves.json` and exits 0.
4. User runs `python scripts/populate_verified_curves.py`.
5. Loader upserts the verified curves into `curve_objects`.
6. Dashboard's `Curve Browser` automatically shows the new curves (no code change needed).

## Error Handling

| Failure | Behavior |
|---|---|
| BQL offline | Verifier exits 1 with reason; population is not invoked |
| YCSW ticker has no members | Verifier flags it; ticker is excluded from `verified_curves.json` |
| Duplicate (curve_id, as_of_date, source) | Loader skips via `ON DUPLICATE KEY UPDATE` |
| Invalid JSON in any research file | Hard fail with parser line number |
| Missing `curve_registry.json` entry | Loader auto-adds before populating |

## Testing & Validation

* `pytest tests/test_verify_curve_registry.py tests/test_populate_verified_curves.py` must pass on every change.
* Manual end-to-end run with BQL online must produce:
  * `config/data/verified_curves.json` containing only tickers Bloomberg confirmed.
  * `SELECT COUNT(*) FROM curve_objects WHERE curve_key IN ('BRL-OIS', 'MXN-3m', ...)` returns ≥ 1.
* Dashboard Curve Browser sidebar must show the new countries after a refresh.

## Anti-Hallucination Safeguards

* The verifier **never trusts a ticker that BQL has not confirmed** in the same run.
* Tickers that fail verification are excluded from `verified_curves.json` — the loader never sees them.
* Tests assert that bad tickers are rejected, not silently passed through.
* Code review must flag any addition to the JSON files that lacks a corresponding passing verifier run.
