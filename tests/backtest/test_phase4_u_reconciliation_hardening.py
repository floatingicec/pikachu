# -*- coding: utf-8 -*-
"""Regression tests for the 7 Phase 4 hardening fixes reconciled from U:\\PythonN."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd

from src.backtest.data import BacktestData
from src.backtest.engine import BacktestResult, _extract_data_pit_kwargs
from src.backtest.event_study_engine import _infer_rates_tenor_years
from src.backtest.matrix.orchestrator import _build_guarded_matrix_panel, _resolve_matrix_tc_bps
from src.backtest.matrix.types import MatrixConfig, StrategyDetail, StrategyWindowRow
from src.backtest.metrics import PerformanceMetrics
from src.backtest.validation import _eval_oos_candidate, _render_provenance_and_promotion_html
from src.backtest.validation_pillars import (
    bootstrap_input_series_strategy,
    run_cost_stress_from_pnl_vector,
)
from src.dash_app.components.backtest_robustness_panel import render_stress_and_crisis_view


def test_curve_proxy_provenance_and_tearsheet_badge():
    bd = BacktestData()
    res = SimpleNamespace(
        snapshot_id="snap-1",
        status="VALID",
        pit_grading=1,
        warnings=["CURVE_PROXY: synthetic spot fallback used"],
    )
    bd._record_pit_metadata(res, ctx=None, dataset_name="curves.snapshots")
    assert bd.is_curve_proxy is True
    pit = _extract_data_pit_kwargs(bd)
    assert pit["is_curve_proxy"] is True
    br = BacktestResult(is_curve_proxy=pit["is_curve_proxy"], data_grading=1)
    assert br.to_dict()["is_curve_proxy"] is True

    html_out = _render_provenance_and_promotion_html(
        ["snap-1"],
        data_grading=1,
        promotion_decision={
            "status": "BLOCKED",
            "failed_gates": ["data_integrity"],
            "gate_details": {"data_integrity": {"is_curve_proxy": True}},
        },
        pit_warnings=["CURVE_PROXY"],
    )
    assert "PROXY / RESEARCH ONLY" in html_out


def test_metrics_sanitize_inf_and_small_samples():
    rets = pd.Series([0.01, np.inf, -np.inf, -0.005], index=pd.date_range("2026-01-01", periods=4))
    pm = PerformanceMetrics(returns=rets, risk_free_rate=0.0)
    assert pm.num_periods == 2
    assert np.isfinite(pm.total_return)
    assert np.isfinite(pm.sharpe_ratio)
    assert pm.skewness == 0.0
    assert pm.kurtosis == 0.0
    assert np.isfinite(pm.var_95)
    assert np.isfinite(pm.cvar_95)


def test_bootstrap_rejects_nonfinite_secondary_leg():
    idx = pd.date_range("2026-01-01", periods=40, freq="B")
    p1 = np.linspace(100.0, 120.0, 40)
    p2 = np.linspace(1.0, 1.2, 40)
    p2[15] = np.inf
    bd = BacktestData()
    bd.load_from_dataframe(pd.DataFrame({"open_price": p1, "high_price": p1, "low_price": p1, "close_price": p1}, index=idx), symbol="SYM_A")
    bd.load_from_dataframe(pd.DataFrame({"open_price": p2, "high_price": p2, "low_price": p2, "close_price": p2}, index=idx), symbol="SYM_B")
    out = bootstrap_input_series_strategy(bd, "ma_crossover", {"fast_window": 5, "slow_window": 10}, n_bootstrap=10, symbol=None)
    assert out["data_status"] == "UNAVAILABLE"


def test_cost_stress_returns_are_net_and_ge_2x_fallback():
    idx = pd.date_range("2026-01-01", periods=30, freq="B")
    pos = pd.Series([0.0, 1.0, 1.0, -1.0, 0.0] * 6, index=idx)
    strat_ret = pd.Series(0.002, index=idx)
    df = pd.DataFrame({"strategy_return": strat_ret, "position": pos}, index=idx)

    res_net = run_cost_stress_from_pnl_vector(df, base_cost_bps=10.0, multipliers=(1.0, 2.5), returns_are_net=True)
    assert res_net["data_status"] == "VALID"
    assert res_net["warning"] is None
    assert abs(res_net["rows"][0]["total_return"] - ((1.0 + 0.002) ** 30 - 1.0)) < 1e-9

    res_gross = run_cost_stress_from_pnl_vector(df, base_cost_bps=10.0, multipliers=(1.0, 2.5), returns_are_net=False)
    assert res_gross["warning"] is not None
    assert res_gross["rows"][0]["total_return"] < res_net["rows"][0]["total_return"]


def test_matrix_short_history_guard_and_em_options_tc():
    cfg = MatrixConfig(spot_tc_bps=1.5, em_spot_tc_bps=6.0, option_tc_vol_pts=0.25, rates_tc_bps=0.75)
    def _row(row_id, asset_class, instrument, strategy):
        return StrategyWindowRow(
            row_id=row_id, asset_class=asset_class, instrument=instrument, strategy=strategy,
            window="1Y", direction="Long", moneyness="ATM", strike_mode="Fixed",
            hedge_mode="Unhedged", entry_mode="Daily", sampling_mode="Close", data_status="VALID",
        )

    r_rates = _row("r", "Rates", "USD", "fly")
    r_em = _row("e", "FX Spot", "USDKRW", "carry")
    r_opt = _row("o", "FX Options", "EURUSD", "strangle")
    assert _resolve_matrix_tc_bps(r_rates, cfg) == 0.75
    assert _resolve_matrix_tc_bps(r_em, cfg) == 6.0
    assert _resolve_matrix_tc_bps(r_opt, cfg) == 5.0

    def _det(row_id, n):
        dates = [d.strftime("%Y-%m-%d") for d in pd.date_range("2025-01-01", periods=n, freq="B")]
        return StrategyDetail(row_id=row_id, dates=dates, daily_returns=[0.001] * n)

    rows = [_row("long1", "FX Spot", "EURUSD", "s"), _row("long2", "FX Spot", "USDJPY", "s"), _row("short1", "FX Spot", "USDTHB", "s")]
    details = {"long1": _det("long1", 100), "long2": _det("long2", 100), "short1": _det("short1", 25)}
    panel, warns = _build_guarded_matrix_panel(rows, details)
    assert list(panel.columns) == ["long1", "long2"]
    assert any("short1" in w for w in warns)


def test_event_study_subyear_month_tenors():
    assert abs(_infer_rates_tenor_years("USOSFR3M") - 0.25) < 1e-6
    assert abs(_infer_rates_tenor_years("USGG6MO") - 0.5) < 1e-6
    assert abs(_infer_rates_tenor_years("USGG10YR") - 10.0) < 1e-6


def test_eval_oos_candidate_date_aligns_async_calendars(monkeypatch):
    import src.backtest.engine as eng_mod

    idx_a = pd.date_range("2026-01-01", periods=60, freq="B")
    idx_b = idx_a[10:]
    bd = BacktestData()
    bd.load_from_dataframe(pd.DataFrame({"close_price": np.linspace(1, 2, len(idx_a))}, index=idx_a), symbol="A")
    bd.load_from_dataframe(pd.DataFrame({"close_price": np.linspace(1, 2, len(idx_b))}, index=idx_b), symbol="B")
    all_dates = sorted({d for df in bd.data.values() for d in df.index})
    splits = [(np.arange(0, 30), np.arange(30, 50))]
    captured = {}

    def _fake_run(data, strategy, **kwargs):
        captured["A_min"] = data.data["A"].index.min()
        captured["B_min"] = data.data["B"].index.min()
        captured["B_max"] = data.data["B"].index.max()
        return SimpleNamespace(returns=pd.Series(0.001, index=all_dates[30:50]))

    monkeypatch.setattr(eng_mod, "run_backtest", _fake_run)
    res = _eval_oos_candidate(
        bd, all_dates, splits, "momentum", {"lookback": 5}, "t0", "lookback", None,
        100000.0, 0.0, 0.0, "vectorized", None, "A", lambda st, p, bt_data, symbol: SimpleNamespace(),
    )
    assert res is not None
    assert captured["B_min"] >= captured["A_min"]
    assert captured["B_max"] <= all_dates[49]


def test_cost_gate_badge_shows_na_when_unavailable():
    view = render_stress_and_crisis_view({"crisis_windows": {}}, {"data_status": "UNAVAILABLE", "rows": []})
    text = repr(view)
    assert "N/A" in text
    assert "'FAIL'" not in text
