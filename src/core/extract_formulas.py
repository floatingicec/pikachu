import logging
import openpyxl
from pathlib import Path

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
file_path = PROJECT_ROOT / "data" / "market" / "Fixing Model - BFIX Winter2026.xlsx"

def get_formulas(sheet_name, max_row=20, max_col=10):
    logger.info(f"\n--- Formulas in {sheet_name} (Top {max_row}x{max_col}) ---")
    try:
        wb = openpyxl.load_workbook(str(file_path), data_only=False, read_only=True)
        if sheet_name not in wb.sheetnames:
            logger.error(f"Sheet {sheet_name} not found.")
            return

        ws = wb[sheet_name]
        for r in range(1, max_row + 1):
            for c in range(1, max_col + 1):
                cell = ws.cell(row=r, column=c)
                if cell.data_type == 'f':
                    logger.debug(f"Cell {cell.coordinate}: {cell.value}")
    except Exception as e:
        logger.error(f"Error reading {sheet_name}: {e}")

if __name__ == "__main__":
    get_formulas("Fixing Model")
    get_formulas("SRC Model")
    get_formulas("CFETS Index")
