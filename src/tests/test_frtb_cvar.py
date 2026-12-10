# -*- coding: utf-8 -*-
"""
test_frtb_cvar.py
=================
Unit tests for FRTB-compliant 99% Expected Shortfall (CVaR), Marginal CVaR,
Equal Risk Contribution (ERC) Risk Parity allocation, and Strict Zero-Mock
fail-closed behavior when DAO data is absent.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from src.analytics.engines.portfolio_engine import PortfolioEngine, _solve_erc_weights
from src.dash_app.tabs.monte_carlo_tab import _default_mc_dist_fig
from src.data.access.types import DataStatus


def _build_populated_engine() -> PortfolioEngine:
    """Create a PortfolioEngine backed by deterministic in-memory positions & prices."""
    dates = pd.bdate_range("2025-01-02", periods=260)
    rng = np.random.default_rng(7)
    px = pd.DataFrame(
        {
            "SPX": 5000.0 * np.cumprod(1.0 + rng.normal(0.0003, 0.011, len(dates))),
            "GLD": 220.0 * np.cumprod(1.0 + rng.normal(0.0002, 0.009, len(dates))),
            "TLT": 92.0 * np.cumprod(1.0 + rng.normal(0.0001, 0.008, len(dates))),
        },
        index=dates,
    )
    positions = pd.DataFrame(
        [
            {"position_id": 1, "portfolio_id": 1, "ticker": "SPX", "asset_class": "Equity", "quantity": 50.0, "average_cost": 4900.0},
            {"position_id": 2, "portfolio_id": 1, "ticker": "GLD", "asset_class": "Commodity", "quantity": 800.0, "average_cost": 215.0},
            {"position_id": 3, "portfolio_id": 1, "ticker": "TLT", "asset_class": "Rates", "quantity": 2000.0, "average_cost": 90.0},
        ]
    )

    mock_dao = MagicMock()
    pos_res = MagicMock()
    pos_res.data = positions
    pos_res.require_usable.return_value = positions
    mock_dao.trading.portfolio_positions.return_value = pos_res

    def _hist_side_effect(symbols, start, end, fields=("close_price",), **kwargs):
        cols = [s for s in symbols if s in px.columns]
        res = MagicMock()
        sub = px[cols].copy() if cols else pd.DataFrame()
        res.data = sub
        res.require_usable.return_value = sub
        return res

    mock_dao.market.history.side_effect = _hist_side_effect

    eng = PortfolioEngine()
    eng._unified_dao = mock_dao
    return eng


def _build_empty_engine() -> PortfolioEngine:
    """Create a PortfolioEngine backed by an empty DAO to verify fail-closed behavior."""
    mock_dao = MagicMock()
    empty_res = MagicMock()
    empty_res.data = pd.DataFrame()
    empty_res.require_usable.return_value = pd.DataFrame()
    mock_dao.trading.portfolio_positions.return_value = empty_res
    mock_dao.trading.portfolios.return_value = empty_res
    mock_dao.market.history.return_value = empty_res

    eng = PortfolioEngine()
    eng._unified_dao = mock_dao
    return eng


@pytest.fixture
def engine() -> PortfolioEngine:
    return _build_populated_engine()


def test_compute_frtb_cvar_fails_closed_when_dao_empty():
    """Zero-Mock Policy: empty DAO must return DataStatus.UNAVAILABLE (no $1M / 10% vol mock)."""
    empty_engine = _build_empty_engine()
    res = empty_engine.compute_frtb_cvar(portfolio_id=999, confidence=0.99)
    assert isinstance(res, dict)
    assert res["status"] == DataStatus.UNAVAILABLE.value
    assert res["var_95"] is None
    assert res["var_99"] is None
    assert res["cvar_99"] is None
    assert res["total_mv"] == 0.0


def test_compute_frtb_cvar_hierarchy(engine: PortfolioEngine):
    """Verify compute_frtb_cvar satisfies FRTB hierarchy on valid portfolio return series."""
    res = engine.compute_frtb_cvar(portfolio_id=1, confidence=0.99)
    assert isinstance(res, dict), "Result must be a dictionary"

    required_keys = {"var_95", "var_99", "cvar_99", "total_mv", "method"}
    assert required_keys.issubset(res.keys()), f"Missing keys: {required_keys - set(res.keys())}"

    assert res["method"] == "FRTB Student-t / Historical Simulation"
    assert res["total_mv"] > 0, "Portfolio market value must be positive"
    assert res["var_95"] > 0, "95% VaR must be positive"
    assert res["var_99"] > 0, "99% VaR must be positive"
    assert res["cvar_99"] > 0, "99% CVaR must be positive"

    # FRTB regulatory requirement: Expected Shortfall > VaR
    assert res["cvar_99"] > res["var_95"], (
        f"FRTB violation: 99% CVaR ({res['cvar_99']}) must exceed 95% VaR ({res['var_95']})"
    )
    assert res["cvar_99"] >= res["var_99"], (
        f"FRTB violation: 99% CVaR ({res['cvar_99']}) must be >= 99% VaR ({res['var_99']})"
    )


def test_compute_marginal_var_includes_marginal_cvar(engine: PortfolioEngine):
    """Verify compute_marginal_var returns Marginal_CVaR alongside Marginal_VaR on live holdings."""
    df = engine.compute_marginal_var(portfolio_id=1)
    assert isinstance(df, pd.DataFrame), "Result must be a DataFrame"
    assert not df.empty, "Portfolio DataFrame must not be empty"

    assert "Marginal_VaR" in df.columns, "'Marginal_VaR' column missing"
    assert "Marginal_CVaR" in df.columns, "'Marginal_CVaR' column missing"

    assert (df["Marginal_CVaR"] > 0).any(), "Marginal_CVaR must contain non-zero positive values"
    assert df["Marginal_CVaR"].notna().all(), "Marginal_CVaR contains NaN values"

    assert "var_95" in df.attrs, "df.attrs missing 'var_95'"
    assert "cvar_99" in df.attrs, "df.attrs missing 'cvar_99'"
    assert df.attrs["cvar_99"] > df.attrs["var_95"], (
        f"df.attrs cvar_99 ({df.attrs['cvar_99']}) must exceed var_95 ({df.attrs['var_95']})"
    )


def test_erc_risk_parity_condition(engine: PortfolioEngine):
    """Verify ERC weights from generate_rebalance_trades satisfy equal risk contribution."""
    rebal_df = engine.generate_rebalance_trades(portfolio_id=1, strategy="ERC")
    assert isinstance(rebal_df, pd.DataFrame), "Result must be a DataFrame"
    assert not rebal_df.empty, "Rebalance trades DataFrame must not be empty"
    assert "target_weight" in rebal_df.columns, "'target_weight' column missing"

    cov = rebal_df.attrs.get("covariance")
    assert cov is not None, "Covariance matrix missing in attrs"

    weights = np.array(rebal_df["target_weight"].values, dtype=float) / 100.0
    weights = weights / np.sum(weights)
    n = len(weights)

    mrc = cov @ weights
    port_var = float(weights @ mrc)
    rc = (weights * mrc) / port_var
    target_rc = 1.0 / n
    max_dev = float(np.max(np.abs(rc - target_rc)))

    assert max_dev < 0.05, f"ERC risk parity condition violated: max deviation {max_dev:.6f} >= 0.05"
    if "max_rc_deviation" in rebal_df.attrs:
        assert rebal_df.attrs["max_rc_deviation"] < 0.05


def test_erc_solver_synthetic_covariance():
    """Directly verify _solve_erc_weights on heterogeneous covariance matrix."""
    vols = np.array([0.10, 0.20, 0.30, 0.50])
    corr = np.array(
        [
            [1.0, 0.2, -0.1, 0.3],
            [0.2, 1.0, 0.4, 0.1],
            [-0.1, 0.4, 1.0, -0.2],
            [0.3, 0.1, -0.2, 1.0],
        ]
    )
    cov = np.outer(vols, vols) * corr

    w_erc = _solve_erc_weights(cov)
    assert np.all(w_erc > 0), "ERC weights must be positive (long-only)"
    assert np.isclose(np.sum(w_erc), 1.0), "Weights must sum to 1"

    mrc = cov @ w_erc
    rc = (w_erc * mrc) / (w_erc @ mrc)
    max_dev = np.max(np.abs(rc - 0.25))

    assert max_dev < 0.001, f"ERC solver deviation {max_dev} exceeds 0.001 tolerance"


def test_monte_carlo_tab_default_figure_zero_mock_empty_state():
    """Zero-Mock Policy: _default_mc_dist_fig must render an empty-state prompt (0 synthetic traces)."""
    fig = _default_mc_dist_fig()
    assert len(fig.data) == 0, "Default MC distribution figure must not render hardcoded Gaussian bell curve traces"
    annotations = [str(ann.text) for ann in fig.layout.annotations if hasattr(ann, "text") and ann.text]
    assert annotations, "Default MC figure should guide user to run a simulation"
