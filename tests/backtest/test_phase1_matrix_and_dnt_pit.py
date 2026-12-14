"""Phase 1 Task 5 PIT invariance and zero-lookahead tests for matrix runners and DNT backtester."""

from __future__ import annotations

import datetime as dt
import logging

import numpy as np
import pandas as pd
import pytest

from src.backtest.dnt_barrier_backtester import DNTBarrierBacktester
from src.backtest.matrix.data_loader import (
    load_matrix_market_bundle,
    resolve_fx_vol_aliases,
)
from src.backtest.matrix.fx_option_runner import run_fx_option_matrix
from src.backtest.matrix.fx_spot_runner import run_fx_spot_matrix
from src.backtest.matrix.metrics_adapter import _compute_return_kpis
from src.backtest.matrix.rates_fly_runner import (
    _extract_funding_series,
    run_rates_fly_matrix,
)
from src.backtest.matrix.types import (
    FXPairDataset,
    MatrixConfig,
    RatesCurveDataset,
)
from src.data.access.types import AccessPolicy, DataStatus


def test_rates_fly_funding_series_never_backfills_future_rates():
    idx = pd.bdate_range("2025-01-02", periods=10)
    raw = pd.Series([np.nan, np.nan, 4.25, 4.25, 4.30, 4.30, 4.30, 4.30, 4.30, 4.30], index=idx)
    res1 = _extract_funding_series(raw, idx)
    raw_shock = raw.copy()
    raw_shock.iloc[2:] += 3.0
    res2 = _extract_funding_series(raw_shock, idx)
    assert pd.isna(res1.iloc[0]) and pd.isna(res1.iloc[1])
    assert pd.isna(res2.iloc[0]) and pd.isna(res2.iloc[1])


def test_metrics_adapter_vol_target_scaling_is_strictly_causal():
    r1 = np.array([0.002, -0.001, 0.003, -0.002, 0.001] * 12, dtype=float)
    r2 = r1.copy()
    r2[40:] *= 15.0  # Huge future volatility regime shift at bar 40
    k1 = _compute_return_kpis(r1, target_vol_pct=10.0)
    k2 = _compute_return_kpis(r2, target_vol_pct=10.0)
    # Causal equity path up to bar 39 MUST be identical despite future shock at bar 40!
    eq1 = np.asarray(k1["vol_target_equity"], dtype=float)[:40]
    eq2 = np.asarray(k2["vol_target_equity"], dtype=float)[:40]
    np.testing.assert_allclose(eq1, eq2, atol=1e-12)


def test_metrics_adapter_bps_scale_stream_hits_target_vol_and_stays_causal():
    rng = np.random.default_rng(7)
    r_bps = rng.normal(0.0, 2.0, size=180)
    k1 = _compute_return_kpis(r_bps, target_vol_pct=10.0)
    assert 5.0 <= k1["ann_vol_pct"] <= 20.0
    r_bps_shock = r_bps.copy()
    r_bps_shock[100:] *= 10.0
    k2 = _compute_return_kpis(r_bps_shock, target_vol_pct=10.0)
    eq1 = np.asarray(k1["vol_target_equity"], dtype=float)[:100]
    eq2 = np.asarray(k2["vol_target_equity"], dtype=float)[:100]
    np.testing.assert_allclose(eq1, eq2, atol=1e-12)


def test_matrix_config_defaults_to_t_plus_1_execution():
    cfg = MatrixConfig()
    assert cfg.execution_lag_bars == 1


def test_dnt_backtester_has_no_synthetic_fallback():
    assert not hasattr(DNTBarrierBacktester, "_generate_synthetic_fallback")


def test_fx_spot_runner_execution_lag_enters_at_t0_plus_1():
    idx = pd.bdate_range("2025-01-02", periods=30)
    # Jump on bar 1 so t0=0 -> entry at t=1 sees spot 1.20, NOT 1.00
    spot_vals = [1.00] + [1.20] * 29
    spot = pd.Series(spot_vals, index=idx, dtype=float)
    ds = FXPairDataset(
        pair="EURUSD",
        spot=spot,
        carry_diff=pd.Series(0.0, index=idx),
        rd=pd.Series(0.02, index=idx),
        rf=pd.Series(0.02, index=idx),
        vols={},
        data_status="VALID",
        data_provenance="DAO Spot",
    )
    cfg_t1 = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1W"],
        spot_tc_bps=0.0,
    )
    assert cfg_t1.execution_lag_bars == 1
    rows, details = run_fx_spot_matrix(ds, cfg_t1)
    long_row = next(r for r in rows if r.strategy == "Long Spot+Carry")
    detail = details[long_row.row_id]
    ledger = detail.trade_ledger
    assert not ledger.empty
    assert pd.Timestamp(ledger["entry_date"].iloc[0]) == idx[1]
    assert ledger["entry_spot"].iloc[0] == pytest.approx(1.20)
    # No PnL booked on signal bar 0 or entry bar 1
    assert detail.daily_returns[0] == 0.0
    assert detail.daily_returns[1] == 0.0

    # Explicit lag=0 still enters at t0=0
    cfg_t0 = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1W"],
        spot_tc_bps=0.0,
        execution_lag_bars=0,
    )
    rows0, details0 = run_fx_spot_matrix(ds, cfg_t0)
    long_row0 = next(r for r in rows0 if r.strategy == "Long Spot+Carry")
    ledger0 = details0[long_row0.row_id].trade_ledger
    assert pd.Timestamp(ledger0["entry_date"].iloc[0]) == idx[0]
    assert ledger0["entry_spot"].iloc[0] == pytest.approx(1.00)


def test_dnt_backtester_fails_closed_on_dao_failure_without_synthetic_prices(caplog):
    class _FailingMarket:
        def history(self, **kwargs):
            raise RuntimeError("DAO connection refused")

    class _StubDAO:
        market = _FailingMarket()

    bt = DNTBarrierBacktester(symbol="AUDNZD Curncy", unified_access=_StubDAO())
    assert bt.df.empty
    assert bt.data_status == DataStatus.UNAVAILABLE
    res = bt.run()
    assert res["matrix_df"].empty
    assert res["total_inceptions"] == 0
    assert res["data_status"] == DataStatus.UNAVAILABLE

    # Also verify close-only data does NOT synthesize ±20 bps high/low bars
    idx = pd.bdate_range("2025-01-02", periods=35)
    close_only = pd.DataFrame({"close": np.full(35, 1.1000)}, index=idx)
    with caplog.at_level(logging.WARNING):
        bt_close = DNTBarrierBacktester(
            symbol="AUDNZD Curncy",
            tenor_days=30,
            monitoring_mode="intraday_hl",
            corridors=[(-0.001, 0.001)],  # ±10 bps: synthetic ±20 bps would KO 100%, close-only survives 100%
            data=close_only,
        )
    assert np.allclose(bt_close.df["high"].to_numpy(), 1.1000)
    assert np.allclose(bt_close.df["low"].to_numpy(), 1.1000)
    res_close = bt_close.run()
    assert res_close["matrix_df"]["survival_rate_pct"].iloc[0] == 100.0


def test_dnt_backtester_run_causal_vol_invariant_to_future_spot_shocks():
    idx = pd.bdate_range("2025-01-02", periods=100)
    rng = np.random.default_rng(123)
    rets = rng.normal(0.0, 0.003, size=100)
    close = 1.0850 * np.exp(np.cumsum(rets))
    df1 = pd.DataFrame(
        {"close": close, "high": close * 1.001, "low": close * 0.999, "open": close},
        index=idx,
    )
    df2 = df1.copy()
    # Huge volatility & price shock starting at bar 70
    shock = np.exp(np.cumsum(rng.normal(0.0, 0.04, size=30)))
    df2.iloc[70:, df2.columns.get_loc("close")] = df1["close"].iloc[69] * shock
    df2.iloc[70:, df2.columns.get_loc("high")] = df2["close"].iloc[70:] * 1.01
    df2.iloc[70:, df2.columns.get_loc("low")] = df2["close"].iloc[70:] * 0.99

    bt1 = DNTBarrierBacktester(data=df1, tenor_days=30, corridors=[(-0.02, 0.02)])
    bt2 = DNTBarrierBacktester(data=df2, tenor_days=30, corridors=[(-0.02, 0.02)])
    res1 = bt1.run()
    res2 = bt2.run()

    vols1 = np.asarray(res1["inception_vols"], dtype=float)
    vols2 = np.asarray(res2["inception_vols"], dtype=float)
    assert len(vols1) == res1["total_inceptions"]
    # Causal vols up to inception 69 MUST be identical despite shock at bar 70!
    np.testing.assert_allclose(vols1[:70], vols2[:70], atol=1e-12)
    # Causal vols evolve over time (not full-sample constant)
    assert np.std(vols1[10:]) > 0.0


def test_data_loader_uses_backtest_policy_and_end_date_cutoff():
    idx = pd.bdate_range("2025-01-02", periods=40)
    end_d = idx[24].date()  # cutoff before last 15 rows
    expected_cutoff = dt.datetime(end_d.year, end_d.month, end_d.day, 23, 59, 59, tzinfo=dt.timezone.utc)

    history_calls: list[dict] = []
    dataset_calls: list[dict] = []

    data_map = {
        "EURUSD Curncy": pd.Series(1.10, index=idx[:25]),
        "EURUSDV1M Curncy": pd.Series(10.0, index=idx[:25]),
        "USOSFR1 Curncy": pd.Series(4.5, index=idx[:25]),
    }

    class _SpyMarket:
        def history(self, *, symbols, start, end, fields=("close_price",), policy=None, knowledge_cutoff=None, **kw):
            history_calls.append({"policy": policy, "knowledge_cutoff": knowledge_cutoff, "end": end})
            if len(fields) > 1:
                cols = {(s, f): data_map[s] for s in symbols for f in fields if s in data_map}
                df = pd.DataFrame(cols, index=idx[:25])
                df.columns = pd.MultiIndex.from_tuples(df.columns)
            else:
                df = pd.DataFrame({s: data_map[s] for s in symbols if s in data_map}, index=idx[:25])
            return type("R", (), {"data": df, "status": "VALID"})()

    class _SpyRef:
        def instruments(self, symbols=()):
            avail = [s for s in data_map if not symbols or s in set(symbols)]
            return type("R", (), {"data": pd.DataFrame({"symbol": avail})})()

    class _SpyDatasets:
        def load(self, name, **kwargs):
            dataset_calls.append({"name": name, **kwargs})
            return type("R", (), {"data": pd.DataFrame()})()

    class _SpyDAO:
        market = _SpyMarket()
        reference = _SpyRef()
        datasets = _SpyDatasets()

    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=end_d,
        fx_pairs=["EURUSD"],
        rates_curves=[],
    )
    load_matrix_market_bundle(cfg, dao_client=_SpyDAO())

    assert len(history_calls) >= 1
    for c in history_calls:
        assert c["policy"] == AccessPolicy.BACKTEST
        assert c["knowledge_cutoff"] == expected_cutoff

    assert len(dataset_calls) == 1
    assert dataset_calls[0]["policy"] == AccessPolicy.BACKTEST
    assert dataset_calls[0]["knowledge_cutoff"] == expected_cutoff
    assert dataset_calls[0]["filters"]["end_date"] == end_d.isoformat()

    # Vol alias resolution with end_date ignores rows strictly after end_date
    close_df = pd.DataFrame(
        {
            "EURUSDV1M Curncy": pd.Series([10.0] * 20 + [np.nan] * 20, index=idx),
            "EURV1M Curncy": pd.Series([10.0] * 10 + [np.nan] * 15 + [11.0] * 15, index=idx),
        },
        index=idx,
    )
    res_aliases = resolve_fx_vol_aliases("EURUSD", set(close_df.columns), close_df=close_df, end_date=end_d)
    assert res_aliases["1M:ATM"] == "EURUSDV1M Curncy"


def test_fx_option_runner_dnt_close_only_and_execution_lag(caplog):
    idx = pd.bdate_range("2025-01-02", periods=30)
    spot = pd.Series([1.1000] + [1.1005] * 29, index=idx, dtype=float)
    atm = pd.Series(10.0, index=idx, dtype=float)
    ds = FXPairDataset(
        pair="EURUSD",
        spot=spot,
        # Missing high/low OHLC intentionally
        high=pd.Series(dtype=float),
        low=pd.Series(dtype=float),
        carry_diff=pd.Series(0.0, index=idx),
        rd=pd.Series(0.03, index=idx),
        rf=pd.Series(0.03, index=idx),
        vols={"1W": {"ATM": atm}},
        data_status="VALID",
        data_provenance="ATM Only",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1W"],
        hedge_mode="unhedged",
        dnt_corridors=(0.001,),  # ±10 bps: synthetic ±20 bps would KO, close-only survives!
        include_dnt=True,
    )
    with caplog.at_level(logging.WARNING):
        rows, details = run_fx_option_matrix(ds, cfg)
    dnt_long = next(r for r in rows if r.strategy == "DNT ±0.1%" and r.direction == "Long")
    ledger = details[dnt_long.row_id].trade_ledger
    # Must enter at t0 + 1 (idx[1]) and survive under close-only monitoring
    assert pd.Timestamp(ledger["entry_date"].iloc[0]) == idx[1]
    assert ledger["net_pnl"].iloc[0] > 0.0
    assert "Close-Only" in dnt_long.data_provenance


def test_rates_fly_runner_nan_funding_and_execution_lag():
    idx = pd.bdate_range("2025-01-02", periods=35)
    pillars = pd.DataFrame(
        {"2Y": np.full(35, 3.50), "5Y": np.full(35, 4.20), "10Y": np.full(35, 4.60)},
        index=idx,
    )
    funding = pd.Series([np.nan] * 10 + [3.25] * 25, index=idx, dtype=float)
    ds = RatesCurveDataset(
        curve_id="USD_SOFR",
        pillars=pillars,
        funding_rate=funding,
        data_status="VALID",
        data_provenance="DAO USOSFR",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        rates_curves=["USD_SOFR"],
        windows=["1W"],
        rates_tc_bps=0.0,
    )
    rows, details = run_rates_fly_matrix(ds, cfg)
    rec = next(r for r in rows if r.strategy == "2s5s10s Fly" and r.direction == "Receive Belly")
    ledger = details[rec.row_id].trade_ledger
    assert not ledger.empty
    # Entry at t0 + 1 = idx[1]
    assert ledger["entry_date"].iloc[0] == idx[1].strftime("%Y-%m-%d")
    # No NaN leakage in PnL when funding was NaN
    assert np.all(np.isfinite(ledger["net_pnl"].to_numpy(dtype=float)))
    assert np.all(np.isfinite(details[rec.row_id].daily_returns))
