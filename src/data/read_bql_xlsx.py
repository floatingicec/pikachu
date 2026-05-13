
import pandas as pd
import os

def read_bql_examples():
    file_path = "u:/PythonN/BQLexample.xlsx"
    if not os.path.exists(file_path):
        print(f"Error: {file_path} not found.")
        return
    
    try:
        # Load the excel file
        xl = pd.ExcelFile(file_path)
        print(f"Sheet names: {xl.sheet_names}")
        
        for sheet in xl.sheet_names:
            print(f"\n--- Sheet: {sheet} ---")
            df = pd.read_excel(file_path, sheet_name=sheet)
            print(df.head(20)) # Print first 20 rows
            
    except Exception as e:
        print(f"Error reading Excel: {e}")

if __name__ == "__main__":
    read_bql_examples()
