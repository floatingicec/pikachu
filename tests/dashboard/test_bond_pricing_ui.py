from src.dash_app.tabs.bond_issuance_tab import calculate_bond_price


def test_bond_pricing_callback_connects_to_engine_contract():
    result = calculate_bond_price(
        1,
        100.0,
        3.5,
        4.0,
        "semiannual",
        "2021-08-11",
        "2031-08-09",
        "2026-08-10",
    )

    # A successful callback returns the four metric columns; the old
    # set_data() call instead returned an error alert from the UI.
    assert hasattr(result, "children")
    assert len(result.children) == 4
