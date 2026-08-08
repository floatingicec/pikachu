import pytest
import pandas as pd
import datetime as dt
from unittest.mock import patch, MagicMock
from src.strategies.rates_fx_signals import RatesFXSignalModel

def test_lru_cache_load_prices():
    model = RatesFXSignalModel()
    # Clear cache in case tests share state
    model._load_prices.cache_clear()
    
    with patch('src.core.db_pool.get_pooled_engine') as mock_engine, \
         patch('src.strategies.rates_fx_signals.pd.read_sql') as mock_read_sql:
         
        mock_conn = MagicMock()
        mock_engine.return_value.connect.return_value.__enter__.return_value = mock_conn
        
        mock_read_sql.return_value = pd.DataFrame({'datetime': [pd.Timestamp('2026-07-15')], 'close_price': [1.5]})
        
        # First call hits the DB
        res1 = model._load_prices("MOCK_SYMBOL")
        assert mock_read_sql.call_count == 1
        
        # Second call should hit the cache
        res2 = model._load_prices("MOCK_SYMBOL")
        assert mock_read_sql.call_count == 1
        
        pd.testing.assert_series_equal(res1, res2)

def test_lru_cache_load_macro_score():
    model = RatesFXSignalModel()
    model._load_macro_score.cache_clear()
    
    with patch('src.data.macro_storage.load_scores_duckdb') as mock_load_scores:
        mock_load_scores.return_value = pd.DataFrame({'COMPOSITE_SCORE': [60.0]})
        
        # First call hits the DB
        score1 = model._load_macro_score("US", "COMPOSITE_SCORE", dt.datetime(2026, 7, 15))
        assert mock_load_scores.call_count == 1
        
        # Second call hits the cache
        score2 = model._load_macro_score("US", "COMPOSITE_SCORE", dt.datetime(2026, 7, 15))
        assert mock_load_scores.call_count == 1
        
        assert score1 == score2 == 60.0

def test_signal_generation_does_not_crash():
    model = RatesFXSignalModel()
    ir_agg, ir1w, ir1m = model.get_irs_signals()
    fx_agg, fx1w = model.get_fx_signals()
    
    assert not ir_agg.empty
    assert not fx_agg.empty
