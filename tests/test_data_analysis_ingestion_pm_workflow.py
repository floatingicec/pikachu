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
