with open("pikachu.py", "r", encoding="utf-8") as f:
    text = f.read()

import re
matches = re.finditer(r'status.*?st\.', text, re.IGNORECASE)
for m in matches:
    print(m.group(0))
