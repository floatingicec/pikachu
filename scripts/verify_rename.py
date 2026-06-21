import json

for label, fp in [
    ("Project", "U:/PythonN/.opencode/opencode.json"),
    ("User", "C:/Users/carso/.config/opencode/opencode.json"),
]:
    with open(fp) as f:
        data = json.load(f)
    providers = list(data.get("provider", {}).keys())
    print(f"{label}: model={data['model']}, providers={providers}")
