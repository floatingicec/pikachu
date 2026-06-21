"""
Populate HKD-3m, SGD-OIS, KRW-3m curves using Bloomberg bulkref (real swap rates).
Also remove old govt yield data.

Correct Bloomberg tickers:
  HKD-3m:  YCSW0010 Index (HKD vs 3M HIBOR) - confirmed via bulkref
  SGD-OIS: YCSW0527 Index (SGD OIS SORA)    - confirmed via bulkref
  KRW-3m:  YCSW0057 Index (Onsh. KRW vs 91D CD) - FIXED (was YCSW0203=TWD!)
"""
import sys, os, json
sys.path.insert(0, 'U:/PythonN')
from datetime import date, datetime, timedelta
import pandas as pd

from sqlalchemy import create_engine, text
from src.core.cfg_base import sql_string
from src.core import api_bloomberg as bw

ENGINE = create_engine(f'{sql_string}pikachu_v2')
TODAY = date.today()

CURVES = {
    'HKD-3m': {
        'curve_id': 10,
        'currency': 'HKD',
        'curve_type': '3m',
        'bbg_ticker': 'YCSW0010 Index',
        'description': 'HKD Swap vs 3m HIBOR',
    },
    'SGD-OIS': {
        'curve_id': 527,
        'currency': 'SGD',
        'curve_type': 'OIS',
        'bbg_ticker': 'YCSW0527 Index',
        'description': 'SGD OIS SORA',
    },
    'KRW-3m': {
        'curve_id': 57,
        'currency': 'KRW',
        'curve_type': '3m',
        'bbg_ticker': 'YCSW0057 Index',
        'description': 'KRW Onshore Swap vs 91D CD',
    },
}


def fetch_curve_via_bulkref(curve_key: str) -> dict | None:
    """Fetch curve tenor rates via Bloomberg bulkref, return {tenor: mid_yield}."""
    cfg = CURVES[curve_key]
    ticker = cfg['bbg_ticker']
    
    result = bw.bulkref(ticker, 'CURVE_TENOR_RATES')
    if result is None or result.empty:
        print(f'  X {ticker}: no data from bulkref')
        return None
    
    try:
        curve_data = result.pivot(index='position', columns='name', values='value')
        tenor_rates = {}
        for pos in curve_data.index:
            row = curve_data.loc[pos]
            tenor = str(row['Tenor'])
            mid_yield = float(row['Mid Yield'])
            if tenor and mid_yield > 0:
                tenor_rates[tenor] = round(mid_yield, 4)
        return tenor_rates
    except Exception as e:
        print(f'  X {ticker}: pivot error: {e}')
        return None


def insert_curve_object(conn, curve_key: str, tenor_rates: dict):
    """Insert a curve snapshot into curve_objects (upsert by unique key)."""
    cfg = CURVES[curve_key]
    
    conn.execute(text("""
        INSERT INTO curve_objects 
            (curve_id, curve_key, currency, curve_type, as_of_date, source, bbg_ticker, tenor_rates)
        VALUES 
            (:curve_id, :curve_key, :currency, :curve_type, :as_of_date, :source, :bbg_ticker, :tenor_rates)
        ON DUPLICATE KEY UPDATE
            tenor_rates = VALUES(tenor_rates),
            updated_at = CURRENT_TIMESTAMP
    """), {
        'curve_id': cfg['curve_id'],
        'curve_key': curve_key,
        'currency': cfg['currency'],
        'curve_type': cfg['curve_type'],
        'as_of_date': TODAY,
        'source': 'bloomberg_swap_curve',
        'bbg_ticker': cfg['bbg_ticker'],
        'tenor_rates': json.dumps(tenor_rates),
    })


def fix_engine_ticker_map():
    """Fix the incorrect HKD ticker in rates_curve_engine.py."""
    engine_path = 'U:/PythonN/src/dashboard/engines/rates_curve_engine.py'
    with open(engine_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # Fix: YCSW0065 -> YCSW0010 for HKD
    # YCSW0065 Index is "Onsh. PHP CCS" - NOT HKD!
    old = '"HKD": "YCSW0065 Index"'
    new = '"HKD": "YCSW0010 Index"'
    if old in content:
        content = content.replace(old, new)
        with open(engine_path, 'w', encoding='utf-8') as f:
            f.write(content)
        print(f'  Fixed engine HKD ticker: YCSW0065 -> YCSW0010')
    else:
        print(f'  Engine ticker already correct or not found')


def fix_registry_krw_ticker():
    """Fix the incorrect KRW ticker in curve_registry.json."""
    registry_path = 'U:/PythonN/config/curve_registry.json'
    with open(registry_path, 'r', encoding='utf-8') as f:
        registry = json.load(f)
    
    krw = registry['curves'].get('KRW-3m', {})
    old_ticker = krw.get('bbg_ticker', '')
    
    if old_ticker == 'YCSW0203 Index':
        registry['curves']['KRW-3m']['bbg_ticker'] = 'YCSW0057 Index'
        registry['curves']['KRW-3m']['name'] = 'South Korean Won Onshore Swap vs 91D CD (FIXED ticker)'
        with open(registry_path, 'w', encoding='utf-8') as f:
            json.dump(registry, f, indent=2)
        print(f'  Fixed registry KRW ticker: YCSW0203 -> YCSW0057')
    else:
        print(f'  Registry KRW ticker already correct or not found (current={old_ticker})')


def verify():
    """Verify what's in the DB."""
    with ENGINE.connect() as conn:
        rows = conn.execute(text("""
            SELECT curve_key, currency, source, bbg_ticker,
                   JSON_LENGTH(tenor_rates) as num_tenors,
                   LEFT(tenor_rates, 100) as sample
            FROM curve_objects
            WHERE curve_key IN ('HKD-3m', 'SGD-OIS', 'KRW-3m')
            ORDER BY curve_key
        """)).fetchall()
        
        for r in rows:
            print(f'  {r[0]:10s} | {r[1]:6s} | {r[2]:25s} | {r[3]:20s} | {r[4]:2d} tenors')
        
        total = conn.execute(text("SELECT COUNT(*) FROM curve_objects")).scalar()
        print(f'\n  Total curves in DB: {total}')


def main():
    print('=== Populating HKD-3m, SGD-OIS, KRW-3m from Bloomberg swap curves ===')
    print(f'Date: {TODAY}')
    
    # Step 1: Delete old govt yield data for these curves
    print('\n[1/5] Removing old govt yield snapshots...')
    with ENGINE.begin() as conn:
        for ckey in CURVES:
            deleted = conn.execute(text("""
                DELETE FROM curve_objects 
                WHERE curve_key = :ckey AND source = 'bloomberg_govt'
            """), {'ckey': ckey}).rowcount
            print(f'  Removed {deleted} bloomberg_govt snapshots for {ckey}')
    
    # Step 2: Fetch from Bloomberg bulkref
    print('\n[2/5] Fetching from Bloomberg bulkref...')
    all_tenor_rates = {}
    for ckey in CURVES:
        print(f'  Fetching {ckey} ({CURVES[ckey]["bbg_ticker"]})...')
        tenor_rates = fetch_curve_via_bulkref(ckey)
        if tenor_rates and len(tenor_rates) > 0:
            all_tenor_rates[ckey] = tenor_rates
            keys = sorted(tenor_rates.keys(), key=lambda x: (
                {'D': 0, 'W': 1, 'M': 2, 'Y': 3}.get(x[-1], 4),
                int(x[:-1]) if x[:-1].isdigit() else 0
            ))
            print(f'    {len(tenor_rates)} tenors:')
            for k in keys:
                print(f'      {k:5s} = {tenor_rates[k]:.4f}%')
        else:
            print(f'    WARNING: No data for {ckey}')
    
    # Step 3: Insert into curve_objects
    print('\n[3/5] Inserting into curve_objects...')
    with ENGINE.begin() as conn:
        for ckey, tenor_rates in all_tenor_rates.items():
            if tenor_rates:
                insert_curve_object(conn, ckey, tenor_rates)
                print(f'  Inserted {ckey}')
    
    # Step 4: Fix engine ticker map
    print('\n[4/5] Fixing engine and registry...')
    fix_engine_ticker_map()
    fix_registry_krw_ticker()
    
    # Step 5: Verify
    print('\n[5/5] Verification:')
    verify()
    
    print('\nDone.')
    ENGINE.dispose()


if __name__ == '__main__':
    main()
