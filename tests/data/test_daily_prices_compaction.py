"""Unit tests for daily_prices upsert SQL and shadow-table compaction logic."""
from __future__ import annotations

from sqlalchemy import create_engine, text

from scripts.compact_daily_prices import deduplicate_sqlite_rows, normalize_field_value
from src.data.access.storage.mariadb import MariaDBMarketStore, _ROW_COLUMNS


def test_build_copy_sql_uses_upsert_on_mariadb_daily_prices(tmp_path):
    mysql_like = create_engine(f"sqlite:///{tmp_path / 'dummy.db'}")
    mysql_like.dialect.name = "mysql"
    store = MariaDBMarketStore(mysql_like)

    sql = store._build_copy_sql("daily_prices", "_uda_staging", _ROW_COLUMNS)
    assert "ON DUPLICATE KEY UPDATE" in sql
    assert "close_price = COALESCE(VALUES(close_price), daily_prices.close_price)" in sql
    assert "open_price = COALESCE(VALUES(open_price), daily_prices.open_price)" in sql
    assert "dataset_version = VALUES(dataset_version)" in sql

    sqlite_eng = create_engine(f"sqlite:///{tmp_path / 'real.db'}")
    sqlite_store = MariaDBMarketStore(sqlite_eng)
    sql_sqlite = sqlite_store._build_copy_sql("daily_prices", "_uda_staging", _ROW_COLUMNS)
    assert "ON DUPLICATE KEY UPDATE" not in sql_sqlite


def test_sqlite_compaction_normalizes_malformed_fields_and_preserves_winners(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'compact.db'}")
    store = MariaDBMarketStore(eng)
    with eng.begin() as conn:
        store._ensure_sqlite_tables(conn, "daily_prices")
        conn.execute(
            text(
                """
                CREATE TABLE daily_prices_compact (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    field TEXT NOT NULL,
                    trade_date DATETIME NOT NULL,
                    open_price REAL, high_price REAL, low_price REAL,
                    close_price REAL, sett_price REAL, volume REAL,
                    dataset_version TEXT, provider_timestamp DATETIME,
                    available_at DATETIME, ingested_at DATETIME,
                    is_manual_override BOOLEAN NOT NULL DEFAULT 0
                )
                """
            )
        )
        rows = [
            (1, "SPX Index", "OHLC\n2021-07-13", "2021-07-13", 4350.0, "v1", 0),
            (2, "SPX Index", "OHLC", "2021-07-13", 4369.2, "v2", 0),
            (3, "EURUSD Curncy", "close_price", "2026-12-04", 1.055, "v_ovr", 1),
            (4, "EURUSD Curncy", "close_price", "2026-12-04", 1.051, "v_newer_non_ovr", 0),
        ]
        for _rid, sym, fld, dt_s, px, ver, ovr in rows:
            conn.execute(
                text(
                    "INSERT INTO daily_prices (symbol, field, trade_date, close_price, dataset_version, is_manual_override) "
                    "VALUES (:sym, :fld, :dt_s, :px, :ver, :ovr)"
                ),
                {"sym": sym, "fld": fld, "dt_s": dt_s, "px": px, "ver": ver, "ovr": ovr},
            )
        # Re-read using id ordering via deduplicate helper
        kept = deduplicate_sqlite_rows(conn, "daily_prices", "daily_prices_compact")
        assert kept == 2
        res = conn.execute(text("SELECT symbol, field, close_price, dataset_version FROM daily_prices_compact ORDER BY symbol")).fetchall()
        assert res[0] == ("EURUSD Curncy", "close_price", 1.055, "v_ovr")
        assert res[1] == ("SPX Index", "OHLC", 4369.2, "v2")
    assert normalize_field_value("OHLC\n2021-07-13") == "OHLC"
