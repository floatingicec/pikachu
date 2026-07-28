import urllib.request
import json

for path in ["/json", "/json/list", "/json/version"]:
    url = f"http://127.0.0.1:9222{path}"
    print("Testing", url)
    try:
        req = urllib.request.Request(url, headers={"Host": "localhost"})
        with urllib.request.urlopen(req) as r:
            print("Status:", r.status)
            print("Content:", r.read().decode()[:500])
    except Exception as e:
        print("Failed:", e)
