"""Atomic shadow-table compaction for pikachu_v2.daily_prices."""
from __future__ import annotations

import argparse
import logging
from pathlib import Path
import sys
from typing import Any

from sqlalchemy import text

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

logger = logging.getLogger(__name__)

BENCHMARK_SYMBOLS: tuple[str, ...] = (
    "SPX Index", "EURUSD Curncy", "USDJPY Curncy", "USDCNH Curncy",
    "USDHKD Curncy", "CNH1M Curncy", "HKD1M Curncy", "HIHD03M Index",
    "USOSFR1 Curncy", "CCSWNI1 Curncy", "CL1 Comdty", "XAU Curncy",
)

SHADOW_TABLE = "daily_prices_compact"
BACKUP_TABLE = "daily_prices_backup_pre_compact"


def normalize_field_value(raw_field: str | None) -> str:
    """Normalize malformed newline-embedded field values (e.g. 'OHLC\\n2021-07-13' -> 'OHLC')."""
    text_val = str(raw_field or "OHLC").replace("\r", "")
    clean = text_val.split("\n", 1)[0].strip()
    return (clean[:20] if clean else "OHLC")


def deduplicate_sqlite_rows(conn: Any, source_table: str = "daily_prices", target_table: str = SHADOW_TABLE) -> int:
    """Portable SQLite compaction helper normalizing fields and keeping top manual/latest rowid per (symbol, date, field)."""
    rows = conn.execute(
        text(
            f"SELECT rowid AS _rid, symbol, field, trade_date, open_price, high_price, low_price, "
            f"close_price, sett_price, volume, dataset_version, provider_timestamp, "
            f"available_at, ingested_at, is_manual_override "
            f"FROM {source_table} WHERE symbol IS NOT NULL AND trade_date IS NOT NULL "
            f"ORDER BY is_manual_override DESC, rowid DESC"
        )
    ).mappings().all()
    seen: set[tuple[str, str, str]] = set()
    kept: list[dict[str, object]] = []
    for row in rows:
        clean_field = normalize_field_value(row["field"])
        key = (str(row["symbol"]), str(row["trade_date"]), clean_field)
        if key in seen:
            continue
        seen.add(key)
        rec = {k: v for k, v in dict(row).items() if k != "_rid"}
        rec["field"] = clean_field
        kept.append(rec)
    if kept:
        cols = tuple(kept[0].keys())
        col_sql = ", ".join(cols)
        ph_sql = ", ".join(f":{c}" for c in cols)
        conn.execute(text(f"INSERT INTO {target_table} ({col_sql}) VALUES ({ph_sql})"), kept)
    return len(kept)


def audit_table_metrics(conn: Any, table_name: str = "daily_prices") -> dict[str, Any]:
    """Collect exact row counts, size MB, malformed field count, and benchmark checksums."""
    tbl_meta = conn.execute(
        text(
            "SELECT table_rows, ROUND(data_length/1024/1024, 2) AS data_mb, "
            "ROUND(index_length/1024/1024, 2) AS idx_mb, "
            "ROUND((data_length + index_length)/1024/1024, 2) AS total_mb, "
            "ROUND(data_free/1024/1024, 2) AS free_mb, auto_increment "
            "FROM information_schema.TABLES WHERE table_schema = DATABASE() AND table_name = :tbl"
        ),
        {"tbl": table_name},
    ).mappings().one_or_none()
    exact_rows = int(conn.execute(text(f"SELECT COUNT(*) FROM {table_name}")).scalar() or 0)
    distinct_syms = int(conn.execute(text(f"SELECT COUNT(DISTINCT symbol) FROM {table_name} WHERE symbol IS NOT NULL")).scalar() or 0)
    malformed = int(conn.execute(text(f"SELECT COUNT(*) FROM {table_name} WHERE field LIKE '%\\n%' OR field LIKE '%\\r%'")).scalar() or 0)
    benchmarks: dict[str, tuple[int, str, float | None]] = {}
    for sym in BENCHMARK_SYMBOLS:
        row = conn.execute(
            text(
                f"SELECT COUNT(DISTINCT trade_date) AS n_dates, MAX(trade_date) AS max_dt, "
                f"(SELECT COALESCE(close_price, sett_price) FROM {table_name} t2 "
                f" WHERE t2.symbol = :sym AND (t2.close_price IS NOT NULL OR t2.sett_price IS NOT NULL) "
                f" ORDER BY t2.trade_date DESC, t2.is_manual_override DESC, t2.id DESC LIMIT 1) AS latest_px "
                f"FROM {table_name} WHERE symbol = :sym"
            ),
            {"sym": sym},
        ).mappings().one()
        if int(row["n_dates"] or 0) > 0:
            px = float(row["latest_px"]) if row["latest_px"] is not None else None
            benchmarks[sym] = (int(row["n_dates"]), str(row["max_dt"])[:10], px)
    meta_dict = dict(tbl_meta) if tbl_meta else {}
    return {
        "table": table_name, "exact_rows": exact_rows, "distinct_symbols": distinct_syms,
        "malformed_fields": malformed, "benchmarks": benchmarks, **meta_dict,
    }


def create_shadow_table(conn: Any, shadow_table: str = SHADOW_TABLE) -> None:
    """Create lean target schema with non-redundant indexes on (symbol, trade_date, field)."""
    exists_backup = conn.execute(
        text("SELECT COUNT(*) FROM information_schema.TABLES WHERE table_schema = DATABASE() AND table_name = :tbl"),
        {"tbl": BACKUP_TABLE},
    ).scalar()
    if int(exists_backup or 0) > 0:
        raise RuntimeError(f"Backup table {BACKUP_TABLE} already exists; clean it up before running compaction.")
    conn.execute(text(f"DROP TABLE IF EXISTS {shadow_table}"))
    conn.execute(
        text(
            f"""
            CREATE TABLE {shadow_table} (
                id bigint(20) unsigned NOT NULL AUTO_INCREMENT,
                symbol varchar(50) NOT NULL,
                field varchar(20) NOT NULL DEFAULT 'OHLC',
                trade_date date NOT NULL,
                open_price decimal(18,8) DEFAULT NULL,
                high_price decimal(18,8) DEFAULT NULL,
                low_price decimal(18,8) DEFAULT NULL,
                close_price decimal(18,8) DEFAULT NULL,
                sett_price decimal(18,8) DEFAULT NULL,
                volume bigint(20) DEFAULT NULL,
                open_interest bigint(20) DEFAULT NULL,
                created_at timestamp NOT NULL DEFAULT current_timestamp(),
                source varchar(16) DEFAULT NULL,
                dataset_version varchar(64) DEFAULT NULL,
                provider_timestamp datetime DEFAULT NULL,
                available_at datetime DEFAULT NULL,
                ingested_at datetime DEFAULT NULL,
                is_manual_override tinyint(1) NOT NULL DEFAULT 0,
                PRIMARY KEY (id),
                UNIQUE KEY uk_symbol_date_field (symbol, trade_date, field),
                KEY idx_date (trade_date)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
    )


def _insert_symbol_chunk(conn: Any, symbols: list[str], shadow_table: str) -> int:
    params = {f"s{i}": sym for i, sym in enumerate(symbols)}
    ph = ", ".join(f":s{i}" for i in range(len(symbols)))
    clean_expr = "LEFT(TRIM(SUBSTRING_INDEX(REPLACE(field, '\\r', ''), '\\n', 1)), 20)"
    sql = f"""
        INSERT INTO {shadow_table} (
            symbol, field, trade_date, open_price, high_price, low_price,
            close_price, sett_price, volume, open_interest, created_at,
            source, dataset_version, provider_timestamp, available_at,
            ingested_at, is_manual_override
        )
        SELECT
            symbol, clean_field, trade_date, open_price, high_price, low_price,
            close_price, sett_price, volume, open_interest, created_at,
            source, dataset_version, provider_timestamp, available_at,
            ingested_at, is_manual_override
        FROM (
            SELECT
                symbol,
                CASE WHEN {clean_expr} = '' THEN 'OHLC' ELSE {clean_expr} END AS clean_field,
                trade_date, open_price, high_price, low_price,
                close_price, sett_price, volume, open_interest, created_at,
                source, dataset_version, provider_timestamp, available_at,
                ingested_at, is_manual_override,
                ROW_NUMBER() OVER (
                    PARTITION BY symbol, trade_date,
                        CASE WHEN {clean_expr} = '' THEN 'OHLC' ELSE {clean_expr} END
                    ORDER BY is_manual_override DESC, id DESC
                ) AS rn
            FROM daily_prices
            WHERE symbol IN ({ph})
        ) ranked
        WHERE rn = 1
        ON DUPLICATE KEY UPDATE
            open_price = COALESCE(VALUES(open_price), {shadow_table}.open_price),
            high_price = COALESCE(VALUES(high_price), {shadow_table}.high_price),
            low_price = COALESCE(VALUES(low_price), {shadow_table}.low_price),
            close_price = COALESCE(VALUES(close_price), {shadow_table}.close_price),
            sett_price = COALESCE(VALUES(sett_price), {shadow_table}.sett_price),
            volume = COALESCE(VALUES(volume), {shadow_table}.volume),
            dataset_version = VALUES(dataset_version),
            available_at = VALUES(available_at),
            ingested_at = VALUES(ingested_at),
            is_manual_override = GREATEST({shadow_table}.is_manual_override, VALUES(is_manual_override))
    """
    res = conn.execute(text(sql), params)
    return int(res.rowcount or 0)


def populate_shadow_table_chunked(
    engine: Any, shadow_table: str = SHADOW_TABLE, chunk_size: int = 40
) -> int:
    """Copy deduplicated, field-normalized rows into shadow_table in symbol chunks."""
    with engine.connect() as conn:
        syms = [
            str(r[0]) for r in conn.execute(
                text("SELECT DISTINCT symbol FROM daily_prices WHERE symbol IS NOT NULL ORDER BY symbol")
            ).fetchall()
        ]
    total_chunks = (len(syms) + chunk_size - 1) // chunk_size
    written = 0
    for idx in range(0, len(syms), chunk_size):
        chunk = syms[idx:idx + chunk_size]
        with engine.begin() as conn:
            written += _insert_symbol_chunk(conn, chunk, shadow_table)
        chunk_no = idx // chunk_size + 1
        if chunk_no % 5 == 0 or chunk_no == total_chunks:
            logger.info("Compaction chunk %d/%d complete (%d/%d symbols)", chunk_no, total_chunks, min(idx + chunk_size, len(syms)), len(syms))
    return written


def verify_shadow_parity(conn: Any, before_audit: dict[str, Any], shadow_table: str = SHADOW_TABLE) -> dict[str, Any]:
    """Assert strict symbol & price parity before swapping tables."""
    after = audit_table_metrics(conn, shadow_table)
    if after["distinct_symbols"] != before_audit["distinct_symbols"]:
        raise AssertionError(f"Symbol count mismatch: {after['distinct_symbols']} != {before_audit['distinct_symbols']}")
    if after["malformed_fields"] != 0:
        raise AssertionError(f"Malformed fields remain: {after['malformed_fields']}")
    if after["exact_rows"] < 1_100_000 or after["exact_rows"] > before_audit["exact_rows"]:
        raise AssertionError(f"Unexpected compacted row count: {after['exact_rows']}")
    for sym, (n_dates, max_dt, latest_px) in before_audit["benchmarks"].items():
        if sym not in after["benchmarks"]:
            raise AssertionError(f"Benchmark symbol missing after compaction: {sym}")
        a_dates, a_max_dt, a_px = after["benchmarks"][sym]
        if a_dates != n_dates or a_max_dt != max_dt:
            raise AssertionError(f"Date parity mismatch for {sym}: {(a_dates, a_max_dt)} != {(n_dates, max_dt)}")
        if latest_px is not None and (a_px is None or abs(a_px - latest_px) > 1e-6):
            raise AssertionError(f"Close parity mismatch for {sym}: {a_px} != {latest_px}")
    return after


def atomic_swap_and_cleanup(engine: Any, before_audit: dict[str, Any], *, keep_backup: bool = False) -> dict[str, Any]:
    """Atomically swap compacted shadow table into daily_prices and re-verify."""
    with engine.begin() as conn:
        conn.execute(text(f"RENAME TABLE daily_prices TO {BACKUP_TABLE}, {SHADOW_TABLE} TO daily_prices"))
        conn.execute(text("ANALYZE TABLE daily_prices"))
    with engine.connect() as conn:
        post_audit = verify_shadow_parity(conn, before_audit, "daily_prices")
    if not keep_backup:
        with engine.begin() as conn:
            conn.execute(text(f"DROP TABLE IF EXISTS {BACKUP_TABLE}"))
    return post_audit


def run_compaction(engine: Any, *, execute: bool = False, keep_backup: bool = False) -> dict[str, Any]:
    """Run dry-run audit or full atomic shadow-table compaction on pikachu_v2.daily_prices."""
    with engine.connect() as conn:
        before = audit_table_metrics(conn, "daily_prices")
    print(f"[BEFORE] rows={before['exact_rows']:,} symbols={before['distinct_symbols']} malformed={before['malformed_fields']} data={before.get('data_mb')}MB idx={before.get('idx_mb')}MB total={before.get('total_mb')}MB")
    if not execute:
        print("[DRY-RUN] No tables modified. Pass --execute to compact daily_prices.")
        return {"before": before, "executed": False}
    with engine.begin() as conn:
        create_shadow_table(conn, SHADOW_TABLE)
    populate_shadow_table_chunked(engine, SHADOW_TABLE, chunk_size=40)
    with engine.connect() as conn:
        shadow_audit = verify_shadow_parity(conn, before, SHADOW_TABLE)
    print(f"[SHADOW VERIFIED] rows={shadow_audit['exact_rows']:,} symbols={shadow_audit['distinct_symbols']} malformed={shadow_audit['malformed_fields']}")
    after = atomic_swap_and_cleanup(engine, before, keep_backup=keep_backup)
    print(f"[AFTER SWAP] rows={after['exact_rows']:,} data={after.get('data_mb')}MB idx={after.get('idx_mb')}MB total={after.get('total_mb')}MB keep_backup={keep_backup}")
    return {"before": before, "after": after, "executed": True}


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Compact pikachu_v2.daily_prices atomically via shadow table.")
    parser.add_argument("--dry-run", action="store_true", help="Audit only without modifying tables (default).")
    parser.add_argument("--execute", action="store_true", help="Perform live compaction (default is dry-run audit).")
    parser.add_argument("--keep-backup", action="store_true", help=f"Retain {BACKUP_TABLE} after verified swap.")
    args = parser.parse_args()
    from src.data import dao

    engine = dao._get_components().query._canonical_store.engine
    do_execute = bool(args.execute) and not bool(args.dry_run)
    run_compaction(engine, execute=do_execute, keep_backup=bool(args.keep_backup))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
