import os
from pathlib import Path
from dotenv import load_dotenv

# 1. Dynamically resolve the absolute path to the project root
# This file is in src/core/, so the root is two levels up
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# Load environment variables from the .env file in the root directory
load_dotenv(PROJECT_ROOT / ".env")


def _resolve_unified_data_dir() -> Path:
    """Resolve the single canonical data root honoring PIKACHU_UNIFIED_DATA_ROOT."""
    env_root = (
        os.getenv("PIKACHU_UNIFIED_DATA_ROOT")
        or os.getenv("PIKACHU_DATA_ROOT")
        or ""
    ).strip()
    if env_root:
        candidate = Path(env_root)
        try:
            if candidate.exists() or candidate.parent.exists():
                return candidate
        except OSError:
            pass
    return PROJECT_ROOT / "data"


def _resolve_browser_state_dir(data_dir: Path, config_dir: Path) -> Path:
    """Resolve canonical browser_state directory shared across local and NAS runners."""
    env_bs = (os.getenv("PIKACHU_BROWSER_STATE_DIR") or "").strip()
    if env_bs:
        return Path(env_bs)
    shared_cfg = data_dir.parent / "config" / "browser_state"
    try:
        if shared_cfg.parent.exists():
            return shared_cfg
    except OSError:
        pass
    return config_dir / "browser_state"


def resolve_storage_path(path_value: str | Path, *, default_dir: Path | None = None) -> Path:
    """Resolve a configured storage path without depending on volatile process CWD.

    - Absolute paths are returned as-is.
    - Relative paths starting with ``data/`` or ``data\\`` anchor to ``DATA_DIR``.
    - Relative paths starting with ``config/`` or ``config\\`` anchor to ``CONFIG_DIR``.
    - Other relative paths anchor to ``PROJECT_ROOT``.
    """
    if not path_value:
        return default_dir if default_dir is not None else DATA_DIR
    p = Path(path_value)
    if p.is_absolute():
        return p
    parts = p.parts
    if parts and parts[0].lower() == "data":
        return DATA_DIR.joinpath(*parts[1:]) if len(parts) > 1 else DATA_DIR
    if parts and parts[0].lower() == "config":
        return CONFIG_DIR.joinpath(*parts[1:]) if len(parts) > 1 else CONFIG_DIR
    return PROJECT_ROOT / p


# 2. Centralized Path Configuration
# All directory references use these canonical variables (honoring PIKACHU_UNIFIED_DATA_ROOT)
DATA_DIR = _resolve_unified_data_dir()
DB_DIR = DATA_DIR / "db"
CACHE_DIR = DATA_DIR / "cache"
PARQUET_DIR = DATA_DIR / "parquet"
RAW_DATA_DIR = Path(os.getenv("PIKACHU_RAW_DATA_ROOT") or (DATA_DIR / "raw"))
SNAPSHOT_DIR = Path(os.getenv("PIKACHU_SNAPSHOT_ROOT") or (DATA_DIR / "snapshots"))
RAW_RESEARCH_DIR = Path(os.getenv("PIKACHU_RAW_RESEARCH_DIR") or (DATA_DIR / "raw_research"))
PROCESSED_RESEARCH_DIR = Path(os.getenv("PIKACHU_PROCESSED_DIR") or (DATA_DIR / "processed"))
REPORTS_DIR = Path(os.getenv("PIKACHU_REPORTS_DIR") or (DATA_DIR / "reports"))
INBOX_DIR = Path(os.getenv("PIKACHU_INBOX_DIR") or (DATA_DIR / "inbox"))
LOGS_DIR = DATA_DIR / "logs"

CONFIG_DIR = PROJECT_ROOT / "config"
BROWSER_STATE_DIR = _resolve_browser_state_dir(DATA_DIR, CONFIG_DIR)
HARVESTER_RULES_PATH = CONFIG_DIR / "harvester_rules.yaml"

JSON_DIR = PROJECT_ROOT / "json"
MODELS_DIR = JSON_DIR / "quant_lab" / "models"
KNOWLEDGE_BASE_DIR = JSON_DIR / "knowledge_base"
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"
OBSIDIAN_DIR = PROJECT_ROOT / "obsidian"
VISION_QUANT_DIR = JSON_DIR / "vision_quant"

# Key file paths
UNIVERSE_FILE = JSON_DIR / "universes.json"
CUSTOM_VAR_FILE = JSON_DIR / "custom_variables.json"
TRADE_IDEAS_FALLBACK = JSON_DIR / "trade_ideas_fallback.json"

# DuckDB file paths (all canonical databases are under DB_DIR)
MACRO_DUCKDB_PATH = DB_DIR / "macro_framework.duckdb"
RISKV_DUCKDB_PATH = DB_DIR / "riskv.duckdb"
TICKER_REGISTRY_PATH = DB_DIR / "ticker_registry.duckdb"
RESEARCH_RAG_DB_PATH = DB_DIR / "research_rag.duckdb"

# Ensure essential directories exist (best-effort so read-only test envs never crash)
for _directory in [
    DATA_DIR,
    DB_DIR,
    CACHE_DIR,
    PARQUET_DIR,
    RAW_DATA_DIR,
    RAW_RESEARCH_DIR,
    PROCESSED_RESEARCH_DIR,
    REPORTS_DIR,
    INBOX_DIR,
    LOGS_DIR,
    MODELS_DIR,
    KNOWLEDGE_BASE_DIR,
    OUTPUTS_DIR,
    VISION_QUANT_DIR,
]:
    try:
        _directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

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
