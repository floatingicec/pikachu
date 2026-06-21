"""
Debug Bloomberg blpapi message structure.
"""
import sys; sys.path.insert(0, 'U:\\PythonN')
import blpapi

SESSION = blpapi.Session()
SESSION.start()
SESSION.openService('//blp/refdata')
svc = SESSION.getService('//blp/refdata')

req = svc.createRequest('HistoricalDataRequest')
req.getElement('securities').appendValue('USGG10YR Index')
req.getElement('fields').appendValue('PX_LAST')
req.set('startDate', '2026-06-10')
req.set('endDate', '2026-06-10')

SESSION.sendRequest(req)

print('=== Raw message dump ===')
while True:
    ev = SESSION.nextEvent(500)
    for msg in ev:
        print(f'Message type: {msg.messageType()}')
        print(msg)
        print('---')
    if ev.eventType() == blpapi.Event.RESPONSE:
        break

SESSION.stop()
