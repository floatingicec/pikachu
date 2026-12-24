"""Offline unit tests for the 9 governed free external data sources in UnifiedDAO."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import io
from pathlib import Path
import zipfile

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.data.access.contracts import DatasetRegistry
from src.data.access.datasets import DatasetService, SQLDatasetRepository
from src.data.access.facade import DAOComponents, UnifiedDAO
from src.data.access.free_sources import (
    FREE_DATASET_IDS,
    ensure_all_free_tables,
    load_kaggle_table,
    refresh_cftc_cot,
    refresh_crypto,
    refresh_finra,
    refresh_fred,
    refresh_kaggle,
    refresh_ken_french,
    refresh_sec_edgar,
    refresh_shiller,
    refresh_us_treasury,
)
from src.data.access.free_sources.ken_french import parse_ken_french_csv
from src.data.access.free_sources.shiller import parse_shiller_date, parse_shiller_xls
from src.data.access.freshness import evaluate_freshness
from src.data.access.types import DataStatus


class _StubQuery:
    def history(self, request):  # pragma: no cover
        raise NotImplementedError


def _make_sqlite_engine(tmp_path: Path):
    eng = create_engine(f"sqlite:///{tmp_path / 'free_sources_test.db'}")
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE dataset_versions (
                    version_id TEXT PRIMARY KEY,
                    dataset_id TEXT NOT NULL,
                    contract_version INTEGER NOT NULL,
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
    ensure_all_free_tables(eng)
    return eng


def _make_dao(engine) -> UnifiedDAO:
    repo = SQLDatasetRepository(engine)
    svc = DatasetService(repo)
    return UnifiedDAO(lambda: DAOComponents(query=_StubQuery(), datasets=svc))


# ---------------------------------------------------------------------------
# 1. Contracts & SLA policies
# ---------------------------------------------------------------------------

def test_all_9_free_contracts_load_and_validate() -> None:
    contracts_dir = Path(__file__).resolve().parents[3] / "config" / "data_contracts"
    registry = DatasetRegistry.from_directory(contracts_dir)
    for ds_id in FREE_DATASET_IDS:
        contract = registry.get(ds_id)
        assert contract.dataset_id == ds_id
        assert contract.duplicate_policy == "reject"
        for req in contract.required_fields:
            assert contract.null_limits.get(req) == 0.0


def test_all_free_sla_policies_evaluate_known_status() -> None:
    now = datetime(2026, 12, 7, 20, 0, tzinfo=timezone.utc)
    recent = date(2026, 12, 4)
    query_ids = (
        *FREE_DATASET_IDS,
        "free.fred.history", "free.fred.latest",
        "free.ken_french.history", "free.ken_french.latest",
        "free.sec_edgar.filings", "free.sec_edgar.facts",
        "free.shiller.history", "free.shiller.latest",
        "free.us_treasury.history", "free.us_treasury.latest",
        "free.kaggle.registry",
        "free.crypto.history", "free.crypto.latest",
        "free.finra.short_interest", "free.finra.regsho",
        "free.cftc_cot.history", "free.cftc_cot.latest",
    )
    for ds_id in query_ids:
        res = evaluate_freshness(ds_id, recent, now=now)
        assert res.sla_status != "UNKNOWN", f"Missing SLA policy for {ds_id}"


# ---------------------------------------------------------------------------
# 2. FRED (normal + unit-shift gate + fail-closed)
# ---------------------------------------------------------------------------

def test_fred_ingest_unit_shift_quarantine_and_fail_closed(tmp_path: Path) -> None:
    eng = _make_sqlite_engine(tmp_path)
    raw_root = tmp_path / "raw"

    # Fail-closed when upstream raises
    res_fail = refresh_fred(
        eng,
        symbols=("DGS10",),
        raw_root=raw_root,
        fetcher=lambda sid, s, e: (_ for _ in ()).throw(RuntimeError("HTTP 502 Bad Gateway")),
    )
    assert res_fail.status == "UNAVAILABLE"
    assert res_fail.records_updated == 0

    # Baseline ingest (anchored to today so freshness SLA stays deterministic over time)
    today = date.today()
    d1 = today - timedelta(days=2)
    d2 = today - timedelta(days=1)
    d3 = today
    w0 = today - timedelta(days=9)
    baseline = {
        "DGS10": [(d1, 4.25), (d2, 4.28), (d3, 4.30)],
        "WALCL": [(w0, 7_000_000.0), (d1, 7_010_000.0)],
    }
    res_ok = refresh_fred(
        eng,
        symbols=("DGS10", "WALCL"),
        raw_root=raw_root,
        fetcher=lambda sid, s, e: baseline[sid],
    )
    assert res_ok.status == "SUCCESS"
    assert res_ok.records_updated == 5

    # 100x unit-shift on WALCL (monetary usd_mn level) must be quarantined while DGS10 updates normally
    shifted = {
        "DGS10": [(d2, 4.28), (d3, 4.32)],
        "WALCL": [(d1, 70_100.0), (d3, 70_200.0)],
    }
    res_shift = refresh_fred(
        eng,
        symbols=("DGS10", "WALCL"),
        raw_root=raw_root,
        fetcher=lambda sid, s, e: shifted[sid],
    )
    assert res_shift.status == "DEGRADED"
    assert "Quarantined" in (res_shift.message or "")

    dao = _make_dao(eng)
    hist = dao.free.fred_history(series_id="WALCL")
    assert hist.status is DataStatus.VALID
    assert hist.data["metric_value"].min() > 1_000_000.0  # Shifted 70,100 never published
    latest = dao.free.fred_latest()
    assert set(latest.data["series_id"]) == {"DGS10", "WALCL"}


# ---------------------------------------------------------------------------
# 3. Kenneth French (sentinel filtering + multi-section cutoff)
# ---------------------------------------------------------------------------

def test_ken_french_parsing_and_ingest(tmp_path: Path) -> None:
    m2 = date.today().replace(day=1) - timedelta(days=1)
    m1 = m2.replace(day=1) - timedelta(days=1)
    ym1 = m1.strftime("%Y%m")
    ym2 = m2.strftime("%Y%m")
    sample_csv = (
        f"This file was created by CMPT_ME_BEME_RETS using the {ym2} CRSP database.\n"
        "Missing data are indicated by -99.99 or -999.\n"
        "\n"
        ",Mkt-RF,SMB,HML,RF\n"
        f"{ym1}, 1.50, -0.40, 0.25, 0.40\n"
        f"{ym2}, 2.10, -99.99, 0.15, 0.38\n"
        "\n"
        " Annual Factors: January-December \n"
        ",Mkt-RF,SMB,HML,RF\n"
        f"{m2.year - 1}, 18.00, 1.00, -2.00, 4.50\n"
    )
    parsed = parse_ken_french_csv(
        sample_csv, portfolio_set="FF3", frequency="monthly", start=date(2020, 1, 1)
    )
    # Annual section must NOT be parsed; -99.99 must be filtered out (7 valid cells, not 8)
    assert len(parsed) == 7
    assert all(r["report_date"] in {m1, m2} for r in parsed)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("F-F_Research_Data_Factors.CSV", sample_csv)
    zip_bytes = buf.getvalue()

    eng = _make_sqlite_engine(tmp_path)
    res = refresh_ken_french(
        eng,
        symbols=("FF3_MONTHLY",),
        raw_root=tmp_path / "raw",
        zip_fetcher=lambda fname: zip_bytes,
    )
    assert res.status == "SUCCESS"
    assert res.records_updated == 7

    dao = _make_dao(eng)
    kf = dao.free.ken_french_history(portfolio_set="FF3", frequency="monthly")
    assert kf.status is DataStatus.VALID
    assert len(kf.data) == 7
    kf_latest = dao.free.ken_french_latest(portfolio_set="FF3", frequency="monthly")
    assert kf_latest.status is DataStatus.VALID


# ---------------------------------------------------------------------------
# 4. SEC EDGAR (submissions + XBRL companyfacts)
# ---------------------------------------------------------------------------

def test_sec_edgar_filings_and_facts(tmp_path: Path) -> None:
    eng = _make_sqlite_engine(tmp_path)
    tickers = {"AAPL": ("0000320193", "Apple Inc.")}
    submissions = {
        "name": "Apple Inc.",
        "filings": {
            "recent": {
                "form": ["10-K", "4", "10-Q"],
                "accessionNumber": ["0000320193-26-000100", "0000320193-26-000099", "0000320193-26-000080"],
                "filingDate": ["2026-11-01", "2026-10-15", "2026-08-02"],
                "reportDate": ["2026-09-26", "2026-10-14", "2026-06-27"],
                "primaryDocument": ["aapl-20260926.htm", "form4.xml", "aapl-20260627.htm"],
            }
        },
    }
    facts = {
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {
                                "start": "2025-09-28",
                                "end": "2026-09-26",
                                "val": 410_000_000_000,
                                "accn": "0000320193-26-000100",
                                "fy": 2026,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2026-11-01",
                            }
                        ]
                    }
                },
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            {
                                "start": "2025-09-28",
                                "end": "2026-09-26",
                                "val": 102_000_000_000,
                                "accn": "0000320193-26-000100",
                                "fy": 2026,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2026-11-01",
                            }
                        ]
                    }
                },
            }
        }
    }

    res = refresh_sec_edgar(
        eng,
        symbols=("AAPL",),
        raw_root=tmp_path / "raw",
        throttle_seconds=0.0,
        tickers_fetcher=lambda: tickers,
        submissions_fetcher=lambda cik: submissions,
        facts_fetcher=lambda cik: facts,
    )
    assert res.status == "SUCCESS"
    # 2 filings (Form 4 excluded) + 2 XBRL facts
    assert res.records_updated == 4

    dao = _make_dao(eng)
    filings = dao.free.sec_filings(ticker="AAPL", form_type="10-K")
    assert filings.status is DataStatus.VALID
    assert len(filings.data) == 1
    assert "aapl-20260926.htm" in filings.data.iloc[0]["filing_url"]

    xbrl = dao.free.sec_facts(ticker="AAPL", concept="Revenues")
    assert xbrl.status is DataStatus.VALID
    assert float(xbrl.data.iloc[0]["value"]) == pytest.approx(410_000_000_000.0)


# ---------------------------------------------------------------------------
# 5. Robert Shiller (YYYY.MM float parsing + worksheet parsing)
# ---------------------------------------------------------------------------

def test_shiller_date_and_ingest(tmp_path: Path, monkeypatch) -> None:
    assert parse_shiller_date(1871.01) == date(1871, 1, 31)
    assert parse_shiller_date(1871.1) == date(1871, 10, 31)
    assert parse_shiller_date(2026.12) == date(2026, 12, 31)
    assert parse_shiller_date("not-a-date") is None

    fake_df = pd.DataFrame(
        [
            ["Robert Shiller Data"] + [""] * 17,
            ["Date", "P", "D", "E", "CPI", "Fraction", "Rate GS10", "Price", "Dividend", "Price", "Earnings", "Scaled", "CAPE", "", "TR CAPE", "", "", "ECY"],
            [1871.01, 4.44, 0.26, 0.40, 12.46, 1871.04, 5.32, 110.5, 6.47, 110.5, 9.96, 9.96, "", "", "", "", "", ""],
            [2026.1, 6100.5, 76.2, 235.1, 320.4, 2026.79, 4.25, 6100.5, 76.2, 6100.5, 235.1, 235.1, 36.4, "", 39.2, "", "", 0.0152],
        ]
    )
    monkeypatch.setattr(pd, "read_excel", lambda *a, **kw: fake_df)

    parsed = parse_shiller_xls(b"fake-xls")
    assert len(parsed) == 2
    assert parsed[0]["report_date"] == date(1871, 1, 31)
    assert parsed[1]["report_date"] == date(2026, 10, 31)
    assert parsed[1]["cape"] == pytest.approx(36.4)

    eng = _make_sqlite_engine(tmp_path)
    res = refresh_shiller(eng, raw_root=tmp_path / "raw", xls_fetcher=lambda: b"fake-xls")
    assert res.status == "SUCCESS"
    assert res.records_updated == 2

    dao = _make_dao(eng)
    latest = dao.free.shiller_latest()
    assert latest.status is DataStatus.VALID
    assert float(latest.data.iloc[0]["cape"]) == pytest.approx(36.4)


# ---------------------------------------------------------------------------
# 6. US Treasury Yield Curve (14 tenors)
# ---------------------------------------------------------------------------

def test_us_treasury_yield_curve_ingest(tmp_path: Path) -> None:
    today = date.today()
    prev_day = today - timedelta(days=1)
    hdr = "Date,1 Mo,1.5 Month,2 Mo,3 Mo,4 Mo,6 Mo,1 Yr,2 Yr,3 Yr,5 Yr,7 Yr,10 Yr,20 Yr,30 Yr"
    row_today = f"{today.strftime('%m/%d/%Y')},4.55,4.52,4.50,4.45,4.40,4.35,4.20,4.10,4.08,4.12,4.18,4.25,4.52,4.48"
    row_prev = f"{prev_day.strftime('%m/%d/%Y')},4.54,N/A,4.49,4.44,4.39,4.34,4.19,4.09,4.07,4.11,4.17,4.24,4.51,4.47"

    def _year_csv(yr: int) -> str:
        lines = [hdr]
        if yr == today.year:
            lines.append(row_today)
        if yr == prev_day.year:
            lines.append(row_prev)
        return "\n".join(lines) + "\n"

    eng = _make_sqlite_engine(tmp_path)
    res = refresh_us_treasury(
        eng,
        start_year=prev_day.year,
        end_year=today.year,
        raw_root=tmp_path / "raw",
        year_fetcher=_year_csv,
    )
    assert res.status == "SUCCESS"
    assert res.records_updated == 27  # 14 + 13 (1.5M N/A skipped)

    dao = _make_dao(eng)
    latest = dao.free.us_treasury_latest()
    assert latest.status is DataStatus.VALID
    assert len(latest.data) == 14
    ten_y = dao.free.us_treasury_history(tenor="10Y")
    assert len(ten_y.data) == 2


# ---------------------------------------------------------------------------
# 7. Kaggle (fail-closed without creds/slugs + end-to-end Parquet archive)
# ---------------------------------------------------------------------------

def test_kaggle_fail_closed_and_mocked_archive(tmp_path: Path, monkeypatch) -> None:
    eng = _make_sqlite_engine(tmp_path)
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)

    # Missing credentials -> fail-closed UNAVAILABLE
    res_nocreds = refresh_kaggle(
        eng,
        symbols=("owner/sample-ds",),
        raw_root=tmp_path / "raw",
        kaggle_json_path=tmp_path / "nonexistent.json",
    )
    assert res_nocreds.status == "UNAVAILABLE"
    assert res_nocreds.records_updated == 0

    # Credentials present but no slugs -> fail-closed UNAVAILABLE
    res_noslugs = refresh_kaggle(
        eng,
        symbols=(),
        raw_root=tmp_path / "raw",
        credentials=("demo_user", "demo_key"),
    )
    assert res_noslugs.status == "UNAVAILABLE"

    # Full mocked zip download -> Parquet + registry + load_kaggle_table
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("prices.csv", "date,ticker,close\n2026-12-01,AAPL,240.5\n2026-12-02,AAPL,242.1\n")
    zip_bytes = buf.getvalue()

    res_ok = refresh_kaggle(
        eng,
        symbols=("owner/sample-ds",),
        raw_root=tmp_path / "raw",
        credentials=("demo_user", "demo_key"),
        zip_fetcher=lambda slug, creds: zip_bytes,
    )
    assert res_ok.status == "SUCCESS"
    assert res_ok.records_updated == 1

    loaded = load_kaggle_table(eng, "owner/sample-ds", file_name="prices.csv")
    assert len(loaded) == 2
    assert list(loaded["ticker"]) == ["AAPL", "AAPL"]

    dao = _make_dao(eng)
    reg = dao.free.kaggle_registry(dataset_slug="owner/sample-ds")
    assert reg.status is DataStatus.VALID
    assert int(reg.data.iloc[0]["row_count"]) == 2


# ---------------------------------------------------------------------------
# 8. Crypto OHLCV (ingest + unit-shift gate)
# ---------------------------------------------------------------------------

def test_crypto_ingest_and_unit_shift_gate(tmp_path: Path) -> None:
    eng = _make_sqlite_engine(tmp_path)
    today = date.today()
    yesterday = date.fromordinal(today.toordinal() - 1)
    bars_ok = [
        {
            "symbol": "BTC-USD", "exchange": "binance", "trade_date": yesterday,
            "open_price": 95000.0, "high_price": 96000.0, "low_price": 94000.0, "close_price": 95500.0,
            "volume": 12000.0, "quote_volume": 1.14e9, "source": "binance",
        },
        {
            "symbol": "BTC-USD", "exchange": "binance", "trade_date": today,
            "open_price": 95500.0, "high_price": 97000.0, "low_price": 95000.0, "close_price": 96500.0,
            "volume": 13000.0, "quote_volume": 1.25e9, "source": "binance",
        },
    ]
    res = refresh_crypto(
        eng,
        symbols=("BTC-USD",),
        raw_root=tmp_path / "raw",
        fetcher=lambda p, s, e: bars_ok,
    )
    assert res.status == "SUCCESS"
    assert res.records_updated == 2

    # 100x unit shift quarantined
    bars_bad = [
        {
            "symbol": "BTC-USD", "exchange": "coinbase", "trade_date": today,
            "open_price": 955.0, "high_price": 970.0, "low_price": 950.0, "close_price": 965.0,
            "volume": 13000.0, "quote_volume": 1.25e7, "source": "coinbase",
        },
    ]
    res_bad = refresh_crypto(
        eng,
        symbols=("BTC-USD",),
        raw_root=tmp_path / "raw",
        fetcher=lambda p, s, e: bars_bad,
    )
    assert res_bad.status == "FAILED"

    dao = _make_dao(eng)
    latest = dao.free.crypto_latest()
    assert latest.status is DataStatus.VALID
    assert float(latest.data.iloc[0]["close_price"]) == pytest.approx(96500.0)


# ---------------------------------------------------------------------------
# 9. FINRA Short Interest + RegSHO Daily Short Volume
# ---------------------------------------------------------------------------

def test_finra_short_interest_and_regsho(tmp_path: Path) -> None:
    eng = _make_sqlite_engine(tmp_path)
    today = date.today()
    # RegSHO loop skips weekends (weekday >= 5); anchor to latest weekday <= today
    reg_date = today - timedelta(days=max(0, today.weekday() - 4))
    si_date = (reg_date - timedelta(days=7)).isoformat()
    reg_ymd = reg_date.strftime("%Y%m%d")
    si_records = [
        {
            "symbolCode": "AAPL",
            "issueName": "Apple Inc. Common Stock",
            "settlementDate": si_date,
            "currentShortPositionQuantity": 120_000_000,
            "previousShortPositionQuantity": 100_000_000,
            "averageDailyVolumeQuantity": 50_000_000,
            "daysToCoverQuantity": 2.40,
            "marketClassCode": "NNM",
        }
    ]
    regsho_txt = (
        "Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n"
        f"{reg_ymd}|AAPL|12000000|150000|24000000|B,Q,N\n"
        f"{reg_ymd}|OTHER|500|0|1000|Q\n"
        "2\n"
    )
    res = refresh_finra(
        eng,
        end=reg_date,
        regsho_lookback_days=2,
        symbols=("AAPL",),
        raw_root=tmp_path / "raw",
        short_interest_fetcher=lambda syms, s, e: si_records,
        regsho_fetcher=lambda d: regsho_txt if d == reg_date else None,
    )
    assert res.status == "SUCCESS"
    assert res.records_updated == 2

    dao = _make_dao(eng)
    si_df = dao.free.finra_short_interest(symbol="AAPL")
    assert si_df.status is DataStatus.VALID
    assert float(si_df.data.iloc[0]["change_pct"]) == pytest.approx(20.0)

    rs_df = dao.free.finra_regsho(symbol="AAPL")
    assert rs_df.status is DataStatus.VALID
    assert float(rs_df.data.iloc[0]["short_ratio"]) == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# 10. CFTC Commitment of Traders (TFF + Disaggregated + Legacy)
# ---------------------------------------------------------------------------

def test_cftc_cot_all_three_report_types(tmp_path: Path) -> None:
    eng = _make_sqlite_engine(tmp_path)
    cot_ts = (date.today() - timedelta(days=2)).strftime("%Y-%m-%dT00:00:00.000")
    fixtures = {
        "TFF": [
            {
                "cftc_contract_market_code": "099741",
                "market_and_exchange_names": "EURO FX - CHICAGO MERCANTILE EXCHANGE",
                "report_date_as_yyyy_mm_dd": cot_ts,
                "open_interest_all": "700000",
                "asset_mgr_positions_long": "420000",
                "asset_mgr_positions_short": "210000",
                "lev_money_positions_long": "80000",
                "lev_money_positions_short": "120000",
                "dealer_positions_long_all": "60000",
                "dealer_positions_short_all": "250000",
            }
        ],
        "DISAGGREGATED": [
            {
                "cftc_contract_market_code": "088691",
                "market_and_exchange_names": "GOLD - COMMODITY EXCHANGE INC.",
                "report_date_as_yyyy_mm_dd": cot_ts,
                "open_interest_all": "520000",
                "m_money_positions_long_all": "210000",
                "m_money_positions_short_all": "50000",
                "prod_merc_positions_long": "40000",
                "prod_merc_positions_short": "190000",
            }
        ],
        "LEGACY": [
            {
                "cftc_contract_market_code": "099741",
                "market_and_exchange_names": "EURO FX - CHICAGO MERCANTILE EXCHANGE",
                "report_date_as_yyyy_mm_dd": cot_ts,
                "open_interest_all": "700000",
                "noncomm_positions_long_all": "220000",
                "noncomm_positions_short_all": "180000",
                "comm_positions_long_all": "380000",
                "comm_positions_short_all": "410000",
            }
        ],
    }

    res = refresh_cftc_cot(
        eng,
        symbols=("099741", "088691"),
        raw_root=tmp_path / "raw",
        fetcher=lambda rt, codes, start: fixtures.get(rt, []),
    )
    assert res.status == "SUCCESS"
    assert res.records_updated == 3

    dao = _make_dao(eng)
    tff = dao.free.cftc_cot_history(report_type="TFF", contract_code="099741")
    assert tff.status is DataStatus.VALID
    assert int(tff.data.iloc[0]["asset_mgr_net"]) == 210_000
    assert int(tff.data.iloc[0]["lev_money_net"]) == -40_000

    dis = dao.free.cftc_cot_latest(report_type="DISAGGREGATED")
    assert dis.status is DataStatus.VALID
    assert int(dis.data.iloc[0]["managed_money_net"]) == 160_000

    leg = dao.free.cftc_cot_latest(report_type="LEGACY")
    assert leg.status is DataStatus.VALID
    assert int(leg.data.iloc[0]["noncomm_net"]) == 40_000
