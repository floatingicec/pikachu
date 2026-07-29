from src.dash_app.tabs import xva_tab


def test_xva_layout_has_an_active_calculator_without_portfolio_io(monkeypatch):
    class _ForbiddenPortfolioEngine:
        def __init__(self):
            raise AssertionError("layout construction must not perform portfolio I/O")

    monkeypatch.setattr(xva_tab, "PortfolioEngine", _ForbiddenPortfolioEngine)

    content = xva_tab._create_xva_layout()
    tabs = content.children[1]

    assert tabs.id == "xva-tabs"
    assert tabs.active_tab == "xva-saccr"
    assert tabs.children[0].tab_id == "xva-saccr"
    assert tabs.children[1].tab_id == "xva-fva"
    assert "not live positions" in str(tabs.children[0]).lower()
