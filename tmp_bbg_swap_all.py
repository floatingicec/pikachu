"""
Find SGD and KRW swap rate tickers + bulkref test + S0145FS field test.
"""
import sys; sys.path.insert(0, 'U:/PythonN')
import blpapi
import pandas as pd

SESSION = blpapi.Session()
SESSION.start()
SESSION.openService('//blp/refdata')
svc = SESSION.getService('//blp/refdata')

# Test all swap tickers
tickers = {
    # SGD swap rates - try various formats
    'SDSW1 Curncy': 'SGD 1Y Swap',
    'SDSW2 Curncy': 'SGD 2Y Swap',
    'SDSW3 Curncy': 'SGD 3Y Swap',
    'SDSW5 Curncy': 'SGD 5Y Swap',
    'SDSW7 Curncy': 'SGD 7Y Swap',
    'SDSW10 Curncy': 'SGD 10Y Swap',
    'SDSW15 Curncy': 'SGD 15Y Swap',
    'SDSW1M Curncy': 'SGD 1M',
    'SDSW3M Curncy': 'SGD 3M',
    'SDSW6M Curncy': 'SGD 6M',
    'SDSW12M Curncy': 'SGD 12M',
    'SGD1Y BGN Curncy': 'SGD 1Y BGN',
    'SGD3M BGN Curncy': 'SGD 3M BGN',
    'SGD6M BGN Curncy': 'SGD 6M BGN',
    'SGD12M BGN Curncy': 'SGD 12M BGN',
    # SORA OIS
    'SORA Curncy': 'SORA O/N',
    'SORA1Y Curncy': 'SORA 1Y',
    'SORA5Y Curncy': 'SORA 5Y',
    'SORA10Y Curncy': 'SORA 10Y',
    
    # KRW swap rates
    'KRSW1 Curncy': 'KRW 1Y Swap',
    'KRSW2 Curncy': 'KRW 2Y Swap',
    'KRSW3 Curncy': 'KRW 3Y Swap',
    'KRSW5 Curncy': 'KRW 5Y Swap',
    'KRSW7 Curncy': 'KRW 7Y Swap',
    'KRSW10 Curncy': 'KRW 10Y Swap',
    'KRSW15 Curncy': 'KRW 15Y Swap',
    'KRSW1M Curncy': 'KRW 1M',
    'KRSW3M Curncy': 'KRW 3M',
    'KRSW6M Curncy': 'KRW 6M',
    'KRSW12M Curncy': 'KRW 12M',
    'KRW1Y BGN Curncy': 'KRW 1Y BGN',
    'KRW3M BGN Curncy': 'KRW 3M BGN',
    'KRW6M BGN Curncy': 'KRW 6M BGN',
    # KWCDC
    'KWCDC3M Index': 'KWCDC 3M',
    'KWCDC91D Index': 'KWCDC 91D',
    
    # S0145 forward tickers - try different field
    'S0145FS 1Y Curncy': 'HKD curve145 1Y',
    
    # Also test YCSW tickers with bulkref-style fields
    'YCSW0010 Index': 'HKD vs 3M HIBOR',
    'YCSW0049 Index': 'USD IRS',
    'YCSW0527 Index': 'SGD OIS SORA',
    
    # Try additional SGD/KRW curve IDs
    'HDSW0M Curncy': 'HKD O/N',
    'HDSW01M Curncy': 'HKD 1M',
}

req = svc.createRequest('ReferenceDataRequest')
for t in tickers:
    req.getElement('securities').appendValue(t)
req.getElement('fields').appendValue('NAME')
req.getElement('fields').appendValue('PX_LAST')

SESSION.sendRequest(req)

print('=== SGD/KRW Swap Tickers ===')
while True:
    ev = SESSION.nextEvent(500)
    for msg in ev:
        if msg.messageType() == 'ReferenceDataResponse':
            sd = msg.getElement('securityData')
            for i in range(sd.numValues()):
                sec = sd.getValueAsElement(i)
                tkr = sec.getElementAsString('security')
                has_err = sec.hasElement('fieldExceptions') and sec.getElement('fieldExceptions').numValues() > 0
                value = None
                name = ''
                if sec.hasElement('fieldData'):
                    fd = sec.getElement('fieldData')
                    if fd.hasElement('NAME'):
                        name = fd.getElementAsString('NAME')
                    if fd.hasElement('PX_LAST'):
                        value = fd.getElementAsFloat('PX_LAST')
                label = tickers.get(tkr, '')
                status = f'= {value:.4f}' if value is not None else '= N/A'
                if value is not None and value != 0:
                    print(f'  OK {tkr:25s} {status:>12s}  {name}')
                else:
                    pass  # Skip N/A for cleaner output
    if ev.eventType() == blpapi.Event.RESPONSE:
        break

# Test: what does bulkref return for YCSW0010?
print('\n=== Test: api_bloomberg.bulkref for YCSW0010 ===')
try:
    from src.core import api_bloomberg as bw
    result = bw.bulkref('YCSW0010 Index', 'CURVE_TENOR_RATES')
    if result is not None and not result.empty:
        print(f'  bulkref returned {len(result)} rows')
        print(result.head(20))
    else:
        print('  bulkref returned None/empty')
except Exception as e:
    print(f'  bulkref error: {e}')

SESSION.stop()
print('\nDone')
