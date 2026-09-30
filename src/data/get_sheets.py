import pandas as pd
from pathlib import Path

# Define project root (assuming src/data/get_sheets.py)
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# Define the file path relative to project root
file_path = PROJECT_ROOT / "data" / "market" / "Fixing Model - BFIX Winter2026.xlsx"
output_dir = PROJECT_ROOT / "outputs"  # Assuming output location

try:
    xl = pd.ExcelFile(file_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    with open(output_dir / "sheet_names.txt", "w") as f:
        for name in xl.sheet_names:
            f.write(name + "\n")
except Exception as e:
    output_dir.mkdir(parents=True, exist_ok=True)
    with open(output_dir / "sheet_names_error.txt", "w") as f:
        f.write(str(e))
