import requests

key = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"

for m in ["gemini-3-pro", "gemini-3-pro-high", "gemini-3-pro-low", "gemini-3-pro-preview"]:
    r = requests.post(
        f"http://nas-cy:8045/v1beta/models/{m}:generateContent",
        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
        json={
            "contents": [{"parts": [{"text": "Say OK"}], "role": "user"}],
            "generationConfig": {"maxOutputTokens": 5, "temperature": 0}
        },
        timeout=10
    )
    status = "OK" if r.status_code == 200 else "FAIL"
    extra = "" if r.status_code == 200 else r.text[:80]
    print(f"  {status} {m}: {r.status_code} {extra}")
