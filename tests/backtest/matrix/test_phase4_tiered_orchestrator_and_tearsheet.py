"""Unified Phase 2 (Step 3B) tests: PIT metadata propagation, tiered matrix validation & HTML5 tearsheet."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from src.backtest.data import BacktestData
from src.backtest.engine import run_backtest
from src.backtest.matrix import MatrixConfig, MatrixRunResult, StrategyDetail, StrategyWindowRow
from src.backtest.matrix.orchestrator import (
    _recompute_cross_matrix_dsr,
    _run_tiered_matrix_validation,
    export_matrix_html_tearsheet,
    load_matrix_snapshot,
    save_matrix_snapshot,
)
from src.data.access import DataStatus


def test_backtest_data_and_engine_propagate_degraded_grading_and_snapshots():
    dates = pd.bdate_range("2024-01-02", periods=60)
    prices = pd.DataFrame({"EURUSD Curncy": np.linspace(1.05, 1.12, 60)}, index=dates)
    fake_res = SimpleNamespace(
        data=prices,
        status=DataStatus.DEGRADED,
        snapshot_id="snap_pit_20240401_001",
        pit_grading=2,
        warnings=("REVISED_PROXY_LAG_SHIFTED", "PIT_FALLBACK_NULL_AVAILABLE_AT"),
        source="test_dao",
    )
    fake_dao = SimpleNamespace(
        market=SimpleNamespace(history=lambda **kw: fake_res),
    )
    bt = BacktestData(data_access=fake_dao)
    bt.load_from_sql(["EURUSD Curncy"], "2024-01-02", "2024-04-01")
    assert bt.data_grading == 2
    assert bt.data_status == "DEGRADED"
    assert "snap_pit_20240401_001" in bt.data_snapshot_ids
    assert "PIT_FALLBACK_NULL_AVAILABLE_AT" in bt.pit_warnings

    res = run_backtest(
        data=bt, strategy="sma_crossover", strategy_params={"fast_period": 5, "slow_period": 15}, verbose=False,
    )
    assert res.data_grading == 2
    assert res.data_status == "DEGRADED"
    assert "snap_pit_20240401_001" in res.data_snapshot_ids
    assert "PIT_FALLBACK_NULL_AVAILABLE_AT" in res.pit_warnings


def test_tiered_matrix_validation_fast_vs_full_snapshot_roundtrip_and_tearsheet(tmp_path: Path):
    rng = np.random.default_rng(77)
    dates = pd.bdate_range("2020-01-02", periods=300)
    date_strs = [d.strftime("%Y-%m-%d") for d in dates]
    rows, details = [], {}
    for i in range(3):
        rid = f"FX_EURUSD_TSMOM_{i}"
        rets = rng.normal(0.0008 - 0.0002 * i, 0.008, size=len(dates))
        eq = np.cumprod(1.0 + rets)
        rows.append(
            StrategyWindowRow(
                row_id=rid, asset_class="FX Spot", instrument="EURUSD", strategy=f"TSMOM_{i}",
                direction="Dynamic", moneyness="N/A", strike_mode="N/A", hedge_mode="Unhedged",
                window="1M", entry_mode="unconditional", sampling_mode="non_overlapping",
                sharpe=float(np.mean(rets) / np.std(rets, ddof=1) * np.sqrt(252.0)),
                n_trades=20, data_status="VALID",
            )
        )
        details[rid] = StrategyDetail(
            row_id=rid, dates=date_strs, native_equity=eq.tolist(),
            vol_target_equity=eq.tolist(), drawdown_pct=np.zeros(len(dates)).tolist(),
            daily_returns=rets.tolist(),
        )

    n_trials = _recompute_cross_matrix_dsr(rows, details)
    assert n_trials == 3 and all(r.dsr is not None for r in rows)

    cfg_fast = MatrixConfig(windows=["1M"], validation_tier="fast")
    res_fast = MatrixRunResult(
        config=cfg_fast, rows=rows, details=details, n_trials=3,
        data_snapshot_ids=["snap_fx_001", "snap_rates_002"], data_grading=1,
    )
    rep_fast = _run_tiered_matrix_validation(res_fast, cfg_fast)
    assert rep_fast["tier"] == "fast"
    assert rep_fast["bootstrap"]["n_bootstrap"] == 200
    assert [r["multiplier"] for r in rep_fast["cost_stress"]["rows"]] == [1.0, 2.0, 3.0]
    assert "promotion_decision" in rep_fast

    cfg_full = MatrixConfig(windows=["1M"], validation_tier="full")
    res_full = MatrixRunResult(
        config=cfg_full, rows=rows, details=details, n_trials=3,
        data_snapshot_ids=["snap_fx_001"], data_grading=2, data_status="DEGRADED",
        pit_warnings=["PIT_FALLBACK_NULL_AVAILABLE_AT"],
    )
    rep_full = _run_tiered_matrix_validation(res_full, cfg_full)
    assert rep_full["tier"] == "full"
    assert rep_full["bootstrap"]["n_bootstrap"] == 1000
    assert [r["multiplier"] for r in rep_full["cost_stress"]["rows"]] == [1.0, 2.0, 3.0, 5.0]
    assert rep_full["promotion_decision"]["approved"] is False
    assert "data_integrity" in rep_full["promotion_decision"]["failed_gates"]

    res_full.validation_report = rep_full
    # Strict JSON round-trip (allow_nan=False) preserves snapshot IDs, grading, pit_warnings, and validation_report
    cache_key = "test_phase4_step3b_roundtrip"
    snap_path = save_matrix_snapshot(res_full, cache_key=cache_key)
    try:
        from src.backtest.matrix.orchestrator import _SNAPSHOT_MEMORY_CACHE
        _SNAPSHOT_MEMORY_CACHE.pop(cache_key, None)
        loaded = load_matrix_snapshot(cache_key)
        assert loaded is not None
        assert loaded.data_snapshot_ids == ["snap_fx_001"]
        assert loaded.data_grading == 2
        assert loaded.pit_warnings == ["PIT_FALLBACK_NULL_AVAILABLE_AT"]
        assert loaded.validation_report is not None
        assert loaded.validation_report["tier"] == "full"
    finally:
        if snap_path.exists():
            snap_path.unlink(missing_ok=True)

    html = export_matrix_html_tearsheet(res_full, output_path=tmp_path / "matrix_tear.html")
    assert "snap_fx_001" in html
    assert "BLOCKED" in html
    assert "PIT_FALLBACK_NULL_AVAILABLE_AT" in html
