import time
import pytest
from src.dashboard.utils.cache import CacheManager

def test_cache_manager_ttl():
    cache = CacheManager(ttl_seconds=5)
    key = "test_key"
    
    # First set
    cache.set(key, "data1")
    assert cache.get(key) == "data1"
    
    # Wait for expiry
    time.sleep(6)
    assert cache.get(key) is None
