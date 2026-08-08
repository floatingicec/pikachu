import sys
import traceback

modules = [
    "src.dashboard.pikachu",
    "src.dashboard.quantlib_tab",
    "src.dashboard.engines.data_analysis_engine",
    "src.dashboard.engines.roll_monitor_engine",
    "src.data.analytics",
    "src.pricing.models",
    "src.strategies.signal_engine",
    "src.data.s_data_analysis",
    "src.pricing.mc_options_pricer"
]

failed = False
for mod in modules:
    try:
        __import__(mod)
        print(f"SUCCESS: {mod}")
    except Exception as e:
        print(f"FAILED: {mod} - {type(e).__name__}: {e}")
        traceback.print_exc()
        failed = True

if failed:
    sys.exit(1)
print("All imports successful!")