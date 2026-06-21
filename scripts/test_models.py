import requests
import json

API_KEY = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
BASE_URL = "http://nas-cy:8045/v1"

models_to_test = [
    "gemini-3.5-flash-low",
    "gemini-3.5-flash-high", 
    "gemini-3.1-pro-low",
    "gemini-3.1-pro-high",
    "gemini-3-flash",
    "gemini-3-pro",
    "gemini-3-pro-low",
    "gemini-2.5-flash",
    "gemini-2.5-flash-thinking",
    "gemini-3.1-pro",
    "claude-sonnet-4-6",
    "claude-opus-4-6",
    "claude-opus-4-6-thinking",
    "claude-haiku-4",
    "gpt-4o",
    "gpt-4o-mini",
]

headers = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
}

payload = {
    "model": "",
    "messages": [{"role": "user", "content": "Say exactly: OK"}],
    "max_tokens": 10,
    "temperature": 0.0,
    "stream": False,
}

for model in models_to_test:
    payload["model"] = model
    try:
        resp = requests.post(f"{BASE_URL}/chat/completions", headers=headers, json=payload, timeout=15)
        if resp.status_code == 200:
            content = resp.json()["choices"][0]["message"]["content"]
            print(f"  OK  {model}: {content.strip()}")
        else:
            print(f"  FAIL {model}: {resp.status_code} {resp.text[:100]}")
    except Exception as e:
        print(f"  ERROR {model}: {e}")
