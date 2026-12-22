"""Regression tests for DAO Watchdog Tier-2 alert flood, Tier-1 sync, and Readiness UI callback ordering."""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import dash
import pandas as pd
from sqlalchemy import create_engine, text

from src.data.access.contracts import DatasetRegistry
from src.data.access.quality import AlertManager
from src.data.access.quality.sql_alerts import SQLIssueStore
from src.data.access.types import DataResult, DataStatus
from src.data.access.watchdog import ProactiveDataWatchdog, WatchdogStatus, WatchdogSweepResult


UTC = timezone.utc


def _seed_prices(engine, rows: list[tuple[str, str, float]]) -> None:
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
                    "INSERT INTO daily_prices (symbol, field, trade_date, open_price, high_price, low_price, close_price, volume) "
                    "VALUES (:s, 'value', :d, :c, :c, :c, :c, 100)"
                ),
                {"s": sym, "d": dt_str, "c": close_val},
            )


def test_tier2_only_records_alerts_for_attempted_symbols_and_syncs_tier1(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 't2_alert_scope.sqlite'}")
    # Tier 1 = SPX Index (missing 2026-11-27, will be healed).
    # Extra DB symbols = ARCHIVE_1..ARCHIVE_5 (all missing 2026-11-27, cannot be healed).
    # With max_heal_tier2=2, only SPX Index + ARCHIVE_1 are attempted; ARCHIVE_2..5 are queued.
    _seed_prices(
        engine,
        [
            ("SPX Index", "2026-11-23", 6000.0),
            ("SPX Index", "2026-11-24", 6010.0),
            ("SPX Index", "2026-11-25", 6020.0),
            ("ARCHIVE_1", "2026-11-23", 10.0),
            ("ARCHIVE_2", "2026-11-23", 20.0),
            ("ARCHIVE_3", "2026-11-23", 30.0),
            ("ARCHIVE_4", "2026-11-23", 40.0),
            ("ARCHIVE_5", "2026-11-23", 50.0),
        ],
    )
    now = datetime(2026, 11, 28, 4, 0, tzinfo=UTC)
    alerts = AlertManager(SQLIssueStore(engine), clock=lambda: now)
    registry = DatasetRegistry.from_directory(Path(__file__).resolve().parents[3] / "config" / "data_contracts")

    class _Healer:
        def ensure_history(self, req, *, allow_ingest=True, force_refresh=False, fresh_as_of=None):
            if "SPX Index" in req.symbols:
                _seed_prices(engine, [("SPX Index", "2026-11-27", 6030.0)])
            return DataResult(data=pd.DataFrame(), status=DataStatus.VALID)

    wd = ProactiveDataWatchdog(
        engine=engine,
        query=_Healer(),
        registry=registry,
        alerts=alerts,
        clock=lambda: now,
        tier1_symbols=("SPX Index",),
        lookback_days=4,
        batch_size=2,
        max_heal_tier2=2,
        inter_batch_delay_seconds=0.0,
    )
    sweep = wd.run_sweep("tier2")
    assert sweep.tier == "tier2"
    assert sweep.symbols_healed == 1
    assert sweep.symbols_unhealed == 5

    # Only the 1 attempted-but-failed symbol (ARCHIVE_1) gets a "could not backfill" alert —
    # NOT the 4 unattempted queued symbols (ARCHIVE_2..5).
    open_issues = alerts.report(dataset_id="market.daily_prices", include_resolved=False)
    assert len(open_issues) == 1
    assert open_issues[0].symbols == ("ARCHIVE_1",)

    # Tier 1 status must be synchronized automatically with the Tier 2 heal outcome!
    st = wd.status()
    assert st.last_tier1 is not None
    assert st.last_tier1.status == "HEALED"
    assert st.last_tier1.symbols_unhealed == 0

    # Resolve open alerts with max_age_hours=0.0 clears even same-timestamp alerts non-destructively
    resolved = alerts.resolve_stale_issues(max_age_hours=0.0, resolved_at=now)
    assert resolved == 1
    assert alerts.report(include_resolved=False) == ()
    assert len(alerts.report(include_resolved=True)) == 1


def test_readiness_matrix_shows_ready_when_tier1_healthy_despite_tier2_archive_backlog(monkeypatch) -> None:
    from src.dash_app.tabs import data_ingestion_tab
    import src.data as data_pkg

    now = datetime(2026, 12, 17, 16, 0, tzinfo=UTC)
    t1_ok = WatchdogSweepResult(
        run_id="t1-clean",
        tier="tier1",
        started_at=now,
        completed_at=now,
        symbols_scanned=98,
        symbols_gapped=0,
        symbols_healed=0,
        symbols_unhealed=0,
        batches_executed=0,
        status="HEALTHY",
        summary="TIER1: all 98 symbols healthy",
    )
    t2_backlog = WatchdogSweepResult(
        run_id="t2-backlog",
        tier="tier2",
        started_at=now,
        completed_at=now,
        symbols_scanned=2821,
        symbols_gapped=2600,
        symbols_healed=195,
        symbols_unhealed=2405,
        batches_executed=14,
        status="PARTIAL",
        summary="TIER2: 2405 archive pending",
    )
    fake_wd_status = WatchdogStatus(
        daemon_running=True,
        sweep_in_progress=False,
        last_tier1=t1_ok,
        last_tier2=t2_backlog,
        active_issue_count=12,
        recent_runs=(t1_ok, t2_backlog),
    )

    counts = {
        "ir_curves": 14282,
        "fx_forwards": 204270,
        "macro_scores": 40,
        "daily_prices": 1869755,
        "bond_issuance_calendar": 18,
        "fx_carry_analysis": 15034,
        "cot_data": 6432,
    }

    fake_admin = SimpleNamespace(
        watchdog_status=lambda: fake_wd_status,
        row_count=lambda db, tbl: DataResult(data=counts.get(tbl, 100), status=DataStatus.VALID),
    )
    fake_dao = SimpleNamespace(admin=fake_admin)
    monkeypatch.setattr(data_pkg, "dao", fake_dao)

    res = data_ingestion_tab.refresh_readiness_badges(0, 1, 0)
    labels = res[:8]
    colors = res[8:16]
    assert all("READY" in lbl for lbl in labels), labels
    assert all(c == "success" for c in colors), colors


def test_readiness_matrix_degrades_when_tier1_has_unhealed_core_gaps(monkeypatch) -> None:
    from src.dash_app.tabs import data_ingestion_tab
    import src.data as data_pkg

    now = datetime(2026, 12, 17, 16, 0, tzinfo=UTC)
    t1_bad = WatchdogSweepResult(
        run_id="t1-bad",
        tier="tier1",
        started_at=now,
        completed_at=now,
        symbols_scanned=98,
        symbols_gapped=10,
        symbols_healed=0,
        symbols_unhealed=10,
        batches_executed=1,
        status="PARTIAL",
        summary="TIER1: 10 pending",
    )
    fake_wd_status = WatchdogStatus(
        daemon_running=True,
        sweep_in_progress=False,
        last_tier1=t1_bad,
        last_tier2=None,
        active_issue_count=10,
        recent_runs=(t1_bad,),
    )
    fake_admin = SimpleNamespace(
        watchdog_status=lambda: fake_wd_status,
        row_count=lambda db, tbl: DataResult(data=500, status=DataStatus.VALID),
    )
    monkeypatch.setattr(data_pkg, "dao", SimpleNamespace(admin=fake_admin))

    res = data_ingestion_tab.refresh_readiness_badges(0, 1, 0)
    labels = res[:8]
    colors = res[8:16]
    assert any("PARTIAL" in lbl for lbl in labels), labels
    assert any(c == "warning" for c in colors), colors


def test_watchdog_panel_increments_refresh_seq_only_on_button_action_and_trigger_guards_remount(monkeypatch) -> None:
    from src.dash_app.tabs import data_ingestion_tab
    import src.data as data_pkg

    resolved_calls: list[float] = []
    fake_admin = SimpleNamespace(
        resolve_stale_alerts=lambda max_age_hours=24.0: (resolved_calls.append(max_age_hours) or 5),
        watchdog_status=lambda: WatchdogStatus(
            daemon_running=True,
            sweep_in_progress=False,
            last_tier1=None,
            last_tier2=None,
            active_issue_count=0,
            recent_runs=(),
        ),
    )
    monkeypatch.setattr(data_pkg, "dao", SimpleNamespace(admin=fake_admin))

    # 1. Resolve button click executes with max_age_hours=0.0 and increments refresh seq
    monkeypatch.setattr(
        dash,
        "ctx",
        SimpleNamespace(
            triggered_id="dp-watchdog-resolve-stale-btn",
            triggered=[{"prop_id": "dp-watchdog-resolve-stale-btn.n_clicks", "value": 1}],
        ),
    )
    _body, alert, next_seq = data_ingestion_tab.refresh_watchdog_panel(1, None, None, 1, 3)
    assert resolved_calls == [0.0]
    assert next_seq == 4
    assert alert is not dash.no_update

    # 2. Interval tick does NOT re-trigger readiness via dp-watchdog-refresh-seq
    monkeypatch.setattr(
        dash,
        "ctx",
        SimpleNamespace(
            triggered_id="readiness-interval",
            triggered=[{"prop_id": "readiness-interval.n_intervals", "value": 2}],
        ),
    )
    _body2, alert2, next_seq2 = data_ingestion_tab.refresh_watchdog_panel(2, None, None, 1, 4)
    assert alert2 is dash.no_update
    assert next_seq2 is dash.no_update

    # 3. Spurious dynamic re-mount of dp-pipeline-freshness-btn (value=None) must NOT trigger Bloomberg refresh
    monkeypatch.setattr(
        dash,
        "ctx",
        SimpleNamespace(
            triggered_id="dp-pipeline-freshness-btn",
            triggered=[{"prop_id": "dp-pipeline-freshness-btn.n_clicks", "value": None}],
        ),
    )
    alert_out, seq_out = data_ingestion_tab.trigger_pipeline(None, "", 0)
    assert alert_out is dash.no_update
    assert seq_out is dash.no_update
