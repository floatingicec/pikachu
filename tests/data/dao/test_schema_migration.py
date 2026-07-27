"""Behaviour tests for the non-interactive unified-data migration."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest


_RUNNER_PATH = (
    Path(__file__).resolve().parents[3]
    / "sql"
    / "run_unified_data_access_migration.py"
)
_SPEC = importlib.util.spec_from_file_location("unified_data_access_migration", _RUNNER_PATH)
assert _SPEC is not None and _SPEC.loader is not None
migration = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(migration)


class _Result:
    def __init__(self, value: object | None) -> None:
        self._value = value

    def scalar_one_or_none(self) -> object | None:
        return self._value


class _RecordingConnection:
    def __init__(
        self,
        existing_columns: set[str],
        *,
        existing_indexes: set[str] | None = None,
        fail_statement: str | None = None,
    ) -> None:
        self.existing_columns = existing_columns
        self.existing_indexes = set(existing_indexes or ())
        self.fail_statement = fail_statement
        self.statements: list[str] = []

    def execute(self, statement: Any, parameters: dict[str, object] | None = None) -> _Result:
        sql = str(statement)
        self.statements.append(sql)
        if self.fail_statement is not None and self.fail_statement in sql:
            raise RuntimeError("database rejected statement")
        if "information_schema.columns" in sql:
            assert parameters is not None
            column = str(parameters["column_name"])
            return _Result(1 if column in self.existing_columns else None)
        if "information_schema.statistics" in sql:
            assert parameters is not None
            index = str(parameters["index_name"])
            return _Result(1 if index in self.existing_indexes else None)
        if sql.startswith("ALTER TABLE daily_prices ADD COLUMN"):
            self.existing_columns.add(sql.split()[5])
        if sql.startswith("ALTER TABLE daily_prices ADD UNIQUE INDEX"):
            self.existing_indexes.add(sql.split()[6])
        if sql.startswith("ALTER TABLE") and " DROP INDEX " in sql:
            self.existing_indexes.remove(sql.split()[-1])
        return _Result(None)


class _Transaction:
    def __init__(self, connection: _RecordingConnection) -> None:
        self.connection = connection

    def __enter__(self) -> _RecordingConnection:
        return self.connection

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        return False


class _RecordingEngine:
    def __init__(self, connection: _RecordingConnection) -> None:
        self.connection = connection

    def begin(self) -> _Transaction:
        return _Transaction(self.connection)


def test_migration_creates_metadata_and_adds_only_missing_columns():
    """Catches a rerunnable migration that unconditionally alters an existing table."""
    connection = _RecordingConnection({"dataset_version", "ingested_at"})
    engine = _RecordingEngine(connection)

    migration.run_migration("mariadb://example", engine_factory=lambda _: engine)

    creates = [sql for sql in connection.statements if sql.startswith("CREATE TABLE")]
    alters = [sql for sql in connection.statements if sql.startswith("ALTER TABLE")]
    checks = [sql for sql in connection.statements if "information_schema.columns" in sql]
    assert len(creates) == 6
    assert any("central_bank_policy_snapshots" in statement for statement in creates)
    assert any("data_corrections" in statement for statement in creates)
    assert any("refresh_jobs" in statement for statement in creates)
    assert any("dataset_versions" in statement for statement in creates)
    assert any("data_issues" in statement for statement in creates)
    assert any("dataset_snapshots" in statement for statement in creates)
    assert len(checks) == len(migration.DAILY_PRICE_COLUMNS)
    assert [sql for sql in alters if "ADD COLUMN" in sql] == [
        "ALTER TABLE daily_prices ADD COLUMN provider_timestamp DATETIME NULL",
        "ALTER TABLE daily_prices ADD COLUMN available_at DATETIME NULL",
        "ALTER TABLE daily_prices ADD COLUMN is_manual_override BOOLEAN NOT NULL DEFAULT FALSE",
    ]
    assert "ALTER TABLE daily_prices ADD UNIQUE INDEX uk_symbol_field_date_version (symbol, field, trade_date, dataset_version)" in alters


def test_migration_is_idempotent_after_its_first_successful_run():
    """Catches an otherwise successful migration attempting duplicate ALTER TABLE statements."""
    columns: set[str] = set()
    connection = _RecordingConnection(columns)
    engine = _RecordingEngine(connection)

    migration.run_migration("mariadb://example", engine_factory=lambda _: engine)
    first_alter_count = sum(
        statement.startswith("ALTER TABLE") for statement in connection.statements
    )
    migration.run_migration("mariadb://example", engine_factory=lambda _: engine)
    second_alter_count = sum(
        statement.startswith("ALTER TABLE") for statement in connection.statements
    )

    assert first_alter_count == len(migration.DAILY_PRICE_COLUMNS) + 1
    assert second_alter_count == first_alter_count


def test_migration_replaces_the_legacy_natural_key_with_a_version_aware_key():
    """Catches a versioned publisher blocked by the old three-column uniqueness rule."""
    connection = _RecordingConnection(
        set(), existing_indexes={"uk_symbol_field_date"}
    )
    engine = _RecordingEngine(connection)

    migration.run_migration("mariadb://example", engine_factory=lambda _: engine)

    assert connection.existing_indexes == {"uk_symbol_field_date_version"}
    assert "ALTER TABLE daily_prices ADD UNIQUE INDEX uk_symbol_field_date_version (symbol, field, trade_date, dataset_version)" in connection.statements
    assert "ALTER TABLE daily_prices DROP INDEX uk_symbol_field_date" in connection.statements


def test_migration_removes_snapshot_natural_key_that_omits_contract_version():
    """Catches snapshot versions being blocked when only the contract changes."""
    connection = _RecordingConnection(
        set(), existing_indexes={"uk_snapshot_dataset_version"}
    )
    engine = _RecordingEngine(connection)

    migration.run_migration("mariadb://example", engine_factory=lambda _: engine)

    assert "uk_snapshot_dataset_version" not in connection.existing_indexes
    assert (
        "ALTER TABLE dataset_snapshots DROP INDEX uk_snapshot_dataset_version"
        in connection.statements
    )


def test_migration_cli_returns_nonzero_when_any_statement_fails(monkeypatch, capsys):
    """Catches the old warning-and-continue behavior after a failed DDL statement."""
    monkeypatch.setenv("TASK5_DATABASE_URL", "mariadb://example")
    connection = _RecordingConnection(set(), fail_statement="CREATE TABLE")
    engine = _RecordingEngine(connection)

    exit_code = migration.main(
        ["--database-url-env", "TASK5_DATABASE_URL"],
        engine_factory=lambda _: engine,
    )

    assert exit_code == 1
    assert "database rejected statement" in capsys.readouterr().err
