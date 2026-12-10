
import urllib.request, re
u = 'https://cdn.jsdelivr.net/npm/@finos/perspective-viewer@3.1.3/dist/css/pro-dark.css'
req = urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'})
css = urllib.request.urlopen(req, timeout=5).read().decode('utf-8')
vars_found = set(re.findall(r'--[a-zA-Z0-9_-]+', css))
for v in sorted(vars_found):
    if any(k in v for k in ['color', 'background', 'border', 'font', 'cell']):
        print(v)
