import requests, json

key = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"

# Test rosematcha models endpoint
r = requests.get("https://model.rosematcha.cc/v1/models",
    headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
    timeout=10)
print("=== rosematcha models ===")
if r.status_code == 200:
    for m in r.json().get("data", []):
        print(f"  {m.get('id')}")
else:
    print(r.status_code, r.text[:200])

# Test rosematcha chat completions (might be OpenAI-compatible too)
r2 = requests.get("https://model.rosematcha.cc/v1/models",
    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    timeout=10)
print("\n=== rosematcha OpenAI-compat models ===")
if r2.status_code == 200:
    for m in r2.json().get("data", []):
        print(f"  {m.get('id')}")
else:
    print(r2.status_code, r2.text[:200])
