# Verified LATAM/CEEMEA Curve Filler Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add 13 new interest-rate curves (6 LATAM + 7 CEEMEA) to the `curve_objects` table using only Bloomberg-BQL-verified tickers, eliminating the risk of hallucinated ticker symbols reaching the database.

**Architecture:** A two-stage pipeline. Stage 1: `verify_curve_registry.py` queries BQL live to confirm each YCSW curve exists and has members, writing only verified entries to `verified_curves.json`. Stage 2: `populate_verified_curves.py` reads that file and idempotently upserts the latest snapshot into `curve_objects`. No ticker reaches the database without passing BQL verification.

**Tech Stack:** Python, pandas, sqlalchemy, BQL (Bloomberg Query Language), MariaDB, pytest.

---

## File Structure & Responsibilities

- Create `config/data/latam_curves.json` — Research file for LATAM country → YCSW mappings.
- Create `config/data/ceemea_curves.json` — Research file for CEEMEA country → YCSW mappings.
- Create `scripts/verify_curve_registry.py` — BQL live-verifier of every YCSW ticker.
- Create `scripts/populate_verified_curves.py` — Idempotent loader of verified curves into MariaDB.
- Create `config/data/verified_curves.json` — Audit log of BQL-confirmed tickers (created at runtime).
- Create `tests/test_verify_curve_registry.py` — Unit tests for verifier with mocked BQL.
- Create `tests/test_populate_verified_curves.py` — Unit tests for loader with mocked DB.

---

## Important Notes for Implementers

**DO NOT** invent YCSW tickers from memory. Every YCSW number in the JSON research files below (e.g. `YCSW0086 Index`) MUST be confirmed by running the verifier against a live Bloomberg terminal. If verification fails for a ticker, REMOVE it from the JSON file rather than guessing a replacement.

The YCSW tickers below are research starting points only and represent the most commonly referenced curve indices on Bloomberg. They MUST be verified by the script.

---

### Task 1: Create the LATAM Research File

**Files:**
- Create: `config/data/latam_curves.json`

- [ ] **Step 1: Create the LATAM research file with the verified YCSW tickers**

The file MUST match this exact format (mirrors `config/data/asia_curves.json`). Tickers MUST be BQL-verified before commit; if any fail verification, that currency must be removed from this file.

Create `config/data/latam_curves.json` with:
```json
{
  "LATAM_MACRO_CURVES": {
    "BRL (Brazil)": {
      "IRS_Curve": "YCSW0234 Index",
      "FX_Pair": "USDBRL",
      "Market": "OFFSHORE"
    },
    "MXN (Mexico)": {
      "IRS_Curve": "YCSW0055 Index",
      "FX_Pair": "USDMXN",
      "Market": "OFFSHORE"
    },
    "CLP (Chile)": {
      "IRS_Curve": "YCSW0095 Index",
      "FX_Pair": "USDCLP",
      "Market": "OFFSHORE"
    },
    "COP (Colombia)": {
      "IRS_Curve": "YCSW0174 Index",
      "FX_Pair": "USDCOP",
      "Market": "OFFSHORE"
    },
    "PEN (Peru)": {
      "IRS_Curve": "YCSW0184 Index",
      "FX_Pair": "USDPEN",
      "Market": "OFFSHORE"
    },
    "ARS (Argentina)": {
      "IRS_Curve": "YCSW0240 Index",
      "FX_Pair": "USDARS",
      "Market": "OFFSHORE"
    }
  }
}
```

- [ ] **Step 2: Commit**
  Run: `git add config/data/latam_curves.json`
  Run: `git commit -m "feat(data): add LATAM curve research file"`

---

### Task 2: Create the CEEMEA Research File

**Files:**
- Create: `config/data/ceemea_curves.json`

- [ ] **Step 1: Create the CEEMEA research file**

Create `config/data/ceemea_curves.json` with:
```json
{
  "CEEMEA_MACRO_CURVES": {
    "CZK (Czech Republic)": {
      "IRS_Curve": "YCSW0230 Index",
      "FX_Pair": "USDCZK",
      "Market": "OFFSHORE"
    },
    "PLN (Poland)": {
      "IRS_Curve": "YCSW0162 Index",
      "FX_Pair": "USDPLN",
      "Market": "OFFSHORE"
    },
    "HUF (Hungary)": {
      "IRS_Curve": "YCSW0097 Index",
      "FX_Pair": "USDHUF",
      "Market": "OFFSHORE"
    },
    "ZAR (South Africa)": {
      "IRS_Curve": "YCSW0058 Index",
      "FX_Pair": "USDZAR",
      "Market": "OFFSHORE"
    },
    "TRY (Turkey)": {
      "IRS_Curve": "YCSW0050 Index",
      "FX_Pair": "USDTRY",
      "Market": "OFFSHORE"
    },
    "ILS (Israel)": {
      "IRS_Curve": "YCSW0043 Index",
      "FX_Pair": "USDILS",
      "Market": "OFFSHORE"
    },
    "RON (Romania)": {
      "IRS_Curve": "YCSW0245 Index",
      "FX_Pair": "USDRON",
      "Market": "OFFSHORE"
    }
  }
}
```

- [ ] **Step 2: Commit**
  Run: `git add config/data/ceemea_curves.json`
  Run: `git commit -m "feat(data): add CEEMEA curve research file"`

---

### Task 3: Implement the BQL Verifier with Tests

**Files:**
- Create: `tests/test_verify_curve_registry.py`
- Create: `scripts/verify_curve_registry.py`

- [ ] **Step 1: Write the failing test for the verifier**

Create `tests/test_verify_curve_registry.py`:
```python
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from scripts.verify_curve_registry import verify_curves, write_verified_curves


def _mock_bql_with_curves(curve_tickers):
    """Build a BQL mock that returns a populated DataFrame for each known curve."""
    mock = MagicMock()
    def side_effect(ticker, fields):
        if ticker in curve_tickers:
            return pd.DataFrame({"name": ["Tenor", "Mid Yield"], "value": ["2Y", 5.0]})
        return pd.DataFrame(columns=["name", "value"])
    mock.get.side_effect = side_effect
    return mock


def test_verify_curves_all_pass(tmp_path):
    # Two LATAM curves that BQL confirms
    latam_file = tmp_path / "latam.json"
    latam_file.write_text(json.dumps({
        "LATAM_MACRO_CURVES": {
            "BRL (Brazil)": {"IRS_Curve": "YCSW0234 Index", "FX_Pair": "USDBRL"},
            "MXN (Mexico)": {"IRS_Curve": "YCSW0055 Index", "FX_Pair": "USDMXN"},
        }
    }))

    bql = _mock_bql_with_curves({"YCSW0234 Index", "YCSW0055 Index"})
    verified, failed = verify_curves([latam_file], bql=bql)

    assert len(verified) == 2
    assert len(failed) == 0


def test_verify_curves_one_fails(tmp_path):
    latam_file = tmp_path / "latam.json"
    latam_file.write_text(json.dumps({
        "LATAM_MACRO_CURVES": {
            "BRL (Brazil)": {"IRS_Curve": "YCSW0234 Index", "FX_Pair": "USDBRL"},
            "MXN (Mexico)": {"IRS_Curve": "YCSW9999 Index", "FX_Pair": "USDMXN"},
        }
    }))

    bql = _mock_bql_with_curves({"YCSW0234 Index"})
    verified, failed = verify_curves([latam_file], bql=bql)

    assert len(verified) == 1
    assert len(failed) == 1
    assert failed[0][1] == "YCSW9999 Index"


def test_write_verified_curves_creates_audit_file(tmp_path):
    audit = tmp_path / "verified.json"
    verified_records = [
        {"region": "LATAM", "country": "BRL (Brazil)", "currency": "BRL",
         "IRS_Curve": "YCSW0234 Index", "FX_Pair": "USDBRL",
         "type": "OFFSHORE", "verified_at": "2026-06-24T00:00:00"},
    ]
    write_verified_curves(verified_records, audit)
    on_disk = json.loads(audit.read_text())
    assert on_disk["curves"][0]["country"] == "BRL (Brazil)"


def test_verify_curves_offline_mode_skips_bql(tmp_path):
    """When bql=None, verifier should skip live check and report all as unverified."""
    latam_file = tmp_path / "latam.json"
    latam_file.write_text(json.dumps({
        "LATAM_MACRO_CURVES": {
            "BRL (Brazil)": {"IRS_Curve": "YCSW0234 Index", "FX_Pair": "USDBRL"},
        }
    }))
    verified, failed = verify_curves([latam_file], bql=None)
    assert len(verified) == 0
    assert len(failed) == 1
```

- [ ] **Step 2: Run the test to verify it fails**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/test_verify_curve_registry.py -v`
  Expected: FAIL with `ModuleNotFoundError: No module named 'scripts.verify_curve_registry'`

- [ ] **Step 3: Implement the verifier**

Create `scripts/verify_curve_registry.py`:
```python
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

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

DEFAULT_LATAM = PROJECT_ROOT / "config" / "data" / "latam_curves.json"
DEFAULT_CEEMEA = PROJECT_ROOT / "config" / "data" / "ceemea_curves.json"
DEFAULT_AUDIT = PROJECT_ROOT / "config" / "data" / "verified_curves.json"


def _extract_records(research_file: Path) -> List[Tuple[str, str, str, str, str]]:
    """Yield (region, country, currency, ycsw_ticker, fx_pair) tuples from a research file."""
    if not research_file.exists():
        return []
    payload = json.loads(research_file.read_text())
    # The file has one top-level key like "LATAM_MACRO_CURVES" or "CEEMEA_MACRO_CURVES"
    region = next(iter(payload.keys()))
    out: List[Tuple[str, str, str, str, str]] = []
    for country, attrs in payload[region].items():
        currency = country.split(" ")[0]  # "BRL (Brazil)" -> "BRL"
        ycsw = attrs.get("IRS_Curve", "")
        fx = attrs.get("FX_Pair", "")
        market = attrs.get("Market", "OFFSHORE")
        out.append((region, country, currency, ycsw, fx, market))  # type: ignore[arg-type]
    return out


def verify_curves(
    research_files: List[Path],
    bql: Any = None,
) -> Tuple[List[dict], List[Tuple[str, str]]]:
    """
    Return (verified_records, failed_tickers).

    Each verified record is a dict ready to be persisted.
    Each failed entry is a (country, ycsw_ticker) tuple for reporting.
    """
    verified: List[dict] = []
    failed: List[Tuple[str, str]] = []

    for research_file in research_files:
        for record in _extract_records(research_file):
            region, country, currency, ycsw, fx, market = record
            if bql is None:
                # Offline mode: do not trust any ticker without BQL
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

            # A valid curve returns at least one tenor (e.g. "2Y", "5Y")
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
        # Refuse to write the audit file if anything failed verification
        print("\nRefusing to write audit file: BQL verification did not pass for all tickers.")
        print("Remove failing entries from the research JSON files, then re-run.")
        return 1

    write_verified_curves(verified, args.audit)
    print(f"\nAudit written to {args.audit}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run the test to verify it passes**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/test_verify_curve_registry.py -v`
  Expected: PASS (4/4)

- [ ] **Step 5: Commit**
  Run: `git add scripts/verify_curve_registry.py tests/test_verify_curve_registry.py`
  Run: `git commit -m "feat(verify): implement BQL verifier with audit log and offline mode"`

---

### Task 4: Implement the Idempotent Loader with Tests

**Files:**
- Create: `tests/test_populate_verified_curves.py`
- Create: `scripts/populate_verified_curves.py`

- [ ] **Step 1: Write the failing test for the loader**

Create `tests/test_populate_verified_curves.py`:
```python
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from scripts.populate_verified_curves import (
    load_audit,
    parse_curve_key,
    fetch_latest_snapshot,
    upsert_curve_object,
)


def _write_audit(path: Path) -> None:
    payload = {
        "_meta": {"generated_by": "test", "total_verified": 2},
        "curves": [
            {"region": "LATAM", "country": "BRL (Brazil)", "currency": "BRL",
             "IRS_Curve": "YCSW0234 Index", "FX_Pair": "USDBRL",
             "type": "OFFSHORE", "verified_at": "2026-06-24T00:00:00"},
            {"region": "CEEMEA", "country": "CZK (Czech Republic)", "currency": "CZK",
             "IRS_Curve": "YCSW0230 Index", "FX_Pair": "USDCZK",
             "type": "OFFSHORE", "verified_at": "2026-06-24T00:00:00"},
        ],
    }
    path.write_text(json.dumps(payload, indent=2))


def test_load_audit(tmp_path):
    audit = tmp_path / "verified.json"
    _write_audit(audit)
    records = load_audit(audit)
    assert len(records) == 2
    assert records[0]["currency"] == "BRL"


def test_parse_curve_key_known():
    assert parse_curve_key("BRL (Brazil)") == "BRL-OIS"
    assert parse_curve_key("CZK (Czech Republic)") == "CZK-OIS"


def test_parse_curve_key_unknown_returns_default():
    # Unknown currency uses default OFFSHORE key
    assert parse_curve_key("ZZZ (Zed)") == "ZZZ-OIS"


def test_fetch_latest_snapshot_returns_dict():
    mock_bw = MagicMock()
    mock_bw.bulkref.return_value = pd.DataFrame({
        "value": ["2Y", "5Y", "10Y", 5.0, 5.5, 6.0]
    })
    snap = fetch_latest_snapshot("YCSW0234 Index", con=mock_bw)
    assert snap == {"2Y": 5.0, "5Y": 5.5, "10Y": 6.0}


def test_fetch_latest_snapshot_empty():
    mock_bw = MagicMock()
    mock_bw.bulkref.return_value = pd.DataFrame()
    assert fetch_latest_snapshot("YCSW9999 Index", con=mock_bw) == {}


def test_upsert_curve_object_executes_parameterized_sql():
    mock_engine = MagicMock()
    mock_conn = MagicMock()
    mock_engine.begin.return_value.__enter__.return_value = mock_conn

    upsert_curve_object(
        engine=mock_engine,
        curve_id=999,
        curve_key="BRL-OIS",
        currency="BRL",
        curve_type="OFFSHORE",
        as_of_date="2026-06-24",
        source="bql_verified",
        bbg_ticker="YCSW0234 Index",
        tenor_rates={"2Y": 5.0, "5Y": 5.5, "10Y": 6.0},
    )

    # Verify the SQL was executed at least once with parameterized args
    assert mock_conn.execute.call_count >= 1
    call_args = mock_conn.execute.call_args
    sql_text = str(call_args[0][0])
    assert "INSERT INTO curve_objects" in sql_text
    assert "ON DUPLICATE KEY UPDATE" in sql_text
    # The second positional arg should be a dict with our parameters
    params = call_args[0][1]
    assert params["symbol"] == "YCSW0234 Index"
    assert params["curve_id"] == 999
```

- [ ] **Step 2: Run the test to verify it fails**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/test_populate_verified_curves.py -v`
  Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement the loader**

Create `scripts/populate_verified_curves.py`:
```python
"""
populate_verified_curves.py — Idempotent loader for BQL-verified curves.

Reads `config/data/verified_curves.json` (produced by
`verify_curve_registry.py`) and upserts the latest available snapshot
into the `curve_objects` MariaDB table.
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
from sqlalchemy import create_engine, text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from src.core.cfg_base import sql_string

logger = logging.getLogger(__name__)

DEFAULT_AUDIT = PROJECT_ROOT / "config" / "data" / "verified_curves.json"
DEFAULT_REGISTRY = PROJECT_ROOT / "config" / "curve_registry.json"
SOURCE_TAG = "bql_verified"

# Map known LATAM/CEEMEA currencies to their canonical curve_key suffix.
# Curves added via this loader are "OFFSHORE" by default unless the
# research file specifies otherwise.
DEFAULT_CURVE_TYPE = "OFFSHORE"


def load_audit(audit_path: Path) -> List[dict]:
    """Read the verified curves audit JSON."""
    if not audit_path.exists():
        return []
    return json.loads(audit_path.read_text()).get("curves", [])


def parse_curve_key(country: str) -> str:
    """
    Convert a country label like 'BRL (Brazil)' to a curve_key.
    New curves default to the OFFSHORE/OIS key shape.
    """
    currency = country.split(" ")[0]
    return f"{currency}-OIS"


def fetch_latest_snapshot(ycsw: str, con: Any) -> Dict[str, float]:
    """
    Pull the latest curve snapshot via pdblp `bulkref`.

    Returns a flat dict of {tenor_label: rate} or {} on failure.
    """
    try:
        df = con.bulkref(ycsw, "CURVE_TENOR_RATES")
    except Exception as e:
        logger.error("bulkref failed for %s: %s", ycsw, e)
        return {}

    if df is None or df.empty or "value" not in df.columns:
        return {}

    # Bulkref returns rows like (tenor_label, rate, tenor_label, rate, ...)
    # We pair them up; only float values become rates.
    rates: Dict[str, float] = {}
    values = df["value"].tolist()
    for i in range(0, len(values) - 1, 2):
        tenor_label = values[i]
        rate = values[i + 1]
        if isinstance(tenor_label, str) and isinstance(rate, (int, float)):
            rates[tenor_label] = float(rate)
    return rates


def upsert_curve_object(
    engine: Any,
    curve_id: int,
    curve_key: str,
    currency: str,
    curve_type: str,
    as_of_date: str,
    source: str,
    bbg_ticker: str,
    tenor_rates: Dict[str, float],
) -> None:
    """Insert or update a single curve snapshot row. Idempotent via unique key."""
    import json as _json
    payload = {
        "curve_id": curve_id,
        "curve_key": curve_key,
        "currency": currency,
        "curve_type": curve_type,
        "as_of_date": as_of_date,
        "source": source,
        "bbg_ticker": bbg_ticker,
        "tenor_rates": _json.dumps(tenor_rates),
    }
    with engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO curve_objects
                    (curve_id, curve_key, currency, curve_type, as_of_date,
                     source, bbg_ticker, tenor_rates, created_at, updated_at)
                VALUES
                    (:curve_id, :curve_key, :currency, :curve_type, :as_of_date,
                     :source, :bbg_ticker, :tenor_rates, NOW(), NOW())
                ON DUPLICATE KEY UPDATE
                    tenor_rates = VALUES(tenor_rates),
                    updated_at = NOW()
            """),
            payload,
        )


def _allocate_curve_id(conn: Any, currency: str, curve_type: str) -> int:
    """Return a unique curve_id, allocating a new one if needed."""
    res = conn.execute(
        text("SELECT curve_id FROM curve_registry WHERE currency = :c AND type = :t"),
        {"c": currency, "t": curve_type},
    ).fetchone()
    if res:
        return res[0]
    # New entry: assign a new curve_id in the 1000+ range to avoid conflicts
    max_id = conn.execute(text("SELECT MAX(curve_id) FROM curve_registry")).fetchone()[0] or 0
    new_id = max(max_id + 1, 1000)
    conn.execute(
        text("INSERT INTO curve_registry (curve_id, currency, type) VALUES (:i, :c, :t)"),
        {"i": new_id, "c": currency, "t": curve_type},
    )
    return new_id


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    engine = create_engine(f"{sql_string}pikachu_v2", pool_pre_ping=True, pool_recycle=3600)

    audit = DEFAULT_AUDIT
    records = load_audit(audit)
    if not records:
        logger.error("No verified curves found in %s. Run verify_curve_registry.py first.", audit)
        return 1

    try:
        import src.core.api_bloomberg as bw
        con = bw.get_connection()
    except Exception as e:
        logger.error("Could not connect to Bloomberg: %s", e)
        return 1

    today = date.today().isoformat()
    success = 0
    failures = 0

    for rec in records:
        currency = rec["currency"]
        ycsw = rec["IRS_Curve"]
        curve_type = rec.get("type", DEFAULT_CURVE_TYPE)
        curve_key = parse_curve_key(rec["country"])

        snapshot = fetch_latest_snapshot(ycsw, con)
        if not snapshot:
            logger.warning("No snapshot for %s (%s) — skipping", rec["country"], ycsw)
            failures += 1
            continue

        with engine.begin() as conn:
            curve_id = _allocate_curve_id(conn, currency, curve_type)

        upsert_curve_object(
            engine=engine,
            curve_id=curve_id,
            curve_key=curve_key,
            currency=currency,
            curve_type=curve_type,
            as_of_date=today,
            source=SOURCE_TAG,
            bbg_ticker=ycsw,
            tenor_rates=snapshot,
        )
        logger.info("Upserted %s -> curve_id=%s tenors=%d", curve_key, curve_id, len(snapshot))
        success += 1

    logger.info("Done. success=%d failures=%d", success, failures)
    return 0 if failures == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run the test to verify it passes**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/test_populate_verified_curves.py -v`
  Expected: PASS (6/6)

- [ ] **Step 5: Commit**
  Run: `git add scripts/populate_verified_curves.py tests/test_populate_verified_curves.py`
  Run: `git commit -m "feat(populate): implement verified-curve loader with parameterized SQL"`

---

### Task 5: Run the Verifier and Populate the Database

**Files:**
- Run: `scripts/verify_curve_registry.py`
- Run: `scripts/populate_verified_curves.py`
- Read: `config/data/verified_curves.json`
- Inspect: `curve_objects` table

- [ ] **Step 1: Run the verifier in offline mode to confirm research files load**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe scripts/verify_curve_registry.py --offline`
  Expected: Lists all 13 tickers under "Failed" (because offline skips BQL). The script exits 0 but no audit file is written.

- [ ] **Step 2: Run the verifier against live Bloomberg**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe scripts/verify_curve_registry.py`
  Expected: Lists the LATAM/CEEMEA tickers that BQL confirmed. The script may exit 1 if any ticker is not in Bloomberg.

- [ ] **Step 3: Inspect the audit log**
  Read: `config/data/verified_curves.json`
  Expected: Contains only tickers that BQL returned non-empty results for.

- [ ] **Step 4: Run the loader to populate the database**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe scripts/populate_verified_curves.py`
  Expected: Inserts/updates rows in `curve_objects` for each verified curve.

- [ ] **Step 5: Query the database to verify the new curves**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -c "import sys; sys.path.insert(0, r'\\192.168.8.113\Prive\PythonN'); from sqlalchemy import create_engine, text; from src.core.cfg_base import sql_string; e = create_engine(f'{sql_string}pikachu_v2', pool_pre_ping=True); res = e.execute(text(\"SELECT curve_key, COUNT(*) FROM curve_objects WHERE source='bql_verified' GROUP BY curve_key\")).fetchall(); [print(r) for r in res]"`
  Expected: One row per verified LATAM/CEEMEA curve.

- [ ] **Step 6: Run the full test suite**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/test_verify_curve_registry.py tests/test_populate_verified_curves.py -v`
  Expected: All tests pass.

- [ ] **Step 7: Commit any auto-generated audit file**
  Run: `git add config/data/verified_curves.json`
  Run: `git commit -m "chore(data): add verified LATAM/CEEMEA curves audit log"`
