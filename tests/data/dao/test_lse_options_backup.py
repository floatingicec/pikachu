"""Unit tests for sandboxed LSE Data 3.0 option chain backup adapter & EquityVolSurface fallback."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.data.access.datasets import DatasetService, SQLDatasetRepository
from src.data.access.free_sources import dispatch_free_source_refresh
from src.data.access.free_sources.lse_options import (
    build_iv_surface_from_lse_chain,
    ensure_lse_options_tables,
    normalize_option_underlying,
    refresh_lse_options_chain,
    sanitize_lse_options_rows,
)
from src.data.access.requests import DatasetRequest
from src.data.access.types import DataResult, DataStatus


def test_lse_options_backup_abstains_cleanly_without_api_key(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.delenv("LSE_DATA_API_KEY", raising=False)
    engine = create_engine(f"sqlite:///{tmp_path / 'lse_no_key.sqlite'}")

    job = dispatch_free_source_refresh(
        "free.lse_options_chain",
        engine,
        symbols=("SPY",),
        raw_root=tmp_path / "raw",
    )
    assert job.status == "UNAVAILABLE"
    assert job.records_updated == 0
    assert "LSE_API_KEY" in (job.message or "")


def test_lse_options_sanitizer_filters_expired_and_corrupt_contracts() -> None:
    today = date(2026, 12, 18)
    raw = [
        # Valid OTM call
        {
            "ticker": "AAPL270115C00250000",
            "contract_type": "call",
            "strike": 250.0,
            "expiry": "2027-01-15",
            "dte": 28,
            "last_price": 4.25,
            "iv": 0.24,
            "delta": 0.35,
            "gamma": 0.02,
            "theta": -0.05,
            "vega": 0.15,
            "volume_today": 1200,
            "premium_today": 510000.0,
        },
        # Expired contract (Issue #9 guard) -> MUST be dropped
        {
            "ticker": "AAPL261211C00240000",
            "contract_type": "call",
            "strike": 240.0,
            "expiry": "2026-12-11",
            "dte": -7,
            "last_price": 1.0,
            "iv": 0.20,
        },
        # Corrupt IV (999%) -> iv nulled out, price kept
        {
            "ticker": "AAPL270115P00220000",
            "contract_type": "put",
            "strike": 220.0,
            "expiry": "2027-01-15",
            "dte": 28,
            "last_price": 2.10,
            "iv": 9.99,
            "delta": -0.25,
        },
        # Bad negative strike -> MUST be dropped
        {
            "ticker": "AAPL270115P00000000",
            "contract_type": "put",
            "strike": -5.0,
            "expiry": "2027-01-15",
            "dte": 28,
            "last_price": 1.0,
            "iv": 0.22,
        },
    ]
    rows = sanitize_lse_options_rows(
        raw,
        underlying="AAPL US Equity",
        as_of_date=today,
        meta={"underlying_price": 238.5, "greeks_as_of": "2026-12-17 19:55:00"},
        dataset_version="v1",
        ingested_at_str="2026-12-18 05:00:00",
    )
    assert len(rows) == 2
    assert rows[0]["underlying"] == "AAPL"
    assert rows[0]["underlying_price"] == pytest.approx(238.5)
    assert rows[0]["iv"] == pytest.approx(0.24)
    assert rows[1]["contract_ticker"] == "AAPL270115P00220000"
    assert rows[1]["iv"] is None  # out-of-bounds IV nulled cleanly


def test_lse_options_refresh_persists_isolated_table_and_serves_dataset_queries(tmp_path: Path, monkeypatch) -> None:
    import src.data.access.free_sources.lse_options as mod

    monkeypatch.setattr(mod, "_LSE_MIN_INTERVAL_SEC", 0.0)
    engine = create_engine(f"sqlite:///{tmp_path / 'lse_chain.sqlite'}")
    ensure_lse_options_tables(engine)
    # Create dataset_versions table for lineage recording
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS dataset_versions ("
                "version_id VARCHAR(64) PRIMARY KEY, dataset_id VARCHAR(128), contract_version INTEGER, "
                "source VARCHAR(64), provider_timestamp VARCHAR(32), available_at VARCHAR(32), "
                "ingested_at VARCHAR(32), quality_status VARCHAR(32), coverage DOUBLE PRECISION, "
                "raw_uri TEXT, content_hash VARCHAR(128), is_manual_override INTEGER)"
            )
        )

    today = date.today()
    exp_1m = (today + timedelta(days=30)).isoformat()
    exp_3m = (today + timedelta(days=90)).isoformat()
    fake_rows = [
        {"ticker": "SPY_1M_P90", "contract_type": "put", "strike": 540.0, "expiry": exp_1m, "dte": 30, "last_price": 2.1, "iv": 0.24, "delta": -0.15},
        {"ticker": "SPY_1M_P95", "contract_type": "put", "strike": 570.0, "expiry": exp_1m, "dte": 30, "last_price": 5.5, "iv": 0.20, "delta": -0.30},
        {"ticker": "SPY_1M_C100", "contract_type": "call", "strike": 600.0, "expiry": exp_1m, "dte": 30, "last_price": 11.2, "iv": 0.17, "delta": 0.50},
        {"ticker": "SPY_1M_C105", "contract_type": "call", "strike": 630.0, "expiry": exp_1m, "dte": 30, "last_price": 3.4, "iv": 0.15, "delta": 0.25},
        {"ticker": "SPY_1M_C110", "contract_type": "call", "strike": 660.0, "expiry": exp_1m, "dte": 30, "last_price": 0.8, "iv": 0.14, "delta": 0.10},
        {"ticker": "SPY_3M_P90", "contract_type": "put", "strike": 540.0, "expiry": exp_3m, "dte": 90, "last_price": 6.4, "iv": 0.22, "delta": -0.20},
        {"ticker": "SPY_3M_C100", "contract_type": "call", "strike": 600.0, "expiry": exp_3m, "dte": 90, "last_price": 21.0, "iv": 0.18, "delta": 0.52},
        {"ticker": "SPY_3M_C110", "contract_type": "call", "strike": 660.0, "expiry": exp_3m, "dte": 90, "last_price": 4.9, "iv": 0.15, "delta": 0.18},
    ]

    class _FakeResp:
        status_code = 200
        headers: dict[str, str] = {}

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "underlying": "SPY",
                "underlying_price": 600.0,
                "contracts": len(fake_rows),
                "returned": len(fake_rows),
                "greeks_as_of": "2026-12-17 19:55:00",
                "rows": fake_rows,
            }

    fake_session = SimpleNamespace(get=lambda *a, **kw: _FakeResp())
    job = refresh_lse_options_chain(
        engine,
        symbols=("SPY US Equity",),
        api_key="lse_test_key",
        raw_root=tmp_path / "raw",
        session=fake_session,  # type: ignore[arg-type]
    )
    assert job.status == "COMPLETED"
    assert job.records_updated == 8

    # Query via DatasetService
    svc = DatasetService(SQLDatasetRepository(engine))
    res = svc.load(
        DatasetRequest(
            dataset_id="free.lse_options_chain.latest",
            filters={"underlying": "SPY", "limit": 100},
        )
    )
    assert res.status is DataStatus.VALID
    assert res.data is not None and len(res.data) == 8
    assert set(res.data["source"]) == {"lse_data_backup"}

    # Derive backup IV surface (%)
    surf = build_iv_surface_from_lse_chain(res.data, ticker="SPY US Equity")
    assert not surf.empty
    assert list(surf.index) == ["1M", "3M"]
    assert surf.loc["1M", "100%"] == pytest.approx(17.0, abs=0.1)
    assert surf.loc["1M", "90%"] == pytest.approx(24.0, abs=0.1)
    assert surf.attrs["data_status"] == "DEGRADED"
    assert "Backup" in surf.attrs["source"]


def test_equity_vol_surface_uses_lse_chain_strictly_as_backup(monkeypatch) -> None:
    from src.risk import equity_vol_surface as evs_mod

    assert normalize_option_underlying("SPX Index") == "SPX"
    assert normalize_option_underlying("AAPL US Equity") == "AAPL"

    chain_df = pd.DataFrame(
        [
            {"as_of_date": date(2026, 12, 17), "underlying": "SPY", "contract_type": "put", "strike": 540.0, "dte": 30, "underlying_price": 600.0, "iv": 0.25},
            {"as_of_date": date(2026, 12, 17), "underlying": "SPY", "contract_type": "call", "strike": 600.0, "dte": 30, "underlying_price": 600.0, "iv": 0.18},
            {"as_of_date": date(2026, 12, 17), "underlying": "SPY", "contract_type": "call", "strike": 660.0, "dte": 30, "underlying_price": 600.0, "iv": 0.15},
            {"as_of_date": date(2026, 12, 17), "underlying": "SPY", "contract_type": "put", "strike": 540.0, "dte": 90, "underlying_price": 600.0, "iv": 0.23},
            {"as_of_date": date(2026, 12, 17), "underlying": "SPY", "contract_type": "call", "strike": 600.0, "dte": 90, "underlying_price": 600.0, "iv": 0.19},
            {"as_of_date": date(2026, 12, 17), "underlying": "SPY", "contract_type": "call", "strike": 660.0, "dte": 90, "underlying_price": 600.0, "iv": 0.16},
        ]
    )

    # Simulate BOTH Bloomberg offline AND no LKG cache -> falls back to LSE backup chain
    monkeypatch.setattr(evs_mod, "_load_lkg_surface", lambda ticker: (pd.DataFrame(), {}))
    monkeypatch.setattr(evs_mod, "_is_bloomberg_ready", lambda: False)
    fake_free = SimpleNamespace(
        options_chain_backup=lambda **kw: DataResult(data=chain_df, status=DataStatus.VALID)
    )
    monkeypatch.setattr(evs_mod, "dao", SimpleNamespace(free=fake_free))

    surf = evs_mod.EquityVolSurface().get_vol_surface("SPY US Equity")
    assert not surf.empty
    assert surf.attrs["data_status"] == "DEGRADED"
    assert "LSE Data 3.0" in surf.attrs["source"]
    assert surf.loc["1M", "100%"] == pytest.approx(18.0, abs=0.1)
