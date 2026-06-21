import requests, json

key = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"

models = [
    "gemini-3.5-flash-low", "gemini-3.5-flash-high",
    "gemini-3-flash",
    "gemini-3.1-pro-low", "gemini-3.1-pro-high", "gemini-3.1-pro",
    "gemini-3-pro", "gemini-3-pro-low", "gemini-3-pro-high",
    "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-flash-thinking",
    "gemini-2.0-flash-exp",
]

payload = {
    "contents": [{"parts": [{"text": "Say OK"}], "role": "user"}],
    "generationConfig": {"maxOutputTokens": 10, "temperature": 0}
}

print("=== Google SDK Format (http://nas-cy:8045/v1beta) ===")
for model in models:
    try:
        r = requests.post(
            f"http://nas-cy:8045/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json=payload,
            timeout=15
        )
        if r.status_code == 200:
            txt = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
            print(f"  OK  {model}: {txt.strip()}")
        else:
            err = r.text[:80].replace("\n", " ")
            print(f"  FAIL {model}: {r.status_code} {err}")
    except Exception as e:
        print(f"  ERROR {model}: {e}")

print("\n=== OpenAI-compatible Format for comparison ===")
for model in models:
    try:
        r = requests.post("http://nas-cy:8045/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": model, "messages": [{"role": "user", "content": "Say OK"}],
                  "max_tokens": 10, "temperature": 0, "stream": False},
            timeout=15)
        if r.status_code == 200:
            txt = r.json()["choices"][0]["message"]["content"]
            print(f"  OK  {model}: {txt.strip()}")
        else:
            err = r.text[:80].replace("\n", " ")
            print(f"  FAIL {model}: {r.status_code} {err}")
    except Exception as e:
        print(f"  ERROR {model}: {e}")
