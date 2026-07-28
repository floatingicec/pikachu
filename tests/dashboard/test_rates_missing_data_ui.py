from src.dash_app.tabs import rates_tab


def test_cycle_regime_dao_outage_returns_visible_warning(monkeypatch):
    def unavailable():
        raise RuntimeError("canonical outage")

    monkeypatch.setattr(rates_tab, "cached_get_regime_dataframe", unavailable)

    alert = rates_tab.render_rates_content("tab-cycle")

    assert alert.color == "warning"
    assert "unified DAO" in alert.children
    assert "canonical outage" in alert.children
