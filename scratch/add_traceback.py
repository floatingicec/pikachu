import sys, os, traceback
sys.path.insert(0, os.path.abspath("."))

with open("src/dash_app/tabs/event_study_tab.py", "r", encoding="utf-8") as f:
    tab_code = f.read()

tab_code = tab_code.replace(
    'return dbc.Alert(f"Execution Error: {e}", color="danger")',
    '''import traceback
        tb_str = traceback.format_exc()
        print("CALLBACK ERROR TRACEBACK:\\n", tb_str)
        return dbc.Alert(f"Execution Error: {e}\\nTraceback: {tb_str}", color="danger")'''
)

with open("src/dash_app/tabs/event_study_tab.py", "w", encoding="utf-8") as f:
    f.write(tab_code)

print("Added traceback to event_study_tab.py!")
