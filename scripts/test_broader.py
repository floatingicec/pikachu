import requests, json

key = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
base = "http://nas-cy:8045/v1"

# Test ALL models from the list against OpenAI-compatible endpoint
models = [
    "gemini-3.5-flash-high", "gemini-3.5-flash-low",
    "gemini-3.1-pro", "gemini-3.1-pro-high", "gemini-3.1-pro-low", "gemini-3.1-pro-preview",
    "gemini-3-pro", "gemini-3-pro-high", "gemini-3-pro-low", "gemini-3-pro-preview",
    "gemini-3-flash",
    "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-flash-thinking",
    "gemini-2.0-flash-exp",
    "claude-sonnet-4-6", "claude-sonnet-4-6-thinking", "claude-sonnet-4-5",
    "claude-opus-4-6", "claude-opus-4-6-thinking", "claude-opus-4-5-thinking",
    "claude-haiku-4",
    "gpt-4o", "gpt-4o-mini", "gpt-4-turbo",
    "o1-*", "o3-*",
    "gpt-oss-120b-medium",
]

results = {}
for model in models:
    try:
        r = requests.post(f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": model, "messages": [{"role": "user", "content": "Say OK"}],
                  "max_tokens": 5, "temperature": 0, "stream": False},
            timeout=10)
        if r.status_code == 200:
            c = r.json()["choices"][0]["message"]["content"]
            results[model] = f"OK ({c.strip()})"
        else:
            err = r.text[:80].replace("\n", " ")
            results[model] = f"FAIL {r.status_code}: {err}"
    except Exception as e:
        results[model] = f"ERROR: {e}"

# Test rosematcha Anthropic endpoint for Claude models
print("=== OpenAI-compatible (nas-cy:8045/v1) ===")
roster = {
    "Works": [],
    "503 (no accounts)": [],
    "400 (bad request)": [],
    "Other": [],
}
for m, r in results.items():
    if r.startswith("OK"): roster["Works"].append(m)
    elif "503" in r: roster["503 (no accounts)"].append(m)
    elif "400" in r: roster["400 (bad request)"].append(m)
    else: roster["Other"].append(f"{m}: {r}")

for cat, items in roster.items():
    if items:
        print(f"\n  {cat}:")
        for i in items:
            print(f"    {i}")

# Now test the rosematcha Anthropic endpoint for Claude models
print("\n\n=== Anthropic format (model.rosematcha.cc) ===")
claude_models = ["claude-sonnet-4-6", "claude-sonnet-4-6-thinking", "claude-sonnet-4-5",
                 "claude-opus-4-6", "claude-opus-4-6-thinking", "claude-opus-4-5-thinking",
                 "claude-haiku-4", "claude-opus-4"]
for model in claude_models:
    try:
        r = requests.post("https://model.rosematcha.cc/v1/messages",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01", "Content-Type": "application/json"},
            json={"model": model, "messages": [{"role": "user", "content": "Say OK"}],
                  "max_tokens": 5, "temperature": 0, "stream": False},
            timeout=15)
        if r.status_code == 200:
            c = r.json()["content"][0]["text"]
            print(f"  OK  {model}: {c.strip()}")
        else:
            print(f"  FAIL {model}: {r.status_code} {r.text[:100]}")
    except Exception as e:
        print(f"  ERROR {model}: {e}")
