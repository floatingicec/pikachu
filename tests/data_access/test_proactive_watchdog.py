"""TDD tests for ProactiveDataWatchdog gap scanning, holiday awareness, and healing."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text

from src.data.access.contracts import DatasetRegistry
from src.data.access.quality import AlertManager
from src.data.access.quality.sql_alerts import SQLIssueStore
from src.data.access.requests import HistoryRequest
from src.data.access.types import DataLineage, DataResult, DataStatus
from src.data.access.watchdog import ProactiveDataWatchdog


def _seed_sqlite_prices(engine, rows: list[tuple[str, str, float]]) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS daily_prices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    field TEXT NOT NULL,
                    trade_date DATETIME NOT NULL,
                    open_price REAL,
                    high_price REAL,
                    low_price REAL,
                    close_price REAL,
                    sett_price REAL,
                    volume REAL
                )
                """
            )
        )
        for sym, dt_str, close_val in rows:
            conn.execute(
                text(
                    """
                    INSERT INTO daily_prices (symbol, field, trade_date, open_price, high_price, low_price, close_price, volume)
                    VALUES (:s, 'value', :d, :c, :c, :c, :c, 1000)
                    """
                ),
                {"s": sym, "d": dt_str, "c": close_val},
            )


class _StubHealingCoordinator:
    """Stub coordinator that heals EURUSD Curncy into SQLite and fails BAD Index."""

    def __init__(self, engine):
        self._engine = engine
        self.calls: list[HistoryRequest] = []

    def _forced_history_refresh(self, request: HistoryRequest, started_at: datetime) -> DataResult[pd.DataFrame]:
        self.calls.append(request)
        healed_rows: list[tuple[str, str, float]] = []
        dates = pd.bdate_range(start=request.start, end=request.end)
        for sym in request.symbols:
            if sym == "EURUSD Curncy":
                for d in dates:
                    healed_rows.append((sym, d.strftime("%Y-%m-%d"), 1.055))
        if healed_rows:
            _seed_sqlite_prices(self._engine, healed_rows)
            df = pd.DataFrame({"EURUSD Curncy": [1.055] * len(dates)}, index=dates)
            return DataResult(
                data=df,
                status=DataStatus.VALID,
                source="public_market",
                as_of=started_at,
                retrieved_at=started_at,
                coverage=1.0,
                freshness_seconds=0.0,
                lineage=(
                    DataLineage(
                        dataset_id="market.daily_prices",
                        dataset_version="v-healed",
                        contract_version=1,
                        source="public_market",
                        available_at=started_at,
                        raw_uri="mem://raw",
                        content_hash="abc",
                    ),
                ),
            )
        return DataResult(
            data=None,
            status=DataStatus.UNAVAILABLE,
            source="none",
            as_of=started_at,
            retrieved_at=started_at,
            coverage=0.0,
            freshness_seconds=0.0,
        )


def test_watchdog_ignores_holidays_heals_real_gaps_and_records_unhealed(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'watchdog.sqlite'}")
    # Window: 2026-11-23 (Mon) .. 2026-11-27 (Fri), with as_of_end = 2026-11-27 (simulating Saturday 2026-11-28)
    # 2026-11-26 is US Thanksgiving -> SPX Index only needs Mon, Tue, Wed, Fri (4 days)
    # EURUSD Curncy is missing Tue 2026-11-24 and Wed 2026-11-25 (real 2-day gap)
    # BAD Index is missing Fri 2026-11-27 and cannot be healed by provider
    _seed_sqlite_prices(
        engine,
        [
            ("SPX Index", "2026-11-23", 6000.0),
            ("SPX Index", "2026-11-24", 6010.0),
            ("SPX Index", "2026-11-25", 6020.0),
            ("SPX Index", "2026-11-27", 6030.0),
            ("EURUSD Curncy", "2026-11-23", 1.05),
            ("EURUSD Curncy", "2026-11-26", 1.052),
            ("EURUSD Curncy", "2026-11-27", 1.053),
            ("BAD Index", "2026-11-23", 100.0),
            ("BAD Index", "2026-11-24", 101.0),
            ("BAD Index", "2026-11-25", 102.0),
            ("BAD Index", "2026-11-26", 103.0),
        ],
    )

    now = datetime(2026, 11, 28, 4, 0, tzinfo=timezone.utc)
    alerts = AlertManager(SQLIssueStore(engine), clock=lambda: now)
    registry = DatasetRegistry.from_directory(Path(__file__).resolve().parents[2] / "config" / "data_contracts")
    coordinator = _StubHealingCoordinator(engine)

    watchdog = ProactiveDataWatchdog(
        engine=engine,
        query=coordinator,
        registry=registry,
        alerts=alerts,
        clock=lambda: now,
        tier1_symbols=("SPX Index", "EURUSD Curncy", "BAD Index"),
        lookback_days=4,  # 2026-11-23 .. 2026-11-27
        batch_size=1,
        inter_batch_delay_seconds=0.0,
    )

    gaps = watchdog.scan_gaps(("SPX Index", "EURUSD Curncy", "BAD Index"), as_of_end=date(2026, 11, 27))
    assert "SPX Index" not in gaps, "US Thanksgiving should not be flagged as a gap for SPX Index"
    assert gaps["EURUSD Curncy"] == ("2026-11-24", "2026-11-25")
    assert gaps["BAD Index"] == ("2026-11-27",)

    sweep = watchdog.run_sweep(tier="tier1")
    assert sweep.symbols_scanned == 3
    assert sweep.symbols_gapped == 2
    assert sweep.symbols_healed == 1
    assert sweep.symbols_unhealed == 1
    assert sweep.unhealed_symbols == ("BAD Index",)
    assert sweep.status == "PARTIAL"

    # Open alerts should ONLY contain BAD Index (EURUSD Curncy was healed & resolved)
    open_issues = alerts.report(dataset_id="market.daily_prices", include_resolved=False)
    assert len(open_issues) == 1
    assert open_issues[0].symbols == ("BAD Index",)

    # Status snapshot reflects persisted run history
    st = watchdog.status()
    assert st.last_tier1 is not None
    assert st.last_tier1.run_id == sweep.run_id
    assert st.active_issue_count == 1


def test_admin_service_and_dao_facade_expose_watchdog(tmp_path):
    from src.data.access.admin import AdminService, SQLAdminRepository
    from src.data.access.facade import DAOComponents, UnifiedDAO

    engine = create_engine(f"sqlite:///{tmp_path / 'facade_wd.sqlite'}")
    _seed_sqlite_prices(
        engine,
        [
            ("SPX Index", "2026-11-23", 6000.0),
            ("SPX Index", "2026-11-24", 6010.0),
            ("SPX Index", "2026-11-25", 6020.0),
            ("SPX Index", "2026-11-27", 6030.0),
        ],
    )
    now = datetime(2026, 11, 28, 4, 0, tzinfo=timezone.utc)
    alerts = AlertManager(SQLIssueStore(engine), clock=lambda: now)
    registry = DatasetRegistry.from_directory(Path(__file__).resolve().parents[2] / "config" / "data_contracts")
    coordinator = _StubHealingCoordinator(engine)
    watchdog = ProactiveDataWatchdog(
        engine=engine,
        query=coordinator,
        registry=registry,
        alerts=alerts,
        clock=lambda: now,
        tier1_symbols=("SPX Index",),
        lookback_days=4,
        inter_batch_delay_seconds=0.0,
    )
    admin = AdminService(
        store=SQLAdminRepository(engine),
        alerts=alerts,
        query=coordinator,  # type: ignore[arg-type]
        watchdog=watchdog,
    )
    local_dao = UnifiedDAO(
        lambda: DAOComponents(
            query=type("_Q", (), {"history": lambda self, req: None})(),
            admin=admin,
        )
    )

    sweep = local_dao.admin.run_watchdog_sweep("tier1")
    assert sweep.status == "HEALTHY"
    assert sweep.symbols_scanned == 1

    st = local_dao.admin.watchdog_status()
    assert st.last_tier1 is not None
    assert st.last_tier1.status == "HEALTHY"


def test_watchdog_weekly_cot_tolerance_and_prefers_ensure_history(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'wd_weekly.sqlite'}")
    _seed_sqlite_prices(
        engine,
        [
            ("IMM0EN NCNG Index", "2026-12-01", 10000.0),
            ("SPX Index", "2026-11-30", 6000.0),
        ],
    )
    now = datetime(2026, 12, 5, 3, 0, tzinfo=timezone.utc)
    alerts = AlertManager(SQLIssueStore(engine), clock=lambda: now)
    registry = DatasetRegistry.from_directory(Path(__file__).resolve().parents[2] / "config" / "data_contracts")

    class _EnsureCoord:
        def __init__(self):
            self.ensure_calls = []

        def ensure_history(self, request, *, allow_ingest=True, force_refresh=False, fresh_as_of=None):
            self.ensure_calls.append((request.symbols, allow_ingest, force_refresh, fresh_as_of))
            return DataResult(data=pd.DataFrame(), status=DataStatus.VALID)

        def _forced_history_refresh(self, *args, **kwargs):
            raise AssertionError("_forced_history_refresh must not be called when ensure_history exists")

    coord = _EnsureCoord()
    wd = ProactiveDataWatchdog(
        engine=engine, query=coord, registry=registry, alerts=alerts, clock=lambda: now,
        tier1_symbols=("IMM0EN NCNG Index", "SPX Index"), lookback_days=14, inter_batch_delay_seconds=0.0,
    )
    gaps = wd.scan_gaps(("IMM0EN NCNG Index", "SPX Index"), as_of_end=date(2026, 12, 4))
    assert "IMM0EN NCNG Index" not in gaps
    assert "SPX Index" in gaps
    wd._heal_batch(("SPX Index",), date(2026, 12, 1), date(2026, 12, 4), now)
    assert len(coord.ensure_calls) == 1
    assert coord.ensure_calls[0][0] == ("SPX Index",)
    assert coord.ensure_calls[0][1] is True
