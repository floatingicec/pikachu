with open("src/dashboard/curve_browser_tab.py", "r", encoding="utf-8") as f:
    lines = f.readlines()

for i, line in enumerate(lines):
    if "selected_region" in line:
        for j in range(max(0, i-25), min(len(lines), i+25)):
            if "st.selectbox" in lines[j] or "st.multiselect" in lines[j] or "filter_curve_records" in lines[j]:
                print(f"L{j}: {lines[j].strip()}")
        print("----")
