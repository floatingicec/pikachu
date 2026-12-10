"""Tests for DAO-first availability checking, delta ingestion, FX/Rates DAO routing, and live turn stripping."""
from __future__ import annotations

import datetime as dt
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
import uuid

import pandas as pd
import pytest
from sqlalchemy import create_engine

from src.analytics.engines.fx_points_engine import FXPointsEngine
from src.data.access.contracts import DatasetRegistry
from src.data.access.providers.base import ProviderBatch, ProviderResponseError
from src.data.access.quality import AlertManager, QualityEngine
from src.data.access.query import QueryCoordinator
from src.data.access.requests import HistoryRequest
from src.data.access.storage import CanonicalBatch, MariaDBMarketStore, RawParquetStore
from src.data.access.types import AccessPolicy, DataStatus
from src.pricing.rates import live_curve_loader as lcl
from src.pricing.turn_predictor import TurnPredictor
from src.strategies.fwdscanner import ForwardScanner
from src.strategies.turn_detector import get_standard_pillar_dates

CONTRACTS_DIR = Path(__file__).resolve().parents[2] / "config" / "data_contracts"


def _build_isolated_coordinator(tmp_path: Path, provider_fn):
    engine = create_engine(f"sqlite:///{tmp_path / 'dao_test.db'}")
    store = MariaDBMarketStore(engine)
    raw_store = RawParquetStore(tmp_path / "raw")
    registry = DatasetRegistry.from_directory(CONTRACTS_DIR)
    calls: list[HistoryRequest] = []

    class _StubProvider:
        name = "bloomberg"

        def health(self):
            return MagicMock(available=True)

        def fetch_history(self, request: HistoryRequest) -> ProviderBatch:
            calls.append(request)
            frame = provider_fn(request)
            if frame is None or frame.empty:
                raise ProviderResponseError("no rows")
            return ProviderBatch(
                request_id=uuid.uuid4().hex, provider="bloomberg", request=request, frame=frame,
                received_at=datetime.now(timezone.utc), provider_timestamp=datetime.now(timezone.utc),
                symbol_map={s: s for s in request.symbols}, raw_metadata={},
            )

    coord = QueryCoordinator(
        registry=registry,
        providers={"bloomberg": _StubProvider()},
        canonical_store=store,
        raw_store=raw_store,
        quality_engine=QualityEngine(),
        alerts=AlertManager(),
        calendar=lambda req, _c: pd.bdate_range(req.start, req.end).date,
        clock=lambda: datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc),
    )
    return coord, store, calls


def _seed_symbol_rows(store: MariaDBMarketStore, sym: str, dates: list[dt.date], vals: list[float]) -> None:
    df = pd.DataFrame([
        {
            "symbol": sym, "field": "close_price", "trade_date": d,
            "open_price": v, "high_price": v, "low_price": v, "close_price": v, "volume": 100,
        }
        for d, v in zip(dates, vals)
    ])
    req = HistoryRequest(symbols=(sym,), start=dates[0], end=dates[-1], fields=("close_price",))
    now = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)
    batch = CanonicalBatch(
        request=req, frame=df, source="bloomberg", contract_version=1,
        provider_timestamp=now, available_at=now, ingested_at=now,
        quality_status=DataStatus.VALID, coverage=1.0, raw_uri="seed://test",
        content_hash="0" * 64, dataset_id="market.daily_prices",
    )
    with patch.object(MariaDBMarketStore, "publish_version", store.__class__.publish_version):
        store.publish_version(batch)


class TestDaoAvailabilityAndDeltaIngestion:
    def test_fresh_symbols_make_zero_provider_calls(self, tmp_path):
        d_list = [d.date() for d in pd.bdate_range("2026-11-30", "2026-12-04")]
        coord, store, calls = _build_isolated_coordinator(tmp_path, lambda req: pd.DataFrame())
        _seed_symbol_rows(store, "USDCNH Curncy", d_list, [7.10 + i * 0.01 for i in range(len(d_list))])

        req = HistoryRequest(symbols=("USDCNH Curncy",), start=d_list[0], end=d_list[-1], fields=("close_price",))
        res = coord.ensure_history(req, allow_ingest=True, fresh_as_of=dt.date(2026, 12, 4))
        assert len(calls) == 0
        assert res.status == DataStatus.VALID
        assert res.source == "canonical_db"
        assert float(res.data["USDCNH Curncy"].dropna().iloc[-1]) == pytest.approx(7.14)

    def test_mixed_fresh_stale_missing_ingests_only_deltas_and_caches(self, tmp_path):
        fresh_d = [d.date() for d in pd.bdate_range("2026-12-01", "2026-12-04")]
        stale_d = [d.date() for d in pd.bdate_range("2026-12-01", "2026-12-02")]

        def _fake_prov(req: HistoryRequest) -> pd.DataFrame:
            rows = []
            for s in req.symbols:
                if s == "BADTICKER Curncy":
                    continue
                for dt_val in pd.bdate_range(req.start, req.end):
                    rows.append({"symbol": s, "trade_date": dt_val.date(), "close_price": 4.25 if "CNH" in s else 3.55})
            return pd.DataFrame(rows)

        coord, store, calls = _build_isolated_coordinator(tmp_path, _fake_prov)
        _seed_symbol_rows(store, "FRESH Curncy", fresh_d, [7.80 + i * 0.01 for i in range(len(fresh_d))])
        _seed_symbol_rows(store, "STALE_CNH Curncy", stale_d, [4.20, 4.21])

        orig_pub = MariaDBMarketStore.publish_version
        with patch.object(MariaDBMarketStore, "publish_version", orig_pub):
            req = HistoryRequest(
                symbols=("FRESH Curncy", "STALE_CNH Curncy", "MISSING Curncy", "BADTICKER Curncy"),
                start=dt.date(2026, 12, 1), end=dt.date(2026, 12, 4), fields=("close_price",),
            )
            res = coord.ensure_history(req, allow_ingest=True, fresh_as_of=dt.date(2026, 12, 4))
            assert res.status == DataStatus.DEGRADED
            assert "BADTICKER Curncy" in res.missing
            assert all("FRESH Curncy" not in c.symbols for c in calls)
            stale_calls = [c for c in calls if "STALE_CNH Curncy" in c.symbols]
            assert len(stale_calls) == 1
            assert stale_calls[0].start == dt.date(2026, 12, 3)

            calls.clear()
            req2 = HistoryRequest(
                symbols=("FRESH Curncy", "STALE_CNH Curncy", "MISSING Curncy"),
                start=dt.date(2026, 12, 1), end=dt.date(2026, 12, 4), fields=("close_price",),
            )
            res2 = coord.ensure_history(req2, allow_ingest=True, fresh_as_of=dt.date(2026, 12, 4))
            assert len(calls) == 0
            assert res2.status == DataStatus.VALID
            assert res2.source == "canonical_db"

    def test_backtest_policy_never_triggers_provider(self, tmp_path):
        coord, store, calls = _build_isolated_coordinator(tmp_path, lambda req: pd.DataFrame())
        req = HistoryRequest(
            symbols=("USDCNH Curncy",), start=dt.date(2026, 12, 1), end=dt.date(2026, 12, 4),
            fields=("close_price",), policy=AccessPolicy.BACKTEST,
        )
        res = coord.ensure_history(req, allow_ingest=True)
        assert len(calls) == 0
        assert res.status == DataStatus.UNAVAILABLE


class TestRatesAndForwardScannerDaoRouting:
    def test_live_curve_loader_routes_through_dao_latest_quotes(self):
        lcl.clear_rate_curve_cache()
        fake_res = MagicMock(
            data={"SOFRRATE Index": 4.19, "USOSFRA Curncy": 4.17, "USOSFRC Curncy": 100.0},
            source="canonical_db+bloomberg",
        )
        try:
            with patch("src.pricing.rates.live_curve_loader.dao") as mock_dao:
                mock_dao.market.latest_quotes.return_value = fake_res
                pillars, src = lcl.fetch_currency_rate_pillars("USD", allow_static_fallback=False)
            assert mock_dao.market.latest_quotes.called
            assert pillars["ON"] == pytest.approx(4.19)
            assert pillars["1M"] == pytest.approx(4.17)
            assert "3M" not in pillars  # 100.0 rejected by rate sanity guard
            assert src == "bloomberg"
        finally:
            lcl.clear_rate_curve_cache()

    def test_forward_scanner_routes_via_dao_ensure_history(self):
        idx = pd.bdate_range("2026-11-25", "2026-12-04")
        df_mock = pd.DataFrame({
            "USDHKD Curncy": [7.8343] * len(idx),
            "HKDSN Curncy": [-2.51] * len(idx),
            "HKD1W Curncy": [-19.62] * len(idx),
            "HKD3W Curncy": [-52.50] * len(idx),
            "HKD1M Curncy": [-54.35] * len(idx),
            "HKD3M Curncy": [-214.04] * len(idx),
            "HKD12M Curncy": [-736.73] * len(idx),
            "HIHD03M Index": [3.5881] * len(idx),
        }, index=idx)
        fake_res = MagicMock(data=df_mock, source="canonical_db+bloomberg")
        with patch("src.strategies.fwdscanner.dao") as mock_dao, \
             patch("src.strategies.fwdscanner.fetch_curve_for_ccy", side_effect=[{"1M": 4.18, "3M": 4.27}, {"1M": 3.53, "3M": 3.59}]):
            mock_dao.market.ensure_history.return_value = fake_res
            scanner = ForwardScanner(ccy_pair="USDHKD")
            curr_fwd, _hp, _hs, _bd, _qd, _hq = scanner._fetch_data()
        assert mock_dao.market.ensure_history.called
        assert scanner.spot == pytest.approx(7.8343)
        assert "HKDSN Curncy" in curr_fwd.index
        assert "HKD3W Curncy" in curr_fwd.index
        assert curr_fwd.loc["HKD1M Curncy", "DS132"] >= 28


class TestLiveMarketTurnStripping:
    def test_usdhkd_and_usdcnh_2026_12_04_live_turn_stripping(self):
        v_dt = dt.date(2026, 12, 4)
        hkd_map = get_standard_pillar_dates(v_dt, "USDHKD", ["Spot", "1W", "2W", "3W", "1M", "2M", "3M"])
        hkd_pts = {"Spot": 0.0, "1W": -19.62, "2W": -38.00, "3W": -52.50, "1M": -54.35, "2M": -142.25, "3M": -214.04}
        turns_hkd = TurnPredictor.resolve_turns(
            pair="USDHKD", start_date=v_dt, end_date=v_dt + dt.timedelta(days=90), spot=7.8343,
            hist_tn=pd.Series(dtype=float),
            pillar_dates=[hkd_map[k] for k in hkd_pts], pillar_points=[hkd_pts[k] for k in hkd_pts],
        )
        ye_hkd = next(t for t in turns_hkd if t.get("turn_type") == "Year-End")
        assert ye_hkd["source"] == "market_implied_live"
        assert ye_hkd["jump_rate_bps"] > 150.0
        assert ye_hkd["rich_cheap_bps"] > 80.0  # Rich vs 70 bps prior

        cnh_map = get_standard_pillar_dates(v_dt, "USDCNH", ["Spot", "1W", "2W", "3W", "1M", "2M", "3M"])
        cnh_pts = {"Spot": 0.0, "1W": -39.00, "2W": -79.03, "3W": -117.72, "1M": -171.97, "2M": -383.33, "3M": -491.51}
        turns_cnh = TurnPredictor.resolve_turns(
            pair="USDCNH", start_date=v_dt, end_date=v_dt + dt.timedelta(days=90), spot=6.6661,
            hist_tn=pd.Series(dtype=float),
            pillar_dates=[cnh_map[k] for k in cnh_pts], pillar_points=[cnh_pts[k] for k in cnh_pts],
        )
        ye_cnh = next(t for t in turns_cnh if t.get("turn_type") == "Year-End")
        assert ye_cnh["source"] == "market_implied_live"
        assert abs(ye_cnh["jump_rate_bps"]) < 40.0
        assert ye_cnh["rich_cheap_bps"] < -60.0  # Cheap vs 110 bps prior

    def test_call_override_beats_market_implied_live(self):
        v_dt = dt.date(2026, 12, 4)
        hkd_map = get_standard_pillar_dates(v_dt, "USDHKD", ["Spot", "1W", "2W", "3W", "1M", "2M"])
        hkd_pts = {"Spot": 0.0, "1W": -19.62, "2W": -38.00, "3W": -52.50, "1M": -54.35, "2M": -142.25}
        turns = TurnPredictor.resolve_turns(
            pair="USDHKD", start_date=v_dt, end_date=v_dt + dt.timedelta(days=60), spot=7.8343,
            hist_tn=pd.Series(dtype=float),
            turn_overrides={"Year-End": {"jump_rate_bps": 125.0, "note": "desk view"}},
            pillar_dates=[hkd_map[k] for k in hkd_pts], pillar_points=[hkd_pts[k] for k in hkd_pts],
        )
        ye = next(t for t in turns if t.get("turn_type") == "Year-End")
        assert ye["source"] == "call_override"
        assert ye["jump_rate_bps"] == pytest.approx(125.0)
        assert ye["market_implied_bps"] > 150.0


class TestRatesWiringInLadder:
    def test_ladder_uses_rates_curve_engine_not_hardcoded_defaults(self):
        eng = FXPointsEngine()
        with patch("src.analytics.engines.rates_curve_engine.RatesCurveEngine.fetch_rates", side_effect=[({"3M": 4.27}, "canonical_db"), ({"3M": 3.59}, "canonical_db")]) as mock_fetch:
            b_rate, q_rate = eng._resolve_benchmark_rates("USDHKD")
        assert mock_fetch.call_count == 2
        assert b_rate == pytest.approx(0.0427)
        assert q_rate == pytest.approx(0.0359)
