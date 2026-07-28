with open("pikachu.py", "r", encoding="utf-8") as f:
    text = f.read()

import re
matches = re.finditer(r'st\.sidebar.*?bloomberg', text, re.IGNORECASE | re.DOTALL)
for m in matches:
    print(m.group(0))
