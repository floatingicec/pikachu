"""
Test Bloomberg connectivity and try to fetch HKD/SGD/KRW curve data.
"""
import sys; sys.path.insert(0, 'U:\\PythonN')
from src.core.api_bloomberg import get_connection, bdh, bdp

# Try to connect
print('=== Bloomberg connection ===')
conn = get_connection()
if conn:
    print(f'  Connected: {conn}')
else:
    print('  Failed to connect')
    
    # Try direct blpapi
    print('\n=== Direct blpapi test ===')
    try:
        import blpapi
        session = blpapi.Session()
        session.start()
        print(f'  blpapi session started: {session.isStarted()}')
        session.stop()
    except Exception as e:
        print(f'  blpapi error: {e}')

# Try bdh for some HKD data
print('\n=== bdh test ===')
try:
    result = bdh('HKDI3M Index', 'close', '2026-06-10', '2026-06-10')
    if result is not None and not result.empty:
        print(f'  HKDI3M Index: {result}')
    else:
        print('  HKDI3M Index: no data')
except Exception as e:
    print(f'  bdh error: {e}')

print('\nDone')
