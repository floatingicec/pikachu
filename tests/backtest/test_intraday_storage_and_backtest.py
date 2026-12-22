# -*- coding: utf-8 -*-
"""Tests for Hive-partitioned intraday Parquet storage, PIT loading, annualization, and quota guards."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine, inspect, text

from src.analytics.engines.fx_microstructure_engine import refresh_intraday_minute_prices
from src.backtest.data import BacktestData
from src.backtest.metrics import PerformanceMetrics, RiskMetrics, calculate_metrics_from_equity
from src.data.access.storage.intraday_parquet import (
    IntradayBarStore,
    ensure_minute_prices_columns,
    infer_periods_per_year,
    is_intraday_period,
    normalize_bar_size,
)


def _sample_intraday_frame(start: str, periods: int, freq: str, base_price: float = 1.10) -> pd.DataFrame:
    idx = pd.date_range(start, periods=periods, freq=freq, tz="UTC")
    closes = base_price + np.linspace(0.0, 0.01, periods)
    return pd.DataFrame(
        {
            "open_price": closes - 0.0002,
            "high_price": closes + 0.0005,
            "low_price": closes - 0.0005,
            "close_price": closes,
            "volume": np.full(periods, 100, dtype=int),
        },
        index=idx,
    )


def test_intraday_period_helpers_and_annualization_factors() -> None:
    assert is_intraday_period("15m") is True
    assert is_intraday_period("1h") is True
    assert is_intraday_period("M") is True
    assert is_intraday_period("D") is False
    assert is_intraday_period("W") is False
    assert normalize_bar_size("1h") == "60m"
    assert normalize_bar_size(15) == "15m"

    assert infer_periods_per_year(bar_size="15m", asset_class="fx") == pytest.approx(252.0 * 96.0)
    assert infer_periods_per_year(bar_size="15m", asset_class="equity") == pytest.approx(252.0 * 26.0)
    assert infer_periods_per_year(bar_size="15m", asset_class="crypto") == pytest.approx(365.0 * 96.0)

    idx_15m = pd.date_range("2026-11-01", periods=100, freq="15min", tz="UTC")
    assert infer_periods_per_year(idx_15m, asset_class="fx") == pytest.approx(252.0 * 96.0)

    idx_daily = pd.date_range("2026-01-01", periods=50, freq="B")
    assert infer_periods_per_year(idx_daily, asset_class="fx") == pytest.approx(252.0)


def test_intraday_parquet_store_isolates_bar_sizes_merges_and_enforces_pit(tmp_path: Path) -> None:
    store = IntradayBarStore(root=tmp_path / "intraday")

    df_15m_a = _sample_intraday_frame("2026-10-31 23:00", 8, "15min", base_price=1.1000)
    df_15m_b = _sample_intraday_frame("2026-11-01 00:30", 4, "15min", base_price=1.2000)
    df_5m = _sample_intraday_frame("2026-11-01 00:00", 6, "5min", base_price=1.5000)

    # First batch available at 2026-11-01 02:00 UTC, second batch delayed until 2026-11-05 UTC
    store.write_bars(
        "EURUSD Curncy",
        df_15m_a,
        bar_size="15m",
        tz_name="UTC",
        available_at=pd.Timestamp("2026-11-01 02:00:00", tz="UTC"),
    )
    store.write_bars(
        "EURUSD Curncy",
        df_15m_b,
        bar_size="15m",
        tz_name="UTC",
        available_at=pd.Timestamp("2026-11-05 00:00:00", tz="UTC"),
    )
    store.write_bars("EURUSD Curncy", df_5m, bar_size="5m", tz_name="UTC")

    # Bar sizes stay isolated
    got_5m = store.read_bars("EURUSD Curncy", bar_size="5m")["EURUSD Curncy"]
    got_15m = store.read_bars("EURUSD Curncy", bar_size="15m")["EURUSD Curncy"]
    assert len(got_5m) == 6
    assert len(got_15m) == 10  # 8 + 4 with 2 overlapping timestamps deduplicated (keep='last')
    assert float(got_5m["close_price"].iloc[0]) == pytest.approx(1.5000)

    # PIT filter hides bars whose available_at > as_of
    got_pit = store.read_bars(
        "EURUSD Curncy",
        bar_size="15m",
        as_of=pd.Timestamp("2026-11-01 03:00:00", tz="UTC"),
    )["EURUSD Curncy"]
    assert len(got_pit) == 6  # only non-overwritten bars from batch A

    # Summary reports both bar sizes cleanly
    summ = {item["bar_size"]: item for item in store.summary()}
    assert set(summ.keys()) == {"5m", "15m"}
    assert summ["15m"]["rows"] == 10
    assert summ["5m"]["rows"] == 6


def test_backtest_data_routes_intraday_periods_to_parquet_and_blocks_lookahead(tmp_path: Path) -> None:
    store = IntradayBarStore(root=tmp_path / "intraday")
    df = _sample_intraday_frame("2026-11-10 00:00", 20, "15min", base_price=150.0)
    store.write_bars(
        "USDJPY Curncy",
        df,
        bar_size="15m",
        tz_name="UTC",
        available_at=pd.Timestamp("2026-11-10 06:00:00", tz="UTC"),
    )

    bd = BacktestData(intraday_store=store)
    bd.load_from_sql(
        ["USDJPY Curncy"],
        start_date="2026-11-10 00:00:00",
        end_date="2026-11-10 04:00:00",
        period="15m",
        simulation_date="2026-11-10 06:00:00",
        asset_class="fx",
    )
    loaded = bd.data["USDJPY Curncy"]
    assert not loaded.empty
    assert loaded.attrs["bar_size"] == "15m"
    assert bd._bar_size == "15m"

    with pytest.raises(ValueError, match="Look-ahead detected"):
        bd.load_from_sql(
            ["USDJPY Curncy"],
            start_date="2026-11-10 00:00:00",
            end_date="2026-11-11 00:00:00",
            period="15m",
            simulation_date="2026-11-10 06:00:00",
        )


def test_metrics_preserve_daily_252_and_scale_intraday_correctly() -> None:
    rng = np.random.default_rng(7)
    r_vals = rng.normal(0.0001, 0.001, size=200)

    daily_idx = pd.date_range("2026-01-01", periods=200, freq="B")
    daily_eq = 100000.0 * (1.0 + pd.Series(r_vals, index=daily_idx)).cumprod()
    pm_daily = calculate_metrics_from_equity(daily_eq)
    assert pm_daily.effective_periods_per_year == pytest.approx(252.0)

    intra_idx = pd.date_range("2026-11-01", periods=200, freq="15min", tz="UTC")
    intra_eq = 100000.0 * (1.0 + pd.Series(r_vals, index=intra_idx)).cumprod()
    pm_intra = calculate_metrics_from_equity(intra_eq, asset_class="fx")
    rm_intra = RiskMetrics(returns=intra_eq.pct_change().dropna(), asset_class="fx")

    assert pm_intra.effective_periods_per_year == pytest.approx(252.0 * 96.0)
    assert pm_intra.volatility == pytest.approx(pm_daily.volatility * np.sqrt(96.0), rel=1e-6)
    assert rm_intra.annualized_vol == pytest.approx(pm_intra.volatility, rel=1e-6)

    pm_explicit = PerformanceMetrics(
        returns=intra_eq.pct_change().dropna(),
        periods_per_year=252.0 * 26.0,
    )
    assert pm_explicit.effective_periods_per_year == pytest.approx(252.0 * 26.0)


def test_ensure_minute_prices_columns_is_idempotent(tmp_path: Path) -> None:
    eng = create_engine(f"sqlite:///{tmp_path / 'mp.sqlite'}")
    with eng.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE minute_prices (id INTEGER PRIMARY KEY, symbol TEXT, field TEXT, "
                "trade_time TEXT, open_price REAL, high_price REAL, low_price REAL, close_price REAL, volume INTEGER)"
            )
        )
    added1 = ensure_minute_prices_columns(eng)
    assert set(added1) == {"bar_size", "timezone", "available_at"}
    added2 = ensure_minute_prices_columns(eng)
    assert added2 == []
    cols = {c["name"] for c in inspect(eng).get_columns("minute_prices")}
    assert {"bar_size", "timezone", "available_at"}.issubset(cols)


def test_refresh_intraday_minute_prices_respects_quota_guard_and_max_symbols(tmp_path: Path, monkeypatch) -> None:
    eng = create_engine(f"sqlite:///{tmp_path / 'mp_guard.sqlite'}")
    with eng.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE minute_prices (id INTEGER PRIMARY KEY, symbol TEXT, field TEXT, "
                "trade_time TEXT, open_price REAL, high_price REAL, low_price REAL, close_price REAL, volume INTEGER)"
            )
        )

    class _BlockingGov:
        def check_budget(self, symbols, hits, call_type="BDBARS"):
            return False, "daily hit cap reached"

    called = {"n": 0}

    class _FakeMarket:
        def intraday_bars(self, *args, **kwargs):
            called["n"] += 1
            return None

    class _FakeDAO:
        market = _FakeMarket()

        def canonical_connection(self):
            return eng.connect()

    res = refresh_intraday_minute_prices(
        ["EURUSD Curncy", "USDJPY Curncy", "GBPUSD Curncy"],
        max_symbols=2,
        force=True,
        write_parquet=False,
        quota_governor=_BlockingGov(),
        data_access=_FakeDAO(),
    )
    assert called["n"] == 0
    assert res["skipped_quota"] == ["EURUSD Curncy", "USDJPY Curncy"]
    assert res["deferred_symbols"] == ["GBPUSD Curncy"]
