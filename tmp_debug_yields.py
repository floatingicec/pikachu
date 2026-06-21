"""
Debug Bloomberg yield fetch - check what's returned.
"""
import sys; sys.path.insert(0, 'U:/PythonN')
import blpapi

SESSION = blpapi.Session()
SESSION.start()
SESSION.openService('//blp/refdata')
svc = SESSION.getService('//blp/refdata')

# Test just one ticker
req = svc.createRequest('ReferenceDataRequest')
req.getElement('securities').appendValue('GTHKD3M Govt')
req.getElement('fields').appendValue('YLD_YTM_MID')

SESSION.sendRequest(req)

print('=== Debug response ===')
while True:
    ev = SESSION.nextEvent(500)
    for msg in ev:
        if msg.messageType() == 'ReferenceDataResponse':
            print(msg)
            print()
            sd = msg.getElement('securityData')
            sec = sd.getValueAsElement(0)
            print(f'Has fieldExceptions: {sec.hasElement("fieldExceptions")}')
            if sec.hasElement('fieldExceptions'):
                fe = sec.getElement('fieldExceptions')
                print(f'fieldExceptions count: {fe.numValues()}')
                for j in range(fe.numValues()):
                    fe_item = fe.getValueAsElement(j)
                    fid = fe_item.getElementAsString('fieldId')
                    if fe_item.hasElement('errorInfo'):
                        err = fe_item.getElement('errorInfo')
                        cat = err.getElementAsString('category') if err.hasElement('category') else ''
                        msg2 = err.getElementAsString('message') if err.hasElement('message') else ''
                        print(f'  fieldId={fid}, category={cat}, message={msg2}')
            
            print(f'Has fieldData: {sec.hasElement("fieldData")}')
            if sec.hasElement('fieldData'):
                fd = sec.getElement('fieldData')
                for f in ['YLD_YTM_MID', 'PX_LAST', 'NAME']:
                    print(f'  Has {f}: {fd.hasElement(f)}')
                    if fd.hasElement(f):
                        try:
                            print(f'    = {fd.getElementAsFloat(f)}')
                        except:
                            print(f'    = {fd.getElementAsString(f)}')

    if ev.eventType() == blpapi.Event.RESPONSE:
        break

SESSION.stop()
