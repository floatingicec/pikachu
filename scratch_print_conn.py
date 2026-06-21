import sys
import os

sys.path.insert(0, 'U:/PythonN')
from src.core.cfg_base import sql_string

safe_string = sql_string.replace(os.getenv("DB_PASSWORD", ""), "********") if os.getenv("DB_PASSWORD") else sql_string
print(f"Connection string from cfg_base: {safe_string}")
