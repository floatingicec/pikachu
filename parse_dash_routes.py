with open("pikachu_dash.py", "r", encoding="utf-8") as f:
    lines = f.readlines()

for line in lines:
    if "pathname ==" in line:
        print(line.strip())
