import pytest
from src.dash_app.tabs.singapore_rates_tab import layout

def test_singapore_rates_tab_layout_elements():
    l = layout()
    assert l is not None
    rendered_str = str(l)
    assert "sg-rates-date-picker" in rendered_str
    assert "sg-rates-mode-toggle" in rendered_str
    assert "sg-rates-liquidity-gauge-banner" in rendered_str
    assert "sg-rates-comparison-table" in rendered_str
    assert "sg-rates-fwd-curve-graph" in rendered_str
    assert "sg-rates-xccy-basis-graph" in rendered_str
    assert "sg-rates-compounded-monitor-graph" in rendered_str
    assert "sg-rates-compounded-table" in rendered_str
    assert "mas.gov.sg" in rendered_str
