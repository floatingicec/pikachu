import pytest
import copy
import pandas as pd
import numpy as np
import src.dash_app.tabs.data_analysis_tab as da_tab
import src.dash_app.tabs.data_ingestion_tab as di_tab
import src.dash_app.tabs.trade_idea_funnel_tab as funnel_tab
import src.dash_app.tabs.portfolio_tab as port_tab
import src.dash_app.tabs.trade_scanner_tab as scanner_tab
import src.dash_app.tabs.trade_expression_tab as expr_tab
from dash import html
from dash._utils import to_json

def test_data_ingestion_tab_and_pipeline():
    lay = di_tab.layout()
    assert lay is not None
    assert len(to_json(lay)) > 1000

    alert_comp = di_tab.trigger_pipeline(1, 0, 0, 0, 0, 0, "SPX Index")
    assert alert_comp is not None

    # Test force ingestion sync with default symbols (symbol_text=None)
    resolved_default = di_tab._resolve_daily_price_symbols(None)
    assert resolved_default == di_tab._DEFAULT_DATASET_SYMBOLS["market.daily_prices"]

    # Test custom symbol override
    resolved_custom = di_tab._resolve_daily_price_symbols("AAPL, MSFT")
    assert resolved_custom == ("AAPL", "MSFT")

    # Test triggering pipeline with None symbol_text (as happens from freshness badge button)
    alert_default = di_tab.trigger_pipeline(1, 0, 0, 0, 0, 0, None)
    assert alert_default is not None

def test_data_analysis_tab_and_callbacks():
    lay = da_tab.layout()
    assert lay is not None
    assert len(to_json(lay)) > 500

    df = pd.DataFrame({'AAPL': np.random.randn(50), 'MSFT': np.random.randn(50)})
    res = da_tab.run_analysis(1, 0, 0, 0, df, [5, 20], 0.95, None, None, None, None, None, None, "-5,-10")
    assert res is not None

def test_pm_workflow_tabs_render():
    for mod in [funnel_tab, port_tab, scanner_tab, expr_tab]:
        lay = mod.layout() if callable(mod.layout) else copy.deepcopy(mod.layout)
        assert lay is not None
        assert len(to_json(lay)) > 500

def test_data_ingestion_partial_availability():
    # Test partial ingestion when some symbols are valid and some are invalid
    alert = di_tab._run_refresh(
        "market.daily_prices",
        "2026-10-24 01:00:00",
        symbols=("SPX Index", "EURUSD Curncy", "INVALID_XYZ_123")
    )
    assert alert is not None
    # Available symbols (SPX, EURUSD) should be ingested rather than aborting the whole process
    assert "records ingested across" in alert.children or "records updated" in alert.children
    assert alert.color in ("warning", "success")
