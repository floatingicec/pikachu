with open("src/dashboard/curve_browser_tab.py", "r") as f:
    lines = f.readlines()

for i, line in enumerate(lines):
    if "selected_region" in line:
        print(f"Line {i}: {line.strip()}")
        for j in range(i-5, i+5):
            print(lines[j].strip())
        print("----")
