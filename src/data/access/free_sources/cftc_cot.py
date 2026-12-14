"""CFTC Commitment of Traders (COT) Socrata Open Data governed DAO adapter (`free.cftc_cot`)."""

from __future__ import annotations

from datetime import date, datetime, timezone
import logging
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
import uuid

import pandas as pd
from sqlalchemy.engine import Engine

from ..types import DataStatus, RefreshJobResult
from ._base import (
    ensure_tables,
    http_get_with_retry,
    publish_notification,
    record_dataset_version,
    safe_int,
    upsert_rows,
    write_raw_parquet,
)

logger = logging.getLogger(__name__)

# Socrata Public Reporting datasets (Futures Only)
CFTC_ENDPOINTS: dict[str, str] = {
    "TFF": "https://publicreporting.cftc.gov/resource/gpe5-46if.json",
    "DISAGGREGATED": "https://publicreporting.cftc.gov/resource/72hh-3qpy.json",
    "LEGACY": "https://publicreporting.cftc.gov/resource/6dca-aqww.json",
}

# contract_code -> (short_label, asset_class, applicable_report_types)
CFTC_CONTRACT_CATALOG: dict[str, tuple[str, str, tuple[str, ...]]] = {
    # FX (TFF + LEGACY)
    "099741": ("EUR FX", "fx", ("TFF", "LEGACY")),
    "097741": ("JPY FX", "fx", ("TFF", "LEGACY")),
    "096742": ("GBP FX", "fx", ("TFF", "LEGACY")),
    "232741": ("AUD FX", "fx", ("TFF", "LEGACY")),
    "090741": ("CAD FX", "fx", ("TFF", "LEGACY")),
    "092741": ("CHF FX", "fx", ("TFF", "LEGACY")),
    "112741": ("NZD FX", "fx", ("TFF", "LEGACY")),
    "095741": ("MXN FX", "fx", ("TFF", "LEGACY")),
    "102741": ("BRL FX", "fx", ("TFF", "LEGACY")),
    # Equity Indices (TFF + LEGACY)
    "13874A": ("E-Mini S&P 500", "equity_index", ("TFF", "LEGACY")),
    "209742": ("E-Mini Nasdaq-100", "equity_index", ("TFF", "LEGACY")),
    "239742": ("E-Mini Russell 2000", "equity_index", ("TFF", "LEGACY")),
    # US Rates (TFF + LEGACY)
    "042601": ("2Y US Treasury Note", "rates", ("TFF", "LEGACY")),
    "044601": ("5Y US Treasury Note", "rates", ("TFF", "LEGACY")),
    "043602": ("10Y US Treasury Note", "rates", ("TFF", "LEGACY")),
    "020601": ("US Treasury Bond", "rates", ("TFF", "LEGACY")),
    "134741": ("3M SOFR", "rates", ("TFF", "LEGACY")),
    # Commodities (DISAGGREGATED + LEGACY)
    "067651": ("WTI Crude Oil", "commodity", ("DISAGGREGATED", "LEGACY")),
    "088691": ("Gold", "commodity", ("DISAGGREGATED", "LEGACY")),
    "084691": ("Silver", "commodity", ("DISAGGREGATED", "LEGACY")),
    "085692": ("Copper", "commodity", ("DISAGGREGATED", "LEGACY")),
    "023651": ("Natural Gas", "commodity", ("DISAGGREGATED", "LEGACY")),
}

_MARIADB_DDL = {
    "cftc_cot_reports": """
        CREATE TABLE IF NOT EXISTS cftc_cot_reports (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            report_type VARCHAR(16) NOT NULL,
            contract_code VARCHAR(16) NOT NULL,
            contract_name VARCHAR(255) DEFAULT NULL,
            asset_class VARCHAR(32) DEFAULT NULL,
            report_date DATE NOT NULL,
            open_interest BIGINT NOT NULL,
            noncomm_long BIGINT DEFAULT NULL,
            noncomm_short BIGINT DEFAULT NULL,
            noncomm_net BIGINT DEFAULT NULL,
            comm_long BIGINT DEFAULT NULL,
            comm_short BIGINT DEFAULT NULL,
            comm_net BIGINT DEFAULT NULL,
            asset_mgr_long BIGINT DEFAULT NULL,
            asset_mgr_short BIGINT DEFAULT NULL,
            asset_mgr_net BIGINT DEFAULT NULL,
            lev_money_long BIGINT DEFAULT NULL,
            lev_money_short BIGINT DEFAULT NULL,
            lev_money_net BIGINT DEFAULT NULL,
            dealer_long BIGINT DEFAULT NULL,
            dealer_short BIGINT DEFAULT NULL,
            dealer_net BIGINT DEFAULT NULL,
            managed_money_long BIGINT DEFAULT NULL,
            managed_money_short BIGINT DEFAULT NULL,
            managed_money_net BIGINT DEFAULT NULL,
            prod_merc_long BIGINT DEFAULT NULL,
            prod_merc_short BIGINT DEFAULT NULL,
            prod_merc_net BIGINT DEFAULT NULL,
            unit VARCHAR(24) NOT NULL DEFAULT 'contracts',
            source VARCHAR(24) NOT NULL DEFAULT 'cftc',
            dataset_version VARCHAR(64) DEFAULT NULL,
            ingested_at DATETIME NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_cftc_cot (report_type, contract_code, report_date),
            KEY idx_cftc_contract_date (contract_code, report_date),
            KEY idx_cftc_date (report_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
}

_SQLITE_DDL = {
    "cftc_cot_reports": """
        CREATE TABLE IF NOT EXISTS cftc_cot_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            report_type TEXT NOT NULL,
            contract_code TEXT NOT NULL,
            contract_name TEXT,
            asset_class TEXT,
            report_date DATE NOT NULL,
            open_interest INTEGER NOT NULL,
            noncomm_long INTEGER,
            noncomm_short INTEGER,
            noncomm_net INTEGER,
            comm_long INTEGER,
            comm_short INTEGER,
            comm_net INTEGER,
            asset_mgr_long INTEGER,
            asset_mgr_short INTEGER,
            asset_mgr_net INTEGER,
            lev_money_long INTEGER,
            lev_money_short INTEGER,
            lev_money_net INTEGER,
            dealer_long INTEGER,
            dealer_short INTEGER,
            dealer_net INTEGER,
            managed_money_long INTEGER,
            managed_money_short INTEGER,
            managed_money_net INTEGER,
            prod_merc_long INTEGER,
            prod_merc_short INTEGER,
            prod_merc_net INTEGER,
            unit TEXT NOT NULL DEFAULT 'contracts',
            source TEXT NOT NULL DEFAULT 'cftc',
            dataset_version TEXT,
            ingested_at TIMESTAMP NOT NULL,
            UNIQUE (report_type, contract_code, report_date)
        )
    """,
}


def ensure_cftc_cot_tables(engine: Engine) -> None:
    ensure_tables(engine, _MARIADB_DDL, _SQLITE_DDL)


def _net(long_v: int | None, short_v: int | None) -> int | None:
    if long_v is None or short_v is None:
        return None
    return long_v - short_v


def fetch_cftc_socrata(
    report_type: str,
    contract_codes: Sequence[str],
    start: date,
) -> list[dict[str, Any]]:
    """Query one CFTC Socrata COT dataset for a list of contract market codes."""
    ep = CFTC_ENDPOINTS[report_type]
    codes_sql = ", ".join(f"'{c.strip()}'" for c in contract_codes if c.strip())
    where_clause = (
        f"cftc_contract_market_code in ({codes_sql}) "
        f"AND report_date_as_yyyy_mm_dd >= '{start.isoformat()}T00:00:00.000'"
    )
    out: list[dict[str, Any]] = []
    offset = 0
    limit = 50000
    for _ in range(10):
        resp = http_get_with_retry(
            ep,
            params={
                "$where": where_clause,
                "$order": "report_date_as_yyyy_mm_dd ASC",
                "$limit": limit,
                "$offset": offset,
            },
            timeout=30.0,
        )
        chunk = resp.json()
        if not isinstance(chunk, list) or not chunk:
            break
        out.extend(chunk)
        if len(chunk) < limit:
            break
        offset += limit
    return out


_CFTC_UPSERT_COLS = (
    "report_type", "contract_code", "contract_name", "asset_class", "report_date",
    "open_interest", "noncomm_long", "noncomm_short", "noncomm_net",
    "comm_long", "comm_short", "comm_net",
    "asset_mgr_long", "asset_mgr_short", "asset_mgr_net",
    "lev_money_long", "lev_money_short", "lev_money_net",
    "dealer_long", "dealer_short", "dealer_net",
    "managed_money_long", "managed_money_short", "managed_money_net",
    "prod_merc_long", "prod_merc_short", "prod_merc_net",
    "unit", "source", "dataset_version", "ingested_at",
)


def _extract_cftc_position_fields(r: Mapping[str, Any]) -> dict[str, int | None]:
    pairs = {
        "noncomm": (safe_int(r.get("noncomm_positions_long_all")), safe_int(r.get("noncomm_positions_short_all"))),
        "comm": (safe_int(r.get("comm_positions_long_all")), safe_int(r.get("comm_positions_short_all"))),
        "asset_mgr": (safe_int(r.get("asset_mgr_positions_long")), safe_int(r.get("asset_mgr_positions_short"))),
        "lev_money": (safe_int(r.get("lev_money_positions_long")), safe_int(r.get("lev_money_positions_short"))),
        "dealer": (safe_int(r.get("dealer_positions_long_all")), safe_int(r.get("dealer_positions_short_all"))),
        "managed_money": (safe_int(r.get("m_money_positions_long_all")), safe_int(r.get("m_money_positions_short_all"))),
        "prod_merc": (safe_int(r.get("prod_merc_positions_long")), safe_int(r.get("prod_merc_positions_short"))),
    }
    fields: dict[str, int | None] = {}
    for prefix, (lv, sv) in pairs.items():
        fields[f"{prefix}_long"] = lv
        fields[f"{prefix}_short"] = sv
        fields[f"{prefix}_net"] = _net(lv, sv)
    return fields


def parse_cftc_rows(report_type: str, raw_rows: Sequence[Mapping[str, Any]]) -> list[dict[str, object]]:
    """Normalize Socrata JSON rows for TFF, DISAGGREGATED, or LEGACY COT reports."""
    out: list[dict[str, object]] = []
    rtype = report_type.upper()
    for r in raw_rows:
        if not isinstance(r, Mapping):
            continue
        code = str(r.get("cftc_contract_market_code") or "").strip()
        d_raw = str(r.get("report_date_as_yyyy_mm_dd") or "").strip()[:10]
        if not code or len(d_raw) != 10:
            continue
        try:
            r_dt = date.fromisoformat(d_raw)
        except ValueError:
            continue
        oi = safe_int(r.get("open_interest_all"))
        if oi is None:
            continue
        meta = CFTC_CONTRACT_CATALOG.get(code)
        c_name = str(
            r.get("market_and_exchange_names") or r.get("contract_market_name") or (meta[0] if meta else code)
        ).strip()[:255]
        asset_class = meta[1] if meta else str(r.get("commodity_group_name") or "other").strip().lower()[:32]
        out.append(
            {
                "report_type": rtype, "contract_code": code, "contract_name": c_name,
                "asset_class": asset_class, "report_date": r_dt, "open_interest": oi,
                **_extract_cftc_position_fields(r),
                "unit": "contracts", "source": "cftc",
            }
        )
    return out


CftcFetcher = Callable[[str, Sequence[str], date], list[dict[str, Any]]]


def _collect_cftc_rows(
    active_types: tuple[str, ...],
    target_codes: tuple[str, ...],
    *,
    symbols_explicit: bool,
    start_dt: date,
    fn: CftcFetcher,
    version_id: str,
    ingested_naive: datetime,
) -> tuple[list[dict[str, object]], list[str], date | None]:
    dedup: dict[tuple[str, str, date], dict[str, object]] = {}
    errors: list[str] = []
    max_dt: date | None = None
    for rtype in active_types:
        codes = list(target_codes) if symbols_explicit else [c for c in target_codes if rtype in CFTC_CONTRACT_CATALOG[c][2]]
        if not codes:
            continue
        try:
            for row in parse_cftc_rows(rtype, fn(rtype, codes, start_dt)):
                row["dataset_version"] = version_id
                row["ingested_at"] = ingested_naive
                r_dt = row["report_date"]
                assert isinstance(r_dt, date)
                dedup[(str(row["report_type"]), str(row["contract_code"]), r_dt)] = row
                if max_dt is None or r_dt > max_dt:
                    max_dt = r_dt
        except Exception as exc:
            errors.append(f"{rtype}: {exc}")
    return [dedup[k] for k in sorted(dedup)], errors, max_dt


def _persist_cftc_batch(
    engine: Engine,
    *,
    rows: list[dict[str, object]],
    version_id: str,
    ingested_at: datetime,
    quality: DataStatus,
    coverage: float,
    raw_uri: str,
    content_hash: str,
) -> int:
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    with engine.begin() as conn:
        record_dataset_version(
            conn,
            version_id=version_id,
            dataset_id="free.cftc_cot",
            source="cftc",
            available_at=ingested_at,
            ingested_at=ingested_at,
            quality_status=quality,
            coverage=coverage,
            raw_uri=raw_uri,
            content_hash=content_hash,
        )
        return upsert_rows(
            conn,
            dialect=dialect,
            table="cftc_cot_reports",
            columns=_CFTC_UPSERT_COLS,
            key_columns=("report_type", "contract_code", "report_date"),
            rows=rows,
        )


def _resolve_cftc_targets(
    symbols: Sequence[str] | None,
    report_types: Sequence[str] | None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    target_codes = (
        tuple(str(s).strip() for s in symbols if str(s).strip())
        if symbols else tuple(CFTC_CONTRACT_CATALOG.keys())
    )
    active_types = tuple(
        rt.upper() for rt in (report_types or ("TFF", "DISAGGREGATED", "LEGACY"))
        if rt.upper() in CFTC_ENDPOINTS
    )
    return target_codes, active_types


def refresh_cftc_cot(
    engine: Engine,
    *,
    start: date | None = None,
    symbols: Sequence[str] | None = None,
    report_types: Sequence[str] | None = None,
    raw_root: Path | str | None = None,
    fetcher: CftcFetcher | None = None,
) -> RefreshJobResult:
    """Ingest CFTC COT (TFF, Disaggregated, Legacy) weekly positioning into ``cftc_cot_reports``."""
    dataset_id, started_at, job_id = "free.cftc_cot", datetime.now(timezone.utc), uuid.uuid4().hex
    target_codes, active_types = _resolve_cftc_targets(symbols, report_types)
    ensure_cftc_cot_tables(engine)
    ingested_at = datetime.now(timezone.utc)
    version_id = f"cftc_cot_{ingested_at.strftime('%Y%m%dT%H%M%SZ')}_{job_id[:8]}"
    rows, errors, max_dt = _collect_cftc_rows(
        active_types, target_codes, symbols_explicit=bool(symbols),
        start_dt=start or date(2018, 1, 1), fn=fetcher or fetch_cftc_socrata,
        version_id=version_id, ingested_naive=ingested_at.replace(tzinfo=None),
    )
    if not rows:
        return RefreshJobResult(
            job_id=job_id, dataset_id=dataset_id, status="UNAVAILABLE",
            started_at=started_at, completed_at=datetime.now(timezone.utc), records_updated=0,
            message=f"No CFTC COT rows ingested ({'; '.join(errors[:3])}).",
        )
    raw_uri, content_hash = write_raw_parquet(
        pd.DataFrame(rows), raw_root=raw_root, source_name="cftc",
        dataset_id=dataset_id, version_id=version_id, as_of_utc=ingested_at,
    )
    ok_codes = {str(r["contract_code"]) for r in rows}
    quality = DataStatus.VALID if not errors else DataStatus.DEGRADED
    written = _persist_cftc_batch(
        engine, rows=rows, version_id=version_id, ingested_at=ingested_at,
        quality=quality, coverage=len(ok_codes) / max(1, len(target_codes)), raw_uri=raw_uri, content_hash=content_hash,
    )
    publish_notification(dataset_id)
    rtypes_ok = sorted({str(r["report_type"]) for r in rows})
    msg = (
        f"Upserted {written:,} CFTC COT rows across {len(ok_codes)}/{len(target_codes)} contracts "
        f"(types={','.join(rtypes_ok)}, latest={max_dt}, version={version_id})."
    )
    if errors:
        msg += f" Warnings: {'; '.join(errors[:2])}."
    return RefreshJobResult(
        job_id=job_id, dataset_id=dataset_id, status="SUCCESS" if quality is DataStatus.VALID else "DEGRADED",
        started_at=started_at, completed_at=datetime.now(timezone.utc), records_updated=written, message=msg,
    )


__all__ = [
    "CFTC_CONTRACT_CATALOG",
    "CFTC_ENDPOINTS",
    "ensure_cftc_cot_tables",
    "fetch_cftc_socrata",
    "parse_cftc_rows",
    "refresh_cftc_cot",
]
