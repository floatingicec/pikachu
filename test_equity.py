import sys, logging
logging.basicConfig(level=logging.INFO)
sys.path.insert(0, '\\\\192.168.8.113\\Prive\\PythonN')

from src.strategies.equity_decomposition import get_equity_decomposition
print('1. equity_decomposition OK')

from src.risk.equity_vol_surface import get_equity_vol_surface
print('2. equity_vol_surface OK')

from src.data.etf_flows import get_etf_flows_monitor
print('3. etf_flows OK')

from src.strategies.em_equity_screen import get_em_equity_screen
print('4. em_equity_screen OK')

from src.data.data_loader import data_loader
print('5. data_loader OK')

print('--- Testing functions ---')
d = get_equity_decomposition()
print('6. decomposition created OK')

v = get_equity_vol_surface()
print('7. vol_surface created OK')

surf = v.get_vol_surface('SPX Index')
has_shape = hasattr(surf, 'shape')
print('8. vol_surface data:', surf.shape if has_shape else 'ok')

vrp = v.get_vrp('SPX Index')
has_shape2 = hasattr(vrp, 'shape')
print('9. vrp data:', vrp.shape if has_shape2 else 'ok')

f = get_etf_flows_monitor()
print('10. etf_flows_monitor OK')

s = get_em_equity_screen()
print('11. em_equity_screen OK')

print('=== ALL TESTS PASSED ===')
