
import pytest
from unittest.mock import MagicMock
from src.data.access.providers.seasonality_store import SeasonalityMetricsStore, SeasonalityMetrics

def test_seasonality_store_upsert_and_get():
    # Setup mock session
    mock_session = MagicMock()
    # Mock query
    mock_query = MagicMock()
    mock_session.query.return_value = mock_query
    
    store = SeasonalityMetricsStore(mock_session)
    
    # Test 1: Record not found (should add)
    mock_query.filter_by.return_value.first.return_value = None
    
    store.upsert("AAPL", 5, 0.6, 1.2, 0.5, "HIKING")
    
    assert mock_session.add.called
    assert mock_session.commit.called
    
    # Test 2: Record found (should update)
    existing_record = SeasonalityMetrics(ticker="AAPL", window=5, hit_rate=0.6, sharpe=1.2, z_score=0.5, phase="HIKING")
    mock_query.filter_by.return_value.first.return_value = existing_record
    
    store.upsert("AAPL", 5, 0.7, 1.5, 0.8, "CUTTING")
    
    assert existing_record.hit_rate == 0.7
    assert existing_record.sharpe == 1.5
    assert existing_record.z_score == 0.8
    assert existing_record.phase == "CUTTING"
    assert mock_session.commit.called

def test_require_usable_decorator():
    # Setup
    mock_session = MagicMock()
    store = SeasonalityMetricsStore(mock_session)
    
    # Test success
    @store.require_usable
    def success_func(self):
        return "ok"
    
    assert success_func(store) == "ok"
    
    # Test failure
    @store.require_usable
    def fail_func(self):
        raise ValueError("fail")
        
    with pytest.raises(ValueError):
        fail_func(store)
