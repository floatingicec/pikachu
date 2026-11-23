"""Integration and unit tests for Matrix Orchestrator, Horizon Pivot, and Disk Cache."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from src.backtest.matrix import (
    HORIZON_SPECS,
    MatrixConfig,
    MatrixRunResult,
    StrategyDetail,
    StrategyWindowRow,
    build_horizon_pivot,
    filter_result_by_regime,
    load_matrix_snapshot,
    run_strategy_matrix,
    save_matrix_snapshot,
)


def test_orchestrator_end_to_end_on_live_dao_starter_subset():
    """Verify live DAO end-to-end matrix run across FX Spot, FX Options, and Rates."""
    cfg = MatrixConfig(
        start_date=dt.date(2025, 1, 1),
        end_date=dt.date(2026, 6, 30),
        fx_pairs=["EURUSD"],
        rates_curves=["USD_SOFR"],
        windows=["1W", "2W", "1M", "3M"],
        hedge_mode="both",
        include_dnt=True,
    )
    res = run_strategy_matrix(cfg)
    df = res.summary_df
    assert not df.empty
    assert set(df["asset_class"].unique()) >= {"FX Spot", "FX Options", "Rates"}
    assert set(df["window"].unique()) == {"1W", "2W", "1M", "3M"}
    assert set(df["native_unit"].unique()) >= {"%", "% notional", "bps"}
    # DSR must use total trial count > 1
    assert df["dsr"].notna().all()
    pivot = build_horizon_pivot(df, metric="sharpe")
    assert all(w in pivot.columns for w in ["1W", "2W", "1M", "3M"])


def test_build_horizon_pivot_structure_and_missing_windows():
    """Test horizon pivot with partial windows and different metrics."""
    rows = [
        {
            "asset_class": "FX Spot",
            "instrument": "EURUSD",
            "strategy": "TSMOM",
            "direction": "Dynamic",
            "moneyness": "N/A",
            "strike_mode": "N/A",
            "hedge_mode": "Unhedged",
            "entry_mode": "unconditional",
            "window": "1W",
            "sharpe": 1.25,
            "ann_return_pct": 5.4,
        },
        {
            "asset_class": "FX Spot",
            "instrument": "EURUSD",
            "strategy": "TSMOM",
            "direction": "Dynamic",
            "moneyness": "N/A",
            "strike_mode": "N/A",
            "hedge_mode": "Unhedged",
            "entry_mode": "unconditional",
            "window": "1M",
            "sharpe": 0.85,
            "ann_return_pct": 3.8,
        },
    ]
    df = pd.DataFrame(rows)

    pivot_sharpe = build_horizon_pivot(df, metric="sharpe")
    for w in ["1W", "2W", "1M", "3M"]:
        assert w in pivot_sharpe.columns
    assert float(pivot_sharpe.iloc[0]["1W"]) == pytest.approx(1.25)
    assert float(pivot_sharpe.iloc[0]["1M"]) == pytest.approx(0.85)
    assert pd.isna(pivot_sharpe.iloc[0]["2W"])
    assert pd.isna(pivot_sharpe.iloc[0]["3M"])

    pivot_ret = build_horizon_pivot(df, metric="ann_return_pct")
    assert float(pivot_ret.iloc[0]["1W"]) == pytest.approx(5.4)
    assert float(pivot_ret.iloc[0]["1M"]) == pytest.approx(3.8)


def test_build_horizon_pivot_empty_dataframe():
    """Verify build_horizon_pivot on empty DataFrame returns expected columns."""
    empty_df = pd.DataFrame()
    pivot = build_horizon_pivot(empty_df, metric="sharpe")
    assert all(w in pivot.columns for w in ["1W", "2W", "1M", "3M"])
    assert pivot.empty


def test_filter_result_by_regime():
    """Verify filter_result_by_regime slices metrics according to detail regime_stats."""
    cfg = MatrixConfig(windows=["1W"])
    row = StrategyWindowRow(
        row_id="Test_Row_1",
        asset_class="FX Spot",
        instrument="EURUSD",
        strategy="TSMOM",
        direction="Dynamic",
        moneyness="N/A",
        strike_mode="N/A",
        hedge_mode="Unhedged",
        window="1W",
        entry_mode="unconditional",
        sampling_mode="non_overlapping",
        sharpe=1.5,
        ann_return_pct=10.0,
        data_status="VALID",
    )
    detail = StrategyDetail(
        row_id="Test_Row_1",
        dates=["2025-01-02", "2025-01-03"],
        daily_returns=[0.01, -0.005],
        regime_stats={
            "Low": {"sharpe": 2.2, "ann_return_pct": 15.0, "native_total_pnl": 5.0},
            "Normal": {"sharpe": 1.1, "ann_return_pct": 7.0, "native_total_pnl": 2.0},
            "Crisis": {"sharpe": -0.8, "ann_return_pct": -5.0, "native_total_pnl": -3.0},
        },
        trade_ledger=pd.DataFrame([{"entry_date": "2025-01-02", "net_pnl": 0.01, "regime": "Low"}]),
    )
    res = MatrixRunResult(
        config=cfg,
        rows=[row],
        details={"Test_Row_1": detail},
        n_trials=1,
    )

    df_low = filter_result_by_regime(res, "Low")
    assert not df_low.empty
    assert float(df_low.iloc[0]["sharpe"]) == pytest.approx(2.2)
    assert float(df_low.iloc[0]["ann_return_pct"]) == pytest.approx(15.0)

    df_all = filter_result_by_regime(res, "All")
    assert float(df_all.iloc[0]["sharpe"]) == pytest.approx(1.5)


def test_snapshot_roundtrip_save_and_load(tmp_path, monkeypatch):
    """Test saving and loading matrix snapshots with complete fidelity."""
    cfg = MatrixConfig(
        start_date=dt.date(2025, 1, 1),
        end_date=dt.date(2025, 6, 30),
        fx_pairs=["EURUSD"],
        windows=["1W", "1M"],
    )
    row = StrategyWindowRow(
        row_id="Row_Snap_1",
        asset_class="FX Spot",
        instrument="EURUSD",
        strategy="TSMOM",
        direction="Dynamic",
        moneyness="N/A",
        strike_mode="N/A",
        hedge_mode="Unhedged",
        window="1W",
        entry_mode="unconditional",
        sampling_mode="non_overlapping",
        sharpe=1.35,
        dsr=0.88,
        n_trades=12,
        data_status="VALID",
    )
    detail = StrategyDetail(
        row_id="Row_Snap_1",
        dates=["2025-01-02", "2025-01-03", "2025-01-06"],
        native_equity=[1.0, 1.01, 1.02],
        vol_target_equity=[1.0, 1.02, 1.04],
        drawdown_pct=[0.0, 0.0, 0.0],
        daily_returns=[0.01, 0.01],
        regime_stats={"Low": {"sharpe": 2.0, "n_obs": 10}},
        trade_ledger=pd.DataFrame([{"entry_date": "2025-01-02", "net_pnl": 0.01}]),
    )
    res = MatrixRunResult(
        config=cfg,
        rows=[row],
        details={"Row_Snap_1": detail},
        warnings=["Test warning"],
        n_trials=42,
        data_status="VALID",
    )

    # Override cache directory to tmp_path
    from src.core import config as cfg_module
    monkeypatch.setattr(cfg_module, "PROJECT_ROOT", tmp_path)

    saved_path = save_matrix_snapshot(res, "test_snap_001")
    assert saved_path.exists()
    assert saved_path.suffix == ".json"

    loaded = load_matrix_snapshot("test_snap_001")
    assert loaded is not None
    assert loaded.n_trials == 42
    assert loaded.warnings == ["Test warning"]
    assert len(loaded.rows) == 1
    assert loaded.rows[0].row_id == "Row_Snap_1"
    assert loaded.rows[0].sharpe == pytest.approx(1.35)
    assert loaded.rows[0].dsr == pytest.approx(0.88)
    assert "Row_Snap_1" in loaded.details
    assert loaded.details["Row_Snap_1"].daily_returns == [0.01, 0.01]
    assert not loaded.details["Row_Snap_1"].trade_ledger.empty
    assert loaded.details["Row_Snap_1"].trade_ledger.iloc[0]["net_pnl"] == pytest.approx(0.01)


def test_snapshot_corrupted_or_missing_returns_none(tmp_path, monkeypatch):
    """Test that missing or corrupted snapshot returns None gracefully."""
    from src.core import config as cfg_module
    monkeypatch.setattr(cfg_module, "PROJECT_ROOT", tmp_path)

    # Missing snapshot
    assert load_matrix_snapshot("nonexistent_key_xyz") is None

    # Corrupted snapshot file
    corrupt_file = tmp_path / ".dash_background_cache" / "matrix" / "corrupted_snap.json"
    corrupt_file.parent.mkdir(parents=True, exist_ok=True)
    corrupt_file.write_text("{ this is not valid json :", encoding="utf-8")

    assert load_matrix_snapshot("corrupted_snap") is None


def test_run_strategy_matrix_cache_hit(tmp_path, monkeypatch):
    """Test that use_cache=True returns existing snapshot without re-running data loader."""
    from src.core import config as cfg_module
    monkeypatch.setattr(cfg_module, "PROJECT_ROOT", tmp_path)

    cfg = MatrixConfig(fx_pairs=["EURUSD"], windows=["1W"])
    mock_row = StrategyWindowRow(
        row_id="Cached_Row",
        asset_class="FX Spot",
        instrument="EURUSD",
        strategy="TSMOM",
        direction="Dynamic",
        moneyness="N/A",
        strike_mode="N/A",
        hedge_mode="Unhedged",
        window="1W",
        entry_mode="unconditional",
        sampling_mode="non_overlapping",
        sharpe=2.5,
    )
    res_cached = MatrixRunResult(config=cfg, rows=[mock_row], details={}, n_trials=1)
    save_matrix_snapshot(res_cached, "cached_matrix_test")

    mock_dao = MagicMock()
    # Call run_strategy_matrix with use_cache=True; dao_client should NOT be accessed
    result = run_strategy_matrix(cfg, dao_client=mock_dao, use_cache=True, cache_key="cached_matrix_test")
    assert result.rows[0].row_id == "Cached_Row"
    mock_dao.get_daily_prices.assert_not_called()


def test_run_strategy_matrix_asset_class_filtering():
    """Verify that selecting only FX Spot excludes FX Options and Rates runners."""
    cfg = MatrixConfig(
        start_date=dt.date(2025, 1, 1),
        end_date=dt.date(2025, 3, 31),
        asset_classes=["FX Spot"],
        fx_pairs=["EURUSD"],
        rates_curves=["USD_SOFR"],
        windows=["1W"],
    )
    res = run_strategy_matrix(cfg)
    df = res.summary_df
    assert not df.empty
    assert set(df["asset_class"].unique()) == {"FX Spot"}


def test_cross_matrix_dsr_recomputed_with_total_trials():
    """Verify that DSR is honestly deflated using total count of valid rows across the run."""
    cfg = MatrixConfig(
        start_date=dt.date(2025, 1, 1),
        end_date=dt.date(2025, 3, 31),
        asset_classes=["FX Spot"],
        fx_pairs=["EURUSD"],
        windows=["1W", "2W"],
    )
    res = run_strategy_matrix(cfg)
    valid_count = len([r for r in res.rows if r.data_status == "VALID"])
    assert res.n_trials == max(1, valid_count)
    for r in res.rows:
        if r.data_status == "VALID" and r.row_id in res.details:
            assert r.dsr is not None


def test_run_strategy_matrix_with_valid_stub_dao_evaluates_cross_matrix_dsr():
    """Verify that with valid market bundle, n_trials reflects all valid rows and DSR deflates."""
    idx = pd.bdate_range("2025-01-02", periods=60)
    data_map = {
        "EURUSD Curncy": pd.Series(np.linspace(1.05, 1.10, len(idx)), index=idx),
        "EUR1M Curncy": pd.Series(15.0, index=idx),
        "EURUSDV1W Curncy": pd.Series(8.0, index=idx),
        "EURV1M Curncy": pd.Series(8.5, index=idx),
        "EURV3M Curncy": pd.Series(9.0, index=idx),
        "USOSFR1 Curncy": pd.Series(4.50, index=idx),
        "USOSFR2 Curncy": pd.Series(4.30, index=idx),
        "USOSFR5 Curncy": pd.Series(4.10, index=idx),
        "USOSFR10 Curncy": pd.Series(4.20, index=idx),
    }

    class _StubMarket:
        def history(self, *, symbols, start, end, fields=("close_price",), policy=None, **kwargs):
            if len(fields) > 1:
                cols = {}
                for s in symbols:
                    for f in fields:
                        cols[(s, f)] = data_map.get(s, pd.Series(1.0, index=idx))
                df = pd.DataFrame(cols, index=idx)
                df.columns = pd.MultiIndex.from_tuples(df.columns)
            else:
                df = pd.DataFrame({s: data_map.get(s, pd.Series(1.0, index=idx)) for s in symbols}, index=idx)
            return type("R", (), {"data": df, "status": "VALID"})()

    class _StubRef:
        def instruments(self, symbols=()):
            avail = sorted(data_map.keys())
            if symbols:
                avail = [s for s in avail if s in set(symbols)]
            return type("R", (), {"data": pd.DataFrame({"symbol": avail})})()

    class _StubDAO:
        market = _StubMarket()
        reference = _StubRef()
        datasets = type(
            "D",
            (),
            {"load": staticmethod(lambda *a, **k: type("R", (), {"data": pd.DataFrame()})())},
        )()

    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["EURUSD"],
        rates_curves=["USD_SOFR"],
        windows=["1W", "1M"],
        asset_classes=["FX Spot", "Rates"],
    )
    res = run_strategy_matrix(cfg, dao_client=_StubDAO())
    valid_rows = [r for r in res.rows if r.data_status == "VALID"]
    assert len(valid_rows) > 0
    assert res.n_trials == len(valid_rows)
    assert res.n_trials > 1
    for r in valid_rows:
        assert r.dsr is not None
        assert 0.0 <= r.dsr <= 1.0

