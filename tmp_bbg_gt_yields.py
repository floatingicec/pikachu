"""
Try Bloomberg GT (Generic Treasury) tickers with YLD_YTM field for yield data.
"""
import sys; sys.path.insert(0, 'U:\\PythonN')
import blpapi

SESSION = blpapi.Session()
SESSION.start()
SESSION.openService('//blp/refdata')
svc = SESSION.getService('//blp/refdata')

# GT tickers with YLD fields
test = {
    # HKD
    'GTHKD3M Govt': 'HKD 3M T-bill',
    'GTHKD6M Govt': 'HKD 6M T-bill', 
    'GTHKD1YR Govt': 'HKD 1Y bond',
    'GTHKD2YR Govt': 'HKD 2Y bond',
    'GTHKD3YR Govt': 'HKD 3Y bond',
    'GTHKD5YR Govt': 'HKD 5Y bond',
    'GTHKD7YR Govt': 'HKD 7Y bond',
    'GTHKD10YR Govt': 'HKD 10Y bond',
    # SGD
    'GTSGD3M Govt': 'SGD 3M T-bill',
    'GTSGD6M Govt': 'SGD 6M T-bill',
    'GTSGD1YR Govt': 'SGD 1Y bond',
    'GTSGD2YR Govt': 'SGD 2Y bond',
    'GTSGD3YR Govt': 'SGD 3Y bond',
    'GTSGD5YR Govt': 'SGD 5Y bond',
    'GTSGD7YR Govt': 'SGD 7Y bond',
    'GTSGD10YR Govt': 'SGD 10Y bond',
    # KRW
    'GTKRW3M Govt': 'KRW 3M T-bill',
    'GTKRW6M Govt': 'KRW 6M T-bill',
    'GTKRW1YR Govt': 'KRW 1Y bond',
    'GTKRW2YR Govt': 'KRW 2Y bond',
    'GTKRW3YR Govt': 'KRW 3Y bond',
    'GTKRW5YR Govt': 'KRW 5Y bond',
    'GTKRW7YR Govt': 'KRW 7Y bond',
    'GTKRW10YR Govt': 'KRW 10Y bond',
    # Known working
    'USGG2YR Index': 'US 2Y',
    'USGG10YR Index': 'US 10Y',
}

# Try multiple fields to find yields
fields = ['NAME', 'PX_LAST', 'YLD_YTM_MID', 'YLD_CNV_MID', 'YLD_CNV_LAST', 'BID_YIELD', 'ASK_YIELD', 'MID_YIELD']

req = svc.createRequest('ReferenceDataRequest')
for t in test:
    req.getElement('securities').appendValue(t)
for f in fields:
    req.getElement('fields').appendValue(f)

SESSION.sendRequest(req)

print('=== GT Govt tickers with yield fields ===')
while True:
    ev = SESSION.nextEvent(500)
    for msg in ev:
        if msg.messageType() == 'ReferenceDataResponse':
            sd = msg.getElement('securityData')
            for i in range(sd.numValues()):
                sec = sd.getValueAsElement(i)
                tkr = sec.getElementAsString('security')
                label = test.get(tkr, '')
                field_vals = {}
                fe_errors = []
                
                if sec.hasElement('fieldExceptions'):
                    fe = sec.getElement('fieldExceptions')
                    for j in range(fe.numValues()):
                        fe_item = fe.getValueAsElement(j)
                        fe_errors.append(fe_item.getElementAsString('fieldId'))
                
                if sec.hasElement('fieldData'):
                    fd = sec.getElement('fieldData')
                    for f in fields:
                        if fd.hasElement(f):
                            try:
                                v = fd.getElementAsFloat(f)
                                if v is not None:
                                    field_vals[f] = v
                            except:
                                pass
                
                # Find the best yield value
                yield_val = None
                for yf in ['MID_YIELD', 'YLD_YTM_MID', 'YLD_CNV_MID', 'BID_YIELD', 'ASK_YIELD', 'YLD_CNV_LAST']:
                    if yf in field_vals:
                        yield_val = field_vals[yf]
                        break
                
                px_last = field_vals.get('PX_LAST', None)
                name = field_vals.get('NAME', '')
                
                if yield_val is not None or px_last is not None:
                    status = f'YLD={yield_val:>10.4f}' if yield_val is not None else f'PX={px_last:>10.4f}'
                    print(f'  {tkr:25s} {status:20s}  {label}')
    
    if ev.eventType() == blpapi.Event.RESPONSE:
        break

SESSION.stop()
