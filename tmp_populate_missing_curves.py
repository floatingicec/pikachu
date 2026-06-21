"""
Populate HKD-3m, SGD-OIS, KRW-3m curves in curve_objects using real Bloomberg data.
This is a one-time ETL script using live Bloomberg GT yield tickers.

Usage:
    cd U:\PythonN
    python tmp_populate_missing_curves.py
"""
import sys, os, json
sys.path.insert(0, 'U:/PythonN')
from datetime import datetime, date

import blpapi
from sqlalchemy import create_engine, text
from src.core.cfg_base import sql_string

ENGINE = create_engine(f'{sql_string}pikachu_v2')

# --- Configuration ---
TODAY = date.today()

# Target curves: curve_key -> registry info
TARGET_CURVES = {
    'HKD-3m': {
        'curve_id': 10,
        'currency': 'HKD',
        'curve_type': '3m',
        'bbg_ticker': 'YCSW0010 Index',
        'description': 'HKD Swap vs 3m (HIBOR)',
        'tenors': {
            '3M': 'GTHKD3M Govt',
            '6M': 'GTHKD6M Govt',
            '1Y': 'GTHKD1YR Govt',
            '2Y': 'GTHKD2YR Govt',
            '3Y': 'GTHKD3YR Govt',
            # No GTHKD5Y/7Y/10Y available
        },
    },
    'SGD-OIS': {
        'curve_id': 527,
        'currency': 'SGD',
        'curve_type': 'OIS',
        'bbg_ticker': 'YCSW0527 Index',
        'description': 'SGD OIS SORA',
        'tenors': {
            '3M': 'GTSGD3M Govt',
            '6M': 'GTSGD6M Govt',
            '1Y': 'GTSGD1YR Govt',
            '2Y': 'GTSGD2YR Govt',
            '5Y': 'GTSGD5YR Govt',
            '10Y': 'GTSGD10YR Govt',
        },
    },
    'KRW-3m': {
        'curve_id': 57,
        'currency': 'KRW',
        'curve_type': '3m',
        'bbg_ticker': 'YCSW0203 Index',
        'description': 'KRW Onshore Swap vs 3m (KWCDC/NDIRS)',
        'tenors': {
            '3M': 'GTKRW3M Govt',
            '6M': 'GTKRW6M Govt',
            '1Y': 'GTKRW1YR Govt',
            '2Y': 'GTKRW2YR Govt',
            '3Y': 'GTKRW3YR Govt',
            '5Y': 'GTKRW5YR Govt',
            '10Y': 'GTKRW10YR Govt',
        },
    },
}


def fetch_yields_from_bloomberg() -> dict:
    """Fetch all GT yield tickers from Bloomberg and return {curve_key: {tenor: yield}}."""
    session = blpapi.Session()
    session.start()
    session.openService('//blp/refdata')
    svc = session.getService('//blp/refdata')

    # Build a reverse map: bbg_ticker -> (curve_key, tenor)
    tkr_map = {}
    for ckey, ccfg in TARGET_CURVES.items():
        for tenor, bbg_tkr in ccfg['tenors'].items():
            tkr_map[bbg_tkr] = (ckey, tenor)

    all_tickers = list(tkr_map.keys())

    req = svc.createRequest('ReferenceDataRequest')
    for t in all_tickers:
        req.getElement('securities').appendValue(t)
    req.getElement('fields').appendValue('YLD_YTM_MID')

    session.sendRequest(req)

    # {curve_key: {tenor: yield_value}}
    results = {ckey: {} for ckey in TARGET_CURVES}
    # Additional: also store source_tickers
    source_tickers = {}

    while True:
        ev = session.nextEvent(500)
        for msg in ev:
            if msg.messageType() == 'ReferenceDataResponse':
                sd = msg.getElement('securityData')
                for i in range(sd.numValues()):
                    sec = sd.getValueAsElement(i)
                    tkr = sec.getElementAsString('security')
                    if tkr not in tkr_map:
                        continue
                    ckey, tenor = tkr_map[tkr]

                    if sec.hasElement('fieldExceptions') and sec.getElement('fieldExceptions').numValues() > 0:
                        # Field not available - skip
                        continue

                    if sec.hasElement('fieldData'):
                        fd = sec.getElement('fieldData')
                        if fd.hasElement('YLD_YTM_MID'):
                            val = fd.getElementAsFloat('YLD_YTM_MID')
                            if val is not None:
                                results[ckey][tenor] = val
                                source_tickers[f'{ckey}/{tenor}'] = tkr

        if ev.eventType() == blpapi.Event.RESPONSE:
            break

    session.stop()

    # Print summary
    print('=== Bloomberg yields fetched ===')
    for ckey, tenors in results.items():
        print(f'  {ckey}: {len(tenors)} tenors')
        for t, v in sorted(tenors.items(), key=lambda x: (x[0][-1], int(x[0][:-1]) if x[0][:-1].isdigit() else 0)):
            print(f'    {t:5s} = {v:.4f}%  ({source_tickers.get(f"{ckey}/{t}", "")})')
        missing = [t for t in TARGET_CURVES[ckey]['tenors'] if t not in tenors]
        if missing:
            print(f'    (missing: {", ".join(missing)})')
    return results


def insert_curve_snapshot(conn, curve_key: str, tenor_rates: dict):
    """Insert a single curve snapshot into curve_objects."""
    ccfg = TARGET_CURVES[curve_key]
    curve_date = TODAY

    tenor_rates_json = json.dumps(tenor_rates)

    conn.execute(text("""
        INSERT INTO curve_objects 
            (curve_id, curve_key, currency, curve_type, as_of_date, source, bbg_ticker, tenor_rates)
        VALUES 
            (:curve_id, :curve_key, :currency, :curve_type, :as_of_date, :source, :bbg_ticker, :tenor_rates)
        ON DUPLICATE KEY UPDATE
            tenor_rates = VALUES(tenor_rates),
            updated_at = CURRENT_TIMESTAMP
    """), {
        'curve_id': ccfg['curve_id'],
        'curve_key': curve_key,
        'currency': ccfg['currency'],
        'curve_type': ccfg['curve_type'],
        'as_of_date': curve_date,
        'source': 'bloomberg_govt',
        'bbg_ticker': ccfg['bbg_ticker'],
        'tenor_rates': tenor_rates_json,
    })


def main():
    print(f'Populating missing curves from Bloomberg GT yields ({TODAY})')
    print(f'Targets: {", ".join(TARGET_CURVES.keys())}')

    # Step 1: Fetch yields from Bloomberg
    print('\n[1/3] Fetching yields from Bloomberg...')
    results = fetch_yields_from_bloomberg()

    # Step 2: Insert into curve_objects
    print('\n[2/3] Inserting into curve_objects...')
    with ENGINE.begin() as conn:
        for ckey, tenors in results.items():
            if not tenors:
                print(f'  WARNING: {ckey} has zero tenor points â€” skipping')
                continue
            insert_curve_snapshot(conn, ckey, tenors)
            print(f'  Inserted {ckey}: {len(tenors)} tenors')

    # Step 3: Verify
    print('\n[3/3] Verifying...')
    with ENGINE.connect() as conn:
        rows = conn.execute(text("""
            SELECT curve_key, currency, as_of_date, source, bbg_ticker,
                   JSON_LENGTH(tenor_rates) as num_tenors,
                   LEFT(tenor_rates, 80) as sample
            FROM curve_objects
            WHERE curve_key IN ('HKD-3m', 'SGD-OIS', 'KRW-3m')
            ORDER BY curve_key
        """)).fetchall()

        print(f'  {"Curve Key":16s} {"Currency":10s} {"As Of":12s} {"Source":25s} {"Tenors":8s} {"Sample"}')
        print('  ' + '-' * 100)
        for r in rows:
            print(f'  {r[0]:16s} {r[1]:10s} {str(r[2]):12s} {r[3]:25s} {str(r[4]):20s} {r[5]:3d} tenors')
            print(f'    {r[6]}')

        total = conn.execute(text("SELECT COUNT(*) FROM curve_objects")).scalar()
        print(f'\n  Total curves in database: {total}')

    ENGINE.dispose()
    print('\nDone.')


if __name__ == '__main__':
    main()
