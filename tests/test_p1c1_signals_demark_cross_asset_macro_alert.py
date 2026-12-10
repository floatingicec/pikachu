from __future__ import annotations

import json
import pathlib
from datetime import date

import numpy as np
import pandas as pd
from dash import no_update


def test_signal_radar_config_and_callbacks():
    cfg_path = pathlib.Path(__file__).resolve().parent.parent / "json" / "signals_config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert "TEST_SIGNAL" not in cfg
    assert "DEMARK_TD9_SPX" in cfg
    assert cfg["DEMARK_TD9_SPX"]["strategy_type"] == "DeMarkSequential"

    import src.dash_app.tabs.signal_radar_tab as sr

    # Premature callback triggers (n_clicks=0/None) must return no_update
    assert sr.deploy_signal(None, "", "", "KRWFlowBasketSignal", "", "{}") == (no_update, no_update)
    assert sr.delete_signal(0, None) == (no_update, no_update)

    # Synthetic deterministic series to prove VRP window binding and DeMark distinctness
    dates = pd.bdate_range("2026-01-01", periods=100)
    rng = np.random.default_rng(7)
    spx = pd.Series(5500.0 + np.cumsum(rng.normal(2.0, 25.0, len(dates))), index=dates)
    vix = pd.Series(18.0 + np.sin(np.linspace(0, 6, len(dates))) * 3.0, index=dates)
    px_df = pd.DataFrame({"SPX Index": spx, "VIX Index": vix})

    z_vrp_20 = sr._compute_strategy_z_score("VolatilityRiskPremium", "SPX Index", 20, px_df)
    z_vrp_60 = sr._compute_strategy_z_score("VolatilityRiskPremium", "SPX Index", 60, px_df)
    z_demark = sr._compute_strategy_z_score("DeMarkSequential", "SPX Index", 60, px_df)
    assert np.isfinite(z_vrp_20)
    assert np.isfinite(z_vrp_60)
    assert np.isfinite(z_demark)
    assert round(z_vrp_20, 4) != round(z_vrp_60, 4) or round(z_demark, 4) != round(z_vrp_20, 4)
    assert round(z_demark, 4) != round(z_vrp_60, 4)

    from dash import dcc
    out = sr.render_live_signals(0)
    out_str = str(out)
    assert "TEST_SIGNAL" not in out_str
    assert isinstance(out.children[-1], dcc.Markdown)
    assert "Target Size (% NAV)" in out_str


def test_demark_engine_signal_and_tab():
    from src.analytics.engines.demark_engine import DeMarkEngine
    from src.strategies.implementations.demark_signal import load_ohlc_series
    import src.dash_app.tabs.demark_tab as dt_tab

    # load_ohlc_series must not throw KeyError: 'trade_date'
    ohlc = load_ohlc_series("USDJPY", days=100)
    assert ohlc is None or not ohlc.isna().all().all()

    df = DeMarkEngine.fetch_data("USDJPY", timeframe="Daily")
    assert not df.empty
    # Trailing bars must not have blank high/low
    tail5 = df.tail(5)
    assert not tail5["high_price"].isna().any()
    assert not tail5["low_price"].isna().any()

    res = DeMarkEngine.run_demark_analysis(df)
    assert res is not None
    setup, countdown, buy, sell, summary = res
    assert summary["current_td_countdown"] == int(countdown[-1])

    # Layout dropdown default must match rendered pair (EURUSD)
    lay_str = str(dt_tab.layout())
    assert "for EURUSD (" in lay_str
    # Raw '**Status:**' string must not appear unrendered in html.Div
    view_usdjpy = dt_tab._render_demark_view("USDJPY", df, timeframe="Daily")
    view_str = str(view_usdjpy)
    assert f"H3({int(countdown[-1])})" in view_str or str(int(countdown[-1])) in view_str
    assert "SETUP PERFECTION" in view_str
    assert "demark-scanner-table" in view_str


def test_cross_asset_regime_cip_and_rv(monkeypatch):
    from src.risk.regime_detector import RegimeDetector
    import src.risk.cip_basis_monitor as cip_mon
    from src.analytics.engines.relative_value_engine import RelativeValueEngine
    import src.dash_app.tabs.cross_asset_tab as ca_tab

    detector = RegimeDetector()
    detector.refresh()
    regime = detector.get_regime()
    assert regime and regime.get("regime_label") in ("Risk-On", "Risk-Off", "Divergent")
    assert pd.Timestamp(regime["date"]) <= pd.Timestamp(date.today())

    loadings = detector.get_pca_loadings()
    assert not loadings.empty
    spx_row = loadings[loadings["Asset"] == "SPX Index"]
    vix_row = loadings[loadings["Asset"] == "VIX Index"]
    if not spx_row.empty and not vix_row.empty:
        assert float(spx_row["PC1 Loading"].iloc[0]) > 0
        assert float(vix_row["PC1 Loading"].iloc[0]) < 0

    corr = detector.get_correlation_matrix()
    assert not corr.empty and corr.shape[0] >= 8

    # Under pytest conftest.py (mock_sql_engines), CurveBrowserEngine is blocked; supply deterministic canonical OIS snapshots
    ois_stub = {
        "USD": {"1M": 4.029, "3M": 4.174, "6M": 4.316, "1Y": 4.494},
        "EUR": {"1M": 2.454, "3M": 2.617, "6M": 2.736, "1Y": 2.896},
        "JPY": {"1M": 1.254, "3M": 1.386, "6M": 1.481, "1Y": 1.650},
        "GBP": {"1M": 4.014, "3M": 4.170, "6M": 4.346, "1Y": 4.612},
        "AUD": {"1M": 4.856, "3M": 4.871, "6M": 4.883, "1Y": 4.732},
        "CAD": {"1M": 2.274, "3M": 3.079, "6M": 3.206, "1Y": 3.351},
        "CHF": {"1M": 0.009, "3M": 0.021, "6M": 0.099, "1Y": 0.250},
    }
    monkeypatch.setattr(
        cip_mon,
        "load_swap_rates",
        lambda ccy: pd.DataFrame([
            {"date": date(2026, 11, 21), "ccy": ccy, "tenor": t, "rate": r, "curve_key": f"{ccy}-OIS"}
            for t, r in ois_stub.get(ccy, {}).items()
        ]),
    )
    cip_mon._SWAP_RATE_CACHE.clear()
    cip_df = cip_mon.get_latest_cip_summary()
    assert not cip_df.empty
    assert cip_df["Pair"].nunique() >= 4
    assert (cip_df["CIP Basis (bps)"].abs() < 350.0).all()

    rve = RelativeValueEngine()
    joh_df = rve.screen_johansen_vecm(lookback_days=252)
    assert not joh_df.empty
    assert {"Pair", "Trace Stat (r=0)", "Johansen Coint", "Signal"}.issubset(joh_df.columns)

    regime_view = ca_tab.compute_regime(1)
    assert "cross-asset-corr-heatmap" in str(regime_view)
    assert "cross-asset-pca-loadings-table" in str(regime_view)


def test_macro_alert_7_pillars_z_deltas_and_playbook(monkeypatch):
    import src.risk.macro_surprise_monitor as msm
    from src.risk.macro_alert_logic import check_alert_thresholds, get_regime_playbook
    import src.dash_app.tabs.macro_alert_tab as ma_tab

    # Under pytest conftest.py, macro.indicators.history (CN) is blocked by read_sql mock; provide canonical CN slice
    monkeypatch.setattr(
        msm,
        "fetch_chinese_macro_momentum",
        lambda lookback_days=730: pd.DataFrame([
            {"component": "Chinese Macro", "sub_component": "GDP (YoY%)", "current_value": 4.8, "prior_value": 4.7, "monthly_change": 0.1, "z_score": 0.41, "z_change_1m": 0.12, "z_change_3m": 0.17, "as_of_date": "2026-10-31", "signal": "Neutral"},
        ]),
    )

    m = msm.MacroSurpriseMonitor()
    m.refresh()
    comp = m.get_composite()
    assert not comp.empty
    pillars = comp[comp["component"] != "Composite Surprise Score"]
    assert len(pillars) == 7
    assert "avg_z_change_1m" in pillars.columns
    assert "avg_z_change_3m" in pillars.columns
    # Z-score changes must be true Z differences, not %-change explosions like -10.61
    assert (pillars["avg_z_change_1m"].abs() < 6.0).all()
    assert (pillars["avg_z_change_3m"].abs() < 6.0).all()

    alert = check_alert_thresholds(0.20, -0.40, prev_3m_z=0.10, pillar_scores={"Breakeven Inflation": -1.80}, as_of_date="2026-11-27")
    assert alert["is_alert"] is True
    assert len(alert["rules"]) >= 5
    pb = get_regime_playbook("Neutral / Transitioning", "Breakeven Inflation", {"Breakeven Inflation": -1.80})
    assert "Primary Expression" in pb and "Invalidation" in pb

    out = ma_tab.update_macro_alert(1)
    out_str = str(out)
    assert "7 / 7 Active" in out_str
    assert "3M Chg (Z)" in out_str
    assert "macro-alert-rules-table" in out_str
