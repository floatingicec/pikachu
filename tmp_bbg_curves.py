"""
Fetch YCSW curve tenor rates from Bloomberg.
These are "super-tickers" that return full curve data.
"""
import sys; sys.path.insert(0, 'U:\\PythonN')
import blpapi
import json

SESSION = blpapi.Session()
SESSION.start()
SESSION.openService('//blp/refdata')
svc = SESSION.getService('//blp/refdata')

# YCSW tickers for our target curves
curves = {
    'HKD-3m':  'YCSW0010 Index',
    'SGD-OIS': 'YCSW0527 Index',
    'KRW-3m':  'YCSW0203 Index',
    'USD-OIS': 'YCSW0490 Index',  # known working
    'CNH-CCS': 'YCSW0404 Index', # known working
}

# 1. Try ReferenceDataRequest with CURVE_TENOR_RATES field
print('=== ReferenceDataRequest with CURVE_TENOR_RATES ===')
req = svc.createRequest('ReferenceDataRequest')
for key, tkr in curves.items():
    req.getElement('securities').appendValue(tkr)
# Common curve fields
fields = ['CURVE_TENOR_RATES', 'CURVE_TENOR_YIELDS', 'PX_LAST', 'NAME', 'CURVE_STATUS']
for f in fields:
    req.getElement('fields').appendValue(f)

SESSION.sendRequest(req)

while True:
    ev = SESSION.nextEvent(500)
    for msg in ev:
        if msg.messageType() == 'ReferenceDataResponse':
            sd = msg.getElement('securityData')
            for i in range(sd.numValues()):
                sec = sd.getValueAsElement(i)
                tkr = sec.getElementAsString('security')
                print(f'\n--- {tkr} ---')
                
                if sec.hasElement('fieldExceptions'):
                    fe = sec.getElement('fieldExceptions')
                    for j in range(fe.numValues()):
                        fe_item = fe.getValueAsElement(j)
                        fid = fe_item.getElementAsString('fieldId')
                        err = fe_item.getElement('errorInfo').getElementAsString('message')
                        print(f'  Field {fid}: {err}')
                
                if sec.hasElement('fieldData'):
                    fd = sec.getElement('fieldData')
                    
                    # CURVE_TENOR_RATES
                    if fd.hasElement('CURVE_TENOR_RATES'):
                        ctr = fd.getElement('CURVE_TENOR_RATES')
                        rates = {}
                        for j in range(ctr.numValues()):
                            point = ctr.getValueAsElement(j)
                            tenor = point.getElementAsString('Tenor')
                            if point.hasElement('Value'):
                                val = point.getElement('Value').getValue()
                                rates[tenor] = float(val) if isinstance(val, (int,float)) else str(val)
                        print(f'  CURVE_TENOR_RATES ({len(rates)} points):')
                        for t, v in sorted(rates.items(), key=lambda x: (x[0][-1], int(x[0][:-1]) if x[0][:-1].isdigit() else 0)):
                            print(f'    {t:8s} = {v}')
                    
                    # CURVE_TENOR_YIELDS
                    if fd.hasElement('CURVE_TENOR_YIELDS'):
                        cty = fd.getElement('CURVE_TENOR_YIELDS')
                        yields = {}
                        for j in range(cty.numValues()):
                            point = cty.getValueAsElement(j)
                            tenor = point.getElementAsString('Tenor')
                            if point.hasElement('Value'):
                                val = point.getElement('Value').getValue()
                                yields[tenor] = float(val) if isinstance(val, (int,float)) else str(val)
                        print(f'  CURVE_TENOR_YIELDS ({len(yields)} points):')
                        for t, v in sorted(yields.items(), key=lambda x: (x[0][-1], int(x[0][:-1]) if x[0][:-1].isdigit() else 0)):
                            print(f'    {t:8s} = {v}')
                    
                    # PX_LAST
                    if fd.hasElement('PX_LAST'):
                        print(f'  PX_LAST = {fd.getElementAsFloat("PX_LAST")}')
                    
                    # NAME
                    if fd.hasElement('NAME'):
                        print(f'  NAME = {fd.getElementAsString("NAME")}')
    
    if ev.eventType() == blpapi.Event.RESPONSE:
        break

SESSION.stop()
print('\nDone')
