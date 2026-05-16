import pandas as pd
import openpyxl
import os
import logging

logger = logging.getLogger(__name__)

file_path = r"V:\Core worksheet\Fixing Model - BFIX Winter2026.xlsx"

try:
    logger.info(f"Analyzing {file_path}...")
    if not os.path.exists(file_path):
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
