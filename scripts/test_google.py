import requests, json

key = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
base = "http://nas-cy:8045/v1beta"

# Test Google format with different model name variations
models_to_test = [
    "gemini-3.5-flash-low",
    "models/gemini-3.5-flash-low",
    "gemini-3-flash",
    "models/gemini-3-flash",
    "gemini-3.1-pro-low",
    "models/gemini-3.1-pro-low",
]

for model in models_to_test:
    url = f"{base}/models/{model}:generateContent"
    try:
        r = requests.post(url,
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json={"contents": [{"parts": [{"text": "Say OK"}]}],
                  "generationConfig": {"maxOutputTokens": 5, "temperature": 0}},
            timeout=10)
        if r.status_code == 200:
            txt = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
            print(f"  OK  {model}: {txt}")
        else:
            print(f"  FAIL {model}: {r.status_code} {r.text[:120]}")
    except Exception as e:
        print(f"  ERROR {model}: {e}")

# Also check OpenAI-compatible endpoint for gemini-3.5-flash-low with v1beta path
print("\n=== Testing v1beta/v1/chat/completions (maybe it's just an alias) ===")
r = requests.post(f"{base}/v1/chat/completions",
    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    json={"model": "gemini-3.5-flash-low", "messages": [{"role": "user", "content": "Say OK"}],
          "max_tokens": 5, "temperature": 0, "stream": False},
    timeout=10)
print(f"  {r.status_code}: {r.text[:200]}")
