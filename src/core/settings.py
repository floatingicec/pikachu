from __future__ import annotations

import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

class AppSettings(BaseSettings):
    # Databases
    DB_SERVER: str = "127.0.0.1"
    DB_USER: str = "root"
    DB_PASSWORD: str = ""
    DB_PORT: str = "3306"
    VNPY_DB_URL: Optional[str] = None

    # Ext APIs
    MINIMAX_API_KEY: str = ""
    MINIMAX_BASE_URL: str = "https://api.minimax.io/v1"
    MINIMAX_MODEL: str = "MiniMax-M2.7"
    VANDA_API_KEY: str = ""
    VANDA_API_BASE_URL: str = "https://api.vanda-analytics.com"

    # Paths
    DATA_DIR: Path = PROJECT_ROOT / "data"
    CACHE_DIR: Path = PROJECT_ROOT / "data" / "cache"
    PARQUET_DIR: Path = PROJECT_ROOT / "data" / "parquet"
    MODELS_DIR: Path = PROJECT_ROOT / "json" / "quant_lab" / "models"
    KNOWLEDGE_BASE_DIR: Path = PROJECT_ROOT / "json" / "knowledge_base"
    SCRIPTS_DIR: Path = PROJECT_ROOT / "scripts"
    OUTPUTS_DIR: Path = PROJECT_ROOT / "outputs"
    UNIVERSE_FILE: Path = PROJECT_ROOT / "json" / "universes.json"
    RISKV_DUCKDB_PATH: Path = PROJECT_ROOT / "data" / "db" / "riskv.duckdb"

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding='utf-8',
        extra='ignore'
    )

    def get_sql_maria_url(self) -> str:
        return f"mariadb+mariadbconnector://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_SERVER}:{self.DB_PORT}/"

    def get_sql_mssql_url(self) -> str:
        return f"mssql+pyodbc://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_SERVER}:{self.DB_PORT}/"

settings = AppSettings()
