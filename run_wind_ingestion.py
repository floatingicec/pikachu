"""
Wind Ingestion Runner — Option A (Pikachu Unified Data Hub)
Executes governed Wind market data ingestion into pikachu_v2 MariaDB.
"""
import sys
import os
from pathlib import Path
from datetime import datetime, date, timedelta

# Ensure project root is in sys.path
PROJECT_ROOT = Path(r"C:\PythonN")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(str(PROJECT_ROOT))

print("=" * 60)
print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Starting Wind Data Ingestion (Option A)")
print("=" * 60)

# 1. Initialize & Verify WindPy connection
print("\n[Step 1/3] Verifying Wind Financial Terminal Connection...")
try:
    if hasattr(os, "add_dll_directory"):
        for p in (r"C:\Wind\Wind.NET.Client\WindNET\x64", r"C:\Wind\Wind.NET.Client\WindNET\bin"):
            if os.path.exists(p):
                try:
                    os.add_dll_directory(p)
                except Exception:
                    pass

    from WindPy import w
    if not w.isconnected():
        print("  Starting WindPy session (timeout 10s)...")
        w.start(waitTime=10)

    if w.isconnected():
        print("  >>> Wind Terminal connected successfully! <<<")
    else:
        print("  [ERROR] WindPy could not connect. Ensure Wind Terminal is logged in.")
        sys.exit(1)
except ImportError as e:
    print(f"  [ERROR] WindPy library not found in Python environment: {e}")
    sys.exit(1)
except Exception as e:
    print(f"  [ERROR] Exception connecting to Wind: {e}")
    sys.exit(1)

# 2. Trigger Unified DAO Governed Refresh
print("\n[Step 2/3] Triggering Unified DAO Ingestion Jobs...")
try:
    from src.data import unified_dao
    from src.data.access.requests import RefreshRequest

    # Target symbols for governed daily prices
    symbols_to_refresh = [
        # China / HK Equities & Indices
        "SHCOMP Index",
        "HSI Index",
        "510300 CH Equity",
        "510050 CH Equity",
        "510500 CH Equity",
        "159919 CH Equity",
        # Global Indices
        "SPX Index",
        "KOSPI Index",
        # Key FX
        "USDCNH Curncy",
        "EURUSD Curncy",
        "USDJPY Curncy",
        "USDKRW Curncy",
    ]

    print(f"  Triggering 'market.daily_prices' refresh for {len(symbols_to_refresh)} benchmark symbols...")
    job_prices = unified_dao.admin.refresh(
        RefreshRequest(
            dataset_id="market.daily_prices",
            symbols=tuple(symbols_to_refresh),
            force=True,
        )
    )
    status_prices = str(getattr(job_prices.status, "value", job_prices.status)).upper()
    print(f"  --> Job ID: {job_prices.job_id}")
    print(f"  --> Status: {status_prices}")
    print(f"  --> Records Updated: {job_prices.records_updated:,}")
    if job_prices.message:
        print(f"  --> Notice: {job_prices.message}")

    print("\n  Triggering 'macro.indicators' refresh...")
    macro_symbols = ("CPI YOY Index", "USGDP Index", "USURTOT Index")
    job_macro = unified_dao.admin.refresh(
        RefreshRequest(
            dataset_id="macro.indicators",
            symbols=macro_symbols,
            force=True,
        )
    )
    status_macro = str(getattr(job_macro.status, "value", job_macro.status)).upper()
    print(f"  --> Job ID: {job_macro.job_id}")
    print(f"  --> Status: {status_macro}")
    print(f"  --> Records Updated: {job_macro.records_updated:,}")
    if job_macro.message:
        print(f"  --> Notice: {job_macro.message}")

except Exception as e:
    print(f"  [WARN] Unified DAO automated refresh encountered an issue: {e}")
    print("  Falling back to direct WindProvider batch fetch...")
    try:
        from src.data.access.providers.wind import WindProvider
        from src.data.access.requests import HistoryRequest

        provider = WindProvider()
        req = HistoryRequest(
            symbols=tuple(symbols_to_refresh),
            fields=("open_price", "high_price", "low_price", "close_price", "volume"),
            start=date.today() - timedelta(days=30),
            end=date.today(),
        )
        batch = provider.fetch_history(req)
        print(f"  --> Direct WindProvider fetched {len(batch.frame)} rows successfully.")
    except Exception as inner_e:
        print(f"  [ERROR] Direct WindProvider fallback failed: {inner_e}")

# 3. Validation & Row Count Check
print("\n[Step 3/3] Verifying Database Persistence...")
try:
    from sqlalchemy import create_engine, text
    from src.data.access.bootstrap import UnifiedDAOSettings

    settings = UnifiedDAOSettings.from_environment()
    engine = create_engine(settings.database_url)
    with engine.connect() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM daily_prices")).scalar()
        latest = conn.execute(text("SELECT MAX(trade_date) FROM daily_prices")).scalar()
        print(f"  --> Total rows in `daily_prices`: {count:,}")
        print(f"  --> Latest trade_date in `daily_prices`: {latest}")
except Exception as e:
    print(f"  [INFO] Could not probe MariaDB row count directly: {e}")

print("\n" + "=" * 60)
print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Ingestion Complete.")
print("=" * 60)
