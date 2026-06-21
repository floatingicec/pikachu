import requests, json

key = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"

# Test Gemini models endpoint
r = requests.get("http://nas-cy:8045/v1beta/models",
    headers={"x-goog-api-key": key},
    timeout=10)
print("=== Gemini /v1beta/models ===")
if r.status_code == 200:
    models = r.json().get("models", [])
    for m in models:
        print(f"  {m.get('name')}")
else:
    print(f"  {r.status_code}: {r.text[:200]}")

# Test with the exact Google SDK format - what @ai-sdk/google would send
# The SDK typically sends to {baseURL}/models/{model}:generateContent
model = "gemini-3.5-flash-low"
print(f"\n=== Testing Google format for: {model} ===")

# Try different possible body formats
payloads = [
    # Format 1: Standard Google AI SDK format
    {
        "contents": [{"parts": [{"text": "Say OK"}], "role": "user"}],
        "generationConfig": {"maxOutputTokens": 5, "temperature": 0}
    },
    # Format 2: Without role in contents
    {
        "contents": [{"parts": [{"text": "Say OK"}]}],
        "generationConfig": {"maxOutputTokens": 5, "temperature": 0}
    },
]

for i, payload in enumerate(payloads):
    try:
        r = requests.post(
            f"http://nas-cy:8045/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json=payload,
            timeout=15
        )
        if r.status_code == 200:
            txt = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
            print(f"  Format {i+1}: OK - {txt}")
        else:
            print(f"  Format {i+1}: FAIL {r.status_code} - {r.text[:150]}")
    except Exception as e:
        print(f"  Format {i+1}: ERROR {e}")

# Also test with OpenAI-compatible endpoint for comparison
print(f"\n=== OpenAI-compat for: {model} ===")
r = requests.post("http://nas-cy:8045/v1/chat/completions",
    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    json={"model": model, "messages": [{"role": "user", "content": "Say OK"}],
          "max_tokens": 5, "temperature": 0, "stream": False},
    timeout=10)
if r.status_code == 200:
    print(f"  OK - {r.json()['choices'][0]['message']['content']}")
else:
    print(f"  FAIL {r.status_code} - {r.text[:150]}")

# Test Google SDK models list
print("\n=== Checking specific model in Gemini list ===")
r2 = requests.get(f"http://nas-cy:8045/v1beta/models/{model}",
    headers={"x-goog-api-key": key},
    timeout=10)
print(f"  {r2.status_code}: {r2.text[:200]}")
