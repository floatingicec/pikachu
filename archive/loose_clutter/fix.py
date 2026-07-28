with open('src/dash_app/tabs/fxvol_tab.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

new_lines = []
for line in lines:
    if 'Vol Analyzer failed to load' in line and 'HAS_VOL_LOCAL' in line:
        new_lines.append('        html.Div([dbc.Alert(f\"Vol Analyzer failed to load: {VOL_ERROR}\", color=\"danger\")]) if not HAS_VOL else html.Div(),\n')
    elif 'if not HAS_VOL_LOCAL else html.Div()' in line:
        pass
    else:
        new_lines.append(line)

with open('src/dash_app/tabs/fxvol_tab.py', 'w', encoding='utf-8') as f:
    f.writelines(new_lines)
