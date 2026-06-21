import requests, time

key = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
R = 3  # runs per model

tests = [
    ("OpenAI /v1", "http://nas-cy:8045/v1/chat/completions",
     {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
     lambda m: {"model": m, "messages": [{"role": "user", "content": "Say OK exactly one word"}],
                "max_tokens": 5, "temperature": 0, "stream": False}),
    ("Google /v1beta", "http://nas-cy:8045/v1beta/models/{m}:generateContent",
     {"x-goog-api-key": key, "Content-Type": "application/json"},
     lambda m: {"contents": [{"parts": [{"text": "Say OK exactly one word"}], "role": "user"}],
                "generationConfig": {"maxOutputTokens": 5, "temperature": 0}}),
]

models_openai = ["gemini-3.5-flash-low", "gemini-3.5-flash-high", "gemini-3-flash",
                 "gemini-3.1-pro-low", "gemini-3.1-pro-high",
                 "claude-sonnet-4-6", "claude-opus-4-6", "claude-opus-4-6-thinking",
                 "gpt-4o-mini", "gpt-4o", "gpt-oss-120b-medium"]

models_google = ["gemini-3.5-flash-low", "gemini-3-flash", "gemini-3.1-pro-low", "gemini-3.1-pro-high",
                 "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-flash-thinking"]

print(f"{'Provider/Model':<45} {'Avg (s)':<10} {'Min (s)':<10} {'Max (s)':<10}")
print("-" * 75)

for label, base_url, headers, body_fn in tests:
    is_google = label.startswith("Google")
    models = models_google if is_google else models_openai
    for m in models:
        url = base_url.replace("{m}", m) if "{m}" in base_url else base_url
        times = []
        for _ in range(R):
            try:
                start = time.time()
                r = requests.post(url, headers=headers, json=body_fn(m), timeout=30)
                elapsed = time.time() - start
                if r.status_code == 200:
                    times.append(elapsed)
            except:
                pass
        if times:
            avg = sum(times) / len(times)
            lo = min(times)
            hi = max(times)
            print(f"{'  ' + label + '/' + m:<45} {avg:<10.2f} {lo:<10.2f} {hi:<10.2f}")
        else:
            print(f"{'  ' + label + '/' + m:<45} {'FAIL':<10}")
