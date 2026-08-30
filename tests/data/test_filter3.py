from src.dash_app.tabs.curve_hub_tab import filter_curves
import sys
import dash

options, value, status = filter_curves(region="Asia", currency="All", types=[], search="", live_only=False)
print("Asia options:", len(options))
if options:
    print("Sample:", options[0])
