import urllib.request
from bs4 import BeautifulSoup

url = "https://www.mof.go.jp/english/policy/international_policy/reference/official_reserve_assets/e0807.html"
req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
try:
    with urllib.request.urlopen(req) as resp:
        html = resp.read().decode('utf-8', errors='ignore')
        soup = BeautifulSoup(html, 'html.parser')
        lines = [line.strip() for line in soup.get_text().splitlines() if line.strip()]
        print("
".join(lines[:150]))
except Exception as e:
    print("Error:", e)
