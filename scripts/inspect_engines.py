import sys, os, inspect
sys.path.insert(0, os.path.abspath("."))

for mod_name in [
    'src.dashboard.engines.option_pricing_engine',
    'src.pricing.mc_options_pricer',
    'src.pricing.swap_pricer',
    'src.backtest.portfolio_backtester',
    'src.dashboard.engines.equity_engine'
]:
    mod = __import__(mod_name, fromlist=['*'])
    print(f"=== {mod_name} ===", flush=True)
    for name, obj in inspect.getmembers(mod, inspect.isclass):
        if obj.__module__ == mod_name:
            print(f"Class: {name}", flush=True)
            for mname, mobj in inspect.getmembers(obj, inspect.isfunction):
                if not mname.startswith('_'):
                    print(f"  - {mname}{inspect.signature(mobj)}", flush=True)
