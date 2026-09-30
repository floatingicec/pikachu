import time
from typing import Any, Dict, Optional

class CacheManager:
    def __init__(self, ttl_seconds: int = 300):
        self.ttl = ttl_seconds
        self._cache: Dict[str, Dict[str, Any]] = {}

    def get(self, key: str) -> Optional[Any]:
        if key not in self._cache:
            return None
        item = self._cache[key]
        if time.time() - item['timestamp'] > self.ttl:
            del self._cache[key]
            return None
        return item['data']

    def set(self, key: str, value: Any) -> None:
        self._cache[key] = {
            'data': value,
            'timestamp': time.time()
        }
