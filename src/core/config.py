import os
from pathlib import Path
from dotenv import load_dotenv

# 1. Dynamically resolve the absolute path to the project root
# This file is in src/core/, so the root is two levels up
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# Load environment variables from the .env file in the root directory
load_dotenv(PROJECT_ROOT / ".env")

# 2. Centralized Path Configuration
# All directory references should use these variables instead of hardcoding 'U:/' or 'C:/'
DATA_DIR = PROJECT_ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
PARQUET_DIR = DATA_DIR / "parquet"
MODELS_DIR = PROJECT_ROOT / "json" / "quant_lab" / "models"
KNOWLEDGE_BASE_DIR = PROJECT_ROOT / "json" / "knowledge_base"
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"
UNIVERSE_FILE = PROJECT_ROOT / "json" / "universes.json"
RISKV_DUCKDB_PATH = PROJECT_ROOT / "riskv.duckdb"

# Ensure essential directories exist
for directory in [DATA_DIR, CACHE_DIR, PARQUET_DIR, MODELS_DIR, KNOWLEDGE_BASE_DIR, OUTPUTS_DIR]:
    directory.mkdir(parents=True, exist_ok=True)

# 3. Environment Configs (Databases, APIs)
# Database strings default to environment variables, avoiding hardcoding secrets in the repo
DB_SERVER = os.getenv("DB_SERVER", "127.0.0.1")
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_PORT = os.getenv("DB_PORT", "3306")

# Global Database URIs
SQL_MARIA = os.getenv("SQL_MARIA", f"mariadb+mariadbconnector://{DB_USER}:{DB_PASSWORD}@{DB_SERVER}:{DB_PORT}/")
SQL_MSSQL = os.getenv("SQL_MSSQL", f"mssql+pyodbc://{DB_USER}:{DB_PASSWORD}@{DB_SERVER}:{DB_PORT}/")

# External APIs
MINIMAX_API_KEY = os.getenv("MINIMAX_API_KEY", "")
MINIMAX_BASE_URL = os.getenv("MINIMAX_BASE_URL", "https://api.minimax.io/v1")
