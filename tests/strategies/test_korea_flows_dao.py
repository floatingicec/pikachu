import pytest
import pandas as pd
from unittest.mock import MagicMock
from src.data.korea_flows.krx_fetcher import fetch_investor_flows

def test_korea_flows_governed_dao_fallback(monkeypatch):
    """
    Verify that if external scrapers fail or are blocked,
    the fetcher strictly falls back to the governed DAO dataset 'equity.korea.flows'.
    """
    # 1. Mock Playwright scraper to return empty
    monkeypatch.setattr("src.data.korea_flows.krx_fetcher._scrape_krx_playwright", lambda *args, **kwargs: pd.DataFrame())
    
    # 2. Mock pykrx to raise or be unavailable
    monkeypatch.setattr("src.data.korea_flows.krx_fetcher.HAS_PYKRX", False)
    
    # 3. Mock dao module attribute directly
    import src.data as data_mod
    mock_df = pd.DataFrame({
        "trade_date": ["2026-07-20", "2026-07-21"],
        "foreign_net_flow": [150000000000.0, -80000000000.0]
    })
    mock_result = MagicMock()
    mock_result.data = mock_df
    mock_result.require_usable.return_value = mock_df

    mock_dao = MagicMock()
    mock_dao.datasets.load.return_value = mock_result
    monkeypatch.setattr(data_mod, "dao", mock_dao)
    monkeypatch.setattr("src.data.korea_flows.krx_fetcher.dao", mock_dao, raising=False)
    
    res = fetch_investor_flows("2026-07-20", "2026-07-21")
    
    assert not res.empty
    assert "foreign_net_flow" in res.columns
    assert len(res) == 2
