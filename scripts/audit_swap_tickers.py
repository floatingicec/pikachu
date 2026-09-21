import sys
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

# Import FALLBACK_MAPPINGS from your sync script
from scripts.sync_swap_tickers import FALLBACK_MAPPINGS

# Define your desired institutional updates here
UPDATES = {
    "JPY-OIS": {"2Y": "JYSOA2 Curncy", "5Y": "JYSOA5 Curncy", "10Y": "JYSOA10 Curncy"},
    "CNY-3m": {"2Y": "CCSWNI2 Curncy", "5Y": "CCSWNI5 Curncy", "10Y": "CCSWNI10 Curncy"},
    "KRW-3m": {"2Y": "KWSW2 Curncy", "5Y": "KWSW5 Curncy", "10Y": "KWSW10 Curncy"},
    "SGD-OIS": {"2Y": "SDSOA2 Curncy", "5Y": "SDSOA5 Curncy", "10Y": "SDSOA10 Curncy"},
    "HKD-3m": {"2Y": "HDSW2 Curncy", "5Y": "HDSW5 Curncy", "10Y": "HDSW10 Curncy"},
    "THB-OIS-Onsh": {"2Y": "THBOS2 Curncy", "5Y": "THBOS5 Curncy", "10Y": "THBOS10 Curncy"}
}

def audit_and_prepare():
    print(f"{'Curve':<15} | {'Tenor':<5} | {'Status'}")
    print("-" * 40)
    for curve, tenors in UPDATES.items():
        existing = FALLBACK_MAPPINGS.get(curve, {})
        for tenor, new_ticker in tenors.items():
            old = existing.get(tenor)
            status = "CHANGE" if old != new_ticker else "OK"
            print(f"{curve:<15} | {tenor:<5} | {status} ({old} -> {new_ticker})")

if __name__ == "__main__":
    audit_and_prepare()
