with open("src/dashboard/curve_browser_tab.py", "r", encoding="utf-8") as f:
    text = f.read()

import re
matches = re.finditer(r'(_filter_curve_records.*?\(.*?\))', text, re.DOTALL)
for m in matches:
    print(m.group(1))
