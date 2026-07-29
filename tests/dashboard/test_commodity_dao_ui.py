import inspect

from src.dash_app.tabs import commodity_tab


def test_commodity_dash_has_no_private_database_reader():
    source = inspect.getsource(commodity_tab)

    assert "load_data_from_db" not in source
    assert "get_table_data" not in source


def test_commodity_outages_are_rendered_as_governed_warnings():
    source = inspect.getsource(commodity_tab)

    assert "Gold bubble analysis is blocked by unavailable or incomplete " in source
    assert "Commodity dislocation analysis is blocked by unavailable or " in source
    assert source.count("unified DAO inputs") >= 6
    assert "Failed to load bubble data" not in source
    assert "Failed to load dislocation data" not in source
