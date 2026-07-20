with open("src/dashboard/curve_browser_tab.py", "r", encoding="utf-8") as f:
    lines = f.readlines()

for i, line in enumerate(lines):
    if "_filter_curve_records" in line and "def " not in line:
        for j in range(max(0, i-25), min(len(lines), i+10)):
            print(f"L{j}: {lines[j].strip()}")
        print("----")
