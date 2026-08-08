import sys
import traceback

sys.path.insert(0, 'U:/PythonN')

from src.risk.vol_analyzer import get_vol_analyzer

analyzer = get_vol_analyzer()
sel_pairs = ["USDCNH", "EURUSD", "USDJPY"]
lookback = 370

try:
    print("Testing compute_vol_monitor...")
    df_mon = analyzer.compute_vol_monitor(sel_pairs, lookback)
    print("Success. Shape:", df_mon.shape)
    if not df_mon.empty:
        print(df_mon.head())
    else:
        print("Returned empty DataFrame!")
except Exception as e:
    print("Failed with exception:")
    traceback.print_exc()
