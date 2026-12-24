"""Tests for AccessPolicy.BACKTEST PIT enforcement in SQLDatasetRepository and facade."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.data.access.context import snapshot_context
from src.data.access.datasets import DatasetService, SQLDatasetRepository
from src.data.access.facade import DAOComponents, UnifiedDAO
from src.data.access.free_sources.cftc_cot import ensure_cftc_cot_tables
from src.data.access.free_sources.fred import ensure_fred_tables
from src.data.access.free_sources.sec_edgar import ensure_sec_edgar_tables
from src.data.access.pit_vintages import ensure_pit_vintages_table, record_pit_vintages
from src.data.access.requests import DatasetRequest
from src.data.access.storage.snapshots import (
    SQLAlchemySnapshotManifestRepository,
    SnapshotManifest,
)
from src.data.access.types import AccessPolicy, DataStatus, DataUnavailableError


class _StubQuery:
    def history(self, request):  # pragma: no cover
        raise NotImplementedError


def _make_dao(engine) -> UnifiedDAO:
    repo = SQLDatasetRepository(engine)
    svc = DatasetService(repo)
    return UnifiedDAO(lambda: DAOComponents(query=_StubQuery(), datasets=svc))


def test_backtest_dataset_load_requires_knowledge_cutoff() -> None:
    engine = create_engine("sqlite:///:memory:")
    repo = SQLDatasetRepository(engine)
    req = DatasetRequest(
        dataset_id="free.sec_edgar.facts",
        filters={"ticker": "AAPL"},
        policy=AccessPolicy.BACKTEST,
    )
    with pytest.raises(DataUnavailableError, match="BACKTEST_SNAPSHOT_REQUIRED"):
        repo.load(req)


def test_sec_edgar_facts_filters_by_filed_date_not_period_end() -> None:
    engine = create_engine("sqlite:///:memory:")
    ensure_sec_edgar_tables(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO sec_edgar_facts
                (cik, ticker, concept, taxonomy, tag, unit, period_end, fiscal_year,
                 fiscal_period, form_type, filed_date, value, source, ingested_at)
                VALUES
                ('0000320193', 'AAPL', 'Revenues', 'us-gaap', 'Revenues', 'USD',
                 '2024-12-31', 2024, 'Q4', '10-Q', '2025-01-31', 124300.0,
                 'sec_edgar', '2025-02-01 00:00:00')
                """
            )
        )
    repo = SQLDatasetRepository(engine)
    pre_filing = repo.load(
        DatasetRequest(
            dataset_id="free.sec_edgar.facts",
            filters={"ticker": "AAPL", "start_date": "2024-01-01", "end_date": "2025-12-31"},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 1, 15, 22, 0, tzinfo=timezone.utc),
        )
    )
    post_filing = repo.load(
        DatasetRequest(
            dataset_id="free.sec_edgar.facts",
            filters={"ticker": "AAPL", "start_date": "2024-01-01", "end_date": "2025-12-31"},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 2, 1, 22, 0, tzinfo=timezone.utc),
        )
    )
    assert len(pre_filing) == 0
    assert len(post_filing) == 1
    assert post_filing.attrs.get("pit_grading") == 1
    assert post_filing.attrs.get("data_status") == DataStatus.VALID.value


def test_cftc_cot_applies_3_bday_release_lag_and_tags_degraded_in_backtest() -> None:
    engine = create_engine("sqlite:///:memory:")
    ensure_cftc_cot_tables(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO cftc_cot_reports
                (report_type, contract_code, contract_name, asset_class, report_date,
                 open_interest, asset_mgr_long, asset_mgr_short, lev_money_long,
                 lev_money_short, dealer_long, dealer_short, noncomm_long,
                 noncomm_short, source, ingested_at)
                VALUES
                ('TFF', '099741', 'EURO FX', 'fx', '2025-02-04', 500000,
                 1, 1, 1, 1, 1, 1, 100, 50, 'cftc', '2025-02-08 00:00:00')
                """
            )
        )
    svc = DatasetService(SQLDatasetRepository(engine))
    # Tuesday 2025-02-04 COT is NOT publicly released until Friday 2025-02-07 15:30 ET!
    thu = svc.load(
        DatasetRequest(
            dataset_id="free.cftc_cot.history",
            filters={"contract_code": "099741", "start_date": "2025-01-01", "end_date": "2025-03-01"},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 2, 6, 22, 0, tzinfo=timezone.utc),
        )
    )
    sat = svc.load(
        DatasetRequest(
            dataset_id="free.cftc_cot.history",
            filters={"contract_code": "099741", "start_date": "2025-01-01", "end_date": "2025-03-01"},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 2, 8, 12, 0, tzinfo=timezone.utc),
        )
    )
    assert thu.data is None or len(thu.data) == 0
    assert sat.status == DataStatus.DEGRADED
    assert sat.data is not None and len(sat.data) == 1
    assert sat.data.attrs.get("pit_grading") == 2
    assert any(w.code == "REVISED_PROXY_LAG_SHIFTED" for w in sat.warnings)


def test_event_releases_strips_revisions_and_filters_release_date() -> None:
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE macro_event_releases (
                    event_name TEXT NOT NULL,
                    release_date DATE NOT NULL,
                    actual_pit REAL,
                    actual_revised REAL,
                    survey REAL,
                    whisper REAL,
                    preliminary_revision REAL,
                    final_revision REAL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO macro_event_releases
                (event_name, release_date, actual_pit, actual_revised, survey, whisper,
                 preliminary_revision, final_revision)
                VALUES
                ('US CPI MoM', '2025-01-15', 0.3, 0.4, 0.3, 0.32, 0.35, 0.4),
                ('US CPI MoM', '2025-02-12', 0.5, 0.5, 0.4, 0.41, 0.5, 0.5)
                """
            )
        )
    repo = SQLDatasetRepository(engine)
    df = repo.load(
        DatasetRequest(
            dataset_id="macro.event_releases.history",
            filters={"event_name": "US CPI MoM", "start_date": "2025-01-01"},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 1, 20, 12, 0, tzinfo=timezone.utc),
        )
    )
    assert len(df) == 1
    assert str(df.iloc[0]["release_date"])[:10] == "2025-01-15"
    assert float(df.iloc[0]["actual_pit"]) == pytest.approx(0.3)
    assert float(df.iloc[0]["survey"]) == pytest.approx(0.3)
    assert float(df.iloc[0]["whisper"]) == pytest.approx(0.32)
    for col in ("actual_revised", "preliminary_revision", "final_revision"):
        assert pd.isna(df.iloc[0][col])
    assert df.attrs.get("pit_grading") == 1
    assert df.attrs.get("data_status") == DataStatus.VALID.value


def test_fred_history_prefers_pit_vintages_and_falls_back_to_lag_proxy() -> None:
    engine = create_engine("sqlite:///:memory:")
    ensure_fred_tables(engine)
    ensure_pit_vintages_table(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO fred_series_data
                (series_id, series_name, category, frequency, report_date, metric_value,
                 unit, source, ingested_at)
                VALUES
                ('PAYEMS', 'US Payrolls', 'labor', 'monthly', '2024-12-31', 256.0,
                 'thousands', 'fred', '2025-02-10 00:00:00'),
                ('DGS10', '10Y Yield', 'rates', 'daily', '2025-01-10', 4.75,
                 'pct', 'fred', '2025-01-12 00:00:00'),
                ('DGS10', '10Y Yield', 'rates', 'daily', '2025-01-14', 4.80,
                 'pct', 'fred', '2025-01-16 00:00:00')
                """
            )
        )
    record_pit_vintages(
        engine,
        [
            {
                "dataset_id": "free.fred",
                "series_id": "PAYEMS",
                "period_end": date(2024, 12, 31),
                "real_date": date(2025, 1, 10),
                "available_at": datetime(2025, 1, 10, 13, 30, tzinfo=timezone.utc),
                "vintage_id": "alfred_2025-01-10",
                "value": 250.0,
                "grading": 1,
                "source": "alfred",
            },
            {
                "dataset_id": "free.fred",
                "series_id": "PAYEMS",
                "period_end": date(2024, 12, 31),
                "real_date": date(2025, 2, 7),
                "available_at": datetime(2025, 2, 7, 13, 30, tzinfo=timezone.utc),
                "vintage_id": "alfred_2025-02-07",
                "value": 256.0,
                "grading": 1,
                "source": "alfred",
            },
        ],
    )
    svc = DatasetService(SQLDatasetRepository(engine))
    pit_res = svc.load(
        DatasetRequest(
            dataset_id="free.fred.history",
            filters={"series_id": "PAYEMS"},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 1, 15, 12, 0, tzinfo=timezone.utc),
        )
    )
    assert pit_res.status == DataStatus.VALID
    assert pit_res.data is not None and len(pit_res.data) == 1
    assert float(pit_res.data.iloc[0]["metric_value"]) == pytest.approx(250.0)
    assert int(pit_res.data.iloc[0]["grading"]) == 1
    assert pit_res.data.attrs.get("pit_grading") == 1

    # DGS10 has no pit_vintages rows -> falls back to 1-bday 08:30 ET lag-shifted proxy
    # At 2025-01-14 14:00 UTC: 2025-01-10 + 1 bday = 2025-01-13 08:30 ET (visible),
    # whereas 2025-01-14 + 1 bday = 2025-01-15 08:30 ET (blocked).
    proxy_res = svc.load(
        DatasetRequest(
            dataset_id="free.fred.history",
            filters={"series_id": "DGS10"},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 1, 14, 14, 0, tzinfo=timezone.utc),
        )
    )
    assert proxy_res.status == DataStatus.DEGRADED
    assert proxy_res.data is not None and len(proxy_res.data) == 1
    assert float(proxy_res.data.iloc[0]["metric_value"]) == pytest.approx(4.75)
    assert proxy_res.data.attrs.get("pit_grading") == 2
    assert any(w.code == "REVISED_PROXY_LAG_SHIFTED" for w in proxy_res.warnings)


def test_fred_history_category_query_without_series_id_uses_pit_vintages() -> None:
    engine = create_engine("sqlite:///:memory:")
    ensure_fred_tables(engine)
    ensure_pit_vintages_table(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO fred_series_data "
                "(series_id, series_name, category, frequency, report_date, metric_value, unit, source, ingested_at) "
                "VALUES ('PAYEMS', 'US Payrolls', 'labor', 'monthly', '2024-12-31', 256.0, 'thousands', 'fred', '2025-02-10 00:00:00')"
            )
        )
    record_pit_vintages(
        engine,
        [
            {"dataset_id": "free.fred", "series_id": "PAYEMS", "period_end": date(2024, 12, 31),
             "real_date": date(2025, 1, 10), "available_at": datetime(2025, 1, 10, 13, 30, tzinfo=timezone.utc),
             "vintage_id": "alfred_2025-01-10", "value": 250.0, "grading": 1, "source": "alfred"},
            {"dataset_id": "free.fred", "series_id": "PAYEMS", "period_end": date(2024, 12, 31),
             "real_date": date(2025, 2, 7), "available_at": datetime(2025, 2, 7, 13, 30, tzinfo=timezone.utc),
             "vintage_id": "alfred_2025-02-07", "value": 256.0, "grading": 1, "source": "alfred"},
        ],
    )
    svc = DatasetService(SQLDatasetRepository(engine))
    res = svc.load(
        DatasetRequest(
            dataset_id="free.fred.history",
            filters={"category": "labor"},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 1, 15, 12, 0, tzinfo=timezone.utc),
        )
    )
    assert res.status == DataStatus.VALID
    assert res.data is not None and len(res.data) == 1
    assert res.data.iloc[0]["series_id"] == "PAYEMS"
    assert float(res.data.iloc[0]["metric_value"]) == pytest.approx(250.0)
    assert int(res.data.iloc[0]["grading"]) == 1


def test_uncontracted_macro_table_fails_closed() -> None:
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE bok_bop_current_account (
                    report_date DATE NOT NULL,
                    period TEXT,
                    fiscal_year INTEGER,
                    ca_balance_usd_mn REAL,
                    semiconductor_usd_mn REAL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO bok_bop_current_account VALUES
                ('2025-01-31', '2025-01', 2025, 2940.0, 1200.0)
                """
            )
        )
    repo = SQLDatasetRepository(engine)
    req = DatasetRequest(
        dataset_id="bop.korea.current_account",
        policy=AccessPolicy.BACKTEST,
        knowledge_cutoff=datetime(2025, 3, 1, 0, 0, tzinfo=timezone.utc),
    )
    with pytest.raises(DataUnavailableError, match="PIT_UNCONTRACTED_SERIES"):
        repo.load(req)

    res = DatasetService(repo).load(req)
    assert res.status == DataStatus.UNAVAILABLE
    assert res.data is None
    assert any(w.code == "PIT_UNCONTRACTED_SERIES" for w in res.warnings)


def test_facade_free_fred_history_and_snapshot_context_propagate_pit() -> None:
    engine = create_engine("sqlite:///:memory:")
    ensure_fred_tables(engine)
    ensure_cftc_cot_tables(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO fred_series_data
                (series_id, series_name, category, frequency, report_date, metric_value,
                 unit, source, ingested_at)
                VALUES
                ('UNRATE', 'Unemployment', 'labor', 'monthly', '2025-01-31', 4.0,
                 'pct', 'fred', '2025-02-10 00:00:00')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO cftc_cot_reports
                (report_type, contract_code, contract_name, asset_class, report_date,
                 open_interest, source, ingested_at)
                VALUES
                ('TFF', '099741', 'EURO FX', 'fx', '2025-02-04', 500000,
                 'cftc', '2025-02-08 00:00:00')
                """
            )
        )
    dao = _make_dao(engine)
    fred_res = dao.free.fred_history(
        series_id="UNRATE",
        policy=AccessPolicy.BACKTEST,
        knowledge_cutoff=datetime(2025, 2, 5, 18, 0, tzinfo=timezone.utc),
    )
    assert fred_res.status == DataStatus.DEGRADED
    assert fred_res.data is not None and len(fred_res.data) == 1
    assert any(w.code == "REVISED_PROXY_LAG_SHIFTED" for w in fred_res.warnings)

    with snapshot_context(
        policy=AccessPolicy.BACKTEST,
        knowledge_cutoff=datetime(2025, 2, 8, 12, 0, tzinfo=timezone.utc),
    ):
        cot_res = dao.datasets.load(
            "free.cftc_cot.history",
            filters={"contract_code": "099741"},
        )
    assert cot_res.status == DataStatus.DEGRADED
    assert cot_res.data is not None and len(cot_res.data) == 1
    assert any(w.code == "REVISED_PROXY_LAG_SHIFTED" for w in cot_res.warnings)


def test_market_series_date_cutoff_and_snapshot_id_resolution(tmp_path: Path) -> None:
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE fx_forwards (
                    pair TEXT NOT NULL,
                    quote_date DATE NOT NULL,
                    tenor TEXT NOT NULL,
                    fwd_points REAL,
                    outright REAL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO fx_forwards VALUES
                ('EURUSD', '2025-01-10', '1M', 15.0, 1.0315),
                ('EURUSD', '2025-01-20', '1M', 16.0, 1.0416)
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE dataset_snapshots (
                    snapshot_id TEXT PRIMARY KEY,
                    dataset_id TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    contract_version INTEGER NOT NULL,
                    snapshot_uri TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    created_at TIMESTAMP NOT NULL,
                    row_count INTEGER NOT NULL,
                    minimum_datetime TIMESTAMP NOT NULL,
                    maximum_datetime TIMESTAMP NOT NULL
                )
                """
            )
        )
    snap_id = "a" * 64
    manifest = SnapshotManifest(
        snapshot_id=snap_id,
        dataset_id="fx_forwards.history",
        dataset_version="v1",
        contract_version=1,
        path=tmp_path / "snap.parquet",
        content_hash="b" * 64,
        created_at=datetime(2025, 1, 15, 22, 0, tzinfo=timezone.utc),
        row_count=1,
        minimum_datetime=datetime(2025, 1, 10, 0, 0, tzinfo=timezone.utc),
        maximum_datetime=datetime(2025, 1, 10, 0, 0, tzinfo=timezone.utc),
    )
    SQLAlchemySnapshotManifestRepository(engine).publish(manifest)
    repo = SQLDatasetRepository(engine)

    backtest_df = repo.load(
        DatasetRequest(
            dataset_id="fx_forwards.history",
            filters={"pair": "EURUSD", "start_date": "2025-01-01"},
            policy=AccessPolicy.BACKTEST,
            snapshot_id=snap_id,
        )
    )
    interactive_df = repo.load(
        DatasetRequest(
            dataset_id="fx_forwards.history",
            filters={"pair": "EURUSD", "start_date": "2025-01-01"},
            policy=AccessPolicy.INTERACTIVE,
        )
    )
    assert len(backtest_df) == 1
    assert str(backtest_df.iloc[0]["quote_date"])[:10] == "2025-01-10"
    assert len(interactive_df) == 2


def test_vintaged_fred_series_does_not_leak_before_first_release() -> None:
    engine = create_engine("sqlite:///:memory:")
    ensure_fred_tables(engine)
    ensure_pit_vintages_table(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO fred_series_data
                (series_id, series_name, category, frequency, report_date, metric_value,
                 unit, source, ingested_at)
                VALUES
                ('PAYEMS', 'US Payrolls', 'labor', 'monthly', '2024-12-31', 256.0,
                 'thousands', 'fred', '2025-02-10 00:00:00')
                """
            )
        )
    record_pit_vintages(
        engine,
        [
            {
                "dataset_id": "free.fred",
                "series_id": "PAYEMS",
                "period_end": date(2024, 12, 31),
                "real_date": date(2025, 1, 10),
                "available_at": datetime(2025, 1, 10, 13, 30, tzinfo=timezone.utc),
                "vintage_id": "alfred_2025-01-10",
                "value": 250.0,
                "grading": 1,
                "source": "alfred",
            },
        ],
    )
    repo = SQLDatasetRepository(engine)
    # 5 days before first authentic release (2025-01-10): MUST return empty, never 256.0 from fred_series_data!
    pre_release = repo.load(
        DatasetRequest(
            dataset_id="free.fred.history",
            filters={"series_id": "PAYEMS"},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 1, 5, 12, 0, tzinfo=timezone.utc),
        )
    )
    assert len(pre_release) == 0
    assert pre_release.attrs.get("pit_grading") == 1
    assert pre_release.attrs.get("data_status") == DataStatus.VALID.value


def test_probe_and_summary_queries_exclude_post_cutoff_rows() -> None:
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE fx_forwards (
                    pair TEXT NOT NULL, quote_date DATE NOT NULL,
                    tenor TEXT NOT NULL, fwd_points REAL, outright REAL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO fx_forwards VALUES
                ('EURUSD', '2025-01-10', '1M', 15.0, 1.0315),
                ('EURUSD', '2025-02-20', '1M', 16.0, 1.0416),
                ('USDJPY', '2025-02-25', '1M', -20.0, 150.0)
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE daily_prices (
                    symbol TEXT NOT NULL, trade_date DATE NOT NULL,
                    open_price REAL, high_price REAL, low_price REAL,
                    close_price REAL, volume REAL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO daily_prices VALUES
                ('SPX', '2025-01-10', 5800, 5850, 5790, 5820, 1000),
                ('SPX', '2025-02-20', 6000, 6050, 5990, 6020, 1000),
                ('NDX', '2025-02-21', 21000, 21100, 20900, 21050, 1000)
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE curve_objects (
                    curve_id INTEGER, curve_key TEXT, currency TEXT,
                    curve_type TEXT, as_of_date DATE, source TEXT,
                    bbg_ticker TEXT, tenor_rates TEXT
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO curve_objects VALUES
                (1, 'USD_OIS', 'USD', 'OIS', '2025-01-10', 'bbg', 'YCSW', '{}'),
                (1, 'USD_OIS', 'USD', 'OIS', '2025-02-20', 'bbg', 'YCSW', '{}'),
                (2, 'EUR_OIS', 'EUR', 'OIS', '2025-02-22', 'bbg', 'YCSW2', '{}')
                """
            )
        )
    repo = SQLDatasetRepository(engine)
    cutoff = datetime(2025, 1, 15, 22, 0, tzinfo=timezone.utc)

    rec_df = repo.load(
        DatasetRequest("fx_forwards.records", policy=AccessPolicy.BACKTEST, knowledge_cutoff=cutoff)
    )
    assert len(rec_df) == 1
    assert rec_df.iloc[0]["pair"] == "EURUSD"
    assert int(rec_df.iloc[0]["snapshots"]) == 1
    assert str(rec_df.iloc[0]["latest_date"])[:10] == "2025-01-10"

    probe_df = repo.load(
        DatasetRequest("market.daily_prices.probe", policy=AccessPolicy.BACKTEST, knowledge_cutoff=cutoff)
    )
    assert int(probe_df.iloc[0]["row_count"]) == 1
    assert int(probe_df.iloc[0]["symbol_count"]) == 1
    assert str(probe_df.iloc[0]["latest_date"])[:10] == "2025-01-10"

    curves_df = repo.load(
        DatasetRequest("curves.keys", policy=AccessPolicy.BACKTEST, knowledge_cutoff=cutoff)
    )
    assert len(curves_df) == 1
    assert curves_df.iloc[0]["curve_key"] == "USD_OIS"
    assert int(curves_df.iloc[0]["snapshots"]) == 1


def test_latest_queries_return_as_of_latest_when_future_rows_exist() -> None:
    engine = create_engine("sqlite:///:memory:")
    ensure_cftc_cot_tables(engine)
    ensure_fred_tables(engine)
    ensure_pit_vintages_table(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO cftc_cot_reports
                (report_type, contract_code, contract_name, asset_class, report_date,
                 open_interest, source, ingested_at)
                VALUES
                ('TFF', '099741', 'EURO FX', 'fx', '2025-01-28', 480000, 'cftc', '2025-02-01 00:00:00'),
                ('TFF', '099741', 'EURO FX', 'fx', '2025-02-04', 500000, 'cftc', '2025-02-08 00:00:00'),
                ('TFF', '099741', 'EURO FX', 'fx', '2025-03-04', 550000, 'cftc', '2025-03-08 00:00:00')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO fred_series_data
                (series_id, series_name, category, frequency, report_date, metric_value,
                 unit, source, ingested_at)
                VALUES
                ('DGS10', '10Y Yield', 'rates', 'daily', '2025-01-10', 4.75, 'pct', 'fred', '2025-01-12 00:00:00'),
                ('DGS10', '10Y Yield', 'rates', 'daily', '2025-03-10', 4.20, 'pct', 'fred', '2025-03-12 00:00:00')
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE fx_forwards (
                    pair TEXT NOT NULL, quote_date DATE NOT NULL,
                    tenor TEXT NOT NULL, fwd_points REAL, outright REAL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO fx_forwards VALUES
                ('EURUSD', '2025-01-10', '1M', 15.0, 1.0315),
                ('EURUSD', '2025-03-10', '1M', 22.0, 1.0850)
                """
            )
        )
    record_pit_vintages(
        engine,
        [
            {
                "dataset_id": "free.fred",
                "series_id": "PAYEMS",
                "period_end": date(2024, 12, 31),
                "real_date": date(2025, 1, 10),
                "available_at": datetime(2025, 1, 10, 13, 30, tzinfo=timezone.utc),
                "vintage_id": "alfred_2025-01-10",
                "value": 250.0,
                "grading": 1,
                "source": "alfred",
            },
            {
                "dataset_id": "free.fred",
                "series_id": "PAYEMS",
                "period_end": date(2025, 2, 28),
                "real_date": date(2025, 3, 7),
                "available_at": datetime(2025, 3, 7, 13, 30, tzinfo=timezone.utc),
                "vintage_id": "alfred_2025-03-07",
                "value": 310.0,
                "grading": 1,
                "source": "alfred",
            },
        ],
    )
    svc = DatasetService(SQLDatasetRepository(engine))

    # On Thu 2025-02-06, 2025-02-04 COT is not released yet and 2025-03-04 is future -> must return 2025-01-28!
    cot_res = svc.load(
        DatasetRequest(
            "free.cftc_cot.latest",
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 2, 6, 22, 0, tzinfo=timezone.utc),
        )
    )
    assert cot_res.status == DataStatus.DEGRADED
    assert cot_res.data is not None and len(cot_res.data) == 1
    assert str(cot_res.data.iloc[0]["report_date"])[:10] == "2025-01-28"
    assert any(w.code == "REVISED_PROXY_LAG_SHIFTED" for w in cot_res.warnings)

    fred_res = svc.load(
        DatasetRequest(
            "free.fred.latest",
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 1, 15, 22, 0, tzinfo=timezone.utc),
        )
    )
    assert fred_res.status == DataStatus.DEGRADED
    assert fred_res.data is not None
    by_sid = {r["series_id"]: float(r["metric_value"]) for _, r in fred_res.data.iterrows()}
    assert by_sid == {"PAYEMS": 250.0, "DGS10": 4.75}

    fwd_res = svc.load(
        DatasetRequest(
            "fx_forwards.latest_all",
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 1, 15, 22, 0, tzinfo=timezone.utc),
        )
    )
    assert fwd_res.status == DataStatus.VALID
    assert fwd_res.data is not None and len(fwd_res.data) == 1
    assert str(fwd_res.data.iloc[0]["quote_date"])[:10] == "2025-01-10"


def test_sec_edgar_facts_excludes_null_filed_date() -> None:
    engine = create_engine("sqlite:///:memory:")
    ensure_sec_edgar_tables(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO sec_edgar_facts
                (cik, ticker, concept, taxonomy, tag, unit, period_end, fiscal_year,
                 fiscal_period, form_type, filed_date, value, source, ingested_at)
                VALUES
                ('0000320193', 'AAPL', 'Revenues', 'us-gaap', 'Revenues', 'USD',
                 '2024-09-30', 2024, 'Q3', '10-Q', NULL, 95000.0,
                 'sec_edgar', '2025-02-01 00:00:00')
                """
            )
        )
    repo = SQLDatasetRepository(engine)
    df = repo.load(
        DatasetRequest(
            "free.sec_edgar.facts",
            filters={"ticker": "AAPL"},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 2, 1, 22, 0, tzinfo=timezone.utc),
        )
    )
    assert len(df) == 0


def test_fake_snapshot_id_raises_backtest_snapshot_required() -> None:
    engine = create_engine("sqlite:///:memory:")
    repo = SQLDatasetRepository(engine)
    req = DatasetRequest(
        dataset_id="free.sec_edgar.facts",
        filters={"ticker": "AAPL"},
        policy=AccessPolicy.BACKTEST,
        snapshot_id="fake",
    )
    with pytest.raises(DataUnavailableError, match="BACKTEST_SNAPSHOT_REQUIRED"):
        repo.load(req)


def test_facade_suppresses_dispatcher_and_admin_refresh_under_backtest(monkeypatch) -> None:
    from src.data.access import dispatcher as dispatcher_mod

    engine = create_engine("sqlite:///:memory:")
    ensure_cftc_cot_tables(engine)
    dispatch_calls: list[str] = []
    admin_calls: list[str] = []

    def _forbid_dispatch(dataset_id: str, force: bool = False):
        dispatch_calls.append(dataset_id)
        raise AssertionError("ingestion_dispatcher.dispatch must not be called in BACKTEST")

    class _StubAdmin:
        def refresh(self, request=None, *, dataset_id=None, symbols=(), force=False):
            admin_calls.append(str(dataset_id))
            raise AssertionError("admin.refresh must not be called in BACKTEST")

    monkeypatch.setattr(dispatcher_mod.ingestion_dispatcher, "dispatch", _forbid_dispatch)
    repo = SQLDatasetRepository(engine)
    svc = DatasetService(repo)
    dao = UnifiedDAO(lambda: DAOComponents(query=_StubQuery(), datasets=svc, admin=_StubAdmin()))

    res = dao.free.cftc_cot_history(
        contract_code="099741",
        policy=AccessPolicy.BACKTEST,
        knowledge_cutoff=datetime(2025, 2, 6, 22, 0, tzinfo=timezone.utc),
    )
    assert res.status == DataStatus.UNAVAILABLE
    assert dispatch_calls == []
    assert admin_calls == []

