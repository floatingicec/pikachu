import requests, json

key = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"

results = {}

# ---- docker_nascy provider: OpenAI-compatible (/v1) ----
print("=== docker_nascy (OpenAI /v1/chat/completions) ===")
models_openai = [
    "gemini-3.5-flash-low", "gemini-3.5-flash-high",
    "gemini-3-flash",
    "claude-sonnet-4-6", "claude-opus-4-6", "claude-opus-4-6-thinking",
    "gpt-4o-mini", "gpt-oss-120b-medium",
    "gemini-3.1-pro-low", "gemini-3.1-pro-high",
    "gpt-4o",
]
for m in models_openai:
    try:
        r = requests.post("http://nas-cy:8045/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": m, "messages": [{"role": "user", "content": "Say OK"}],
                  "max_tokens": 5, "temperature": 0, "stream": False},
            timeout=15)
        ok = r.status_code == 200
        tag = "OK" if ok else f"FAIL({r.status_code})"
        err = "" if ok else r.text[:60]
        results[f"openai/{m}"] = tag
        print(f"  {tag} {m} {err}")
    except Exception as e:
        results[f"openai/{m}"] = f"ERROR({e})"
        print(f"  ERROR {m}: {e}")

# ---- docker_nascy-gemini provider: Google SDK (/v1beta) ----
print("\n=== docker_nascy-gemini (Google /v1beta) ===")
models_google = [
    "gemini-3.5-flash-low",
    "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-flash-thinking",
    "gemini-3-flash",
    "gemini-3.1-pro-low", "gemini-3.1-pro-high",
]
for m in models_google:
    try:
        r = requests.post(f"http://nas-cy:8045/v1beta/models/{m}:generateContent",
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json={"contents": [{"parts": [{"text": "Say OK"}], "role": "user"}],
                  "generationConfig": {"maxOutputTokens": 5, "temperature": 0}},
            timeout=15)
        ok = r.status_code == 200
        tag = "OK" if ok else f"FAIL({r.status_code})"
        err = "" if ok else r.text[:60]
        results[f"google/{m}"] = tag
        print(f"  {tag} {m} {err}")
    except Exception as e:
        results[f"google/{m}"] = f"ERROR({e})"
        print(f"  ERROR {m}: {e}")

print("\n=== SUMMARY ===")
for k, v in sorted(results.items()):
    print(f"  {v}\t{k}")
