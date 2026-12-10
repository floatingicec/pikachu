"""
Wind Ingestion Runner — Option A (Pikachu Unified Data Hub)
Executes governed Wind market data ingestion into pikachu_v2 MariaDB.
"""
import sys
import os
from pathlib import Path
from datetime import datetime, date, timedelta

# Ensure project root is in sys.path (honors whichever workspace invokes this script)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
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
        "SHSZ300 Index",
        "HSI Index",
        "HSCEI Index",
        "HSTECH Index",
        "510300 CH Equity",
        "510050 CH Equity",
        "510500 CH Equity",
        "159919 CH Equity",
        # China Rates / Southbound Wind EDB proxies
        "CNRR007 Index",
        ".SCSBA Index",
        # APAC / Global Indices
        "SPX Index",
        "KOSPI Index",
        "SENSEX Index",
        # Key FX
        "USDCNH Curncy",
        "USDCNY Curncy",
        "EURUSD Curncy",
        "USDJPY Curncy",
        "USDKRW Curncy",
        "KRW Curncy",
        "SGD Curncy",
        "THB Curncy",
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
    job_macro = unified_dao.admin.refresh(
        RefreshRequest(
            dataset_id="macro.indicators",
            force=True,
        )
    )
    status_macro = str(getattr(job_macro.status, "value", job_macro.status)).upper()
    print(f"  --> Job ID: {job_macro.job_id}")
    print(f"  --> Status: {status_macro}")
    print(f"  --> Records Updated: {job_macro.records_updated:,}")
    if job_macro.message:
        print(f"  --> Notice: {job_macro.message}")

    print("\n  Refreshing Wind EDB datasets (CNY CGB curves in ir_curves + China macro in macro_data)...")
    try:
        from scripts.populate_ir_fx import populate_ir_curves, populate_macro_data
        df_ir = populate_ir_curves()
        df_mac = populate_macro_data()
        print(f"  --> ir_curves updated: {len(df_ir):,} rows | macro_data updated: {len(df_mac):,} rows")
    except Exception as edb_exc:
        print(f"  [WARN] Wind EDB derived-table refresh error: {edb_exc}")

    for cn_ds in ("macro.china.property", "macro.china.fiscal", "macro.china.provincial_fiscal"):
        print(f"\n  Triggering '{cn_ds}' governed refresh...")
        try:
            cn_job = unified_dao.admin.refresh(RefreshRequest(dataset_id=cn_ds, force=True))
            cn_status = str(getattr(cn_job.status, "value", cn_job.status)).upper()
            print(f"  --> Status: {cn_status} | Records Updated: {cn_job.records_updated:,}")
            if cn_job.message:
                print(f"  --> Detail: {cn_job.message}")
        except Exception as cn_exc:
            print(f"  [WARN] {cn_ds} refresh error: {cn_exc}")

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
        for tbl in ("china_property_data", "china_fiscal_data", "china_provincial_fiscal"):
            try:
                t_cnt = conn.execute(text(f"SELECT COUNT(*) FROM {tbl}")).scalar()
                t_max = conn.execute(text(f"SELECT MAX(report_date) FROM {tbl}")).scalar()
                print(f"  --> `{tbl}`: {t_cnt:,} rows (latest={t_max})")
            except Exception:
                pass
except Exception as e:
    print(f"  [INFO] Could not probe MariaDB row count directly: {e}")

print("\n" + "=" * 60)
print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Ingestion Complete.")
print("=" * 60)
