import requests
import re
import time
from bs4 import BeautifulSoup

routes = [
    "/database", "/curve-hub", "/data-prep", "/equity", "/rates",
    "/fxvol", "/cfets", "/macro-monitor", "/macro-surprise", "/cb-policy",
    "/macro-scoring", "/cross-asset", "/event-study", "/bond-issuance",
    "/seasonality", "/vision", "/trade-scanner", "/signals", "/pretrade",
    "/idea-funnel", "/trade-expression", "/quantlib", "/scenario", "/rates-rv",
    "/monte-carlo", "/backtest", "/commodity", "/tagents", "/ai-command",
    "/ai-reference", "/quantamental", "/llm", "/kronos", "/obsidian",
    "/fx-carry", "/demark", "/pdf-parser", "/portfolio", "/cta", "/vol-lab"
]

base_url = "http://localhost:8050"
failed_routes = []

print("Starting route scan...")

# First check if server is up
try:
    requests.get(base_url, timeout=2)
except Exception:
    print("Server is not responding at all.")
    exit(1)

for route in routes:
    try:
        # We need to simulate the layout fetch for Dash SPA
        # Dash apps serve a JSON representation of the layout for specific routes.
        # But we can just request the page itself and see if Dash catches an error during generation
        url = base_url + route
        r = requests.get(url, timeout=5)
        if r.status_code != 200:
            failed_routes.append((route, f"HTTP {r.status_code}"))
            continue
            
        text = r.text.lower()
        if "exception" in text or "internal server error" in text or "traceback" in text:
            # We don't want false positives from the word "exception" naturally in the UI, 
            # so we double check against standard Werkzeug tracebacks
            if "traceback" in text or "dash.exceptions" in text or r.status_code >= 500:
                failed_routes.append((route, "Server Error/Traceback Found"))
    except Exception as e:
        failed_routes.append((route, str(e)))

print(f"\nScan complete. Found {len(failed_routes)} issues:")
for r, err in failed_routes:
    print(f"  {r}: {err}")
