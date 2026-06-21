import sys, datetime, logging
logging.basicConfig(level=logging.INFO)
sys.path.insert(0, '\\\\192.168.8.113\\Prive\\PythonN')
from src.core.api_bloomberg import bdp, bdh, close_connection
print('=== Testing INVALID field 30Day_Implied_Volatility via bdp ===')
r = bdp('SPX Index', '30Day_Implied_Volatility')
print(f'Result: {r}')
print('=== Testing INVALID field HIST_PUT_IMP_VOL via bdh ===')
r2 = bdh('SPX Index', 'HIST_PUT_IMP_VOL', datetime.datetime.now()-datetime.timedelta(days=30), datetime.datetime.now())
print(f'Result: {r2}')
print('=== Testing INVALID field 30Day_Implied_Volatility via bdh ===')
r3 = bdh('SPX Index', '30Day_Implied_Volatility', datetime.datetime.now()-datetime.timedelta(days=30), datetime.datetime.now())
print(f'Result: {r3}')
print('=== All tests completed successfully ===')
