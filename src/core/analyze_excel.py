import pandas as pd
import openpyxl
import os

file_path = r"V:\Core worksheet\Fixing Model - BFIX Winter2026.xlsx"

try:
    print(f"Analyzing {file_path}...")
    if not os.path.exists(file_path):
        print("Error: Excel file does not exist.")
    else:
        xl = pd.ExcelFile(file_path)
        sheet_names = xl.sheet_names
        print(f"Sheet Names: {sheet_names}")

        for sheet in sheet_names:
            print(f"\n--- Sheet: {sheet} ---")
            df = pd.read_excel(file_path, sheet_name=sheet, nrows=10)
            print("Columns:", df.columns.tolist())
            print("Sample Data (first 5 rows):")
            print(df.head(5))

except Exception as e:
    print(f"Error: {e}")
