import dash

from src.dash_app.tabs import fxvol_tab


def test_options_scanner_does_not_query_before_user_click(monkeypatch):
    monkeypatch.setattr(
        fxvol_tab,
        "get_initial_data",
        lambda: (_ for _ in ()).throw(
            AssertionError("data access must not run before a click")
        ),
    )

    assert (
        fxvol_tab.compute_options_scanners(None, ["EURUSD"])
        is dash.no_update
    )
