import json
with open("config/curve_registry.json", "r", encoding="utf-8") as f:
    data = json.load(f)

for k, v in data.get("curves", {}).items():
    if k.startswith("USD"):
        print(k, v)
