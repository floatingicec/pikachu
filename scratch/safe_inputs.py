import sys, os
sys.path.insert(0, os.path.abspath("."))

with open("src/backtest/event_study_engine.py", "r", encoding="utf-8") as f:
    code = f.read()

# Safe string handling in _get_table_names and run_event_study
code = code.replace(
    'ac = asset_class.lower()\n        t = ticker.upper()',
    'ac = (asset_class or "").lower()\n        t = (ticker or "").upper()'
)
code = code.replace(
    'direction: str = "long",',
    'direction: str = "long",'
)
code = code.replace(
    'dir_coef = 1.0 if direction.lower() == "long" else -1.0',
    'dir_coef = 1.0 if (direction or "long").lower() == "long" else -1.0'
)

with open("src/backtest/event_study_engine.py", "w", encoding="utf-8") as f:
    f.write(code)

with open("src/dash_app/tabs/event_study_tab.py", "r", encoding="utf-8") as f:
    tab_code = f.read()

tab_code = tab_code.replace(
    'direction=direction.lower(),',
    'direction=(direction or "long").lower(),'
)
tab_code = tab_code.replace(
    'ticker=ticker,',
    'ticker=ticker or "SPX",'
)
tab_code = tab_code.replace(
    'asset_class=asset_class,',
    'asset_class=asset_class or "Equities",'
)

with open("src/dash_app/tabs/event_study_tab.py", "w", encoding="utf-8") as f:
    f.write(tab_code)

print("Safely handled NoneType inputs in engine and tab!")
