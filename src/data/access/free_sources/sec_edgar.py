"""SEC EDGAR public filings and XBRL companyfacts governed DAO adapter (`free.sec_edgar`)."""

from __future__ import annotations

from datetime import date, datetime, timezone
import logging
import os
from pathlib import Path
import time
from typing import Any, Callable, Mapping, Sequence
import uuid
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy.engine import Engine

from ..types import DataStatus, RefreshJobResult
from ._base import (
    ensure_tables,
    http_get_with_retry,
    publish_notification,
    record_dataset_version,
    safe_float,
    safe_int,
    upsert_rows,
    write_raw_parquet,
)

logger = logging.getLogger(__name__)

SEC_COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS_URL_TMPL = "https://data.sec.gov/submissions/CIK{cik}.json"
SEC_COMPANYFACTS_URL_TMPL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

SEC_DEFAULT_TICKERS: tuple[str, ...] = (
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "BRK-B",
    "JPM", "V", "MA", "UNH", "JNJ", "XOM", "AVGO", "LLY", "HD", "PG",
    "COST", "BAC", "GS", "WMT", "NFLX", "AMD", "ORCL",
)

SEC_TARGET_FORMS: frozenset[str] = frozenset({"10-K", "10-Q", "8-K", "13F-HR", "20-F", "DEF 14A"})
SEC_FACT_FORMS: frozenset[str] = frozenset({"10-K", "10-Q", "20-F"})

# Canonical concept -> ordered list of (taxonomy, tag) fallbacks
SEC_XBRL_CONCEPTS: dict[str, tuple[tuple[str, str], ...]] = {
    "Revenues": (
        ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"),
        ("us-gaap", "Revenues"),
        ("us-gaap", "SalesRevenueNet"),
        ("us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax"),
        ("us-gaap", "InterestAndDividendIncomeOperating"),
    ),
    "NetIncomeLoss": (
        ("us-gaap", "NetIncomeLoss"),
        ("us-gaap", "ProfitLoss"),
    ),
    "OperatingIncomeLoss": (
        ("us-gaap", "OperatingIncomeLoss"),
    ),
    "Assets": (
        ("us-gaap", "Assets"),
    ),
    "Liabilities": (
        ("us-gaap", "Liabilities"),
    ),
    "CashAndCashEquivalentsAtCarryingValue": (
        ("us-gaap", "CashAndCashEquivalentsAtCarryingValue"),
        ("us-gaap", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"),
    ),
    "CommonStockSharesOutstanding": (
        ("us-gaap", "CommonStockSharesOutstanding"),
        ("dei", "EntityCommonStockSharesOutstanding"),
    ),
    "EarningsPerShareDiluted": (
        ("us-gaap", "EarningsPerShareDiluted"),
    ),
}

_MARIADB_DDL = {
    "sec_edgar_filings": """
        CREATE TABLE IF NOT EXISTS sec_edgar_filings (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            cik VARCHAR(10) NOT NULL,
            ticker VARCHAR(16) NOT NULL,
            company_name VARCHAR(255) DEFAULT NULL,
            accession_number VARCHAR(32) NOT NULL,
            form_type VARCHAR(24) NOT NULL,
            filing_date DATE NOT NULL,
            report_date DATE DEFAULT NULL,
            primary_document VARCHAR(255) DEFAULT NULL,
            filing_url VARCHAR(512) DEFAULT NULL,
            source VARCHAR(24) NOT NULL DEFAULT 'sec_edgar',
            dataset_version VARCHAR(64) DEFAULT NULL,
            ingested_at DATETIME NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_sec_filing (cik, accession_number),
            KEY idx_sec_ticker_form_date (ticker, form_type, filing_date),
            KEY idx_sec_filing_date (filing_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    "sec_edgar_facts": """
        CREATE TABLE IF NOT EXISTS sec_edgar_facts (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            cik VARCHAR(10) NOT NULL,
            ticker VARCHAR(16) NOT NULL,
            concept VARCHAR(64) NOT NULL,
            taxonomy VARCHAR(32) NOT NULL,
            tag VARCHAR(128) NOT NULL,
            unit VARCHAR(32) NOT NULL,
            period_end DATE NOT NULL,
            period_start DATE DEFAULT NULL,
            fiscal_year INT DEFAULT NULL,
            fiscal_period VARCHAR(8) NOT NULL DEFAULT 'NA',
            form_type VARCHAR(16) NOT NULL,
            filed_date DATE DEFAULT NULL,
            accession_number VARCHAR(32) DEFAULT NULL,
            value DECIMAL(24,6) NOT NULL,
            source VARCHAR(24) NOT NULL DEFAULT 'sec_edgar',
            dataset_version VARCHAR(64) DEFAULT NULL,
            ingested_at DATETIME NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_sec_fact (cik, concept, unit, period_end, form_type, fiscal_period),
            KEY idx_sec_fact_ticker_concept (ticker, concept, period_end)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
}

_SQLITE_DDL = {
    "sec_edgar_filings": """
        CREATE TABLE IF NOT EXISTS sec_edgar_filings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cik TEXT NOT NULL,
            ticker TEXT NOT NULL,
            company_name TEXT,
            accession_number TEXT NOT NULL,
            form_type TEXT NOT NULL,
            filing_date DATE NOT NULL,
            report_date DATE,
            primary_document TEXT,
            filing_url TEXT,
            source TEXT NOT NULL DEFAULT 'sec_edgar',
            dataset_version TEXT,
            ingested_at TIMESTAMP NOT NULL,
            UNIQUE (cik, accession_number)
        )
    """,
    "sec_edgar_facts": """
        CREATE TABLE IF NOT EXISTS sec_edgar_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cik TEXT NOT NULL,
            ticker TEXT NOT NULL,
            concept TEXT NOT NULL,
            taxonomy TEXT NOT NULL,
            tag TEXT NOT NULL,
            unit TEXT NOT NULL,
            period_end DATE NOT NULL,
            period_start DATE,
            fiscal_year INTEGER,
            fiscal_period TEXT NOT NULL DEFAULT 'NA',
            form_type TEXT NOT NULL,
            filed_date DATE,
            accession_number TEXT,
            value REAL NOT NULL,
            source TEXT NOT NULL DEFAULT 'sec_edgar',
            dataset_version TEXT,
            ingested_at TIMESTAMP NOT NULL,
            UNIQUE (cik, concept, unit, period_end, form_type, fiscal_period)
        )
    """,
}


def ensure_sec_edgar_tables(engine: Engine) -> None:
    ensure_tables(engine, _MARIADB_DDL, _SQLITE_DDL)


def sec_user_agent() -> str:
    return (
        os.getenv("SEC_USER_AGENT")
        or os.getenv("EDGAR_USER_AGENT")
        or "PikachuQuantResearch pikachu-research@local.invalid"
    ).strip()


def _sec_headers() -> dict[str, str]:
    return {
        "User-Agent": sec_user_agent(),
        "Accept": "application/json",
        "Accept-Encoding": "gzip, deflate",
    }


def _parse_iso_date(raw: object) -> date | None:
    if not raw:
        return None
    s = str(raw).strip()[:10]
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def fetch_sec_company_tickers() -> dict[str, tuple[str, str]]:
    """Fetch SEC ``company_tickers.json`` -> ``{TICKER: (cik_10digit, title)}``."""
    resp = http_get_with_retry(SEC_COMPANY_TICKERS_URL, headers=_sec_headers(), timeout=20.0)
    payload = resp.json()
    out: dict[str, tuple[str, str]] = {}
    entries = payload.values() if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
    for item in entries:
        if not isinstance(item, Mapping):
            continue
        tkr = str(item.get("ticker") or "").strip().upper()
        cik_raw = item.get("cik_str")
        title = str(item.get("title") or "").strip()
        if tkr and cik_raw is not None:
            cik10 = f"{int(cik_raw):010d}"
            out[tkr] = (cik10, title)
    return out


def fetch_sec_submissions(cik10: str) -> Mapping[str, Any]:
    resp = http_get_with_retry(
        SEC_SUBMISSIONS_URL_TMPL.format(cik=cik10),
        headers=_sec_headers(),
        timeout=25.0,
    )
    return resp.json()


def fetch_sec_companyfacts(cik10: str) -> Mapping[str, Any]:
    resp = http_get_with_retry(
        SEC_COMPANYFACTS_URL_TMPL.format(cik=cik10),
        headers=_sec_headers(),
        timeout=30.0,
    )
    return resp.json()


def parse_submissions_payload(
    *,
    cik10: str,
    ticker: str,
    company_name: str,
    payload: Mapping[str, Any],
    start_date: date,
    max_filings_per_ticker: int = 40,
) -> list[dict[str, object]]:
    """Extract normalized filing rows from SEC submissions JSON."""
    recent = ((payload.get("filings") or {}).get("recent")) or {}
    if not isinstance(recent, Mapping):
        return []
    forms = recent.get("form") or []
    acc_nums = recent.get("accessionNumber") or []
    filing_dates = recent.get("filingDate") or []
    report_dates = recent.get("reportDate") or []
    primary_docs = recent.get("primaryDocument") or []
    resolved_name = str(payload.get("name") or company_name or "").strip()[:255] or None
    cik_int = int(cik10)

    n = min(len(forms), len(acc_nums), len(filing_dates))
    out: list[dict[str, object]] = []
    for i in range(n):
        form = str(forms[i] or "").strip()
        if form not in SEC_TARGET_FORMS:
            continue
        f_dt = _parse_iso_date(filing_dates[i])
        if f_dt is None or f_dt < start_date:
            continue
        acc = str(acc_nums[i] or "").strip()
        if not acc:
            continue
        r_dt = _parse_iso_date(report_dates[i]) if i < len(report_dates) else None
        p_doc = str(primary_docs[i] or "").strip()[:255] if i < len(primary_docs) else ""
        acc_nodash = acc.replace("-", "")
        url = (
            f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/{p_doc}"
            if p_doc
            else f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/"
        )
        out.append(
            {
                "cik": cik10,
                "ticker": ticker,
                "company_name": resolved_name,
                "accession_number": acc,
                "form_type": form,
                "filing_date": f_dt,
                "report_date": r_dt,
                "primary_document": p_doc or None,
                "filing_url": url[:512],
                "source": "sec_edgar",
            }
        )
        if len(out) >= max_filings_per_ticker:
            break
    return out


def parse_companyfacts_payload(
    *,
    cik10: str,
    ticker: str,
    payload: Mapping[str, Any],
    start_date: date,
) -> list[dict[str, object]]:
    """Extract standardized XBRL financial facts from SEC companyfacts JSON."""
    facts_root = payload.get("facts") or {}
    if not isinstance(facts_root, Mapping):
        return []

    # Key: (cik, concept, unit, period_end, form_type, fiscal_period) -> (filed_date, row)
    best: dict[tuple[str, str, str, date, str, str], tuple[date, dict[str, object]]] = {}

    for concept, candidates in SEC_XBRL_CONCEPTS.items():
        for taxonomy, tag in candidates:
            tax_block = facts_root.get(taxonomy)
            if not isinstance(tax_block, Mapping):
                continue
            tag_block = tax_block.get(tag)
            if not isinstance(tag_block, Mapping):
                continue
            units_map = tag_block.get("units") or {}
            if not isinstance(units_map, Mapping):
                continue
            found_any_for_tag = False
            for unit_name, obs_list in units_map.items():
                if not isinstance(obs_list, list):
                    continue
                unit_clean = str(unit_name).strip()[:32]
                for obs in obs_list:
                    if not isinstance(obs, Mapping):
                        continue
                    form = str(obs.get("form") or "").strip()
                    if form not in SEC_FACT_FORMS:
                        continue
                    p_end = _parse_iso_date(obs.get("end"))
                    if p_end is None or p_end < start_date:
                        continue
                    val = safe_float(obs.get("val"))
                    if val is None:
                        continue
                    p_start = _parse_iso_date(obs.get("start"))
                    filed = _parse_iso_date(obs.get("filed"))
                    filed_sort = filed or date.min
                    fy = safe_int(obs.get("fy"))
                    fp = str(obs.get("fp") or "NA").strip()[:8] or "NA"
                    acc = str(obs.get("accn") or "").strip()[:32] or None

                    key = (cik10, concept, unit_clean, p_end, form, fp)
                    existing = best.get(key)
                    if existing is None or filed_sort >= existing[0]:
                        best[key] = (
                            filed_sort,
                            {
                                "cik": cik10,
                                "ticker": ticker,
                                "concept": concept,
                                "taxonomy": taxonomy,
                                "tag": tag,
                                "unit": unit_clean,
                                "period_end": p_end,
                                "period_start": p_start,
                                "fiscal_year": fy,
                                "fiscal_period": fp,
                                "form_type": form,
                                "filed_date": filed,
                                "accession_number": acc,
                                "value": round(val, 6),
                                "source": "sec_edgar",
                            },
                        )
                        found_any_for_tag = True
            # Stop falling back to secondary tags once primary tag yielded data for this concept
            if found_any_for_tag:
                break

    return [best[k][1] for k in sorted(best)]


TickersFetcher = Callable[[], dict[str, tuple[str, str]]]
SubmissionsFetcher = Callable[[str], Mapping[str, Any]]
FactsFetcher = Callable[[str], Mapping[str, Any]]


def refresh_sec_edgar(
    engine: Engine,
    *,
    start: date | None = None,
    symbols: Sequence[str] | None = None,
    raw_root: Path | str | None = None,
    include_facts: bool = True,
    max_filings_per_ticker: int = 40,
    throttle_seconds: float = 0.14,
    tickers_fetcher: TickersFetcher | None = None,
    submissions_fetcher: SubmissionsFetcher | None = None,
    facts_fetcher: FactsFetcher | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> RefreshJobResult:
    """Ingest SEC EDGAR filings + standardized XBRL companyfacts into MariaDB/SQLite."""
    dataset_id = "free.sec_edgar"
    started_at = datetime.now(timezone.utc)
    job_id = uuid.uuid4().hex
    start_dt = start or date(2018, 1, 1)

    target_tickers = (
        tuple(str(s).strip().upper() for s in symbols if str(s).strip())
        if symbols
        else SEC_DEFAULT_TICKERS
    )
    ensure_sec_edgar_tables(engine)

    t_fetch = tickers_fetcher or fetch_sec_company_tickers
    sub_fetch = submissions_fetcher or fetch_sec_submissions
    fact_fetch = facts_fetcher or fetch_sec_companyfacts

    try:
        ticker_map = t_fetch()
    except Exception as exc:
        return RefreshJobResult(
            job_id=job_id,
            dataset_id=dataset_id,
            status="UNAVAILABLE",
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            records_updated=0,
            message=f"SEC EDGAR company_tickers lookup failed: {exc}",
        )

    ingested_at = datetime.now(timezone.utc)
    version_id = f"sec_edgar_{ingested_at.strftime('%Y%m%dT%H%M%SZ')}_{job_id[:8]}"
    ingested_naive = ingested_at.replace(tzinfo=None)

    filings_dedup: dict[tuple[str, str], dict[str, object]] = {}
    facts_dedup: dict[tuple[str, str, str, date, str, str], dict[str, object]] = {}
    errors: list[str] = []
    ok_tickers: set[str] = set()
    max_dt: date | None = None
    max_filing_dt: date | None = None

    for idx, tkr in enumerate(target_tickers):
        match = ticker_map.get(tkr) or ticker_map.get(tkr.replace(".", "-")) or ticker_map.get(tkr.replace("-", "."))
        if match is None:
            errors.append(f"{tkr}: CIK not found")
            continue
        cik10, company_name = match
        if idx > 0 and throttle_seconds > 0 and submissions_fetcher is None:
            sleep_fn(throttle_seconds)
        try:
            sub_payload = sub_fetch(cik10)
            f_rows = parse_submissions_payload(
                cik10=cik10,
                ticker=tkr,
                company_name=company_name,
                payload=sub_payload,
                start_date=start_dt,
                max_filings_per_ticker=max_filings_per_ticker,
            )
            for row in f_rows:
                row["dataset_version"] = version_id
                row["ingested_at"] = ingested_naive
                filings_dedup[(cik10, str(row["accession_number"]))] = row
                f_dt = row["filing_date"]
                if isinstance(f_dt, date):
                    if max_dt is None or f_dt > max_dt:
                        max_dt = f_dt
                    if max_filing_dt is None or f_dt > max_filing_dt:
                        max_filing_dt = f_dt
            if f_rows:
                ok_tickers.add(tkr)
        except Exception as exc:
            errors.append(f"{tkr} submissions: {exc}")

        if include_facts:
            if throttle_seconds > 0 and facts_fetcher is None:
                sleep_fn(throttle_seconds)
            try:
                fact_payload = fact_fetch(cik10)
                x_rows = parse_companyfacts_payload(
                    cik10=cik10,
                    ticker=tkr,
                    payload=fact_payload,
                    start_date=start_dt,
                )
                for row in x_rows:
                    row["dataset_version"] = version_id
                    row["ingested_at"] = ingested_naive
                    key = (
                        cik10,
                        str(row["concept"]),
                        str(row["unit"]),
                        row["period_end"],  # type: ignore[arg-type]
                        str(row["form_type"]),
                        str(row["fiscal_period"]),
                    )
                    facts_dedup[key] = row
                    p_end = row["period_end"]
                    if isinstance(p_end, date) and (max_dt is None or p_end > max_dt):
                        max_dt = p_end
                    x_filed = row.get("filed_date")
                    if isinstance(x_filed, date) and (max_filing_dt is None or x_filed > max_filing_dt):
                        max_filing_dt = x_filed
                if x_rows:
                    ok_tickers.add(tkr)
            except Exception as exc:
                errors.append(f"{tkr} companyfacts: {exc}")

    filings_rows = [filings_dedup[k] for k in sorted(filings_dedup)]
    facts_rows = [facts_dedup[k] for k in sorted(facts_dedup)]
    if not filings_rows and not facts_rows:
        return RefreshJobResult(
            job_id=job_id,
            dataset_id=dataset_id,
            status="UNAVAILABLE",
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            records_updated=0,
            message=f"No SEC EDGAR rows ingested ({'; '.join(errors[:3])}).",
        )

    raw_uri = ""
    content_hash = ""
    if filings_rows:
        raw_uri, content_hash = write_raw_parquet(
            pd.DataFrame(filings_rows),
            raw_root=raw_root,
            source_name="sec_edgar",
            dataset_id=f"{dataset_id}.filings",
            version_id=version_id,
            as_of_utc=ingested_at,
        )
    if facts_rows:
        facts_uri, facts_hash = write_raw_parquet(
            pd.DataFrame(facts_rows),
            raw_root=raw_root,
            source_name="sec_edgar",
            dataset_id=f"{dataset_id}.facts",
            version_id=version_id,
            as_of_utc=ingested_at,
        )
        if not raw_uri:
            raw_uri, content_hash = facts_uri, facts_hash

    coverage = len(ok_tickers) / max(1, len(target_tickers))
    quality = DataStatus.VALID if not errors else DataStatus.DEGRADED
    dialect = getattr(getattr(engine, "dialect", None), "name", "")

    filing_cols = (
        "cik", "ticker", "company_name", "accession_number", "form_type",
        "filing_date", "report_date", "primary_document", "filing_url",
        "source", "dataset_version", "ingested_at",
    )
    fact_cols = (
        "cik", "ticker", "concept", "taxonomy", "tag", "unit",
        "period_end", "period_start", "fiscal_year", "fiscal_period",
        "form_type", "filed_date", "accession_number", "value",
        "source", "dataset_version", "ingested_at",
    )

    if max_filing_dt is not None:
        ny_close_utc = datetime(
            max_filing_dt.year,
            max_filing_dt.month,
            max_filing_dt.day,
            17,
            0,
            tzinfo=ZoneInfo("America/New_York"),
        ).astimezone(timezone.utc)
        avail_dt = min(ny_close_utc, ingested_at)
    else:
        avail_dt = ingested_at
    with engine.begin() as conn:
        record_dataset_version(
            conn,
            version_id=version_id,
            dataset_id=dataset_id,
            source="sec_edgar",
            available_at=avail_dt,
            ingested_at=ingested_at,
            quality_status=quality,
            coverage=coverage,
            raw_uri=raw_uri,
            content_hash=content_hash,
        )
        w_filings = upsert_rows(
            conn,
            dialect=dialect,
            table="sec_edgar_filings",
            columns=filing_cols,
            key_columns=("cik", "accession_number"),
            rows=filings_rows,
        )
        w_facts = upsert_rows(
            conn,
            dialect=dialect,
            table="sec_edgar_facts",
            columns=fact_cols,
            key_columns=("cik", "concept", "unit", "period_end", "form_type", "fiscal_period"),
            rows=facts_rows,
        )

    publish_notification(dataset_id)
    total = w_filings + w_facts
    msg = (
        f"Upserted {w_filings:,} SEC filings and {w_facts:,} XBRL facts across "
        f"{len(ok_tickers)}/{len(target_tickers)} tickers (latest={max_dt}, version={version_id})."
    )
    if errors:
        msg += f" Warnings: {'; '.join(errors[:2])}."
    return RefreshJobResult(
        job_id=job_id,
        dataset_id=dataset_id,
        status="SUCCESS" if quality is DataStatus.VALID else "DEGRADED",
        started_at=started_at,
        completed_at=datetime.now(timezone.utc),
        records_updated=total,
        message=msg,
    )


__all__ = [
    "SEC_DEFAULT_TICKERS",
    "SEC_TARGET_FORMS",
    "SEC_XBRL_CONCEPTS",
    "ensure_sec_edgar_tables",
    "fetch_sec_company_tickers",
    "fetch_sec_companyfacts",
    "fetch_sec_submissions",
    "parse_companyfacts_payload",
    "parse_submissions_payload",
    "refresh_sec_edgar",
    "sec_user_agent",
]
