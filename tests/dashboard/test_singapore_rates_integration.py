import pytest
from pikachu_dash import app, display_page

def test_singapore_rates_route_resolves():
    rendered = display_page("/singapore-rates")
    assert rendered is not None
    rendered_str = str(rendered)
    assert "sg-rates-comparison-table" in rendered_str
    assert "sg-rates-date-picker" in rendered_str
