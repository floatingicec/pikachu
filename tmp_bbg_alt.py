"""
Try alternative Bloomberg approaches for curve data.
"""
import sys; sys.path.insert(0, 'U:\\PythonN')
import blpapi

SESSION = blpapi.Session()
SESSION.start()

# Try //blp/compr service
print('=== Trying //blp/compr service ===')
try:
    SESSION.openService('//blp/compr')
    svc = SESSION.getService('//blp/compr')
    print('Service //blp/compr opened')
    
    req = svc.createRequest('CompositeRequest')
    req.getElement('securities').appendValue('YCSW0010 Index')
    req.getElement('fields').appendValue('CURVE_TENOR_RATES')
    SESSION.sendRequest(req)
    
    while True:
        ev = SESSION.nextEvent(500)
        for msg in ev:
            print(f'  {msg.messageType()}: {msg}')
        if ev.eventType() == blpapi.Event.RESPONSE:
            break
except Exception as e:
    print(f'  Error: {e}')

# Try BQL (Bloomberg Query Language)
print('\n=== Trying BQL service ===')
try:
    SESSION.openService('//blp/bql')
    print('Service //blp/bql opened')
except Exception as e:
    print(f'  Error: {e}')

# Try simple bdp via api_bloomberg
print('\n=== Trying api_bloomberg.bdp ===')
from src.core import api_bloomberg
try:
    result = api_bloomberg.bdp(['YCSW0010 Index', 'YCSW0527 Index', 'YCSW0203 Index'],
                                ['NAME', 'CURVE_TENOR_RATES', 'LAST_VALUE'])
    print(f'  Result: {result}')
except Exception as e:
    print(f'  Error: {e}')

# What about using daily_prices WITH the existing Bloomberg connection?
# The bdh_cached function might work
print('\n=== Trying api_bloomberg.bdh_cached ===')
try:
    result = api_bloomberg.bdh_cached('YCSW0010 Index', 'PX_LAST', '2026-06-10', '2026-06-16')
    if result is not None:
        print(f'  bdh_cached YCSW0010.shape = {result.shape}')
        print(f'  {result}')
    else:
        print('  bdh_cached returned None')
except Exception as e:
    print(f'  Error: {e}')

SESSION.stop()
print('\nDone')
