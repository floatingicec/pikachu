# -*- coding: utf-8 -*-
"""Isolated unit tests for purge_synthetic_korea_flows() in src/data/korea_flows/sync.py.

Uses only an isolated ``tmp_path`` DuckDB file and an in-memory SQLite / mocked
MariaDB connection — ZERO live MariaDB or production DuckDB writes occur during pytest.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import duckdb
import pytest
from sqlalchemy import create_engine, text

from src.data.korea_flows import sync as kf_sync


def _seed_isolated_daily_prices():
    """Create an in-memory SQLite engine mimicking canonical MariaDB daily_prices."""
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE daily_prices (
                    id INTEGER PRIMARY KEY,
                    symbol VARCHAR(50) NOT NULL,
                    field VARCHAR(20) NOT NULL DEFAULT 'OHLC',
                    trade_date DATE NOT NULL,
                    open_price NUMERIC,
                    high_price NUMERIC,
                    low_price NUMERIC,
                    close_price NUMERIC,
                    volume BIGINT,
                    source VARCHAR(16),
                    dataset_version VARCHAR(64)
                )
                """
            )
        )
        rows = [
            # Synthetic dataset_version = '1' (MUST BE PURGED)
            (305501, "equity.korea.flows", "OHLC", "2026-07-31", 120.5, 125.0, 118.0, 121.2, 500, "krx", "1"),
            # All-zero weekend rows with dataset_version IS NULL (MUST BE PURGED)
            (305597, "equity.korea.flows", "OHLC", "2026-08-01", 0.0, 0.0, 0.0, 0.0, 0, "krx", None),  # Saturday
            (305598, "equity.korea.flows", "OHLC", "2026-08-02", 0.0, 0.0, 0.0, 0.0, 0, "krx", None),  # Sunday
            # All-zero WEEKDAY row with dataset_version IS NULL (MUST BE PRESERVED)
            (305599, "equity.korea.flows", "OHLC", "2026-08-03", 0.0, 0.0, 0.0, 0.0, 0, "krx", None),  # Monday
            # Real non-zero equity.korea.flows row (MUST BE PRESERVED)
            (305600, "equity.korea.flows", "OHLC", "2026-08-04", 10.0, 15.0, 9.0, 12.5, 1000, "krx", None),
            # Real non-zero weekend equity.korea.flows row (MUST BE PRESERVED)
            (305601, "equity.korea.flows", "OHLC", "2026-08-08", 0.0, 0.0, 0.0, 5.0, 0, "krx", None),  # Saturday non-zero
            # Real benchmark symbols (MUST NEVER BE TOUCHED even if dataset_version='1' or weekend zero)
            (400001, "KOSPI Index", "OHLC", "2026-08-01", 0.0, 0.0, 0.0, 0.0, 0, "BLOOMBERG", None),
            (400002, "KOSPI Index", "OHLC", "2026-08-03", 2600.0, 2650.0, 2590.0, 2640.0, 100000, "BLOOMBERG", "1"),
            (400003, "KOSPI2 Index", "OHLC", "2026-08-03", 350.0, 355.0, 348.0, 353.0, 50000, "BLOOMBERG", "1"),
        ]
        for r in rows:
            conn.execute(
                text(
                    "INSERT INTO daily_prices "
                    "(id, symbol, field, trade_date, open_price, high_price, low_price, close_price, volume, source, dataset_version) "
                    "VALUES (:id, :sym, :fld, :td, :o, :h, :l, :c, :v, :src, :dv)"
                ),
                {
                    "id": r[0],
                    "sym": r[1],
                    "fld": r[2],
                    "td": r[3],
                    "o": r[4],
                    "h": r[5],
                    "l": r[6],
                    "c": r[7],
                    "v": r[8],
                    "src": r[9],
                    "dv": r[10],
                },
            )
    return engine


def _seed_isolated_duckdb(db_path: Path) -> None:
    """Create an isolated DuckDB matching production korea_flows.duckdb tables."""
    with duckdb.connect(str(db_path)) as con:
        con.execute(
            """
            CREATE TABLE seibro_outbound_flows (
                date TIMESTAMP,
                buy_amount DOUBLE,
                sell_amount DOUBLE,
                outbound_net_flow DOUBLE,
                as_of_timestamp TIMESTAMP
            )
            """
        )
        con.executemany(
            "INSERT INTO seibro_outbound_flows VALUES (?, ?, ?, ?, ?)",
            [
                # 3 accounting-violating synthetic rows (MUST BE PURGED)
                (datetime(2026, 10, 6), 1242.1, 953.7, 261.8, datetime(2026, 10, 7, 2, 22, 34)),
                (datetime(2026, 10, 7), 1305.9, 887.0, 312.4, datetime(2026, 10, 7, 23, 49, 3)),
                (datetime(2026, 10, 8), 1193.5, 895.8, 286.6, datetime(2026, 10, 8, 0, 23, 12)),
                # 3 valid accounting-consistent rows (MUST BE PRESERVED, incl. <= 0.05 rounding)
                (datetime(2026, 10, 2), 1324.0, 1361.0, -37.0, datetime(2026, 10, 4, 1, 0, 0)),
                (datetime(2026, 10, 9), 556.32, 1239.96, -683.64, datetime(2026, 11, 24, 1, 0, 0)),
                (datetime(2026, 12, 4), 513.84, 927.17, -413.30, datetime(2026, 12, 7, 2, 0, 0)),  # |residual| = 0.03 <= 0.05
            ],
        )
        con.execute(
            """
            CREATE TABLE krx_investor_flows (
                date TIMESTAMP,
                foreign_cash_krw DOUBLE,
                source VARCHAR
            )
            """
        )
        con.executemany(
            "INSERT INTO krx_investor_flows VALUES (?, ?, ?)",
            [
                (datetime(2026, 12, 3), 412.5, "BOK ECOS 802Y001/0030000"),
                (datetime(2026, 12, 4), -934.3, "BOK ECOS 802Y001/0030000"),
            ],
        )
        con.execute(
            """
            CREATE TABLE kofia_retail_flows (
                date TIMESTAMP,
                value DOUBLE,
                source VARCHAR
            )
            """
        )
        con.executemany(
            "INSERT INTO kofia_retail_flows VALUES (?, ?, ?)",
            [
                (datetime(2026, 10, 31), 24100.2, "BOK ECOS 901Y056/S23E (KRW Bn)"),
                (datetime(2026, 11, 30), 24762.4, "BOK ECOS 901Y056/S23E (KRW Bn)"),
            ],
        )
        con.execute(
            """
            CREATE TABLE bok_bop_current_account (
                date TIMESTAMP,
                value DOUBLE
            )
            """
        )
        con.execute("INSERT INTO bok_bop_current_account VALUES (?, ?)", (datetime(2026, 10, 31), 9800.0))


def _make_mock_dao(engine):
    mock_dao = MagicMock()
    tx_calls = {"count": 0}

    @contextmanager
    def _canonical_connection():
        with engine.connect() as conn:
            yield conn

    @contextmanager
    def _canonical_transaction():
        tx_calls["count"] += 1
        with engine.begin() as conn:
            yield conn

    mock_dao.canonical_connection.side_effect = _canonical_connection
    mock_dao.canonical_transaction.side_effect = _canonical_transaction
    return mock_dao, tx_calls


def test_purge_dry_run_default_is_strictly_read_only(tmp_path: Path):
    """Default confirm=False must report exact candidates and mutate 0 rows across both stores."""
    engine = _seed_isolated_daily_prices()
    db_path = tmp_path / "korea_flows.duckdb"
    _seed_isolated_duckdb(db_path)
    mock_dao, tx_calls = _make_mock_dao(engine)

    with patch.object(kf_sync, "dao", mock_dao):
        res = kf_sync.purge_synthetic_korea_flows(duckdb_path=db_path)

    # Backward-compatible top-level keys
    assert res["status"] == "DRY_RUN"
    assert res["confirm_required"] is True
    assert res["candidate_rows"] == 6
    assert res["deleted_rows"] == 0
    assert "Dry-run only" in res["message"]

    # Structured per-store details
    assert res["mariadb"]["candidate_rows"] == 3
    assert res["mariadb"]["deleted_rows"] == 0
    assert res["mariadb"]["matched_ids"] == [305501, 305597, 305598]
    assert res["mariadb"]["matched_dates"] == ["2026-07-31", "2026-08-01", "2026-08-02"]

    assert res["duckdb"]["status"] == "OK"
    assert res["duckdb"]["candidate_rows"] == 3
    assert res["duckdb"]["deleted_rows"] == 0
    assert res["duckdb"]["matched_dates"] == ["2026-10-06", "2026-10-07", "2026-10-08"]

    # Zero transactions / mutations executed
    assert tx_calls["count"] == 0
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM daily_prices")).scalar() == 9
    with duckdb.connect(str(db_path), read_only=True) as con:
        assert con.execute("SELECT COUNT(*) FROM seibro_outbound_flows").fetchone()[0] == 6


def test_purge_confirmed_deletes_only_synthetic_and_preserves_all_real_rows(tmp_path: Path):
    """confirm=True must delete strictly synthetic rows and preserve all real MariaDB & DuckDB data."""
    engine = _seed_isolated_daily_prices()
    db_path = tmp_path / "korea_flows.duckdb"
    _seed_isolated_duckdb(db_path)
    mock_dao, tx_calls = _make_mock_dao(engine)

    with patch.object(kf_sync, "dao", mock_dao):
        res = kf_sync.purge_synthetic_korea_flows(confirm=True, duckdb_path=db_path)
        post_dry = kf_sync.purge_synthetic_korea_flows(confirm=False, duckdb_path=db_path)

    assert res["status"] == "PURGED"
    assert res["confirm_required"] is False
    assert res["candidate_rows"] == 6
    assert res["deleted_rows"] == 6
    assert res["mariadb"]["deleted_rows"] == 3
    assert res["duckdb"]["deleted_rows"] == 3
    assert tx_calls["count"] == 1

    # Post-purge dry-run must report 0 remaining candidates
    assert post_dry["status"] == "DRY_RUN"
    assert post_dry["candidate_rows"] == 0
    assert post_dry["mariadb"]["candidate_rows"] == 0
    assert post_dry["duckdb"]["candidate_rows"] == 0

    # Verify MariaDB preservation: real weekday/non-zero equity.korea.flows + all KOSPI/KOSPI2 intact
    with engine.connect() as conn:
        remaining_ids = [
            r[0] for r in conn.execute(text("SELECT id FROM daily_prices ORDER BY id")).fetchall()
        ]
    assert remaining_ids == [305599, 305600, 305601, 400001, 400002, 400003]

    # Verify DuckDB preservation: 3 valid SEIBRO rows + all KRX/KOFIA/BOK rows intact
    with duckdb.connect(str(db_path), read_only=True) as con:
        seibro_dates = [
            r[0].strftime("%Y-%m-%d")
            for r in con.execute("SELECT date FROM seibro_outbound_flows ORDER BY date").fetchall()
        ]
        assert seibro_dates == ["2026-10-02", "2026-10-09", "2026-12-04"]
        assert con.execute("SELECT COUNT(*) FROM krx_investor_flows").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM kofia_retail_flows").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM bok_bop_current_account").fetchone()[0] == 1


def test_purge_handles_missing_duckdb_file_and_missing_table_cleanly(tmp_path: Path):
    """Missing DuckDB file or missing seibro_outbound_flows table must not raise."""
    engine = _seed_isolated_daily_prices()
    mock_dao, _ = _make_mock_dao(engine)

    # Case 1: non-existent DuckDB path
    missing_path = tmp_path / "does_not_exist.duckdb"
    with patch.object(kf_sync, "dao", mock_dao):
        res_missing = kf_sync.purge_synthetic_korea_flows(confirm=False, duckdb_path=missing_path)
    assert res_missing["duckdb"]["status"] == "MISSING_DB"
    assert res_missing["duckdb"]["candidate_rows"] == 0
    assert res_missing["candidate_rows"] == 3

    # Case 2: DuckDB file exists without seibro_outbound_flows table
    empty_db = tmp_path / "no_seibro.duckdb"
    with duckdb.connect(str(empty_db)) as con:
        con.execute("CREATE TABLE krx_investor_flows (date TIMESTAMP, foreign_cash_krw DOUBLE)")
    with patch.object(kf_sync, "dao", mock_dao):
        res_no_tbl = kf_sync.purge_synthetic_korea_flows(confirm=False, duckdb_path=empty_db)
    assert res_no_tbl["duckdb"]["status"] == "MISSING_TABLE"
    assert res_no_tbl["duckdb"]["candidate_rows"] == 0
    assert res_no_tbl["candidate_rows"] == 3


def test_purge_uses_native_mariadb_sql_predicate_on_mariadb_dialect(tmp_path: Path):
    """Verify MariaDB dialect emits CAST(dataset_version AS CHAR) = '1' and DAYOFWEEK(trade_date) IN (1, 7)."""
    executed_sql: list[str] = []

    mock_conn = MagicMock()
    mock_conn.dialect.name = "mariadb"
    select_res = MagicMock()
    select_res.fetchall.return_value = [(305597, "2026-08-01"), (305598, "2026-08-02")]
    delete_res = MagicMock()
    delete_res.rowcount = 2

    def _exec(stmt):
        sql = str(stmt)
        executed_sql.append(sql)
        return delete_res if sql.strip().upper().startswith("DELETE") else select_res

    mock_conn.execute.side_effect = _exec

    @contextmanager
    def _ctx():
        yield mock_conn

    mock_dao = MagicMock()
    mock_dao.canonical_connection.side_effect = _ctx
    mock_dao.canonical_transaction.side_effect = _ctx

    with patch.object(kf_sync, "dao", mock_dao):
        res = kf_sync.purge_synthetic_korea_flows(
            confirm=True,
            duckdb_path=tmp_path / "missing.duckdb",
        )

    assert res["status"] == "PURGED"
    assert res["mariadb"]["deleted_rows"] == 2
    assert len(executed_sql) == 2
    for sql in executed_sql:
        assert "CAST(dataset_version AS CHAR) = '1'" in sql
        assert "DAYOFWEEK(trade_date) IN (1, 7)" in sql
        assert "open_price = 0" in sql
        assert "COALESCE(volume, 0) = 0" in sql
