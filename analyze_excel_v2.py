import pandas as pd
import openpyxl
import os

file_path = r"V:\Core worksheet\Fixing Model - BFIX Winter2026.xlsx"

def analyze():
    print(f"Analyzing {file_path}...")
    if not os.path.exists(file_path):
        print("Error: Excel file does not exist.")
        return

    xl = pd.ExcelFile(file_path)
    sheet_names = xl.sheet_names
    print(f"TOTAL SHEETS: {len(sheet_names)}")
    print(f"SHEET NAMES: {sheet_names}")

    for sheet in sheet_names:
        print(f"\n[{sheet}]")
        try:
            # Read only first 5 rows to be fast
            df = pd.read_excel(file_path, sheet_name=sheet, nrows=5)
            print(f"Shape: {df.shape}")
            print(f"Columns: {df.columns.tolist()[:10]}...") # Print first 10 columns
            print("Preview:")
            print(df.head(3))
        except Exception as e:
            print(f"Could not read sheet {sheet}: {e}")

if __name__ == "__main__":
    analyze()
