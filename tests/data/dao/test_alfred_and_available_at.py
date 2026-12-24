"""Tests for ALFRED first-print vintage ingestion, available_at remediation, price revision audit, and DAO PIT facade."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import io
import logging
from pathlib import Path
import zipfile

import pandas as pd
import pytest
import requests
from sqlalchemy import create_engine, text

from src.data.access.china_macro_ingest import (
    refresh_china_fiscal,
    refresh_china_property,
    refresh_china_provincial_fiscal,
)
from src.data.access.datasets import DatasetService, SQLDatasetRepository
from src.data.access.facade import DAOComponents, UnifiedDAO
from src.data.access.free_sources.alfred import (
    ALFRED_REVISION_SERIES,
    parse_alfred_csv,
    parse_alfred_observations_json,
    refresh_alfred_vintages,
)
from src.data.access.free_sources.cftc_cot import refresh_cftc_cot
from src.data.access.free_sources.crypto import refresh_crypto
from src.data.access.free_sources.finra import refresh_finra
from src.data.access.free_sources.fred import ensure_fred_tables, refresh_fred
from src.data.access.free_sources.ken_french import refresh_ken_french
from src.data.access.free_sources.sec_edgar import refresh_sec_edgar
from src.data.access.free_sources.shiller import refresh_shiller
from src.data.access.free_sources.us_treasury import refresh_us_treasury
from src.data.access.pit_vintages import (
    PIT_GRADE_AUTHENTIC,
    PIT_GRADE_LAG_PROXY,
    compute_eop_lag_bdays,
    ensure_pit_vintages_table,
    query_pit_as_of,
    record_pit_vintages,
)
from src.data.access.requests import HistoryRequest
from src.data.access.storage.base import CanonicalBatch
from src.data.access.storage.mariadb import MariaDBMarketStore
from src.data.access.types import AccessPolicy, DataStatus


class _StubQuery:
    def history(self, request):  # pragma: no cover
        raise NotImplementedError


def _create_dataset_versions_table(engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS dataset_versions (
                    version_id TEXT PRIMARY KEY,
                    dataset_id TEXT NOT NULL,
                    contract_version INTEGER NOT NULL DEFAULT 1,
                    source TEXT NOT NULL,
                    provider_timestamp TIMESTAMP,
                    available_at TIMESTAMP,
                    ingested_at TIMESTAMP NOT NULL,
                    quality_status TEXT NOT NULL,
                    coverage REAL NOT NULL,
                    raw_uri TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    published INTEGER NOT NULL
                )
                """
            )
        )


def _fetch_latest_version_timestamps(engine, dataset_id: str) -> tuple[object, object]:
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT available_at, ingested_at FROM dataset_versions "
                "WHERE dataset_id = :ds ORDER BY ingested_at DESC, version_id DESC LIMIT 1"
            ),
            {"ds": dataset_id},
        ).fetchone()
    assert row is not None, f"No dataset_versions row recorded for {dataset_id}"
    return row[0], row[1]


# ---------------------------------------------------------------------------
# 1. ALFRED first-print vintage ingestion & parsing
# ---------------------------------------------------------------------------


def test_alfred_ingests_multiple_vintages_and_serves_first_print_pit():
    engine = create_engine("sqlite:///:memory:")
    ensure_pit_vintages_table(engine)
    assert "PAYEMS" in ALFRED_REVISION_SERIES
    assert set(ALFRED_REVISION_SERIES) == {
        "PAYEMS",
        "UNRATE",
        "CPIAUCSL",
        "CPILFESL",
        "PCEPI",
        "PCEPILFE",
        "INDPRO",
        "RSXFS",
        "HOUST",
        "GDP",
        "ICSA",
        "M2SL",
        "WALCL",
        "WTREGEN",
    }
    sample_payload = {
        "observations": [
            {"date": "2025-01-01", "realtime_start": "2025-02-07", "value": "159100"},
            {"date": "2025-01-01", "realtime_start": "2025-03-07", "value": "159310"},
            {"date": "2025-01-01", "realtime_start": "2025-04-04", "value": "."},
        ]
    }
    res = refresh_alfred_vintages(
        engine,
        series_ids=("PAYEMS",),
        fetcher=lambda sid, s, e: sample_payload,
    )
    assert res.status.value in ("VALID", "DEGRADED")
    assert res.rows_written == 2
    assert res.records_updated == 2

    # Idempotent replay writes zero duplicates
    res_replay = refresh_alfred_vintages(
        engine,
        series_ids=("PAYEMS",),
        fetcher=lambda sid, s, e: sample_payload,
    )
    assert res_replay.status is DataStatus.VALID
    assert res_replay.rows_written == 0

    pit_feb = query_pit_as_of(engine, "free.fred", "PAYEMS", datetime(2025, 2, 10, 22, 0, tzinfo=timezone.utc))
    pit_mar = query_pit_as_of(engine, "free.fred", "PAYEMS", datetime(2025, 3, 10, 22, 0, tzinfo=timezone.utc))
    assert len(pit_feb) == 1 and abs(float(pit_feb.iloc[0]["value"]) - 159100.0) < 1e-9
    assert int(pit_feb.iloc[0]["grading"]) == 1
    assert pit_feb.iloc[0]["source"] == "alfred"
    assert pit_feb.iloc[0]["vintage_id"] == "alfred_2025-02-07"
    assert pit_feb.iloc[0]["available_at"] == datetime(2025, 2, 7, 13, 30, tzinfo=timezone.utc)
    assert len(pit_mar) == 1 and abs(float(pit_mar.iloc[0]["value"]) - 159310.0) < 1e-9


def test_alfred_parse_observations_json_dst_and_missing_values():
    payload = {
        "observations": [
            {"date": "2025-01-01", "realtime_start": "2025-02-07", "value": "159100.5"},
            {"date": "2025-06-01", "realtime_start": "2025-07-03", "value": "160200"},
            {"date": "2025-02-01", "realtime_start": "2025-03-07", "value": "."},
            {"date": "2025-02-01", "realtime_start": "2025-03-07", "value": ""},
            {"date": "2025-02-01", "realtime_start": "2025-03-07", "value": None},
            {"date": "2025-02-01", "realtime_start": "2025-03-07", "value": "NaN"},
            {"date": "2025-02-01", "realtime_start": "2025-03-07", "value": True},
        ]
    }
    rows = parse_alfred_observations_json("payems", payload)
    assert len(rows) == 2

    winter, summer = rows
    assert winter["dataset_id"] == "free.fred"
    assert winter["series_id"] == "PAYEMS"
    assert winter["period_end"] == date(2025, 1, 1)
    assert winter["real_date"] == date(2025, 2, 7)
    # 08:30 EST -> 13:30 UTC
    assert winter["available_at"] == datetime(2025, 2, 7, 13, 30, tzinfo=timezone.utc)
    assert winter["eop_lag"] == compute_eop_lag_bdays(date(2025, 1, 1), date(2025, 2, 7))
    assert winter["grading"] == PIT_GRADE_AUTHENTIC
    assert winter["source"] == "alfred"

    # 08:30 EDT -> 12:30 UTC
    assert summer["available_at"] == datetime(2025, 7, 3, 12, 30, tzinfo=timezone.utc)
    assert summer["vintage_id"] == "alfred_2025-07-03"


def test_alfred_parse_csv_and_refresh_csv_fallback():
    csv_text = (
        "observation_date,CPIAUCSL\n"
        "2025-01-01,319.082\n"
        "2025-02-01,.\n"
        "2025-03-01,\n"
    )
    vdate = date(2025, 2, 12)
    rows = parse_alfred_csv("CPIAUCSL", csv_text, vdate)
    assert len(rows) == 1
    row = rows[0]
    assert row["dataset_id"] == "free.fred"
    assert row["series_id"] == "CPIAUCSL"
    assert row["period_end"] == date(2025, 1, 1)
    assert row["real_date"] == vdate
    assert row["available_at"] == datetime(2025, 2, 12, 13, 30, tzinfo=timezone.utc)
    assert row["vintage_id"] == "alfred_2025-02-12"
    assert row["eop_lag"] == compute_eop_lag_bdays(date(2025, 1, 1), vdate)
    assert row["grading"] == PIT_GRADE_LAG_PROXY
    assert row["source"] == "alfred"
    assert row["value"] == pytest.approx(319.082)

    # Refresh accepting CSV text returned by fetcher
    engine = create_engine("sqlite:///:memory:")
    res = refresh_alfred_vintages(
        engine,
        series_ids=("CPIAUCSL",),
        end=vdate,
        fetcher=lambda sid, s, e: csv_text,
    )
    assert res.status is DataStatus.VALID
    assert res.rows_written == 1
    pit = query_pit_as_of(engine, "free.fred", "CPIAUCSL", datetime(2025, 2, 13, 0, 0, tzinfo=timezone.utc))
    assert len(pit) == 1
    assert int(pit.iloc[0]["grading"]) == PIT_GRADE_LAG_PROXY
    assert float(pit.iloc[0]["value"]) == pytest.approx(319.082)


def test_alfred_refresh_fail_closed_and_partial_degraded():
    engine = create_engine("sqlite:///:memory:")
    res_fail = refresh_alfred_vintages(
        engine,
        series_ids=("PAYEMS",),
        fetcher=lambda sid, s, e: (_ for _ in ()).throw(ConnectionError("network down")),
    )
    assert res_fail.status is DataStatus.UNAVAILABLE
    assert res_fail.rows_written == 0

    def _partial_fetch(sid, s, e):
        if sid == "PAYEMS":
            return {"observations": [{"date": "2025-01-01", "realtime_start": "2025-02-07", "value": "159100"}]}
        raise RuntimeError("HTTP 503")

    res_partial = refresh_alfred_vintages(
        engine,
        series_ids=("PAYEMS", "UNRATE"),
        fetcher=_partial_fetch,
    )
    assert res_partial.status is DataStatus.DEGRADED
    assert res_partial.rows_written == 1


def test_alfred_and_fred_redact_api_key_from_error_logs_and_messages(tmp_path: Path, caplog):
    secret_msg = (
        "400 Client Error for url: "
        "https://api.stlouisfed.org/fred/series/observations?api_key=TOPSECRET123&series_id=PAYEMS"
    )

    def _raise_http(sid, s, e):
        raise requests.HTTPError(secret_msg)

    eng_alfred = create_engine("sqlite:///:memory:")
    with caplog.at_level(logging.WARNING, logger="src.data.access.free_sources.alfred"):
        res_alfred = refresh_alfred_vintages(eng_alfred, series_ids=("PAYEMS",), fetcher=_raise_http)
    assert res_alfred.status is DataStatus.UNAVAILABLE
    assert "TOPSECRET123" not in (res_alfred.message or "")
    assert "TOPSECRET123" not in caplog.text
    assert "REDACTED" in (res_alfred.message or "")

    caplog.clear()
    eng_fred = create_engine("sqlite:///:memory:")
    with caplog.at_level(logging.WARNING, logger="src.data.access.free_sources.fred"):
        res_fred = refresh_fred(eng_fred, symbols=("PAYEMS",), raw_root=tmp_path, fetcher=_raise_http)
    assert res_fred.status == "UNAVAILABLE"
    assert "TOPSECRET123" not in (res_fred.message or "")
    assert "TOPSECRET123" not in caplog.text
    assert "REDACTED" in (res_fred.message or "")


# ---------------------------------------------------------------------------
# 2. available_at backdating remediation across free_sources & china_macro
# ---------------------------------------------------------------------------


def test_fred_refresh_records_ingested_at_not_period_end_as_available_at(tmp_path):
    engine = create_engine("sqlite:///:memory:")
    ensure_fred_tables(engine)
    _create_dataset_versions_table(engine)
    fake_csv = "observation_date,CPIAUCSL\n2020-01-01,258.6\n"
    refresh_fred(engine, symbols=("CPIAUCSL",), raw_root=tmp_path, fetcher=lambda sid, s, e: fake_csv)
    avail, ingested = _fetch_latest_version_timestamps(engine, "free.fred")
    # available_at MUST NOT be backdated to 2020-01-01!
    assert str(avail)[:4] != "2020"
    assert avail == ingested


def test_sibling_free_sources_never_backdate_available_at(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'free_avail.db'}")
    _create_dataset_versions_table(engine)
    raw_root = tmp_path / "raw"

    # 1. CFTC COT
    refresh_cftc_cot(
        engine,
        symbols=("099741",),
        report_types=("TFF",),
        raw_root=raw_root,
        fetcher=lambda rt, codes, s: [
            {
                "cftc_contract_market_code": "099741",
                "market_and_exchange_names": "EURO FX",
                "report_date_as_yyyy_mm_dd": "2020-01-07T00:00:00.000",
                "open_interest_all": "500000",
            }
        ],
    )
    avail, ingested = _fetch_latest_version_timestamps(engine, "free.cftc_cot")
    assert str(avail)[:4] != "2020" and avail == ingested

    # 2. FINRA
    refresh_finra(
        engine,
        end=date(2020, 1, 15),
        regsho_lookback_days=1,
        symbols=("AAPL",),
        raw_root=raw_root,
        short_interest_fetcher=lambda syms, s, e: [
            {"symbolCode": "AAPL", "settlementDate": "2020-01-15", "currentShortPositionQuantity": 1000}
        ],
        regsho_fetcher=lambda d: None,
    )
    avail, ingested = _fetch_latest_version_timestamps(engine, "free.finra")
    assert str(avail)[:4] != "2020" and avail == ingested

    # 3. Kenneth French
    kf_csv = ",Mkt-RF,SMB,HML,RF\n202001,1.10,-0.20,0.30,0.10\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("FF3.CSV", kf_csv)
    refresh_ken_french(
        engine,
        symbols=("FF3_MONTHLY",),
        raw_root=raw_root,
        zip_fetcher=lambda fn: buf.getvalue(),
    )
    avail, ingested = _fetch_latest_version_timestamps(engine, "free.ken_french")
    assert str(avail)[:4] != "2020" and avail == ingested

    # 4. Shiller
    fake_shiller = pd.DataFrame(
        [
            ["Robert Shiller Data"] + [""] * 17,
            ["Date", "P", "D", "E", "CPI", "Fraction", "Rate GS10", "Price", "Dividend", "Price", "Earnings", "Scaled", "CAPE", "", "TR CAPE", "", "", "ECY"],
            [2020.01, 3278.2, 58.5, 139.5, 257.97, 2020.04, 1.76, 3278.2, 58.5, 3278.2, 139.5, 139.5, 30.9, "", 33.1, "", "", 0.015],
        ]
    )
    monkeypatch.setattr(pd, "read_excel", lambda *a, **kw: fake_shiller)
    refresh_shiller(engine, raw_root=raw_root, xls_fetcher=lambda: b"fake-xls")
    avail, ingested = _fetch_latest_version_timestamps(engine, "free.shiller")
    assert str(avail)[:4] != "2020" and avail == ingested

    # 5. US Treasury
    ust_csv = "Date,10 Yr\n01/15/2020,1.80\n"
    refresh_us_treasury(
        engine,
        start_year=2020,
        end_year=2020,
        raw_root=raw_root,
        year_fetcher=lambda yr: ust_csv,
    )
    avail, ingested = _fetch_latest_version_timestamps(engine, "free.us_treasury")
    assert str(avail)[:4] != "2020" and avail == ingested

    # 6. Crypto
    refresh_crypto(
        engine,
        symbols=("BTC-USD",),
        raw_root=raw_root,
        fetcher=lambda p, s, e: [
            {
                "symbol": "BTC-USD",
                "exchange": "binance",
                "trade_date": date(2020, 1, 15),
                "open_price": 8800.0,
                "high_price": 8900.0,
                "low_price": 8700.0,
                "close_price": 8850.0,
                "source": "binance",
            }
        ],
    )
    avail, ingested = _fetch_latest_version_timestamps(engine, "free.crypto")
    assert str(avail)[:4] != "2020" and avail == ingested


def test_sec_edgar_available_at_uses_filing_date_capped_at_ingested_at_never_period_end(tmp_path: Path):
    raw_root = tmp_path / "raw"
    tickers = {"AAPL": ("0000320193", "Apple Inc.")}

    # Case 1: True filing_date (2025-11-01) is later than period_end (2020-09-26) -> uses filing_date
    eng1 = create_engine(f"sqlite:///{tmp_path / 'sec1.db'}")
    _create_dataset_versions_table(eng1)
    submissions = {
        "name": "Apple Inc.",
        "filings": {
            "recent": {
                "form": ["10-K"],
                "accessionNumber": ["0000320193-25-000100"],
                "filingDate": ["2025-11-01"],
                "reportDate": ["2020-09-26"],
                "primaryDocument": ["aapl.htm"],
            }
        },
    }
    refresh_sec_edgar(
        eng1,
        symbols=("AAPL",),
        raw_root=raw_root,
        include_facts=False,
        throttle_seconds=0.0,
        tickers_fetcher=lambda: tickers,
        submissions_fetcher=lambda cik: submissions,
    )
    avail1, _ = _fetch_latest_version_timestamps(eng1, "free.sec_edgar")
    assert str(avail1)[:10] == "2025-11-01"

    # Case 2: Facts without filed date (only period_end=2020-09-26) -> falls back to ingested_at, NEVER period_end
    eng2 = create_engine(f"sqlite:///{tmp_path / 'sec2.db'}")
    _create_dataset_versions_table(eng2)
    facts_no_filed = {
        "facts": {
            "us-gaap": {
                "Assets": {
                    "units": {
                        "USD": [
                            {"end": "2020-09-26", "val": 300_000_000_000, "fy": 2020, "fp": "FY", "form": "10-K"}
                        ]
                    }
                }
            }
        }
    }
    refresh_sec_edgar(
        eng2,
        symbols=("AAPL",),
        raw_root=raw_root,
        include_facts=True,
        throttle_seconds=0.0,
        tickers_fetcher=lambda: tickers,
        submissions_fetcher=lambda cik: {"filings": {"recent": {}}},
        facts_fetcher=lambda cik: facts_no_filed,
    )
    avail2, ing2 = _fetch_latest_version_timestamps(eng2, "free.sec_edgar")
    assert str(avail2)[:4] != "2020"
    assert avail2 == ing2

    # Case 3: Future filing_date is capped at ingested_at
    eng3 = create_engine(f"sqlite:///{tmp_path / 'sec3.db'}")
    _create_dataset_versions_table(eng3)
    future_subs = {
        "name": "Apple Inc.",
        "filings": {
            "recent": {
                "form": ["10-K"],
                "accessionNumber": ["0000320193-99-000001"],
                "filingDate": ["2099-01-01"],
                "reportDate": ["2098-12-31"],
                "primaryDocument": ["future.htm"],
            }
        },
    }
    refresh_sec_edgar(
        eng3,
        symbols=("AAPL",),
        raw_root=raw_root,
        include_facts=False,
        throttle_seconds=0.0,
        tickers_fetcher=lambda: tickers,
        submissions_fetcher=lambda cik: future_subs,
    )
    avail3, ing3 = _fetch_latest_version_timestamps(eng3, "free.sec_edgar")
    assert avail3 == ing3


def test_china_macro_ingest_records_ingested_at_not_report_date_as_available_at(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'china_avail.db'}")
    _create_dataset_versions_table(engine)
    raw_root = tmp_path / "raw"

    refresh_china_property(
        engine,
        symbols=("CN_PROP_30CITY_AREA_D",),
        raw_root=raw_root,
        wind_fetcher=lambda codes, s, e: {"S2707380": [(date(2020, 1, 15), 15.2)]},
    )
    avail_p, ing_p = _fetch_latest_version_timestamps(engine, "macro.china.property")
    assert str(avail_p)[:4] != "2020" and avail_p == ing_p

    refresh_china_fiscal(
        engine,
        symbols=("CN_FISC_NAT_GPB_REV_YTD",),
        raw_root=raw_root,
        wind_fetcher=lambda codes, s, e: {"M0046168": [(date(2020, 1, 31), 20000.0)]},
    )
    avail_f, ing_f = _fetch_latest_version_timestamps(engine, "macro.china.fiscal")
    assert str(avail_f)[:4] != "2020" and avail_f == ing_f

    refresh_china_provincial_fiscal(
        engine,
        symbols=("BJ",),
        raw_root=raw_root,
        bbg_fetcher=lambda tickers, s, e: {"CHRGBJ Index": [(date(2020, 12, 31), 500.0)]},
    )
    avail_pr, ing_pr = _fetch_latest_version_timestamps(engine, "macro.china.provincial_fiscal")
    assert str(avail_pr)[:4] != "2020" and avail_pr == ing_pr


# ---------------------------------------------------------------------------
# 3. MariaDBMarketStore price revision audit & BACKTEST null available_at warning
# ---------------------------------------------------------------------------


def _make_price_store_with_pit(tmp_path: Path, *, create_pit: bool = True) -> MariaDBMarketStore:
    engine = create_engine(f"sqlite:///{tmp_path / 'prices_pit.db'}")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE daily_prices (
                    symbol TEXT NOT NULL,
                    field TEXT NOT NULL,
                    trade_date DATETIME NOT NULL,
                    open_price REAL,
                    high_price REAL,
                    low_price REAL,
                    close_price REAL,
                    sett_price REAL,
                    volume INTEGER,
                    dataset_version TEXT,
                    source TEXT,
                    provider_timestamp DATETIME,
                    available_at DATETIME,
                    ingested_at DATETIME,
                    is_manual_override BOOLEAN NOT NULL DEFAULT 0
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE dataset_versions (
                    version_id TEXT PRIMARY KEY,
                    dataset_id TEXT NOT NULL,
                    contract_version INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    provider_timestamp DATETIME,
                    available_at DATETIME NOT NULL,
                    ingested_at DATETIME NOT NULL,
                    quality_status TEXT NOT NULL,
                    coverage REAL NOT NULL,
                    raw_uri TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    published BOOLEAN NOT NULL DEFAULT 0
                )
                """
            )
        )
    if create_pit:
        ensure_pit_vintages_table(engine)
    return MariaDBMarketStore(engine)


def test_mariadb_store_audits_historical_price_revisions_into_pit_vintages(tmp_path: Path):
    store = _make_price_store_with_pit(tmp_path, create_pit=True)
    req = HistoryRequest(
        symbols=("SPX Index",),
        fields=("close_price",),
        start=date(2026, 7, 20),
        end=date(2026, 7, 21),
    )
    t1 = datetime(2026, 7, 21, 21, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 7, 22, 14, 0, tzinfo=timezone.utc)
    frame_v1 = pd.DataFrame(
        {
            "symbol": ["SPX Index", "SPX Index"],
            "field": ["close_price", "close_price"],
            "trade_date": pd.to_datetime(["2026-07-20", "2026-07-21"]),
            "open_price": [6300.0, 6310.0],
            "high_price": [6320.0, 6340.0],
            "low_price": [6290.0, 6305.0],
            "close_price": [6310.0, 6335.0],
            "sett_price": [float("nan"), float("nan")],
            "volume": [100, 110],
        }
    )
    batch_v1 = CanonicalBatch(
        request=req,
        frame=frame_v1,
        source="bloomberg",
        contract_version=1,
        provider_timestamp=t1,
        available_at=t1,
        ingested_at=t1,
        quality_status=DataStatus.VALID,
        coverage=1.0,
        raw_uri="raw://bloomberg/v1.parquet",
        content_hash="a" * 64,
        version_id="v1_" + "1" * 29,
    )
    store.publish_version(batch_v1)

    # Revise only 2026-07-21 close_price from 6335.0 -> 6400.0
    frame_v2 = frame_v1.copy()
    frame_v2.loc[1, "close_price"] = 6400.0
    batch_v2 = CanonicalBatch(
        request=req,
        frame=frame_v2,
        source="bloomberg",
        contract_version=1,
        provider_timestamp=t2,
        available_at=t2,
        ingested_at=t2,
        quality_status=DataStatus.VALID,
        coverage=1.0,
        raw_uri="raw://bloomberg/v2.parquet",
        content_hash="b" * 64,
        version_id="v2_" + "2" * 29,
    )
    store.publish_version(batch_v2)

    with store.engine.connect() as conn:
        audit_count = conn.execute(text("SELECT COUNT(*) FROM pit_vintages")).scalar_one()
    # Both old (v1) and new (v2) recorded for changed 2026-07-21; unchanged 2026-07-20 not duplicated
    assert audit_count == 2

    pit_v1 = query_pit_as_of(
        store.engine,
        "market.daily_prices",
        "SPX Index:close_price",
        t1 + timedelta(minutes=5),
    )
    pit_v2 = query_pit_as_of(
        store.engine,
        "market.daily_prices",
        "SPX Index:close_price",
        t2 + timedelta(minutes=5),
    )
    assert len(pit_v1) == 1 and float(pit_v1.iloc[0]["value"]) == pytest.approx(6335.0)
    assert len(pit_v2) == 1 and float(pit_v2.iloc[0]["value"]) == pytest.approx(6400.0)


def test_mariadb_store_coalesce_partial_update_and_ohlc_revision_audit(tmp_path: Path):
    store = _make_price_store_with_pit(tmp_path, create_pit=True)
    req = HistoryRequest(
        symbols=("SPX Index",),
        fields=("close_price",),
        start=date(2026, 7, 20),
        end=date(2026, 7, 20),
    )
    t1 = datetime(2026, 7, 20, 21, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 7, 21, 14, 0, tzinfo=timezone.utc)
    frame_v1 = pd.DataFrame(
        {
            "symbol": ["SPX Index"],
            "field": ["close_price"],
            "trade_date": pd.to_datetime(["2026-07-20"]),
            "open_price": [6300.0],
            "high_price": [6320.0],
            "low_price": [6290.0],
            "close_price": [6310.0],
            "sett_price": [float("nan")],
            "volume": [100],
        }
    )
    store.publish_version(
        CanonicalBatch(
            request=req, frame=frame_v1, source="bloomberg", contract_version=1,
            provider_timestamp=t1, available_at=t1, ingested_at=t1,
            quality_status=DataStatus.VALID, coverage=1.0,
            raw_uri="raw://bloomberg/p1.parquet", content_hash="d" * 64,
            version_id="p1_" + "1" * 29,
        )
    )

    # Partial update: close_price=None (COALESCE keeps 6310.0), sett_price=101.0, open_price revised 6300->6305
    frame_v2 = pd.DataFrame(
        {
            "symbol": ["SPX Index"],
            "field": ["close_price"],
            "trade_date": pd.to_datetime(["2026-07-20"]),
            "open_price": [6305.0],
            "high_price": [6320.0],
            "low_price": [6290.0],
            "close_price": [float("nan")],
            "sett_price": [101.0],
            "volume": [100],
        }
    )
    store.publish_version(
        CanonicalBatch(
            request=req, frame=frame_v2, source="bloomberg", contract_version=1,
            provider_timestamp=t2, available_at=t2, ingested_at=t2,
            quality_status=DataStatus.VALID, coverage=1.0,
            raw_uri="raw://bloomberg/p2.parquet", content_hash="e" * 64,
            version_id="p2_" + "2" * 29,
        )
    )

    # close_price had no change (COALESCE keeps 6310.0), so zero close_price audit rows!
    pit_close = query_pit_as_of(store.engine, "market.daily_prices", "SPX Index:close_price", t2 + timedelta(minutes=5))
    assert pit_close.empty

    # open_price & sett_price revisions ARE audited under their column series_ids
    pit_open_v1 = query_pit_as_of(store.engine, "market.daily_prices", "SPX Index:open_price", t1 + timedelta(minutes=5))
    pit_open_v2 = query_pit_as_of(store.engine, "market.daily_prices", "SPX Index:open_price", t2 + timedelta(minutes=5))
    pit_sett_v2 = query_pit_as_of(store.engine, "market.daily_prices", "SPX Index:sett_price", t2 + timedelta(minutes=5))
    assert float(pit_open_v1.iloc[0]["value"]) == pytest.approx(6300.0)
    assert float(pit_open_v2.iloc[0]["value"]) == pytest.approx(6305.0)
    assert float(pit_sett_v2.iloc[0]["value"]) == pytest.approx(101.0)


def test_mariadb_store_warns_on_null_available_at_under_backtest_policy(tmp_path: Path, caplog):
    store = _make_price_store_with_pit(tmp_path, create_pit=False)
    t_ver = datetime(2026, 7, 21, 21, 0, tzinfo=timezone.utc)
    with store.engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO dataset_versions (
                    version_id, dataset_id, contract_version, source,
                    available_at, ingested_at, quality_status, coverage,
                    raw_uri, content_hash, published
                ) VALUES (
                    'legacy_v1', 'market.daily_prices', 1, 'bloomberg',
                    :ts, :ts, 'VALID', 1.0, 'raw://legacy', :h, 1
                )
                """
            ),
            {"ts": t_ver.replace(tzinfo=None), "h": "c" * 64},
        )
        conn.execute(
            text(
                """
                INSERT INTO daily_prices (
                    symbol, field, trade_date, open_price, high_price, low_price,
                    close_price, volume, dataset_version, available_at, ingested_at, is_manual_override
                ) VALUES (
                    'SPX Index', 'close_price', '2026-07-20', 6300.0, 6320.0, 6290.0,
                    6310.0, 100, 'legacy_v1', NULL, :ts, 0
                )
                """
            ),
            {"ts": t_ver.replace(tzinfo=None)},
        )

    req_bt = HistoryRequest(
        symbols=("SPX Index",),
        fields=("close_price",),
        start=date(2026, 7, 20),
        end=date(2026, 7, 21),
        policy=AccessPolicy.BACKTEST,
        knowledge_cutoff=datetime(2026, 7, 22, 0, 0, tzinfo=timezone.utc),
    )
    with caplog.at_level(logging.WARNING, logger="src.data.access.storage.mariadb"):
        loaded = store.read_history(req_bt)

    assert loaded is not None
    assert len(loaded.frame) == 1
    assert float(loaded.frame.iloc[0]["close_price"]) == pytest.approx(6310.0)
    assert any(
        "available_at" in rec.message and "BACKTEST" in rec.message
        for rec in caplog.records
        if rec.levelno >= logging.WARNING
    )


# ---------------------------------------------------------------------------
# 4. UnifiedDAO facade: pit_as_of & free.alfred_vintages
# ---------------------------------------------------------------------------


def test_facade_pit_as_of_and_free_alfred_vintages(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'facade_pit.db'}")
    ensure_pit_vintages_table(engine)
    sample_payload = {
        "observations": [
            {"date": "2025-01-01", "realtime_start": "2025-02-07", "value": "159100"},
            {"date": "2025-01-01", "realtime_start": "2025-03-07", "value": "159310"},
            {"date": "2025-02-01", "realtime_start": "2025-03-07", "value": "159450"},
        ]
    }
    refresh_alfred_vintages(engine, series_ids=("PAYEMS",), fetcher=lambda sid, s, e: sample_payload)
    record_pit_vintages(
        engine,
        [
            {
                "dataset_id": "macro.china.fiscal",
                "series_id": "CN_FISC_REV",
                "period_end": date(2025, 1, 31),
                "real_date": date(2025, 2, 28),
                "available_at": datetime(2025, 2, 28, 2, 0, tzinfo=timezone.utc),
                "vintage_id": "proxy_2025-02-28",
                "value": 12345.0,
                "grading": PIT_GRADE_LAG_PROXY,
                "source": "lag_proxy",
            }
        ],
    )

    dao = UnifiedDAO(
        lambda: DAOComponents(
            query=_StubQuery(),
            datasets=DatasetService(SQLDatasetRepository(engine)),
        )
    )

    feb_res = dao.free.alfred_vintages(
        "PAYEMS",
        decision_ts_utc=datetime(2025, 2, 10, 22, 0, tzinfo=timezone.utc),
    )
    assert feb_res.status is DataStatus.VALID
    assert feb_res.dataset_id == "free.fred"
    assert type(feb_res.as_of) is datetime
    assert feb_res.data is not None and len(feb_res.data) == 1
    assert float(feb_res.data.iloc[0]["value"]) == pytest.approx(159100.0)

    mar_res = dao.pit_as_of(
        "free.fred",
        "PAYEMS",
        datetime(2025, 3, 10, 22, 0, tzinfo=timezone.utc),
        start_date=date(2025, 2, 1),
    )
    assert mar_res.status is DataStatus.VALID
    assert mar_res.data is not None and len(mar_res.data) == 1
    assert float(mar_res.data.iloc[0]["value"]) == pytest.approx(159450.0)

    proxy_res = dao.pit_as_of(
        "macro.china.fiscal",
        "CN_FISC_REV",
        datetime(2025, 3, 10, 0, 0, tzinfo=timezone.utc),
    )
    assert proxy_res.status is DataStatus.DEGRADED
    assert proxy_res.data is not None and len(proxy_res.data) == 1

    empty_res = dao.free.alfred_vintages(
        "PAYEMS",
        decision_ts_utc=datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc),
    )
    assert empty_res.status is DataStatus.UNAVAILABLE

    with pytest.raises(ValueError, match="timezone-aware"):
        dao.free.alfred_vintages("PAYEMS", decision_ts_utc=datetime(2025, 2, 10, 22, 0))

    # Missing pit_vintages table degrades cleanly to UNAVAILABLE
    missing_engine = create_engine("sqlite:///:memory:")
    missing_dao = UnifiedDAO(
        lambda: DAOComponents(
            query=_StubQuery(),
            datasets=DatasetService(SQLDatasetRepository(missing_engine)),
        )
    )
    missing_res = missing_dao.pit_as_of(
        "free.fred",
        "PAYEMS",
        datetime(2025, 2, 10, 22, 0, tzinfo=timezone.utc),
    )
    assert missing_res.status is DataStatus.UNAVAILABLE
    assert missing_res.data is None
