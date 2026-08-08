from src.dash_app.tabs.curve_hub_tab import filter_curves
import sys
import dash

options, value, status = filter_curves(region="Asia", currency="All", types=[], search="", live_only=False)
print("Asia options:", len(options))
if options:
    print(options[0])

options2, value2, status2 = filter_curves(region="All", currency="All", types=[], search="", live_only=False)
print("All options:", len(options2))
