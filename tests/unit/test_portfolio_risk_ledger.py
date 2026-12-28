"""Fast offline unit tests for Pillar C Portfolio Risk Ledger, 1D Factor P&L Explain,
and Trade-Idea-to-Portfolio Promotion."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.risk.portfolio_risk_ledger import (
    compute_factor_pnl_explain,
    compute_portfolio_risk_snapshot,
    list_promotable_ideas,
    load_risk_metrics_history,
    persist_risk_metrics,
    promote_idea_to_portfolio,
)


class _SQLiteDAO:
    def __init__(self, engine):
        self._engine = engine

    @contextmanager
    def canonical_transaction(self):
        with self._engine.begin() as conn:
            yield conn


class _StubPortfolioEngine:
    def __init__(self, mtm_df: pd.DataFrame, history_df: pd.DataFrame, greeks_df: pd.DataFrame | None = None):
        self._mtm = mtm_df
        self._hist = history_df
        self._greeks = greeks_df if greeks_df is not None else pd.DataFrame()
        self.booked_trades: list[tuple] = []

    def mark_to_market(self, portfolio_id: int, as_of_date=None) -> pd.DataFrame:
        return self._mtm.copy()

    def _history(self, tickers, start, end) -> pd.DataFrame:
        return self._hist[[t for t in tickers if t in self._hist.columns]].copy()

    def compute_greeks(self, portfolio_id: int, as_of_date=None) -> pd.DataFrame:
        return self._greeks.copy()

    def _get_latest_price(self, ticker: str) -> float | None:
        return float(self._hist[ticker].iloc[-1]) if ticker in self._hist.columns else None

    def add_trade(self, portfolio_id: int, ticker: str, trade_type: str, quantity: float, price: float, notes: str = "") -> bool:
        self.booked_trades.append((portfolio_id, ticker, trade_type, quantity, price, notes))
        return True


def test_portfolio_risk_snapshot_and_idempotent_risk_metrics_persistence(tmp_path: Path):
    eng = create_engine(f"sqlite:///{tmp_path / 'risk_ledger.sqlite'}")
    dao_ref = _SQLiteDAO(eng)

    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2026-01-02", periods=120)
    rets = rng.normal(0.0004, 0.01, size=len(dates))
    prices = 100.0 * np.cumprod(1.0 + rets)
    hist = pd.DataFrame({"SPX Index": prices}, index=dates)
    mtm = pd.DataFrame([{"ticker": "SPX Index", "asset_class": "Equity", "quantity": 100.0, "current_price": prices[-1], "market_value": 100.0 * prices[-1]}])

    p_eng = _StubPortfolioEngine(mtm, hist)
    snap = compute_portfolio_risk_snapshot(p_eng, portfolio_id=1, lookback_days=252, as_of_date=date(2026, 6, 30))
    assert snap["data_status"] == "VALID"
    assert snap["var_95"] > 0.0 and snap["var_99"] >= snap["var_95"]
    assert snap["cvar_95"] >= snap["var_95"] and snap["cvar_99"] >= snap["var_99"]
    assert snap["max_drawdown"] <= 0.0
    assert snap["observations"] == 119

    # Persist twice on same metric_date -> strictly idempotent (1 row!)
    r1 = persist_risk_metrics(dao_ref, snap)
    r2 = persist_risk_metrics(dao_ref, snap)
    assert r1["status"] == "SUCCESS" and r2["status"] == "SUCCESS"
    hist_tbl = load_risk_metrics_history(dao_ref, portfolio_id=1, limit=10)
    assert len(hist_tbl) == 1
    assert float(hist_tbl.iloc[0]["var_95"]) == pytest.approx(snap["var_95"])
    assert float(hist_tbl.iloc[0]["sharpe_ratio"]) == pytest.approx(snap["sharpe_ratio"])


def test_factor_pnl_explain_exact_accounting_identity():
    dates = pd.bdate_range("2026-12-21", periods=3)
    hist = pd.DataFrame({"SPX Index": [5900.0, 6000.0, 6060.0], "EURUSD Curncy": [1.05, 1.04, 1.0504]}, index=dates)
    mtm = pd.DataFrame([
        {"ticker": "SPX Index", "asset_class": "Equity", "quantity": 10.0, "current_price": 6060.0, "market_value": 60600.0},
        {"ticker": "EURUSD Curncy", "asset_class": "FX", "quantity": 100000.0, "current_price": 1.0504, "market_value": 105040.0},
    ])
    greeks = pd.DataFrame([
        {"ticker": "SPX Index", "Delta": 60000.0, "Gamma": 0.0, "Vega": 0.0, "Theta_Drift": 0.0},
        {"ticker": "EURUSD Curncy", "Delta": 104000.0, "Gamma": 50000.0, "Vega": 0.0, "Theta_Drift": 15.0},
    ])
    p_eng = _StubPortfolioEngine(mtm, hist, greeks)
    exp = compute_factor_pnl_explain(p_eng, portfolio_id=1, as_of_date=date(2026, 12, 23))
    assert exp["available"] is True
    tot = exp["totals"]
    reconstructed = tot["delta_pnl"] + tot["gamma_pnl"] + tot["vega_pnl"] + tot["theta_carry_pnl"] + tot["unexplained_pnl"]
    assert reconstructed == pytest.approx(tot["actual_1d_pnl"], abs=0.05)
    assert tot["delta_pnl"] == pytest.approx(600.0 + 1040.0, abs=1.0)
    assert tot["theta_carry_pnl"] == pytest.approx(15.0)
    assert exp["unexplained_pct"] < 5.0


def test_idea_to_portfolio_promotion_from_tracker_and_trade_ideas(tmp_path: Path):
    eng = create_engine(f"sqlite:///{tmp_path / 'ideas.sqlite'}")
    dao_ref = _SQLiteDAO(eng)
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE tracked_trade_ideas (ticket_id TEXT PRIMARY KEY, canonical_ticker TEXT, direction TEXT, "
            "notional REAL, entry_level REAL, strategy TEXT, status TEXT, updated_at TEXT)"
        ))
        conn.execute(text(
            "INSERT INTO tracked_trade_ideas VALUES ('tk-1', 'USDJPY Curncy', 'SHORT', 500000.0, 155.5, 'boj_hike', 'Idea', '2026-12-28T00:00:00Z')"
        ))
        conn.execute(text(
            "CREATE TABLE trade_ideas (trade_id TEXT PRIMARY KEY, name TEXT, ticker TEXT, direction TEXT, "
            "notional REAL, entry_price REAL, current_price REAL, status TEXT, updated_at TEXT)"
        ))
        conn.execute(text(
            "INSERT INTO trade_ideas VALUES ('ti-1', 'Long_EURUSD', 'EURUSD Curncy', '1', 1000000.0, 1.14, 1.142, 'active', '2026-12-28')"
        ))

    ideas = list_promotable_ideas(dao_ref)
    assert len(ideas) == 2

    p_eng = _StubPortfolioEngine(pd.DataFrame(), pd.DataFrame())
    res = promote_idea_to_portfolio(p_eng, dao_ref, 1, "tracked_trade_ideas", "tk-1")
    assert res["status"] == "SUCCESS"
    assert p_eng.booked_trades[0][:5] == (1, "USDJPY Curncy", "SHORT", 500000.0, 155.5)

    with eng.connect() as conn:
        st = conn.execute(text("SELECT status FROM tracked_trade_ideas WHERE ticket_id = 'tk-1'")).scalar()
    assert st == "Live"
