"""
Populate HKD OIS curve (YCSW0145 Index) from Bloomberg into curve_objects.

HKD OIS = Hong Kong Dollar Overnight Indexed Swap curve
Bloomberg curve 145 = HKD OIS (YCSW0145 Index)

Usage:
    conda activate antig
    python scripts/populate_hkd_ois.py
"""
import json
import os
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, text
from src.core.cfg_base import sql_string

# ── HKD OIS curve data (fetched 2026-06-17 from Bloomberg YCSW0145 Index) ──
TENOR_RATES = {
    "6M": 2.2200,
    "9M": 2.4100,
    "1Y": 2.4700,
    "2Y": 2.6000,
    "3Y": 2.6400,
    "4Y": 2.5100,
    "5Y": 2.4200,
    "7Y": 2.5200,
    "10Y": 2.7800,
    "12Y": 2.8430,
    "15Y": 2.9150,
}

# Format all rates to 4 decimal places
TENOR_RATES_4D = {k: round(v, 4) for k, v in TENOR_RATES.items()}

CURVE_OBJECT = {
    "curve_id": 145,
    "curve_key": "HKD-OIS",
    "currency": "HKD",
    "curve_type": "OIS",
    "as_of_date": date(2026, 6, 17),
    "source": "bloomberg_swap_curve",
    "bbg_ticker": "YCSW0145 Index",
    "tenor_rates": TENOR_RATES_4D,
}

BACKUP_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "market", "hkd_ois_backup.json",
)


def insert_into_db(engine):
    """Insert the HKD OIS curve object into the database."""
    with engine.begin() as conn:
        # Check if row already exists
        existing = conn.execute(
            text("SELECT COUNT(*) FROM curve_objects WHERE curve_key = :ck AND as_of_date = :ad"),
            {"ck": CURVE_OBJECT["curve_key"], "ad": CURVE_OBJECT["as_of_date"]},
        ).scalar()

        if existing:
            print(f"  Row already exists (curve_key={CURVE_OBJECT['curve_key']}, "
                  f"as_of={CURVE_OBJECT['as_of_date']}) — updating...")
        else:
            print(f"  Inserting new row...")

        conn.execute(
            text("""
                INSERT INTO curve_objects (curve_id, curve_key, currency, curve_type,
                                           as_of_date, source, bbg_ticker, tenor_rates)
                VALUES (:curve_id, :curve_key, :currency, :curve_type,
                        :as_of_date, :source, :bbg_ticker, :tenor_rates)
                ON DUPLICATE KEY UPDATE
                    tenor_rates = VALUES(tenor_rates),
                    updated_at = CURRENT_TIMESTAMP
            """),
            {
                "curve_id": CURVE_OBJECT["curve_id"],
                "curve_key": CURVE_OBJECT["curve_key"],
                "currency": CURVE_OBJECT["currency"],
                "curve_type": CURVE_OBJECT["curve_type"],
                "as_of_date": CURVE_OBJECT["as_of_date"],
                "source": CURVE_OBJECT["source"],
                "bbg_ticker": CURVE_OBJECT["bbg_ticker"],
                "tenor_rates": json.dumps(CURVE_OBJECT["tenor_rates"]),
            },
        )
        print(f"  Done.")


def write_backup(path):
    """Write a JSON backup file in case MySQL is unavailable."""
    backup = {
        "meta": {
            "description": "HKD OIS curve (YCSW0145 Index) — Bloomberg backup",
            "fetched": "2026-06-17",
        },
        "curve_object": CURVE_OBJECT,
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(backup, f, indent=2, default=str)
    print(f"  Backup written to {path}")


def main():
    print("=== HKD OIS Curve Population ===")
    print(f"\nCurve:      {CURVE_OBJECT['curve_key']}")
    print(f"Ticker:     {CURVE_OBJECT['bbg_ticker']}")
    print(f"As of:      {CURVE_OBJECT['as_of_date']}")
    print(f"Tenors:     {len(CURVE_OBJECT['tenor_rates'])} points")
    print(f"Source:     {CURVE_OBJECT['source']}")
    print()
    for t, r in CURVE_OBJECT["tenor_rates"].items():
        print(f"  {t:6s} = {r:.4f}%")

    # Try DB insert
    print("\n[1/2] Connecting to MySQL...")
    try:
        engine = create_engine(f"{sql_string}pikachu_v2", echo=False, connect_args={"connect_timeout": 5})
        # Test connection
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        print("  MySQL connected successfully.")
        insert_into_db(engine)
        engine.dispose()
    except Exception as e:
        print(f"  MySQL connection failed: {e}")
        print("  Writing JSON backup instead.")
        write_backup(BACKUP_PATH)

    # Always write backup
    print("\n[2/2] Writing JSON backup...")
    write_backup(BACKUP_PATH)

    print("\n=== Done ===")


if __name__ == "__main__":
    main()
