import sys
sys.path.insert(0, '\\\\192.168.8.113\\Prive\\PythonN')
from src.core.api_bloomberg import bdp, bdh, close_connection
print('Testing bdp...')
r = bdp('SPX Index', 'PX_LAST')
print(f'bdp result: {r}')
print('Testing bdh...')
import datetime
r2 = bdh('SPX Index', 'PX_LAST', datetime.datetime.now()-datetime.timedelta(days=30), datetime.datetime.now())
print(f'bdh result shape: {r2.shape if hasattr(r2, "shape") else r2}')
print('All Bloomberg tests passed')
