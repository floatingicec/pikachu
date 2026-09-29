import os
import time
import pytest
import pandas as pd
from src.dashboard.engines.fxvol_engine import FxVolEngine

def test_fxvol_surface_caching():
    engine = FxVolEngine()
    cache_path = os.path.join(".dash_cache", "fxvol_surface_EURUSD.parquet")
    
    # First call generates or returns cached frame
    t0 = time.perf_counter()
    df1 = engine.get_cached_surface("EURUSD")
    first_latency = time.perf_counter() - t0
    
    assert isinstance(df1, pd.DataFrame)
    assert not df1.empty
    assert "strike" in df1.columns or "tenor" in df1.columns or len(df1) >= 2
    
    # Second call must be instant from disk cache (< 0.1s)
    t1 = time.perf_counter()
    df2 = engine.get_cached_surface("EURUSD")
    second_latency = time.perf_counter() - t1
    
    assert second_latency < 0.1, f"Cache hit too slow: {second_latency:.4f}s"
    assert len(df1) == len(df2)
