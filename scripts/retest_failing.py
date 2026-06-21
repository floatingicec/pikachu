import requests

key = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
base = "http://nas-cy:8045/v1"

models = ["gemini-3.1-pro-low", "gemini-3.1-pro-high", "gemini-3.5-flash-high",
          "gemini-3-pro", "gemini-3-pro-high", "gemini-3-pro-low"]

for m in models:
    try:
        r = requests.post(f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": m, "messages": [{"role": "user", "content": "Say OK"}],
                  "max_tokens": 5, "temperature": 0, "stream": False},
            timeout=10)
        ok = r.status_code == 200
        txt = r.text[:80].replace("\n", " ")
        print(f"  {'OK' if ok else 'FAIL'} {m}: {r.status_code} {txt if not ok else ''}")
    except Exception as e:
        print(f"  ERROR {m}: {e}")
