"""Unit & integration tests for P2-A remediation (/, /cfets, /strategy-matrix, /funnel, /monte-carlo)."""

from __future__ import annotations

import math
import time
import numpy as np
import pandas as pd

from src.analytics.engines.cfets_engine import CFETSEngine
from src.analytics.engines.currency_basket_engine import CurrencyBasketEngine
from src.analytics.engines.trade_idea_funnel_engine import TradeIdeaFunnelEngine
from src.backtest.matrix import MatrixConfig, run_strategy_matrix
from src.dash_app.components.strategy_matrix_panel import _filter_matrix_rows
from src.dash_app.tabs import cfets_tab, home_tab
from src.pricing import mc_price_paths
from src.risk import mc_portfolio_risk


def test_home_live_canonical_snapshot_filters_and_regime():
    home_tab._SNAPSHOT_CACHE["ts"] = 0.0
    rows, as_of_str, _ = home_tab._fetch_live_snapshot_rows(force_refresh=True)
    assert len(rows) >= 10
    assert as_of_str != "UNAVAILABLE"

    by_tkr = {r["ticker"]: r for r in rows}
    assert "SPX" in by_tkr
    spx_val = float(str(by_tkr["SPX"]["spot"]).replace(",", ""))
    assert spx_val > 6500.0, f"Expected live SPX > 6500, got {spx_val}"
    assert "bps" in str(by_tkr["2s10s"]["spot"])

    # Filter & search
    eq_rows = home_tab._filter_snapshot_rows(rows, active_cat="EQUITIES", query="")
    assert 0 < len(eq_rows) < len(rows)
    assert all("EQUITIES" in r["cat"].upper() for r in eq_rows)

    spx_rows = home_tab._filter_snapshot_rows(rows, active_cat="ALL", query="SPX")
    assert len(spx_rows) == 1 and spx_rows[0]["ticker"] == "SPX"

    reg = home_tab._fetch_live_regime_info()
    assert reg["badge"] != "UNAVAILABLE"
    assert "REFLATION" not in reg["badge"] or reg["dominant"] != "CONTRACTION"


def test_cfets_live_basket_and_no_unit100_spikes():
    CFETSEngine._cached_raw = None
    t0 = time.perf_counter()
    raw = CFETSEngine.fetch_raw_prices()
    assert time.perf_counter() - t0 < 5.0
    assert not raw.empty

    ts_data = CurrencyBasketEngine.compute_forward_basket_timeseries("THB", "6M", lookback_days=180)
    assert ts_data and len(ts_data.get("fwd_series", [])) >= 30
    # After initial anchor day, incomplete timestamps should not drop back identically to 100.0000 repetitively
    after_day0 = ts_data["fwd_series"][1:]
    exact_100 = sum(1 for v in after_day0 if abs(float(v) - 100.0) < 1e-6)
    assert exact_100 <= 2, f"Too many suspicious 100.0 spikes in THB forward series: {exact_100}"
    assert ts_data.get("latest_date", "") >= "2026-11-01"

    _, _, card = cfets_tab.update_forward_basket_range_and_trade_idea("THB", "6M", 180)
    assert "Desk Sizing" in str(card)


def test_strategy_matrix_runs_fast_with_valid_rows_and_filters():
    t0 = time.perf_counter()
    res = run_strategy_matrix(MatrixConfig(), use_cache=True, cache_key="default_snapshot")
    elapsed = time.perf_counter() - t0
    assert elapsed < 12.0, f"run_strategy_matrix took {elapsed:.2f}s"
    valid_rows = [r.to_dict() for r in res.rows if str(r.data_status).upper() != "UNAVAILABLE" and r.n_trades > 0]
    assert len(valid_rows) > 0, f"Expected valid matrix rows, warnings={res.warnings}"

    rates_only = _filter_matrix_rows(valid_rows, "All", "Rates", "All", "All", "default_snapshot")
    assert len(rates_only) > 0
    assert all(r["asset_class"] == "Rates" for r in rates_only)


def test_funnel_continuous_ranking_and_fast_generation():
    t0 = time.perf_counter()
    TradeIdeaFunnelEngine.generate_and_save_all_ideas()
    assert time.perf_counter() - t0 < 7.0

    df = TradeIdeaFunnelEngine._generate_fast_canonical_candidates()
    assert not df.empty
    enriched = TradeIdeaFunnelEngine.enrich_candidates_for_review(df)
    assert "|Z-Score|" in enriched.columns
    assert "Suggested Risk Size" in enriched.columns
    # Scores should be strictly < 100 and differentiated when z-scores vary
    assert float(enriched["Decision Score"].max()) <= 99.0
    if len(enriched) >= 3:
        assert enriched["Decision Score"].nunique() >= 2


def test_monte_carlo_speed_student_t_weights_and_dollar_var():
    t0 = time.perf_counter()
    sim = mc_price_paths.run_simulation("SPX", S0=100.0, mu=0.07, sigma=0.18, T=1.0, n_paths=10000, seed=42)
    assert time.perf_counter() - t0 < 2.0
    assert len(sim["sample_chart"].data) <= 55

    rng = np.random.default_rng(7)
    idx = pd.date_range("2025-01-01", periods=150, freq="B")
    prices = {
        "A": pd.Series(100.0 * np.cumprod(1.0 + rng.normal(0.0004, 0.012, len(idx))), index=idx),
        "B": pd.Series(100.0 * np.cumprod(1.0 + rng.normal(0.0002, 0.008, len(idx))), index=idx),
    }
    res_t = mc_portfolio_risk.run_portfolio_simulation(
        tickers=["A", "B"],
        weights=[0.7, 0.3],
        n_simulations=5000,
        time_horizon=63,
        method="student_t",
        df=5.0,
        notional=10_000_000.0,
        seed=42,
        price_data=prices,
    )
    assert res_t["cvar_99"] >= res_t["var_99"] >= res_t["var_95"] > 0
    assert math.isclose(res_t["cvar_99_usd"], res_t["cvar_99"] * 10_000_000.0, rel_tol=1e-6)
    assert "VaR 99% ($)" in set(res_t["summary"]["Metric"])
