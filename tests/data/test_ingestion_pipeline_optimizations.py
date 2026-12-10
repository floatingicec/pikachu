"""Unit tests for data ingestion pipeline optimizations."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import json
from pathlib import Path
import threading
import time

import pandas as pd

from src.data.access.contracts import DatasetRegistry
from src.data.access.curve_snapshots import CurveSnapshotRefreshService
from src.data.access.facade import DAOComponents, UnifiedDAO
from src.data.access.providers.base import ProviderBatch
from src.data.access.quality import AlertManager, InMemoryIssueStore, QualityEngine
from src.data.access.query import QueryCoordinator
from src.data.access.requests import HistoryRequest, RefreshRequest
from src.data.access.storage.base import RawWriteReceipt
from src.data.access.storage.mariadb import MariaDBMarketStore
from src.data.access.types import DataStatus, DatasetPublishResult
from src.data.access.watchdog import ProactiveDataWatchdog


def _make_coordinator(store, provider):
    class _Raw:
        def write_batch(self, batch):
            return RawWriteReceipt(
                path="mem://raw.parquet", content_hash="a" * 64,
                provider=batch.provider, dataset_id="market.daily_prices",
                request_id=batch.request_id, received_at=batch.received_at,
                row_count=len(batch.frame),
            )

    reg = DatasetRegistry.from_directory(Path("config/data_contracts"))
    return QueryCoordinator(
        registry=reg,
        providers={"bloomberg": provider},
        canonical_store=store,
        raw_store=_Raw(),
        quality_engine=QualityEngine(),
        alerts=AlertManager(InMemoryIssueStore()),
        calendar=lambda req, _c: {s: pd.bdate_range(req.start, req.end) for s in req.symbols},
        clock=lambda: datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc),
    )


def test_mariadb_read_rows_sql_uses_direct_scan_on_mariadb_and_dedup_on_sqlite():
    maria_sql = MariaDBMarketStore._build_read_rows_sql(
        "mysql", "daily_prices", ":symbol_0", ":field_0"
    )
    assert "JOIN (" not in maria_sql
    assert "GROUP BY" not in maria_sql
    assert "FROM daily_prices dp WHERE dp.symbol IN (:symbol_0)" in maria_sql

    sqlite_sql = MariaDBMarketStore._build_read_rows_sql(
        "sqlite", "daily_prices", ":symbol_0", ":field_0"
    )
    assert "MAX(rowid)" in sqlite_sql
    assert "GROUP BY symbol, trade_date, field" in sqlite_sql


def test_watchdog_gap_scan_sql_uses_distinct_date_on_mariadb():
    maria_sql, maria_params = ProactiveDataWatchdog._build_gap_scan_query(
        "mysql", ":s_0", date(2026, 11, 1), date(2026, 12, 4)
    )
    assert "SELECT DISTINCT symbol, trade_date AS obs_date" in maria_sql
    assert "DATE(" not in maria_sql
    assert "GROUP BY" not in maria_sql
    assert maria_params == {"start_dt": date(2026, 11, 1), "end_dt": date(2026, 12, 4)}

    sqlite_sql, sqlite_params = ProactiveDataWatchdog._build_gap_scan_query(
        "sqlite", ":s_0", date(2026, 11, 1), date(2026, 12, 4)
    )
    assert "DATE(trade_date)" in sqlite_sql
    assert "GROUP BY" in sqlite_sql
    assert sqlite_params["start_ts"] == "2026-11-01"


def test_stale_gap_bucketing_prevents_long_gap_amplification():
    avail = {
        "SHORT1": {"delta_start": date(2026, 12, 2), "delta_end": date(2026, 12, 4)},
        "SHORT2": {"delta_start": date(2026, 12, 3), "delta_end": date(2026, 12, 4)},
        "LONG1": {"delta_start": date(2025, 1, 1), "delta_end": date(2026, 12, 4)},
    }
    buckets = QueryCoordinator._bucket_stale_symbols(
        ["SHORT1", "SHORT2", "LONG1"], avail, date(2024, 1, 1)
    )
    assert buckets == [
        (("SHORT1", "SHORT2"), date(2026, 12, 2), date(2026, 12, 4)),
        (("LONG1",), date(2025, 1, 1), date(2026, 12, 4)),
    ]


def test_ensure_history_skips_redundant_db_reads_and_coalesces_concurrent_flights():
    calls = {"read_history": 0, "provider": 0}
    started = threading.Event()
    release = threading.Event()

    class _Store:
        def symbol_coverage(self, symbols, **_kw):
            return {s: {"available": False, "row_count": 0, "min_date": None, "max_date": None} for s in symbols}

        def read_history(self, _req):
            calls["read_history"] += 1
            return None

        def publish_version(self, batch):
            return batch

    class _Provider:
        def fetch_history(self, req):
            calls["provider"] += 1
            started.set()
            release.wait(timeout=2.0)
            frame = pd.DataFrame(
                [{"symbol": s, "trade_date": req.end, "close_price": 100.0} for s in req.symbols]
            )
            return ProviderBatch(
                request_id="req1", provider="bloomberg", request=req, frame=frame,
                received_at=datetime(2026, 12, 4, tzinfo=timezone.utc),
                provider_timestamp=None,
            )

    coord = _make_coordinator(_Store(), _Provider())
    req = HistoryRequest(symbols=("SPX Index",), start=date(2026, 12, 1), end=date(2026, 12, 4))

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(coord.ensure_history, req)
        assert started.wait(timeout=2.0)
        f2 = pool.submit(coord.ensure_history, req)
        time.sleep(0.05)
        release.set()
        r1, r2 = f1.result(timeout=3.0), f2.result(timeout=3.0)

    assert r1.status is DataStatus.VALID and r2.status is DataStatus.VALID
    assert calls["provider"] == 1
    assert calls["read_history"] == 0


def test_latest_quotes_uses_fast_sql_path_when_all_symbols_fresh():
    calls = {"read_latest_quotes": 0, "read_history": 0, "provider": 0}

    class _Store:
        def symbol_coverage(self, symbols, **_kw):
            return {
                s: {"available": True, "row_count": 10, "min_date": date(2026, 11, 1), "max_date": date(2026, 12, 4)}
                for s in symbols
            }

        def read_latest_quotes(self, symbols, **_kw):
            calls["read_latest_quotes"] += 1
            return {s: {"value": 1.085, "trade_date": date(2026, 12, 4)} for s in symbols}

        def read_history(self, _req):
            calls["read_history"] += 1
            return None

    class _Provider:
        def fetch_history(self, _req):
            calls["provider"] += 1
            raise AssertionError("Provider should not be called on fresh fast path")

    coord = _make_coordinator(_Store(), _Provider())
    dao = UnifiedDAO(lambda: DAOComponents(query=coord))
    res = dao.market.latest_quotes(["EURUSD Curncy"], as_of=date(2026, 12, 4))
    assert res.status is DataStatus.VALID
    assert res.source == "canonical_db"
    assert res.data == {"EURUSD Curncy": 1.085}
    assert calls == {"read_latest_quotes": 1, "read_history": 0, "provider": 0}


def test_curve_snapshot_refresh_batches_tenor_and_ycsw_fetches(tmp_path):
    reg_path = tmp_path / "curve_registry.json"
    reg_path.write_text(
        json.dumps(
            {
                "curves": {
                    "C1": {"curve_id": 1, "currency": "USD", "type": "GOVT", "preload": True,
                           "tenor_tickers": {"2Y": "USGG2YR Index", "10Y": "USGG10YR Index"}},
                    "C2": {"curve_id": 2, "currency": "USD", "type": "GOVT2", "preload": True,
                           "tenor_tickers": {"10Y": "USGG10YR Index", "30Y": "USGG30YR Index"}},
                    "Y1": {"curve_id": 10, "currency": "EUR", "type": "IRS", "preload": True,
                           "bbg_ticker": "YCSW0001 Index"},
                    "Y2": {"curve_id": 11, "currency": "GBP", "type": "IRS", "preload": True,
                           "bbg_ticker": "YCSW0002 Index"},
                }
            }
        ),
        encoding="utf-8",
    )
    calls = {"tenors": 0, "ycsw_batch": 0, "ycsw_single": 0}
    published = {}

    class _Provider:
        def fetch_tenors_snapshot(self, tenor_map):
            calls["tenors"] += 1
            return {k: 4.0 + i * 0.1 for i, k in enumerate(tenor_map)}

        def fetch_curve_snapshots_batch(self, tickers):
            calls["ycsw_batch"] += 1
            return {"YCSW0001 Index": {"1Y": 3.1}}

        def fetch_curve_snapshot(self, ticker):
            calls["ycsw_single"] += 1
            assert ticker == "YCSW0002 Index"
            return {"1Y": 4.2}

    def publish(req):
        published[req.curve_key] = dict(req.tenor_rates)
        return DatasetPublishResult(
            dataset_id="curves.snapshots", natural_key={"curve_key": req.curve_key},
            published_at=datetime(2026, 12, 4, tzinfo=timezone.utc), records_updated=1,
        )

    svc = CurveSnapshotRefreshService(
        provider=_Provider(), publisher=publish, registry_path=reg_path,
        clock=lambda: datetime(2026, 12, 4, tzinfo=timezone.utc),
    )
    res = svc.refresh(RefreshRequest(dataset_id="curves.snapshots", force=True))
    assert res.status == "COMPLETED"
    assert res.records_updated == 4
    assert calls == {"tenors": 1, "ycsw_batch": 1, "ycsw_single": 1}
    assert set(published.keys()) == {"C1", "C2", "Y1", "Y2"}
    assert set(published["C1"].keys()) == {"2Y", "10Y"}
    assert set(published["C2"].keys()) == {"10Y", "30Y"}
