import pytest
from src.core.dao.registry import TickerRegistry, INDIA_RATES_TICKERS
from src.pricing.rates.inr_liquidity_engine import INRLiquidityEngine
from src.pricing.rates.interbank_liquidity_engine import InterbankLiquidityEngine

def test_india_rates_tickers_registered():
    reg = TickerRegistry()
    expected = {
        "RBI Repo Rate": "INRREPO Index",
        "RBI SDF Rate": "INRSDF Index",
        "RBI MSF Rate": "INRMSF Index",
        "RBI CRR": "INRCASHR Index",
        "India WACR": "INWACR Index",
        "India TREPS": "INTREPS Index",
        "FBIL MIBOR O/N": "IN00O/N Index",
        "FBIL MIBOR 1M": "IN001M Index",
        "FBIL MIBOR 3M": "IN003M Index",
        "RBI Net LAF Liquidity": "INRLAFNT Index",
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
