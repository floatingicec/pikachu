"""P2-D1 regression and remediation verification tests."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import dash
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest

from src.data.access.types import DataResult, DataStatus


def _res(data, status=DataStatus.VALID) -> DataResult:
    return DataResult(
        data=data,
        status=status,
        source="test_p2d1",
        retrieved_at=datetime.now(timezone.utc),
    )


# ---------------------------------------------------------------------------
# 1. /xva: Bilateral CVA/DVA, 0-10Y PFE profile, $M units, dark empty figs
# ---------------------------------------------------------------------------


def test_xva_fva_units_dark_empty_figs_and_bilateral_pfe():
    from src.dash_app.tabs import xva_tab

    metrics_fva, table_fva, fig_fva = xva_tab.run_fva(1, None, 100.0)
    assert "USDmm" in str(metrics_fva)
    assert "M" in str(metrics_fva)
    assert fig_fva.layout.template is not None

    metrics_p, fig_p, table_p = xva_tab.run_xva_profile(1, 120, 40, 10_000_000, 10)
    assert len(fig_p.data) == 3
    assert "Bilateral Net CVA" in str(metrics_p)
    assert "Own DVA Benefit" in str(metrics_p)


# ---------------------------------------------------------------------------
# 2. /scenario: No pre-run fake charts, vol/credit shocks, portfolio E[P&L]
# ---------------------------------------------------------------------------


def test_scenario_no_fake_pre_run_charts_and_vol_credit_shocks():
    from src.dash_app.tabs import scenario_tab
    from src.risk.scenario_engine import ScenarioShock, TradeIdea
    from src.risk.scenario_pricer import price_trade

    hm = scenario_tab._default_pnl_heatmap()
    sb = scenario_tab._default_sharpe_bar()
    assert len(hm.data) == 0
    assert len(sb.data) == 0
    assert "Awaiting" in str(hm.layout.title.text)

    scens = [
        {"name": "Stress", "probability": 1.0, "shocks": {"SPX": -10.0, "VIX_pts": 15.0, "HY_OAS_bps": 200.0}},
    ]
    trades = [
        {"name": "Long Vol", "instrument": "VIX_pts", "asset_class": "vol", "direction": 1, "notional": 1_000_000.0, "sensitivity": 1.0},
        {"name": "Long HY Credit", "instrument": "HY_OAS_bps", "asset_class": "credit", "direction": 1, "notional": 10_000_000.0, "sensitivity": 4.0},
    ]
    # Long Vol gains +(15 / base_vol_level=20) * $1M = +$750k (Phase 1 vol-point scaling); Long HY loses on +200bp widening
    res_vol = price_trade(TradeIdea(**trades[0]), [ScenarioShock(**scens[0])])
    res_cred = price_trade(TradeIdea(**trades[1]), [ScenarioShock(**scens[0])])
    assert res_vol.expected_pnl == pytest.approx(750_000.0)
    assert res_cred.expected_pnl < 0.0

    # Negative best trade is NOT called "Best Trade"
    neg_trades = [{"name": "Long SPX", "instrument": "SPX", "asset_class": "equity", "direction": 1, "notional": 100_000.0, "sensitivity": 1.0}]
    metrics, table, f_h, f_b = scenario_tab.run_scenario_optimizer(1, scens, neg_trades)
    m_str = str(metrics)
    assert "Min Loss" in m_str
    assert "Total Portfolio Stress E[P&L]" in m_str


# ---------------------------------------------------------------------------
# 3. /modelling: No $$ typo, widened heatmap, single-stock 3-stage DCF & risk
# ---------------------------------------------------------------------------


def test_modelling_no_double_dollar_and_single_stock_dcf():
    from src.dash_app.tabs import modelling_tab

    res = modelling_tab.update_modelling_view(0.02, 5.0, 1.0, 0.50, 0.25, 2.0, 5.5, 8.5, 4.0, 21.0, 120.0, "tab-waterfall")
    assert "$$" not in str(res[11])

    dates = pd.bdate_range("2026-04-01", periods=90)
    px = pd.DataFrame({"trade_date": dates, "close_price": np.linspace(110.0, 145.0, 90)})

    class _MockMkt:
        def history(self, **kwargs):
            return _res(px)

    class _MockDAO:
        market = _MockMkt()

    with patch("src.data.unified_dao", _MockDAO()):
        out = modelling_tab.update_single_stock_dcf("NVDA US Equity", 9.5, 3.5)
    assert "3-Stage Intrinsic" in str(out)
    assert "Risk-Parity Size" in str(out)


# ---------------------------------------------------------------------------
# 4. /quantamental: Resilient ranking, no self-regression beta, zero synthetic CPI
# ---------------------------------------------------------------------------


def test_quantamental_no_self_regression_and_resilient_ranking():
    from src.dash_app.tabs import quantamental_tab

    # No hardcoded synthetic CPI bias array
    vintage_src = __import__("inspect").getsource(quantamental_tab._build_vintage_comparison_view)
    assert "[3.4, 3.2, 3.1, 3.5" not in vintage_src

    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2025-01-01", periods=120)
    panel = pd.DataFrame(
        {
            "SPX Index": 5000.0 * np.cumprod(1.0 + rng.normal(0.0003, 0.01, 120)),
            "USGG2YR Index": 4.2 + np.cumsum(rng.normal(0.0, 0.04, 120)),
            "USGGBE10 Index": 2.3 + np.cumsum(rng.normal(0.0, 0.02, 120)),
            "DXY Curncy": 103.0 * np.cumprod(1.0 + rng.normal(0.0, 0.004, 120)),
            "HG1 Comdty": 410.0 * np.cumprod(1.0 + rng.normal(0.0002, 0.012, 120)),
            "VIX Index": np.clip(16.0 + np.cumsum(rng.normal(0.0, 0.8, 120)), 11.0, 35.0),
            "USGG10YR Index": 4.3 + np.cumsum(rng.normal(0.0, 0.04, 120)),
            "GDBR10 Index": 2.4 + np.cumsum(rng.normal(0.0, 0.03, 120)),
            "NVDA US Equity": 130.0 * np.cumprod(1.0 + rng.normal(0.001, 0.025, 120)),
            "AAPL US Equity": 220.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.015, 120)),
        },
        index=dates,
    )

    with patch.object(quantamental_tab, "_resilient_close_panel", return_value=panel):
        beta_div = quantamental_tab.compute_macro_betas(1, "SPX Index", 12)
        rank_div = quantamental_tab.compute_rankings(1)

    beta_str = str(beta_div)
    assert "Growth Beta Proxy (SPX)" not in beta_str
    assert "t-Stat" in beta_str and "R²" in beta_str
    rank_str = str(rank_div)
    assert "G10 Sovereign" in rank_str and "NVDA US Equity" in rank_str


# ---------------------------------------------------------------------------
# 5. /vision-quant: VisionQuantEngine, no occlusion, live factor scores
# ---------------------------------------------------------------------------


def test_vision_quant_engine_and_live_factor_panel():
    from src.dash_app.tabs import vision_quant_tab

    rng = np.random.default_rng(11)
    dates = pd.bdate_range("2025-10-01", periods=100)

    class _MockMkt:
        def history(self, **kwargs):
            sym = kwargs["symbols"][0]
            drift = 0.002 if "NVDA" in sym else 0.0005
            s = 100.0 * np.cumprod(1.0 + rng.normal(drift, 0.015, len(dates)))
            return _res(pd.DataFrame({"trade_date": dates, "close_price": s}))

    class _MockDAO:
        market = _MockMkt()

    with patch.object(vision_quant_tab, "unified_dao", _MockDAO()):
        panel = vision_quant_tab._build_live_factor_panel(["NVDA US Equity", "AAPL US Equity", "SPX Index"])
    assert "Beta vs SPX" in str(panel)
    assert "Factor Score" in str(panel)

    lay_str = str(vision_quant_tab.layout())
    assert "'lineHeight': '120px'" not in lay_str and "lineHeight" not in lay_str


# ---------------------------------------------------------------------------
# 6. /data-analysis: VAR labels kept, tool switch clears stale, burn-in & corr
# ---------------------------------------------------------------------------


def test_data_analysis_var_labels_clear_on_switch_and_multi_corr():
    from src.dash_app.tabs import data_analysis_tab as da

    dates = pd.bdate_range("2024-01-01", periods=220)
    rng = np.random.default_rng(3)
    df = pd.DataFrame({"datetime": dates, "close_price": 145.0 * np.cumprod(1.0 + rng.normal(0.0001, 0.006, 220))})

    # 1. VAR table keeps "5D" and "20D" labels via Period / Key column
    var_out = da.run_analysis(1, 0, 0, 0, 0, 0, df, [5, 20], 0.95)
    assert "5D" in str(var_out) and "20D" in str(var_out)

    # 2. Switching da-analysis-type clears stale output cleanly
    with patch.object(da, "ctx") as mock_ctx:
        mock_ctx.triggered_id = "da-analysis-type"
        switched = da.run_analysis(0, 0, 0, 0, 0, 0, df, [5, 20], 0.95, None, None, None, None, None, None, "-5,-10", 2.0, -1.5, "Stress Test")
    assert "Switched tool to 'Stress Test'" in str(switched)
    assert "Value at Risk" not in str(switched)

    # 3. Stress Test includes Return Impact (%) & PnL ($1M Notional)
    stress_out = da.run_analysis(0, 0, 0, 1, 0, 0, df, [5, 20], 0.95, None, None, None, None, None, None, "-5, -10", 2.0, -1.5)
    assert "PnL ($1M Notional)" in str(stress_out)

    # 4. Multi-Asset Correlation Heatmap & Rolling Vol
    class _MockMkt:
        def history(self, **kwargs):
            sym = kwargs["symbols"][0]
            s = 100.0 * np.cumprod(1.0 + rng.normal(0.0002, 0.01, len(dates)))
            return _res(pd.DataFrame({"trade_date": dates, "close_price": s}))

    class _MockDAO:
        market = _MockMkt()

    with patch.object(da, "unified_dao", _MockDAO()):
        multi_out = da.run_multi_asset_stats(1, ["USDJPY Curncy", "EURUSD Curncy", "SPX Index"])
    assert "1Y Daily Return Correlation Matrix" in str(multi_out)
    assert "Cross-Asset Summary Statistics" in str(multi_out)
