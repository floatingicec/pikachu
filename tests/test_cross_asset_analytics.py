import pytest
from src.analytics.engines.relative_value_engine import RelativeValueEngine
import src.dash_app.tabs.cross_asset_tab as ca_tab
from dash import html

def test_relative_value_engine_analyze_pair():
    rve = RelativeValueEngine()
    res = rve.analyze_pair("EURUSD Curncy", "USDJPY Curncy", lookback_days=500)
    assert isinstance(res, dict)
    assert "success" in res
    if res.get("success") is True:
        assert "metrics" in res
        assert "fig_spread" in res
        assert "fig_corr" in res
        assert "fig_hr" in res

def test_cross_asset_callbacks():
    res_regime = ca_tab.compute_regime(1)
    assert res_regime is not None

    res_cip = ca_tab.compute_cip(1)
    assert res_cip is not None

    res_funding = ca_tab.compute_funding_stress(1)
    assert res_funding is not None

    res_marfa = ca_tab.compute_marfa(1, 180, ["fx", "rates"])
    assert res_marfa is not None

    res_bnp = ca_tab.compute_bnp(1)
    assert res_bnp is not None

    res_rv = ca_tab.compute_rv_pair(1, "EURUSD Curncy", "USDJPY Curncy", 500)
    assert res_rv is not None

    res_rv_asian = ca_tab.compute_rv_pair(1, "USDCNH Curncy", "USDKRW Curncy", 500)
    assert res_rv_asian is not None
