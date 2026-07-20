import requests
import json
import time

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

base_url = "http://127.0.0.1:8050"
failed_routes = []

print("Scanning Dash App routes directly...")
session = requests.Session()
# Ping the app first
try:
    r = session.get(base_url)
except requests.ConnectionError:
    print("Server offline.")
    exit(1)

for route in routes:
    try:
        # Dash expects a POST or GET with specific headers to trigger _dash-update-component or we can just fetch the raw layout
        # Let's request the page but look for standard 500s or traceback signatures in the HTML body since Dash renders the layout on first load too.
        url = base_url + route
        r = session.get(url, timeout=3)
        if r.status_code != 200:
            failed_routes.append((route, f"HTTP {r.status_code}"))
        elif "Exception on" in r.text or "Traceback (most recent call last)" in r.text or "dash.exceptions" in r.text:
            failed_routes.append((route, "Server Exception in Layout / Callbacks"))
    except Exception as e:
        failed_routes.append((route, str(e)))

print(f"\nScan complete. Found {len(failed_routes)} issues:")
for r, err in failed_routes:
    print(f"  {r}: {err}")
