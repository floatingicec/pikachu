"""
Test Bloomberg HKD swap rate tickers and S0145 forward rate tickers.
The user says HKD-3m is curve ID 145, using HDSW1 Curncy for swaps.
"""
import sys; sys.path.insert(0, 'U:/PythonN')
import blpapi
from datetime import datetime

SESSION = blpapi.Session()
SESSION.start()
SESSION.openService('//blp/refdata')
svc = SESSION.getService('//blp/refdata')

# Test various tickers
tickers = {
    # HKD Swap rates (the user mentioned HDSW)
    'HDSW1 Curncy': 'HKD 1Y Swap',
    'HDSW2 Curncy': 'HKD 2Y Swap',
    'HDSW3 Curncy': 'HKD 3Y Swap',
    'HDSW4 Curncy': 'HKD 4Y Swap',
    'HDSW5 Curncy': 'HKD 5Y Swap',
    'HDSW7 Curncy': 'HKD 7Y Swap',
    'HDSW10 Curncy': 'HKD 10Y Swap',
    'HDSW15 Curncy': 'HKD 15Y Swap',
    'HDSW30 Curncy': 'HKD 30Y Swap',
    
    # Bloomberg curve forward tickers (S0145 = curve 145)
    'S0145FS 1Y1Y Curncy': 'HKD curve 145 1Y1Y fwd',
    'S0145FS 2Y1Y Curncy': 'HKD curve 145 2Y1Y fwd',
    'S0145FS 5Y5Y Curncy': 'HKD curve 145 5Y5Y fwd',
    'S0145FS 1Y Curncy': 'HKD curve 145 1Y point',
    'S0145FS 3Y Curncy': 'HKD curve 145 3Y point',
    'S0145FS 5Y Curncy': 'HKD curve 145 5Y point',
    'S0145FS 10Y Curncy': 'HKD curve 145 10Y point',
    
    # Also try other variants
    'HDSW1M Curncy': 'HKD 1M Deposit',
    'HDSW3M Curncy': 'HKD 3M Deposit',
    'HDSW6M Curncy': 'HKD 6M Deposit',
    'HDSW12M Curncy': 'HKD 12M Deposit',
    
    # YCSW ticker - what does the engine use for HKD?
    'YCSW0065 Index': 'HKD curve (engine default)',
    
    # Also check the HIBOR fixing
    'HKDI3M Index': 'HIBOR 3M fixing',
}

# ReferenceDataRequest with multiple fields
fields = ['NAME', 'PX_LAST', 'YLD_YTM_MID']

req = svc.createRequest('ReferenceDataRequest')
for t in tickers:
    req.getElement('securities').appendValue(t)
for f in fields:
    req.getElement('fields').appendValue(f)

SESSION.sendRequest(req)

print('=== HKD Swap and Forward Tickers ===')
results = {}
while True:
    ev = SESSION.nextEvent(500)
    for msg in ev:
        if msg.messageType() == 'ReferenceDataResponse':
            sd = msg.getElement('securityData')
            for i in range(sd.numValues()):
                sec = sd.getValueAsElement(i)
                tkr = sec.getElementAsString('security')
                name = ''
                value = None
                has_err = False
                
                if sec.hasElement('fieldExceptions') and sec.getElement('fieldExceptions').numValues() > 0:
                    has_err = True
                
                if sec.hasElement('fieldData'):
                    fd = sec.getElement('fieldData')
                    if fd.hasElement('NAME'):
                        name = fd.getElementAsString('NAME')
                    for f in fields:
                        if fd.hasElement(f) and f != 'NAME':
                            try:
                                value = fd.getElementAsFloat(f)
                                break
                            except:
                                pass
                
                label = tickers.get(tkr, '')
                if value is not None:
                    print(f'  OK {tkr:30s} = {value:>10.4f}  {name}')
                elif has_err:
                    print(f'  -- {tkr:30s} = N/A       {name}')
                else:
                    print(f'  -- {tkr:30s} = N/A       {name}')

SESSION.stop()

# Also check what YCSW tickers exist in the existing curves
print('\n=== Done ===')
# Let me understand the Bloomberg curve number format.
# The user says HKD-3m is curve ID 145.
# S0145FS 1Y1Y Curncy would be for curve 145.

# Check if YCSW0065 IS actually a different curve
print('\nDone')
