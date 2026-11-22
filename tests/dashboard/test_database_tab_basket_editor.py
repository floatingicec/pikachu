import pytest
from src.dash_app.tabs.database_tab import (
    layout as database_layout,
    manage_generic_basket,
    update_basket_carry_bar,
)


def test_database_tab_has_generic_basket_editor():
    # Verify the layout contains all essential components of the basket editor
    comp = database_layout()
    comp_str = str(comp)
    assert "Generic Basket & Forward Editor" in comp_str
    assert "db-basket-selector" in comp_str
    assert "db-basket-table" in comp_str
    assert "db-basket-add-btn" in comp_str
    assert "db-basket-normalize-btn" in comp_str
    assert "db-basket-refresh-btn" in comp_str
    assert "db-basket-save-btn" in comp_str


def test_update_basket_carry_bar():
    table_data = [
        {"ccy": "THB", "weight_pct": 50.0},
        {"ccy": "SGD", "weight_pct": 50.0},
    ]
    card = update_basket_carry_bar(table_data)
    card_str = str(card)
    assert "Total Constituent Weight" in card_str
    assert "6M Implied Carry" in card_str
    assert "100.00%" in card_str
