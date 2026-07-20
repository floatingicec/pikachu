import os
import re

tabs_dir = "src/dash_app/tabs"
for filename in os.listdir(tabs_dir):
    if filename.endswith("_tab.py"):
        with open(os.path.join(tabs_dir, filename), "r", encoding="utf-8") as f:
            code = f.read()
            if "DataTable" in code or "go.Scatter" in code or "go.Bar" in code:
                print(filename)
