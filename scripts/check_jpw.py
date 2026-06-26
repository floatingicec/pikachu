import os
import sys
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))
os.chdir(str(PROJECT_ROOT))

from sqlalchemy import create_engine, text
from src.core.cfg_base import sql_string


def check_jpw():
    """
    JPY Watchlist - verifies all JPY-related tickers in:
    1. The config/data/asia_curves.json default curve mapping
    2. The active universes.json file
    3. The daily_prices SQL table
    """
    print("=" * 70)
    print("JPW — JAPAN WATCHLIST TICKER VERIFICATION")
    print("=" * 70)

    # 1. Default JPY curve (from asia_curves.json)
    config_path = PROJECT_ROOT / "config" / "data" / "asia_curves.json"
    with open(config_path, "r") as f:
        cfg = json.load(f)
    jpy_cfg = cfg.get("ASIA_MACRO_CURVES", {}).get("JPY (Japan)", {})
    default_curve = jpy_cfg.get("IRS_Curve")
    print(f"\n[1] Default JPY IRS Curve: {default_curve}")

    # 2. Active universe tickers
    universes_path = PROJECT_ROOT / "json" / "universes.json"
    with open(universes_path, "r") as f:
        universes = json.load(f)

    jpy_related = []
    for univ_name, tickers in universes.items():
        for t in tickers:
            if any(k in t for k in ["JPY", "JYSOA"]):
                jpy_related.append((univ_name, t))
    print(f"\n[2] JPY tickers in active universes ({len(jpy_related)} entries):")
    for univ, ticker in jpy_related:
        print(f"    [{univ}] -> {ticker}")

    # 3. Database check
    engine = create_engine(f"{sql_string}pikachu_v2")
    # Verified canonical JPY tickers only — do NOT list legacy/dummy prefixes here
    jpy_tickers = ["JYSOA2 Curncy", "JYSOA5 Curncy", "JYSOA10 Curncy",
                   "JPY Curncy", "USDJPY Curncy"]
    with engine.connect() as conn:
        for tk in jpy_tickers:
            res = conn.execute(text(
                "SELECT COUNT(*) FROM daily_prices WHERE symbol = :sym"
            ), {"sym": tk})
            count = res.fetchone()[0]
            status = "OK" if count > 0 else "MISSING"
            print(f"\n[3] DB {tk:<22} : {count:>6} rows [{status}]")

    print("\n" + "=" * 70)
    print("JPW verification complete.")
    print("=" * 70)


if __name__ == "__main__":
    check_jpw()