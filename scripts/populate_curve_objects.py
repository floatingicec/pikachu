"""
ETL: Populate curve_objects table from available data sources.

Sources (in priority order):
1. Pricer V5.xlsm sheets (CNH.CCS, MYR.NDIRS, USD.SOFR) — most authoritative
2. Existing ir_curves discount factors (USD, CNY) — backfill

When Bloomberg reconnects, this will also fetch CURVE_TENOR_RATES via bulkref.
"""
import json
import os
import sys
from datetime import date, datetime

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, text
from src.core.cfg_base import sql_string

EXCEL_PATH = r'V:\Core worksheet\Pricer V5.xlsm'
REGISTRY_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              'config', 'curve_registry.json')

# Mapping: sheet_name -> (curve_key, currency, curve_type, bbg_ticker, curve_id)
PRICER_SHEET_CONFIG = {
    'Pricer':  ('CNH-CCS',  'CNH', 'CCS', 'YCSW0404 Index',  None),   # curve_id from Main sheet
    'Pricer2': ('MYR-NDIRS', 'MYR', 'NDIRS', 'YCSW0224 Index', 209),
    'Pricer3': ('USD-OIS',  'USD', 'OIS', 'YCSW0490 Index',  490),
}

# Map ccy from ir_curves to curve_registry entries
IR_CURVES_MAP = {
    'USD': {'curve_key': 'USD-IRS', 'curve_type': 'IRS', 'bbg_ticker': 'YCSW0049 Index', 'curve_id': 49},
    'CNY': {'curve_key': 'CNY-3m', 'curve_type': '3m', 'bbg_ticker': 'YCSW0139 Index', 'curve_id': 181},
}

# Known tenor labels for the daily_prices source
TENOR_LABELS = {
    'USSW2': '2Y', 'USSW3': '3Y', 'USSW4': '4Y', 'USSW5': '5Y',
    'USSW6': '6Y', 'USSW7': '7Y', 'USSW8': '8Y', 'USSW9': '9Y',
    'USSW10': '10Y', 'USSW30': '30Y',
    'M1000124': '1Y', 'M1000122': '2Y', 'M1000120': '5Y', 'M1000126': '10Y',  # CNY govt
}


def load_registry() -> dict:
    """Load the curve registry and build lookup maps."""
    with open(REGISTRY_PATH) as f:
        data = json.load(f)
    return data['curves']


def parse_pricer_sheet(ws, curve_key: str, currency: str, curve_type: str,
                       bbg_ticker: str, curve_id: int | None) -> list[dict]:
    """
    Parse a Pricer sheet to extract curve snapshots.
    
    Layout (all 3 pricer sheets follow the same pattern):
      Row 1:   CurveDate | UpdateTime
      Row 2:   Currency | Curve | TradeDate | date | LiveCurve | ...
      Row 9:   Tenor | Start Date | End Date | Live | Override | ...
      Row 10+: tenor data rows
      
      Column D (4) = Live rate (current)
      Column E (5) = Override/manual rate (same as Live in many cases)
      Column Q (17) = T-22 lagged rates
      Column S (19) = T-65 lagged rates
    """
    curve_date = None
    snapshots = []

    # Read curve date from row 1
    row1_a = ws.cell(row=1, column=1).value
    row1_b = ws.cell(row=1, column=2).value
    if isinstance(row1_b, datetime):
        curve_date = row1_b.date()
    elif isinstance(row1_b, date):
        curve_date = row1_b
    elif row1_a and str(row1_a).strip() == 'CurveDate' and isinstance(row1_b, datetime):
        curve_date = row1_b.date()

    # Read trade date from row 2
    trade_date = None
    for col in range(1, ws.max_column + 1):
        v = ws.cell(row=2, column=col).value
        if v and str(v).strip() == 'TradeDate':
            v2 = ws.cell(row=2, column=col + 1).value
            if isinstance(v2, datetime):
                trade_date = v2.date()
                break

    # The "Live" column header check
    live_col = None
    override_col = None
    t22_col = None
    t65_col = None
    tenor_col = None

    # Row 9 should be the header row
    for row_idx in range(8, 11):
        if row_idx > ws.max_row:
            break
        for col in range(1, min(ws.max_column + 1, 25)):
            v = ws.cell(row=row_idx, column=col).value
            if v is None:
                continue
            vs = str(v).strip().upper()
            if vs == 'TENOR' and not tenor_col:
                tenor_col = col
            elif vs in ('LIVE', 'RATE', 'LIVE CURVE'):
                live_col = col
            elif vs == 'OVERRIDE':
                override_col = col

    if not live_col or not tenor_col:
        print(f'  WARNING: Could not find header columns in {ws.title}')
        return []

    # Parse data rows (starting after header)
    for row_idx in range(10, ws.max_row + 1):
        tenor_val = ws.cell(row=row_idx, column=tenor_col).value
        if tenor_val is None:
            continue
        tenor_str = str(tenor_val).strip()
        # Validate it looks like a tenor
        if not any(c in tenor_str for c in ('D', 'W', 'M', 'Y', 'YR', 'MO')):
            # Skip non-tenor rows (e.g., FRA block rows below)
            continue

        live_val = ws.cell(row=row_idx, column=live_col).value
        if live_val is None:
            continue
        
        raw_val = live_val
        if isinstance(raw_val, (int, float)):
            pass  # Keep numeric
        elif isinstance(raw_val, str):
            try:
                raw_val = float(raw_val.replace('%', '').strip())
            except (ValueError, AttributeError):
                continue
        else:
            continue

        # Skip error values or unreasonable rates
        if isinstance(raw_val, (int, float)) and 0 < raw_val < 100:
            snapshots.append({
                'curve_key': curve_key,
                'currency': currency,
                'curve_type': curve_type,
                'as_of_date': trade_date or curve_date or date.today(),
                'source': 'pricer_sheet',
                'bbg_ticker': bbg_ticker,
                'curve_id': curve_id,
                'tenor': tenor_str,
                'rate': round(float(raw_val), 6),
            })

    return snapshots


def extract_from_pricer_sheets() -> list[dict]:
    """Extract curve snapshots from all Pricer sheets."""
    if not os.path.exists(EXCEL_PATH):
        print(f'WARNING: Excel not found at {EXCEL_PATH}, skipping pricer sheets')
        return []

    wb = openpyxl.load_workbook(EXCEL_PATH, data_only=True)
    all_snapshots = []

    for sheet_name, (ckey, ccy, ctype, bbg, cid) in PRICER_SHEET_CONFIG.items():
        if sheet_name not in wb.sheetnames:
            print(f'  WARNING: Sheet {sheet_name} not found')
            continue

        ws = wb[sheet_name]
        snapshots = parse_pricer_sheet(ws, ckey, ccy, ctype, bbg, cid)
        print(f'  {sheet_name} ({ckey}): {len(snapshots)} tenor rates extracted')
        all_snapshots.extend(snapshots)

    wb.close()
    return all_snapshots


def extract_from_ir_curves(engine) -> list[dict]:
    """Backfill curve_objects from existing ir_curves discount factors.
    
    Groups by (ccy, curve_date) to reconstruct the full curve snapshot.
    """
    all_snapshots = []
    with engine.connect() as conn:
        for ccy, mapping in IR_CURVES_MAP.items():
            rows = conn.execute(text("""
                SELECT curve_date, tenor, discount_factor
                FROM ir_curves
                WHERE ccy = :ccy
                ORDER BY curve_date, tenor
            """), {'ccy': ccy}).fetchall()

            if not rows:
                print(f'  {ccy}: no data in ir_curves, skipping')
                continue

            # Group by date
            from collections import defaultdict
            by_date = defaultdict(dict)
            for curve_date, tenor, df in rows:
                by_date[curve_date][tenor] = float(df)

            for as_of_date, tenors in by_date.items():
                if len(tenors) < 2:
                    continue  # Need at least 2 points for a curve
                all_snapshots.append({
                    'curve_key': mapping['curve_key'],
                    'currency': ccy,
                    'curve_type': mapping['curve_type'],
                    'as_of_date': as_of_date,
                    'source': 'daily_prices',
                    'bbg_ticker': mapping['bbg_ticker'],
                    'curve_id': mapping['curve_id'],
                    'tenor': None,  # Will be packed as JSON below
                    'rate': None,
                    '_tenor_rates': dict(tenors),  # Raw discount factors
                })
            print(f'  {ccy} ({mapping["curve_key"]}): {len(by_date)} date snapshots')

    return all_snapshots


def insert_curve_object(conn, obj: dict):
    """Insert a single curve_object row from a grouped snapshot."""
    conn.execute(text("""
        INSERT INTO curve_objects (curve_id, curve_key, currency, curve_type,
                                   as_of_date, source, bbg_ticker, tenor_rates)
        VALUES (:curve_id, :curve_key, :currency, :curve_type,
                :as_of_date, :source, :bbg_ticker, :tenor_rates)
        ON DUPLICATE KEY UPDATE
            tenor_rates = VALUES(tenor_rates),
            updated_at = CURRENT_TIMESTAMP
    """), {
        'curve_id': obj.get('curve_id') or 0,
        'curve_key': obj['curve_key'],
        'currency': obj['currency'],
        'curve_type': obj['curve_type'],
        'as_of_date': obj['as_of_date'],
        'source': obj['source'],
        'bbg_ticker': obj.get('bbg_ticker') or '',
        'tenor_rates': json.dumps(obj['tenor_rates']),
    })


def main():
    print('=== Curve Objects Population ===')
    engine = create_engine(f"{sql_string}pikachu_v2", echo=False)

    # --- Source 1: Pricer Sheets ---
    print('\n[1/3] Extracting from Pricer V5.xlsm...')
    pricer_snapshots = extract_from_pricer_sheets()

    # Group pricer snapshots by curve + date
    if pricer_snapshots:
        from collections import defaultdict
        by_curve_date = defaultdict(dict)
        meta_by_key = {}  # curve_key -> metadata
        for s in pricer_snapshots:
            key = (s['curve_key'], s['as_of_date'])
            by_curve_date[key][s['tenor']] = s['rate']
            if s['curve_key'] not in meta_by_key:
                meta_by_key[s['curve_key']] = {
                    'currency': s['currency'],
                    'curve_type': s['curve_type'],
                    'bbg_ticker': s['bbg_ticker'],
                    'curve_id': s.get('curve_id') or 0,
                }

        print(f'  Found {len(by_curve_date)} curve-date snapshots from Pricer sheets')

        with engine.begin() as conn:
            inserted = 0
            for (ckey, adate), tenors in by_curve_date.items():
                meta = meta_by_key.get(ckey, {})
                obj = {
                    'curve_id': meta.get('curve_id', 0),
                    'curve_key': ckey,
                    'currency': meta.get('currency', ''),
                    'curve_type': meta.get('curve_type', ''),
                    'as_of_date': adate,
                    'source': 'pricer_sheet',
                    'bbg_ticker': meta.get('bbg_ticker', ''),
                    'tenor_rates': dict(tenors),
                }
                insert_curve_object(conn, obj)
                inserted += 1
        print(f'  Inserted {inserted} pricer sheet curve snapshots')

    # --- Source 2: ir_curves backfill ---
    print('\n[2/3] Backfilling from ir_curves...')
    ir_snapshots = extract_from_ir_curves(engine)

    if ir_snapshots:
        with engine.begin() as conn:
            inserted = 0
            for s in ir_snapshots:
                obj = {
                    'curve_id': s.get('curve_id') or 0,
                    'curve_key': s['curve_key'],
                    'currency': s['currency'],
                    'curve_type': s['curve_type'],
                    'as_of_date': s['as_of_date'],
                    'source': 'daily_prices',
                    'bbg_ticker': s.get('bbg_ticker') or '',
                    'tenor_rates': {tenor: rate for tenor, rate in s.get('_tenor_rates', {}).items()},
                }
                insert_curve_object(conn, obj)
                inserted += 1
        print(f'  Inserted {inserted} ir_curves backfill snapshots')

    # --- Summary ---
    print('\n[3/3] Verifying population...')
    with engine.connect() as conn:
        total = conn.execute(text("SELECT COUNT(*) FROM curve_objects")).scalar()
        by_source = conn.execute(text("""
            SELECT source, COUNT(*) as cnt, COUNT(DISTINCT curve_key) as curves
            FROM curve_objects
            GROUP BY source
            ORDER BY source
        """)).fetchall()
        by_ccy = conn.execute(text("""
            SELECT currency, COUNT(*) as cnt, COUNT(DISTINCT curve_key) as curves,
                   MIN(as_of_date) as min_dt, MAX(as_of_date) as max_dt
            FROM curve_objects
            GROUP BY currency
            ORDER BY currency
        """)).fetchall()

    print(f'\nTotal curve_objects: {total}')
    print('\nBy source:')
    for r in by_source:
        print(f'  {r[0]:20s} {r[1]:8d} rows  {r[2]:3d} curves')
    print('\nBy currency:')
    for r in by_ccy:
        print(f'  {r[0]:8s} {r[1]:8d} rows  {r[2]:3d} curves  {str(r[3]):14s} to {str(r[4]):14s}')

    engine.dispose()


if __name__ == '__main__':
    main()
