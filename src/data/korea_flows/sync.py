# -*- coding: utf-8 -*-
"""Institutional Korea Flows Synchronization Engine.

Enforces Strict Zero-Mock Policy for KRX foreign investor cash & futures flow,
KOFIA retail margin balances, and SEIBRO overseas securities settlement.
Synthetic trigonometric/random flow fabrication is prohibited; unavailable
upstream exchange feeds fail closed with DataStatus.UNAVAILABLE.
"""
from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

import duckdb
from sqlalchemy import text

from src.core.config import DB_DIR
from src.data import dao
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

DEFAULT_KOREA_FLOWS_DUCKDB = DB_DIR / "korea_flows.duckdb"
SEIBRO_ACCOUNTING_TOLERANCE = 0.05

_SEIBRO_SYNTHETIC_WHERE = (
    "buy_amount IS NOT NULL "
    "AND sell_amount IS NOT NULL "
    "AND outbound_net_flow IS NOT NULL "
    f"AND ABS((buy_amount - sell_amount) - outbound_net_flow) > {SEIBRO_ACCOUNTING_TOLERANCE}"
)


def _format_iso_date(val: Any) -> str:
    if val is None:
        return ""
    if hasattr(val, "strftime"):
        return val.strftime("%Y-%m-%d")
    return str(val)[:10]


def _build_mariadb_synthetic_where(dialect_name: str = "mariadb") -> str:
    """Return dialect-appropriate WHERE predicate matching synthetic/zero-weekend Korea flow rows."""
    if str(dialect_name).lower().startswith("sqlite"):
        weekend_clause = "CAST(strftime('%w', trade_date) AS INTEGER) IN (0, 6)"
    else:
        weekend_clause = "DAYOFWEEK(trade_date) IN (1, 7)"
    return (
        "symbol = 'equity.korea.flows' "
        "AND ("
        "CAST(dataset_version AS CHAR) = '1' "
        "OR ("
        "dataset_version IS NULL "
        "AND open_price = 0 "
        "AND high_price = 0 "
        "AND low_price = 0 "
        "AND close_price = 0 "
        "AND COALESCE(volume, 0) = 0 "
        f"AND {weekend_clause}"
        ")"
        ")"
    )


def _audit_and_purge_duckdb(
    target_path: Path,
    *,
    confirm: bool,
) -> Dict[str, Any]:
    """Audit (and when confirm=True, purge) accounting-violating rows in seibro_outbound_flows."""
    result: Dict[str, Any] = {
        "path": str(target_path),
        "table": "seibro_outbound_flows",
        "status": "OK",
        "candidate_rows": 0,
        "deleted_rows": 0,
        "matched_dates": [],
    }
    if not target_path.exists():
        result["status"] = "MISSING_DB"
        return result

    with duckdb.connect(str(target_path), read_only=True) as dcon:
        tables = {row[0] for row in dcon.execute("SHOW TABLES").fetchall()}
        if "seibro_outbound_flows" not in tables:
            result["status"] = "MISSING_TABLE"
            return result
        matched = dcon.execute(
            f"SELECT date FROM seibro_outbound_flows WHERE {_SEIBRO_SYNTHETIC_WHERE} ORDER BY date"
        ).fetchall()

    matched_dates: List[str] = [_format_iso_date(row[0]) for row in matched]
    result["candidate_rows"] = len(matched_dates)
    result["matched_dates"] = matched_dates

    if not confirm or not matched_dates:
        return result

    # Open canonical DuckDB in strict write mode (never fall back to an ephemeral copy).
    with duckdb.connect(str(target_path), read_only=False) as dcon:
        before_cnt = int(
            dcon.execute("SELECT COUNT(*) FROM seibro_outbound_flows").fetchone()[0]
        )
        dcon.execute(f"DELETE FROM seibro_outbound_flows WHERE {_SEIBRO_SYNTHETIC_WHERE}")
        after_cnt = int(
            dcon.execute("SELECT COUNT(*) FROM seibro_outbound_flows").fetchone()[0]
        )
    result["deleted_rows"] = max(0, before_cnt - after_cnt)
    return result


def _resolve_target_date(end_date: Optional[str | date]) -> str:
    """Normalize optional end_date parameter to ISO YYYY-MM-DD string."""
    if end_date is None:
        return date.today().strftime("%Y-%m-%d")
    return end_date.strftime("%Y-%m-%d") if hasattr(end_date, "strftime") else str(end_date)


def sync_korea_flows(
    end_date: Optional[str | date] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """Fail-closed Korea flow synchronization boundary.

    Live KRX / KOFIA / SEIBRO institutional flow ingestion requires an accredited
    exchange feed adapter. Previously this module fabricated flows via synthetic
    trigonometric/random formulas and wrote them to MariaDB and DuckDB; under
    Phase 0 Truth-in-Data remediation, synthetic generation is disabled and this
    entrypoint fails closed with DataStatus.UNAVAILABLE.
    """
    del force
    target_date = _resolve_target_date(end_date)
    reason = (
        f"{DataStatus.UNAVAILABLE.value}: Accredited KRX/KOFIA/SEIBRO exchange flow "
        "feed is not configured; synthetic flow fabrication is disabled under Strict Zero-Mock Policy."
    )
    logger.warning("sync_korea_flows(%s): %s", target_date, reason)
    return {
        "status": DataStatus.UNAVAILABLE.value,
        "synced_dates": [],
        "latest_date": target_date,
        "message": reason,
    }


def purge_synthetic_korea_flows(
    confirm: bool = False,
    duckdb_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Audit (and optionally purge when confirm=True) legacy synthetic Korea flow rows.

    Defaults strictly to dry-run (read-only) mode so automated jobs never execute
    destructive DELETE statements against production MariaDB or DuckDB stores.

    Scope:
    - MariaDB ``daily_prices``: ``symbol = 'equity.korea.flows'`` where either
      ``CAST(dataset_version AS CHAR) = '1'`` or (``dataset_version IS NULL``
      with all-zero OHLCV on a weekend). Never touches ``KOSPI Index``,
      ``KOSPI2 Index``, or any non-zero real rows.
    - DuckDB ``seibro_outbound_flows``: rows violating the accounting identity
      ``ABS((buy_amount - sell_amount) - outbound_net_flow) > 0.05``. Strictly
      protects accounting-consistent ``seibro_outbound_flows`` rows,
      ``krx_investor_flows``, ``kofia_retail_flows``, and all other tables.
    """
    with dao.canonical_connection() as conn:
        dialect_name = getattr(getattr(conn, "dialect", None), "name", "mariadb")
        where_sql = _build_mariadb_synthetic_where(dialect_name)
        matched_rows = conn.execute(
            text(f"SELECT id, trade_date FROM daily_prices WHERE {where_sql} ORDER BY id")
        ).fetchall()

    mariadb_ids: List[int] = [int(r[0]) for r in matched_rows]
    mariadb_dates: List[str] = [_format_iso_date(r[1]) for r in matched_rows]
    mariadb_candidates = len(mariadb_ids)
    mariadb_info: Dict[str, Any] = {
        "table": "daily_prices",
        "candidate_rows": mariadb_candidates,
        "deleted_rows": 0,
        "matched_ids": mariadb_ids,
        "matched_dates": mariadb_dates,
    }

    target_duckdb = Path(duckdb_path) if duckdb_path is not None else DEFAULT_KOREA_FLOWS_DUCKDB
    duckdb_info = _audit_and_purge_duckdb(target_duckdb, confirm=False)

    candidate_rows = mariadb_candidates + int(duckdb_info["candidate_rows"])

    if not confirm:
        return {
            "status": "DRY_RUN",
            "confirm_required": True,
            "candidate_rows": candidate_rows,
            "deleted_rows": 0,
            "mariadb": mariadb_info,
            "duckdb": duckdb_info,
            "message": (
                f"Dry-run only: {candidate_rows} candidate synthetic rows found "
                f"(MariaDB daily_prices={mariadb_candidates}, "
                f"DuckDB seibro_outbound_flows={duckdb_info['candidate_rows']}). "
                "Re-run with confirm=True (--confirm) to execute deletion."
            ),
        }

    mariadb_deleted = 0
    if mariadb_candidates > 0:
        with dao.canonical_transaction() as conn:
            tx_dialect = getattr(getattr(conn, "dialect", None), "name", "mariadb")
            tx_where = _build_mariadb_synthetic_where(tx_dialect)
            res = conn.execute(text(f"DELETE FROM daily_prices WHERE {tx_where}"))
            mariadb_deleted = int(res.rowcount or 0)
    mariadb_info["deleted_rows"] = mariadb_deleted

    if int(duckdb_info["candidate_rows"]) > 0:
        duckdb_info = _audit_and_purge_duckdb(target_duckdb, confirm=True)

    deleted_rows = mariadb_deleted + int(duckdb_info["deleted_rows"])
    logger.warning(
        "Purged %d synthetic Korea flow rows (MariaDB=%d, DuckDB=%d, confirmed).",
        deleted_rows,
        mariadb_deleted,
        duckdb_info["deleted_rows"],
    )
    return {
        "status": "PURGED",
        "confirm_required": False,
        "candidate_rows": candidate_rows,
        "deleted_rows": deleted_rows,
        "mariadb": mariadb_info,
        "duckdb": duckdb_info,
        "message": (
            f"Purged {deleted_rows} synthetic Korea flow rows "
            f"(MariaDB daily_prices={mariadb_deleted}, "
            f"DuckDB seibro_outbound_flows={duckdb_info['deleted_rows']})."
        ),
    }
