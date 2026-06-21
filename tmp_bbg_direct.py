"""
Test direct Bloomberg blpapi for HKD/SGD/KRW curve data.
"""
import sys; sys.path.insert(0, 'U:\\PythonN')
import blpapi
import pandas as pd
from datetime import datetime, timedelta

SESSION = blpapi.Session()
SESSION.start()

# Try to open service
try:
    SESSION.openService('//blp/refdata')
    svc = SESSION.getService('//blp/refdata')
    print('Service //blp/refdata opened')
except Exception as e:
    print(f'Service error: {e}')

def bdh_request(ticker, field, start_date, end_date):
    """Direct blpapi historical data request."""
    req = svc.createRequest('HistoricalDataRequest')
    req.getElement('securities').appendValue(ticker)
    req.getElement('fields').appendValue(field)
    req.set('startDate', start_date)
    req.set('endDate', end_date)
    
    SESSION.sendRequest(req)
    
    results = {}
    while True:
        ev = SESSION.nextEvent(500)
        for msg in ev:
            if msg.messageType() == 'HistoricalDataResponse':
                data = msg.getElement('securityData')
                ticker_ret = data.getElementAsString('security')
                field_data = data.getElement('fieldData')
                values = {}
                for i in range(field_data.numValues()):
                    item = field_data.getValueAsElement(i)
                    date = item.getElementAsString('date')
                    val = item.getElementAsFloat(field) if item.hasElement(field) else None
                    values[date] = val
                results[ticker_ret] = values
        if ev.eventType() == blpapi.Event.RESPONSE:
            break
    return results

# Test with known good tickers
print('\n=== Test: USGG10YR Index (known to work) ===')
try:
    result = bdh_request('USGG10YR Index', 'PX_LAST', '2026-06-10', '2026-06-10')
    print(f'  {result}')
except Exception as e:
    print(f'  Error: {e}')

# Test HKDI3M
print('\n=== Test: HKDI3M Index (HIBOR 3M) ===')
try:
    result = bdh_request('HKDI3M Index', 'PX_LAST', '2026-06-10', '2026-06-10')
    print(f'  {result}')
except Exception as e:
    print(f'  Error: {e}')

# Test HKD swap rates - YCSW codes from registry
print('\n=== Test: YCSW0010 Index (HKD-3m curve key) ===')
try:
    result = bdh_request('YCSW0010 Index', 'PX_LAST', '2026-06-10', '2026-06-10')
    print(f'  {result}')
except Exception as e:
    print(f'  Error: {e}')

# Try HKD government bond yields
print('\n=== Test: HKGGB/Reuters codes ===')
for tkr in ['HKGG3M Index', 'HKGG6M Index', 'HKGG1YR Index', 'HKGG2YR Index', 
            'HKGG3YR Index', 'HKGG5YR Index', 'HKGG10YR Index',
            'HKGOVT Index', 'GTHK3M Index', 'GTHK6M Index',
            'GTDEM2YR Index', 'GTDEM5YR Index', 'GTDEM10YR Index',
            'GTJPY2YR Index', 'GTJPY5YR Index', 'GTJPY10YR Index']:
    try:
        result = bdh_request(tkr, 'PX_LAST', '2026-06-10', '2026-06-10')
        if result and any(v for v in result.values() if v):
            print(f'  {tkr:30s} => {result}')
    except:
        pass

SESSION.stop()
print('\nDone')
