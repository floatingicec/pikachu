"""
Test Bloomberg ReferenceDataRequest for HKD/SGD/KRW tickers.
"""
import sys; sys.path.insert(0, 'U:\\PythonN')
import blpapi

SESSION = blpapi.Session()
SESSION.start()
SESSION.openService('//blp/refdata')
svc = SESSION.getService('//blp/refdata')

# ReferenceDataRequest - simpler, just query current values
req = svc.createRequest('ReferenceDataRequest')
req.getElement('securities').appendValue('USGG10YR Index')
req.getElement('fields').appendValue('PX_LAST')
SESSION.sendRequest(req)

print('=== ReferenceDataResponse ===')
while True:
    ev = SESSION.nextEvent(500)
    for msg in ev:
        print(f'Message type: {msg.messageType()}')
        print(msg)
        print('---')
    if ev.eventType() == blpapi.Event.RESPONSE:
        break

print('\n=== Now try multiple HKD/SGD/KRW tickers ===')
# Try various tickers that might have swap/rate data
tickers = [
    'HKDI3M Index',       # HIBOR 3M fixing
    'HKIBOR3M Index',     # alternate
    'HIBOR3M Index',      # alternate
    'SGD3M Index',        # SGD SIBOR 3M
    'SOR3M Index',        # SGD SOR 
    'KWCDC3M Index',      # KRW CDC 3M
    'KRWCDC3M Index',     # alternate
    'KRW3M Index',        # KRW 3M
    'GTHKD3M Govt',       # HK government 3M yield
    'GTHKD2YR Govt',      # HK 2Y yield
    'GTHKD5YR Govt',      # HK 5Y yield
    'GTHKD10YR Govt',     # HK 10Y yield
    'GTSGD3M Govt',       # SG government 3M
    'GTSGD2YR Govt',      # SG 2Y
    'GTSGD5YR Govt',      # SG 5Y
    'GTSGD10YR Govt',     # SG 10Y
    'GTKRW3M Govt',       # KRW 3M
    'GTKRW2YR Govt',      # KRW 2Y
    'GTKRW5YR Govt',      # KRW 5Y
    'GTKRW10YR Govt',     # KRW 10Y
    'HKGOVT Index',       # HK govt bond index
    'SGOVT Index',        # SG govt bond index
    'KOGOVT Index',       # Korea govt bond index
    'HKSW3M Index',       # HK swap 3M
    'KOSW3M Index',       # Korea swap 3M
]

# Test in batch
req2 = svc.createRequest('ReferenceDataRequest')
for t in tickers:
    req2.getElement('securities').appendValue(t)
req2.getElement('fields').appendValue('PX_LAST')

SESSION.sendRequest(req2)

while True:
    ev = SESSION.nextEvent(500)
    for msg in ev:
        if msg.messageType() == 'ReferenceDataResponse':
            sd = msg.getElement('securityData')
            for i in range(sd.numValues()):
                sec = sd.getValueAsElement(i)
                ticker = sec.getElementAsString('security')
                if sec.hasElement('fieldData') and sec.getElement('fieldData').hasElement('PX_LAST'):
                    val = sec.getElement('fieldData').getElementAsFloat('PX_LAST')
                    print(f'  {ticker:35s} = {val}')
    if ev.eventType() == blpapi.Event.RESPONSE:
        break

SESSION.stop()
print('\nDone')
