import pytest
import pandas as pd
from unittest.mock import MagicMock
from src.dash_app.tabs.macro_scoring_tab import fetch_macro_scores, standardize_df_scores

def test_macro_scoring_tab_standardization_and_fallback(monkeypatch):
    """Verify that macro scoring tab standardizes columns and executes fallback cleanly."""
    import src.dash_app.tabs.macro_scoring_tab as mod
    # Force DAO load to fail to test robust fallback
    mock_dao = MagicMock()
    mock_dao.datasets.load.side_effect = RuntimeError("DAO unavailable")
    monkeypatch.setattr(mod, "dao", mock_dao)
    
    alert, data_dict = fetch_macro_scores(n_clicks=1)
    
    assert data_dict is not None
    assert len(data_dict) > 0
    
    df = pd.DataFrame(data_dict)
    assert "Country" in df.columns
    assert "Composite Score" in df.columns
    assert "GROWTH" in df.columns
    assert "CPI" in df.columns
    
    # Verify scores are bounded [-1.0, 1.0]
    scores = df["Composite Score"].values
    assert (scores >= -1.0).all()
    assert (scores <= 1.0).all()
