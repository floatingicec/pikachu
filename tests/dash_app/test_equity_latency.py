import dash
import pytest
from src.dash_app.tabs.equity_tab import (
    compute_qlib,
    compute_decomp,
    compute_vol,
    compute_flows,
    compute_em,
    generate_daily_stock_analysis,
)

def test_equity_callbacks_guard_zero_or_none_clicks():
    """Verify that secondary tab calculation callbacks do not fire queries without user clicks."""
    for n in (None, 0):
        assert compute_qlib(n) == dash.no_update, f"compute_qlib failed guard for n_clicks={n}"
        assert compute_decomp(n) == dash.no_update, f"compute_decomp failed guard for n_clicks={n}"
        assert compute_vol(n) == dash.no_update, f"compute_vol failed guard for n_clicks={n}"
        assert compute_flows(n) == dash.no_update, f"compute_flows failed guard for n_clicks={n}"
        assert compute_em(n) == dash.no_update, f"compute_em failed guard for n_clicks={n}"
        assert generate_daily_stock_analysis(n, "AAPL", "overview") == dash.no_update, f"generate_daily_stock_analysis failed guard for n_clicks={n}"
