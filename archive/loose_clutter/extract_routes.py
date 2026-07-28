from src.dash_app.app import app
import pikachu_dash
import re

with open("pikachu_dash.py", "r") as f:
    code = f.read()

# Extract routing mappings
routes = re.findall(r'elif pathname == "(.*?)":', code)
routes.append("/")

print("Defined routes in router:")
for r in sorted(routes):
    print(r)
