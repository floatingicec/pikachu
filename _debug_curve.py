"""Test curve-monitor data flow."""
import sys, time, threading, os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent / ".env")
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent))

def timed(func, label, timeout=30):
    result = [None, None]
    def wrapper():
        try:
            result[0] = func()
        except Exception as e:
            result[1] = f"{type(e).__name__}: {str(e)[:400]}"
    t = threading.Thread(target=wrapper, daemon=True)
    t0 = time.time()
    t.start()
    t.join(timeout)
    elapsed = time.time() - t0
    if t.is_alive():
        print(f"  {label}: TIMEOUT after {elapsed:.1f}s")
    elif result[1]:
        print(f"  {label}: ERROR ({elapsed:.1f}s): {result[1]}")
    else:
        print(f"  {label}: OK ({elapsed:.1f}s)")
    return result[0]

print("=== 1. Load curve registry ===")
def test1():
    from src.dashboard.curve_cache_manager import load_registry, REGISTRY_PATH
    print(f"    REGISTRY_PATH: {REGISTRY_PATH}")
    print(f"    exists: {Path(REGISTRY_PATH).exists()}")
    reg = load_registry(REGISTRY_PATH)
    curves = reg.get("curves", {})
    print(f"    curves count: {len(curves)}")
    if curves:
        for k in list(curves.keys())[:5]:
            print(f"      {k}: {curves[k]}")
timed(test1, "Registry", 10)

print("\n=== 2. datasets.load('curves.stats') ===")
def test2():
    from src.data import dao
    result = dao.datasets.load("curves.stats")
    print(f"    Status: {result.status}")
    print(f"    Coverage: {result.coverage}")
    print(f"    Rows: {0 if result.data is None else len(result.data)}")
    if result.warnings:
        for w in result.warnings[:3]:
            print(f"    Warning: {w.code} — {w.message[:200]}")
timed(test2, "curves.stats", 30)

print("\n=== 3. get_monitor_data() ===")
def test3():
    from src.dashboard.curve_cache_manager import get_monitor_data
    df = get_monitor_data()
    print(f"    Frame rows: {len(df)}")
    if len(df) > 0:
        print(f"    Columns: {list(df.columns)}")
        print(f"    Preview:\n{df.head()}")
timed(test3, "get_monitor_data", 30)

print("\n=== 4. require_usable() on result ===")
def test4():
    from src.data import dao
    result = dao.datasets.load("curves.stats")
    try:
        result.require_usable()
        print("    require_usable: OK")
    except Exception as e:
        print(f"    require_usable: RAISED {type(e).__name__}: {str(e)[:200]}")
timed(test4, "require_usable", 30)

print("\nDone.")
