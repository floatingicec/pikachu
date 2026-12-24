"""Unit and regression tests for governed China property, state fiscal, and provincial fiscal DAO datasets."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.data.access.china_macro_ingest import (
    CHINA_FISCAL_CATALOG,
    CHINA_PROPERTY_CATALOG,
    CHINA_PROVINCIAL_FISCAL_CATALOG,
    CHINA_WIND_EDB_SYMBOL_MAP,
    fetch_bloomberg_history_batch,
    refresh_china_fiscal,
    refresh_china_property,
    refresh_china_provincial_fiscal,
)
from src.data.access.contracts import DatasetRegistry
from src.data.access.datasets import DatasetService, SQLDatasetRepository
from src.data.access.facade import DAOComponents, UnifiedDAO
from src.data.access.freshness import evaluate_freshness
from src.data.access.providers.wind import WindProvider
from src.data.access.storage.mariadb import register_publish_listener
from src.data.access.types import DataStatus

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _make_sqlite_engine(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'china_test.db'}")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE dataset_versions (
                    version_id TEXT PRIMARY KEY,
                    dataset_id TEXT NOT NULL,
                    contract_version INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    provider_timestamp TIMESTAMP,
                    available_at TIMESTAMP NOT NULL,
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
    return engine


def test_china_contracts_load_with_strict_policy():
    registry = DatasetRegistry.from_directory(PROJECT_ROOT / "config" / "data_contracts")

    for ds_id, expected_freq, expected_key in (
        ("macro.china.property", "daily", ("indicator_code", "report_date")),
        ("macro.china.fiscal", "monthly", ("indicator_code", "report_date")),
        ("macro.china.provincial_fiscal", "monthly", ("province_code", "metric_code", "report_date")),
    ):
        contract = registry.get(ds_id)
        assert contract.version == 1
        assert contract.frequency == expected_freq
        assert contract.natural_key == expected_key
        assert contract.duplicate_policy == "reject"
        assert contract.timezone == "Asia/Shanghai"
        for field in contract.required_fields:
            assert contract.null_limits[field] == 0.0


def test_catalog_integrity_and_wind_provider_aliases():
    prop_codes = [s.indicator_code for s in CHINA_PROPERTY_CATALOG]
    assert len(prop_codes) == len(set(prop_codes))
    assert len(prop_codes) == 68

    fisc_codes = [s.indicator_code for s in CHINA_FISCAL_CATALOG]
    assert len(fisc_codes) == len(set(fisc_codes))
    assert len(fisc_codes) == 60

    prov_keys = [(s.province_code, s.metric_code) for s in CHINA_PROVINCIAL_FISCAL_CATALOG]
    assert len(prov_keys) == len(set(prov_keys))
    provinces = {s.province_code for s in CHINA_PROVINCIAL_FISCAL_CATALOG}
    assert len(provinces) == 31

    assert all(s.scale_factor > 0 for s in CHINA_PROPERTY_CATALOG)
    assert all(s.scale_factor > 0 for s in CHINA_FISCAL_CATALOG)
    assert all(s.scale_factor > 0 for s in CHINA_PROVINCIAL_FISCAL_CATALOG)

    provider = WindProvider()
    for alias in ("CN_PROP_30CITY_AREA_D", "CN_PROP_REI_YTD", "CN_FISC_NAT_GPB_REV_YTD"):
        assert provider._instrument_map[alias] == CHINA_WIND_EDB_SYMBOL_MAP[alias]


def test_china_sla_policies_evaluate_on_time_within_release_lag():
    now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    assert evaluate_freshness("macro.china.property", date(2026, 12, 4), now=now).sla_status == "ON_TIME"
    assert evaluate_freshness("macro.china.property.latest", date(2026, 12, 4), now=now).sla_status == "ON_TIME"
    assert evaluate_freshness("macro.china.fiscal", date(2026, 10, 31), now=now).sla_status == "ON_TIME"
    assert evaluate_freshness("macro.china.fiscal.history", date(2026, 10, 31), now=now).sla_status == "ON_TIME"
    assert evaluate_freshness("macro.china.provincial_fiscal", date(2026, 10, 31), now=now).sla_status == "ON_TIME"
    assert evaluate_freshness("macro.china.provincial_fiscal.latest", date(2026, 10, 31), now=now).sla_status == "ON_TIME"


def test_property_refresh_idempotent_with_lineage_and_listener(tmp_path: Path):
    engine = _make_sqlite_engine(tmp_path)
    raw_root = tmp_path / "raw"
    published_events: list[str] = []
    register_publish_listener(published_events.append)

    def fake_wind_v1(codes, start, end):
        return {
            "S2707380": [(date(2026, 12, 4), 17.8311), (date(2026, 12, 5), 13.7683)],
            "S0029656": [(date(2026, 10, 31), 57215.36)],
        }

    res1 = refresh_china_property(
        engine,
        symbols=("CN_PROP_30CITY_AREA_D", "CN_PROP_REI_YTD"),
        raw_root=raw_root,
        wind_fetcher=fake_wind_v1,
    )
    assert res1.status == "SUCCESS"
    assert res1.records_updated == 3
    assert "macro.china.property" in published_events

    # Re-run with revised value — must update in place without duplicating natural keys
    def fake_wind_v2(codes, start, end):
        return {
            "S2707380": [(date(2026, 12, 4), 17.9000), (date(2026, 12, 5), 13.7683)],
            "S0029656": [(date(2026, 10, 31), 57215.36)],
        }

    res2 = refresh_china_property(
        engine,
        symbols=("CN_PROP_30CITY_AREA_D", "CN_PROP_REI_YTD"),
        raw_root=raw_root,
        wind_fetcher=fake_wind_v2,
    )
    assert res2.status == "SUCCESS"

    with engine.connect() as conn:
        cnt = conn.execute(text("SELECT COUNT(*) FROM china_property_data")).scalar()
        val = conn.execute(
            text(
                "SELECT metric_value FROM china_property_data "
                "WHERE indicator_code='CN_PROP_30CITY_AREA_D' AND report_date='2026-12-04'"
            )
        ).scalar()
        dv = conn.execute(
            text("SELECT raw_uri, published FROM dataset_versions WHERE dataset_id='macro.china.property'")
        ).fetchall()
    assert cnt == 3
    assert val == pytest.approx(17.9)
    assert len(dv) == 2
    assert all(row[1] == 1 and Path(row[0]).exists() for row in dv)


def test_fiscal_and_provincial_unit_normalization_and_dao_queries(tmp_path: Path):
    engine = _make_sqlite_engine(tmp_path)
    raw_root = tmp_path / "raw"
    # Anchor monthly fixture dates to the last completed month-end so SLA checks never rot with calendar time
    last_me = date.today().replace(day=1) - timedelta(days=1)
    prev_ye = date(last_me.year - 1, 12, 31)

    f_res = refresh_china_fiscal(
        engine,
        symbols=("CN_FISC_NAT_GPB_REV_YTD", "CN_FISC_CENT_GPB_REV_YTD", "CN_FISC_LAND_REV_YTD_YOY"),
        raw_root=raw_root,
        wind_fetcher=lambda codes, s, e: {"M0046168": [(last_me, 195671.0)]},
        bbg_fetcher=lambda tickers, s, e: {
            "CHGRCTLC Index": [(last_me, 8803.6)],  # RMB bn -> x10 = 88036.0 rmb_100m
            "CHGRSLRY Index": [(last_me, -25.8)],   # % YoY -> x1
        },
    )
    assert f_res.status == "SUCCESS"
    assert f_res.records_updated == 3

    p_res = refresh_china_provincial_fiscal(
        engine,
        symbols=("BJ",),
        raw_root=raw_root,
        bbg_fetcher=lambda tickers, s, e: {
            "CHRGBJ Index": [(prev_ye, 668.06)],     # RMB bn -> x10 = 6680.6
            "CHGEBJ Index": [(prev_ye, 8401.95)],    # rmb_100m -> x1 = 8401.95
            "CHEGMBJV Index": [(last_me, 656920.0)],  # RMB mn -> x0.01 = 6569.2
            "CHRGBJC Index": [(last_me, 536620.0)],   # RMB mn -> x0.01 = 5366.2
        },
    )
    assert p_res.status == "SUCCESS"
    assert p_res.records_updated == 4

    # Exercise DatasetService + UnifiedDAO.macro.china namespace
    class _DummyQuery:
        def history(self, req):  # pragma: no cover
            raise NotImplementedError

    ds_service = DatasetService(SQLDatasetRepository(engine))
    dao = UnifiedDAO(lambda: DAOComponents(query=_DummyQuery(), datasets=ds_service))

    fl = dao.macro.china.fiscal_latest()
    assert fl.status is DataStatus.VALID
    assert fl.as_of.date() == last_me
    by_ind = dict(zip(fl.data["indicator_code"], fl.data["metric_value"]))
    assert by_ind["CN_FISC_NAT_GPB_REV_YTD"] == pytest.approx(195671.0)
    assert by_ind["CN_FISC_CENT_GPB_REV_YTD"] == pytest.approx(88036.0)
    assert by_ind["CN_FISC_LAND_REV_YTD_YOY"] == pytest.approx(-25.8)

    pl = dao.macro.china.provincial_fiscal_latest()
    assert pl.status is DataStatus.VALID
    assert pl.as_of.date() == last_me
    by_m = dict(zip(pl.data["metric_code"], pl.data["metric_value"]))
    assert by_m["GPB_REV_ANNUAL"] == pytest.approx(6680.6)
    assert by_m["GPB_EXP_ANNUAL"] == pytest.approx(8401.95)
    assert by_m["GPB_EXP_YTD"] == pytest.approx(6569.2)
    assert by_m["GPB_REV_YTD"] == pytest.approx(5366.2)

    ph = dao.macro.china.provincial_fiscal_history(province_code="BJ", metric_code="GPB_EXP_YTD")
    assert ph.status is DataStatus.VALID
    assert len(ph.data) == 1


def test_fail_closed_on_empty_or_provider_error(tmp_path: Path):
    engine = _make_sqlite_engine(tmp_path)
    raw_root = tmp_path / "raw"

    r_err = refresh_china_property(
        engine,
        raw_root=raw_root,
        wind_fetcher=lambda codes, s, e: (_ for _ in ()).throw(RuntimeError("wind down")),
    )
    assert r_err.status == "UNAVAILABLE"
    assert r_err.records_updated == 0

    r_empty = refresh_china_provincial_fiscal(
        engine,
        raw_root=raw_root,
        bbg_fetcher=lambda tickers, s, e: {},
    )
    assert r_empty.status == "UNAVAILABLE"
    assert r_empty.records_updated == 0

    r_bad = refresh_china_fiscal(engine, symbols=("NONEXISTENT_CODE",), raw_root=raw_root)
    assert r_bad.status == "FAILED"


def test_china_bloomberg_batch_routes_through_unified_dao_and_sqlite_binds():
    """Verify fetch_bloomberg_history_batch uses DAO reference.field_history and mariadb._sqlite_bind_params works."""
    from types import SimpleNamespace
    from src.data.access.storage.mariadb import _sqlite_bind_params

    bound = _sqlite_bind_params({
        "d": date(2026, 11, 30),
        "ts": datetime(2026, 11, 30, 12, 30, 0),
        "v": 42.5,
    })
    assert bound["d"] == "2026-11-30"
    assert bound["ts"] == "2026-11-30 12:30:00"
    assert bound["v"] == 42.5

    calls: list[tuple] = []

    class _FakeRef:
        def field_history(self, symbols, field, *, start, end, allow_ingest=True, force_refresh=False):
            calls.append((tuple(symbols), field, start, end, allow_ingest, force_refresh))
            df = pd.DataFrame(
                {"CHGRCTLC Index": [8803.6, float("nan")]},
                index=pd.to_datetime(["2026-10-31", "2026-11-30"]),
            )
            return SimpleNamespace(data=df)

    fake_dao = SimpleNamespace(reference=_FakeRef())
    res = fetch_bloomberg_history_batch(
        ["CHGRCTLC Index"],
        date(2026, 1, 1),
        date(2026, 12, 1),
        data_access=fake_dao,
    )
    assert len(calls) == 1
    assert calls[0][:2] == (("CHGRCTLC Index",), "PX_LAST")
    assert res == {"CHGRCTLC Index": [(date(2026, 10, 31), 8803.6)]}
