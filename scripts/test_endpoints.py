import requests, json

key = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"

# ---------- Endpoint 1: OpenAI-compatible (nas-cy:8045/v1) ----------
print("=== OpenAI-compatible (http://nas-cy:8045/v1) ===")
for model in ["gemini-3.5-flash-low","gemini-3.5-flash-high","gemini-3-flash","gemini-3.1-pro-low","gemini-3.1-pro-high","gemini-3.1-pro","gemini-3-pro","gemini-3-pro-low","gemini-2.5-flash","gemini-2.5-flash-thinking"]:
    try:
        r = requests.post("http://nas-cy:8045/v1/chat/completions",
            headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"},
            json={"model":model,"messages":[{"role":"user","content":"Say OK"}],"max_tokens":5,"temperature":0,"stream":False},
            timeout=10)
        if r.status_code==200: print(f"  OK  {model}")
        else: print(f"  FAIL {model}: {r.status_code}")
    except Exception as e: print(f"  ERROR {model}: {e}")

# ---------- Endpoint 2: Google SDK (nas-cy:8045/v1beta) ----------
print("\n=== Google SDK (http://nas-cy:8045/v1beta) ===")
for model in ["gemini-3.5-flash-low","gemini-3.5-flash-high","gemini-3-flash","gemini-3.1-pro-low","gemini-3.1-pro-high","gemini-3.1-pro","gemini-3-pro","gemini-3-pro-low","gemini-2.5-flash","gemini-2.5-flash-thinking"]:
    try:
        r = requests.post(f"http://nas-cy:8045/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key":key,"Content-Type":"application/json"},
            json={"contents":[{"parts":[{"text":"Say OK"}]}],"generationConfig":{"maxOutputTokens":5,"temperature":0}},
            timeout=10)
        if r.status_code==200: print(f"  OK  {model}")
        else: print(f"  FAIL {model}: {r.status_code} {r.text[:80]}")
    except Exception as e: print(f"  ERROR {model}: {e}")

# ---------- Endpoint 3: rosematcha (Anthropic) ----------
print("\n=== rosematcha (Anthropic SDK) ===")
for model in ["claude-sonnet-4-6","claude-opus-4-6","claude-opus-4-6-thinking","claude-haiku-4","gemini-3.5-flash-low","gemini-3.5-flash-high","gemini-3.1-pro-low","gemini-3.1-pro-high"]:
    try:
        r = requests.post("https://model.rosematcha.cc/v1/messages",
            headers={"x-api-key":key,"anthropic-version":"2023-06-01","Content-Type":"application/json"},
            json={"model":model,"messages":[{"role":"user","content":"Say OK"}],"max_tokens":5,"stream":False,"temperature":0},
            timeout=15)
        if r.status_code==200: print(f"  OK  {model}")
        else: print(f"  FAIL {model}: {r.status_code} {r.text[:120]}")
    except Exception as e: print(f"  ERROR {model}: {e}")
