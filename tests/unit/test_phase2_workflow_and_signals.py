# -*- coding: utf-8 -*-
"""Deterministic Phase 2 TDD regression tests: PM Workflow, Signals, Data Governance & RAG.

Covers every Phase 2 requirement across Team Alakazam, Team Porygon, Team Metagross,
and Team Mewtwo's adversarial verification runners.
"""

from __future__ import annotations

import ast
import datetime as dt
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]


# =============================================================================
# Section A — Team Alakazam: Signal Calibration & Pricing Models
# =============================================================================


def test_rates_fx_signals_polarity_tenor_cpi_and_fail_closed():
    """USD/CCY momentum negated (+ = Long local FX), IRS momentum negated (+ = Receive),
    5Y benchmark aligned, cpi_local=0 stays finite, no unbounded lru_cache or BENCHMARK_SCORES."""
    from src.data.access.types import DataStatus
    from src.strategies import rates_fx_signals as rfs

    src_text = (PROJECT_ROOT / "src/strategies/rates_fx_signals.py").read_text(encoding="utf-8")
    assert "lru_cache(maxsize=None)" not in src_text
    assert "BENCHMARK_SCORES" not in src_text
    assert "USGG5YR Index" in src_text

    dates = pd.bdate_range("2025-01-01", periods=300)
    as_of = dates[-1].to_pydatetime()

    # Rising USD/KRW (weaker KRW) -> FX momentum MUST be negative (- = Short KRW)
    rising_usdkrw = pd.Series(np.linspace(1300.0, 1450.0, len(dates)), index=dates)
    # Falling USD/SGD (stronger SGD) -> FX momentum MUST be positive (+ = Long SGD)
    falling_usdsgd = pd.Series(np.linspace(1.36, 1.28, len(dates)), index=dates)
    # Falling KRW 5Y swap yield -> IRS momentum MUST be positive (+ = Receive rates)
    falling_kr_5y = pd.Series(np.linspace(3.8, 2.8, len(dates)), index=dates)
    # Rising SGD 5Y swap yield -> IRS momentum MUST be negative (- = Pay rates)
    rising_sg_5y = pd.Series(np.linspace(2.5, 3.6, len(dates)), index=dates)
    flat_us_5y = pd.Series(np.full(len(dates), 4.0), index=dates)

    price_map = {
        "KRW Curncy": rising_usdkrw,
        "SGD Curncy": falling_usdsgd,
        "KWSW5 Curncy": falling_kr_5y,
        "SDSOA5 Curncy": rising_sg_5y,
        "USGG5YR Index": flat_us_5y,
    }
    macro_map = {
        ("US", "CPI_SCORE"): 60.0,
        ("KR", "CPI_SCORE"): 0.0,  # would blow up raw cpi_us / cpi_local ratio
        ("SG", "CPI_SCORE"): 50.0,
        ("KR", "COMPOSITE_SCORE"): 40.0,
        ("SG", "COMPOSITE_SCORE"): 70.0,
    }

    model = rfs.RatesFXSignalModel()
    model.ccys = ["KRW", "SGD"]
    with (
        patch.object(model, "_load_prices", side_effect=lambda sym: price_map.get(sym, pd.Series(dtype=float))),
        patch.object(model, "_load_macro_score", side_effect=lambda cc, code, d=None: macro_map.get((cc, code))),
    ):
        fx_df = model._calculate_fx_scores(as_of)
        assert fx_df.loc["KRW", "Momentum"] < 0.0
        assert fx_df.loc["SGD", "Momentum"] > 0.0
        assert math.isfinite(float(fx_df.loc["KRW", "Cross Section Value"]))
        # Rising KRW composite < 50 -> negative FX econ mom; SGD 70 -> positive
        assert fx_df.loc["KRW", "Economic Momentum"] < 0.0
        assert fx_df.loc["SGD", "Economic Momentum"] > 0.0

        irs_df = model._calculate_irs_scores(as_of)
        assert irs_df.loc["KRW", "Momentum"] > 0.0
        assert irs_df.loc["SGD", "Momentum"] < 0.0

    # Fail-closed UNAVAILABLE when DAO returns empty series & no macro scores
    empty_model = rfs.RatesFXSignalModel()
    empty_model.ccys = ["KRW", "SGD"]
    with (
        patch.object(empty_model, "_load_prices", return_value=pd.Series(dtype=float)),
        patch.object(empty_model, "_load_macro_score", return_value=None),
    ):
        empty_fx = empty_model._calculate_fx_scores(as_of)
        assert empty_fx.isna().all().all()
        assert empty_fx.attrs.get("data_status") == DataStatus.UNAVAILABLE.value
        assert empty_model.data_status == DataStatus.UNAVAILABLE


def test_fwdscanner_cross_pair_prefixes_and_ast_per_tenor_rolldown():
    """Verify cross-pair FWD_TICKER_PREFIX mappings, per-tenor hist_pts[ticker], base_zero inclusion, and exact dt roll-down."""
    from src.strategies.fwdscanner import FWD_TICKER_PREFIX

    for pair in ("EURGBP", "EURJPY", "EURCHF", "EURCNH", "GBPJPY", "GBPCHF"):
        assert FWD_TICKER_PREFIX[pair] == pair, f"Expected 6-char cross prefix for {pair}"

    src_text = (PROJECT_ROOT / "src/strategies/fwdscanner.py").read_text(encoding="utf-8")
    assert "hist_pts[ticker]" in src_text
    assert "dt_years = delta_days / 365.0" in src_text
    assert "h_base_t + h_prem_t" in src_text


def test_macro_scoring_bearish_threshold_peer_zscores_fci_and_framework():
    """Verify < 40 bearish threshold, cross-sectional peer z-scoring, FCI FX tightening, and MacroFramework indicator_code fix."""
    from src.strategies.macro_framework import MacroFramework
    from src.strategies.macro_scoring import GoldmanFCIModel, MacroScoringEngine, _classify_sentiment

    assert _classify_sentiment(25.0) == "bearish"
    assert _classify_sentiment(39.9) == "bearish"
    assert _classify_sentiment(50.0) == "neutral"
    assert _classify_sentiment(65.0) == "bullish"

    # Cross-sectional peer z-scores across countries (US strong vs JP weak on GDP growth)
    engine = MacroScoringEngine()
    panel = {
        "US": pd.DataFrame([{"country_code": "US", "angle": "GROWTH", "indicator": "GDP_YOY", "value": 3.5}]),
        "EU": pd.DataFrame([{"country_code": "EU", "angle": "GROWTH", "indicator": "GDP_YOY", "value": 1.2}]),
        "JP": pd.DataFrame([{"country_code": "JP", "angle": "GROWTH", "indicator": "GDP_YOY", "value": -0.5}]),
    }
    scores = engine.compute_scores(panel)
    assert scores["US"].composite_score > scores["EU"].composite_score > scores["JP"].composite_score
    assert scores["JP"].overall_sentiment == "bearish"
    assert scores["US"].overall_sentiment == "bullish"

    # GoldmanFCIModel: stronger FX appreciation -> tighter financial conditions (lower/more negative easing score)
    fci = GoldmanFCIModel()
    hist = pd.DataFrame(
        {
            "short_rate": [3.0, 3.5, 4.0, 4.5, 5.0],
            "long_rate": [3.2, 3.6, 4.0, 4.4, 4.8],
            "credit_spread": [100.0, 120.0, 140.0, 160.0, 180.0],
            "equity_return": [-0.05, 0.0, 0.05, 0.10, 0.15],
            "fx_appreciation": [-0.04, -0.02, 0.0, 0.02, 0.04],
        }
    )
    fci.fit_history(hist)
    score_strong_fx, comp_strong = fci.compute_fci(
        short_rate=4.0, long_rate=4.0, credit_spread=140.0, equity_return=0.05, fx_appreciation=0.05
    )
    score_weak_fx, comp_weak = fci.compute_fci(
        short_rate=4.0, long_rate=4.0, credit_spread=140.0, equity_return=0.05, fx_appreciation=-0.05
    )
    assert score_strong_fx < score_weak_fx
    assert comp_strong["fx_rate"] < comp_weak["fx_rate"]

    # MacroFramework._compute_angle_score must NOT raise TypeError on missing MacroMetric indicator_code
    # and must respect direction=False indicators (rising inflation -> lower score)
    mf = MacroFramework()
    df_ca = pd.DataFrame(
        [
            {"country_code": "US", "indicator_code": "CA_GDP", "metric_name": "CA % GDP", "value": 1.0, "report_date": "2026-01-01", "source": "IMF"},
            {"country_code": "US", "indicator_code": "CA_GDP", "metric_name": "CA % GDP", "value": 2.0, "report_date": "2026-06-01", "source": "IMF"},
            {"country_code": "US", "indicator_code": "CA_GDP", "metric_name": "CA % GDP", "value": 4.0, "report_date": "2026-12-01", "source": "IMF"},
        ]
    )
    ca_angle = mf._compute_angle_score("CA", df_ca)
    assert ca_angle.score > 60.0 and ca_angle.sentiment == "bullish"


def test_carry_vol_regime_ubs_cta_and_demark_fixes():
    """Verify CarrySignal fails closed without carry (not 20D spot return) & positive R/R,
    VolRegimeSignal required_days==365, UBS CTA slow EMA spread normalization, and DeMark exclusive signals."""
    from src.pricing.demark import td_buy_signals, td_countdown, td_sell_signals, td_setup
    from src.strategies.implementations.carry import CarrySignal
    from src.strategies.implementations.ubs_cta_momentum import _calculate_momentum_score
    from src.strategies.implementations.vol_regime import VolRegimeSignal

    dates = pd.bdate_range("2025-01-01", periods=100)
    spot_only = pd.DataFrame({"close": np.linspace(100.0, 120.0, len(dates))}, index=dates)

    # CarrySignal must NOT fabricate signal from spot-only prices when live DAO carry is unavailable
    carry_sig = CarrySignal()
    with (
        patch.object(carry_sig, "load_data", return_value=spot_only),
        patch.object(carry_sig, "_resolve_fx_rate_carry_bps", return_value=None),
    ):
        res_empty = carry_sig.generate("EURUSD")
    assert res_empty is None

    # With explicit positive carry_bps column, generates LONG with positive 2:1 R/R (target > stop)
    with_carry = spot_only.copy()
    with_carry["carry_bps"] = 350.0
    with patch.object(carry_sig, "load_data", return_value=with_carry):
        res_pos = carry_sig.generate("USDMXN")
    assert res_pos is not None
    assert res_pos.direction == "long"
    reward = abs(res_pos.target_price - res_pos.entry_price)
    risk = abs(res_pos.entry_price - res_pos.stop_price)
    assert reward == pytest.approx(2.0 * risk, rel=1e-3)

    # VolRegimeSignal requires 365 days and fails closed on short series
    vr = VolRegimeSignal()
    assert vr.required_days == 365
    short_df = pd.DataFrame({"close": np.linspace(100.0, 102.0, 40)}, index=dates[:40])
    with patch.object(vr, "load_data", return_value=short_df):
        assert vr.generate("EURUSD") is None

    # UBS CTA momentum: slow (32/128) spread must NOT saturate tanh on pure random walks
    rng = np.random.default_rng(42)
    slow_scores = []
    for _ in range(15):
        rets = rng.normal(0.0, 0.01, 450)
        px = pd.Series(100.0 * np.exp(np.cumsum(rets)), index=pd.bdate_range("2024-01-01", periods=450))
        out = _calculate_momentum_score(px)
        if out is not None:
            slow_scores.append(abs(float(out.get("score_long", out.get("score", 0.0)))))
    assert len(slow_scores) >= 10
    assert float(np.mean(slow_scores)) < 0.85

    # DeMark: monotonic rally triggers sell setup (+9) ONLY, never buy setup (-9) simultaneously
    up_close = np.linspace(100.0, 130.0, 30)
    up_high = up_close + 0.5
    up_low = up_close - 0.5
    dn_close = np.linspace(130.0, 100.0, 30)
    dn_high = dn_close + 0.5
    dn_low = dn_close - 0.5

    assert 9 in td_setup(up_close)
    buy_up = td_buy_signals(up_close, up_high, up_low)
    sell_up = td_sell_signals(up_close, up_high, up_low)
    assert np.any(sell_up) and not np.any(buy_up)

    buy_dn = td_buy_signals(dn_close, dn_high, dn_low)
    sell_dn = td_sell_signals(dn_close, dn_high, dn_low)
    assert np.any(buy_dn) and not np.any(sell_dn)
    assert not np.any(buy_up & sell_up)

    # Countdown must compare close[t] vs high[t-2] / low[t-2]: if high is far above close, sell countdown stalls
    flat_high = up_close + 50.0
    cd_stalled = td_countdown(flat_high, up_low, up_close)
    assert np.max(cd_stalled) == 0


def test_seasonality_signal_engine_and_trade_scoring():
    """Verify calendar-date forward return exit, BH FDR q-values, SignalEngine dedup, and TradeScoring carry/vol scaling."""
    from src.strategies.seasonality_scanner import _compute_calendar_forward_returns, benjamini_hochberg_fdr
    from src.strategies.trade_scoring_engine import TradeScoringWeights, _normalize_carry_to_annual_decimal

    # Calendar forward return jumps ~30 calendar days (~21-22 business days), NOT 30 trading bars (~42 cal days)
    bdates = pd.bdate_range("2025-01-01", periods=60)
    px_df = pd.DataFrame({"close_price": np.arange(100.0, 160.0)}, index=bdates)
    cal_rets = _compute_calendar_forward_returns(px_df, window_days=30, is_spread=False)
    # 2025-01-01 + 30d = 2025-01-31 (bar index 22 -> price 122, NOT bar index 30 -> price 130)
    assert cal_rets.iloc[0] == pytest.approx((122.0 - 100.0) / 100.0, abs=0.02)

    # Benjamini-Hochberg FDR q-values are monotonic >= p-values and <= 1.0
    pvals = np.array([0.001, 0.01, 0.04, 0.5, 0.9])
    qvals = benjamini_hochberg_fdr(pvals)
    assert qvals.shape == pvals.shape
    assert np.all(qvals >= pvals - 1e-12)
    assert np.all(qvals <= 1.0 + 1e-12)
    assert qvals[0] == pytest.approx(0.005, rel=1e-9)

    # SignalEngine source contains no duplicate ("USDJPY", "USDJPY") and passes asset_a/asset_b to CorrelationSignal
    se_src = (PROJECT_ROOT / "src/strategies/signal_engine.py").read_text(encoding="utf-8")
    assert '("USDJPY", "USDJPY")' not in se_src
    assert "asset_a=" in se_src and "asset_b=" in se_src

    # TradeScoringWeights has non-zero carry_vol_weight and sums to 1.0
    w = TradeScoringWeights()
    assert w.carry_vol_weight > 0.0
    total_w = (
        w.momentum_weight
        + w.mom_cross_sectional_weight
        + w.carry_weight
        + w.carry_cross_sectional_weight
        + w.carry_vol_weight
        + w.carry_vol_cross_sectional_weight
        + w.value_weight
        + w.value_cross_sectional_weight
    )
    assert total_w == pytest.approx(1.0, abs=1e-9)

    # Carry normalization matches 2.5% == 250 bps == 0.025 decimal
    assert _normalize_carry_to_annual_decimal(pd.Series([0.025]), carry_unit="decimal") == pytest.approx(0.025, rel=1e-6)
    assert _normalize_carry_to_annual_decimal(pd.Series([2.5]), carry_unit="pct") == pytest.approx(0.025, rel=1e-6)
    assert _normalize_carry_to_annual_decimal(pd.Series([250.0]), carry_unit="bps") == pytest.approx(0.025, rel=1e-6)


def test_variance_swap_demeterfi_and_fx_carry_ridge():
    """Verify variance_swap Demeterfi log-contract flat-vol parity, zero bdp NameError, and fail-closed empty surface;
    plus fx_carry_model ridge regression shrinkage & exact linear prediction."""
    from src.pricing.fx_carry_model import _fit_ridge_regression
    from src.pricing.variance_swap import compute_fair_var_strike, compute_vol_swap_convexity

    vs_src = (PROJECT_ROOT / "src/pricing/variance_swap.py").read_text(encoding="utf-8")
    assert "bdp(" not in vs_src

    # Flat 20% implied vol strip -> K_var ≈ 0.20^2 = 0.04
    strikes = np.linspace(50.0, 150.0, 201)
    surf = pd.DataFrame({"strike": strikes, "iv": np.full_like(strikes, 0.20)})
    k_var = compute_fair_var_strike(surf, forward=100.0, rate=0.0, tau=30.0 / 365.0)
    assert k_var == pytest.approx(0.04, rel=0.01)

    # Convexity adjustment lowers vol strike below sqrt(K_var) when vol_of_vol > 0
    k_vol = compute_vol_swap_convexity(0.04, vol_of_vol=0.4, tau=1.0)
    assert 0.0 < k_vol < 0.20

    # Empty surface with unavailable DAO fails closed with ValueError (DataStatus.UNAVAILABLE)
    empty_dao = MagicMock()
    empty_dao.market.history.return_value = MagicMock(data=pd.DataFrame())
    with patch("src.data.unified_dao", empty_dao):
        with pytest.raises(ValueError, match="UNAVAILABLE"):
            compute_fair_var_strike(pd.DataFrame(), ticker="NONEXISTENT_TICKER")

    # Ridge handles rank-deficient/collinear features cleanly with unpenalized intercept
    rng = np.random.default_rng(7)
    x1 = rng.normal(size=40)
    X = np.column_stack([x1, x1 + 1e-8 * rng.normal(size=40), rng.normal(size=40)])
    y = 2.5 + 1.5 * x1 - 0.8 * X[:, 2] + 0.05 * rng.normal(size=40)
    beta, r2, y_hat = _fit_ridge_regression(X, y, alpha=1.0)
    assert np.all(np.isfinite(beta)) and r2 > 0.95
    assert np.allclose(y_hat, beta[0] + X @ beta[1:], atol=1e-9)
    assert beta[0] == pytest.approx(2.5, abs=0.2)


# =============================================================================
# Section B — Team Metagross: PM Workflow, Session Isolation & Risk Fallbacks
# =============================================================================


def test_trade_ticket_roundtrip_and_adapters():
    """Verify TradeTicket serialization, global-state handoff, and Scenario/Backtest/XVA adapters."""
    from src.core.trade_ticket import (
        TradeTicket,
        extract_active_ticket,
        merge_ticket_into_global_state,
    )

    ticket = TradeTicket(
        symbol="USDJPY",
        asset_class="fx",
        direction="LONG",
        notional=15_000_000.0,
        entry_level=152.50,
        stop_loss=149.00,
        take_profit=158.00,
        horizon_days=60,
        strategy="fx_carry_scanner",
        conviction=0.82,
        source_tab="/scanner",
        rationale="Positive 5Y rate differential",
    )
    raw = ticket.to_dict()
    restored = TradeTicket.from_dict(raw)
    assert restored.symbol == "USDJPY"
    assert restored.direction == "LONG"
    assert restored.notional == pytest.approx(15_000_000.0)
    assert restored.entry_level == pytest.approx(152.50)

    state = merge_ticket_into_global_state({}, ticket)
    extracted = extract_active_ticket(state)
    assert extracted is not None and extracted.symbol == "USDJPY"

    scen = ticket.to_scenario_trade_dict()
    bt = ticket.to_backtest_trade_dict()
    xva = ticket.to_xva_trade_dict()
    assert isinstance(scen, dict) and len(scen) > 0
    assert isinstance(bt, dict) and len(bt) > 0
    assert isinstance(xva, dict) and len(xva) > 0

    # Confirm all 5 workflow tabs reference global-state / trade_ticket
    for rel in (
        "src/dash_app/tabs/trade_scanner_tab.py",
        "src/dash_app/tabs/trade_idea_funnel_tab.py",
        "src/dash_app/tabs/trade_expression_tab.py",
        "src/dash_app/tabs/backtest_tab.py",
        "src/dash_app/tabs/xva_tab.py",
    ):
        txt = (PROJECT_ROOT / rel).read_text(encoding="utf-8")
        assert "global-state" in txt, f"{rel} missing global-state wiring"


def test_copilot_session_manager_isolation_and_thread_safety(tmp_path):
    """Verify per-user/client namespacing and concurrent atomic writes under threading.RLock."""
    from src.core.copilot_session_manager import CopilotSessionManager

    alice = CopilotSessionManager(storage_dir=tmp_path, user_id="alice", client_id="desk-a")
    bob = CopilotSessionManager(storage_dir=tmp_path, user_id="bob", client_id="desk-b")

    sid_a = alice.create_session(initial_title="Alice USDJPY note")
    assert len(alice.list_sessions()) == 1
    assert len(bob.list_sessions()) == 0
    assert bob.load_session(sid_a) is None

    errors = []

    def _worker(i: int) -> None:
        try:
            sid = alice.create_session(initial_title=f"Run {i}")
            alice.save_session(sid, [{"role": "user", "content": f"msg {i}"}])
        except Exception as exc:
            errors.append(exc)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_worker, range(8)))

    assert not errors
    assert len(alice.list_sessions()) == 9
    assert len(bob.list_sessions()) == 0


def test_ai_command_center_session_isolation_llm_timeout_and_startup_truth():
    """Verify AI Command Center stores isolate analysts without mutating global singleton,
    run_bounded_llm enforces timeout, and pikachu_dash unprobed feed statuses are None/CHECKING."""
    from src.core.llm_executor import run_bounded_llm
    from src.dash_app.tabs import ai_command_center_tab as aic

    # Global ai_state runs must not be mutated when passing per-session stores to dash handler
    before_runs = len(getattr(aic.ai_state, "runs", []))
    before_hypos = len(getattr(aic.ai_state, "hypotheses", []))
    with patch("src.dash_app.tabs.ai_command_center_tab.callback_context") as mock_ctx:
        mock_ctx.triggered = [{"prop_id": "ai-hypo-add-btn.n_clicks"}]
        out = aic._dash_handle_hypothesis_actions(
            1, h_title="Long US 10Y", h_thesis="CPI cooling", h_status="OPEN", h_asset="US10Y", hypo_store=[]
        )
    assert len(getattr(aic.ai_state, "runs", [])) == before_runs
    assert len(getattr(aic.ai_state, "hypotheses", [])) == before_hypos
    assert out is not None

    # Bounded LLM executor enforces timeout
    with pytest.raises((TimeoutError, RuntimeError)):
        run_bounded_llm(lambda: time.sleep(0.5), timeout_seconds=0.05, label="unit-timeout")

    # pikachu_dash unprobed cache returns None (rendered as yellow CHECKING, not fake ONLINE)
    import pikachu_dash

    saved_cache = dict(pikachu_dash._feed_status_cache)
    saved_checking = pikachu_dash._feed_checking
    try:
        pikachu_dash._feed_status_cache.clear()
        pikachu_dash._feed_checking = True  # prevent spawning bg probe during unit test
        statuses = pikachu_dash.get_feed_statuses()
        assert all(v is None for v in statuses.values())
        badges, _ = pikachu_dash.update_status_indicators(0)
        assert all("CHECKING" in str(b) for b in badges)
    finally:
        pikachu_dash._feed_status_cache.clear()
        pikachu_dash._feed_status_cache.update(saved_cache)
        pikachu_dash._feed_checking = saved_checking


def test_signal_radar_causal_ols_and_risk_fail_closed():
    """Verify signal_radar causal rolling OLS invariance to future shocks,
    tail_hedge_advisor fail-closed UNAVAILABLE (no fake 25bp strangle), and zero MOCK_ADV in cta_momentum_engine."""
    from src.dash_app.tabs.signal_radar_tab import _causal_rolling_ols_residual
    from src.risk.tail_hedge_advisor import HedgeEnvironment, get_all_recommendations

    rng = np.random.default_rng(123)
    idx = pd.bdate_range("2025-01-01", periods=100)
    x = pd.Series(np.cumsum(rng.normal(0, 1, 100)), index=idx)
    y = 1.5 * x + pd.Series(rng.normal(0, 0.2, 100), index=idx)
    r_base = _causal_rolling_ols_residual(y, x, window=20)

    y_shocked = y.copy()
    y_shocked.iloc[-10:] += 500.0
    r_shocked = _causal_rolling_ols_residual(y_shocked, x, window=20)
    # Prefix before future shock must be bit-identical (strictly causal)
    pd.testing.assert_series_equal(r_base.iloc[:-10], r_shocked.iloc[:-10])

    # tail_hedge_advisor fails closed when upstream feeds all unavailable (no fake 25 bps strangle)
    unavailable_env = HedgeEnvironment(
        vol_percentile_avg=None,
        liquidity_score=None,
        data_status="UNAVAILABLE",
        available_sources=[],
        failed_sources=["vol", "cip", "macro"],
    )
    recs = get_all_recommendations(portfolio_notional=100_000_000.0, env=unavailable_env)
    assert recs == []

    # cta_momentum_engine has zero MOCK_ADV table
    cta_src = (PROJECT_ROOT / "src/risk/cta_momentum_engine.py").read_text(encoding="utf-8")
    assert "MOCK_ADV" not in cta_src

    # trade_scanner_tab eliminated fabricated conf / 30.0 Z-score (AST check ignores comments)
    ts_tree = ast.parse((PROJECT_ROOT / "src/dash_app/tabs/trade_scanner_tab.py").read_text(encoding="utf-8"))
    div_by_30 = [
        n.lineno
        for n in ast.walk(ts_tree)
        if isinstance(n, ast.BinOp)
        and isinstance(n.op, ast.Div)
        and isinstance(n.right, ast.Constant)
        and n.right.value == 30.0
    ]
    assert not div_by_30, f"Found fabricated / 30.0 division in trade_scanner_tab.py at lines {div_by_30}"


# =============================================================================
# Section C — Team Mewtwo: Adversarial Verification Runner Contract
# =============================================================================


def test_adversarial_council_runner_verdict_fails_closed():
    """Verify run_full_council_verification.evaluate_route_verdict rejects errors, dash error banners, and stale DOM."""
    import run_full_council_verification as r

    assert r.evaluate_route_verdict(
        sla_passed=True, has_error_boundary=False, has_dash_error=False,
        is_404=False, dom_changed=True, active_route_errors=[], html_len=500,
    ) == "PASS"
    # Console / network / pageerror -> FAIL
    assert r.evaluate_route_verdict(
        sla_passed=True, has_error_boundary=False, has_dash_error=False,
        is_404=False, dom_changed=True, active_route_errors=["HTTP 500 /_dash-update-component"], html_len=500,
    ) == "FAIL"
    # ._dash-error banner -> FAIL
    assert r.evaluate_route_verdict(
        sla_passed=True, has_error_boundary=False, has_dash_error=True,
        is_404=False, dom_changed=True, active_route_errors=[], html_len=500,
    ) == "FAIL"
    # Unchanged / stale DOM -> FAIL
    assert r.evaluate_route_verdict(
        sla_passed=True, has_error_boundary=False, has_dash_error=False,
        is_404=False, dom_changed=False, active_route_errors=[], html_len=500,
    ) == "FAIL"
    # Routes include /nfp-nowcast and /xva and zero hardcoded U:\ SMB paths
    runner_src = (PROJECT_ROOT / "run_full_council_verification.py").read_text(encoding="utf-8")
    assert "U:\\PythonN" not in runner_src and "u:/PythonN" not in runner_src
    assert "/nfp-nowcast" in runner_src and "/xva" in runner_src


# =============================================================================
# Section D — Team Porygon: Analytics Engines, DAO/PIT Governance & RAG
# =============================================================================


def test_fx_scanner_unified_dao_symmetric_short_carry_and_vol_sizing():
    """Verify FXScannerEngine binds unified_dao, scores SHORT carry symmetrically to LONG,
    and scales sizing inversely with daily volatility (failing closed to 0.0 when vol absent)."""
    from src.analytics.engines.fx_scanner_engine import FXScannerEngine

    mock_dao = MagicMock()
    eng = FXScannerEngine(data_access=mock_dao)
    assert eng.unified_dao is mock_dao

    long_rec = {
        "pair": "USDMXN",
        "carry_bps": 120.0,
        "carry_z": 2.0,
        "fwd_z": 1.0,
        "basis_z": 0.5,
        "spot": 17.5,
    }
    short_rec = {
        "pair": "EURJPY",
        "carry_bps": -120.0,
        "carry_z": -2.0,
        "fwd_z": -1.0,
        "basis_z": -0.5,
        "spot": 162.0,
    }
    c_long = eng._build_trade_candidate(long_rec, {}, vol_map={"USDMXN": 0.010})
    c_short = eng._build_trade_candidate(short_rec, {}, vol_map={"EURJPY": 0.010})
    assert c_long.direction.upper() == "LONG"
    assert c_short.direction.upper() == "SHORT"
    assert c_short.confidence == pytest.approx(c_long.confidence, rel=1e-6)
    assert c_long.is_optimal == c_short.is_optimal

    # Inverse-vol sizing: half vol -> double notional; absent vol -> 0.0 (fail closed)
    sz_low = FXScannerEngine.compute_vol_scaled_risk_size(0.005, risk_budget_usd=1_000.0)
    sz_high = FXScannerEngine.compute_vol_scaled_risk_size(0.010, risk_budget_usd=1_000.0)
    sz_missing = FXScannerEngine.compute_vol_scaled_risk_size(None, risk_budget_usd=1_000.0)
    assert sz_low == pytest.approx(2.0 * sz_high, rel=1e-6)
    assert sz_missing == 0.0


def test_trade_idea_funnel_us10y_direction_numeric_scoring_and_vol_sizing():
    """Verify US10Y yield z >= +1.0 -> LONG Duration, z <= -1.0 -> SHORT Duration,
    buzzword text does NOT inflate review score, and sizing scales inversely with vol."""
    from src.analytics.engines.trade_idea_funnel_engine import TradeIdeaFunnelEngine

    assert TradeIdeaFunnelEngine._infer_canonical_direction("USGG10YR Index", "Rates", z=1.8, mom_delta=0.05) == "LONG"
    assert TradeIdeaFunnelEngine._infer_canonical_direction("USGG10YR Index", "Rates", z=-1.8, mom_delta=-0.05) == "SHORT"
    # Neutral z with falling yields (mom_delta < 0) -> LONG Duration
    assert TradeIdeaFunnelEngine._infer_canonical_direction("USGG10YR Index", "Rates", z=0.1, mom_delta=-0.12) == "LONG"

    # Self-gaming buzzwords must NOT boost _review_score_and_reason
    plain = pd.Series(
        {
            "Source": "Scanner",
            "Signal": "LONG",
            "Score": 70.0,
            "Z-Score": 2.0,
            "Carry/Vol": 0.8,
            "Sharpe": 1.2,
            "Percentile": 95.0,
            "Rationale": "plain note",
        }
    )
    buzz = plain.copy()
    buzz["Rationale"] = "confirms dislocation percentile extreme sharpe skew steep curve"
    sc_plain, _, _ = TradeIdeaFunnelEngine._review_score_and_reason(plain)
    sc_buzz, _, _ = TradeIdeaFunnelEngine._review_score_and_reason(buzz)
    assert sc_buzz == pytest.approx(sc_plain, abs=1e-9)

    # Lower vol receives larger % NAV allocation than higher vol
    low_vol_txt = TradeIdeaFunnelEngine._suggested_risk_size(75.0, 2.0, ann_vol_pct=5.0)
    high_vol_txt = TradeIdeaFunnelEngine._suggested_risk_size(75.0, 2.0, ann_vol_pct=20.0)
    low_num = float(low_vol_txt.split("%")[0].strip().split()[-1])
    high_num = float(high_vol_txt.split("%")[0].strip().split()[-1])
    assert low_num > high_num


def test_trade_expression_and_rates_rv_causality_and_bd_gap():
    """Verify TradeExpressionEngine fails closed when live DAO rates unavailable (no static USD=4.85%),
    and RatesRVScannerEngine enforces exact 1-BD gap check for 1D Chg (bp)."""
    from src.analytics.engines.rates_rv_scanner_engine import build_rates_history_snapshot
    from src.analytics.engines.trade_expression_engine import TradeExpressionEngine

    mock_dao = MagicMock()
    mock_dao.market.latest_quotes.return_value = MagicMock(data=pd.DataFrame())
    mock_dao.curves.history.return_value = MagicMock(data=pd.DataFrame())
    tee = TradeExpressionEngine(data_access=mock_dao)
    with patch("src.pricing.rates.live_curve_loader.fetch_currency_rate_pillars", return_value=({}, {})):
        with pytest.raises(RuntimeError, match="UNAVAILABLE"):
            tee._resolve_pricing_rates("USDJPY", horizon_days=90)
    tee_src = (PROJECT_ROOT / "src/analytics/engines/trade_expression_engine.py").read_text(encoding="utf-8")
    assert "4.85" not in tee_src

    # Holiday / 4-business-day gap must leave 1D Chg (bp) as NaN rather than mislabeling multi-day move as 1D
    hist = pd.DataFrame(
        [
            {"as_of_date": "2026-01-02", "tenor_rates": {"2Y": 4.00, "10Y": 4.30}},
            {"as_of_date": "2026-01-05", "tenor_rates": {"2Y": 4.02, "10Y": 4.31}},
            {"as_of_date": "2026-01-09", "tenor_rates": {"2Y": 4.15, "10Y": 4.50}},  # Mon -> Fri (4 BD gap)
        ]
    )
    snap = build_rates_history_snapshot(hist, lookback=10)
    assert not snap.empty
    assert snap["1D Chg (bp)"].isna().all()
    if "Chg Gap (BD)" in snap.columns:
        assert (snap["Chg Gap (BD)"] == 4).all()


def test_dao_circuit_breaker_pit_sql_freshness_macro_fetcher_and_curve_registry(tmp_path):
    """Verify persistent CircuitBreaker trips after threshold, mariadb PIT SQL predicates,
    freshness monthly release lags, bogus World Bank proxy removal, and curve registry dict merge."""
    import json
    from src.analytics.curves.curve_cache_manager import (
        get_preloaded_curves,
        load_registry,
        save_registry,
        update_registry_entry,
    )
    from src.data import macro_data_fetcher as mdf
    from src.data.access.circuit_breaker import CircuitBreaker
    from src.data.access.freshness import evaluate_freshness
    from src.data.access.types import DataResult, DataStatus

    # DataResult supports optional sla_status and ingested_at (restoring live Data Ingestion banner)
    now_utc = dt.datetime(2026, 12, 6, 17, 0, tzinfo=dt.timezone.utc)
    dr = DataResult(data=123, status=DataStatus.VALID, sla_status="ON_TIME", ingested_at=now_utc)
    assert dr.sla_status == "ON_TIME" and dr.ingested_at == now_utc

    # Persistent CircuitBreaker opens after 3 failures
    breaker = CircuitBreaker(failure_threshold=3, recovery_timeout=60)
    calls = {"n": 0}

    @breaker
    def _boom():
        calls["n"] += 1
        raise RuntimeError("db timeout")

    for _ in range(3):
        r = _boom()
        assert r.status == DataStatus.UNAVAILABLE
        assert r.warnings[0].code == "SERVICE_FAILURE"
    assert calls["n"] == 3 and breaker.is_open
    r_open = _boom()
    assert r_open.status == DataStatus.UNAVAILABLE
    assert r_open.warnings[0].code == "CIRCUIT_OPEN"
    assert calls["n"] == 3  # 4th call short-circuited without invoking target

    # mariadb.py contains PIT dataset_version & available_at <= :knowledge_cutoff predicates & weekly COT metrics
    mdb_src = (PROJECT_ROOT / "src/data/access/storage/mariadb.py").read_text(encoding="utf-8")
    assert "dataset_version = :version_id" in mdb_src, "mariadb.py missing dataset_version = :version_id SQL predicate"
    assert "available_at <= :knowledge_cutoff" in mdb_src, "mariadb.py missing available_at <= :knowledge_cutoff SQL predicate"
    assert "def _compute_weekly_cot_metrics" in mdb_src, "mariadb.py missing weekly COT metrics helper"

    # facade.py preserves tzinfo (no naive replace(tzinfo=None) vs datetime.now() bias)
    fac_src = (PROJECT_ROOT / "src/data/access/facade.py").read_text(encoding="utf-8")
    assert "result.as_of.replace(tzinfo=None)" not in fac_src, "facade.py still strips tzinfo from result.as_of"

    # query.py symbol_availability checks min_date <= start (head-gap detection)
    qry_src = (PROJECT_ROOT / "src/data/access/query.py").read_text(encoding="utf-8")
    assert "min_date" in qry_src and "target_start" in qry_src, "query.py symbol_availability missing head-gap check"

    # Monthly macro release lag: 20-day-old Korea current account observation is NOT falsely stale (lag=45d)
    fr_src = (PROJECT_ROOT / "src/data/access/freshness.py").read_text(encoding="utf-8")
    assert "release_lag_days" in fr_src, "freshness.py missing release_lag_days on FeedSLAPolicy"
    ref_now = dt.datetime(2026, 11, 20, 12, 0, tzinfo=dt.timezone.utc)
    ev = evaluate_freshness("bop.korea.current_account", dt.date(2026, 10, 31), now=ref_now)
    assert not ev.is_stale


def test_macro_fetcher_proxies_lag_and_curve_registry_merge(tmp_path):
    """Verify bogus World Bank proxies removed, publication lag columns attached,
    and curve registry update_registry_entry preserves existing metadata fields."""
    from src.analytics.curves.curve_cache_manager import (
        get_preloaded_curves,
        load_registry,
        save_registry,
        update_registry_entry,
    )
    from src.data import macro_data_fetcher as mdf

    # Bogus World Bank proxies removed (PPI_Y must NOT map to FP.CPI.TOTL.ZG; CS_BPS must NOT map to FDI)
    mdf_src = (PROJECT_ROOT / "src/data/macro_data_fetcher.py").read_text(encoding="utf-8")
    assert '"PPI_Y": "FP.CPI.TOTL.ZG"' not in mdf_src
    assert "'PPI_Y': 'FP.CPI.TOTL.ZG'" not in mdf_src
    assert '"CS_BPS": "BM.KLT.DINV.CD.WD"' not in mdf_src
    lag_df = mdf.attach_publication_lag(
        pd.DataFrame({"date": [dt.date(2026, 10, 31)], "value": [2.5]}),
        source="FRED",
        indicator="CPI",
    )
    assert "observation_date" in lag_df.columns and "release_date" in lag_df.columns

    # Curve registry update_registry_entry merges into existing dict without clobbering currency/region/bbg_ticker
    reg_path = tmp_path / "curve_registry.json"
    init_reg = {
        "curves": {
            "USD_SOFR": {
                "currency": "USD",
                "region": "AMER",
                "bbg_ticker": "YCSW0490 Index",
                "preload": True,
            }
        }
    }
    assert save_registry(init_reg, registry_path=reg_path) is True
    assert update_registry_entry("USD_SOFR", {"member_overrides": {"5Y": "USOSFR5 Curncy"}}, registry_path=reg_path)
    merged = load_registry(registry_path=reg_path)
    usd = merged["curves"]["USD_SOFR"]
    assert usd["currency"] == "USD"
    assert usd["region"] == "AMER"
    assert usd["bbg_ticker"] == "YCSW0490 Index"
    assert usd["member_overrides"] == {"5Y": "USOSFR5 Curncy"}
    # get_preloaded_curves accepts preloaded_only kwarg (matching curve_hub_rates_adapter.py:233)
    pre = get_preloaded_curves(merged, preloaded_only=True)
    assert len(pre) == 1


def test_rag_verbatim_extraction_normalizer_window_and_hawk_dove_negation(tmp_path):
    """Verify RAG fixes: no canned quotes in report_extractor, stop-word/sovereign mapping in trade_normalizer,
    empty window -> neutral / 0 mentions in macro_themes, and negation + offline provenance in hawk_dove_cascade."""
    from src.rag.extractors.trade_normalizer import TradeNormalizer
    from src.rag.scorers.hawk_dove_cascade import HawkDoveCascadeScorer
    from src.rag.synthesis.macro_themes import MacroThemesAggregator

    # No canned baseline statements in report_extractor
    re_src = (PROJECT_ROOT / "src/rag/extractors/report_extractor.py").read_text(encoding="utf-8")
    assert "Consensus Baseline" not in re_src

    # TradeNormalizer filters stop-words (BUY/SELL/PAY) and maps sovereign outrights (Bund -> DE_10Y, Gilt -> UK_10Y, JGB -> JP_10Y)
    bund = TradeNormalizer.normalize_trade_text("BUY 10Y Bund outright targeting 2.10%", source_dealer="GS")
    gilt = TradeNormalizer.normalize_trade_text("SELL 10Y Gilt on fiscal slippage", source_dealer="JPM")
    jgb = TradeNormalizer.normalize_trade_text("PAY 10Y JGB ahead of BoJ", source_dealer="MS")
    for item in (bund, gilt, jgb):
        all_tickers = " ".join(
            [str(getattr(leg, "instrument_or_ticker", "")) for leg in getattr(item, "legs", [])]
            + [str(getattr(item, "canonical_symbol", ""))]
        )
        assert "BUY" not in all_tickers.split("_")
        assert "SELL" not in all_tickers.split("_")
    assert "DE_10Y" in str(bund.model_dump())
    assert "UK_10Y" in str(gilt.model_dump())
    assert "JP_10Y" in str(jgb.model_dump())

    # MacroThemesAggregator with empty sidecar directory yields 0 mentions & neutral (NOT forced bullish)
    from src.rag.synthesis.sidecar_store import SidecarStore

    agg = MacroThemesAggregator(sidecar_store=SidecarStore(processed_root=tmp_path))
    digests = agg.build_themes_digest(window_days=10, reference_date=dt.date(2026, 12, 1))
    for d in digests:
        assert d.mention_count == 0
        assert d.consensus_sentiment.lower() == "neutral"

    # Hawk-Dove negation handling + honest offline provenance
    dovish_neg = HawkDoveCascadeScorer.score_text_heuristic(
        "The committee sees no further rate hikes needed and expects inflation to cool.",
        speaker_name="Chair Powell",
        institution="Fed",
        date="2026-12-01",
    )
    assert dovish_neg.score < 0
    prov = dovish_neg.ensemble
    assert prov.mode == "heuristic_offline"
    assert prov.pass1_model_a is None
    assert prov.pass1_model_b is None
