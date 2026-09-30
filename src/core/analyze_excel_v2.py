import pandas as pd
import openpyxl
import os
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# Define project root (assuming src/core/analyze_excel_v2.py)
# Path(__file__).resolve().parent.parent.parent would reach the root from src/core/
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
file_path = PROJECT_ROOT / "data" / "market" / "Fixing Model - BFIX Winter2026.xlsx"

def analyze():
    logger.info(f"Analyzing {file_path}...")
    if not file_path.exists():
        logger.error(f"Error: Excel file does not exist at {file_path}.")
        return

    xl = pd.ExcelFile(file_path)
    sheet_names = xl.sheet_names
    logger.info(f"TOTAL SHEETS: {len(sheet_names)}")
    logger.info(f"SHEET NAMES: {sheet_names}")

    for sheet in sheet_names:
        logger.info(f"\n[{sheet}]")
        try:
            # Read only first 5 rows to be fast
            df = pd.read_excel(file_path, sheet_name=sheet, nrows=5)
            logger.info(f"Shape: {df.shape}")
            logger.info(f"Columns: {df.columns.tolist()[:10]}...")
            logger.info(f"Preview:\n{df.head(3)}")
        except Exception as e:
            logger.error(f"Could not read sheet {sheet}: {e}")

if __name__ == "__main__":
    analyze()
