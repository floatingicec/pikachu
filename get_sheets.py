import pandas as pd
import os

file_path = r"V:\Core worksheet\Fixing Model - BFIX Winter2026.xlsx"

try:
    xl = pd.ExcelFile(file_path)
    with open(r"u:\PythonN\sheet_names.txt", "w") as f:
        for name in xl.sheet_names:
            f.write(name + "\n")
except Exception as e:
    with open(r"u:\PythonN\sheet_names_error.txt", "w") as f:
        f.write(str(e))
