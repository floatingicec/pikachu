import pandas as pd
import openpyxl
import os
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# Determine project root: src/core/analyze_excel.py -> 2 levels up
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
file_path = PROJECT_ROOT / "data" / "market" / "Fixing Model - BFIX Winter2026.xlsx"

try:
    logger.info(f"Analyzing {file_path}...")
    if not file_path.exists():
        logger.error("Error: Excel file does not exist.")
    else:
        xl = pd.ExcelFile(file_path)
        sheet_names = xl.sheet_names
        logger.info(f"Sheet Names: {sheet_names}")

        for sheet in sheet_names:
            logger.info(f"\n--- Sheet: {sheet} ---")
            df = pd.read_excel(file_path, sheet_name=sheet, nrows=10)
            logger.info(f"Columns: {df.columns.tolist()}")
            logger.info(f"Sample Data (first 5 rows):\n{df.head(5)}")

except Exception as e:
    logger.error(f"Error: {e}")
