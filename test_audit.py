import urllib.request
import json
import time
from bs4 import BeautifulSoup

routes = [
    "/", "/fx-carry", "/bfix", "/macro-surprise", "/macro-scoring", 
    "/macro-monitor", "/commodity", "/macro-alert", "/portfolio", 
    "/rates", "/curve-hub", "/curve-monitor", "/fxvol", "/vol-lab", 
    "/trade-idea-funnel", "/quantlib", "/monte-carlo", "/scenario", 
    "/cross-asset", "/signal-radar", "/kronos", "/cta-analysis", 
    "/seasonality", "/cfets", "/quantamental", "/demark", "/rates-rv-scanner", 
    "/equity", "/korea-flows", "/cb-policy", "/bond-issuance", 
    "/trade-scanner", "/trade-expression", "/pretrade", "/xva", 
    "/database", "/data-ingestion", "/variable-workshop", "/data-analysis"
]

results = []
for r in routes:
    url = "http://localhost:8050" + r
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        html = urllib.request.urlopen(req, timeout=5).read().decode('utf-8')
        # We can't really execute JS via urllib to see the rendered react DOM.
        # But we can check if it returns 200 vs 500.
        results.append({"route": r, "status": "200 OK", "error": None})
    except Exception as e:
        results.append({"route": r, "status": "Error", "error": str(e)})

with open("audit.json", "w") as f:
    json.dump(results, f, indent=2)
