"""Unit and integration tests for centralized DAO unit normalization, unit-shift gating, and raw provenance."""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
from pathlib import Path
from types import MappingProxyType

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.data.access.china_macro_ingest import (
    refresh_china_fiscal,
    refresh_china_property,
    refresh_china_provincial_fiscal,
)
from src.data.access.contracts import DatasetContract, DatasetRegistry
from src.data.access.datasets import DatasetService, SQLDatasetRepository
from src.data.access.facade import DAOComponents, UnifiedDAO
from src.data.access.providers.base import ProviderBatch
from src.data.access.quality import AlertManager, InMemoryIssueStore, QualityEngine
from src.data.access.query import QueryCoordinator, _normalize_history
from src.data.access.requests import HistoryRequest
from src.data.access.storage.base import CanonicalVersion, RawWriteReceipt
from src.data.access.types import DataStatus
from src.data.access.units import (
    UnitConversionRule,
    UnitRegistry,
    canonicalize_unit_name,
    conversion_factor,
    convert_frame,
    convert_value,
    detect_frame_unit_shifts,
    detect_unit_shift,
    get_default_unit_registry,
    infer_raw_unit,
)


def _sqlite_engine(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'unit_test.db'}")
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


def _sample_contract(providers: tuple[str, ...] = ("bloomberg", "wind")) -> DatasetContract:
    return DatasetContract(
        dataset_id="market.daily_prices",
        version=1,
        canonical_fields=("open_price", "high_price", "low_price", "close_price", "volume"),
        required_fields=("close_price",),
        natural_key=("symbol", "trade_date", "field"),
        frequency="business_daily",
        freshness_target_seconds=86400,
        maximum_usable_age_seconds=604800,
        minimum_coverage=0.5,
        duplicate_policy="reject",
        null_limits={"close_price": 0.0},
        provider_priority=providers,
        reconciliation_tolerance_bps=10.0,
        timezone="UTC",
        manual_override_allowed=True,
    )


def test_unit_aliases_and_dimension_conversions():
    assert canonicalize_unit_name("亿元") == "rmb_100m"
    assert canonicalize_unit_name("100mio_rmb") == "rmb_100m"
    assert canonicalize_unit_name("CNY_BN") == "rmb_bn"
    assert canonicalize_unit_name("万平方米") == "10k_sqm"
    assert canonicalize_unit_name("手") == "lots_100"

    assert conversion_factor("rmb_bn", "rmb_100m") == pytest.approx(10.0)
    assert conversion_factor("rmb_mn", "rmb_100m") == pytest.approx(0.01)
    assert conversion_factor("rmb_10k", "rmb_100m") == pytest.approx(1e-4)
    assert convert_value(8803.6, "rmb_bn", "rmb_100m") == pytest.approx(88036.0)
    assert convert_value(656920.0, "rmb_mn", "亿元") == pytest.approx(6569.2)
    assert convert_value(1.30, "pct", "bps") == pytest.approx(130.0)
    assert convert_value(125.0, "gbx", "gbp") == pytest.approx(1.25)
    assert infer_raw_unit("rmb_100m", 10.0) == "rmb_bn"
    assert infer_raw_unit("rmb_100m", 0.01) == "rmb_mn"

    with pytest.raises(ValueError, match="Incompatible unit dimensions"):
        conversion_factor("rmb_100m", "10k_sqm")

    with pytest.raises(ValueError, match="contradicts"):
        UnitConversionRule("bloomberg", "TEST", "rmb_bn", "rmb_100m", scale_factor=5.0)


def test_convert_frame_preserves_other_dimensions_and_input():
    src = pd.DataFrame(
        [
            {"indicator_code": "REV", "metric_value": 195671.0, "unit": "rmb_100m"},
            {"indicator_code": "REV_YOY", "metric_value": 4.9, "unit": "pct_yoy"},
        ]
    )
    out = convert_frame(src, "rmb_bn")
    assert src.loc[0, "metric_value"] == pytest.approx(195671.0)  # original untouched
    assert out.loc[0, "metric_value"] == pytest.approx(19567.1)
    assert out.loc[0, "unit"] == "rmb_bn"
    assert out.loc[1, "metric_value"] == pytest.approx(4.9)
    assert out.loc[1, "unit"] == "pct_yoy"

    with pytest.raises(ValueError, match="Cannot convert row unit"):
        convert_frame(src, "rmb_bn", strict=True)


def test_default_registry_seeds_china_catalogs_and_supports_json_override(tmp_path: Path):
    reg = get_default_unit_registry()
    bbg_cent = reg.resolve("bloomberg", "CHGRCTLC Index", "value")
    assert bbg_cent is not None and bbg_cent.scale_factor == pytest.approx(10.0)
    assert bbg_cent.raw_unit == "rmb_bn" and bbg_cent.canonical_unit == "rmb_100m"

    bbg_prov = reg.resolve("bloomberg", "CHEGMBJV Index", "metric_value")
    assert bbg_prov is not None and bbg_prov.scale_factor == pytest.approx(0.01)
    assert bbg_prov.raw_unit == "rmb_mn"

    wind_nat = reg.resolve("wind", "M0046168", "metric_value")
    assert wind_nat is not None and wind_nat.scale_factor == pytest.approx(1.0)

    cfg = tmp_path / "units.json"
    cfg.write_text(
        json.dumps(
            {
                "version": 1,
                "rules": [
                    {
                        "provider": "wind",
                        "symbol": "CUSTOM_FLOW",
                        "raw_unit": "rmb_100m",
                        "canonical_unit": "rmb_mn",
                        "fields": ["close_price"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    custom = UnitRegistry()
    assert custom.load_json(cfg) == 1
    rule = custom.resolve("wind", "CUSTOM_FLOW", "close_price")
    assert rule is not None and rule.scale_factor == pytest.approx(100.0)


def test_normalize_history_scales_both_long_and_wide_without_mutating_raw_batch():
    reg = UnitRegistry(
        [
            UnitConversionRule("bloomberg", "CHGRCTLC Index", "rmb_bn", "rmb_100m", 10.0),
            UnitConversionRule("wind", "000001.SZ", "lots_100", "shares", 100.0, fields=("volume",)),
        ]
    )
    contract = _sample_contract()
    req = HistoryRequest(
        symbols=("CHGRCTLC Index",),
        start=date(2026, 10, 30),
        end=date(2026, 10, 31),
        fields=("close_price",),
    )

    # Path 1: Long tabular frame
    raw_long = pd.DataFrame(
        [{"symbol": "CHGRCTLC Index", "trade_date": "2026-10-31", "field": "close_price", "close_price": 8803.6}]
    )
    batch_long = ProviderBatch(
        request_id="r1",
        provider="bloomberg",
        request=req,
        frame=raw_long,
        received_at=datetime.now(timezone.utc),
        provider_timestamp=None,
        symbol_map=MappingProxyType({"CHGRCTLC Index": "CHGRCTLC Index"}),
        raw_metadata={},
    )
    norm_long = _normalize_history(batch_long, contract, unit_registry=reg)
    assert norm_long.loc[0, "close_price"] == pytest.approx(88036.0)
    assert batch_long.frame.loc[0, "close_price"] == pytest.approx(8803.6)  # raw untouched

    # Path 2: Wide matrix with vendor_symbol lookup
    req_w = HistoryRequest(
        symbols=("PINGAN",),
        start=date(2026, 12, 4),
        end=date(2026, 12, 4),
        fields=("close_price", "volume"),
    )
    raw_wide = pd.DataFrame({"close_price": [12.5], "volume": [500.0]}, index=pd.to_datetime(["2026-12-04"]))
    batch_wide = ProviderBatch(
        request_id="r2",
        provider="wind",
        request=req_w,
        frame=raw_wide,
        received_at=datetime.now(timezone.utc),
        provider_timestamp=None,
        symbol_map=MappingProxyType({"PINGAN": "000001.SZ"}),
        raw_metadata={},
    )
    norm_wide = _normalize_history(batch_wide, contract, unit_registry=reg)
    assert norm_wide.loc[0, "close_price"] == pytest.approx(12.5)
    assert norm_wide.loc[0, "volume"] == pytest.approx(50_000.0)


def test_detect_unit_shift_accuracy_and_false_positive_guards():
    # Exact-date 10x shift -> detected
    hit_10x = detect_unit_shift(
        [(date(2026, 9, 30), 76699.0), (date(2026, 10, 31), 88036.0)],
        [(date(2026, 9, 30), 766990.0), (date(2026, 10, 31), 880360.0)],
        series_key="CN_FISC_CENT_GPB_REV_YTD",
        unit="rmb_100m",
    )
    assert hit_10x is not None and hit_10x.suspected_factor == pytest.approx(10.0)

    # Extreme wrong-indicator fallback (CNRR007: 1.30% vs 2162) -> detected
    hit_extreme = detect_unit_shift(
        [(date(2026, 12, 3), 1.32), (date(2026, 12, 4), 1.30)],
        [(date(2026, 12, 4), 2162.0)],
        series_key="CNRR007 Index",
    )
    assert hit_extreme is not None and hit_extreme.ratio > 1000.0

    # Normal data revision (+2.5%) -> clean
    assert detect_unit_shift(
        [(date(2026, 10, 31), 195671.0)],
        [(date(2026, 10, 31), 200500.0)],
        series_key="REV",
        unit="rmb_100m",
    ) is None

    # Percentage growth rate (1.0% -> 10.0%) -> ignored
    assert detect_unit_shift(
        [(date(2026, 9, 30), 1.0)],
        [(date(2026, 10, 31), 10.0)],
        series_key="REV_YOY",
        unit="pct_yoy",
    ) is None

    # China YTD reset in Feb (Dec 216,000 -> Feb 34,000 = 0.157x vs prior-year Feb 32,000) -> clean
    assert detect_unit_shift(
        [(date(2025, 2, 28), 32000.0), (date(2025, 12, 31), 216000.0)],
        [(date(2026, 2, 28), 34000.0)],
        series_key="NAT_REV_YTD",
        unit="rmb_100m",
        period_type="ytd",
        frequency="monthly",
    ) is None

    # China YTD reset in Feb with REAL 0.1x rebase (prior-year Feb 32,000 -> Feb 3,400) -> detected!
    hit_ytd_rebase = detect_unit_shift(
        [(date(2025, 2, 28), 32000.0), (date(2025, 12, 31), 216000.0)],
        [(date(2026, 2, 28), 3400.0)],
        series_key="NAT_REV_YTD",
        unit="rmb_100m",
        period_type="ytd",
        frequency="monthly",
    )
    assert hit_ytd_rebase is not None and hit_ytd_rebase.comparison_mode == "boundary_yoy_month"

    # Signed fiscal balance crossing zero on disjoint boundary -> clean; on overlap 10x -> caught
    assert detect_unit_shift(
        [(date(2026, 9, 30), -13089.0), (date(2026, 10, 31), 500.0)],
        [(date(2026, 11, 30), 5000.0)],
        series_key="BAL_M",
        unit="rmb_100m",
    ) is None
    assert detect_unit_shift(
        [(date(2026, 9, 30), -13089.0), (date(2026, 10, 31), 5536.0)],
        [(date(2026, 10, 31), 553.6)],
        series_key="BAL_M",
        unit="rmb_100m",
    ) is not None

    # Volume spike on boundary is clean; 100x shift across 3 overlap dates is caught
    prior_df = pd.DataFrame(
        [
            {"symbol": "HSI Index", "trade_date": "2026-12-01", "close_price": 22800.0, "volume": 2e9},
            {"symbol": "HSI Index", "trade_date": "2026-12-02", "close_price": 22663.0, "volume": 2.7e9},
            {"symbol": "HSI Index", "trade_date": "2026-12-03", "close_price": 22536.0, "volume": 2.5e9},
        ]
    )
    spike_df = pd.DataFrame(
        [{"symbol": "HSI Index", "trade_date": "2026-12-04", "close_price": 22272.0, "volume": 2.5e10}]
    )
    assert detect_frame_unit_shifts(prior_df, spike_df) == []

    bad_vol_df = prior_df.copy()
    bad_vol_df["volume"] = bad_vol_df["volume"] * 0.01
    hits = detect_frame_unit_shifts(prior_df, bad_vol_df)
    assert len(hits) == 1 and hits[0].field == "volume" and hits[0].suspected_factor == pytest.approx(0.01)


def test_query_coordinator_blocks_unit_shifted_fallback_publish():
    now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
    stale_at = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    prior_frame = pd.DataFrame(
        [
            {"symbol": "CNRR007 Index", "trade_date": pd.Timestamp("2026-12-03"), "field": "close_price", "open_price": 1.32, "high_price": 1.32, "low_price": 1.32, "close_price": 1.32, "volume": 0.0},
            {"symbol": "CNRR007 Index", "trade_date": pd.Timestamp("2026-12-04"), "field": "close_price", "open_price": 1.30, "high_price": 1.30, "low_price": 1.30, "close_price": 1.30, "volume": 0.0},
        ]
    )
    req = HistoryRequest(
        symbols=("CNRR007 Index",),
        start=date(2026, 12, 3),
        end=date(2026, 12, 4),
        fields=("close_price",),
    )
    prior_ver = CanonicalVersion(
        version_id="v1",
        request=req,
        dataset_id="market.daily_prices",
        contract_version=1,
        source="bloomberg",
        provider_timestamp=stale_at,
        available_at=stale_at,
        ingested_at=stale_at,
        quality_status=DataStatus.VALID,
        coverage=1.0,
        raw_uri="mem://v1",
        content_hash="abc",
        frame=prior_frame,
        is_manual_override=False,
        published=True,
    )
    published: list[object] = []

    class _Store:
        def read_history(self, req):
            return prior_ver

        def publish_version(self, batch):
            published.append(batch)
            return prior_ver

    class _Raw:
        def write_batch(self, batch):
            from types import SimpleNamespace
            return SimpleNamespace(path=Path("raw.parquet"), content_hash="h")

    class _DownProvider:
        def fetch_history(self, req):
            raise RuntimeError("bloomberg down")

    class _BadScaleWind:
        def fetch_history(self, req):
            df = pd.DataFrame(
                [
                    {"symbol": "CNRR007 Index", "trade_date": "2026-12-04", "field": "close_price", "close_price": 2162.0},
                ]
            )
            return ProviderBatch(
                request_id="w1",
                provider="wind",
                request=req,
                frame=df,
                received_at=now,
                provider_timestamp=now,
                symbol_map=MappingProxyType({"CNRR007 Index": "M0066350"}),
                raw_metadata={},
            )

    coord = QueryCoordinator(
        registry=DatasetRegistry((_sample_contract(),)),
        providers={"bloomberg": _DownProvider(), "wind": _BadScaleWind()},
        canonical_store=_Store(),
        raw_store=_Raw(),
        quality_engine=QualityEngine(),
        alerts=AlertManager(InMemoryIssueStore()),
        calendar=lambda req, c: [date(2026, 12, 3), date(2026, 12, 4)],
        clock=lambda: now,
    )
    res = coord.history(
        HistoryRequest(symbols=("CNRR007 Index",), start=date(2026, 12, 3), end=date(2026, 12, 4), fields=("close_price",))
    )
    assert published == []  # corrupted 2162.0 was NEVER published
    assert any(w.code == "UNIT_SHIFT_SUSPECTED" for w in res.warnings)
    assert res.data is not None
    assert float(res.data.iloc[-1, 0]) == pytest.approx(1.30)


def test_china_ingest_raw_parquet_provenance_and_quarantine(tmp_path: Path):
    engine = _sqlite_engine(tmp_path)
    raw_root = tmp_path / "raw"

    # Initial clean ingest
    r1 = refresh_china_fiscal(
        engine,
        symbols=("CN_FISC_NAT_GPB_REV_YTD", "CN_FISC_CENT_GPB_REV_YTD"),
        raw_root=raw_root,
        wind_fetcher=lambda c, s, e: {"M0046168": [(date(2026, 10, 31), 195671.0)]},
        bbg_fetcher=lambda c, s, e: {"CHGRCTLC Index": [(date(2026, 10, 31), 8803.6)]},
    )
    assert r1.status == "SUCCESS"
    assert r1.records_updated == 2

    # Check raw Parquet holds unmodified raw_value, raw_unit, scale_factor, canonical_unit, metric_value
    with engine.connect() as conn:
        raw_uri = conn.execute(
            text("SELECT raw_uri FROM dataset_versions WHERE dataset_id='macro.china.fiscal'")
        ).scalar()
        row = conn.execute(
            text(
                "SELECT metric_value, unit, raw_value, raw_unit, scale_factor "
                "FROM china_fiscal_data WHERE indicator_code='CN_FISC_CENT_GPB_REV_YTD'"
            )
        ).fetchone()
    assert row == (pytest.approx(88036.0), "rmb_100m", pytest.approx(8803.6), "rmb_bn", pytest.approx(10.0))
    pq = pd.read_parquet(raw_uri)
    assert {"raw_value", "raw_unit", "scale_factor", "canonical_unit", "metric_value"}.issubset(pq.columns)
    cent_pq = pq[pq["indicator_code"] == "CN_FISC_CENT_GPB_REV_YTD"].iloc[0]
    assert cent_pq["raw_value"] == pytest.approx(8803.6)
    assert cent_pq["raw_unit"] == "rmb_bn"
    assert cent_pq["scale_factor"] == pytest.approx(10.0)
    assert cent_pq["metric_value"] == pytest.approx(88036.0)

    # Simulated vendor rebase: Bloomberg suddenly reports 88036.0 instead of 8803.6 (10x jump!)
    r2 = refresh_china_fiscal(
        engine,
        symbols=("CN_FISC_NAT_GPB_REV_YTD", "CN_FISC_CENT_GPB_REV_YTD"),
        raw_root=raw_root,
        wind_fetcher=lambda c, s, e: {"M0046168": [(date(2026, 10, 31), 195675.0)]},  # small valid revision
        bbg_fetcher=lambda c, s, e: {"CHGRCTLC Index": [(date(2026, 10, 31), 88036.0)]},  # 10x unit shift!
    )
    assert r2.status == "DEGRADED"
    assert r2.records_updated == 1  # only clean Wind series updated
    assert "UNIT_SHIFT_SUSPECTED" in (r2.message or "")

    with engine.connect() as conn:
        vals = dict(
            conn.execute(
                text("SELECT indicator_code, metric_value FROM china_fiscal_data")
            ).fetchall()
        )
    assert vals["CN_FISC_NAT_GPB_REV_YTD"] == pytest.approx(195675.0)
    assert vals["CN_FISC_CENT_GPB_REV_YTD"] == pytest.approx(88036.0)  # protected from 880,360!

    # If ALL series shift -> status FAILED and 0 rows updated
    r3 = refresh_china_fiscal(
        engine,
        symbols=("CN_FISC_CENT_GPB_REV_YTD",),
        raw_root=raw_root,
        bbg_fetcher=lambda c, s, e: {"CHGRCTLC Index": [(date(2026, 10, 31), 88036.0)]},
    )
    assert r3.status == "FAILED"
    assert r3.records_updated == 0

    # Explicit opt-in allow_unit_shift=True permits intentional rebase
    r4 = refresh_china_fiscal(
        engine,
        symbols=("CN_FISC_CENT_GPB_REV_YTD",),
        raw_root=raw_root,
        bbg_fetcher=lambda c, s, e: {"CHGRCTLC Index": [(date(2026, 10, 31), 8803.6)]},
        allow_unit_shift=True,
    )
    assert r4.status == "SUCCESS"

    # Facade target_unit conversion + unified_dao.units helper
    class _DummyQ:
        def history(self, req):  # pragma: no cover
            raise NotImplementedError

    dao = UnifiedDAO(lambda: DAOComponents(query=_DummyQ(), datasets=DatasetService(SQLDatasetRepository(engine))))
    assert dao.units.convert(88036.0, "rmb_100m", "rmb_bn") == pytest.approx(8803.6)
    res_bn = dao.macro.china.fiscal_latest(target_unit="rmb_bn")
    assert set(res_bn.data["unit"]) == {"rmb_bn"}
    by_ind = dict(zip(res_bn.data["indicator_code"], res_bn.data["metric_value"]))
    assert by_ind["CN_FISC_CENT_GPB_REV_YTD"] == pytest.approx(8803.6)
    assert by_ind["CN_FISC_NAT_GPB_REV_YTD"] == pytest.approx(19567.5)
