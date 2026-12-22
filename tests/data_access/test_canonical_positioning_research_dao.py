"""Tests for DAO-governed canonical positioning and research/RAG routing."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine

from src.data.access.canonical_sources import (
    CANONICAL_DATASET_IDS,
    load_canonical_dataset,
)
from src.data.access.contracts import DatasetContract, DatasetRegistry
from src.data.access.datasets import DatasetService, SQLDatasetRepository
from src.data.access.dispatcher import get_dispatcher
from src.data.access.facade import DAOComponents, UnifiedDAO
from src.data.access.freshness import _POLICIES
from src.data.access.types import DataStatus


def test_new_contracts_load_in_registry():
    reg = DatasetRegistry.from_directory(Path("config/data_contracts"))
    pos = reg.get("positioning.canonical")
    assert pos.provider_priority == ("vanda", "cftc")
    assert reg.get("research.chart_catalog").provider_priority == ("vanda",)
    assert reg.get("research.documents").provider_priority == ("research_rag",)
    assert reg.get("research.macro_themes").provider_priority == ("research_rag",)


def test_dao_selects_source_from_contract_priority_and_falls_back():
    vanda_df = pd.DataFrame([{
        "series_id": "V1", "series_label": "V1", "name": "US Tech", "asset_type": "EQ",
        "as_of_date": "2026-12-18", "value": 3.4, "unit": "zscore",
        "signal": "crowded_long", "direction": "LONG", "source": "vanda",
    }])
    cftc_df = pd.DataFrame([{
        "series_id": "TFF:099741", "series_label": "099741", "name": "EUR FX", "asset_type": "FX",
        "as_of_date": "2026-12-15", "value": 18.2, "unit": "net_pct_oi",
        "signal": "", "direction": "LONG", "source": "cftc",
    }])

    # 1. Default contract priority ("vanda", "cftc") -> vanda wins
    reg_default = DatasetRegistry([
        DatasetContract(
            dataset_id="positioning.canonical",
            version=1,
            canonical_fields=("series_id", "name", "asset_type", "as_of_date", "value", "source"),
            required_fields=("series_id", "source"),
            natural_key=("series_id",),
            frequency="daily",
            freshness_target_seconds=86400,
            maximum_usable_age_seconds=604800,
            minimum_coverage=0.0,
            duplicate_policy="reject",
            null_limits={"series_id": 0.0, "source": 0.0},
            provider_priority=("vanda", "cftc"),
            reconciliation_tolerance_bps=5.0,
            timezone="UTC",
            manual_override_allowed=True,
        )
    ])
    readers_both = {
        ("positioning.canonical.latest", "vanda"): lambda f, **kw: vanda_df,
        ("positioning.canonical.latest", "cftc"): lambda f, **kw: cftc_df,
    }
    res_primary = load_canonical_dataset(
        "positioning.canonical.latest",
        registry=reg_default,
        source_readers=readers_both,
    )
    assert res_primary.attrs["dao_source"] == "vanda"
    assert list(res_primary["source"]) == ["vanda"]
    assert res_primary.attrs.get("data_status") is None

    # 2. Primary unavailable -> DAO falls back to cftc and flags DEGRADED + warning
    readers_no_vanda = {
        ("positioning.canonical.latest", "vanda"): lambda f, **kw: pd.DataFrame(),
        ("positioning.canonical.latest", "cftc"): lambda f, **kw: cftc_df,
    }
    res_fallback = load_canonical_dataset(
        "positioning.canonical.latest",
        registry=reg_default,
        source_readers=readers_no_vanda,
    )
    assert res_fallback.attrs["dao_source"] == "cftc"
    assert list(res_fallback["source"]) == ["cftc"]
    assert res_fallback.attrs["data_status"] == DataStatus.DEGRADED.value
    assert res_fallback.attrs["pit_warning_code"] == "CANONICAL_SOURCE_FALLBACK"

    # 3. Contract priority flipped to ("cftc", "vanda") -> DAO serves cftc with zero caller changes
    reg_flipped = DatasetRegistry([
        DatasetContract(
            dataset_id="positioning.canonical",
            version=1,
            canonical_fields=("series_id", "name", "asset_type", "as_of_date", "value", "source"),
            required_fields=("series_id", "source"),
            natural_key=("series_id",),
            frequency="daily",
            freshness_target_seconds=86400,
            maximum_usable_age_seconds=604800,
            minimum_coverage=0.0,
            duplicate_policy="reject",
            null_limits={"series_id": 0.0, "source": 0.0},
            provider_priority=("cftc", "vanda"),
            reconciliation_tolerance_bps=5.0,
            timezone="UTC",
            manual_override_allowed=True,
        )
    ])
    res_flipped = load_canonical_dataset(
        "positioning.canonical.latest",
        registry=reg_flipped,
        source_readers=readers_both,
    )
    assert res_flipped.attrs["dao_source"] == "cftc"
    assert list(res_flipped["source"]) == ["cftc"]


def test_dataset_service_promotes_dao_source_name(tmp_path, monkeypatch):
    # Prepare minimal sidecar processed dir for research_rag reader
    processed = tmp_path / "processed"
    doc_dir = processed / "gs_doc"
    doc_dir.mkdir(parents=True)
    today = datetime.now().strftime("%Y-%m-%d")
    (doc_dir / "gs_doc_sidecar.json").write_text(json.dumps({
        "metadata": {
            "doc_id": "gs_doc",
            "doc_name": "US Daily CPI",
            "source": "Goldman Sachs",
            "publication_date": today,
            "region": "US",
            "topic": "Inflation",
        },
        "chunks": [{"chunk_id": "c1", "content": "US Core CPI shelter disinflation and FOMC outlook."}],
    }), encoding="utf-8")

    monkeypatch.setattr("src.core.config.PROCESSED_RESEARCH_DIR", processed)
    engine = create_engine("sqlite:///:memory:")
    repo = SQLDatasetRepository(engine)
    svc = DatasetService(repo)

    docs_res = svc.load("research.documents.latest")
    assert docs_res.status is DataStatus.VALID
    assert docs_res.source == "research_rag"
    assert docs_res.dataset_id == "research.documents.latest"
    assert docs_res.data is not None and docs_res.data.iloc[0]["source"] == "Goldman Sachs"

    themes_res = svc.load("research.macro_themes.latest", filters={"window_days": 10})
    assert themes_res.status is DataStatus.VALID
    assert themes_res.source == "research_rag"
    assert len(themes_res.data) == 16


def test_dao_namespaces_freshness_and_dispatcher():
    class _DummyQuery:
        def history(self, req):
            raise NotImplementedError

    dao = UnifiedDAO(lambda: DAOComponents(query=_DummyQuery()))
    assert hasattr(dao, "positioning")
    assert hasattr(dao, "research")
    for m in ("latest", "charts", "sources"):
        assert callable(getattr(dao.positioning, m))
    for m in ("documents", "macro_themes", "charts", "search"):
        assert callable(getattr(dao.research, m))

    # SLA policies & dispatcher handlers registered
    for ds_id in CANONICAL_DATASET_IDS:
        assert ds_id in _POLICIES, f"Missing SLA policy for {ds_id}"
    disp = get_dispatcher()
    for ds_id in ("positioning.canonical.latest", "positioning.vanda.latest", "research.chart_catalog"):
        assert ds_id in disp._handlers, f"Missing dispatcher handler for {ds_id}"


def test_resolve_result_source_and_rag_tab_agnosticism():
    from sqlalchemy import text
    from src.data.access.datasets import _resolve_result_source

    # Explicit attrs["dao_source"] wins
    df_exp = pd.DataFrame([{"source": "cftc"}])
    df_exp.attrs["dao_source"] = "vanda"
    assert _resolve_result_source(df_exp) == "vanda"

    # Single SQL source column promoted directly
    assert _resolve_result_source(pd.DataFrame([{"source": "bloomberg"}, {"source": "bloomberg"}])) == "bloomberg"

    # Multiple SQL sources summarized cleanly
    assert _resolve_result_source(pd.DataFrame([{"source": "cftc"}, {"source": "vanda"}])) == "cftc,vanda"
    assert _resolve_result_source(pd.DataFrame([
        {"source": "a"}, {"source": "b"}, {"source": "c"}, {"source": "d"}
    ])) == "a,b+2"

    # Fallback when no source column present
    assert _resolve_result_source(pd.DataFrame([{"val": 1.0}])) == "canonical"

    # New SQL canonical datasets registered and return valid DataResults
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE curve_objects (curve_key TEXT, currency TEXT, curve_type TEXT, as_of_date TEXT, source TEXT, tenor_rates TEXT)"))
        conn.execute(text("INSERT INTO curve_objects VALUES ('USD_SOFR', 'USD', 'OIS', '2026-12-20', 'bloomberg', '{\"3M\": 4.3}')"))
        conn.execute(text("CREATE TABLE daily_prices (symbol TEXT)"))
        conn.execute(text("INSERT INTO daily_prices VALUES ('EURUSD Curncy')"))

    svc = DatasetService(SQLDatasetRepository(engine))
    c_res = svc.load("curves.latest_all")
    assert c_res.status is DataStatus.VALID and c_res.source == "bloomberg"
    s_res = svc.load("market.available_symbols")
    assert s_res.status is DataStatus.VALID and s_res.data.iloc[0]["symbol"] == "EURUSD Curncy"

    # research_rag_tab has zero direct RAG store/pipeline imports
    rag_tab_src = Path("src/dash_app/tabs/research_rag_tab.py").read_text(encoding="utf-8")
    for forbidden in (
        "from src.rag.pipeline import",
        "from src.rag.retrieval.query_planner import",
        "from src.rag.synthesis.sidecar_store import",
        "from src.rag.synthesis.macro_themes import",
        "from src.rag.synthesis.topical_digest import",
    ):
        assert forbidden not in rag_tab_src, f"research_rag_tab.py still imports {forbidden}"

    # Refactored read-side callers no longer use raw canonical_connection()/query_rows()
    for rel in (
        "src/analytics/engines/curve_browser_engine.py",
        "src/analytics/curves/curve_cache_manager.py",
        "src/analytics/engines/currency_basket_engine.py",
        "src/dash_app/tabs/rates_fx_signals_tab.py",
        "src/strategies/fwdscanner.py",
        "src/risk/vol_analyzer.py",
    ):
        txt = Path(rel).read_text(encoding="utf-8")
        assert "canonical_connection(" not in txt, f"{rel} still uses canonical_connection()"
        assert "query_rows(" not in txt, f"{rel} still uses query_rows()"
