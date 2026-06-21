import requests, json

key = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
base = "http://nas-cy:8045"

# Try various antigravity management endpoints
endpoints = [
    ("/v1/accounts", "Authorization"),
    ("/api/accounts", "Authorization"),
    ("/admin/accounts", "Authorization"),
    ("/v1/accounts", "x-api-key"),
    ("/api/status", "Authorization"),
    ("/health", None),
    ("/", None),
]

for path, auth_header in endpoints:
    headers = {}
    if auth_header == "Authorization":
        headers["Authorization"] = f"Bearer {key}"
    elif auth_header == "x-api-key":
        headers["x-api-key"] = key
    
    try:
        r = requests.get(f"{base}{path}", headers=headers, timeout=5)
        print(f"  GET {path}: {r.status_code} {r.text[:150]}")
    except Exception as e:
        print(f"  GET {path}: ERROR {e}")

# Check the Web UI path
print("\n=== Web UI ===")
try:
    r = requests.get(f"{base}/web", headers={"Authorization": f"Bearer {key}"}, timeout=5)
    print(f"  GET /web: {r.status_code}")
except Exception as e:
    print(f"  GET /web: ERROR {e}")

# Try the Docker logs approach - check by hitting the proxy info
print("\n=== Proxy Info ===")
try:
    r = requests.get(f"{base}/v1/models", headers={"Authorization": f"Bearer {key}"}, timeout=5)
    data = r.json()
    print(f"  Models available: {len(data.get('data', []))}")
except Exception as e:
    print(f"  Error: {e}")
