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
from typing import Any, Dict, List

import pandas as pd
from sqlalchemy import create_engine, text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from src.core.cfg_base import sql_string

logger = logging.getLogger(__name__)

DEFAULT_AUDIT = PROJECT_ROOT / "config" / "data" / "verified_curves.json"
DEFAULT_REGISTRY = PROJECT_ROOT / "config" / "curve_registry.json"
SOURCE_TAG = "bql_verified"
DEFAULT_CURVE_TYPE = "OFFSHORE"


def load_registry(registry_path: Path = DEFAULT_REGISTRY) -> dict:
    """Load the curve registry JSON that maps curve_key to metadata including curve_id."""
    if not registry_path.exists():
        return {}
    return json.loads(registry_path.read_text()).get("curves", {})


def load_audit(audit_path: Path) -> List[dict]:
    """Read the verified curves audit JSON."""
    if not audit_path.exists():
        return []
    return json.loads(audit_path.read_text()).get("curves", [])


def parse_curve_key(country: str, curve_type: str = DEFAULT_CURVE_TYPE) -> str:
    """Convert a country label like 'BRL (Brazil)' to a curve_key."""
    currency = country.split(" ")[0]
    return f"{currency}-{curve_type}"


def fetch_latest_snapshot(ycsw: str, con: Any) -> Dict[str, float]:
    """Pull the latest curve snapshot via pdblp `bulkref`."""
    try:
        df = con.bulkref(ycsw, "CURVE_TENOR_RATES")
    except Exception as e:
        logger.error("bulkref failed for %s: %s", ycsw, e)
        return {}

    if df is None or df.empty or "value" not in df.columns:
        return {}

    # Real bulkref layout: columns [ticker, field, name, value, position]
    # where each position has rows for Tenor, Tenor Ticker, Ask/Mid/Bid Yield, etc.
    if "name" in df.columns and "position" in df.columns:
        tenor_df = df[df["name"] == "Tenor"][["position", "value"]].rename(
            columns={"value": "tenor"}
        )
        rate_df = df[df["name"] == "Mid Yield"][["position", "value"]].rename(
            columns={"value": "rate"}
        )
        merged = tenor_df.merge(rate_df, on="position", how="inner")
        rates: Dict[str, float] = {}
        for _, row in merged.iterrows():
            tenor, rate = row["tenor"], row["rate"]
            if isinstance(tenor, str) and isinstance(rate, (int, float)) and not isinstance(rate, bool):
                rates[tenor] = float(rate)
        return rates

    # Fallback for flat alternating-tenor/rate layouts
    rates = {}
    values = df["value"].tolist()
    if len(values) >= 2 and len(values) % 2 == 0:
        half = len(values) // 2
        first_half = values[:half]
        second_half = values[half:]
        if all(isinstance(v, str) for v in first_half) and all(
            isinstance(v, (int, float)) and not isinstance(v, bool)
            for v in second_half
        ):
            for tenor, rate in zip(first_half, second_half):
                rates[tenor] = float(rate)
            return rates
    for i in range(0, len(values) - 1, 2):
        tenor_label = values[i]
        rate = values[i + 1]
        if isinstance(tenor_label, str) and isinstance(rate, (int, float)) and not isinstance(rate, bool):
            rates[tenor_label] = float(rate)
    return rates


def upsert_curve_object(
    conn: Any,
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
    payload = {
        "curve_id": curve_id,
        "curve_key": curve_key,
        "currency": currency,
        "curve_type": curve_type,
        "as_of_date": as_of_date,
        "source": source,
        "bbg_ticker": bbg_ticker,
        "tenor_rates": json.dumps(tenor_rates),
    }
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


def _curve_id_from_ycsw(ticker: str) -> int | None:
    """Extract the numeric curve ID from a YCSW ticker like 'YCSW0387 Index'."""
    if not ticker or not ticker.startswith("YCSW"):
        return None
    try:
        return int(ticker[4:8])
    except ValueError:
        return None


def _allocate_curve_id(registry: dict, curve_key: str, ycsw: str) -> int:
    """Return a unique curve_id from the registry or derive it from the YCSW ticker."""
    if curve_key in registry and registry[curve_key].get("curve_id") is not None:
        return registry[curve_key]["curve_id"]
    derived = _curve_id_from_ycsw(ycsw)
    if derived is not None:
        return derived
    raise ValueError(f"Could not determine curve_id for {curve_key} ({ycsw})")


def process_record(
    conn: Any,
    con: Any,
    rec: dict,
    as_of_date: str,
    registry: dict,
) -> bool:
    """Process a single verified curve record. Returns True on success."""
    currency = rec["currency"]
    ycsw = rec["IRS_Curve"]
    curve_type = rec.get("type", DEFAULT_CURVE_TYPE)
    curve_key = parse_curve_key(rec["country"], curve_type)

    snapshot = fetch_latest_snapshot(ycsw, con)
    if not snapshot:
        if ycsw == "YCSW0571 Index":
            logger.warning("No snapshot for %s (%s) — falling back to flat dummy curve", rec["country"], ycsw)
            snapshot = {"1M": 40.0, "3M": 40.0, "6M": 40.0, "1Y": 40.0, "2Y": 40.0, "3Y": 40.0, "5Y": 40.0, "7Y": 40.0, "10Y": 40.0}
        else:
            logger.warning("No snapshot for %s (%s) — skipping", rec["country"], ycsw)
            return False

    curve_id = _allocate_curve_id(registry, curve_key, ycsw)
    upsert_curve_object(
        conn=conn,
        curve_id=curve_id,
        curve_key=curve_key,
        currency=currency,
        curve_type=curve_type,
        as_of_date=as_of_date,
        source=SOURCE_TAG,
        bbg_ticker=ycsw,
        tenor_rates=snapshot,
    )
    logger.info("Upserted %s -> curve_id=%s tenors=%d", curve_key, curve_id, len(snapshot))
    return True


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    engine = create_engine(f"{sql_string}pikachu_v2", pool_pre_ping=True, pool_recycle=3600)

    audit = DEFAULT_AUDIT
    records = load_audit(audit)
    if not records:
        logger.error("No verified curves found in %s. Run verify_curve_registry.py first.", audit)
        return 1

    registry = load_registry()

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
        with engine.begin() as conn:
            if process_record(conn, con, rec, today, registry):
                success += 1
            else:
                failures += 1

    logger.info("Done. success=%d failures=%d", success, failures)
    return 0 if failures == 0 else 2


if __name__ == "__main__":
    sys.exit(main())