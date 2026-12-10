import pytest
from src.core.dao.registry import TickerRegistry, INDIA_RATES_TICKERS
from src.pricing.rates.inr_liquidity_engine import INRLiquidityEngine
from src.pricing.rates.interbank_liquidity_engine import InterbankLiquidityEngine

def test_india_rates_tickers_registered():
    reg = TickerRegistry()
    expected = {
        "RBI Repo Rate": "INRPYLPD Index",
        "RBI SDF Rate": "IMSFSDFR Index",
        "RBI SDF Amount": "IMSFSDFA Index",
        "RBI MSF Rate": "IMSFRATE Index",
        "RBI CRR": "RBICRR Index",
        "India WACR": "MKTIWB Index",
        "India TREPS": "CCILREPR Index",
        "FBIL MIBOR O/N": "IN00O/N Index",
        "FBIL MIBOR 1M": "IN001M Index",
        "FBIL MIBOR 3M": "IN003M Index",
        "RBI Net LAF Liquidity": "MKTINLIQ Index",
        "INR OIS 1Y": "IRSWNI1 Curncy",
        "INR OIS 2Y": "IRSWNI2 Curncy",
        "INR OIS 5Y": "IRSWNI5 Curncy",
        "India G-Sec 10Y": "GIND10YR Index",
    }
    for alias, bbg_ticker in expected.items():
        assert alias in INDIA_RATES_TICKERS, f"Missing {alias} in INDIA_RATES_TICKERS"
        assert reg.resolve_ticker(alias) == bbg_ticker, f"Registry failed to resolve {alias}"

def test_corridor_metrics_calculation_and_zero_width_guard():
    eng = INRLiquidityEngine()
    metrics = eng.compute_corridor_metrics(
        repo_rate=6.50,
        sdf_floor=6.25,
        msf_ceiling=6.75,
        wacr_rate=6.65,
        treps_rate=6.45,
        mibor_rate=6.70,
        crr_rate=4.50,
    )
    assert metrics.wacr_to_repo_bps == pytest.approx(15.0)
    assert metrics.treps_to_wacr_bps == pytest.approx(-20.0)
    assert metrics.mibor_to_wacr_bps == pytest.approx(5.0)
    assert metrics.corridor_position_pct == pytest.approx(80.0)
    assert metrics.corridor_regime == "UPPER_CORRIDOR_TIGHT"

    # Degenerate zero-width corridor guard
    deg = eng.compute_corridor_metrics(
        repo_rate=6.50, sdf_floor=6.50, msf_ceiling=6.50, wacr_rate=6.50
    )
    assert deg.corridor_position_pct is None
    assert deg.corridor_regime == "UNAVAILABLE"

def test_fixing_model_returns_empty_when_inputs_missing():
    eng = INRLiquidityEngine()
    assert eng.compute_fixing_model(inr_5y_yield=None, imm_spreads=None) == []
    assert eng.compute_fixing_model(inr_5y_yield=6.74, imm_spreads=None) == []

def test_india_liquidity_summary_zero_mock_when_dao_empty(monkeypatch):
    monkeypatch.setattr(
        InterbankLiquidityEngine,
        "_fetch_india_dao_data",
        classmethod(lambda cls, as_of_date=None, lookback_days=90: {"curve_tenors": {}, "history": []}),
    )
    summary = InterbankLiquidityEngine.get_india_liquidity_summary(lookback_days=30)
    assert summary["status"] == "unavailable"
    assert summary["inr_history"] == []
    assert summary["wacr_current"] is None
    assert summary["repo_rate"] is None

def test_india_rates_tab_renders_unavailable_alert(monkeypatch):
    from src.dash_app.tabs.india_rates_tab import layout, render_india_liquidity_dashboard
    monkeypatch.setattr(InterbankLiquidityEngine, "_CACHE", {})
    monkeypatch.setattr(
        InterbankLiquidityEngine,
        "_fetch_india_dao_data",
        classmethod(lambda cls, as_of_date=None, lookback_days=90: {"curve_tenors": {}, "history": []}),
    )
    view = render_india_liquidity_dashboard(lookback_days=90)
    rendered_str = str(view)
    assert "DataStatus.UNAVAILABLE" in rendered_str

def test_india_rates_tab_renders_populated_data(monkeypatch):
    from src.dash_app.tabs.india_rates_tab import layout, render_india_liquidity_dashboard
    sample_dao = {
        "as_of_date": "2026-10-23",
        "curve_tenors": {"1M": 6.45, "3M": 6.50, "6M": 6.52, "1Y": 6.48, "2Y": 6.32, "5Y": 6.40, "10Y": 6.65},
        "imm_spreads": {"Spot (1s2s)": -16.0, "IMM1": -14.5, "IMM2": -11.0},
        "history": [
            {
                "date": "2026-10-22",
                "repo_rate": 6.50,
                "sdf_floor": 6.25,
                "msf_ceiling": 6.75,
                "crr_rate": 4.50,
                "wacr": 6.58,
                "treps": 6.41,
                "mibor": 6.63,
                "net_liquidity_lakh_cr": -0.65,
            },
            {
                "date": "2026-10-23",
                "repo_rate": 6.50,
                "sdf_floor": 6.25,
                "msf_ceiling": 6.75,
                "crr_rate": 4.50,
                "wacr": 6.62,
                "treps": 6.44,
                "mibor": 6.66,
                "net_liquidity_lakh_cr": -0.82,
            },
        ],
    }
    monkeypatch.setattr(InterbankLiquidityEngine, "_CACHE", {})
    monkeypatch.setattr(
        InterbankLiquidityEngine,
        "_fetch_india_dao_data",
        classmethod(lambda cls, as_of_date=None, lookback_days=90: sample_dao),
    )
    root = layout()
    assert root is not None
    view = render_india_liquidity_dashboard(lookback_days=90)
    rendered_str = str(view)
    assert "6.620%" in rendered_str or "6.62%" in rendered_str
    assert "UPPER_CORRIDOR_TIGHT" in rendered_str or "DEFICIT" in rendered_str

def test_liquidity_elasticity_model_fit():
    eng = INRLiquidityEngine()
    # Test with insufficient data (< 5 points)
    sparse_data = [{"net_liquidity_lakh_cr": -0.5, "wacr": 6.55, "repo_rate": 6.50}]
    assert eng.fit_liquidity_elasticity_model(sparse_data) == {}

    # Test with valid historical data
    hist = [
        {"net_liquidity_lakh_cr": -1.5, "wacr": 6.70, "repo_rate": 6.50},
        {"net_liquidity_lakh_cr": -1.0, "wacr": 6.64, "repo_rate": 6.50},
        {"net_liquidity_lakh_cr": -0.5, "wacr": 6.58, "repo_rate": 6.50},
        {"net_liquidity_lakh_cr": 0.0, "wacr": 6.51, "repo_rate": 6.50},
        {"net_liquidity_lakh_cr": 0.5, "wacr": 6.46, "repo_rate": 6.50},
        {"net_liquidity_lakh_cr": 1.0, "wacr": 6.42, "repo_rate": 6.50},
        {"net_liquidity_lakh_cr": 1.5, "wacr": 6.38, "repo_rate": 6.50},
    ]
    model = eng.fit_liquidity_elasticity_model(hist)
    assert "alpha_bps" in model
    assert "beta_deficit_bps_per_lakh_cr" in model
    assert "beta_surplus_bps_per_lakh_cr" in model
    assert "r_squared" in model
    assert model["beta_deficit_bps_per_lakh_cr"] < 0



def test_s_curve_and_treps_discount_figures():
    from src.dash_app.tabs.india_rates_tab import (
        _build_s_curve_figure,
        _build_treps_discount_figure,
        _build_research_reference_card,
    )
    import pandas as pd

    # Empty data should return valid go.Figure without crashing
    fig_empty_s = _build_s_curve_figure(pd.DataFrame(), {})
    assert fig_empty_s is not None
    assert 'No Data' in str(fig_empty_s.layout.annotations or '')

    fig_empty_t = _build_treps_discount_figure(pd.DataFrame())
    assert fig_empty_t is not None
    assert 'No Data' in str(fig_empty_t.layout.annotations or '')

    # Populated data
    df = pd.DataFrame([
        {'date': '2025-01-01', 'net_liquidity_lakh_cr': -1.0, 'wacr_spread_to_repo_bps': 15.0, 'treps_rate': 6.20, 'sdf_floor': 6.25},
        {'date': '2025-01-02', 'net_liquidity_lakh_cr': 0.5, 'wacr_spread_to_repo_bps': -5.0, 'treps_rate': 6.28, 'sdf_floor': 6.25},
    ])
    model = {'alpha_bps': 0.5, 'beta_deficit_bps_per_lakh_cr': -12.0, 'beta_surplus_bps_per_lakh_cr': -6.0, 'r_squared': 0.95}

    fig_s = _build_s_curve_figure(df, model)
    assert len(fig_s.data) >= 1

    fig_t = _build_treps_discount_figure(df)
    assert len(fig_t.data) >= 1

    card = _build_research_reference_card()
    assert card is not None
    assert 'Patra' in str(card)
