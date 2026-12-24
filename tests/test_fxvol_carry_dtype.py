import pytest
import pandas as pd
from src.dash_app.tabs.fxvol_tab import compute_vol_carry
from src.risk.vol_analyzer import get_vol_analyzer, load_fx_pairs_from_universes

def test_fxvol_tab_compute_vol_carry_handles_object_dtypes():
    """Reproduces: Error: Expected numeric dtype, got object instead.
    
    When pairs from FX universe or pairs with constant/missing static carry / z-scores
    produce None/object columns, compute_vol_carry in fxvol_tab.py should safely convert
    numeric columns and render the table/figure without raising an exception.
    """
    pairs = load_fx_pairs_from_universes(['FX'])
    result = compute_vol_carry(1, 3, pairs, 1)
    
    # In case of failure, result is dbc.Alert('Error: Expected numeric dtype, got object instead.', color='danger')
    # In case of success, result is html.Div([table, ...])
    assert type(result).__name__ == "Div", f"Expected html.Div, got {type(result).__name__}: {result}"
    # Verify child table is present and has rendered records
    table = result.children[0]
    assert type(table).__name__ in ("DataTable", "PerspectiveGridContainer")
    data = getattr(table, "data", None) or getattr(table, "df", None)
    assert data is not None
