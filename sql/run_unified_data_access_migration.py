"""Apply the additive unified-data schema migration without prompts or fallbacks."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
from typing import Any, Callable

from sqlalchemy import text

from src.data.access.storage import DataStoreConfigurationError, create_database_engine


SCHEMA_PATH = Path(__file__).with_name("unified_data_access_schema.sql")
DAILY_PRICE_COLUMNS = (
    ("dataset_version", "VARCHAR(64) NULL"),
    ("provider_timestamp", "DATETIME NULL"),
    ("available_at", "DATETIME NULL"),
    ("ingested_at", "DATETIME NULL"),
    ("is_manual_override", "BOOLEAN NOT NULL DEFAULT FALSE"),
)
LEGACY_DAILY_PRICE_KEY = "uk_symbol_field_date"
VERSIONED_DAILY_PRICE_KEY = "uk_symbol_field_date_version"
LEGACY_SNAPSHOT_NATURAL_KEY = "uk_snapshot_dataset_version"


class MigrationError(RuntimeError):
    """Raised when any required unified-data DDL statement fails."""


def schema_statements(schema_path: str | Path = SCHEMA_PATH) -> tuple[str, ...]:
    """Load executable semicolon-delimited DDL, excluding whole-line SQL comments."""
    try:
        source = Path(schema_path).read_text(encoding="utf-8")
    except OSError as exc:
        raise MigrationError(f"could not read migration schema: {schema_path}") from exc
    executable = "\n".join(
        line for line in source.splitlines() if not line.lstrip().startswith("--")
    )
    return tuple(statement.strip() for statement in executable.split(";") if statement.strip())


def _column_exists(connection: Any, column_name: str) -> bool:
    result = connection.execute(
        text(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = DATABASE() "
            "AND table_name = :table_name AND column_name = :column_name"
        ),
        {"table_name": "daily_prices", "column_name": column_name},
    )
    return result.scalar_one_or_none() is not None


def _index_exists(connection: Any, index_name: str, *, table_name: str = "daily_prices") -> bool:
    result = connection.execute(
        text(
            "SELECT 1 FROM information_schema.statistics "
            "WHERE table_schema = DATABASE() "
            "AND table_name = :table_name AND index_name = :index_name "
            "LIMIT 1"
        ),
        {"table_name": table_name, "index_name": index_name},
    )
    return result.scalar_one_or_none() is not None


def _ensure_versioned_daily_price_key(connection: Any) -> None:
    if not _index_exists(connection, VERSIONED_DAILY_PRICE_KEY):
        connection.execute(
            text(
                "ALTER TABLE daily_prices ADD UNIQUE INDEX "
                "uk_symbol_field_date_version "
                "(symbol, field, trade_date, dataset_version)"
            )
        )
    if _index_exists(connection, LEGACY_DAILY_PRICE_KEY):
        connection.execute(text("ALTER TABLE daily_prices DROP INDEX uk_symbol_field_date"))


def _remove_legacy_snapshot_natural_key(connection: Any) -> None:
    """Leave snapshot_id as the sole uniqueness boundary for semantic evidence."""
    if _index_exists(
        connection, LEGACY_SNAPSHOT_NATURAL_KEY, table_name="dataset_snapshots"
    ):
        connection.execute(
            text("ALTER TABLE dataset_snapshots DROP INDEX uk_snapshot_dataset_version")
        )


def run_migration(
    database_url: str,
    *,
    engine_factory: Callable[[str], Any] | None = None,
    schema_path: str | Path = SCHEMA_PATH,
) -> None:
    """Create metadata and add only missing canonical columns, failing as one operation."""
    try:
        engine = (
            engine_factory(database_url)
            if engine_factory is not None
            else create_database_engine(database_url)
        )
        with engine.begin() as connection:
            for statement in schema_statements(schema_path):
                connection.execute(text(statement))
            for column_name, definition in DAILY_PRICE_COLUMNS:
                if not _column_exists(connection, column_name):
                    connection.execute(
                        text(f"ALTER TABLE daily_prices ADD COLUMN {column_name} {definition}")
                    )
            _ensure_versioned_daily_price_key(connection)
            _remove_legacy_snapshot_natural_key(connection)
    except DataStoreConfigurationError:
        raise
    except Exception as exc:
        raise MigrationError("unified data access migration failed") from exc


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url-env",
        default="UNIFIED_DATA_ACCESS_DATABASE_URL",
        help="name of the environment variable that contains the database URL",
    )
    return parser


def main(
    argv: list[str] | None = None,
    *,
    engine_factory: Callable[[str], Any] | None = None,
) -> int:
    """Run the migration and return a process status without interactive recovery."""
    arguments = _parser().parse_args(argv)
    database_url = os.getenv(arguments.database_url_env)
    if not database_url:
        print(
            f"missing required database URL environment variable: {arguments.database_url_env}",
            file=sys.stderr,
        )
        return 2
    try:
        run_migration(database_url, engine_factory=engine_factory)
    except (DataStoreConfigurationError, MigrationError) as exc:
        cause = exc.__cause__
        detail = str(cause) if cause is not None else str(exc)
        print(f"unified data access migration failed: {detail}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
