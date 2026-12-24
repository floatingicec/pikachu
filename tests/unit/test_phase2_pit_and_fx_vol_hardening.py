"""Unified Phase 2 (Step 5) tests: MariaDB PIT warning/fail-closed, zero raw SQL in FX vol loader, FX vol hardening."""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.backtest.fx_vol_backtest_engine import (
    FXVolBacktestConfig,
    resolve_fx_option_expiry,
    run_fx_vol_backtest,
)
from src.backtest.fx_vol_portfolio_engine import (
    build_vrp_basket_config,
    run_nested_walk_forward,
    select_rolling_vrp_pairs,
)
from src.data.access.requests import HistoryRequest
from src.data.access.storage.mariadb import MariaDBMarketStore
from src.data.access.types import AccessPolicy, DataStatus
from src.data.fx_vol_surface_loader import FXVolSurfaceBundle, get_fx_pip_scale


def test_mariadb_backtest_null_available_at_emits_warning_and_require_verified_pit_fails_closed():
    engine = create_engine("sqlite:///:memory:")
    store = MariaDBMarketStore(engine)
    now_utc = dt.datetime(2025, 6, 1, 12, 0, tzinfo=dt.timezone.utc)
    with engine.begin() as conn:
        store._ensure_sqlite_tables(conn, "daily_prices")
        conn.execute(
            text(
                "INSERT INTO dataset_versions "
                "(version_id, dataset_id, contract_version, source, provider_timestamp, available_at, ingested_at, quality_status, coverage, raw_uri, content_hash, published) "
                "VALUES ('v1', 'market.daily_prices', 1, 'test', :ts, :ts, :ts, 'VALID', 1.0, 'raw://v1', :h, 1)"
            ),
            {"ts": now_utc.replace(tzinfo=None).isoformat(sep=" "), "h": "a" * 64},
        )
        # Row 1: verified available_at; Row 2: legacy NULL available_at
        conn.execute(
            text(
                "INSERT INTO daily_prices (symbol, field, trade_date, close_price, dataset_version, available_at, ingested_at, is_manual_override) "
                "VALUES ('EURUSD Curncy', 'close_price', '2025-05-01', 1.08, 'v1', '2025-05-01 21:00:00', '2025-05-01 21:00:00', 0), "
                "       ('EURUSD Curncy', 'close_price', '2025-05-02', 1.09, 'v1', NULL, NULL, 0)"
            )
        )

    cutoff = dt.datetime(2025, 6, 2, 0, 0, tzinfo=dt.timezone.utc)
    req_warn = HistoryRequest(
        symbols=("EURUSD Curncy",), start=dt.date(2025, 5, 1), end=dt.date(2025, 5, 10),
        policy=AccessPolicy.BACKTEST, knowledge_cutoff=cutoff, require_verified_pit=False,
    )
    ver_warn = store.read_history(req_warn)
    assert ver_warn is not None
    assert len(ver_warn.frame) == 2
    assert any(w.code == "PIT_FALLBACK_NULL_AVAILABLE_AT" and w.details.get("null_row_count") == 1 for w in ver_warn.warnings)

    req_strict = HistoryRequest(
        symbols=("EURUSD Curncy",), start=dt.date(2025, 5, 1), end=dt.date(2025, 5, 10),
        policy=AccessPolicy.BACKTEST, knowledge_cutoff=cutoff, require_verified_pit=True,
    )
    ver_strict = store.read_history(req_strict)
    assert ver_strict is not None
    assert len(ver_strict.frame) == 1  # Legacy NULL row excluded fail-closed!
    assert ver_strict.warnings == ()


def test_fx_vol_surface_loader_has_zero_raw_sql_or_canonical_connection_bypasses():
    src = Path("src/data/fx_vol_surface_loader.py").read_text(encoding="utf-8")
    assert "canonical_connection(" not in src
    assert "SELECT " not in src
    assert "AccessPolicy.BACKTEST" in src


def test_weekend_bfix_tn_carry_is_not_triple_counted_on_mondays():
    # Single Fri -> Mon 3-day weekend jump: a 3-day BFIX T/N quote of -5.0 pips MUST be applied ONCE, not * 3!
    idx = pd.DatetimeIndex([pd.Timestamp("2026-03-06"), pd.Timestamp("2026-03-09"), pd.Timestamp("2026-03-10")])  # Fri, Mon, Tue
    s0 = 150.0
    atm = pd.DataFrame({"1W": [0.10, 0.10, 0.10], "1M": [0.10, 0.10, 0.10]}, index=idx)
    zeros = pd.DataFrame({"1W": [0.0, 0.0, 0.0], "1M": [0.0, 0.0, 0.0]}, index=idx)
    bundle = FXVolSurfaceBundle(
        pair="USDJPY", spot=pd.Series([s0, s0, s0], index=idx), ohlc=None,
        atm=atm, rr25=zeros, bf25=zeros, rr10=zeros, bf10=zeros,
        rd=pd.Series(0.0, index=idx), rf=pd.Series(0.0, index=idx),
        data_status="VALID", warnings=[], freshness_date=idx[-1].date(), coverage_pct=100.0,
        provenance={"pip_scale": 100.0},
    )
    # Friday T/N quote = -3.0 pips (3-day weekend roll), Monday T/N quote = -1.0 pip (1-day Tue roll)
    tn_ser = pd.Series([-3.0, -1.0, -1.0], index=idx)
    cfg = FXVolBacktestConfig(
        pair="USDJPY", structure="Vanilla Call", direction="long", tenor="1M",
        hold_mode="fixed_days", hold_days=2, delta_hedge="daily",
        use_bfix_tn_funding=True, vol_tc_pts=0.0, spot_tc_bps=0.0, notional_usd=10_000_000.0,
    )
    res = run_fx_vol_backtest(cfg, bundle=bundle, bfix_tn_series=tn_ser)
    # On Monday (bar 1), dt_days=3; carry MUST equal -H * (-3.0 / 100) * (notional / s0) (exact 1x, NOT 3x!)
    mon_carry = float(res.daily_df["pnl_hedge_carry"].iloc[1])
    tue_carry = float(res.daily_df["pnl_hedge_carry"].iloc[2])
    # Ratio of Monday (3-day T/N quote) to Tuesday (1-day T/N quote) MUST be ~3.0, NOT ~9.0!
    assert abs(tue_carry) > 10.0
    assert mon_carry / tue_carry == pytest.approx(3.0, rel=0.05)


def test_zero_cost_risk_reversal_stop_loss_does_not_fire_on_tiny_noise_and_joint_calendar_expiry():
    # 25D Risk Reversal with rr25=0 and rd=rf=0 is exact zero-cost (entry_prem ~ 0)
    idx = pd.bdate_range("2026-01-05", periods=45)
    rng = np.random.default_rng(7)
    spot = pd.Series(1.10 * np.exp(np.cumsum(rng.normal(0.0, 0.0002, size=len(idx)))), index=idx)  # tiny 2bp/day noise
    atm = pd.DataFrame({"1M": np.full(len(idx), 0.08)}, index=idx)
    zeros = pd.DataFrame({"1M": np.zeros(len(idx))}, index=idx)
    bundle = FXVolSurfaceBundle(
        pair="EURUSD", spot=spot, ohlc=None,
        atm=atm, rr25=zeros, bf25=zeros, rr10=zeros, bf10=zeros,
        rd=pd.Series(0.03, index=idx), rf=pd.Series(0.03, index=idx),
        data_status="VALID", warnings=[], freshness_date=idx[-1].date(), coverage_pct=100.0,
        provenance={"pip_scale": 10000.0},
    )
    cfg = FXVolBacktestConfig(
        pair="EURUSD", structure="25D Risk Reversal", direction="long", tenor="1M",
        hold_mode="expiry", delta_hedge="none", stop_loss_pct_prem=50.0, take_profit_pct_prem=50.0,
        vol_tc_pts=0.0, spot_tc_bps=0.0,
    )
    res = run_fx_vol_backtest(cfg, bundle=bundle)
    assert not res.trades_df.empty
    first_trade = res.trades_df.iloc[0]
    # Must NOT instantly stop out on bar 1 from a $10 denominator!
    assert first_trade["exit_reason"] == "expiry"
    assert pd.Timestamp(first_trade["expiry_date"]) == resolve_fx_option_expiry("EURUSD", idx[0], "1M")


def test_fx_vol_signals_are_strictly_lagged_one_bar_zero_same_bar_lookahead():
    # Shock IV on bar 80 ONLY: signal_val[80] MUST remain unchanged; signal_val[81] reflects the shock!
    idx = pd.bdate_range("2025-01-02", periods=100)
    rng = np.random.default_rng(15)
    spot = pd.Series(150.0 * np.exp(np.cumsum(rng.normal(0.0, 0.004, size=100))), index=idx)
    atm1 = pd.DataFrame({"1M": np.full(100, 0.10)}, index=idx)
    atm2 = atm1.copy()
    atm2.iloc[80:, 0] = 0.25  # huge IV jump starting on bar 80
    zeros = pd.DataFrame({"1M": np.zeros(100)}, index=idx)

    def _mk(a):
        return FXVolSurfaceBundle(
            pair="USDJPY", spot=spot, ohlc=None, atm=a, rr25=zeros, bf25=zeros, rr10=zeros, bf10=zeros,
            rd=pd.Series(0.01, index=idx), rf=pd.Series(0.04, index=idx),
            data_status="VALID", warnings=[], freshness_date=idx[-1].date(), coverage_pct=100.0,
            provenance={"pip_scale": 100.0},
        )

    cfg = FXVolBacktestConfig(pair="USDJPY", signal_gate="vrp_spread", signal_threshold=0.0, hold_mode="fixed_days", hold_days=5)
    r1 = run_fx_vol_backtest(cfg, bundle=_mk(atm1))
    r2 = run_fx_vol_backtest(cfg, bundle=_mk(atm2))
    assert r1.daily_df["signal_val"].iloc[80] == pytest.approx(r2.daily_df["signal_val"].iloc[80])
    assert r2.daily_df["signal_val"].iloc[81] > r1.daily_df["signal_val"].iloc[81] + 10.0


def test_rolling_oos_vrp_pair_selection_is_strictly_causal():
    idx = pd.bdate_range("2025-01-02", periods=90)
    rng = np.random.default_rng(21)
    s_base = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.004, size=90)))
    zeros = pd.DataFrame({"1M": np.zeros(90)}, index=idx)

    def _mk_pair(pair, iv_vec):
        return FXVolSurfaceBundle(
            pair=pair, spot=pd.Series(s_base, index=idx), ohlc=None,
            atm=pd.DataFrame({"1M": iv_vec}, index=idx), rr25=zeros, bf25=zeros, rr10=zeros, bf10=zeros,
            rd=pd.Series(0.02, index=idx), rf=pd.Series(0.02, index=idx),
            data_status="VALID", warnings=[], freshness_date=idx[-1].date(), coverage_pct=100.0,
            provenance={"pip_scale": get_fx_pip_scale(pair)},
        )

    # Before day 50: EURUSD is cheap (0.06), USDJPY is rich (0.14). After day 50: inverted!
    iv_eu = np.where(np.arange(90) <= 50, 0.06, 0.22)
    iv_jp = np.where(np.arange(90) <= 50, 0.14, 0.05)
    bundles = {"EURUSD": _mk_pair("EURUSD", iv_eu), "USDJPY": _mk_pair("USDJPY", iv_jp)}

    long_early, short_early, _ = select_rolling_vrp_pairs(["EURUSD", "USDJPY"], bundles, as_of_date=idx[45], top_k=1, bottom_k=1)
    long_late, short_late, _ = select_rolling_vrp_pairs(["EURUSD", "USDJPY"], bundles, as_of_date=idx[80], top_k=1, bottom_k=1)
    assert long_early == ["EURUSD"] and short_early == ["USDJPY"]
    assert long_late == ["USDJPY"] and short_late == ["EURUSD"]

    cfg_vrp = build_vrp_basket_config(["EURUSD", "USDJPY"], bundles=bundles, top_k=1, bottom_k=1, as_of_date=idx[45], hold_mode="fixed_days", hold_days=10)
    wf = run_nested_walk_forward(cfg_vrp, bundles, [{"tenor": "1M"}], wf_folds=2, warmup_bars=30)
    assert wf["data_status"] == DataStatus.VALID.value
    assert len(wf["folds_df"]) == 2
